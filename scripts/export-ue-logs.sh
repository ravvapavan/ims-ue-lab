#!/usr/bin/env bash
# Snapshot the focused call on each UE via the dashboard inside UE-A.
set -euo pipefail
umask 077
ns=${1:-ims-ue-lab}
release=${2:-ims-ue-lab}
dest=$(mktemp "./ue-trace-XXXXXXXX")
oc -n "$ns" exec -i "deployment/$release-ue" -c ue-a -- python - <<'PY' | tee "$dest"
import json, os
from urllib.request import urlopen

def get(path):
    with urlopen("http://127.0.0.1:" + os.getenv("UE_WEB_BASE", "8080") + "/" + path, timeout=8) as response:
        return json.load(response)

for i, uid in enumerate(get("ues")):
    state = get(f"api/{uid}/status")
    net = state["network"]
    print("UE-" + chr(65+i), net["mode"], net.get("proxy", ""), net.get("registration", ""))
    for event in reversed(state["log"]):
        print(event.rstrip())
PY
echo "Saved to $dest" >&2
