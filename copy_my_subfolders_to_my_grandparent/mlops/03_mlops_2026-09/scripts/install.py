"""Install the MLOps template into a consumer repository, without overwriting consumer edits.

    python install.py --consumer <consumer repository root> --scenario air-passengers

Copies the MLOps and GenAIOps workflows and the shared setup action to .github, the approval gate, the configuration
command, the workspace storage access and the agent preparation to mlops/scripts, the scenario
and the selection policy to mlops, and writes one rollout configuration per environment (dev, test, prod) with
placeholders for the workspace, compute and lake. Existing files are kept and listed as skipped;
--refresh-workflows replaces only the workflow, action and gate files with this template's version.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import sys

TEMPLATE = Path(__file__).resolve().parents[1]
ENVIRONMENTS = ("dev", "test", "prod")
PROVIDED = {  # template file -> consumer path; these are the template's own code, safe to refresh
    "github/mlops-setup.yml": ".github/workflows/mlops-setup.yml",
    "github/mlops-dev.yml": ".github/workflows/mlops-dev.yml",
    "github/mlops-stage.yml": ".github/workflows/mlops-stage.yml",
    "github/actions/esml-setup/action.yml": ".github/actions/esml-setup/action.yml",
    "scripts/approval_gate.py": "mlops/scripts/approval_gate.py",
    "github/genaiops-dev.yml": ".github/workflows/genaiops-dev.yml",
    "scripts/agent_config.py": "mlops/scripts/agent_config.py",
    "scripts/configure.py": "mlops/scripts/configure.py",
    "scripts/workspace_access.py": "mlops/scripts/workspace_access.py",
}


def default_model_config() -> Path:
    return TEMPLATE.parents[2] / "usecase_code" / "50-ml-model-factory" / "user-config" / "model"


def rollout_config(scenario: str, environment: str) -> dict:
    """One environment's reviewed rollout configuration; every REPLACE_ value is the consumer's to fill in."""
    return {
        "schema": "esml.azureml-rollout-config/v1", "aifactory": "REPLACE_factory_prefix", "project_number": 1,
        "data_date_utc": "REPLACE_yyyy-mm-dd", "use_common_datalake_storage": True,
        "storage_targets": {
            "common": {"account_name": "REPLACE_common_lake_account", "resource_group": f"REPLACE_common_group_{environment}",
                       "container": "lake3", "datastore": "esml_shared_lake"},
            "project": {"account_name": "REPLACE_project_storage_account",
                        "resource_group": f"REPLACE_project_group_{environment}", "container": "ml-model-factory",
                        "datastore": "ml_model_factory"},
        },
        "storage": {"type": "azure_blob", "prefix": "mlops/v1", "input_area": "in"},
        "runtime": {
            "tenant_id": "REPLACE_tenant_id", "subscription_id": f"REPLACE_subscription_id_{environment}",
            "resource_group": f"REPLACE_project_group_{environment}",
            "common_resource_group": f"REPLACE_common_group_{environment}",
            "workspace_name": f"REPLACE_workspace_{environment}", "environment_name": environment,
            "compute": "REPLACE_cpu_cluster", "environment": "azureml:esml-v2-cpu:20260928",
            "job_identity": {"type": "managed"}, "command_timeout_seconds": 7200,
        },
        "model_numbers": {},
        "scenarios": {scenario: {
            "mode": "custom", "compute": "REPLACE_cpu_cluster", "data_version": "v1",
            "run_id": f"{scenario}-{environment}-bootstrap",
            "input_path": f"mlops/v1/projects/project001/environments/{environment}/datasets/{scenario}/versions/v1/in",
        }},
    }


def shared_lake_config(scenario: str, dataset_file: str, environment: str) -> dict:
    """Settings of `esml lake-seed` for one environment's lake (the setup workflow publishes with them)."""
    return {
        "schema": "esml.shared-lake-bootstrap/v2", "aifactory": "REPLACE_factory_prefix", "environment": environment,
        "project": "001", "prefix": "mlops/v1", "table_format": "delta", "aml_table_format": "delta",
        "storage": {"account_url": "https://REPLACE_common_lake_account.blob.core.windows.net",
                    "account_name": "REPLACE_common_lake_account", "container": "lake3",
                    "datastore": "esml_shared_lake", "type": "azure_blob", "input_area": "in"},
        "datasets": [{"scenario": scenario, "dataset": scenario, "file": dataset_file}],
    }


