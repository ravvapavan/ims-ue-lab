#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
chart=charts/ue-lab
image=registry.example.org/team/ue-lab
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
for mode in direct ims; do
  opts=(--set "image.repository=$image")
  if [[ $mode == ims ]]; then opts+=(-f deploy/ims.example.yaml); fi
  helm lint "$chart" --strict "${opts[@]}"
  helm template pair "$chart" "${opts[@]}" > "$work/$mode.yaml"
done
for invalid in mode=ims mode=other accounts.a.video_port=5070 accounts.b.password=placeholder; do
  if helm template pair "$chart" --set image.repository="$image" --set "$invalid" >/dev/null 2>&1; then
    echo "Unexpected success for $invalid" >&2; exit 1
  fi
done
python3 - "$work" <<'PY'
import sys,yaml
from pathlib import Path
for mode in ("direct","ims"):
    cm,deploy=yaml.safe_load_all((Path(sys.argv[1])/(mode+".yaml")).read_text())
    files={k:yaml.safe_load(v) for k,v in cm["data"].items()}
    assert files["ims.yaml"]["mode"]==mode
    spec=deploy["spec"]["template"]["spec"]
    assert spec["volumes"][0]["configMap"]["name"]==cm["metadata"]["name"]
    for i,container in enumerate(spec["containers"]):
        assert container["image"].endswith(":latest")
        refs=[e["valueFrom"]["secretKeyRef"]["key"] for e in container["env"] if "secretKeyRef" in e.get("valueFrom",{})]
        assert refs==([files["ue-"+"ab"[i]+".yaml"]["password_env"]] if i<2 and mode=="ims" else [])
    if mode=="direct":
        for k,config in files.items():
            assert config==yaml.safe_load((Path("config")/k).read_text()),k
print("PASS chart defaults, validation and password references")
PY
python3 tests/chart_access.py
