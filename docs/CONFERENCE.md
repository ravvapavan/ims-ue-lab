# Multi-party conferences · Audio, video, screen sharing and drawing

Any provisioned UE can host a conference. The host keeps a SIP dialog with each guest, mixes PCMA audio, composes H.264 video and distributes whiteboard updates. Direct calls and calls via the lab P-CSCF use the same dashboard controls. Tell participants who will receive their audio, camera and shared drawing before inviting someone.

## Configure the participant limit

Set these independent fields in [values.yaml](../charts/ue-lab/values.yaml) or a Helm override.

```yaml
ue:
  count: 5
  deploymentMode: onePerPod
conference:
  maxParticipants: 5
```

* `ue.count` provisions 2–26 UE accounts. Use at least as many compatible UEs as people in the local conference.
* `conference.maxParticipants` is an integer from 3 to 8 **including the host**. The default is 3. A value of 5 allows 1 host and 4 guests. The limit applies to every UE and works in both `sharedPod` and `onePerPod` layouts.
* The chart sets `CONFERENCE_MAX_PARTICIPANTS` for every UE and the bootstrap MF. Use the same value everywhere. Apply settings with Helm before starting calls. A change rolls the workloads without requiring an image rebuild. Existing calls will disconnect during rollout.
* Use version 0.11.0 or newer throughout the lab. See [OpenShift deployment](OPENSHIFT.md) and the [four-person values example](../deploy/four-ues.example.yaml).

## Start a lab

Run these commands from the repository root to create a four-person lab for the examples and tests.

```bash
mkdir -p private
python3 scripts/local-ues.py 4 --max-participants 4 > private/four.json
export LAB_PORT=8130
docker compose -p lab-four --project-directory "$PWD" -f private/four.json up -d --build
```

