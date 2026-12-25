# IMS UE Lab

Two Python SIP endpoints for testing calls, H.264 video and IMS Data Channel experiments without a 5G core. Start with the browser dashboard, inspect SIP/SDP traces and change media during a call. The lab supports direct peers, a local Digest proxy and a configurable IPv4 UDP P-CSCF. A local mock media function supplies bootstrap associations. Operator IMS interoperability is unverified.

**Moving to another workstation?** Start with the [handoff and publication guide](docs/HANDOFF.md). For OpenShift, follow the [Helm runbook](docs/OPENSHIFT.md). Run commands from the repository root. Do not commit site settings, login credentials, captures or exported images.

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

Managed profiles show read-only network settings in the browser. Media and call controls stay available. The regular local GUI can persist unencrypted lab passwords. Keep the dashboard on loopback.

## Repository map

| Directory | Contents |
|---|---|
| [app](app/) | Python UEs, SIP, media, bootstrap MF, browser and sample JS |
| [config](config/) | Public example configuration. Copy before adapting |
| [charts/ue-lab](charts/ue-lab/) | Self-contained Helm chart for the UE pair |
| [deploy](deploy/) | Example IMS values for Helm |
| [scripts](scripts/) | Secret creation and chart validation |
| [tests](tests/) | Test proxy, integration, media and shared-pod tests |
| [.github/workflows](.github/workflows/) | CI and manual multi-architecture image release |
| [docs](docs/) | [Transfer](docs/HANDOFF.md), [OpenShift](docs/OPENSHIFT.md), [media and field reference](docs/IMS.md), [architecture](docs/IMPLEMENTATION.md), [local development](docs/LOCAL.md) |

## Scope

The UE sends PCMA audio and H.264 RTP. The lab negotiates bootstrap streams 0/10 and whiteboard stream 1000 over DTLS/SCTP. Both UEs support in-dialog re-INVITE. The local MF uses a private control API. The sample is an adapted JavaScript module. This project provides neither a 5G access network nor complete 3GPP conformance, IMS AKA, IPsec, carrier media anchoring or DCSF integration. Use only disposable accounts in an authorized, isolated environment. The dashboard has no authentication, RTP is unencrypted and imported application code executes in the dashboard origin.

Released under [Apache-2.0](LICENSE). Preserve [NOTICE](NOTICE) and third-party attribution when redistributing. Review the terms of bundled runtime dependencies before publishing a container image.
