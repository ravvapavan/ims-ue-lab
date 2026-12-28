# Phase 9 · Provisioning and destination dialing

Version 0.11.0 runs 2–26 UEs per release, keyed A through Z. The default is two. The count controls generated resources at installation or upgrade time. It does not create accounts in the operator IMS database. The upper limit comes from the account key format. Validate CPU, memory, media throughput and dashboard response time before increasing the count. The functional tests use four UEs.

## Try four UEs on a workstation

From the repository root, use Python 3 and Docker Compose v2 with inline config content support. Choose an unused local port. The generated file contains only disposable settings and is ignored by Git.

```bash
mkdir -p private
python3 scripts/local-ues.py 4 > private/four.json
export LAB_PORT=8130
docker compose -p lab-four --project-directory "$PWD" -f private/four.json up -d --build
```

Open [the dashboard](http://127.0.0.1:8130/). This direct lab has four separate UE containers and a mock media function. To test Digest registration with the local mock proxy, stop this lab, regenerate the file with `python3 scripts/local-ues.py 4 --mock-ims > private/four.json` and run the same Compose command. Use the following to stop the project.

```bash
docker compose -p lab-four --project-directory "$PWD" -f private/four.json down
```

The generated lab has read-only network settings. The original `docker compose up -d --build` remains a two-UE lab with editable settings. Neither Compose option reads Helm values.

## Place calls

1. On UE-C, enter `10002` under **Destination number**. Choose an audio, video or DC call type and click **Call 10002**.
2. Answer on UE-B. Its call details show the remote number. Try DTMF or a video upgrade.
3. While C and B are connected, call `10004` from UE-A. Answer on UE-D. End either call and confirm the other stays connected.
4. For an external IMS test, register a UE with an authorized P-CSCF and enter a permitted destination. Use 1–32 digits with an optional leading plus. Enter a number only. The UE constructs `sip:<number>@<configured-domain>` and uses the existing IMS routing and authentication. A successful registration alone does not guarantee external routing or codec compatibility.

Direct mode accepts provisioned lab numbers only. The mock proxy returns 404 for unknown destinations and does not forward them externally. Self-dialing and malformed numbers are rejected. Each UE accepts [two call dialogs](CALL-CONTROLS.md), with one active media path or [a configurable 3–8 participant audio or video conference with a shared whiteboard](CONFERENCE.md). Unsolicited third calls receive a busy response. Additional guests join by host invitation. In-call [DTMF](DTMF.md) uses a separate control. The lab bootstrap and whiteboard require compatible lab peers.

## Configure Helm

Copy [the four-UE override](../deploy/four-ues.example.yaml) or add this block to your private site values.

```yaml
ue:
  count: 4
  deploymentMode: onePerPod
```

| Panel | Default subscriber | SIP / audio / ADC / video UDP | IMS Secret key |
|---|---|---|---|
| A | 10001 | 5060 / 5062 / 5064 / 5066 | UE_A_PASSWORD |
| B | 10002 | 5070 / 5072 / 5074 / 5076 | UE_B_PASSWORD |
| C | 10003 | 5080 / 5082 / 5084 / 5086 | UE_C_PASSWORD |
| D | 10004 | 5090 / 5092 / 5094 / 5096 | UE_D_PASSWORD |

For the second call, add one to each listed audio, ADC and video port. SIP uses the same port for both calls. Reserve all seven UDP ports per UE within a pod. The same pattern continues through UE-Z. The chart creates accounts only up to the selected count. A and B retain the original defaults in values.yaml. C and later accounts use generated settings. Supply overrides by lowercase letter. For example, for a third IMS subscriber with a different Digest identity, merge the following into your site file.

```yaml
accounts:
  c:
    subscriber: "0012345"
    auth_username: "0012345@ims.example.org"
    sip_port: 6080
    audio_port: 6082
    adc_port: 6084
    video_port: 6086
```

Quote numbers to preserve leading zeros. Set both subscriber and auth_username explicitly for custom IMS accounts. Direct mode uses the configured numbers and fixed per-panel UDP ports. IMS mode uses the account ports. Each pod needs distinct UDP sockets. Choose `sharedPod` for a common IP or `onePerPod` for separate pod IPs. See the [network and exposure guide](OPENSHIFT.md#choose-the-ue-ip-layout).

For IMS, create every subscriber in the target IMS system first. Set `mode: ims`, `existingSecret: ue-sip` and the IMS connection details in your private file. The helper prompts for all passwords in order and updates the named Secret. Match the last argument to ue.count. Skip this step for direct mode.

```bash
bash scripts/sip-secret.sh "$NS" ue-sip 4
```

Using the variables and access profile from the [OpenShift runbook](OPENSHIFT.md), apply your values. Set `TAG` to the verified commit tag from that guide. The command stops if TAG is unset or empty.

```bash
helm upgrade --install "$RELEASE" charts/ue-lab -n "$NS" \
  --set-string image.repository="$REPO" --set-string image.tag="${TAG:?Set the verified image tag}" \
  -f private/ims.yaml -f private/access.yaml --wait --timeout 5m
oc -n "$NS" get pods -l app.kubernetes.io/instance="$RELEASE" -o wide
```

End active calls before scaling. Change ue.count, update the Secret if necessary and repeat the Helm upgrade. The ConfigMap checksum triggers replacement. Refresh the dashboard and verify the panel count and each registration. No image rebuild is required to change the count. The helper writes all passwords, so retain credentials for existing subscribers. For credential-only rotation also change rolloutRevision.

## API and verification

`GET /ues` returns the provisioned panel IDs. The IDs begin at 10001 and remain stable when subscriber numbers change. Use the ID to select the caller and the actual subscriber number as the destination.

```bash
curl -fsS http://127.0.0.1:8130/ues
curl -fsS -H 'Content-Type: application/json' \
  -d '{"destination":"10002","mode":"audio"}' \
  http://127.0.0.1:8130/api/10003/call
```

Omitting destination preserves the legacy default. A calls B and other panels call A. The status response includes `party` during calls. Inspect the SIP trace for the Request-URI, proxy challenge and final response.

Against an idle four-UE fixture with default numbers, run `LAB_PORT=8130 python3 tests/multi.py`. For the optional Playwright test use `LAB_URL=http://127.0.0.1:8130 python3 tests/multi_ui.py` after the [browser setup](DTMF.md#regression-tests). The CI chart job runs four-account simulations for direct and mock IMS in both pod layouts. The existing two-UE jobs continue to check media and DC transitions. Docker simulations do not enforce Kubernetes NetworkPolicy or verify operator IMS connectivity.
