# Helm deployment on OpenShift

[Deploy or upgrade two IMS UEs in one pod on HTTP NodePort 30180](OCP-NODEPORT.md). SIP Digest still requires a Secret.

Use Helm 3, oc and an authorized project. Run from the repository root. For an archive-only install, substitute the path to `ue-lab-0.11.0.tgz` for `charts/ue-lab` and use a copy of [the site values example](../deploy/ims.example.yaml). By default the lab runs as a single replica with three containers sharing one IPv4 network namespace. Each UE has a separate SIP registration, RTP sockets and local control port. The MF implements the existing lab bootstrap API.

```text
Browser → NodePort / Route / port-forward → UE-A:8080 → UE-B:8081
                                                │          │
                                                └─ MF:8110 ┘
Pod IPv4 → UE-A SIP 5060, audio 5062, DC 5064, video 5066 → IMS
         → UE-B SIP 5070, audio 5072, DC 5074, video 5076 → IMS
```

In the default layout only UE-A binds externally when a Service or Route is enabled. The other UEs and mock MF remain on loopback. No privileged container, host networking, special SCC, storage claim or cluster-wide role is required by the chart. It requests non-root execution, a read-only root filesystem and no service account token. Use ue.count to add UEs. Increasing the Deployment replica count would duplicate registrations.

## Choose the UE IP layout

Set this in your values file or pass `--set ue.count=4,ue.deploymentMode=onePerPod` to the existing Helm command. Use the same setting on subsequent upgrades.

```yaml
ue:
  count: 4
  deploymentMode: onePerPod
```

| Setting | Pods | Addressing |
|---|---|---|
| `sharedPod` (default) | All UEs and MF together | One pod IPv4 address. Use seven distinct UDP ports per UE, unique across the pod. |
| `onePerPod` | UE-A with MF, one pod for each other UE | One IPv4 address per UE. Each UE needs seven distinct UDP ports. The same numbers may be reused across pods. |

Both modes support direct and IMS calls, including [RFC 4733](DTMF.md). The dashboard stays on UE-A. The chart supports [2–26 accounts and per-panel dialing](PROVISIONING.md). It does not allocate static addresses or Multus interfaces. Leave both account IP fields blank to use the pod network. Switching layouts replaces workloads and drops calls. End calls first.

The split layout creates a single-replica Deployment and headless Service for each UE for peer DNS. It requires cluster DNS and enforcement of Kubernetes NetworkPolicy including UDP port ranges. Internal TCP 8081 through 8105 (as needed) and 8110 (MF) are unauthenticated. Network policies limit UE control to UE-A and MF access to the release. Check for broader additive policies before deploying. Lab UDP traffic uses ports 1024–65535 between peers, including ephemeral bootstrap sockets. In IMS mode the seven UDP ports per UE also accept external traffic. Restrict access to trusted IMS networks at the network boundary. Dashboard TLS covers browser access only.

Verify using `oc -n "$NS" get pods -l app.kubernetes.io/instance="$RELEASE" -o wide`. In split mode verify one distinct IP per UE. Direct calls resolve the peer at setup. Verify all IMS registrations after restarts.

**Phase 10 port check.** For every account allow SIP and both slots of each media stream. For example, UE-A uses UDP 5060, 5062–5067. A custom audio port of 6082 also reserves 6083. Check any RTCP allocation and confirm external routing for the second ports. The [call control guide](CALL-CONTROLS.md) lists slot assignments and tests.

## 1. Choose an image the cluster can pull

For the shared pod on TCP 30180, follow the [dedicated runbook](OCP-NODEPORT.md) from start to finish. The general examples below use a separate release named `pair` and a sample NodePort of 30080. For an existing lab, use its actual release name, namespace and allocated port.

