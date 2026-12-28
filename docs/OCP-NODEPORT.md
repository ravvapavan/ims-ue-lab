# Two IMS UEs on OpenShift with HTTP NodePort

Use this guide for **one shared pod, two SIP accounts and one HTTP dashboard on TCP 30180**. The Helm release and namespace are both `ims-ue-lab`. The pod runs `ue-a`, `ue-b` and the mock media function `mf`. UE-A serves the dashboard and proxies UE-B. Both UEs use the same dynamic pod IPv4 address with distinct UDP ports.

**Restrict NodePort to trusted lab clients.** Anyone who can reach it can control both UEs and view traces. This profile disables HTTPS, OpenShift Route and dashboard login. SIP Digest requires the `ue-sip` Secret. Private registries may require a pull Secret. Use generated media for remote HTTP. Browser camera, microphone and screen sharing generally require trusted HTTPS or localhost.

For a separate pod per UE, use the [split layout](OPENSHIFT.md#choose-the-ue-ip-layout). The supplied examples use `onePerPod` and port 30080. The overrides in step 3 select the shared layout and 30180 without changing those examples.

## 1. Identify the project and release

Use Bash, Helm 3 and oc from the repository root. Log in with your authorized credentials. If the project is new, have it created first.

```bash
export NS=ims-ue-lab RELEASE=ims-ue-lab
oc whoami
oc project "$NS"
helm list -n "$NS"
oc -n "$NS" get svc,pods -o wide
umask 077
mkdir -p private
```

If the existing release is named `lab`, set `export RELEASE=lab` before continuing. Installing a second release on the same NodePort will conflict. Confirm the project permits management of Deployments, ConfigMaps, Secrets and Services.

## 2. Select a verified image

The [reference run](https://github.com/ravvapavan/ims-ue-lab/actions/runs/52314782121) passed all four integration jobs and published commit [9b87f17](https://github.com/ravvapavan/ims-ue-lab/commit/9b87f174dcfcb8db76e1545ea2ad4080ed2ea233). This is a fixed example. The mutable `latest` tag can move on subsequent pushes. For another release use the SHA and index digest from its [verification summary](../README.md#verify-a-published-image).

```bash
export SHA=9b87f174dcfcb8db76e1545ea2ad4080ed2ea233
export DIGEST=sha256:8760de33dfad309dcc0b09fec5349effb74d376bb394a521f9fc6d6de63e4d89
export SOURCE=ghcr.io/ravvapavan/ims-ue-lab
export REPO="$SOURCE" TAG="sha-$SHA"
```

If workers can pull GHCR directly, continue to step 3. For a restricted cluster, run the following on a connected transfer machine after setting the variables above. Replace the example registry and project. Select the worker architecture. This Docker procedure mirrors **one architecture**. For mixed workers use an approved multi-platform copy tool and preserve the complete index.

```bash
export PLATFORM=linux/amd64
export REPO=registry.example.org/project/ims-ue-lab
export TAG="sha-$SHA"
docker login registry.example.org
docker pull --platform "$PLATFORM" "$SOURCE@$DIGEST"
docker run --rm --platform "$PLATFORM" "$SOURCE@$DIGEST" python -c 'import trace_log; print(trace_log.__file__)'
docker tag "$SOURCE@$DIGEST" "$REPO:$TAG"
docker push "$REPO:$TAG"
docker pull --platform "$PLATFORM" "$REPO:$TAG"
docker image inspect "$REPO:$TAG" --format '{{index .Config.Labels "org.opencontainers.image.revision"}}'
```

Require the printed revision to equal SHA. A mirror may have a different manifest digest. If the OCP installer is a separate machine, set REPO and TAG there to the exact destination used above. Do not include a scheme or tag in REPO.

## 3. Prepare the Helm values

**New installation only.** Copy the templates once. Replace the example domain, P-CSCF IP and UDP port, both quoted subscriber numbers and Digest usernames. Leave local and advertised IPs blank for routable pod addressing. If needed, add `imagePullSecrets: [{name: registry-pull}]` at the top level. Create the SIP Secret only if it does not already exist. The helper prompts for two passwords and can overwrite an existing Secret.

```bash
cp -n deploy/ims-two-ues.yaml private/ims-two-ues.yaml
vi private/ims-two-ues.yaml
bash scripts/sip-secret.sh "$NS" ue-sip 2
BASE=private/ims-two-ues.yaml
```

**Existing release only.** Skip the new-install block. Save the current user-supplied values in a restricted file. Check the existing IMS domain, P-CSCF, accounts, image pull settings and Secret name before upgrading. Keep the file out of Git. Settings edited only in an old chart's defaults may need to be copied from the deployed ConfigMap.

```bash
helm history "$RELEASE" -n "$NS"
BASE="private/$RELEASE-before-$(date +%Y%m%d-%H%M%S).yaml"
helm get values "$RELEASE" -n "$NS" -o yaml > "$BASE"
oc -n "$NS" get cm "$RELEASE-ue-config" -o jsonpath='{.data.ims\.yaml}'
vi "$BASE"
```

**Both paths.** This creates a separate override file. If the existing SIP Secret has another name, change it here and in the verification command. The Secret must have keys UE_A_PASSWORD and UE_B_PASSWORD.

```bash
oc -n "$NS" describe secret ue-sip
cat > private/shared-http.yaml <<'YAML'
mode: ims
existingSecret: ue-sip
ueTrace: true
ue:
  count: 2
  deploymentMode: sharedPod
service:
  enabled: true
  type: NodePort
  port: 8080
  nodePort: 30180
  tls:
    enabled: false
route:
  enabled: false
  tls:
    enabled: false
dashboard:
  auth:
    enabled: false
YAML
```

Confirm that the P-CSCF and media relay can reach the pod and that each UE has distinct UDP ports. The defaults are SIP 5060 and 5070, and media 5062–5067 and 5072–5077. NodePort carries only dashboard TCP. See [IMS connectivity](OPENSHIFT.md#3-configure-external-ims) for return routing and NAT.

## 4. Validate and deploy

Use the same Bash session and the current chart. Stop on errors. Confirm that REPO and TAG point to the intended registry and release. End active calls before replacing the pod.

```bash
values=(-f "${BASE:?Select a base file in step 3}" -f private/shared-http.yaml
        --set-string "image.repository=${REPO:?Set REPO}"
        --set-string "image.tag=${TAG:?Set TAG}" --set image.pullPolicy=Always)
helm lint charts/ue-lab --strict "${values[@]}"
helm template "$RELEASE" charts/ue-lab -n "$NS" "${values[@]}" > private/rendered.yaml
grep -E 'image:|nodePort:|mode:|pcscf_ip:|DASHBOARD_BIND|UE_TRACE' private/rendered.yaml
```

```bash
helm upgrade --install "$RELEASE" charts/ue-lab -n "$NS" "${values[@]}" --wait --timeout 10m
oc -n "$NS" rollout status "deployment/$RELEASE-ue"
oc -n "$NS" get pods -o wide -l "app.kubernetes.io/instance=$RELEASE"
oc -n "$NS" get "svc/$RELEASE-ue" "endpoints/$RELEASE-ue"
```

Expect one pod ready 3/3, Service 8080:30180/TCP and an endpoint at the pod IP on TCP 8080. The Service name is `ims-ue-lab-ue` for this release.

## 5. Verify the running application

```bash
oc -n "$NS" get pods -l "app.kubernetes.io/instance=$RELEASE" \
  -o jsonpath='{range .items[*].status.containerStatuses[*]}{.name}{" "}{.image}{" "}{.imageID}{"\\n"}{end}'
oc -n "$NS" exec -i "deployment/$RELEASE-ue" -c ue-a -- python - <<'PY'
import json, os, socket, urllib.request
from importlib.util import find_spec
print("Logger", find_spec("trace_log"))
for key in ("BIND", "DASHBOARD_BIND", "UE_TRACE"):
    print(key, os.getenv(key))
http = urllib.request.build_opener(urllib.request.ProxyHandler({}))
for host in ("127.0.0.1", socket.gethostbyname(socket.gethostname())):
    for path in ("/ues", "/settings", "/api/10001/status", "/api/10002/status"):
        try:
            with http.open(f"http://{host}:8080{path}", timeout=5) as response:
                data = json.load(response)
            print(host, path, data if path == "/ues" else
                  data["mode"] if path == "/settings" else data["network"])
        except Exception as exc:
            print(host, path, exc)
PY
```

Expect the logger at /lab/trace_log.py, BIND=127.0.0.1, DASHBOARD_BIND=0.0.0.0 and UE_TRACE=true. Both hosts should return the internal IDs 10001 and 10002, mode ims and the expected proxy for each account. The IDs remain fixed if the subscriber numbers change.

From a trusted client, replace the example IP with a reachable worker IP.

```bash
NODE_IP=192.0.2.20
PORT=$(oc -n "$NS" get svc "$RELEASE-ue" -o jsonpath='{.spec.ports[0].nodePort}')
curl -fsS --connect-timeout 5 "http://$NODE_IP:$PORT/ues"
echo "http://$NODE_IP:$PORT/"
```

Open the printed URL. The two panels should appear even if registration fails. Confirm both registrations reach 200 OK before placing a call. Dial UE-B from UE-A, answer, check two-way generated audio and repeat in reverse.

## 6. Capture SIP and SDP

```bash
oc -n "$NS" logs "deployment/$RELEASE-ue" -c ue-a --tail=100
oc -n "$NS" logs "deployment/$RELEASE-ue" -c ue-b --tail=100
oc -n "$NS" logs -f "deployment/$RELEASE-ue" --all-containers=true \
  --prefix=true --timestamps=true --tail=-1 | tee "ue-trace-$(date +%Y%m%d-%H%M%S).log"
```

Stop capture with Ctrl+C. Reconnect after a rollout. For a previous container in the same pod use `oc logs -p` and select its container. For a snapshot of the last 60 events per focused UE call, run `bash scripts/export-ue-logs.sh "$NS" "$RELEASE"` before a restart. This helper requires oc exec, working /ues and an unauthenticated HTTP dashboard.

Compare TX REGISTER and INVITE destinations with the configured proxy. A first Digest challenge is expected. Check the subsequent response and any timeouts. UDP endpoints are recorded before external NAT. The trace includes SIP, SDP and call events. Authentication headers are masked, but subscriber numbers, addresses and call metadata remain sensitive. Restrict log access and keep captures out of Git.

## 7. Troubleshoot and recover

| Observation | Next check |
|---|---|
| Localhost works, pod IP refuses | Check the actual listener on 8080 and the running image. Older code reads only BIND even when DASHBOARD_BIND is set. |
| Pod IP works, Service fails | Compare Service selector, target port, ready endpoints and network policies. |
| Service works, NodePort refuses | Verify worker IP, assigned NodePort, node networking and firewall from the browser network. |
| Blank dashboard or /ues 404 | Check the image revision and browser Network tab. Current builds can derive accounts from /settings. Missing trace_log.py plus /ues 404 suggests an older image. |
| Registration failed | Check SIP trace, Digest credentials, realm, UDP return route and P-CSCF. Pod readiness does not prove registration. |
| No console trace | Verify the logger import, UE_TRACE=true and the selected UE container. Check [release verification](../README.md#verify-a-published-image). |

For site changes edit the private values and repeat step 4. After rotating SIP passwords, increment the quoted top-level `rolloutRevision` in the override file to trigger replacement. To revert a release, run `helm history "$RELEASE" -n "$NS"`, select a known working revision and run `helm rollback "$RELEASE" REVISION -n "$NS" --wait`. This does not restore external Secrets or overwritten registry tags. To remove the lab, use `helm uninstall "$RELEASE" -n "$NS"`. The separately managed SIP Secret remains.
