# Phase 8 · In-call DTMF

See [Phase 10 call controls](CALL-CONTROLS.md) for hold, call waiting and swapping. DTMF targets the selected active call. Hold clears pending digits.


Both endpoints send and receive [RFC 4733 telephone events](https://www.rfc-editor.org/rfc/rfc4733.html) in direct and IMS calls. The keypad sends digits to the current participant. Use the [destination field](PROVISIONING.md) before calling. The keypad is hidden during a [merged audio or video conference](CONFERENCE.md).

## Try it locally

From the repository root, run `docker compose up -d --build`. Open [the dashboard](http://127.0.0.1:8092/) and refresh the page if an older version was open.

1. Select Audio only on UE-A, click **Call 10002** and answer on UE-B.
2. Expand **DTMF keypad** on UE-A. Press **5** once. UE-B should show **5** under **Received DTMF**.
3. Enter `1123#` in the sequence box and press **Send**. UE-B should now show `51123#`. Each keypad button sends immediately. Only typed sequences need Send.
4. Send `*0#` from UE-B. Check UE-A's own received display.
5. Start video or enable DC and repeat. Stop video and disable DC. The same call retains its digits.
6. End the call. Both queues and received histories clear.

Each request accepts 1–32 negotiated keys. The keypad provides 0–9, * and #. The text field also accepts A–D when negotiated. Up to 64 keys may be pending at once. The received display keeps the latest 128 keys in memory for the current call. Pending shows local transmission progress. RTP has no delivery confirmation. Use dummy digits only. Anyone with dashboard access can view the received sequence, and RTP is unencrypted.

## Verify signalling and packets

Open the SIP, SDP & bootstrap trace. A default offer includes the following audio lines, with the actual audio port for that UE.

```sdp
m=audio 5062 RTP/AVP 8 101
a=rtpmap:8 PCMA/8000
a=rtpmap:101 telephone-event/8000
a=fmtp:101 0-15
```

The answering UE accepts a compatible dynamic payload from 96–127 and respects the advertised event set. If no compatible mapping is agreed, PCMA continues and the dashboard reports DTMF unavailable. A UAG must forward the negotiated event payload in both directions. Check both SDP bodies and the audio RTP path if the receiver sees nothing.

Events use the audio UDP socket, sequence space, SSRC and 8 kHz clock. The sender substitutes event packets for 160 ms of speech per digit, followed by a 100 ms interdigit gap with PCMA resumed. The marker starts the event, timestamps stay fixed, and duration grows to 1280 samples. Three final packets carry the end bit. The receiver counts each event once even if the first report is lost. PCMA counters exclude event packets. No local tone playback, in-band detector or SIP INFO fallback is provided.

## HTTP example

Run during a connected call on the default local dashboard. The first two API panels keep IDs 10001 and 10002 even when IMS subscriber numbers differ. See GET /ues for the full list.

```bash
curl -fsS -H 'Content-Type: application/json' -d '{"digits":"1123#"}' \
  http://127.0.0.1:8092/api/10001/dtmf
sleep 2
curl -fsS http://127.0.0.1:8092/api/10002/status | python3 -c 'import json,sys; print(json.load(sys.stdin)["dtmf"])'
```

Reverse the panel IDs to send from B. Include the current sender's `call_id` from status to reject a stale request. HTTP 400 indicates invalid digits or queue overflow. HTTP 409 means the call has changed, is disconnected or lacks negotiation.

## Regression tests

Run `PYTHONPATH=app python3 -m unittest discover -s tests -p test_dtmf.py` for SDP, packet timing, duplicate handling and input bounds. With both UEs idle and DC enabled, run `LAB_PORT=8092 python3 tests/midcall.py`. This places six calls and tests both directions before and after media changes. CI runs it against direct and mock IMS Compose labs and both rendered Helm layouts in Docker.

For an optional browser check, install Playwright in a test environment with `python -m pip install playwright` and `python -m playwright install chromium`. Start the default direct pair, then run `python tests/dtmf_ui.py`. Override `LAB_URL` or `CHROMIUM_PATH` if needed.
