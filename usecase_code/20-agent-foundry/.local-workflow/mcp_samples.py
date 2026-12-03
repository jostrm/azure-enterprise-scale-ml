"""Reviewed argument adapters for the existing MCP operator examples."""
from __future__ import annotations

import argparse
import asyncio
import json
import os
from pathlib import Path
import sys


SAMPLES = ("foundry_connection_plan.py", "foundry_readonly.py",
           "read_only_client.py", "health_models.py")
PLAN_REQUIRED = ("subscription_id", "tenant_id", "project_principal_id", "project_client_id",
                 "mcp_application_id", "resource_group", "foundry_account", "foundry_project",
                 "mcp_url", "scope_key")
PLAN_OPTIONAL = ("connection_name", "server_label", "service_name", "existing_role_id", "allowed_tool")


def selected(entry_script):
    sample = entry_script or SAMPLES[0]
    if sample not in SAMPLES:
        raise ValueError("EntryScript must select one of the four reviewed MCP operator examples.")
    return sample


def cloud_required(entry_script):
    return selected(entry_script) in ("read_only_client.py", "health_models.py")


def _file(value, name):
    path = Path(value).expanduser().resolve() if value else None
    if path is None or not path.is_file():
        raise ValueError(f"{name} must name your reviewed existing local JSON file.")
    return path


def _text(value, name):
    if not isinstance(value, str) or not value.strip() or value.startswith("-"):
        raise ValueError(f"Supply an explicit nonempty {name}; command options are not values.")
    return value


def command(root, config, runtime=None, entry_script="", question=""):
    sample = selected(entry_script)
    values = json.loads(_file(config, "ConfigFile (sample arguments)").read_text(encoding="utf-8-sig"))
    if not isinstance(values, dict):
        raise ValueError("Sample arguments must be a JSON object.")
    required = PLAN_REQUIRED if sample == SAMPLES[0] else ("scope", "object_id", "repository_root")
    optional = PLAN_OPTIONAL if sample == SAMPLES[0] else ()
    if sample == "health_models.py":
        required += ("expected_version",)
    unknown = set(values) - set(required + optional)
    if unknown:
        raise ValueError("Unsupported sample configuration fields: " + ", ".join(sorted(unknown)))
    args = [str(root / sample)]
    for key in required + optional:
        if key not in values and key in optional:
            continue
        value = values.get(key)
        if key == "allowed_tool":
            if not isinstance(value, list) or not value:
                raise ValueError("allowed_tool must be a nonempty array of exact approved read-only tool names.")
            for tool in value:
                args += ["--allowed-tool", _text(tool, key)]
        elif key != "expected_version":
            args += ["--" + key.replace("_", "-"), _text(value, key)]
    if sample != SAMPLES[0]:
        args += ["--config", str(_file(runtime, "RuntimeFile (Factory agent configuration)"))]
    if sample == "foundry_readonly.py":
        args += ["--question", _text(question, "Question")]
        # A paid run remains a separately reviewed native CLI operation, never an ambient config flag.
    if sample == "health_models.py":
        args = [str(Path(__file__).resolve()), "--probe", str(root / sample),
                "--expected-version", _text(values.get("expected_version"), "expected_version"),
                "--", *args[1:]]
    return args, root


async def probe(script, expected_version, arguments):
    from aifactory_mcp.client import connect_stdio, invoke

    env = {name: os.environ[name] for name in ("AIFACTORY_API_KEY", "AZURE_CONFIG_DIR") if name in os.environ}
    async with connect_stdio(sys.executable, ["-B", str(script), *arguments], env=env) as session:
        result = await invoke(session, "health_api_version", {"expected_version": expected_version})
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("ok") is True else 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--probe", type=Path, required=True)
    parser.add_argument("--expected-version", required=True)
    parser.add_argument("arguments", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    if args.probe.name != "health_models.py" or not args.probe.is_file():
        parser.error("Select the existing health_models.py source example.")
    arguments = args.arguments[1:] if args.arguments[:1] == ["--"] else args.arguments
    return asyncio.run(probe(args.probe, args.expected_version, arguments))


if __name__ == "__main__":
    raise SystemExit(main())
