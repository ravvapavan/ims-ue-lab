# Run the two-UE lab locally

## Quick start

Use Docker Compose v2 from the repository root. The default pair calls directly without IMS credentials. On Windows, use Docker Desktop with Linux containers and run the shell commands in WSL. **Native Windows Python has a reported failure on the second whiteboard call.** Use Compose for repeat calls.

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
These native commands target **macOS and Linux**. On Windows use the Compose quick start above. With 8080, 8081, 8110 and the UDP ports free, use Python 3.12.

    python3.12 -m venv .venv
    .venv/bin/python -m pip install -r requirements.txt -r requirements-ims.txt
    .venv/bin/python run.py

Use http://127.0.0.1:8080 and run LAB_PORT=8080 python3 smoke.py separately. Ctrl-C stops the processes.


## Next steps

- [Configure accounts and SIP registration](IMS.md) or [provision more UEs](PROVISIONING.md).
- [Add Data Channels during audio](IMS.md#change-dc-during-an-audio-call), [switch video](IMS.md#start-or-stop-video-during-a-call) or [use the camera and microphone](IMS.md#browser-camera-microphone-and-playback).
- Try [DTMF](DTMF.md), [hold and swap](CALL-CONTROLS.md) or [conference calls](CONFERENCE.md).
