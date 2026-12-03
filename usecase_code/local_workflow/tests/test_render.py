"""Verify new ML dispatch against existing parser/real offline renderers."""
import contextlib
import io
import json
from pathlib import Path
import shutil
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parent
MLROOT = ROOT / "50-ml-model-factory"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(MLROOT / "accelerator/src"))
import catalog
import ml_render
from ml_model_factory.cli import parser


class RenderingTests(unittest.TestCase):
    def setUp(self):
        self.manifest = catalog.build(ROOT)
        self.artifacts = HERE / ".test-artifacts" / uuid4().hex
        self.artifacts.mkdir(parents=True)

    def tearDown(self):
        shutil.rmtree(self.artifacts)
        try:
            self.artifacts.parent.rmdir()
        except OSError:
            pass

    def leaf(self, technology, task="classification", pattern="batch"):
        return next(e for e in self.manifest["entries"] if e["kind"] == "ml"
                    and e["technology"] == technology and e["task_folder"] == task and e["pattern"] == pattern)

    def run_renderer(self, entry, scenario, **kwargs):
        output = self.artifacts / (entry["engine"] + "-" + entry["mode"])
        argv = ["ml_render.py", "--entry", entry["id"], "--workspace", str(MLROOT),
                "--scenario", scenario, "--output", str(output)]
        for key, value in kwargs.items():
            argv += ["--" + key, str(value)]
        with patch.object(sys, "argv", argv), \
             patch("socket.create_connection", side_effect=AssertionError("network")), \
             patch("subprocess.Popen", side_effect=AssertionError("external command")), \
             contextlib.redirect_stdout(io.StringIO()):
            result = ml_render.main()
        self.assertIn(result, (0, None))
        return output

    def test_every_non_esml_leaf_command_matches_native_cli(self):
        native_parser = parser()
        for entry in self.manifest["entries"]:
            if entry["kind"] != "ml" or entry["esml"]:
                continue
            args = SimpleNamespace(workspace=MLROOT, output=self.artifacts, config=Path("config.json"),
                                   runtime=Path("runtime.json"), scenario=entry["scenarios"][0], remote_scenario="")
            command = ml_render.factory_arguments(entry, args, Path("scenario.json"))
            parsed = native_parser.parse_args(command)
            self.assertIn(parsed.command, ("render", "databricks-job", "databricks-pipeline"))

    def test_real_databricks_offline_job_render(self):
        settings = MLROOT / "user-config/databricks/inference-settings.example.json"
        output = self.run_renderer(self.leaf("databricks-notebook"), "titanic", config=settings)
        job = json.loads((output / "databricks-job.json").read_text(encoding="utf-8"))
        self.assertEqual("batch-score", job["tasks"][1]["task_key"])
        self.assertTrue(job["unresolved"], "Example workspace placeholders must remain explicitly unresolved.")

    def test_real_custom_pipeline_offline_render(self):
        runtime = {
            "aifactory": "fixture-factory", "project": "001", "environment_name": "dev",
            "subscription_id": "00000000-0000-0000-0000-000000000001",
            "tenant_id": "00000000-0000-0000-0000-000000000002",
            "resource_group": "rg-dev", "workspace_name": "ml-dev", "compute": "cpu-cluster",
            "datastore": "workspaceblobstore", "input_data": "azureml://datastores/raw/paths/train.csv",
        }
        config = self.artifacts / "runtime.json"
        config.write_text(json.dumps(runtime), encoding="utf-8")
        output = self.run_renderer(self.leaf("notebook"), "titanic", runtime=config)
        self.assertTrue((output / "pipeline.yml").is_file())
        text = (output / "pipeline.yml").read_text(encoding="utf-8")
        self.assertIn("train", text)
        self.assertIn("evaluate", text)

    def test_real_esml_offline_preparation(self):
        entry = self.leaf("azure-automl/azureml-pipeline-with-automl-step", "classification")
        output = self.run_renderer(entry, "diabetes", config=MLROOT / "user-config/esml-rollout.example.json")
        self.assertTrue(list(output.rglob("request.json")))
        self.assertFalse(list(output.rglob("training-completion.json")))


if __name__ == "__main__":
    unittest.main()
