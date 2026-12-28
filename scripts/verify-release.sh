#!/usr/bin/env bash
# Called from image.yml after publishing the multi-platform commit tag.
set -euo pipefail

report() {
  printf '%s\n' "$*" | tee -a "$GITHUB_STEP_SUMMARY"
}

check_tag() {
  local ref=$1 actual="" attempt
  for attempt in 1 2 3 4 5; do
    if actual=$(docker buildx imagetools inspect "$ref" | awk '$1=="Digest:" {print $2}') &&
       [[ "$actual" == "$DIGEST" ]]; then
      report "- Verified $ref at $actual"
      return
    fi
    echo "Attempt $attempt for $ref returned ${actual:-no digest}, expected $DIGEST"
    if (( attempt < 5 )); then sleep 5; fi
  done
  report "- FAILED $ref returned ${actual:-no digest}, expected $DIGEST"
  return 1
}

check_container() (
  set -euo pipefail
  local platform=$1 ref=$2 cid revision
  cid=$(docker run -d --platform "$platform" -e SIDE=0 -e UE_COUNT=2 \
    -e UE_MODE=direct -e UE_CONFIG_MANAGED=true -e BIND=127.0.0.1 \
    -e DASHBOARD_BIND=0.0.0.0 "$ref")
  trap 'docker rm -f "$cid" >/dev/null' EXIT
  revision=$(docker inspect --format '{{index .Config.Labels "org.opencontainers.image.revision"}}' "$cid")
  if [[ "$revision" != "$GITHUB_SHA" ]]; then
    echo "Wrong revision on $platform: $revision" >&2
    exit 1
  fi
  # Compare the actual packaged files with the exact checkout tested by CI.
  (cd app && sha256sum trace_log.py lab.py index.html) | docker exec -i "$cid" sha256sum -c -
  docker exec -i "$cid" python - <<'PY'
import json
import socket
import time
import urllib.request
import trace_log

ip = socket.gethostbyname(socket.gethostname())
if ip.startswith("127."):
    raise SystemExit("No non-loopback address for the dashboard test")
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
for attempt in range(30):
    try:
        with opener.open(f"http://{ip}:8080/ues", timeout=2) as response:
            ids = json.load(response)
        if ids != ["10001", "10002"]:
            raise SystemExit(f"Unexpected /ues response: {ids!r}")
        print(f"Dashboard reachable at {ip}:8080/ues for {ids}")
        break
    except OSError:
        if attempt == 29:
            raise
        time.sleep(1)
PY
  report "- $platform passed revision, file hashes, trace_log import and non-loopback /ues checks"
)

verify_release() {
  local index arch child head_sha
  [[ "$DIGEST" =~ ^sha256:[0-9a-f]{64}$ ]] || return 1
  report "### Image verification for $GITHUB_SHA"
  report "- Build index $DIGEST"
  check_tag "$IMAGE:sha-$GITHUB_SHA"
  index=$(docker buildx imagetools inspect --raw "$IMAGE@$DIGEST")
  for arch in amd64 arm64; do
    child=$(jq -er --arg arch "$arch" '[.manifests[] | select(.platform.os=="linux" and .platform.architecture==$arch)] | if length==1 then .[0].digest else error("Expected one Linux manifest for "+$arch) end' <<<"$index")
    report "- Testing linux/$arch manifest $child"
    check_container "linux/$arch" "$IMAGE@$child"
  done

  head_sha=$(git ls-remote --exit-code origin refs/heads/main | cut -f1)
  if [[ "$head_sha" != "$GITHUB_SHA" ]]; then
    report "- Promotion skipped because main moved to $head_sha"
    return
  fi
  docker buildx imagetools create --tag "$IMAGE:latest" "$IMAGE@$DIGEST"
  check_tag "$IMAGE:sha-$GITHUB_SHA"
  check_tag "$IMAGE:latest"
  report "- Release verified. Pin $IMAGE@$DIGEST for reproducible deployments."
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
  verify_release
fi
