"""Prepare the agent use case (40-agent-factory/49: an agent that retrains and scores a model) from the MLOps install.

    python mlops/scripts/agent_config.py --consumer . --work <folder outside the use case> --leader leader.json

The agent example expects an ML-factory layout, an agent-factory target and the champion's training receipt. The
MLOps installation already holds the same facts (rollout configuration, scenario, selection policy, the registry's
leading model), so nothing is copied by hand: this writes the stand-in files below --work, finds the Foundry
account, project and chat deployment in the project resource group, and prints the `main.py init-config` arguments.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys

API = "2025-06-01"


def az(arguments: list[str]):
    result = subprocess.run(["az", *arguments, "--only-show-errors", "--output", "json"], capture_output=True,
                            text=True, check=False)
    if result.returncode:
        raise ValueError(f"az {' '.join(arguments[:3])} failed: {result.stderr.strip()[:300]}")
    return json.loads(result.stdout or "null")


def foundry(subscription: str, resource_group: str, *, deployment: str = "", run=az) -> dict:
    """The one AI Foundry account, its one project and the chat deployment in the project resource group."""
    base = (f"https://management.azure.com/subscriptions/{subscription}/resourceGroups/{resource_group}"
            "/providers/Microsoft.CognitiveServices/accounts")

    def listed(url: str) -> list:
        return (run(["rest", "--method", "get", "--url", f"{url}?api-version={API}"]) or {}).get("value") or []

    accounts = [item["name"] for item in listed(base) if item.get("kind") == "AIServices"]
    if len(accounts) != 1:
        raise ValueError(f"Expected one AI Foundry account in {resource_group}, found {len(accounts)}")
    projects = [item["name"].split("/")[-1] for item in listed(f"{base}/{accounts[0]}/projects")]
    if len(projects) != 1:
        raise ValueError(f"Expected one Foundry project in {accounts[0]}, found {len(projects)}")
    deployed = {item["name"]: str(item.get("properties", {}).get("model", {}).get("name", ""))
                for item in listed(f"{base}/{accounts[0]}/deployments")}
    if deployment:
        if deployment not in deployed:
            raise ValueError(f"Model deployment {deployment} is not deployed in {accounts[0]} "
                             f"(deployed: {', '.join(sorted(deployed)) or 'none'})")
    else:
        chat = sorted(name for name, model in deployed.items() if "embedding" not in model.lower())
        if len(chat) != 1:
            raise ValueError(f"Expected one chat model deployment in {accounts[0]}, found "
                             f"{', '.join(chat) or 'none'}; name it with --model-deployment")
        deployment = chat[0]
    return {"account": accounts[0], "project": projects[0], "deployment": deployment,
            "endpoint": f"https://{accounts[0]}.services.ai.azure.com/api/projects/{projects[0]}"}


def prepare(consumer: Path, work: Path, *, environment: str, scenario: str, leader: dict, foundry: dict) -> dict:
    """Write the agent's stand-in layout below work; returns {"init_config": main.py arguments, "config": path}."""
    consumer, work = Path(consumer).resolve(), Path(work).resolve()
    rollout = consumer / "mlops" / "config" / f"esml-rollout.{environment}.json"
    number = int(json.loads(rollout.read_text(encoding="utf-8"))["project_number"])
    tags = leader.get("tags") or {}
    if not leader.get("model_id"):
        raise ValueError(f"{environment} has no leading model yet; run MLOps Dev first")
    if tags.get("origin_environment") or not tags.get("pipeline_job"):
        raise ValueError("The agent retrains a model that was trained in this environment; the leading model was "
                         "promoted from another one")
    variables = sorted(consumer.glob(f"azurefactory/factories/*/scalesets/*/projects/project{number:03d}/variables.json"))
    if len(variables) != 1:
        raise ValueError(f"Expected one project{number:03d} variables.json below azurefactory/factories, "
                         f"found {len(variables)}")
    user_config = work / "aifactory-usecase-code" / "50-ml-model-factory" / "user-config"
    copies = {rollout: user_config / "esml-rollout.local.json",
              consumer / "mlops" / "config" / "model-selection.json": user_config / "model" / "model-selection.json",
              consumer / "mlops" / "scenarios" / f"{scenario}.json": user_config / "model" / "scenarios" / f"{scenario}.json"}
    for source, target in copies.items():
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
    key = f"project{number:03d}-{environment}"
    # The agent stores the fingerprint of its configuration, champion included: every champion gets its own agent
    # version, and a rerun with the same champion finds its agent unchanged.
    agent_version = "v" + str(leader["model_id"]).rsplit(":", 1)[-1]

    def write(path: Path, value: dict) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")
        return path

    factory_config = write(work / "agent-factory.json", {"targets": [{
        "key": key, "variables_file": str(variables[0]), "environment": environment,
        "selection": {"account_name": foundry["account"], "project_name": foundry["project"],
                      "model_deployment": foundry["deployment"]}}]})
    champion = write(work / "champion" / "training-completion.json", {
        "schema": "esml.azureml-training-completion/v1", "status": "Completed",
        "model_id": leader["model_id"], "job": tags["pipeline_job"]})
    config = work / "config.json"
    return {"config": str(config), "target": key, "champion": leader["model_id"], "agent_version": agent_version,
            "init_config": [
        "init-config", "--factory-config", str(factory_config), "--target", key, "--orange-root", str(work),
        "--reviewed-rollout", str(rollout), "--champion-receipts", str(champion.parent),
        "--project-endpoint", foundry["endpoint"], "--model-deployment", foundry["deployment"],
        "--state-root", str(work / "state"), "--agent-version", agent_version, "--output", str(config)]}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--consumer", type=Path, default=Path("."))
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--environment", default="dev")
    parser.add_argument("--scenario", default="air-passengers")
    parser.add_argument("--leader", type=Path, required=True, help="Output of `esml mlops-leader`")
    parser.add_argument("--model-deployment", default="", help="Chat deployment name; default: the only one")
    args = parser.parse_args()
    try:
        rollout = json.loads((args.consumer / "mlops" / "config" / f"esml-rollout.{args.environment}.json")
                             .read_text(encoding="utf-8"))["runtime"]
        found = foundry(rollout["subscription_id"], rollout["resource_group"], deployment=args.model_deployment)
        result = prepare(args.consumer, args.work, environment=args.environment, scenario=args.scenario,
                         leader=json.loads(args.leader.read_text(encoding="utf-8")), foundry=found)
    except (ValueError, OSError, KeyError) as error:
        print(json.dumps({"error": str(error)}), file=sys.stderr)
        return 2
    print(json.dumps({**result, "foundry": found}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
