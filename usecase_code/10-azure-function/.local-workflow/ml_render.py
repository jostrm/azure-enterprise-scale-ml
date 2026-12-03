"""Explicit offline dispatch to existing ML renderers; never execute teaching notebooks."""
import argparse
import json
from pathlib import Path
import sys

from workflow import load


def esml_source(workspace):
    for parent in (workspace, *workspace.parents):
        for candidate in (parent / "esml-v2", parent / "usecase_code" / "esml-v2",
                          parent / "aifactory-usecase-code" / "esml-v2",
                          parent / "azure-enterprise-scale-ml" / "usecase_code" / "esml-v2"):
            if (candidate / "azure_esml").is_dir():
                return candidate
    return None


def factory_arguments(entry, args, scenario_path):
    if entry["engine"] == "databricks":
        return ["databricks-job", "render", "--scenario", str(scenario_path), "--pattern", entry["pattern"],
                "--template", str(args.workspace / "user-config/databricks/job-template.json"),
                "--settings", str(args.config),
                "--scenario-path", args.remote_scenario or f"/Workspace/Shared/ml-model-factory/user-config/model/scenarios/{args.scenario}.json",
                "--output", str(args.output / "databricks-job.json")]
    if entry["engine"] == "azureml-databricks":
        return ["databricks-pipeline", "render", "--scenario", str(scenario_path), "--pattern", entry["pattern"],
                "--runtime", str(args.runtime), "--databricks", str(args.config), "--output", str(args.output),
                "--source", str(args.workspace)]
    return ["render", "--scenario", str(scenario_path), "--runtime", str(args.runtime),
            "--mode", entry["mode"], "--source", str(args.workspace), "--output", str(args.output)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--entry", required=True)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--scenario", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--runtime", type=Path)
    parser.add_argument("--config", type=Path)
    parser.add_argument("--remote-scenario", default="")
    args = parser.parse_args()
    entry = load(args.entry)
    if args.scenario not in entry["scenarios"]:
        raise ValueError("Scenario not supported by this leaf.")
    if args.output.exists() and any(args.output.iterdir()):
        raise ValueError("Use a new/empty output directory; existing render artifacts are never overwritten.")
    sys.path.insert(0, str(args.workspace / "accelerator" / "src"))
    from ml_model_factory.config import load_json, validate_scenario
    scenario_path = args.workspace / "user-config/model/scenarios" / (args.scenario + ".json")
    scenario = validate_scenario(load_json(scenario_path))
    if scenario["task"] != entry["task"]:
        raise ValueError("Scenario task differs from the selected template.")
    if entry["esml"]:
        candidate = esml_source(args.workspace)
        if candidate is not None:
            sys.path.insert(0, str(candidate))
        try:
            from azure_esml.domain_layer.rollout import AzureMLRollout, project_from_rollout_config, scenario_number
        except ModuleNotFoundError as exc:
            raise RuntimeError("ESML rendering needs the documented azure-esml-sdk in this .venv, or a sibling esml-v2 source checkout. No dependency was installed.") from exc
        config = load_json(args.config)
        project = project_from_rollout_config(
            config, args.workspace / "user-config/model/scenarios",
            scenario=scenario["name"], mode=entry["mode"], base_path=args.config.parent)
        binding = config["scenarios"][scenario["name"]]
        result = AzureMLRollout(project, args.output).prepare(
            model_number=scenario_number(config, scenario["name"]), mode=entry["mode"],
            data_date_utc=config["data_date_utc"], run_id=binding["run_id"], data_version=binding["data_version"])
        print(json.dumps(result, indent=2, default=str))
        return
    from ml_model_factory.cli import main as factory
    return factory(factory_arguments(entry, args, scenario_path))


if __name__ == "__main__":
    sys.exit(main())
