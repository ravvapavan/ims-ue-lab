# Two IMS UEs on OpenShift with HTTP NodePort

This procedure deploys UE-A with the mock MF and UE-B in a separate pod. Each UE gets a dynamic pod IP. One dashboard controls both UEs over HTTP on TCP 30080. No Route, TLS certificate, dashboard login or port forwarding is required. SIP Digest still requires the ue-sip Secret.

**Restrict TCP 30080 to trusted lab clients before installation.** Anyone who can reach it can control both UEs. HTTP traffic is unencrypted. Use generated media for testing because remote HTTP generally blocks browser camera, microphone and screen capture.

## 1. Connect to the project

Run these commands in Bash from the extracted bundle or repository root with Helm 3 and oc installed. Use your cluster's login command and substitute an authorized project name. For a new project, run `oc new-project ims-ue-lab` only if authorized.

```bash
oc login
oc whoami
export NS=ims-ue-lab
export RELEASE=lab
oc project "$NS"
helm version
for resource in deployments.apps services configmaps secrets networkpolicies.networking.k8s.io; do
  oc auth can-i create "$resource" -n "$NS"
done
```

Confirm permissions to manage these resources, cluster DNS and enforced NetworkPolicies. Check that workers can pull the image. If needed, use an approved mirror and add a top-level `imagePullSecrets: [{name: registry-credentials}]` referencing an existing pull Secret.

## 2. Prepare site values

Copy the templates once. The commands preserve existing private copies.

```bash
umask 077
mkdir -p private
cp -n deploy/ims-two-ues.yaml private/ims-two-ues.yaml
cp -n deploy/nodeport-http.yaml private/nodeport-http.yaml
vi private/ims-two-ues.yaml
```

Replace ims.example.org, 192.0.2.10 and the P-CSCF port with your IMS domain and reachable UDP endpoint. Replace both quoted subscriber numbers and auth_username values with the provisioned identities. Keep passwords out of YAML and Git. Leave local_ip and advertised_ip blank for pod addressing. Leave sketch disabled for the first voice test.

Check that the P-CSCF and media relay can reach the advertised pod addresses. NodePort carries only dashboard TCP. Allow bidirectional SIP UDP 5060 and 5070, plus media UDP 5062–5067 and 5072–5077 for these defaults. Preserve internal peer and mock MF traffic including ephemeral UDP. If pod IPs are hidden by NAT, arrange return routing with the network team.

If 30080 is occupied or outside the permitted range, edit private/nodeport-http.yaml and choose an allowed free port or set nodePort to 0 for automatic allocation.

## 3. Create the two SIP credentials

Confirm the target namespace first. The helper prompts for UE-A then UE-B and creates or updates ue-sip. Use a unique Secret name in both the command and existingSecret if another lab owns ue-sip.

```bash
bash scripts/sip-secret.sh "$NS" ue-sip 2
oc -n "$NS" describe secret ue-sip
```

Verify that UE_A_PASSWORD and UE_B_PASSWORD appear. No dashboard Secret is needed.

## 4. Validate and install

Run in the same Bash session. Stop on any validation error. The server dry run is intended for the initial deployment.

```bash
values=(-f private/ims-two-ues.yaml -f private/nodeport-http.yaml)
helm lint charts/ue-lab --strict "${values[@]}"
helm template "$RELEASE" charts/ue-lab -n "$NS" "${values[@]}" > private/rendered.yaml
oc -n "$NS" apply --dry-run=server -f private/rendered.yaml
```

```bash
helm upgrade --install "$RELEASE" charts/ue-lab -n "$NS" \
  "${values[@]}" --wait --timeout 10m
helm status "$RELEASE" -n "$NS"
oc -n "$NS" get pods -o wide -l "app.kubernetes.io/instance=$RELEASE"
oc -n "$NS" get svc "$RELEASE-ue"
```

Expect two pod IPs, UE-A ready 2/2 and UE-B ready 1/1. The dashboard Service should show 8080:30080/TCP when using the default port.

## 5. Open the dashboard and verify registration

Use a reachable worker address supplied by the cluster team. Replace the example address below.

```bash
NODE_IP=192.0.2.20
PORT=$(oc -n "$NS" get svc "$RELEASE-ue" -o jsonpath='{.spec.ports[0].nodePort}')
echo "http://$NODE_IP:$PORT/"
oc -n "$NS" logs deployment/"$RELEASE-ue" -c ue-a --tail=100
oc -n "$NS" logs deployment/"$RELEASE-ue-b" -c ue-b --tail=100
```

Open the printed URL from the trusted lab network. Confirm both UEs show registered. A first 401 challenge is normal for Digest. Look for a successful REGISTER response (200 OK) for each account. Dial UE-B's configured subscriber from UE-A, answer and check two-way generated audio. Repeat in reverse.

If the dashboard times out, check worker reachability, firewall and the assigned port. For repeated 401 responses, check the username, realm and SIP password. For one-way media, check SDP addresses and UAG return routing. For pending pods or image errors, inspect `oc -n "$NS" describe pod POD_NAME`.

## 6. Update or remove the lab

End calls before replacing pods. Edit the private values and repeat the Helm upgrade command in step 4. For password rotation, repeat step 3 and increment rolloutRevision in the private IMS file before upgrading. The same revision change forces a fresh pull of latest. No image rebuild is needed for configuration changes.

To remove the release, run `helm uninstall "$RELEASE" -n "$NS"`. The separately managed SIP Secret remains in the namespace.

## SIP and SDP logs for a shared pod

Use the actual Helm release name from `helm list -n ims-ue-lab`. These examples use ims-ue-lab for both the namespace and release. For release lab, set RELEASE=lab.

To retrieve the most recent 60 events per focused UE call on the HTTP dashboard, run this before restarting pods. This also works on image 654030a. The helper needs oc exec permission and writes a private file on the machine running oc.

```bash
export NS=ims-ue-lab RELEASE=ims-ue-lab
bash scripts/export-ue-logs.sh "$NS" "$RELEASE"
```

For continuous logging, build and deploy the updated image and chart with your existing site values. The old image does not implement console tracing. The new chart sets ueTrace to true by default. To disable it set ueTrace to false and upgrade the release. In Compose use UE_TRACE=false on each UE.

```bash
umask 077
oc -n "$NS" logs -f "deployment/$RELEASE-ue" --all-containers=true --prefix=true --timestamps=true --tail=-1 | tee "ue-trace-$(date +%Y%m%d-%H%M%S).log"
```

Use -c ue-a or -c ue-b instead of --all-containers=true for a single UE. Stop with Ctrl+C. Reconnect after a rollout. For a previous container on the same pod use oc logs with -p and the individual container name.

TX and RX show application UDP endpoints before any external NAT. Check the REGISTER and INVITE destinations against the P-CSCF. SIP headers, SDP, bootstrap events and call errors are included. This is an application trace, not a packet capture. Authentication headers are masked. Treat traces as sensitive because subscriber identities, IPs and call metadata remain visible. Restrict access to cluster logs and keep exports out of Git.
