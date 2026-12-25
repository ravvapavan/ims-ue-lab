# Phase 10 · Hold, call waiting and swapping

Each provisioned UE has two ordinary call slots, optional [conference slots](CONFERENCE.md#ports-and-resources), a shared SIP listener and one IMS registration when using IMS. In ordinary call mode the two dialogs alternate between active and held. Both dialogs have their own SIP Call-ID, routing, media sockets, SDP, DTMF history and whiteboard. For simultaneous audio and video, see [conference mixing](CONFERENCE.md).

## Start a local lab

Use the original two-UE Compose setup for hold and resume. Use at least three subscribers for a second call or call waiting. The four-UE fixture also lets you verify busy handling.

```bash
mkdir -p private
python3 scripts/local-ues.py 4 > private/four.json
export LAB_PORT=8130
docker compose -p lab-four --project-directory "$PWD" -f private/four.json up -d --build
```

Open [the dashboard](http://127.0.0.1:8130/) and refresh any older tabs. For the mock IMS alternative, use `python3 scripts/local-ues.py 4 --mock-ims > private/four.json` before starting the project. Wait for all four registrations. See [provisioning](PROVISIONING.md) for account and Helm options.

## Exercise the controls

1. Call **10002** from UE-A and answer on UE-B. Select **Hold** on A. A shows **On hold** and B shows **Held by peer**. Select **Resume** on A. Either endpoint can initiate a hold, and the endpoint that initiated it resumes it.
2. On A expand **Add call**, enter **10003**, select the second call type and click **Start second call**. The first call goes on hold before the second INVITE. Answer on C. A now shows C as the current call and B as held.
3. Select **Swap calls** on A. Verify B resumes and C is held. Swap again. Check the active number before sending DTMF or sharing media.
4. Select **End held call** to release only the background dialog. Alternatively, **End call** releases the foreground dialog and resumes the remaining locally held call. **Cancel call** cancels an outgoing attempt before answer. A rejected or cancelled second attempt returns to the first call.
5. Test call waiting with A and B connected and C idle. Call **10001** from C. A shows a waiting banner with the incoming number and call type. **Reject waiting** leaves A and B connected. Repeat and select **Hold & answer** to put B on hold and answer C. If B was already locally held the button reads **Answer waiting**.
6. With both slots occupied, a further incoming INVITE receives 486 Busy Here. The local dashboard also disables dialing a destination with no free slot. A waiting caller can cancel without disturbing the active call.

A peer-held call cannot be resumed locally. While it is held, you can reject a waiting call or end the current one. Wait for the peer to resume before switching from a peer-held call. Controls can be temporarily disabled during a pending re-INVITE.

## Media and signalling

The simulator sends an in-dialog SIP re-INVITE with a higher SDP origin version and `a=inactive` on active audio and video sections. It resumes with `a=sendrecv`. The existing 200 OK and ACK processing commits the change. An incoming direction-only `sendonly` hold receives a `recvonly` answer. The lab pauses both media directions. It does not play music on hold.

Hold stops PCMA, H.264 and queued DTMF. The same RTP session resumes. The browser releases live microphone, camera and playback controls on hold or a call change. Re-enable devices on the intended call after resuming. Generated media is the fallback. DC m-lines retain their direction and associations. The held whiteboard can still receive updates. The dashboard displays the foreground dialog's data. Use only trusted applications and lab numbers.

The simulator expects direction-only updates with stable addresses, codecs and media sections. An IMS network that rewrites SDP or moves media to an announcement server may require additional support. Check IMS AS supplementary-service provisioning, concurrent dialog limits, UAG routing, SIP responses and the negotiated SDP in your lab. The local proxy exercises endpoint behavior and Digest challenges. It does not implement an operator TAS.

## UDP allocation

Each UE keeps its existing SIP port. The second slot reserves the next UDP port above **each** configured media port. Slots stay attached to their original dialogs across swaps. For example, ending the first call does not move the surviving second call to a different port.

| UE-A default | First slot | Second slot |
|---|---:|---:|
| SIP | 5060 | 5060 |
| Audio and DTMF | 5062 | 5063 |
| Application DC | 5064 | 5065 |
| H.264 | 5066 | 5067 |

Allow both sets of ports on the IMS return path, including any firewall, NAT or UAG. The bootstrap mock MF also uses ephemeral lab UDP sockets. The simulator does not generate separate RTCP streams. Check for conflicting RTP/RTCP reservations before assigning ports in a shared network. The chart validates collisions and updates the split-pod policies. The optional [Docker NAT override](../compose.ports.yaml) includes the default second ports for A and B. Update custom mappings separately. Use the 0.11.0 chart with the matching image.

## HTTP API

Read `GET /api/10001/status` before a command. The top-level fields describe the selected call. `held`, `remote_held`, `waiting`, `can_wait` and `other_call` describe the line state. `other_call` is null or contains the second dialog's identity, party, state, media and pending flags. Poll until `dc_pending` clears and the expected state is visible. A successful POST starts an operation and does not guarantee SIP acceptance.

Use JSON POSTs at `/api/<panel-id>/<command>`. Send an empty JSON object unless a payload is listed. Include `call_id` and `other_id` from the current status to reject stale actions. Use an empty string for an absent dialog.

| Command | Effect |
|---|---|
| `hold`, `resume` | Pause or resume the selected dialog |
| `second` | Hold and dial, e.g. `{"destination":"10003","mode":"audio"}` |
| `acceptwaiting`, `rejectwaiting` | Handle the waiting INVITE |
| `swap` | Hold the selected dialog and resume the other |
| `cancel` | Cancel an outgoing attempt |
| `end`, `endheld` | Release the current or held dialog |

## Tests and cleanup

Run against the idle four-UE fixture with default numbers. The tests place and release calls.

```bash
LAB_PORT=8130 python3 tests/multi.py
LAB_URL=http://127.0.0.1:8130 python3 tests/lines_ui.py
docker compose -p lab-four --project-directory "$PWD" -f private/four.json down
```

The UI test needs Playwright and Chromium as described in the [DTMF test guide](DTMF.md#regression-tests). CI also runs the four-account API suite against rendered shared and split deployments in Docker, then checks the existing video and Data Channel transitions.
