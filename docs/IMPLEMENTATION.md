# IMS Data Channel implementation and test coverage

The lab supports direct calls and a SIP Digest proxy. The default pair uses accounts 10001 and 10002. [Provisioning](PROVISIONING.md) covers 2–26 UEs and destination dialing. The implementation is tested against a local proxy. External IMS interoperability is still open.

| Area | Built and available | Still open |
|---|---|---|
| Signalling | [REGISTER, refresh, deregistration and UDP proxy routing](IMS.md#scope-and-boundaries), direct calls and in-dialog media changes | Operator validation, reliable provisional responses and full SIP transaction recovery |
| Bootstrap | UE requests mock MF allocation over HTTP and retrieves profile and module on DTLS/SCTP streams 10 and 0 | IMS AS and DCSF allocation on each served leg, independent source selection |
| Application | Byte-verified module, [staged launch and close](IMS.md#change-dc-during-an-audio-call) and peer whiteboard on stream 1000 | Negotiated application binding and an isolated runtime for external code |
| Calls and media | PCMA, H.264, [DTMF](DTMF.md), [call controls](CALL-CONTROLS.md), [conferences and sharing](CONFERENCE.md) | UAG forwarding and media policy validation in the target network |

In IMS mode `sketch: false` disables bootstrap and application channels. The DC examples require the capability checks in [IMS setup](IMS.md).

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

The test resets both UEs. Do not run it during a manual call. For macOS or Linux, the [native Python fallback](LOCAL.md#native-alternative) uses dashboard port 8080.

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

The following diagram describes the operator integration target. The direct lab and the [local proxy](../tests/proxy.py) both use the mock MF API. Setting `mode: ims` selects proxy signalling. It does not add an AS, DCSF or network-managed MF. An IMS failure does not trigger direct dialing.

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

## 3. Target call flow for operator integration

These steps describe the desired network flow, including unimplemented procedures. Use the Release 19 references below for the example. Confirm the TAS release and supported options before enabling remote bootstrap, multiplexing or vendor-specific features.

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

The lab currently uses the stream mapping without the illustrated `a=3gpp-req-app` binding. Here `lab.whiteboard` is an illustrative identifier. Use the application server's identifier and the applicable release syntax. UDP 42000, SCTP port 5000 and stream ID 1000 belong to different layers. For a dedicated rejected m-line the answer uses port zero. Removing one stream on a shared association must preserve sibling streams.

## 4. Remaining implementation work

1. Extend [SIP handling](../app/ims.py) and [session changes](../app/channels.py) for the selected operator profile. Exercise separate media addresses, disabled sections, target refresh and partial rejection.
2. Move allocation from the [UE bootstrap client](../app/bootstrap.py) to a session controller. Bind [MF resources](../app/mf.py) to the correct dialog and media section. Test cancellation, stale callbacks and expiry.
3. Track HTTP stream outcomes independently. Support explicit application binding and rejection or pending status. Keep the existing one-step whiteboard flow available for lab regression.
4. Isolate downloaded code from dashboard privileges. Preserve the current [trusted module hash check](IMS.md#download-a-whiteboard-from-a-dc-application-server) and [sample attribution](../NOTICE).
5. Add an operator-lab suite for UAG forwarding, allocation and cleanup, separate from local CI. Retain only sanitized traces.

## 5. Acceptance tests

| ID | Test | Pass criterion | Evidence and remaining checks |
|---|---|---|---|
| D01 | Current smoke test in both directions | RTP counters increase, both downloads succeed, drawing payload matches, release removes module access, rejection returns idle | Automated in [smoke.py](../smoke.py) |
| I01 | Register, refresh and remove registration | Both contacts work and expire independently. Failed authentication stops after bounded retries. | Partial. [IMS smoke](../tests/ims_smoke.py) checks registration, deregistration, refresh and 407. Verify independent expiry and failure limits separately. |
| I02 | Network omits DC capability | UE can complete an eligible voice-only call without initiating DC | Open. Test a successful voice call with the capability omitted. |
| I03 | Inspect initial SIP offer and both served legs | A's local BDC ends in its network. No whiteboard ADC before launch in this profile. | Open. The proxy fixture does not allocate served legs. |
| I04 | Disable stream 10, keep stream 0 | Operator app can load when independent of user content | Open. The current bootstrap retrieves the profile first. |
| I05 | Reject ADC or return pending | Audio remains open. No drawing before ADC acceptance and application readiness. | Open. Successful staged changes do not cover rejection or pending responses. |
| I06 | Mismatched DTLS fingerprint | Affected association fails closed. No HTTP payload or sketch reaches that endpoint. | Open. Inject a mismatched fingerprint in an isolated test. |
| I07 | Close board, reopen, then hang up | Audio continues through ADC removal. No orphaned MF sockets or stale board after teardown. | Partial. [Mid-call tests](../tests/midcall.py) exercise close, reopen and release. Check for leaked MF resources separately. |
| I08 | Relay and capture both UAG legs | Translated five-tuples match negotiated addresses. Forwarded DTLS datagrams match across the transparent relay. | Open. Requires the target UAG. |
| I09 | Fail application download or return altered script | UI identifies the failed stage. Untrusted code never executes. Voice remains available where permitted. | Partial. The smoke test checks expected module bytes. Test corrupted responses and voice continuity separately. |

The [integration workflow](../.github/workflows/test.yml) also exercises browser controls, Helm layouts and multi-party calls. These tests do not certify operator interoperability. For each IMS test retain the sanitized Call-ID, dialog tags, CSeq, SDP version, media index, stream ID, endpoint tuple, timestamps, HTTP result and final cleanup state. Encrypted SCTP stream details require endpoint logs.

## 6. Deployment gates

Before connecting to the operator lab, confirm the TAS release and DC capabilities, DCSF and MF control contracts, UAG support for generic UDP relay, and the application server URL, authentication and content format. Test SIP Contact and SDP reachability in both directions. Use a secondary OpenShift network only if pod routing requires it. Publish the dashboard behind authenticated HTTPS and keep the control API private. Local Compose defaults to an unauthenticated loopback dashboard. Helm supports [optional authentication](OPENSHIFT.md#optional-dashboard-login).

## References

- [3GPP TS 24.186 V19.6.0](https://www.etsi.org/deliver/etsi_ts/124100_124199/124186/19.06.00_60/ts_124186v190600p.pdf) — capability negotiation, clause 9.3 session control and clause 10 service interactions.
- [3GPP TS 26.114 V19.3.0](https://www.etsi.org/deliver/etsi_ts/126100_126199/126114/19.03.00_60/ts_126114v190300p.pdf) — clause 6.2.10, Table 6.2.10.1-2 and Annex A.17 SDP examples.
- [GSMA TS.66](https://www.gsma.com/get-involved/working-groups/gsma_resources/ts-66-ims-data-channel-api-specification/) — JavaScript API profile.
- [RFC 3261](https://www.rfc-editor.org/rfc/rfc3261.html), [RFC 3264](https://www.rfc-editor.org/rfc/rfc3264.html), [RFC 8841](https://www.rfc-editor.org/rfc/rfc8841.html) and [RFC 8864](https://www.rfc-editor.org/rfc/rfc8864.html) — SIP, offer/answer, SCTP over DTLS and channel mapping.
