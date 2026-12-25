#!/usr/bin/env bash
# Create or rotate a namespaced Secret without passwords in shell arguments.
set -euo pipefail
set +x
namespace=${1:?Usage: scripts/sip-secret.sh NAMESPACE [SECRET_NAME] [UE_COUNT]}
secret=${2:-ue-sip}
cli=${KUBE_CLI:-oc}
umask 077
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
printf 'Target context %s, namespace %s, Secret %s\n' "$("$cli" config current-context)" "$namespace" "$secret"
count=${3:-2}
[[ $count =~ ^([2-9]|1[0-9]|2[0-6])$ ]] || { echo "UE count must be 2 to 26" >&2; exit 1; }
letters=ABCDEFGHIJKLMNOPQRSTUVWXYZ
for ((i=0; i<count; i++)); do
  side=${letters:i:1}
  IFS= read -r -s -p "UE-$side SIP Digest password: " value
  printf '\n'
  [[ -n $value ]] || { echo 'Empty password rejected' >&2; exit 1; }
  printf %s "$value" > "$work/UE_${side}_PASSWORD"
  unset value
done
"$cli" -n "$namespace" create secret generic "$secret" --from-file="$work" --dry-run=client -o yaml |
  "$cli" -n "$namespace" apply --server-side --field-manager=ue-lab-secret -f -
