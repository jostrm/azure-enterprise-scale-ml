#!/usr/bin/env bash
# Prints the Log Analytics workspace ID that the common pipeline resolved (13-rgLevel output logAnalyticsTarget,
# see modules/diagnostics/readme.md). Read only. Prints nothing and warns when the deployment or the output is
# missing, so that a caller can skip its diagnostic setting instead of failing.
# Usage: common-logging-target.sh <subscription-id> <13-rgLevel deployment name>
set -euo pipefail

subscription="${1:?subscription id required}"
deployment="${2:?deployment name required}"

if ! outputs="$(az deployment sub show --subscription "$subscription" --name "$deployment" \
    --query properties.outputs --output json 2>/dev/null)"; then
  printf 'WARNING: Common deployment %s was not found; no diagnostic setting is written.\n' "$deployment" >&2
  exit 0
fi
workspace_id="$(printf '%s' "$outputs" | python3 -c '
import json, sys
try:
    data = json.load(sys.stdin) or {}
except ValueError:
    data = {}
print(((data.get("logAnalyticsTarget") or {}).get("value") or {}).get("id") or "")
')"
if [[ -z "$workspace_id" ]]; then
  printf 'WARNING: Common deployment %s has no logAnalyticsTarget output; no diagnostic setting is written.\n' "$deployment" >&2
  exit 0
fi
printf '%s\n' "$workspace_id"
