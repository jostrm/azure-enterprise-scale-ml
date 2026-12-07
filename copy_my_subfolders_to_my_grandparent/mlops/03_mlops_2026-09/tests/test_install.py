import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

TEMPLATE = Path(__file__).parents[1]
SPEC = importlib.util.spec_from_file_location("install", TEMPLATE / "scripts" / "install.py")
install = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(install)

SCENARIOS = TEMPLATE.parents[2] / "usecase_code" / "50-ml-model-factory" / "user-config" / "model"


class InstallTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.consumer = Path(self.folder.name)
        self.addCleanup(self.folder.cleanup)

    def run_install(self, **more):
        return install.install(self.consumer, scenario="air-passengers", model_config=SCENARIOS, **more)

    def test_a_consumer_gets_workflows_the_setup_action_the_gate_and_its_own_configuration(self):
        result = self.run_install()
        for path in (".github/workflows/mlops-setup.yml", "mlops/config/shared-lake.dev.json",
                     "mlops/config/shared-lake.test.json", "mlops/config/shared-lake.prod.json",
                     ".github/workflows/mlops-dev.yml", ".github/workflows/mlops-stage.yml",
                     ".github/actions/esml-setup/action.yml", "mlops/scripts/approval_gate.py",
                     ".github/workflows/genaiops-dev.yml", "mlops/scripts/agent_config.py",
                     "mlops/scenarios/air-passengers.json", "mlops/config/model-selection.json",
                     "mlops/config/esml-rollout.dev.json", "mlops/config/esml-rollout.test.json",
                     "mlops/config/esml-rollout.prod.json"):
            self.assertTrue((self.consumer / path).is_file(), path)
        self.assertEqual(sorted(result["skipped"]), [])
        for name, wire in (("dev", "dev"), ("test", "test"), ("prod", "prod")):
            config = json.loads((self.consumer / f"mlops/config/esml-rollout.{name}.json").read_text(encoding="utf-8"))
            self.assertEqual(config["schema"], "esml.azureml-rollout-config/v1")
            self.assertEqual(config["runtime"]["environment_name"], wire)
            self.assertIn(f"/environments/{wire}/", config["scenarios"]["air-passengers"]["input_path"])
            self.assertEqual(config["scenarios"]["air-passengers"]["mode"], "custom")

    def test_a_second_install_never_overwrites_consumer_edits(self):
        self.run_install()
        scenario = self.consumer / "mlops/scenarios/air-passengers.json"
        scenario.write_text('{"edited": true}', encoding="utf-8")
        result = self.run_install()
        self.assertEqual(scenario.read_text(encoding="utf-8"), '{"edited": true}')
        self.assertIn("mlops/scenarios/air-passengers.json", result["skipped"])
        self.assertEqual(result["written"], [])

    def test_workflows_can_be_refreshed_without_touching_configuration(self):
        self.run_install()
        workflow = self.consumer / ".github/workflows/mlops-dev.yml"
        workflow.write_text("old", encoding="utf-8")
        config = self.consumer / "mlops/config/esml-rollout.dev.json"
        config.write_text('{"mine": true}', encoding="utf-8")
        result = self.run_install(refresh_workflows=True)
        self.assertNotEqual(workflow.read_text(encoding="utf-8"), "old")
        self.assertEqual(config.read_text(encoding="utf-8"), '{"mine": true}')
        self.assertIn(".github/workflows/mlops-dev.yml", result["written"])

    def test_verified_data_is_copied_for_the_setup_workflow_and_unverified_data_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            data = Path(folder)
            (data / "AirPassengers.csv").write_text("Month,#Passengers\n1949-01,112\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                self.run_install(data=data)
            self.assertEqual(list(self.consumer.iterdir()), [])
            (data / "provenance.json").write_text("{}", encoding="utf-8")
            result = self.run_install(data=data)
        self.assertIn("mlops/data/in/air-passengers/AirPassengers.csv", result["written"])
        self.assertTrue((self.consumer / "mlops/data/in/air-passengers/provenance.json").is_file())
        # A consumer's root .gitignore often ignores *.csv, and line-ending conversion would break the provenance hash.
        self.assertIn("!*", (self.consumer / "mlops/data/.gitignore").read_text(encoding="utf-8").splitlines())
        self.assertIn("* -text", (self.consumer / "mlops/data/.gitattributes").read_text(encoding="utf-8").splitlines())
        lake = json.loads((self.consumer / "mlops/config/shared-lake.test.json").read_text(encoding="utf-8"))
        self.assertEqual(lake["environment"], "test")
        self.assertEqual(lake["datasets"], [{"scenario": "air-passengers", "dataset": "air-passengers",
                                             "file": "AirPassengers.csv"}])

    def test_the_installed_workflows_reference_only_files_the_install_provides(self):
        self.run_install()
        for name in ("mlops-setup.yml", "mlops-dev.yml", "mlops-stage.yml"):
            text = (self.consumer / ".github/workflows" / name).read_text(encoding="utf-8")
            self.assertIn("./.github/actions/esml-setup", text)
            for reference in ("mlops/config/esml-rollout.dev.json", "mlops/config/esml-rollout.test.json",
                              "mlops/config/esml-rollout.prod.json", "mlops/config/model-selection.json",
                              "mlops/scripts/approval_gate.py", "mlops/scenarios"):
                if reference in text:
                    self.assertTrue((self.consumer / reference).exists(), reference)
            self.assertNotIn("mlops/scoring", text)

    def test_setup_gives_the_workflow_identity_its_storage_access_where_models_are_imported(self):
        self.run_install()
        self.assertTrue((self.consumer / "mlops/scripts/workspace_access.py").is_file())
        text = (self.consumer / ".github/workflows/mlops-setup.yml").read_text(encoding="utf-8")
        step = text.split("- name: Let the workflow identity write to the workspace storage", 1)
        self.assertEqual(len(step), 2, "mlops-setup.yml has no workspace storage step")
        step = step[1].split("      - name:", 1)[0]
        self.assertIn("if: inputs.environment != 'dev'", step)
        self.assertIn('python mlops/scripts/workspace_access.py --config "mlops/config/esml-rollout.${ENVIRONMENT}.json"',
                      step)
        self.assertLess(text.index("./.github/actions/esml-setup"), text.index("workspace_access.py"))

    def test_the_setup_action_takes_the_data_plane_tokens_while_the_sign_in_is_fresh(self):
        """GitHub's OIDC assertion lives five minutes: a token first asked for later is refused (AADSTS700024)."""
        self.run_install()
        text = (self.consumer / ".github/actions/esml-setup/action.yml").read_text(encoding="utf-8")
        login = text.index("uses: azure/login@v2")
        tokens = text.find('az account get-access-token --resource "$resource"')
        self.assertGreater(tokens, login, "no data-plane token is taken after the sign-in")
        step = text[login:]
        for resource in ("https://storage.azure.com", "https://ml.azure.com", "https://ai.azure.com"):
            self.assertIn(resource, step)
        self.assertIn("::warning::", step, "a service without a token must warn, not stop the job")

    def test_an_unknown_scenario_is_refused_before_anything_is_written(self):
        with self.assertRaises(ValueError):
            install.install(self.consumer, scenario="no-such-scenario", model_config=SCENARIOS)
        self.assertEqual(list(self.consumer.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
