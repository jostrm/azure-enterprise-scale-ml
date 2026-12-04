"""GenAIOps: the agent use case (49) is prepared from the installed MLOps configuration, with no second copy to edit."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

TEMPLATE = Path(__file__).parents[1]
SPEC = importlib.util.spec_from_file_location("agent_config", TEMPLATE / "scripts" / "agent_config.py")
agent_config = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(agent_config)

SUB = "11111111-1111-1111-1111-111111111111"
GROUP = "aif20-esml-project001-sdc-dev-001-rg"
LEADER = {"model_id": "azureml:M05_air_passengers:2", "tags": {"leading": "true", "pipeline_job": "esml-abc"}}
FOUNDRY = {"account": "aif2acct", "project": "aif2-p001", "deployment": "gpt-5.4-mini",
           "endpoint": "https://aif2acct.services.ai.azure.com/api/projects/aif2-p001"}


def consumer(root: Path) -> Path:
    files = {
        "mlops/config/esml-rollout.dev.json": {"project_number": 1, "runtime": {
            "subscription_id": SUB, "resource_group": GROUP, "environment_name": "dev"}},
        "mlops/config/model-selection.json": {"policy": 1},
        "mlops/scenarios/air-passengers.json": {"scenario": "air-passengers"},
        "azurefactory/factories/aif-220/scalesets/001/projects/project001/variables.json": {"dev": {}},
    }
    for name, content in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(content), encoding="utf-8")
    return root


class Az:
    """Answers `az ... -o json` like the project resource group of a factory."""

    def __init__(self, accounts=("aif2acct",), projects=("aif2-p001",),
                 deployments=(("gpt-5.4-mini", "gpt-5.4-mini"), ("text-embedding-3-large", "text-embedding-3-large"))):
        self.accounts, self.projects, self.deployments, self.calls = accounts, projects, deployments, []

    def __call__(self, arguments):
        self.calls.append(arguments)
        text = " ".join(arguments)
        if "/projects?" in text:
            return {"value": [{"name": f"{self.accounts[0]}/{name}"} for name in self.projects]}
        if "/deployments?" in text:
            return {"value": [{"name": name, "properties": {"model": {"name": model}}}
                              for name, model in self.deployments]}
        return {"value": [{"name": name, "kind": "AIServices"} for name in self.accounts]}


class AgentConfigTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = consumer(Path(self.folder.name) / "repo")
        self.work = Path(self.folder.name) / "work"

    def prepare(self, leader=LEADER):
        return agent_config.prepare(self.root, self.work, environment="dev", scenario="air-passengers",
                                    leader=leader, foundry=FOUNDRY)

    def test_the_agent_gets_its_layout_target_and_champion_from_the_mlops_installation(self):
        result = self.prepare()
        factory = self.work / "aifactory-usecase-code" / "50-ml-model-factory" / "user-config"
        for name, source in (("esml-rollout.local.json", "mlops/config/esml-rollout.dev.json"),
                             ("model/model-selection.json", "mlops/config/model-selection.json"),
                             ("model/scenarios/air-passengers.json", "mlops/scenarios/air-passengers.json")):
            self.assertEqual((factory / name).read_bytes(), (self.root / source).read_bytes(), name)
        target = json.loads((self.work / "agent-factory.json").read_text(encoding="utf-8"))["targets"][0]
        self.assertEqual(target["key"], "project001-dev")
        self.assertEqual(target["environment"], "dev")
        self.assertEqual(Path(target["variables_file"]), (
            self.root / "azurefactory/factories/aif-220/scalesets/001/projects/project001/variables.json").resolve())
        self.assertEqual(target["selection"], {"account_name": "aif2acct", "project_name": "aif2-p001",
                                               "model_deployment": "gpt-5.4-mini"})
        champion = json.loads((self.work / "champion" / "training-completion.json").read_text(encoding="utf-8"))
        self.assertEqual((champion["model_id"], champion["job"]), ("azureml:M05_air_passengers:2", "esml-abc"))
        arguments = result["init_config"]
        self.assertEqual(arguments[0], "init-config")
        pairs = dict(zip(arguments[1::2], arguments[2::2]))
        self.assertEqual(pairs["--target"], "project001-dev")
        self.assertEqual(pairs["--project-endpoint"], FOUNDRY["endpoint"])
        self.assertEqual(pairs["--model-deployment"], "gpt-5.4-mini")
        self.assertEqual((pairs["--agent-version"], result["agent_version"]), ("v2", "v2"),
                         "the agent version follows the champion: a new leader gets its own agent binding")
        self.assertEqual(Path(pairs["--reviewed-rollout"]), (self.root / "mlops/config/esml-rollout.dev.json").resolve())
        self.assertEqual(Path(pairs["--output"]), (self.work / "config.json").resolve())
        self.assertEqual(result["config"], pairs["--output"])

    def test_the_workflow_prepares_in_the_same_folder_on_every_run(self):
        """aif-220, 2026-12-04: the agent stores the fingerprint of its configuration, paths included. A work folder
        named after the run made every second run fail ("Persisted agent ownership/configuration does not match
        this operator binding")."""
        workflow = (TEMPLATE / "github" / "genaiops-dev.yml").read_text(encoding="utf-8")
        work = [line.strip() for line in workflow.splitlines() if line.strip().startswith("WORK=")]
        self.assertEqual(work, ['WORK="$RUNNER_TEMP/genaiops"'])
        self.assertIn('rm -rf "$WORK"', workflow)

    def test_without_a_leader_trained_here_there_is_nothing_for_the_agent_to_retrain(self):
        for leader, message in (({"model_id": None, "tags": {}}, "no leading model"),
                                ({"model_id": "azureml:M05_air_passengers:3",
                                  "tags": {"origin_environment": "dev"}}, "trained in this environment")):
            with self.assertRaisesRegex(ValueError, message):
                self.prepare(leader)

    def test_the_project_variables_file_must_be_unambiguous(self):
        other = self.root / "azurefactory/factories/aif-221/scalesets/001/projects/project001/variables.json"
        other.parent.mkdir(parents=True)
        other.write_text("{}", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "variables.json"):
            self.prepare()

    def test_foundry_is_found_in_the_project_resource_group(self):
        az = Az()
        self.assertEqual(agent_config.foundry(SUB, GROUP, run=az), FOUNDRY)
        self.assertTrue(all(SUB in " ".join(call) for call in az.calls))
        self.assertEqual(agent_config.foundry(SUB, GROUP, deployment="text-embedding-3-large", run=az)["deployment"],
                         "text-embedding-3-large")

    def test_foundry_discovery_refuses_to_guess(self):
        cases = ((Az(accounts=()), "one AI Foundry account"),
                 (Az(projects=("a", "b")), "one Foundry project"),
                 (Az(deployments=()), "chat model deployment"),
                 (Az(deployments=(("gpt-a", "gpt-a"), ("gpt-b", "gpt-b"))), "chat model deployment"))
        for az, message in cases:
            with self.assertRaisesRegex(ValueError, message):
                agent_config.foundry(SUB, GROUP, run=az)
        with self.assertRaisesRegex(ValueError, "not deployed"):
            agent_config.foundry(SUB, GROUP, deployment="missing", run=Az())


if __name__ == "__main__":
    unittest.main()
