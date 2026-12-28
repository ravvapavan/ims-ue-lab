# IMS UE Lab

[Deploy or upgrade two IMS UEs in one pod on HTTP NodePort 30180](docs/OCP-NODEPORT.md). SIP Digest still requires a Secret.

Configurable Python SIP endpoints for testing calls, H.264 video and IMS Data Channel experiments without a 5G core. Start with the browser dashboard, inspect SIP/SDP traces and change media during a call. The lab supports direct peers, a local Digest proxy and a configurable IPv4 UDP P-CSCF. A local mock media function supplies bootstrap associations. Operator IMS interoperability is unverified.

**Moving to another workstation?** Start with the [handoff and publication guide](docs/HANDOFF.md). For OpenShift, follow the [Helm runbook](docs/OPENSHIFT.md). Run commands from the repository root. Do not commit site settings, login credentials, captures or exported images.

## Phase 16 · Conference screen sharing

Any participant can select **Share screen** during an audio or video conference. Choose a tab, window or display in the browser. Everyone on the dashboard sees the presentation separately from the camera grid and shared whiteboard. Select **Stop screen sharing** on the presenting panel before another participant takes over.

Use localhost or a trusted HTTPS dashboard. Screen sharing uses an independent dashboard WebSocket. It requires no additional SIP negotiation, camera, Data Channel or UDP port. External SIP clients receive only the negotiated call media. [Instructions, privacy and browser tests](docs/CONFERENCE.md#share-a-screen).

## Phase 15 · Multi-party audio, video and shared whiteboard

Any UE can host 3–8 participants, including itself. Set both fields in [values.yaml](charts/ue-lab/values.yaml) for a five-person lab.

```yaml
ue:
  count: 5
conference:
  maxParticipants: 5
```

Merge two calls, then use **Invite participant** on the host to add each new guest. **Share whiteboard** works before or after invitations. Late joiners receive the existing shared drawing. See the [walkthrough, port allocation and tests](docs/CONFERENCE.md) and [four-UE example](deploy/four-ues.example.yaml). The defaults remain two provisioned UEs and a three-person conference limit.

## Phase 14 · Shared conference whiteboard

Start at least three lab UEs and merge two audio or two video calls. On the host panel select **Share whiteboard**. All participants can draw simultaneously, watch strokes arrive before pointer release and **Clear for everyone**. The board stays open when the host adds or removes video. **Stop sharing** discards the shared canvas and keeps the conference running.

The host uses a separate Sketch Data Channel with each guest. Private sketches stay separate. This requires compatible lab UEs and the bootstrap media function. [Walkthrough, configuration, protocol and tests](docs/CONFERENCE.md#share-a-whiteboard).

## Phase 13 · Switch an ongoing conference between audio and video

On the host panel, select **Upgrade to video** during a merged audio conference. Once all guests accept video, each participant sees everyone else. Select **Downgrade to audio** to stop video while the same three people keep talking. The host retains the roster, mute settings, audio mixer and existing per-call Data Channels. All UEs can host. [Instructions, SIP behavior, failure handling and tests](docs/CONFERENCE.md#change-media-during-a-conference).

## Phase 12 · Three-party video conferencing

Start at least three UEs. Choose **Video + audio** for the first call and again under **Add call**. Once the second guest answers, select **Merge video calls**. Each panel shows the other two participants side by side. Use the built-in pattern or **Start camera**. The host manages the roster and mixes both media streams locally. For audio only, choose **Audio only** for both calls. [Setup, participant views and tests](docs/CONFERENCE.md).

## Phase 11 · Three-party audio conferencing

Any UE with one active and one held audio call can select **Merge calls**. The host mixes audio locally, displays all three participants and can mute, remove, split or end the calls. Guests can leave independently. Start with at least three subscribers. [Conference setup, controls, mixing and integration tests](docs/CONFERENCE.md).

## Phase 10 · Hold, waiting and call swapping

Each UE can manage two separate calls through its dashboard panel. During a call, use **Hold** or **Resume**. Expand **Add call** to dial another participant. When another call arrives, select **Hold & answer** or **Reject waiting**. **Swap calls** switches the active party without merging the calls.

Use at least three subscribers to test a second call. The simulator reserves the UDP port immediately above each configured audio, application DC and video port. Update custom network mappings before deployment. [Walkthrough, SIP behavior, ports and API](docs/CALL-CONTROLS.md).

## Phase 9 · Multi-UE provisioning and dialing

Set `ue.count` in [values.yaml](charts/ue-lab/values.yaml) to create 2–26 panels. The default is two. Use [the four-UE configuration](deploy/four-ues.example.yaml) for separate pod IPs or choose `sharedPod`. Each idle panel has a **Destination number** field. Direct mode dials other lab subscribers. Registered IMS UEs can also dial external numbers through the P-CSCF.

[Provisioning guide, local Compose commands, API and tests](docs/PROVISIONING.md)

## Phase 8 · In-call DTMF

During a connected audio or video call, expand **DTMF keypad** on either panel. Press a key to send immediately or enter a sequence such as `1123#` and select **Send**. Check **Received DTMF** on the other panel. [DTMF guide, HTTP API and tests](docs/DTMF.md).

Version 0.3.0 also supports [shared or separate UE pod IPs](docs/OPENSHIFT.md#choose-the-ue-ip-layout) in the same chart. Both layouts support the configurable UE count.

## OpenShift dashboard access

Version 0.2.0 adds [NodePort, OpenShift Route and optional authentication](docs/OPENSHIFT.md#2-select-a-dashboard-access-method). The default stays private. Use the new image and chart together. The dashboard login and HTTPS are separate switches.

| Goal | Helm values |
|---|---|
| HTTP NodePort without login | [NodePort example](deploy/nodeport.example.yaml) |
| HTTPS Route without a dashboard Secret | `route.enabled=true` and `route.tls.enabled=true` |
| HTTPS Route with login | [Route example](deploy/route.example.yaml) and `bash scripts/dashboard-secret.sh "$NS" ue-dashboard` |
| Native HTTPS NodePort | Add `service.tls.enabled=true` and `service.tls.existingSecret` to the NodePort settings |

For shared labs use HTTPS, authentication and network restrictions. The OpenShift router can supply its default edge certificate. The dashboard Secret is separate from SIP credentials. HTTP alone does not support browser device capture on remote addresses.

## Quick start

With Docker Compose v2 and Docker running, start a direct lab.

```bash
docker compose -p ue-lab-demo up -d --build
docker compose -p ue-lab-demo ps
```

Open [the dashboard](http://127.0.0.1:8092/). Select **Audio only** on A, call B and answer. Select **Enable DC**, then **Open whiteboard**. Draw a stroke, start video on B, stop it on A and check that the drawing stays. The pattern and silence are the defaults. Camera, microphone and playback are opt-in. End the call before running tests.

```bash
LAB_PORT=8092 python3 smoke.py
LAB_PORT=8092 python3 tests/midcall.py
docker compose -p ue-lab-demo down
```

## Configuration choices

| Run mode | Settings source | Apply a change |
|---|---|---|
| Local development | Built-in examples, then browser profile in Docker volume | Save while both UEs are idle |
| Portable image | Three mounted YAML files and environment passwords | Recreate containers using `--no-build` |
| OpenShift | Chart values rendered to a ConfigMap and a separate pre-existing Secret | Helm upgrade or restart after credential rotation |

Managed profiles show read-only network settings in the browser. Media and call controls stay available. The regular local GUI can persist unencrypted lab passwords. Keep unauthenticated local deployments on loopback.

## Automatic GHCR publishing

Push to `main` to start [IMS UE integration](.github/workflows/test.yml). The direct Compose, IMS proxy, browser and chart jobs must all pass. The browser job rotates conference hosts and the chart job verifies multi-party audio mixing, H.264 composition and Data Channel drawing. The two Compose jobs include synthetic live media tests. Pull requests and other branches only run tests. No workstation release script is required.

The [reusable release workflow](.github/workflows/image.yml) uses the built-in GitHub token with package write access to publish Linux AMD64 and ARM64 as `ghcr.io/<owner>/<repo>:sha-<full-commit>`. It runs [release checks](scripts/verify-release.sh) before promoting the digest to `latest` if the tested commit is still the head of main. The run also provides the Helm chart artifact. If tests fail, publishing is skipped. For a manual retry use `gh workflow run test.yml --ref main`, which runs the same test gate.

### Verify a published image

For an end-to-end example, use the [verified release and Artifactory transfer procedure](docs/OCP-NODEPORT.md#2-select-a-verified-image). After deployment, check [the running image and dashboard APIs](docs/OCP-NODEPORT.md#5-verify-the-running-application) and [capture SIP and SDP](docs/OCP-NODEPORT.md#6-capture-sip-and-sdp).

Open the Actions run for the intended commit and read **Image verification** in the job summary. For both Linux AMD64 and ARM64 the workflow starts the published platform image by digest, checks the OCI revision against the tested Git SHA, compares `trace_log.py`, `lab.py` and `index.html` with the checkout, imports the logger, and requests `/ues` on the container IP. The test sets `BIND=127.0.0.1` and `DASHBOARD_BIND=0.0.0.0` and expects two internal UE IDs. External IMS and OCP connectivity still need site testing.

A failed platform check blocks promotion. A newer main commit skips promotion. After promotion, each GHCR tag must resolve to the build index digest within five checks spaced five seconds apart. A persistent mismatch fails the release. A failed post-publish check does not roll back a tag. Tags can change later, so pin the verified index digest for transfers.

From the repository root, check the current remote main and compare both top-level Digest lines with the Actions summary before copying to Artifactory.

```bash
IMAGE=ghcr.io/ravvapavan/ims-ue-lab
SHA=$(git ls-remote --exit-code origin refs/heads/main | cut -f1)
docker buildx imagetools inspect "$IMAGE:sha-$SHA"
docker buildx imagetools inspect "$IMAGE:latest"
```

For a deployment, set `DIGEST` to the verified sha256 value in the summary and run `docker pull "$IMAGE@$DIGEST"`. Check the local image revision with `docker image inspect "$IMAGE@$DIGEST" --format '{{index .Config.Labels "org.opencontainers.image.revision"}}'`. Platform digests and mirrored registry digests can differ from the GHCR index. In OCP verify the packaged logger with `oc -n ims-ue-lab exec deployment/ims-ue-lab-ue -c ue-a -- python -c 'import trace_log; print(trace_log.__file__)'`. Adjust the deployment name to your release.

If GHCR denies the push, check Actions permissions and whether the existing package grants the repository write access. Public repository and package visibility are independent. Publishing does not restart an OpenShift deployment. See the [rollout instructions](docs/OPENSHIFT.md#4-change-settings-rotate-credentials-and-recover).

## Repository map

| Directory | Contents |
|---|---|
| [app](app/) | Python UEs, SIP, media, bootstrap MF, browser and sample JS |
| [config](config/) | Public example configuration. Copy before adapting |
| [charts/ue-lab](charts/ue-lab/) | Self-contained Helm chart for the UE deployment |
| [deploy](deploy/) | Example IMS values for Helm |
| [scripts](scripts/) | Secret creation and chart validation |
| [tests](tests/) | Test proxy, integration, media and shared-pod tests |
| [.github/workflows](.github/workflows/) | CI and automatic multi-architecture GHCR releases from main |
| [docs](docs/) | [Transfer](docs/HANDOFF.md), [OpenShift](docs/OPENSHIFT.md), [media and field reference](docs/IMS.md), [architecture](docs/IMPLEMENTATION.md), [local development](docs/LOCAL.md) |

## Scope

The UE sends PCMA audio and H.264 RTP. The lab negotiates bootstrap streams 0/10 and whiteboard stream 1000 over DTLS/SCTP. All UEs support in-dialog re-INVITE. The local MF uses a private control API. The sample is an adapted JavaScript module. This project provides neither a 5G access network nor complete 3GPP conformance, IMS AKA, IPsec, carrier media anchoring or DCSF integration. Use only disposable accounts in an authorized, isolated environment. Dashboard login is optional, RTP is unencrypted and imported application code executes in the dashboard origin.

Released under [Apache-2.0](LICENSE). Preserve [NOTICE](NOTICE) and third-party attribution when redistributing. Review the terms of bundled runtime dependencies before publishing a container image.
