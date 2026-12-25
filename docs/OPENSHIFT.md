# Helm deployment on OpenShift

Use Helm 3, oc and an authorized project. Run from the repository root. For an archive-only install, substitute the path to `ue-lab-0.1.0.tgz` for `charts/ue-lab` and use a copy of [the site values example](../deploy/ims.example.yaml). The lab runs as a single replica with three containers sharing one IPv4 network namespace. Each UE has a separate SIP registration, RTP sockets and local control port. The MF implements the existing lab bootstrap API.

```text
Browser → 127.0.0.1:8105 → oc port-forward → UE-A:8080 → UE-B:8081
                                                │          │
                                                └─ MF:8110 ┘
Pod IPv4 → UE-A SIP 5060, audio 5062, DC 5064, video 5066 → IMS
         → UE-B SIP 5070, audio 5072, DC 5074, video 5076 → IMS
```

The dashboard and mock MF bind to loopback. There is no public Service, ingress or Route. Only application UDP sockets use the pod IP in IMS mode. No privileged container, host networking, special SCC, storage claim or cluster-wide role is required by the chart. It requests non-root execution, a read-only root filesystem and no service account token. Use a separate release and different accounts for each additional pair. Scaling one release would duplicate registrations.

## 1. Choose an image the cluster can pull

Use a private registry, the approved project registry or the published GitHub package. For the supplied AMD64 image on x86-64 workers, load it on a connected workstation and push a copy to a registry you control. Substitute your own registry and project. Do not put a URL scheme or tag inside REPO.

```bash
export NS=your-project
export REPO=registry.example.org/your-project/ims-ue-lab
export RELEASE=pair
oc login
oc whoami
oc project "$NS"
oc auth can-i create deployments.apps -n "$NS"
oc auth can-i create secrets -n "$NS"
oc auth can-i create pods/portforward -n "$NS"
docker load -i ../ims-ue-lab-linux-amd64.tar.gz
docker login registry.example.org
docker tag ims-ue-lab:latest "$REPO:latest"
docker push "$REPO:latest"
```

If using an already published multi-architecture image, set REPO to that repository and skip loading and pushing. For a private registry supply an existing namespace pull secret through `imagePullSecrets: [{name: registry-pull}]` in your private values. It is separate from the SIP password Secret. A local Docker login does not authenticate cluster workers. Confirm the registry, CA trust, image architecture and pull permissions with the cluster operator.

## 2. First deploy without the P-CSCF

```bash
mkdir -p private
printf '%s\n' 'mode: direct' > private/direct.yaml
# Add imagePullSecrets to private/direct.yaml if needed.
helm upgrade --install "$RELEASE" charts/ue-lab -n "$NS" \
  --set-string image.repository="$REPO" -f private/direct.yaml --wait --timeout 5m
oc -n "$NS" get pods -l app.kubernetes.io/instance="$RELEASE"
oc -n "$NS" port-forward "deployment/$RELEASE-ue" 8105:8080
```