def install(consumer: Path, *, scenario: str, model_config: Path | None = None, refresh_workflows: bool = False,
            data: Path | None = None) -> dict:
    consumer, model_config = Path(consumer), Path(model_config or default_model_config())
    scenario_file = model_config / "scenarios" / f"{scenario}.json"
    policy = model_config / "model-selection.json"
    if not scenario_file.is_file() or not policy.is_file():
        raise ValueError(f"Unknown scenario {scenario!r}: {scenario_file} and {policy} must exist")
    dataset_file = json.loads(scenario_file.read_text(encoding="utf-8-sig"))["dataset"]["file"]
    if data is not None and not all((Path(data) / name).is_file() for name in (dataset_file, "provenance.json")):
        raise ValueError(f"--data must hold {dataset_file} and its provenance.json (a verified download)")
    written, skipped = [], []

    def place(target: str, write, *, refresh: bool = False) -> None:
        path = consumer / target
        if path.exists() and not refresh:
            skipped.append(target)
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        write(path)
        written.append(target)

    for source, target in PROVIDED.items():
        place(target, lambda path, source=source: shutil.copyfile(TEMPLATE / source, path), refresh=refresh_workflows)
    place(f"mlops/scenarios/{scenario}.json", lambda path: shutil.copyfile(scenario_file, path))
    place("mlops/config/model-selection.json", lambda path: shutil.copyfile(policy, path))
    for environment in ENVIRONMENTS:
        place(f"mlops/config/esml-rollout.{environment}.json", lambda path, environment=environment: path.write_text(
            json.dumps(rollout_config(scenario, environment), indent=2) + "\n", encoding="utf-8"))
        place(f"mlops/config/shared-lake.{environment}.json", lambda path, environment=environment: path.write_text(
            json.dumps(shared_lake_config(scenario, dataset_file, environment), indent=2) + "\n", encoding="utf-8"))
    if data is not None:
        # The seed data is versioned on purpose: undo a root-level ignore (*.csv is common) and keep its exact bytes,
        # because the lake seed verifies each file against the provenance hash.
        place("mlops/data/.gitignore", lambda path: path.write_text(
            "# Verified seed data for the MLOps setup workflow is versioned here.\n!*\n", encoding="utf-8", newline="\n"))
        place("mlops/data/.gitattributes", lambda path: path.write_text("* -text\n", encoding="utf-8", newline="\n"))
        for name in (dataset_file, "provenance.json"):
            place(f"mlops/data/in/{scenario}/{name}", lambda path, name=name: shutil.copyfile(Path(data) / name, path))
    return {"consumer": str(consumer), "scenario": scenario, "written": written, "skipped": skipped}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--consumer", required=True, type=Path)
    parser.add_argument("--scenario", required=True)
    parser.add_argument("--model-config", type=Path, help="Folder with scenarios/ and model-selection.json")
    parser.add_argument("--refresh-workflows", action="store_true")
    parser.add_argument("--data", type=Path, help="Folder with the scenario's verified data file and provenance.json; "
                        "copied to mlops/data/in/<scenario> so the setup workflow can seed the lake")
    args = parser.parse_args()
    try:
        result = install(args.consumer, scenario=args.scenario, model_config=args.model_config,
                         refresh_workflows=args.refresh_workflows, data=args.data)
    except (ValueError, OSError) as error:
        print(str(error), file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
