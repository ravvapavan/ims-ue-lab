# Two-UE simulator configuration and call testing

For Phase 9, see [multi-UE provisioning and destination dialing](PROVISIONING.md). Two-UE examples below use the default pair.


Run from the repository root. The commands below describe local Compose variants. For cluster deployments use [OpenShift](OPENSHIFT.md) and use the forwarded dashboard port. Network settings are read-only in managed mode.

## Start or stop video during a call

Use the [IMS simulator on 8105](http://127.0.0.1:8105/) or [direct simulator on 8106](http://127.0.0.1:8106/). The existing 8103 and 8104 instances are separate and keep their own settings. The setup commands in the next section start the new builds.

1. Select **Audio + bootstrap DC + whiteboard** on UE-A. Call UE-B, answer and draw a stroke. Alternatively, start with **Audio only**, then choose **Enable DC** and **Open whiteboard**.
2. On UE-B click **Start video**. Both sides start H.264 using the generated pattern. The simulator automatically accepts supported video changes. Each person must separately choose **Start camera** for live capture. **Use pattern** changes only the local source.
3. Confirm that the first stroke remains and send a new stroke in the opposite direction. Check that both audio RTP counters keep increasing.
4. On either side click **Stop video**. This downgrades both peers to audio, releases the video socket and stops browser camera capture. The microphone, speaker, bootstrap and application channels stay in their existing states. A subsequent upgrade starts with the test pattern again.
5. **Close whiteboard**, **Disable DC** and **End call** remain independent controls. Change one media setting at a time. Retry after an overlapping request finishes.

For automation, POST an empty JSON object to `/api/10001/upgrade` or `/api/10001/downgrade`. Use `10002` for UE-B. The response acknowledges the request. Poll `status` until `video_pending` clears and check `video` (null when off) and `dc_error` (shared media error field). Both commands require a connected call.

A video-only re-INVITE keeps the SIP dialog and existing audio and data sections. Video is appended after existing media on the first upgrade. Downgrade retains that section with port zero. Later upgrades reuse its position. The simulator stages the video socket until negotiation succeeds. It rejects unexpected changes to the other media. This is a strict matched-peer implementation. An external IMS that rewrites SDP may require adaptation.

Run these checks against idle, DC-capable labs. The tests place and release calls, compare audio SSRC and SIP Call-ID, check both DC states, and send new strokes after video transitions.

```bash
LAB_PORT=8105 python3 tests/midcall.py
LAB_PORT=8106 python3 tests/midcall.py
```

## Browser camera, microphone and playback

Open [the IMS lab on 8105](http://127.0.0.1:8105/) or [the direct lab on 8106](http://127.0.0.1:8106/) in a current browser on the workstation. For device access use Chrome on localhost or 127.0.0.1. The earlier 8101 and 8102 builds remain separate. Recreate the new projects from the repository root with Docker Desktop running.

```bash
LAB_PORT=8105 UE_A_PASSWORD=lab-only-a UE_B_PASSWORD=lab-only-b IMS_SKETCH=true \
  docker compose -p ue-switch -f compose.yaml -f compose.ims.yaml -f compose.test.yaml -f compose.dc.yaml up -d --build
LAB_PORT=8106 docker compose -p ue-switch-direct up -d --build
```

1. Select **Video + audio** on UE-A, call 10002 and answer on UE-B. Both start with a generated pattern and PCMA silence. Choose **Audio only** for microphone testing without video. The two bootstrap variants also support device controls.
2. On UE-A click **Start camera** and grant permission to the browser. The small mirrored preview is local. The larger preview on UE-B shows UE-A after H.264 encoding, RTP transport and decoding. Click **Use pattern** to release the camera and resume generated video.
3. Plug in headphones. On UE-A click **Start mic**, then on UE-B click **Listen** to play UE-A. **Stop mic** releases the microphone and sends silence. **Mute speaker** turns off local playback. Reverse the roles to test B to A. Both panels use the same computer's default devices. Simultaneous capture depends on browser and device support.
4. Click **Enable DC** on either UE, wait for both downloads and choose **Open whiteboard**. Draw, close the board and select **Disable DC**. These actions preserve the browser connections and RTP sessions. The 8105 demo includes the optional server at `http://dc-app:8088/sample.js`.
5. **End call** closes the browser connections and stops device tracks. Page exit or a lost browser connection also stops live input. A SIP call may continue with generated media until ended. Keep the tab visible for reliable camera timing. Use a single controlling tab per UE.

If access fails, check site permissions and macOS System Settings → Privacy & Security → Camera or Microphone for your browser. If the embedded browser does not provide device access, open the same URL in Chrome. Browser media is opt-in per UE and call. No camera or microphone is passed to Docker.

**Privacy and limits.** Use only an isolated, trusted lab. The dashboard is unauthenticated, the loopback WebSocket carries raw camera pixels and PCMA audio, and RTP media is unencrypted. Only load trusted whiteboard code because it runs in this page's origin. The simulator keeps short buffers in memory and does not record calls. The camera bridge targets 480 × 270 at 15 fps, about 7.8 MB/s per active camera on localhost. The audio worklet converts device audio to 8 kHz mono A-law in 20 ms blocks. The receiving UE forwards incoming PCMA to the browser only when listening. Changing sources does not require SDP renegotiation.

To repeat synthetic tests on an idle lab, install the existing Python requirements and use Node for the audio worklet check. These do not access physical devices.

```bash
node tests/audio-worklet.cjs
LAB_PORT=8105 python3 tests/live_media.py
LAB_PORT=8106 python3 tests/live_media.py
```

## H.264 video and mid-call DC

Use [the IMS video dashboard](http://127.0.0.1:8101/) or [the direct video dashboard](http://127.0.0.1:8102/). These are separate projects from the earlier audio-only builds. To recreate the labs, run the following in this folder with Docker Desktop running.

```bash
LAB_PORT=8101 UE_A_PASSWORD=lab-only-a UE_B_PASSWORD=lab-only-b IMS_SKETCH=true \
  docker compose -p ue-video -f compose.yaml -f compose.ims.yaml -f compose.test.yaml -f compose.dc.yaml up -d --build
LAB_PORT=8102 docker compose -p ue-video-direct up -d --build
```

1. On either UE choose **Video + audio**, call the other UE and answer. UE-A sends moving colour bars and shapes. UE-B sends a horizontally mirrored pattern. Each preview shows the incoming peer. Check that decoded frames and both RTP counters increase.
2. Click **Enable DC** on either side. After both downloads complete, select **Open whiteboard**. Draw while monitoring the remote video. **Close whiteboard** keeps bootstrap active. **Disable DC** removes both channels. The same audio and video streams continue.
3. To start with DC instead, choose **Video + audio + bootstrap DC** or **Video + audio + bootstrap DC + whiteboard**. These correspond to API modes `video-bootstrap` and `video-whiteboard`. The first option without DC uses `{"mode":"video"}`. Audio-only calls remain the GUI default.
4. For HTTP download testing on 8101, use `http://dc-app:8088/sample.js` as the module URL. Keep it empty for the bundled copy on 8102.

The simulator sends PCMA silence and a generated 480 × 270 pattern at 15 fps via separate UDP sockets. The video offer uses RTP/AVP, dynamic payload 96, H.264 at 90 kHz and packetization mode 1. The receiver reassembles RTP payloads and decodes H.264. The dashboard polls JPEG snapshots of decoded frames at up to 12.5 fps. It does not stream JPEG between the UEs. No camera or microphone is required.

In the trace, compare the original INVITE and each DC re-INVITE. Audio and video retain their ports and the SDP origin version increases. `GET /api/10001/status` and the corresponding 10002 endpoint expose the audio SSRC, video SSRC, peer SSRC, packet counts, decoded frames, sequence gaps and errors. `GET /api/10001/frame` returns the latest received JPEG during video. The receiver is for matched lab peers on a controlled network. Adaptive codec negotiation, RTCP feedback, and loss recovery are outside this phase.

Run these tests on idle labs. They place calls, verify that previews change, exchange strokes, toggle DC from both sides and hang up.

```bash
LAB_PORT=8101 python3 tests/midcall.py
LAB_PORT=8102 python3 tests/midcall.py
```

## Change DC during an audio call

Open [IMS demo on 8099](http://127.0.0.1:8099) or [direct lab on 8100](http://127.0.0.1:8100). Each UE has its own **Call type** selector. In IMS mode, register both UEs and enable **Lab sketch channel** in **Network & accounts**. Both registrations need DC capability. For the HTTP server demo set the module URL to `http://dc-app:8088/sample.js` in the 8099 stack.

| Initial selection | After answer |
|---|---|
| Audio only (GUI default) | PCMA RTP starts without any application media. Either UE can choose **Enable DC**. |
| Audio + bootstrap DC | Streams 0 and 10 open to the lab MF and the UEs retrieve the application and profile. Select **Open whiteboard** once both downloads finish. |
| Audio + bootstrap DC + whiteboard | The initial offer includes both DC descriptions. The existing one-step flow opens stream 1000 and bootstrap concurrently. |

**Try the staged flow.** Call from A with **Audio only** and answer on B. On B click **Enable DC**. On A click **Open whiteboard** when enabled. Draw on both boards. On B click **Close whiteboard** to release stream 1000 and clear the boards while keeping the bootstrap associations. Reopen on either side, or choose **Disable DC** to release both associations. **End call** releases all media. DC changes affect both UEs. If the download fails, disable DC and retry. End the call before changing profile settings.

Each change uses an in-dialog re-INVITE, final response and ACK. The original RTP tasks keep running. New offers increment the SDP origin version and retain released application sections with port zero. The SIP exchange coordinates the lab peers. Each actual bootstrap association is allocated over the separate mock MF control API. This setup does not implement an operator DCSF or IMS AS media allocation. The whiteboard is a trusted lab module. Audio defaults to PCMA silence.

For automation POST JSON to `/api/10001/call` or `/api/10002/call` with `{"mode":"audio"}`, `{"mode":"bootstrap"}` or `{"mode":"whiteboard"}`. An empty call object preserves the original one-step API behaviour when DC is supported. POST `{}` to the same UE's `answer`, `enable`, `launch`, `close`, `disable` or `end` endpoint as appropriate. Check `status` for `dc_pending`, `dc_mode` (0, 1, 2), `bdc`, `dc`, `dc_error`, `call_id`, `rtp_ssrc`, `tx` and `rx`.

Recreate the two test projects from the repository root with disposable proxy credentials. These commands are for the local fixtures only.

```bash
LAB_PORT=8099 UE_A_PASSWORD=lab-only-a UE_B_PASSWORD=lab-only-b IMS_SKETCH=true \
  docker compose -p ue-midcall -f compose.yaml -f compose.ims.yaml -f compose.test.yaml -f compose.dc.yaml up -d --build
LAB_PORT=8100 docker compose -p ue-mid-direct up -d --build
# Run only on idle labs. Each test places and ends calls.
LAB_PORT=8099 python3 tests/midcall.py
LAB_PORT=8100 python3 tests/midcall.py
```

## Configure both UEs in the browser

For a fresh local lab, run `LAB_PORT=8097 docker compose -p ue-gui up -d --build` once. If the test proxy project is already running on 8097, open it directly. For a separate external lab, use a different project name and free dashboard port.

1. Open [the dashboard](http://127.0.0.1:8097) and select **Network & accounts**. End any calls first.
2. Choose **Direct UE to UE** for fixed local peers or **IMS via P-CSCF** for UDP with Digest. Enter the home domain, P-CSCF hostname or IPv4 address and port. Set expiry in seconds. Leave realm and Route empty unless required. Enable auto-registration if desired. Enable sketch only with compatible lab peers.
3. Enter each subscriber, Digest username and password. Leave bind IPv4 empty for the container address. For Docker NAT, advertise the reachable host IPv4 and match the published UDP ports. The table below explains each field.
4. Click **Save & apply**. Both SIP listeners reload without an image build. Verify **Registered** on each UE, or select **Register** manually. A successful save does not confirm network authentication. To return to direct mode, change the mode and save again.

The included test proxy uses `proxy:5060`, domain `ims.lab.invalid` and subscribers 10001 and 10002. Only use disposable passwords matching the proxy environment. The base Compose file alone does not start a proxy. To reproduce the local test stack, run

```bash
LAB_PORT=8097 UE_A_PASSWORD=lab-only-a UE_B_PASSWORD=lab-only-b docker compose -p ue-gui -f compose.yaml -f compose.test.yaml up -d --build
```

**Persistence and privacy.** Before the first save, YAML and environment variables supply defaults. A saved profile takes precedence over mode, sketch and account defaults across restarts and recreation. Blank passwords retain saved values or fall back to the UE environment. Re-enter affected passwords when changing network or identity. The API omits passwords. Web-entered passwords are plaintext in the project’s shared `profiles` volume at `/lab/.state/profile.json` (0600), or in `.state/` for native runs. Keep this unauthenticated dashboard on localhost and use lab accounts only. Switching to direct mode retains credentials. To erase the profile and restore defaults, stop the project and delete the saved profile file. For the test stack use `docker compose -p ue-gui -f compose.yaml -f compose.test.yaml stop` with the same password variables, then remove the profile with `docker compose -p ue-gui run --rm --no-deps ue-a rm -f /lab/.state/profile.json` and start the stack again.

**Docker networking.** The GUI controls UE listeners and advertised addresses. Changes to Docker host port publishing still require Compose recreation. For external UDP mappings use the base file with `compose.ports.yaml` and set `IMS_HOST_IP`. Keep the corresponding ports aligned. The optional IMS overlay still requires its environment passwords at Compose startup. You can omit that overlay when entering credentials through the GUI.

## Download a whiteboard from a DC application server

The [8098 demo](http://127.0.0.1:8098) runs a separate HTTP server in Docker. To reproduce it from this folder, run

```bash
export LAB_PORT=8098 UE_A_PASSWORD=lab-only-a UE_B_PASSWORD=lab-only-b IMS_SKETCH=true
docker compose -p ue-dcapp -f compose.yaml -f compose.ims.yaml -f compose.test.yaml -f compose.dc.yaml up -d --build
```

1. With both UEs idle, open **Network & accounts**. Enable **Lab sketch channel** in IMS mode. Under **DC application server**, enter `http://dc-app:8088/sample.js` to use the test server. To use your server, replace it with a direct file URL such as `https://dc.example.org/apps/sample.js`. The MF container must resolve and reach that host. On Docker Desktop use `host.docker.internal` for a service on your workstation.
2. Leave **Trusted SHA-256** empty for the supplied [sample.js](../app/sample.js). For a different approved build, run `shasum -a 256 sample.js` on its trusted original and enter the 64 hex characters. Only approve code you trust to run with dashboard access. There is no JavaScript sandbox. Clearing both fields restores the embedded sample.
3. Select **Save & apply**. This stores the URL. The download starts when bootstrap is negotiated. Choose **Audio + bootstrap DC + whiteboard** for immediate launch after answer. Confirm registration, call B from A, then answer on B.
4. In each **SIP, SDP & bootstrap trace**, check for BDC 10 profile, BDC 0 GET /sample.js, HTTP 200 with byte count and **BDC 0 verified whiteboard · DC server**. Wait for **Ready to draw** and try a stroke in each direction. Check the server access log for two requests. If BDC fails, check the error in the trace. A failed configured download never falls back to the bundled file.

Each UE requests the local path over DTLS/SCTP stream 0. The simulated MF maps that path to the configured URL, retrieves the file over HTTP(S) and returns its bytes over stream 0. Stream 10 still serves a simulated profile. Drawing messages use peer stream 1000. This tests application delivery through a lab MF. Operator IMS AS/DCSF session allocation and application discovery remain separate integration work.

**Server requirements.** Serve a single self-contained ES module exporting the same `sketchDemo(dataChannel, bridge)` interface as [sample.js](../app/sample.js). The current lab accepts an uncompressed response up to 60 KiB with status 200. Use a direct URL without query, fragment, login, redirects or tokens. HTTPS certificate verification is enabled. HTML launch pages, ZIP packages, Android or Java applications and authenticated APIs require a different adapter. Prefer HTTPS outside the isolated lab. The built-in smoke test compares bytes with the supplied sample.

## YAML and Compose defaults


**Start here.** Choose the profile that matches your test. Keep `mode: direct` in the supplied YAML when switching between Compose profiles. The IMS overlay sets `UE_MODE=ims` for both UEs. The URLs below apply after the corresponding project starts.

| Profile | Dashboard | SIP next hop | Use it for |
|---|---|---|---|
| Direct | [8092](http://127.0.0.1:8092) | Other UE | RTP, bootstrap and drawing regression |
| Local proxy | [8095](http://127.0.0.1:8095) | Docker service `proxy:5060` | Digest, refresh and call routing with test accounts |
| External IMS | [8120](http://127.0.0.1:8120) | Your P-CSCF | Interoperability with the operator lab. Not yet verified there. |

Run all commands at the repository root.

```bash
docker info --format '{{.ServerVersion}}'
docker compose version
```

If Docker Desktop is stopped, run `docker desktop start` and wait until the server version appears. The dashboard has no login. Keep it on loopback. Do not use real credentials with the local proxy.

## Direct mode

With the supplied YAML defaults, no credentials or P-CSCF are needed. The direct SIP and media ports are fixed in [lab.py](../app/lab.py). The per-UE YAML ports only apply in IMS mode.

```bash
export LAB_PORT=8092
docker compose -p ue-bdc up -d --build
docker compose -p ue-bdc ps
python3 smoke.py
```

The smoke test resets both UEs. Run it only when idle. To stop this project, run `docker compose -p ue-bdc down`.

## Configuration file reference

The following blocks reproduce the shipped defaults. Keep the subscriber and authentication identifiers quoted so leading zeros and plus signs survive YAML parsing.

### [config/ims.yaml](../config/ims.yaml)

```yaml
# Default remains direct. UE_MODE overrides mode for Compose.
mode: direct
ims:
  domain: ims.lab.invalid
  pcscf_ip: proxy
  pcscf_port: 5060
  transport: UDP
  authentication: digest
  registration_expiry: 3600
  auto_register: true
  # Optional. Leave empty to use the challenge realm.
  realm: ""
  # Optional loose Route header for initial INVITE, in addition to Service-Route.
  outbound_route: ""
  # Enable only for lab peers supporting the existing sketch ADC.
  sketch: false
  dc_url: ""
  dc_sha256: ""
```

### [config/ue-a.yaml](../config/ue-a.yaml)

```yaml
subscriber: "10001"
auth_username: "10001"
password_env: UE_A_PASSWORD
# Empty selects the container's LOCAL address. Use a reachable IPv4 address.
local_ip: ""
advertised_ip: ""
sip_port: 5060
audio_port: 5062
adc_port: 5064
video_port: 5066
```

### [config/ue-b.yaml](../config/ue-b.yaml)

```yaml
subscriber: "10002"
auth_username: "10002"
password_env: UE_B_PASSWORD
# Empty selects the container's LOCAL address. Use a reachable IPv4 address.
local_ip: ""
advertised_ip: ""
sip_port: 5070
audio_port: 5072
adc_port: 5074
video_port: 5076
```

### How to map your Zoiper settings

| Setting | Value to use |
|---|---|
| `mode` | `direct` or `ims`. The process variable `UE_MODE` takes precedence. Base Compose reads the YAML. |
| `domain` | Home SIP domain, without the scheme or username. Used in the REGISTER URI and subscriber identities. |
| `pcscf_ip`, `pcscf_port` | Outbound proxy hostname or IPv4 address and UDP listener. The default hostname `proxy` exists in the local test stack only. |
| `transport`, `authentication` | This implementation accepts UDP and SIP Digest. |
| `registration_expiry` | Requested lifetime in seconds. The UE refreshes at 80% of the granted lifetime. The local fixture caps it at 15 seconds, so expect refresh around 12 seconds. |
| `auto_register` | `true` sends REGISTER on startup. With `false`, click Register on each idle UE. |
| `realm` | Leave empty to use the server challenge. Set an exact realm only if required. |
| `outbound_route` | Optional SIP Route header value, e.g. `<sip:pcscf.example.org:5060;lr>`. Leave empty unless your proxy requires it. |
| `sketch` | Experimental application stream 1000. The UE checks network capability. Start external IMS testing with this disabled. |
| `subscriber` | Public SIP user part only. The simulator constructs `sip:subscriber@domain`. Each UE calls the other configured subscriber. |
| `auth_username` | Private Digest login as provisioned, including a domain suffix if required. May differ from the public number. |
| `password_env` | Name of the variable holding the password. Keep it aligned with [compose.ims.yaml](../compose.ims.yaml). Never put a password in the YAML. |
| `local_ip` | Address the UE can bind inside its network namespace. Blank selects the container's LOCAL address. |
| `advertised_ip` | Reachable IPv4 address for Via, Contact and SDP. Blank uses the bind address. A Docker bridge IP is often unreachable from the external lab. |
| `sip_port`, `audio_port`, `adc_port`, `video_port` | Four base UDP ports for signalling, PCMA, peer DC and H.264. Also reserve the port above each media port for [second calls](CALL-CONTROLS.md). Match host mappings when using NAT. |

### Environment and ports

| Variable | Meaning |
|---|---|
| `LAB_PORT` | Host dashboard port and test script destination. Does not change SIP or SDP. |
| `UE_A_PASSWORD`, `UE_B_PASSWORD` | Required by the IMS overlay. Export in a dedicated shell or supply via an ignored local `.env`. Exported values override the file. |
| `IMS_SKETCH` | A nonempty value overrides YAML in the IMS overlay. Use `true` or `false`. |
| `IMS_HOST_IP` | Host interface address for [compose.ports.yaml](../compose.ports.yaml) only. Does not set `advertised_ip` automatically. |
| `SIDE`, `LOCAL`, `PEER` | UE index, local service hostname and other UE service hostname. Keep the defaults. PEER also carries internal dashboard requests. |
| `MF`, `BIND`, `UE_WEB_BASE` | Mock MF host, web bind address and internal web base port. Defaults in Compose use mf, 0.0.0.0 and 8080. |
| `UE_CONFIG_MANAGED` | Set to true for the chart and portable image overlay. Ignores saved browser profiles and disables settings writes. |
| `IMS_CONFIG_DIR` | Optional configuration directory inside the process. Native execution can use an alternate directory. Docker requires a matching mount and process environment override. |

| Path | UE-A | UE-B | Exposure |
|---|---:|---:|---|
| Dashboard HTTP | 8080 | 8081 | Only A published at 127.0.0.1 on LAB_PORT |
| SIP UDP | 5060 | 5070 | External ports overlay only |
| PCMA RTP UDP | 5062 | 5072 | External ports overlay only |
| Video RTP UDP | 5066 | 5076 | External ports overlay only |
| Sketch DTLS/SCTP UDP | 5064 | 5074 | External ports overlay only |
| Mock MF control | 8110 | 8110 | Internal HTTP to the shared MF |
| Local bootstrap | Dynamic | Dynamic | Internal UDP to MF for streams 0 and 10 |

SCTP port 5000 is inside DTLS. Stream IDs 0, 10 and 1000 are logical channels. Do not publish them as additional UDP ports. For example, A can send REGISTER to `192.0.2.10:5060` for the domain `ims.example.org` and send PCMA to `192.0.2.30:31000` if the received SDP specifies that UAG endpoint. These are documentation addresses.

## Local check with the supplied, unchanged config

In a fresh terminal in the project directory, run this block. Only the dashboard port is published. The passwords are disposable fixture values.

```bash
export LAB_PORT=8095 IMS_SKETCH=true
export UE_A_PASSWORD=lab-only-a UE_B_PASSWORD=lab-only-b
docker compose -p ue-proxy -f compose.yaml -f compose.ims.yaml -f compose.test.yaml up -d --build
```

Open [the proxy dashboard](http://127.0.0.1:8095). Both panels should show Registered. Choose **Audio + bootstrap DC + whiteboard**, click Call 10002, answer on B, then draw and end the call. Register and Deregister are available while idle. Call state and registration are separate. Reset clears local call state only. Use End call for a normal BYE.

The following tests interrupt the lab. Only run on idle test accounts.

```bash
LAB_PORT=8095 python3 tests/ims_smoke.py
LAB_PORT=8095 python3 smoke.py
docker compose -p ue-proxy -f compose.yaml -f compose.ims.yaml -f compose.test.yaml logs --tail 30 proxy
```

The first test requires the fixture's 15-second expiry and Service-Route. It tests registration, expiry refresh, 407 on INVITE, routing, redaction, RTP and BYE. The second requires sketch enabled. To stop only the local proxy project, run the following in the same shell.

```bash
docker compose -p ue-proxy -f compose.yaml -f compose.ims.yaml -f compose.test.yaml down
```

## External P-CSCF

Use the [private Compose files](HANDOFF.md#2-choose-the-execution-environment) or [Helm configuration](OPENSHIFT.md). Keep the shipped YAML examples unchanged. The local Docker overlay takes its accounts and network settings from the private mount. The Helm chart renders those files from values. The SIP password belongs in the private env file or a separate Secret.

## Verify the external call

1. Confirm both UEs show Registered. Expect REGISTER, a 401 challenge if required, REGISTER with authorization and a 200 response. Check the granted expiry and Service-Route.
2. Place one call. Check that the INVITE targets the other public SIP identity. A 407 challenge can trigger a new authenticated INVITE. Confirm final 200, ACK and rising RTP TX/RX on both UEs.
3. End the call and check BYE, 200 and both panels returning to Idle. Click Deregister and verify REGISTER with Expires set to zero.
4. Inspect status with the commands below. These API paths use fixed internal IDs regardless of account numbers. Responses include SIP traces and subscriber details. Redact them before sharing.

```bash
curl -fsS http://127.0.0.1:8120/api/10001/status | python3 -m json.tool
curl -fsS http://127.0.0.1:8120/api/10002/status | python3 -m json.tool
# In the Bash session from the Compose handoff guide
pair_compose ps
pair_compose logs --tail 40 ue-a ue-b
# After testing
pair_compose down
```

| Symptom | First check |
|---|---|
| Direct calls still work but no REGISTER | Confirm the IMS overlay was included, auto-registration enabled and the correct dashboard opened. |
| Proxy hostname cannot resolve | External setups require a real P-CSCF address instead of the Docker test name. Recreate the managed containers after updating private YAML. |
| REGISTER timeout | Check UDP routing, VPN, firewall and response source. This client expects replies from its configured proxy tuple. |
| Repeated challenge or 403 | Check private identity, password variable, realm and account provisioning. |
| Registered but no incoming call | Verify Contact reachability, distinct SIP ports and target number format. |
| Connected but no incoming RTP | Compare the advertised SDP address and port to the UDP mappings and the actual UAG source tuple. |
| No drawing in external mode | Audio-only is the default. The sketch extension needs a compatible peer, feature indication and mock MF. |
| Changes have no effect | Verify the mounted settings in the browser. Recreate managed containers or apply private values with Helm. Saved local GUI profiles override packaged examples. |

## Scope and boundaries

* Supported subset: two ordinary calls per UE with one active audio/video path or a [local multi-party audio or video conference](CONFERENCE.md), UDP from a single fixed proxy IP and port, SIP Digest MD5 or SHA-256 with auth or no qop, one challenge retry per request, refresh at 80% of granted lifetime and expiry-zero deregistration. IMS AKA, IPsec, TLS, DNS SRV failover, strict routing, reliable provisional responses, preconditions and full SIP transaction recovery are outside this prototype.
* Start with PCMA payload 8 and a final 200 OK containing SDP. The simulator sends silence. Use matching peers with audio first. Generated H.264 video is optional. Live microphone and camera controls are available in the browser media builds. If sketch is enabled and Feature-Caps advertises support, the user can add or release experimental ADC 1000 during the call. That mode uses the local mock MF bootstrap and does not implement network-controlled IMS BDC negotiation. No real P-CSCF or UAG tested here.
* Signalling uses the configured UDP next hop. Media follows SDP per media section and accepts inbound packets from the negotiated tuple. Networks with asymmetric RTP may require additional support.
* Native execution needs both requirements.txt and requirements-ims.txt. UE_MODE overrides config/ims.yaml. IMS_CONFIG_DIR can select another directory with the same three YAML files. The local test proxy is a Docker-only test setup in this guide.
* Protocol references: [SIP](https://www.rfc-editor.org/rfc/rfc3261.html), [Service-Route](https://www.rfc-editor.org/rfc/rfc3608.html), [Digest](https://www.rfc-editor.org/rfc/rfc8760.html).
