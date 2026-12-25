# Two-UE lab with bootstrap media function

See [Multi-party audio, video, live mode changes and shared drawing](CONFERENCE.md) for local mixing and participant controls. See [Phase 10 call controls](CALL-CONTROLS.md) for hold, call waiting and swapping. DTMF targets the selected active call. Hold clears pending digits.


For Phase 9, see [multi-UE provisioning and destination dialing](PROVISIONING.md). Two-UE examples below use the default pair.


Either UE can [start or stop video during a call](IMS.md#start-or-stop-video-during-a-call) without closing the whiteboard.

Start with the [browser camera and microphone guide](IMS.md#browser-camera-microphone-and-playback) or open the [live IMS dashboard](http://127.0.0.1:8105/). After answer, start the mic on one UE and listen on the other. Camera access is optional during video calls.

Open the [H.264 video lab](http://127.0.0.1:8101/) or follow the [video setup and tests](IMS.md#h264-video-and-mid-call-dc).

See [mid-call controls and testing](IMS.md#change-dc-during-an-audio-call) for the audio-first workflow.

Open **Network & accounts** on UE-A to edit both accounts and switch modes without rebuilding. See [browser setup and credential storage](IMS.md#configure-both-ues-in-the-browser).

For REGISTER, Digest, SIP proxy routing and per-UE YAML settings see [IMS setup](IMS.md). Direct mode remains the default.

Start from the repository root with Docker Compose v2. The project name keeps this lab separate from older ue-lab containers.

    export LAB_PORT=8092
    docker compose -p ue-bdc up -d --build
    docker compose -p ue-bdc ps

Open http://127.0.0.1:8092. Select **Audio + bootstrap DC + whiteboard**, call 10002 from A and answer on B. Wait for both boards to show Ready to draw. Drag on either canvas and release. Check the sketch TX/RX counters and expand the trace for SIP, local bootstrap SDP and HTTP response sizes. End the call or use Reset all UEs for a stalled session.

From an idle dashboard run the following test. It resets both UEs, calls both directions, checks RTP silence, bootstrap downloads and exact module bytes, exercises multi-packet strokes and clearing, then checks release and rejection.

    LAB_PORT=8092 python3 smoke.py

To inspect logs or stop only this lab use

    docker compose -p ue-bdc logs --tail 60
    docker compose -p ue-bdc down

## What runs
* Two Python 3.12 peers use SIP/UDP ports 5060 and 5070, PCMA silence on 5062 and 5072, DTLS/SCTP on 5064 and 5074, and optional H.264 on 5066 and 5076. Stream 1000 carries drawing events. The browser controls the UEs over local HTTP. The actual sketch messages travel between peers over SCTP.
* Each UE also opens a separate DTLS/SCTP association with the mock MF. The bootstrap SDP travels through a private HTTP control API on port 8110 after answer. Both ordered HTTP streams share that association. Stream 10 retrieves a lab user profile, stream 0 retrieves the adapted sketch JS. Both BDC labels show the combined bootstrap status. The MF can retrieve the module from a [configured DC application server](IMS.md#download-a-whiteboard-from-a-dc-application-server). Each UE verifies the module against the bundled hash or an explicitly trusted build hash before browser import.
* See NOTICE for the adapted GSMA sample. No Android package or TS.66 runtime. Direct and simulated IMS modes support DC re-INVITEs. The MF allocation API is local. Operator conformance remains outside this lab. The transport uses private aiortc 1.14 APIs and a full DTLS BIO read on local UDP. Use only on isolated systems. No authentication or packet-loss recovery. Recreate both peers if their IPs change.
* CI runs tests. On main, successful push and manual runs publish to GHCR automatically after all tests pass.

## Native alternative
With 8080, 8081, 8110 and the UDP ports free, use Python 3.12.

    python3.12 -m venv .venv
    .venv/bin/python -m pip install -r requirements.txt -r requirements-ims.txt
    .venv/bin/python run.py

Use http://127.0.0.1:8080 and run LAB_PORT=8080 python3 smoke.py separately. Ctrl-C stops the processes.