Keep forwarding active. If 8105 is occupied choose another local port. Open [the dashboard](http://127.0.0.1:8105/) from the machine running oc. In another terminal, run `LAB_PORT=8105 python3 smoke.py` against an idle direct deployment. Check both directions, RTP, DC and BYE. End all calls before upgrading. The port-forward exits when the pod is replaced. Restart it after each rollout.

## 3. Configure external IMS

The **pod network** must reach the P-CSCF and the P-CSCF or media relay must have a working return route. A workstation that reaches IMS does not automatically give a pod that route. Confirm UDP ingress and egress, source NAT, node firewall, DNS and namespace network policies. OpenShift HTTP Routes do not carry SIP/UDP or RTP. If the network cannot route a pod IP, arrange an approved secondary network or bidirectional NAT with your administrator. A different advertised IP alone does not create forwarding. An operator that requires a distinct IP per subscriber needs a different deployment topology.

```bash
umask 077
cp deploy/ims.example.yaml private/ims.yaml
# Edit private/ims.yaml before installing. Keep both subscribers quoted.
bash scripts/sip-secret.sh "$NS" ue-sip
```

The helper prompts without echoing the passwords, writes temporary files with restricted permissions, applies the Secret and removes the files. Use an approved secret manager instead if required. Existing Secrets must provide keys `UE_A_PASSWORD` and `UE_B_PASSWORD`. Never put passwords in Helm values, ConfigMaps, shell history or Git. Helm stores release values in the cluster. The example IP and domain are placeholders.

| Setting in private/ims.yaml | What to supply |
|---|---|
| mode, existingSecret | `ims` and the existing Secret name |
| ims.domain | Home SIP domain without a URI scheme |
| ims.pcscf_ip, ims.pcscf_port | Reachable IPv4 or DNS name and SIP UDP port |
| ims.realm, ims.outbound_route | Leave blank unless required by the operator |
| ims.auto_register, ims.registration_expiry | Automatic registration and requested lifetime in seconds |
| ims.sketch | Start false. Enable only with compatible negotiated lab DC support |
| ims.dc_url, ims.dc_sha256 | Optional trusted whiteboard module and build hash. No tokens or embedded login |
| accounts.a and accounts.b | Quoted subscriber, Digest auth_username, and four distinct UDP ports per UE |
| local_ip, advertised_ip under each account | Blank defaults to pod IPv4. Only bind an address assigned to the pod |
| image.tag, image.pullPolicy | Default latest and Always. Pin a commit tag for reproducibility |
| rolloutRevision | Change to replace the pod after a Secret or latest tag changes |

See [all chart defaults](../charts/ue-lab/values.yaml). Direct mode uses fixed local ports. The chart renders the three configuration files into one ConfigMap mounted read-only at /etc/ue-lab. Each UE receives only its own environment password. The mock MF gets neither password. The managed dashboard is read-only for settings so stale browser profiles cannot override the ConfigMap. Browser media and call controls remain enabled.

```bash
deploy_pair() {
  helm upgrade --install "$RELEASE" charts/ue-lab -n "$NS" \
    --set-string image.repository="$REPO" -f private/ims.yaml --wait --timeout 5m
}
helm lint charts/ue-lab --strict --set-string image.repository="$REPO" -f private/ims.yaml
deploy_pair
oc -n "$NS" rollout status "deployment/$RELEASE-ue"
oc -n "$NS" port-forward "deployment/$RELEASE-ue" 8105:8080
```

## 4. Change settings, rotate credentials and recover

- **ConfigMap update** — edit private/ims.yaml and run `deploy_pair` again. A checksum of the rendered files triggers pod replacement. Avoid manual edits to the generated ConfigMap. Helm can overwrite them. Editing settings does not require an image build.
- **Password rotation** — run the Secret helper again with the same name, then restart the deployment. The application reads passwords at process start.
- **New latest image** — Always checks the tag when a container starts. It does not monitor the registry. Restart the deployment or increment rolloutRevision and run `deploy_pair`. Use a commit tag to recover a specific image.
- **Availability** — Recreate prevents duplicate accounts during a rollout. Expect a brief outage and loss of any active call. No registration or drawing state persists across pod replacement.

```bash
oc -n "$NS" rollout restart "deployment/$RELEASE-ue"
oc -n "$NS" rollout status "deployment/$RELEASE-ue"
helm history "$RELEASE" -n "$NS"
# Pick a known working revision, for example 1
helm rollback "$RELEASE" 1 -n "$NS" --wait
```

Helm rollback does not restore external Secret contents or an overwritten latest tag. To remove the deployment use `helm uninstall "$RELEASE" -n "$NS"`. The separately managed Secret remains.

## 5. Troubleshoot by layer

| Symptom | Check |
|---|---|
| ImagePullBackOff | Image path, architecture, pull secret and registry access |
| CreateContainerConfigError | Namespace, Secret name and both key names |
| CrashLoopBackOff | Container logs, DNS, YAML types, duplicate ports and invalid local_ip |
| Pod ready but registration failed | Readiness only checks the three local listeners. Check the dashboard SIP trace, 401/407 challenge, realm, auth user, expiry and final 200 OK |
| Registration works but no incoming call | Check advertised Contact, UDP return path, NAT lifetime and unique subscriber bindings |
| One-way audio/video | Inspect SDP addresses and ports, UAG relay policy and both RTP directions |
| No DC button | Check both registrations, Feature-Caps and sketch setting. The lab MF does not replace an operator DCSF |
| Lost dashboard | Restart port-forward after a rollout and confirm port-forward RBAC |

Use `oc -n "$NS" logs "deployment/$RELEASE-ue" -c ue-a --tail=80` and repeat for ue-b and mf. The dashboard supplies the SIP trace. Avoid publishing raw logs or screenshots. Validate basic REGISTER and an audio call before testing video, DC and re-INVITE. External IMS requires UDP SIP Digest and compatible media. IMS AKA, IPsec and operator-controlled bootstrap allocation are outside this lab.
