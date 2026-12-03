"""v1.26's relocated and copied templates are runnable only where source exists."""
from pathlib import Path
import importlib.util
import os
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import catalog
import generate
import ml_render
import workflow


class ReleaseInventoryTests(unittest.TestCase):
    def test_each_native_template_has_one_driver(self):
        entries = catalog.build(ROOT)["entries"]
        paths = [entry["path"] for entry in entries]
        self.assertEqual(len(paths), len(set(paths)))

    def test_sdk_setup_uses_supported_wheel_backend(self):
        entry = next(entry for entry in catalog.build(ROOT)["entries"] if entry["id"] == "esml-sdk")
        self.assertFalse(entry.get("editable", True))

    def test_release_roots_and_real_leaf_sources_are_covered(self):
        manifest = catalog.build(ROOT)
        paths = {entry["path"]: entry for entry in manifest["entries"]}
        for root in ("esml-v2", "healthmodel", "mcp", "copy_my_subfolders_to_my_grandparent"):
            self.assertIn(root, manifest["roots"])
        expected = {
            "esml-v2": "azure_esml/cli.py",
            "esml-v2/examples/app_layer": "plan_azureml_scenarios.py",
            "healthmodel": "aif_healthmodel.py",
            "healthmodel/bicep/examples": "render_example.py",
            "mcp": "src/aifactory_mcp/__main__.py",
            "mcp/deploy": "Dockerfile.api",
            "mcp/usecase_code": "read_only_client.py",
            "copy_my_subfolders_to_my_grandparent/dataops/azure-datafactory": "prepare_run.py",
            "copy_my_subfolders_to_my_grandparent/mlops/03_mlops_2026-09": "scripts/ci.py",
        }
        for path, source in expected.items():
            self.assertIn(path, set(paths))
            self.assertIn(source, paths[path]["evidence"])
            self.assertTrue(paths[path]["run"], path)
        self.assertIn("Dockerfile.mcp", paths["mcp/deploy"]["evidence"])
        self.assertIn("launch.py", paths["mcp/deploy"]["evidence"])
        self.assertIn("rollout.py", paths["mcp/deploy"]["evidence"])
        for excluded in ("data", "30-machine-learning",
                         "copy_my_subfolders_to_my_grandparent/genaiops",
                         "copy_my_subfolders_to_my_grandparent/dataops/microsoft-fabric"):
            self.assertNotIn(excluded, paths)
        self.assertFalse((ROOT.parent / "esml-v2").exists())

    def test_copied_consumer_environment_prefers_relocated_sdk_and_engine(self):
        with patch.dict("os.environ", {}, clear=True):
            env = workflow.environment(ROOT / "40-agent-factory" / "49-agent-training-ml-churn-prediction")
        self.assertIn(str(ROOT / "esml-v2"), env["PYTHONPATH"])
        self.assertIn(str(ROOT / "50-ml-model-factory" / "accelerator" / "src"), env["PYTHONPATH"])

    def test_live_test_flags_are_disabled_for_release_components(self):
        entry = next(entry for entry in catalog.build(ROOT)["entries"] if entry["path"] == "healthmodel")
        with patch.object(Path, "is_file", return_value=True), \
             patch.object(Path, "mkdir"), patch.object(Path, "write_text"), \
             patch.dict("os.environ", {"AIF_HEALTHMODEL_LIVE": "1", "AIF_HEALTHMODEL_LIVE_WRITE": "1"}), \
             patch("subprocess.run") as run:
            workflow.execute(entry, ROOT / "healthmodel", "Test", allow_write=True)
        self.assertEqual("0", run.call_args.kwargs["env"]["AIF_HEALTHMODEL_LIVE"])
        self.assertEqual("0", run.call_args.kwargs["env"]["AIF_HEALTHMODEL_LIVE_WRITE"])

    def test_move_templates_keep_their_own_helper_bundle(self):
        outputs = {path.relative_to(ROOT).as_posix() for path, _ in generate.outputs(ROOT)}
        for path in ("dataops/azure-datafactory", "mlops/03_mlops_2026-09"):
            self.assertIn("copy_my_subfolders_to_my_grandparent/" + path + "/.local-workflow/workflow.py", outputs)

    def test_moved_mlops_setup_discovers_consumer_model_factory(self):
        entry = next(entry for entry in catalog.build(ROOT)["entries"] if entry["id"] == "mlops-ci")
        with tempfile.TemporaryDirectory(dir=HERE) as directory:
            consumer = Path(directory)
            workspace = consumer / "mlops" / "03_mlops_2026-09"
            venv = workflow.python_path(workspace)
            venv.parent.mkdir(parents=True)
            venv.touch()
            factory = consumer / "aifactory-usecase-code" / "50-ml-model-factory"
            (factory / "accelerator" / "src" / "ml_model_factory").mkdir(parents=True)
            (factory / "pyproject.toml").write_text("[project]\nname='fixture'")
            with patch("subprocess.run", return_value=SimpleNamespace(stdout="3.13")) as run:
                workflow.setup(entry, workspace, sys.executable, False)
            self.assertEqual(["-e", str(factory)], run.call_args.args[0][-2:])
            with patch.dict(os.environ, {}, clear=True):
                environment = workflow.environment(workspace)
            self.assertIn(str(factory / "accelerator" / "src"), environment["PYTHONPATH"])

    def test_ml_renderer_finds_sdk_in_nested_v126_checkout(self):
        with tempfile.TemporaryDirectory(dir=HERE) as directory:
            consumer = Path(directory)
            workspace = consumer / "aifactory-usecase-code" / "50-ml-model-factory"
            sdk = consumer / "azure-enterprise-scale-ml" / "usecase_code" / "esml-v2"
            (sdk / "azure_esml").mkdir(parents=True)
            self.assertEqual(sdk, ml_render.esml_source(workspace))

    def test_copied_runtime_finds_sdk_in_nested_v126_checkout(self):
        with tempfile.TemporaryDirectory(dir=HERE) as directory:
            consumer = Path(directory)
            workspace = consumer / "aifactory-usecase-code" / "49-agent-training"
            factory = consumer / "aifactory-usecase-code" / "50-ml-model-factory"
            (factory / "accelerator" / "src" / "ml_model_factory").mkdir(parents=True)
            (factory / "pyproject.toml").write_text("[project]\nname='fixture'")
            sdk = consumer / "azure-enterprise-scale-ml" / "usecase_code" / "esml-v2"
            (sdk / "azure_esml").mkdir(parents=True)
            with patch.dict(os.environ, {}, clear=True):
                environment = workflow.environment(workspace)
            self.assertIn(str(sdk), environment["PYTHONPATH"].split(os.pathsep))

    def test_health_example_renders_only_to_explicit_new_output(self):
        source = ROOT / "healthmodel" / "bicep" / "examples" / "render_example.py"
        spec = importlib.util.spec_from_file_location("_health_render_example", source)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        original = module.TARGET.read_bytes()
        with tempfile.TemporaryDirectory(dir=HERE) as directory:
            output = Path(directory) / "parameters.json"
            with patch("subprocess.run", side_effect=AssertionError("Azure operation")):
                module.main(["--output", str(output)])
                self.assertIn(b'"parameters"', output.read_bytes())
                with self.assertRaises(FileExistsError):
                    module.main(["--output", str(output)])
        self.assertEqual(original, module.TARGET.read_bytes())


if __name__ == "__main__":
    unittest.main()
