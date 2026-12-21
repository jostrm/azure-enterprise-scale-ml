#!/usr/bin/env python3
"""Hand the Log Analytics workspace that 01-foundation resolved to every later phase.

Runs after 61-foundation, in every phase that deploys. With enableHubLoggingWorkspace true it reads
output logAnalyticsTarget of the foundation deployment (modules/common/logging.bicep), stops when the
workspace does not exist, and publishes its ID as logAnalyticsWorkspaceId for the phases that follow.
With hub logging off it publishes an empty logAnalyticsWorkspaceId and calls nothing: each phase then
uses the common workspace of its environment, exactly as before.

Usage:
  logging-preflight.py --subscription <id> --deployment-name <61-foundation deployment> \
      --format azure-devops|github
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from typing import Callable, Sequence

OUTPUT = "logAnalyticsWorkspaceId"
Runner = Callable[[Sequence[str]], "subprocess.CompletedProcess[str]"]

MISSING = {
    "externalHub": (
        "Run the common pipeline (infra-common) with enableHubLoggingWorkspace true first: it creates "
        "this workspace in the hub subscription and resource group (privDnsSubscription_param, "
        "privDnsResourceGroup_param). The common service principal needs Contributor there."
    ),
    "ownHub": (
        "Own hub logging sends every environment to the Dev common workspace. Run the common "
        "pipeline for Dev first, and check dev_sub_id."
    ),
    "byo": (
        "hubLogAnalyticsWorkspaceId names a workspace that this service principal cannot read, "
        "or that does not exist. Check the ID, and grant Reader (Log Analytics Contributor to "
        "create diagnostic settings that target it) on the workspace."
    ),
    "environment": "Run the common pipeline for this environment first.",
}


def _run(command: Sequence[str]) -> "subprocess.CompletedProcess[str]":
    return subprocess.run(list(command), capture_output=True, text=True, check=False)


def _enabled(value: str | None) -> bool:
    return (value or "").strip().lower() == "true"


def _say(kind: str, message: str, fmt: str) -> None:
    if fmt == "azure-devops":
        print(f"##vso[task.logissue type={kind}]{message}")
    else:
        print(f"::{kind}::{message}")


def publish(value: str, fmt: str, environ: dict[str, str]) -> None:
    """logAnalyticsWorkspaceId for the steps that follow."""
    if fmt == "azure-devops":
        print(f"##vso[task.setvariable variable={OUTPUT}]{value}")
    elif environ.get("GITHUB_ENV"):
        with open(environ["GITHUB_ENV"], "a", encoding="utf-8", newline="\n") as handle:
            handle.write(f"{OUTPUT}={value}\n")


def check(subscription: str, deployment_name: str, fmt: str, environ: dict[str, str],
          run: Runner = _run) -> int:
    if not _enabled(environ.get("enableHubLoggingWorkspace")):
        print("enableHubLoggingWorkspace is false: logs go to the common workspace of this environment.")
        publish("", fmt, environ)
        return 0

    shown = run(["az", "deployment", "sub", "show", "--subscription", subscription,
                 "--name", deployment_name,
                 "--query", "properties.outputs.logAnalyticsTarget.value", "--output", "json"])
    if shown.returncode != 0 or not shown.stdout.strip() or shown.stdout.strip() == "null":
        _say("error", f"Cannot read output logAnalyticsTarget of deployment {deployment_name}: "
                      f"{shown.stderr.strip() or 'no output'}", fmt)
        return 1
    target = json.loads(shown.stdout)

    if target.get("warning"):
        _say("warning", target["warning"], fmt)
    print(f"Log Analytics target: {target.get('mode')} {target.get('id')}")

    found = run(["az", "resource", "show", "--ids", target["id"], "--query", "id", "--output", "tsv"])
    if found.returncode != 0 or not found.stdout.strip():
        reason = MISSING.get(target.get("mode", ""), MISSING["environment"])
        _say("error", f"Log Analytics workspace {target['id']} was not found. {reason}", fmt)
        return 1
    publish(target["id"], fmt, environ)
    return 0


def main(argv: Sequence[str] | None = None, run: Runner = _run) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--subscription", required=True)
    parser.add_argument("--deployment-name", required=True)
    parser.add_argument("--format", choices=("azure-devops", "github"), default="github")
    args = parser.parse_args(argv)
    return check(args.subscription, args.deployment_name, args.format, dict(os.environ), run)


if __name__ == "__main__":
    sys.exit(main())
