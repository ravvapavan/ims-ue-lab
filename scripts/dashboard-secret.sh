#!/usr/bin/env bash
set +x
set -euo pipefail
namespace=${1:?Usage: bash scripts/dashboard-secret.sh NAMESPACE [SECRET_NAME]}
secret=${2:-ue-dashboard}
cli=${KUBE_CLI:-oc}
umask 077
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
printf 'Target context %s, namespace %s, Secret %s\n' "$("$cli" config current-context)" "$namespace" "$secret"
IFS= read -r -p "Dashboard username: " username
IFS= read -r -s -p "Dashboard password: " password
printf '\n'
if [[ -z $username || $username == *:* || -z $password ]]; then
  echo 'Enter a nonempty username without a colon and a nonempty password.' >&2
  exit 1
fi
printf %s "$username" > "$work/username"
printf %s "$password" > "$work/password"
unset username password
"$cli" -n "$namespace" create secret generic "$secret" --from-file="$work" --dry-run=client -o yaml |
  "$cli" -n "$namespace" apply --server-side --field-manager=ue-dashboard-secret -f -