Use the chart and image from the same tested run. See [release verification and mirroring](OCP-NODEPORT.md#2-select-a-verified-image) for restricted registries. Set REPO without a scheme or tag. Replace TAG with the chosen release tag if using another build.

```bash
export NS=your-project RELEASE=pair
export REPO=ghcr.io/ravvapavan/ims-ue-lab
export TAG=sha-9b87f174dcfcb8db76e1545ea2ad4080ed2ea233
oc login
oc whoami
oc project "$NS"
oc auth can-i create deployments.apps -n "$NS"
oc auth can-i create secrets -n "$NS"
```

For a private registry supply an existing namespace pull secret through `imagePullSecrets: [{name: registry-pull}]` in your private values. It is separate from the SIP password Secret. A local Docker login does not authenticate cluster workers. Confirm the registry, CA trust, image architecture and pull permissions with the cluster operator.

## 2. Select a dashboard access method

For [screen sharing](CONFERENCE.md#share-a-screen) use a trusted HTTPS dashboard or localhost. Allow WebSocket upgrades under `/media/`. The default Service and Route paths need no extra screen port. The dashboard login applies to all panels and ongoing shares. Budget additional bandwidth for one JPEG feed per active conference per viewing dashboard.

Use at least three UEs for [audio or video conferences](CONFERENCE.md). The host mixes one stream per guest in its own pod. Set `conference.maxParticipants` to 3–8 including the host. Review the [extra UDP ports and CPU requirements](CONFERENCE.md#ports-and-resources) before increasing capacity. Publishing a chart alone does not update your image. Verify the tag or commit before exposing a dashboard.

No Service, Route, TLS or dashboard login is enabled by default. To expose the dashboard choose one of these profiles. The only public target is UE-A on TCP 8080. Its backend proxies all other panels. Neither the MF nor SIP/RTP is exposed through this Service.

| Access | Values to enable | Browser address | Dashboard Secrets |
|---|---|---|---|
| Private | Leave defaults | Port-forward to localhost | None |
| HTTP NodePort | service.enabled and type NodePort | http://worker-address:30080 | None |
| HTTPS NodePort | NodePort plus service.tls | https://node-dns-name:30080 | TLS certificate and key |
| HTTP Route | route.enabled | http://assigned-host | None |
| HTTPS Route | route.enabled and route.tls.enabled | https://assigned-host | None for the router's edge certificate |
| HTTPS Route and HTTP Basic login | HTTPS Route plus dashboard.auth | https://assigned-host | Existing dashboard login Secret |

**Recommendation for a shared lab** — use an HTTPS Route with authentication. HTTP is for a controlled isolated network. Anyone who can reach a dashboard without authentication can control both UEs and view traces, drawings and media. Restrict access with cluster networking and firewalls. Browser camera, microphone and Web Audio require a secure context such as HTTPS or localhost. A plain node IP over HTTP can use the generated test pattern and call controls.

### Prepare the values files

Run from the repository root with NS, RELEASE and REPO set as above. Keep private values out of Git. Start in direct mode. Use the same access file when switching to IMS later.

```bash
umask 077
mkdir -p private
printf '%s\n' 'mode: direct' > private/direct.yaml
printf '%s\n' '{}' > private/access.yaml
# If required put imagePullSecrets in private/direct.yaml and private/ims.yaml.
```

Choose one of the following setups before installing. To revert to private access replace private/access.yaml with an empty YAML mapping and run the same Helm command. The browser address may change.

### Option A — NodePort without dashboard Secrets

```bash
cp deploy/nodeport.example.yaml private/access.yaml
```

The file contains the following non-secret settings.

```yaml
service:
  enabled: true
  type: NodePort
  port: 8080
  nodePort: 30080
```

The chart uses a fixed container target of 8080. Change service.port to adjust the Service port. Use a free nodePort permitted by the cluster. Set nodePort to 0 to let Kubernetes allocate one. After deployment, retrieve the port and use a worker address reachable from your browser. The pod IP is not the node address. Network administrators may need to permit inbound TCP on this port.

```bash
oc -n "$NS" get service "$RELEASE-ue"
oc -n "$NS" get service "$RELEASE-ue" -o jsonpath='{.spec.ports[0].nodePort}{"\n"}'
```

For **native HTTPS on NodePort**, create a TLS Secret in the same namespace from an approved PEM certificate chain and key. The certificate must cover the DNS name used in the browser. Keep both files outside the repository.

```bash
oc -n "$NS" create secret tls ue-dashboard-tls \
  --cert=/secure/path/fullchain.pem --key=/secure/path/private.key
```

Add the following under the existing service key, alongside nodePort. The application mounts the certificate on UE-A only.

```yaml
  tls:
    enabled: true
    existingSecret: ue-dashboard-tls
```

### Option B — OpenShift Route with optional HTTPS

For HTTPS using the OpenShift router's certificate and **no application Secret**, use the following as private/access.yaml. A Route creates a ClusterIP Service automatically when using the default service settings.

```yaml
route:
  enabled: true
  host: ""
  tls:
    enabled: true
```

For plain HTTP change route.tls.enabled to false. Omit host or leave it blank for automatic assignment. For a custom host, supply just the DNS name and ensure router DNS and certificate coverage. Edge TLS redirects HTTP to HTTPS. The router forwards HTTP to UE-A. Restrict direct access to the backend.

```bash
oc -n "$NS" get route "$RELEASE-ue"
HOST=$(oc -n "$NS" get route "$RELEASE-ue" -o jsonpath='{.spec.host}')
echo "https://$HOST/"
```

If service.tls.enabled and route.tls.enabled are both true, the chart selects TLS passthrough. The mounted certificate must then cover the Route host. Plain HTTP Routes cannot target a native TLS listener. NodePort and Route can coexist, but edge TLS alone **does not encrypt NodePort**. Prefer a single exposure method unless both are needed.

### Optional dashboard login

This is one shared HTTP Basic login for UE-A and UE-B, independent of SIP accounts. No credentials are built into the chart. To use authentication, create the Secret before deploying. The helper reads a username and a hidden password. Alternatively, provision keys `username` and `password` using your cluster's secret manager.

```bash
bash scripts/dashboard-secret.sh "$NS" ue-dashboard
```

Add this top-level block to private/access.yaml, or copy [the ready-made HTTPS Route with login](../deploy/route.example.yaml) to that path.

```yaml
dashboard:
  auth:
    enabled: true
    existingSecret: ue-dashboard
```

With auth disabled, no login Secret is referenced. With auth enabled Helm requires its name. Missing credentials prevent startup. The login protects pages, settings, both UE APIs, frames, JavaScript and media WebSocket handshakes. Use HTTPS before entering credentials. The dashboard does not provide per-user roles. A browser may cache HTTP Basic credentials, so close the private browsing session when finished. After rotating the Secret, restart the deployment. The SIP password Secret remains separate and is required only for IMS mode.

### Install and verify

```bash
helm upgrade --install "$RELEASE" charts/ue-lab -n "$NS" \
  --set-string image.repository="$REPO" --set-string image.tag="$TAG" -f private/direct.yaml -f private/access.yaml \
  --wait --timeout 5m
oc -n "$NS" get pods -l app.kubernetes.io/instance="$RELEASE"
```

Open the chosen URL. Only the default private option needs the following command.

```bash
oc -n "$NS" port-forward "deployment/$RELEASE-ue" 8105:8080
```

For a private lab open [localhost](http://127.0.0.1:8105/). Restart the port-forward after each pod replacement. For authenticated HTTPS, check the status endpoint without and then with credentials. Replace DASHBOARD_URL with your actual HTTPS URL without a trailing slash. The second command asks for the password interactively.

```bash
DASHBOARD_URL="https://$HOST"
curl -sS -o /dev/null -w '%{http_code}\n' "$DASHBOARD_URL/api/10001/status"
read -r -p "Dashboard username: " LOGIN
curl -sS -u "$LOGIN" -o /dev/null -w '%{http_code}\n' "$DASHBOARD_URL/api/10002/status"
```

Expect 401 and then 200 when authentication is enabled. Without it both status requests should return 200 without credentials. Check both call directions and try **Listen** to exercise WebSocket playback. Keep the original Host during proxying. The app accepts same-host HTTPS origins through edge TLS and rejects other origins. A 403 on the WebSocket can indicate a rewritten Host or Origin. The local smoke tests expect unauthenticated HTTP on localhost. Run them in a private test release, not on a shared deployment.

## 3. Configure external IMS

The **pod network** must reach the P-CSCF and the P-CSCF or media relay must have a working return route. A workstation that reaches IMS does not automatically give a pod that route. Confirm UDP ingress and egress, source NAT, node firewall, DNS and namespace network policies. OpenShift HTTP Routes do not carry SIP/UDP or RTP. If the network cannot route a pod IP, arrange an approved secondary network or bidirectional NAT with your administrator. A different advertised IP alone does not create forwarding. For a distinct pod IP per subscriber, use onePerPod and verify that NAT preserves the addresses required by IMS.

```bash
umask 077
cp deploy/ims.example.yaml private/ims.yaml
# Edit private/ims.yaml before installing. Quote every subscriber.
bash scripts/sip-secret.sh "$NS" ue-sip 2  # Replace 2 with ue.count
```

The helper prompts without echoing the passwords, writes temporary files with restricted permissions, applies the Secret and removes the files. Use an approved secret manager instead if required. Supply one key per account, starting with `UE_A_PASSWORD`, `UE_B_PASSWORD` and continuing through the configured count. Never put passwords in Helm values, ConfigMaps, shell history or Git. Helm stores release values in the cluster. The example IP and domain are placeholders.

| Setting in private/ims.yaml | What to supply |
|---|---|
| mode, existingSecret | `ims` and the existing Secret name |
| ims.domain | Home SIP domain without a URI scheme |
| ims.pcscf_ip, ims.pcscf_port | Reachable IPv4 or DNS name and SIP UDP port |
| ims.realm, ims.outbound_route | Leave blank unless required by the operator |
| ims.auto_register, ims.registration_expiry | Automatic registration and requested lifetime in seconds |
| ims.sketch | Start false. Enable only with compatible negotiated lab DC support |
| ims.dc_url, ims.dc_sha256 | Optional trusted whiteboard module and build hash. No tokens or embedded login |
| accounts.a through the selected count | Quoted subscriber, Digest auth_username, and four base ports plus three reserved second-call ports per UE |
| local_ip, advertised_ip under each account | Blank defaults to pod IPv4. Only bind an address assigned to the pod |
| image.tag, image.pullPolicy | Default latest and Always. Pin a commit tag for reproducibility |
| rolloutRevision | Change to replace the pod after a Secret or latest tag changes |

See [all chart defaults](../charts/ue-lab/values.yaml). Direct mode uses fixed local ports. The chart renders the IMS file and each UE file into one ConfigMap mounted read-only at /etc/ue-lab. Each UE receives only its own environment password. The mock MF reads the non-secret ConfigMap directly. It receives no SIP or dashboard passwords. The managed dashboard is read-only for settings so stale browser profiles cannot override the ConfigMap. Browser media and call controls remain enabled.

```bash
deploy_pair() {
  helm upgrade --install "$RELEASE" charts/ue-lab -n "$NS" \
    --set-string image.repository="$REPO" --set-string image.tag="$TAG" -f private/ims.yaml -f private/access.yaml --wait --timeout 5m
}
helm lint charts/ue-lab --strict --set-string image.repository="$REPO" --set-string image.tag="$TAG" -f private/ims.yaml -f private/access.yaml
deploy_pair
oc -n "$NS" rollout status "deployment/$RELEASE-ue"
# Reopen the selected dashboard URL. Restart port-forward only for private mode.
```

## 4. Change settings, rotate credentials and recover

- **ConfigMap update** — edit private/ims.yaml and run `deploy_pair` again. A checksum of the rendered files triggers pod replacement. Avoid manual edits to the generated ConfigMap. Helm can overwrite them. Editing settings does not require an image build.
- **Password rotation** — run the Secret helper again with the same name and count, then restart all UE deployments. The application reads passwords at process start.
- **New latest image** — Always checks the tag when a container starts. It does not monitor the registry. Restart the deployment or increment rolloutRevision and run `deploy_pair`. Use a commit tag to recover a specific image.
- **Availability** — Recreate prevents duplicate accounts during a rollout. Expect a brief outage and loss of any active call. No registration or drawing state persists across pod replacement.

```bash
oc -n "$NS" rollout restart deployment -l "app.kubernetes.io/instance=$RELEASE"
oc -n "$NS" rollout status "deployment/$RELEASE-ue"
helm history "$RELEASE" -n "$NS"
# Pick a known working revision, for example 1
helm rollback "$RELEASE" 1 -n "$NS" --wait
```

Helm rollback does not restore external Secret contents or an overwritten latest tag. To remove the deployment use `helm uninstall "$RELEASE" -n "$NS"`. The separately managed Secret remains.

## 5. Troubleshoot by layer

For a blank dashboard, compare [localhost, pod IP and NodePort](OCP-NODEPORT.md#5-verify-the-running-application) before changing any bindings. Set `ueTrace: true` for immediate UE console traces. See [log capture](OCP-NODEPORT.md#6-capture-sip-and-sdp). In split mode UE-B logs come from `deployment/$RELEASE-ue-b` with `-c ue-b`.

| Symptom | Check |
|---|---|
| ImagePullBackOff | Image path, architecture, pull secret and registry access |
| CreateContainerConfigError | Namespace, Secret name and every configured account key |
| CrashLoopBackOff | Container logs, DNS, YAML types, duplicate ports and invalid local_ip |
| Pod ready but registration failed | Readiness only checks local listeners. Check the dashboard SIP trace, 401/407 challenge, realm, auth user, expiry and final 200 OK |
| Registration works but no incoming call | Check advertised Contact, UDP return path, NAT lifetime and unique subscriber bindings |
| One-way audio/video | Inspect SDP addresses and ports, UAG relay policy and both RTP directions |
| No DC button | Check both registrations, Feature-Caps and sketch setting. The lab MF does not replace an operator DCSF |
| Lost dashboard | Check Service endpoints, Route admission and the node firewall. For private access, restart port-forward after each rollout |

Use `oc -n "$NS" logs "deployment/$RELEASE-ue" -c ue-a --tail=80` and select the deployment containing the desired container. The dashboard supplies the SIP trace. Avoid publishing raw logs or screenshots. Validate basic REGISTER and an audio call before testing video, DC and re-INVITE. External IMS requires UDP SIP Digest and compatible media. IMS AKA, IPsec and operator-controlled bootstrap allocation are outside this lab.
