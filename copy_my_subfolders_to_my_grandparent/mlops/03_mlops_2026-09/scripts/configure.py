"""Fill one environment's MLOps configuration from the AI Factory's own names (read-only `az` calls).

    python mlops/scripts/configure.py --environment dev

The installer writes mlops/config/esml-rollout.<env>.json and shared-lake.<env>.json with REPLACE_ placeholders. The
AI Factory already knows every one of them: the project's variables.json holds the prefix, region, subscriptions and
tenant, the naming convention gives the two resource groups, and the groups hold exactly one Azure ML workspace and
one lake. This command reads those and fills the placeholders of the named environment. A file without placeholders
is left alone, and nothing is written when a name cannot be found without guessing.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

API = "2024-10-01"
ENVIRONMENTS = ("dev", "test", "prod")
GPU = re.compile(r"_N[CDV]", re.IGNORECASE)


def az(arguments: list[str]):
    result = subprocess.run([shutil.which("az") or "az", *arguments, "--only-show-errors", "--output", "json"],
                            capture_output=True, text=True, check=False)
    if result.returncode:
        raise ValueError(f"az {' '.join(arguments[:3])} failed: {result.stderr.strip()[:300]}")
    return json.loads(result.stdout or "null")


def names(consumer: Path, environment: str, project_number: int) -> dict:
    """Subscription, tenant and the two resource groups of one environment, by the AI Factory naming convention."""
    found = sorted(consumer.glob(f"azurefactory/factories/*/scalesets/*/projects/project{project_number:03d}/variables.json"))
    if len(found) != 1:
        raise ValueError(f"Expected one project{project_number:03d} variables.json below azurefactory/factories, "
                         f"found {len(found)}")
    section = json.loads(found[0].read_text(encoding="utf-8-sig"))["dev" if environment == "dev" else "stage_prod"]
    prefix, region, suffix = (section[key] for key in ("admin_aifactoryPrefixRG", "admin_locationSuffix",
                                                        "admin_aifactorySuffixRG"))
    return {
        "factory_prefix": prefix.rstrip("-"), "tenant_id": section["tenantId"],
        "subscription_id": section[f"{environment}_sub_id"],
        "common_group": f"{prefix}esml-common-{region}-{environment}{suffix}",
        "project_group": (f"{prefix}{section.get('projectPrefix', 'esml-')}project{project_number:03d}-{region}-"
                          f"{environment}{suffix}{section.get('projectSuffix', '-rg')}"),
    }


def discover(known: dict, *, run=az) -> dict:
    """The one workspace, its storage, a CPU cluster and the one lake of the environment; refuses to guess."""
    subscription, group, common = known["subscription_id"], known["project_group"], known["common_group"]
    workspaces = [item["name"] for item in run(["resource", "list", "--subscription", subscription, "-g", group,
                                                "--resource-type", "Microsoft.MachineLearningServices/workspaces"]) or []
                  if item.get("kind") in ("Default", None)]
    if len(workspaces) != 1:
        raise ValueError(f"Expected one Azure ML workspace in {group}, found {len(workspaces)}")
    base = (f"https://management.azure.com/subscriptions/{subscription}/resourceGroups/{group}"
            f"/providers/Microsoft.MachineLearningServices/workspaces/{workspaces[0]}")
    storage = run(["rest", "--method", "get", "--url", f"{base}?api-version={API}"])["properties"]["storageAccount"]
    computes = (run(["rest", "--method", "get", "--url", f"{base}/computes?api-version={API}"]) or {}).get("value") or []
    clusters = sorted(item["name"] for item in computes
                      if item.get("properties", {}).get("computeType") == "AmlCompute"
                      and not GPU.search(str(item["properties"].get("properties", {}).get("vmSize", ""))))
    if not clusters:
        raise ValueError(f"No CPU compute cluster in {workspaces[0]}")
    lakes = [item["name"] for item in run(["storage", "account", "list", "--subscription", subscription, "-g", common])
             or [] if item.get("isHnsEnabled")]
    if len(lakes) != 1:
        raise ValueError(f"Expected one lake (hierarchical namespace) in {common}, found {len(lakes)}")
    return {"workspace": workspaces[0], "compute": clusters[0], "lake": lakes[0], "project_storage": storage.split("/")[-1]}


def configure(consumer: Path, *, environment: str, project_number: int = 1, data_date: str | None = None,
              run=az) -> dict:
    consumer = Path(consumer)
    files = [consumer / "mlops" / "config" / name
             for name in (f"esml-rollout.{environment}.json", f"shared-lake.{environment}.json")]
    texts = {path: path.read_text(encoding="utf-8") for path in files}
    result = {"environment": environment, "filled": []}
    if not any("REPLACE_" in text for text in texts.values()):
        return result
    known = names(consumer, environment, project_number)
    live = discover(known, run=run)
    values = {
        "REPLACE_factory_prefix": known["factory_prefix"],
        "REPLACE_yyyy-mm-dd": data_date or datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "REPLACE_common_lake_account": live["lake"], f"REPLACE_common_group_{environment}": known["common_group"],
        "REPLACE_project_storage_account": live["project_storage"],
        f"REPLACE_project_group_{environment}": known["project_group"], "REPLACE_tenant_id": known["tenant_id"],
        f"REPLACE_subscription_id_{environment}": known["subscription_id"],
        f"REPLACE_workspace_{environment}": live["workspace"], "REPLACE_cpu_cluster": live["compute"],
    }
    filled = {}
    for path, text in texts.items():
        for key, value in values.items():
            text = text.replace(key, value)
        left = re.search(r"REPLACE_\w+", text)
        if left:
            raise ValueError(f"{path.name} still holds {left.group(0)}")
        json.loads(text)
        filled[path] = text
    for path, text in filled.items():
        if text != texts[path]:
            path.write_text(text, encoding="utf-8")
            result["filled"].append(path.relative_to(consumer).as_posix())
    return result | {"resource_group": known["project_group"], "common_resource_group": known["common_group"], **live}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--environment", required=True, choices=ENVIRONMENTS)
    parser.add_argument("--consumer", type=Path, default=Path("."))
    parser.add_argument("--project-number", type=int, default=1)
    parser.add_argument("--data-date", help="Date of the seeded data (UTC, yyyy-mm-dd); default: today")
    args = parser.parse_args()
    try:
        result = configure(args.consumer, environment=args.environment, project_number=args.project_number,
                           data_date=args.data_date)
    except (ValueError, OSError, KeyError) as error:
        print(f"{type(error).__name__}: {error}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