Open [the dashboard](http://127.0.0.1:8130/) and refresh any older tab. For a mock IMS test, add `--mock-ims` after `4` in the generation command, recreate the lab and wait for all registrations. For Helm, set `ue.count` to 3 or more and use the [provisioning guide](PROVISIONING.md). For eight people use `python3 scripts/local-ues.py 8 --max-participants 8` in the generation step. Set the limit before starting the containers.

## Merge two audio calls

1. On UE-A choose **Audio only**, dial **10002**, and answer on UE-B.
2. On UE-A expand **Add call**, enter **10003**, choose audio and select **Start second call**. Answer on UE-C. UE-B is now held.
3. On UE-A select **Merge calls** next to the held number. The host resumes B through an in-dialog re-INVITE. Mixing starts after the successful SDP response. A failed resume leaves the calls separate.
4. Check the three numbers in the **Audio conference** roster. The host is marked **Hosting**. The other two panels show **In conference** when their SIP Call-IDs match the host's dialogs.
5. On each test device choose **Start mic** and **Listen** as needed. The default source sends silence. Re-enable devices on a previously held call. Use headphones and avoid enabling the same physical microphone on multiple panels. For remote access, use HTTPS for browser capture.

An incoming waiting call also works. While A and B are connected, call A from C. On A choose **Hold & answer**, then **Merge calls**. The same steps work with any UE as host.

## Merge two video calls

1. On A select **Video + audio**, call **10002** and answer on B.
2. On A expand **Add call**, enter **10003**, select **Video + audio** for the second call and click **Start second call**. Answer on C. B is on hold. Alternatively, have C make a video call to A and select **Hold & answer** on A.
3. Check who will receive your camera and microphone. The active host feed is shared with both guests after **Merge video calls**. Choose **Use pattern** first to stop sending a live camera.
4. Select **Merge video calls** on A. Confirm **Video conference · 3 participants**. The caption identifies each remote picture by number. With this call order the views are as follows.

| Panel | Left | Right |
|---|---|---|
| A, host | C | B |
| B | A | C |
| C | A | B |

5. Each participant can use **Start camera**, **Start mic** and **Listen** independently. Re-enable capture on the previously held endpoint. Use localhost or HTTPS and allow browser permissions. **Mute** affects voice only. **Use pattern** replaces live video with the generated source.
6. **Split calls** restores full-frame video with C and places B on hold. Removing a guest or a guest leaving restores a private video call with the remaining guest. **End conference** hangs up both calls.

Both dialogs must have the same media type. For mixed calls, use **Start video** or **Stop video** on the active call to match the held call. Use **Swap calls** to change the other leg. After merging, use the [conference media controls](#change-media-during-a-conference) to change both calls together.

The [video compositor](../app/video.py) places all remote pictures in roster order and omits the viewer. With three participants it shows two pictures side by side. Four or five participants use a two-column grid with 240 × 134 tiles. Six to eight use a three-column grid with 160 × 90 tiles. The canvas stays 480 × 270 at a target of 15 fps. Empty tiles and pictures awaiting a frame appear black.

## Invite more participants

1. On A call B, select **Add call**, call C, then merge. Start with two audio calls or two video calls. The detailed three-person examples above show both options.
2. On A enter D’s subscriber number, such as **10004**, in **Participant number** and select **Invite participant**. D selects **Answer**. The host can cancel before the answer. Declining or timing out leaves existing participants connected.
3. Wait for D to appear in the roster. Repeat one invitation at a time until the configured limit. Incoming third calls are still busy. The host must invite additional people. Duplicate numbers and over-capacity requests are rejected.
4. Everyone can draw, listen and choose a local media source. **Mute** controls a participant’s voice only. **Upgrade to video** and **Downgrade to audio** update all guest dialogs sequentially. With video, use the caption to identify tiles from left to right, top to bottom.
5. **Remove** or **Leave conference** shrinks the roster. With at least three people left, the conference continues. If the host’s foreground dialog ends, its panel switches to another dialog. Re-enable the host microphone, playback or camera if needed. With two people left, the remaining call becomes private. **Split calls** is available only with three people. **End conference** releases all dialogs.

### Ports and resources

The first two dialogs retain the [ordinary call ports](CALL-CONTROLS.md#udp-allocation). Additional guest slots reserve consecutive UDP triples for audio, application DC and video. For UE index `i` (A = 0, B = 1) the first triple starts at `20000 + 16 × i`. Reserve `3 × (maxParticipants − 3)` ports from that base. A five-person host A uses 20000–20005 in addition to the normal ports. Host B uses 20016–20021. SIP still uses one listener per UE. The bootstrap MF also uses ephemeral UDP ports.

The chart validates collisions and extends the split-pod IMS ingress policy. Check external firewalls, UAG routing, NAT and advertised addresses separately. Published dashboard ports do not expose RTP. For Docker NAT, explicitly map the extra UDP range for every potential host.

The 8-person limit is a simulator configuration bound. An eight-person video host handles seven decoders and seven encoders. Monitor CPU throttling, packet gaps and frame rates. Adjust pod resources before scaling. Tests use local containers and synthetic signals. Operator IMS and production cluster capacity remain unverified. This is endpoint-hosted conferencing without an IMS conference factory or network MRF.

## Share a screen

Phase 16 supports one presenter at a time in each 3–8 participant conference. The host or any guest can present. Screen sharing also works in an audio-only conference with Data Channels disabled. It does not start the camera or share system audio.

1. Open the dashboard on localhost or a trusted HTTPS origin. Use a desktop browser that supports `getDisplayMedia`. For OpenShift use an HTTPS Route or HTTPS NodePort. A plain HTTP NodePort on a remote host cannot request display capture.
2. Merge two calls. On the panel of the UE that will present, select **Share screen**. The picker captures from the computer running that browser. Choose the intended tab, window or display. Prefer a separate tab or window so the dashboard does not repeat inside its own preview.
3. Confirm the presenter's number and picture on the other panels. Each additional guest sees the ongoing presentation on joining. Click a picture or focus it and press Enter for full screen. Press Escape to return.
4. Try **Upgrade to video**, **Downgrade to audio**, **Mute**, or **Share whiteboard**. The presentation uses a separate view. Voice and camera controls keep their usual meaning. **Stop sharing** on the whiteboard affects only the drawing.
5. Select **Stop screen sharing** on the presenting panel or use the browser's native stop control. Wait until **Share screen** is available on the next panel. Cancelling the picker leaves the call unchanged. Leaving as presenter, splitting or ending the conference also releases the presentation.

**Privacy.** The simulator dashboard is a shared control surface. Anyone with dashboard access can see active presentations and operate the UE panels. The subscriber label identifies the selected panel, not an authenticated individual. Enable authentication and HTTPS, restrict dashboard access and close confidential material before presenting. New guests can see an active share immediately. The simulator keeps the latest frame in memory and does not save a screen recording.

### Transport and limits

The [browser controller](../app/screen.js) captures only after a user gesture. It scales the source to fit 1280 × 720, preserves aspect ratio and sends JPEG pictures about every 150 ms. The [conference relay](../app/screen.py) runs on the hosting UE. A browser receives one feed per conference for all its panels. Slow viewers skip old pictures. There is a 480 KiB limit per frame and a 15-second idle timeout. A background tab, suspended computer or slow connection can interrupt presentation without ending the SIP calls.

The dashboard uses the existing same-origin WebSocket path, including the UE-A proxy for other hosts. With HTTPS the browser uses WSS. No new Helm port or SIP re-INVITE is required. The presentation does not traverse the IMS P-CSCF, UAG, RTP camera streams or SCTP whiteboard. External SIP clients need the lab dashboard to see it.

* Read the hosting UE's `conference.screen` status. It is null when idle and otherwise reports the presentation `id`, presenter `member` and received `frames`.
* A presenter connects to `/media/<host-panel-id>/present?conference=<conference-id>&member=<member-id>`. Use `host` for the organizer or the guest's SIP Call-ID. URL-encode identifiers. The first reply is the presentation ID. Send binary JPEG frames on this connection.
* A viewer connects to `/media/<host-panel-id>/watch` with the same conference, its own member and the current `session` ID. The dashboard multiplexes panels using the host view. Use the dashboard Origin and credentials. Stale membership, stale sessions and competing presenters are refused.
* Close the presenting socket to stop, or POST `{"conference_id":"<id>","session":"<presentation-id>","member":"<presenter-id>"}` to `/api/<host-panel-id>/stopscreen`. An old stop request cannot end a newer share.

**Troubleshooting.** If the browser cannot open the picker, check the secure origin, browser support and operating system screen recording permissions. For proxy failures verify WebSocket upgrades on `/media/` and the dashboard Origin. If capture stops, check the tab is still open and use a smaller source window. The camera and whiteboard can continue independently.

## Share a whiteboard

Phase 14 uses the existing verified whiteboard module and one application Data Channel per guest. Use compatible simulator UEs. Run the bootstrap MF included in the lab. The bundled sample works without an external application server. For mock IMS, use the sketch-enabled fixture above. On Helm use at least three UEs and enable `ims.sketch` for the lab IMS path. Confirm the registered UEs have DC capability. Allow both ADC ports on the host. See [UDP allocation](CALL-CONTROLS.md#udp-allocation). No new Service, NodePort or Route is required.

1. From A, call B and add C. [Merge two audio calls](#merge-two-audio-calls) or [merge two video calls](#merge-two-video-calls). A waiting call is also supported.
2. On the host select **Share whiteboard**. No prior DC selection is needed. Wait for **Shared whiteboard** and the participant count under every canvas. Invite another guest while sharing to replay the current drawing before live updates continue.
3. Drag on any canvas with a mouse or touch screen. On the first three panels A draws in teal, B in blue and C in brown. Try overlapping strokes from two devices. Each receives the same drawing order. The simulator sends partial strokes about every 65 ms during movement. The dashboard normally refreshes about every 300 ms, plus processing and network time.
4. Select **Upgrade to video** or **Downgrade to audio** while the board is open. Confirm the same strokes remain and continue drawing. Muting audio does not restrict drawing.
5. Any participant can use **Clear for everyone**. This clears the shared drawing immediately and cannot be undone. The host can select **Stop sharing** without ending the calls. Sharing again opens a blank board.

**Privacy and lifetime.** A fresh board has its own random room ID. Earlier two-party drawings are never copied into it. Stopping sharing, splitting or falling below three participants ends the board. An established board stays open when a guest leaves a larger group. If channel setup fails or membership changes during setup, retry sharing. Private drawings stay on their original dialogs. Existing and newly opened DC transports remain available until closed or the dialog ends. Split to manage individual DCs. The board keeps the latest 2,000 stroke segments in memory. There is no drawing archive.

### How the Data Channels carry drawings

Each SIP dialog keeps its own DTLS/SCTP association for the application. The [host relay](../app/shared_board.py) reuses open channels. If needed, it sends in-dialog re-INVITEs for bootstrap and application media. The bootstrap function supplies the subscriber profile on stream 10 and verified sketch module on stream 0. The application uses negotiated **stream 1000** on each guest link.

```text
B                         A (host)                      C
|<-- start(room) ---------|--------- start(room) ------>|
|--- ready -------------->|<-------- ready -------------|
|--- draw(stroke) ------->|                             |
|<-- update(stroke) ------|--------- update(stroke) --->|
|                         |<-------- draw(clear) --------|
|<-- update(clear) -------|--------- update(clear) ----->|
```

Guests submit strokes to the host. The host applies each event once and sends an ordered update to all guests, including the sender. Host strokes enter the same sequence. The GUI reads each UE's own copy. The JSON messages are a lab application protocol and require compatible peers. This feature does not implement an operator conference server.

**Troubleshooting.** If sharing fails, check the host message, registration capability, MF reachability, module hash, DTLS and stream 1000. The application offer may receive SIP 488 while a guest finishes bootstrap. The host retries that launch a limited number of times. Setup times out after 50 seconds. Audio and video can continue if a board fails to open. A partial setup may leave a working DC on one dialog. Retry sharing or split to manage that dialog.

## Change media during a conference

Phase 13 adds two controls for the host of any merged conference. Use the same dashboard and ports as Phase 12. Any UE may host. Guests retain their microphone, camera source and leave controls.

1. [Merge two audio calls](#merge-two-audio-calls). Enable **Start mic** and **Listen** where needed. Keep talking during the next steps.
2. Select **Upgrade to video** on the host panel. The dashboard shows **Adding video…** while the host updates each SIP dialog. Each simulated guest accepts compatible H.264 automatically. Wait for **Video conference** and two remote pictures on each panel.
3. Generated patterns are the default. Choose **Start camera** individually for live capture. Muting a participant affects voice only.
4. Select **Downgrade to audio** on the host. The dashboard shows **Stopping video…**, then **Audio conference**. Remote pictures disappear and camera capture stops. The microphones and listening controls keep their previous states. A later upgrade starts with patterns again.
5. Verify the same participant numbers and mute states remain. Repeat in either direction without splitting, holding or redialing. An initially merged video conference supports the same controls.

### Signaling and recovery

The host sends a video-only SIP re-INVITE to each guest in reverse roster order, waiting for the answer and ACK before continuing. An upgrade adds or reuses the H.264 media section. A downgrade sets its port to zero. The original SIP dialogs, PCMA RTP workers, SSRCs, mixer queues and negotiated Data Channels stay in place. Video composition starts only when every dialog has video.

While an update is pending, wait for it to finish before using another host control. Each offer has a 12-second timeout. If an offer fails, the host reports the error and attempts to return any changed leg to the prior mode. If that recovery also fails, the host pauses one-sided video, keeps mixing audio and offers both mode buttons for retry. Check the video UDP ports, SDP and SIP trace before retrying. If only one guest remains, the call becomes private.

## Participant controls

| Control | Result |
|---|---|
| **Mute** / **Unmute** | The host excludes or restores an individual voice, including its own. A muted participant can still hear the others. |
| **Remove** | The host ends the selected guest's SIP call. Other participants remain connected. |
| **Leave conference** | A guest disconnects their own call. The host and remaining guest stay connected. |
| **Split calls** | At three participants, the host keeps the previously active call connected and returns the other to hold. The dashboard shows which number will stay active. Swap or merge again as needed. |
| **End conference** | The host releases all guest dialogs. |

To replace a guest, remove that participant and invite the replacement. If only a private call remains, use **Add call** and merge again.

Mixer mute affects forwarding only. It does not disable a remote microphone or stop inbound RTP. Use **Stop mic** on a participant's panel to stop capture. Mute settings end with the conference. If the host was muted, the simulator closes its browser media connection to avoid silently re-enabling its microphone. Restart the desired controls for the private call.

## What each participant hears

| Listener | Audio sources |
|---|---|
| Host A | B and C |
| Guest B | A and C |
| Guest C | A and B |

The [mixer](../app/conference.py) decodes G.711 A-law, averages all other inputs in linear PCM and encodes a 160-sample frame every 20 ms. Each output excludes the recipient's own input. All RTP sessions keep their separate sequence numbers, SSRCs and timestamps. Short bounded queues limit delay. Missing inputs contribute silence. Mixing does not prevent acoustic feedback from speakers and microphones.

The dashboard hides private drawings and the DTMF keypad during a conference. Start sharing to use the group canvas. Split to use the private drawings or keypad again. The host rejects independent guest media changes during the conference.

The dashboard identifies local participants from the host's call IDs. An external UE or a network that rewrites Call-IDs may not display a matching guest roster. Mixing and host controls use the host's own dialogs.

## HTTP API

Read `GET /api/<panel-id>/status` on the host. Wait for `can_merge` to be true, then POST JSON to the host's command endpoint. Include `call_id` and `other_id` from the current and held calls to guard against stale requests. A successful merge request starts negotiation. Wait until `conference_pending` is null and `conference` contains an ID and three members. The host reports `conference.kind` as `audio` or `video` based on both negotiated calls. Mixed pairs reject `merge` with HTTP 409. Use that ID on subsequent requests. The host member ID is `host`. Each guest member ID is its SIP Call-ID, independent of its displayed number.

| Command | JSON fields |
|---|---|
| `merge` | Optional call IDs, or an empty object |
| `invite` | `conference_id` and `destination` as a subscriber string |
| `cancelinvite` | `conference_id` while the outgoing invitation is pending |
| `share` | `conference_id` to open a new shared canvas on the host |
| `unshare` | `conference_id` to stop sharing |
| `draw` | `room` and `item` on any participating UE |
| `upgrade` | `conference_id` to add video to all calls |
| `downgrade` | `conference_id` to stop video on all calls |
| `mute` | `conference_id`, `member`, `muted` as a boolean |
| `remove` | `conference_id`, `member` for a guest |
| `split` | `conference_id` |
| `endconference` | `conference_id` |

Read `conference.limit`, `conference.members` and `conference.inviting` on the host. For example, POST `{"conference_id":"<id>","destination":"10004"}` to `/api/10001/invite`. Wait for `conference_pending` to clear and confirm membership before the next invitation. The conference ID stays stable across membership changes. Joining a shared board may take additional time.

After `POST /api/<host-panel-id>/share`, wait for host `conference.whiteboard` to change from `opening` to `open`. Check `conference.board_error` on failure. Read `shared_board.room` and `shared_board.items` from each participant's status. The private `board` is separate. To draw, POST the following JSON to `/api/<participant-panel-id>/draw` using the current room ID.

```json
{"room":"<room-id>","item":{"pointList":[{"x":50,"y":80},{"x":240,"y":180}],"color":"#006f67","width":6}}
```

Use `{"room":"<room-id>","item":{"clear":true}}` to clear. The canvas uses 920 × 480 coordinates. Send up to 512 points per segment. Stale room IDs return HTTP 409. Malformed strokes return HTTP 400.

For either media command, POST to `/api/<host-panel-id>/upgrade` or `/api/<host-panel-id>/downgrade` with JSON such as `{"conference_id":"<current-id>"}`. A successful HTTP response acknowledges the request. Poll status until `conference_pending` is null. Check the same `conference.id`, the requested `conference.kind`, an empty `conference.media_error` and `conference.partial` set to false. Pending values include `upgrade`, `downgrade` and `rollback`. A stale ID, conflicting request or duplicate target mode returns HTTP 409.

Guests use the existing `end` command. A stale conference ID returns HTTP 409. A new merge creates a new conference ID.

## Integration tests

Use the idle four-UE fixture with the default subscriber numbers. These tests make and end calls. Install aiohttp and PyAV from `requirements.txt` for the media test and [Playwright with Chromium](DTMF.md#regression-tests) for the GUI test.

```bash
LAB_PORT=8130 python3 tests/conference_media.py
LAB_PORT=8130 TEST_PARTICIPANTS=4 python3 tests/multiparty.py
LAB_URL=http://127.0.0.1:8130 python3 tests/screen_ui.py
LAB_URL=http://127.0.0.1:8130 python3 tests/conference_ui.py
docker compose -p lab-four --project-directory "$PWD" -f private/four.json down
```

The [screen test](../tests/screen_ui.py) uses a generated changing picture in place of the system picker. It sends frames through the real dashboard relay to a second browser page. It covers late joining, cancellation, rotating presenters, browser stop, remote stop, presenter departure and conference teardown. It defaults to four UEs. For a larger fixture set `TEST_PARTICIPANTS` to the provisioned conference size from 4 to 8. The media suite checks competing and stale requests, identical screen frames, active shared drawing and mixed audio during video changes. The native permission picker still requires a manual check on the intended workstation.

The multi-party test checks the limit, duplicate requests, late board replay, drawing by each participant, video tile colours, media switching, removal of the original foreground guest and cleanup. Set `TEST_PARTICIPANTS` to match the configured limit for 4–8 people. The browser test rotates all four hosts in audio and video mode, draws from each panel and checks pixels on all participating canvases before releasing the mouse. It checks guest clearing and host stop. The media integration test checks simultaneous writes, identical event order, stale room rejection, preservation across media changes and private drawing isolation after splitting.

The Phase 13 checks run a round trip while feeding three independent audio sources. They compare call IDs, audio SSRCs, advancing RTP counters, mixed playback, the conference ID and DC state. The synthetic playback check flags gaps of 500 ms or more. This detects extended pauses and does not certify gap-free real-network audio. The shared direct Docker fixture also blocks UE-D’s video port, verifies SIP 488 and rollback, and retries. The browser suite switches modes with a guest muted on each of four hosts, starting in both modes.

The media test injects three distinct synthetic signals over the browser WebSocket interface. It checks the returned audio for both expected sources, absence of self-audio, and individual mute and unmute. It also checks mixed-pair rejection, split, re-merge, stale commands, guest departure, participant removal and preservation of an existing DC. The video test feeds red, green and blue camera frames, checks both tile positions on all three decoded views, checks the audio clock and confirms a full-frame private view after splitting. The browser test rotates audio and video hosting across four panels and covers both outgoing and waiting calls. GitHub Actions runs the browser test and the Docker simulations of the Helm layouts before publishing.
