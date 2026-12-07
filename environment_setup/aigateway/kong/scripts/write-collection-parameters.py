"""Serialize opt-in ACI collection parameters without printing workspace credentials."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import sys


def main() -> int:
    enabled = os.environ.get("KONG_GATEWAY_LOG_ANALYTICS_ENABLED", "").strip()
    # Unset optional ADO variables remain literal macros in an environment block.
    if not enabled or enabled == "$(kongGatewayLogAnalyticsEnabled)":
        enabled = "false"
    if enabled not in {"true", "false"}:
        raise ValueError("Kong Log Analytics enablement must be true or false")
    workspace = os.environ.get("KONG_GATEWAY_LOG_ANALYTICS_WORKSPACE_ID", "").strip()
    key = os.environ.get("KONG_GATEWAY_LOG_ANALYTICS_WORKSPACE_KEY", "")
    if enabled == "true":
        if not re.fullmatch(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", workspace):
            raise ValueError("Enabled Kong collection requires the existing workspace customer ID UUID")
        if not key.strip() or key.startswith("$(") or any(ord(char) < 32 for char in key):
            raise ValueError("Enabled Kong collection requires a workspace credential from the secret store")
    else:
        workspace, key = "", ""
    parameters = {
        "logAnalyticsEnabled": {"value": enabled == "true"},
        "logAnalyticsWorkspaceId": {"value": workspace},
        "logAnalyticsWorkspaceKey": {"value": key},
    }
    consumer_key = os.environ.get("KONG_CONSUMER_API_KEY", "")
    if consumer_key:
        if consumer_key.startswith(("$(", "${")) or len(consumer_key) > 512 or any(char.isspace() or ord(char) < 32 for char in consumer_key):
            raise ValueError("Kong key must be supplied by the secret store")
        parameters["kongConsumerApiKey"] = {"value": consumer_key}
    output = Path(sys.argv[1])
    descriptor = os.open(output, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        json.dump({"parameters": parameters}, handle)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError, IndexError):
        sys.exit("Invalid Kong collection settings or unavailable output path; no credentials printed.")
