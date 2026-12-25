# Two-UE IMS Data Channel implementation guide

See [Multi-party audio, video, live mode changes and shared drawing](CONFERENCE.md) for local mixing and participant controls. See [Phase 10 call controls](CALL-CONTROLS.md) for hold, call waiting and swapping. DTMF targets the selected active call. Hold clears pending digits.


For Phase 9, see [multi-UE provisioning and destination dialing](PROVISIONING.md). Two-UE examples below use the default pair.


[Mid-call video switching](IMS.md#start-or-stop-video-during-a-call) is implemented in the direct and proxy labs. The audio, bootstrap, whiteboard and video tasks have separate lifetimes.

**Update** — [IMS setup](IMS.md) documents the implemented registration and proxy subset. The broader IMS architecture below remains a target.

**Status** · Design and acceptance criteria for the next implementation. The current Docker lab is a working transport prototype. This document does not certify IMS interoperability.

**First target** · UE-A (10001) and UE-B (10002) establish a PCMA call, each retrieves a trusted whiteboard application from its own network, then the applications negotiate a peer data channel and exchange strokes. Either user can close the application while voice continues.

## 1. Run the current baseline

From the repository root, use Docker Compose v2 and Python 3.

```bash
export LAB_PORT=8092
docker compose -p ue-bdc config -q
docker compose -p ue-bdc up -d --build
docker compose -p ue-bdc ps
```

Open [the dashboard](http://127.0.0.1:8092). Choose **Audio + bootstrap DC + whiteboard**, call 10002, answer on B, wait for both panels to say **Ready to draw**, then drag and release on each canvas. Check that the other panel receives each stroke. Expand the trace to distinguish SIP messages from the local bootstrap API. End the call before running the automated test.

```bash
LAB_PORT=8092 python3 smoke.py
docker compose -p ue-bdc logs --tail 80
# Stop only this project when finished
docker compose -p ue-bdc down
```

The test resets both UEs. Do not run it during a manual call. The earlier project on 8090 may still be running. The native Python fallback in [README.md](../README.md) uses different ports.

### What currently traverses the network

| Path | Transport | What it verifies |
|---|---|---|
| Browser to UE-A | HTTP on localhost 8092 mapped to 8080 | Dashboard and controls. UE-A proxies UE-B requests internally to 8081. |
| UE-A to UE-B | SIP/UDP 5060 ↔ 5070 | Direct INVITE, ringing, answer, ACK, rejection and BYE |
| UE-A to UE-B | RTP/UDP 5062 ↔ 5072 | PCMA payload 8, 160 samples per 20 ms. Optional [browser microphone and playback](IMS.md#browser-camera-microphone-and-playback). |
| UE-A to UE-B | UDP 5066 ↔ 5076, RTP payload 96 | [H.264 camera or generated pattern](IMS.md#h264-video-and-mid-call-dc) |
| UE-A to UE-B | UDP 5064 ↔ 5074, DTLS, SCTP | Ordered sketch messages on stream 1000 |
| Each UE to mock MF | HTTP control on 8110 | Lab-specific endpoint allocation and SDP exchange outside SIP |
| Each UE to mock MF | Dynamic UDP ports, DTLS, SCTP | HTTP on stream 10 for a profile fixture and stream 0 for the adapted JavaScript module |

[Mid-call controls](IMS.md#change-dc-during-an-audio-call) now support staged negotiation. Only the one-step whiteboard option offers stream 1000 in the initial INVITE. The control API still supplies the actual MF answer.

## 2. Target architecture

Use a separate configuration profile for each environment. These profiles are proposed interfaces, not existing configuration switches.

| Profile | Signalling | Bootstrap control | Intended evidence |
|---|---|---|---|
| Direct | Subscriber-selected peer sockets | Existing private MF API | Fast transport regression |
| Local IMS simulation | Local SIP registrar/proxy plus a session controller that can handle SDP independently on each leg | Mock AS selects the MF using scripted service decisions | Digest registration, routing, BDC offer/answer and application-triggered re-INVITE |
| External IMS | Existing P-CSCF, S-CSCF and DC-capable TAS | TAS-compatible DCSF and MF interfaces | Vendor interoperability and UAG forwarding |

A SIP registrar alone cannot implement IMS AS media orchestration. In the external profile, disable local SIP routing and the UE-to-MF control API. Never silently fall back to direct mode after an IMS failure.

```text
Browser ── HTTP ── UE controls
UE-A ── SIP ── P-CSCF / S-CSCF / IMS AS ── SIP ── UE-B
                                    │
                                    ├── DCSF service decisions
                                    └── MF resource control

UE-A ── optional UAG relay ── MF-A ── HTTP(S) ── application service
UE-B ── optional UAG relay ── MF-B ── HTTP(S) ── application service
UE-A ══ RTP and peer ADC via negotiated media path ══ UE-B
```

MF-A and MF-B denote logical endpoints. One MF process can host both. The application server interface and the UAG control protocol are deployment-specific. The lab has no 5G core, so it cannot verify UE radio behaviour, IMS PDU sessions, QFI or 5QI enforcement.

## 3. Implement the first IMS call

Use the Release 19 references below for the example. Confirm the TAS release and supported options before enabling remote bootstrap, multiplexing or vendor-specific features.

1. **Register both UEs.** Configure public URI, authentication identity, realm, outbound proxy and a reachable Contact. Use a SIP library for Digest challenges, refresh, de-registration, transactions and dialog routing. Advertise `+sip.app-subtype="webrtc-datachannel"` in Contact. Inspect the successful REGISTER response for `Feature-Caps: *;+g.3gpp.datachannel`. Record the result separately for each UE. Follow provisioning and network capability when deciding whether to initiate DC.
2. **Offer audio and local bootstrap.** For the initial-bootstrap profile, A sends an INVITE with audio and an application m-line for supported bootstrap sources. If policy requires later bootstrap, establish voice first and add BDC by re-INVITE. For this downloaded-app scenario, defer the whiteboard ADC until the app requests it.
3. **Allocate network resources.** The serving IMS AS reports a session event to the DCSF. The AS acts on the returned instructions and requests MF resources. Consume the local BDC on the serving network leg. Do not forward A's local channels to B as peer HTTP endpoints. Evaluate B's local service independently.
4. **Complete offer/answer.** Accept valid SDP in the applicable provisional or final response. Handle reliable 1xx with PRACK and negotiated preconditions with UPDATE as required by the profile. Keep audio active if optional DC is rejected and policy allows voice fallback.
5. **Start bootstrap transport.** Each UE uses the SDP address and UDP port on its own leg. Determine DTLS role from setup, validate the peer certificate against the negotiated fingerprint, then start SCTP. Open only accepted SDP-negotiated streams. Do not also run in-band DCEP for those streams.
6. **Retrieve and launch.** Fetch the approved application entry page and resources using the agreed HTTP bootstrap profile. Verify content and isolate downloaded code. A channel exposed as open does not prove successful HTTP retrieval or launch. Record all three outcomes.
7. **Add the application channel.** The initiating application requests a peer ADC. Send a subsequent SDP offer in a re-INVITE, preserve existing media sections and increment the SDP origin version. Include the application identifier, endpoint type and stream mapping. Handle rejection and pending status. Send strokes only after both applications are ready.
8. **Release independently.** Closing the board removes its ADC through negotiated session modification. Preserve voice and any remaining bootstrap streams. BYE releases all call-owned tasks, transport associations, media allocations and application state. Registration follows its own lifecycle.

### Example SDP fragments

These are excerpts for a non-multiplexed local bootstrap and a later peer ADC. They omit session headers, other media sections and deployment-specific attributes. Generate actual certificate fingerprints, addresses and ports at runtime.

```sdp
m=application 41000 UDP/DTLS/SCTP webrtc-datachannel
c=IN IP4 192.0.2.11
a=setup:actpass
a=fingerprint:sha-256 <UE certificate fingerprint>
a=sctp-port:5000
a=dcmap:0 subprotocol="http"
a=dcmap:10 subprotocol="http"
```

| Stream from UE-A's perspective | Source | Stream from UE-B's perspective for that same source |
|---|---|---|
| 0 | Operator A | 100 |
| 10 | User A | 110 |
| 100 | Operator B | 0 |
| 110 | User B | 10 |

List each supported content source according to the negotiated profile. The two HTTP channels on one m-line share one UDP endpoint and SCTP association. A failed or unsupported user source should not automatically block an independent operator application. The current profile JSON is a test fixture only.

```sdp
m=application 42000 UDP/DTLS/SCTP webrtc-datachannel
c=IN IP4 192.0.2.11
a=setup:actpass
a=fingerprint:sha-256 <UE certificate fingerprint>
a=sctp-port:5000
a=dcmap:1000 label="Sketch"
a=3gpp-req-app:"lab.whiteboard";1000-UE
```

Here `lab.whiteboard` is an illustrative identifier. Use the application server's identifier and the applicable release syntax. UDP 42000, SCTP port 5000 and stream ID 1000 belong to different layers. For a dedicated rejected m-line the answer uses port zero. Removing one stream on a shared association must preserve sibling streams.

## 4. Code changes in recommended order

| Priority | Files | Implementation and completion check |
|---|---|---|
| P0 | [lab.py](../app/lab.py) | Separate SIP transactions, dialogs and media. Replace fixed destination checks and first-fingerprint matching with per-m-line parsing. Honour media-level connection overrides, disabled media, role and SCTP port. Verify different audio, BDC and ADC addresses. |
| P0 | [lab.py](../app/lab.py), [compose.yaml](../compose.yaml) | Add a local registrar and standards-aware SIP stack. Handle 401/407, transaction retransmissions, CANCEL, non-2xx ACK branch reuse, route set and target refresh. Verify two registered UEs can receive calls independently. |
| P1 | [bootstrap.py](../app/bootstrap.py), [mf.py](../app/mf.py) | Move allocation from UE to mock AS. Bind state to dialog, media section and association. Bound pending allocations and release on timeout, rejection, CANCEL and BYE. Reject stale callbacks after a new call. |
| P1 | [lab.py](../app/lab.py), [index.html](../app/index.html) | Add an explicit application launch event, re-INVITE and per-stream state. Stop initiating ADC in parallel with BDC in the IMS profile. Display separate stream 0 and 10 results. |
| P1 | [sample.js](../app/sample.js), [index.html](../app/index.html) | Keep the byte-pinned GSMA adaptation for regression. Run external applications only in a separate restricted origin with a validated message bridge. Map supported TS.66 APIs and enforce per-call authorization. |
| P2 | [mf.py](../app/mf.py), [compose.yaml](../compose.yaml) | Add an allowlisted HTTPS application adapter with certificate validation, size and time limits. Add optional UDP relay legs and packet counters. Preserve DTLS fingerprints through transparent relays. |
| P2 | [smoke.py](../smoke.py), [.github/workflows/test.yml](../.github/workflows/test.yml) | Retain direct tests and add separate simulated-IMS and external-lab suites. Archive sanitized traces without credentials or private keys. |

The dashboard currently imports a module only after checking SHA-256 against the bundled sample or an explicitly approved build hash. Do not remove that check to accept arbitrary server content. See [NOTICE](../NOTICE) for the sample revision and modifications.

## 5. Acceptance tests

| ID | Test | Pass criterion |
|---|---|---|
| D01 | Current smoke test in both directions | RTP counters increase, both downloads succeed, drawing payload matches, release removes module access, rejection returns idle |
| I01 | Register, refresh and remove registration | Both contacts work and expire independently. Failed authentication stops after bounded retries. |
| I02 | Network omits DC capability | UE can complete an eligible voice-only call without initiating DC |
| I03 | Inspect initial SIP offer and both served legs | A's local BDC ends in its network. No whiteboard ADC before launch in this profile. |
| I04 | Disable stream 10, keep stream 0 | Operator app can load when independent of user content |
| I05 | Reject ADC or return pending | Audio remains open. No drawing before ADC acceptance and application readiness. |
| I06 | Mismatched DTLS fingerprint | Affected association fails closed. No HTTP payload or sketch reaches that endpoint. |
| I07 | Close board, reopen, then hang up | Audio continues through ADC removal. No orphaned MF sockets or stale board after teardown. |
| I08 | Relay and capture both UAG legs | Translated five-tuples match negotiated addresses. Forwarded DTLS datagrams match across the transparent relay. |
| I09 | Fail application download or return altered script | UI identifies the failed stage. Untrusted code never executes. Voice remains available where permitted. |

Only D01 is covered by the current smoke suite. For each IMS test retain the sanitized Call-ID, dialog tags, CSeq, SDP version, media index, stream ID, endpoint tuple, timestamps, HTTP result and final cleanup state. Encrypted SCTP stream details require endpoint logs.

## 6. Deployment gates

Before connecting to the operator lab, confirm the TAS release and DC capabilities, DCSF and MF control contracts, UAG support for generic UDP relay, and the application server URL, authentication and content format. Test SIP Contact and SDP reachability in both directions. Use a secondary OpenShift network only if pod routing requires it. Publish the dashboard behind authenticated HTTPS and keep the control API private. The local lab has no user authentication.

## References

- [3GPP TS 24.186 V19.6.0](https://www.etsi.org/deliver/etsi_ts/124100_124199/124186/19.06.00_60/ts_124186v190600p.pdf) — capability negotiation, clause 9.3 session control and clause 10 service interactions.
- [3GPP TS 26.114 V19.3.0](https://www.etsi.org/deliver/etsi_ts/126100_126199/126114/19.03.00_60/ts_126114v190300p.pdf) — clause 6.2.10, Table 6.2.10.1-2 and Annex A.17 SDP examples.
- [GSMA TS.66](https://www.gsma.com/get-involved/working-groups/gsma_resources/ts-66-ims-data-channel-api-specification/) — JavaScript API profile.
- [RFC 3261](https://www.rfc-editor.org/rfc/rfc3261.html), [RFC 3264](https://www.rfc-editor.org/rfc/rfc3264.html), [RFC 8841](https://www.rfc-editor.org/rfc/rfc8841.html) and [RFC 8864](https://www.rfc-editor.org/rfc/rfc8864.html) — SIP, offer/answer, SCTP over DTLS and channel mapping.
