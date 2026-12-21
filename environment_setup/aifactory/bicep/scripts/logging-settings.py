#!/usr/bin/env python3
"""Normalize and check the logging settings once per pipeline job, before any deployment step.

See ../modules/diagnostics/readme.md. Reads each setting from the environment under its variables.json name.
A value that is missing, empty or an unexpanded Azure DevOps macro such as "$(logAnalyticsRetentionDays)"
(a variables.yaml from before the setting) takes the documented default, so an existing Factory deploys as
before. Values are validated, then written back for the steps that follow:

  --format azure-devops   ##vso[task.setvariable] for each setting
  --format github         appended to $GITHUB_ENV (when set)

It also prints where the logs go when enableHubLoggingWorkspace is true, and the warning for a Factory that has
no hub. The workspace itself is resolved in Bicep (modules/common/logging.bicep); this script never calls Azure.
Standard library only.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from typing import Mapping

# variables.json name -> (default, kind)
SETTINGS: dict[str, tuple[str, str]] = {
    "logAnalyticsRetentionDays": ("30", "days"),
    "enableHubLoggingWorkspace": ("false", "bool"),
    "hubLogAnalyticsWorkspaceId": ("", "workspace"),
    "updateDiagnosticSettings": ("false", "bool"),
    "enableVmMonitoring": ("true", "bool"),
    "enableAksContainerInsights": ("false", "bool"),
    "skipDiagACR": ("false", "bool"),
    "skipDiagAOAI": ("false", "bool"),
    "skipDiagDocIntelligence": ("false", "bool"),
    "skipDiagAISearch": ("false", "bool"),
    "skipDiagAIServices": ("false", "bool"),
    # Own-hub intent; the templates now pass it to Bicep, so an older variables file needs its default too.
    "enableAIFactoryHub": ("false", "bool"),
}
# Read only, to describe the hub mode.
HUB_INPUTS = ("centralDnsZoneByPolicyInHub", "access_hub_mode", "setup_hub_access",
              "privDnsSubscription_param", "privDnsResourceGroup_param")
WORKSPACE_ID = re.compile(r"^/subscriptions/[0-9A-Fa-f-]{36}/resourceGroups/[^/]+/providers/"
                          r"Microsoft\.OperationalInsights/workspaces/[^/]+$", re.I)


def raw(environ: Mapping[str, str], name: str) -> str:
    """The value, or '' when it is missing or an unexpanded Azure DevOps macro."""
    value = environ.get(name, "").strip()
    return "" if re.fullmatch(r"\$\([^)]*\)", value) else value


def is_true(value: str) -> bool:
    return value.strip().lower() == "true"


def placeholder(value: str) -> bool:
    return not value or "<todo>" in value.lower()


def hub_mode(environ: Mapping[str, str]) -> str:
    """externalHub wins over ownHub, as in variables.yaml; standalone otherwise."""
    if is_true(raw(environ, "centralDnsZoneByPolicyInHub")):
        return "externalHub"
    if is_true(raw(environ, "enableAIFactoryHub")) or (
            raw(environ, "access_hub_mode").lower() == "integrated" and is_true(raw(environ, "setup_hub_access"))):
        return "ownHub"
    return "standalone"


def normalize(environ: Mapping[str, str]) -> tuple[dict[str, str], list[str], list[str], list[str]]:
    """Return (values, notices, warnings, errors)."""
    values, notices, warnings, errors = {}, [], [], []
    for name, (default, kind) in SETTINGS.items():
        value = raw(environ, name) or default
        if kind == "bool":
            if value.lower() not in ("true", "false"):
                errors.append(f"{name} must be true or false, not {value!r}.")
            value = value.lower()
        elif kind == "days":
            if not value.isdigit() or not 7 <= int(value) <= 730:
                errors.append(f"{name} must be a whole number of days from 7 to 730, not {value!r}.")
        elif kind == "workspace" and value and not WORKSPACE_ID.match(value):
            errors.append(f"{name} must be the full resource ID of a Log Analytics workspace "
                          "(/subscriptions/<id>/resourceGroups/<rg>/providers/Microsoft.OperationalInsights/"
                          f"workspaces/<name>), not {value!r}.")
        values[name] = value

    if values["updateDiagnosticSettings"] == "true":
        notices.append("updateDiagnosticSettings is true: ESAF rewrites its own diagnostic settings on existing "
                       "resources in this run. Set it back to false afterwards.")
    if values["enableHubLoggingWorkspace"] != "true":
        if values["hubLogAnalyticsWorkspaceId"]:
            warnings.append("hubLogAnalyticsWorkspaceId is set but enableHubLoggingWorkspace is false: logs go to "
                            "the common workspace of each environment.")
        return values, notices, warnings, errors

    mode = hub_mode(environ)
    if values["hubLogAnalyticsWorkspaceId"]:
        notices.append(f"Hub logging ({mode}): every environment sends logs to "
                       f"{values['hubLogAnalyticsWorkspaceId']}. ESAF does not change that workspace.")
    elif mode == "externalHub":
        subscription = raw(environ, "privDnsSubscription_param")
        group = raw(environ, "privDnsResourceGroup_param")
        if placeholder(subscription) or placeholder(group):
            errors.append("enableHubLoggingWorkspace with an external hub needs privDnsSubscription_param and "
                          "privDnsResourceGroup_param, or hubLogAnalyticsWorkspaceId.")
        else:
            notices.append(f"Hub logging (external hub): every environment sends logs to la-esaf-hub-<location> in "
                           f"subscription {subscription}, resource group {group}. The common pipeline creates it.")
    elif mode == "ownHub":
        notices.append("Hub logging (own hub): every environment sends logs to the Dev common workspace. "
                       "Run the Dev common pipeline before Stage and Prod.")
    else:
        warnings.append("enableHubLoggingWorkspace is true, but this Factory has no hub (centralDnsZoneByPolicyInHub "
                        "and enableAIFactoryHub are false): logs stay in the common workspace of each environment.")
    return values, notices, warnings, errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--format", choices=("azure-devops", "github"), required=True)
    args = parser.parse_args(argv)
    values, notices, warnings, errors = normalize(os.environ)
    ado = args.format == "azure-devops"
    for message in notices:
        print(message)
    for message in warnings:
        print(f"##vso[task.logissue type=warning]{message}" if ado else f"::warning title=Logging::{message}")
    for message in errors:
        print(f"##vso[task.logissue type=error]{message}" if ado else f"::error title=Logging::{message}")
    if errors:
        return 1
    if ado:
        for name, value in values.items():
            print(f"##vso[task.setvariable variable={name}]{value}")
    elif os.environ.get("GITHUB_ENV"):
        with open(os.environ["GITHUB_ENV"], "a", encoding="utf-8", newline="\n") as handle:
            for name, value in values.items():
                handle.write(f"{name}={value}\n")
    for name, value in values.items():
        print(f"{name}={value}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
