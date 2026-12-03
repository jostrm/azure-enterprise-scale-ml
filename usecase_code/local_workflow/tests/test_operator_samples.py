"""Moved operator samples use real finite entrypoints, never inferred servers."""
import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import catalog
import generate
import workflow


class OperatorSamplesTests(unittest.TestCase):
    def setUp(self):
        self.scratch = HERE / ".test-artifacts" / uuid4().hex
        self.scratch.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, self.scratch)

    def entry(self, key):
        sources = {name: ROOT / name if (ROOT / name).is_dir() else ROOT.parent / name
                   for name in ("healthmodel", "esml-v2")}
        if not (sources["healthmodel"] / "usecase_code/06_multiple_models.py").is_file():
            fixture = self.scratch / "source-healthmodel"
            for relative in (
                "usecase_code/01_read_health.py", "usecase_code/02_alerts.py",
                "usecase_code/03_external_signals.py", "usecase_code/04_ai_triage.py",
                "usecase_code/05_mcp_tools.py", "usecase_code/06_multiple_models.py",
                "usecase_code/_common.py", "pyproject.toml", "tests/fixtures/test-env-resources.json",
            ):
                path = fixture / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("{}" if path.suffix == ".json" else "# Fixture source.\n", encoding="utf-8")
            sources["healthmodel"] = fixture
        original_dir, original_file = Path.is_dir, Path.is_file
        def relocated(path):
            for name in ("healthmodel", "esml-v2"):
                if path.is_relative_to(ROOT / name):
                    return sources[name] / path.relative_to(ROOT / name)
            return path
        with patch.object(Path, "is_dir", lambda p: original_dir(relocated(p))), \
             patch.object(Path, "is_file", lambda p: original_file(relocated(p))):
            entries = catalog.build(ROOT)["entries"]
        matches = [e for e in entries if e["id"] == key]
        self.assertEqual(1, len(matches), "Real moved operator entrypoint needs a conditional driver.")
        return matches[0]

    def config(self, values, name="arguments.json"):
        path = self.scratch / name
        path.write_text(json.dumps(values), encoding="utf-8")
        return path

    def health_home(self):
        package = ROOT / "healthmodel"
        return (package if package.is_dir() else ROOT.parent / "healthmodel") / "usecase_code"

    def test_python_ranges_honor_actual_operator_package_bounds(self):
        self.assertFalse(workflow.compatible("3.10", ">=3.11"))
        self.assertTrue(workflow.compatible("3.14", ">=3.10"))
        self.assertFalse(workflow.compatible("3.14", ">=3.10,<3.14"))
        self.assertTrue(workflow.compatible("3.12", "3.12"))

    def test_esml_setup_uses_native_wheel_build_not_unsupported_editable(self):
        entry = self.entry("esml-operator-samples")
        with patch.object(Path, "is_file", return_value=True), \
             patch("subprocess.run", return_value=SimpleNamespace(stdout="3.12")) as run, \
             contextlib.redirect_stdout(io.StringIO()):
            workflow.setup(entry, self.scratch, sys.executable, False)
        install = run.call_args.args[0]
        self.assertIn("install", install)
        self.assertNotIn("-e", install)

    def test_inventory_covers_real_operators_without_http_or_teaching_execution(self):
        for key in ("healthmodel-operator-samples", "esml-operator-samples"):
            entry = self.entry(key)
            self.assertEqual(["Check", "Validate", "Setup", "Run"], entry["actions"])
            self.assertFalse(any(p.endswith(".ipynb") for p in entry["evidence"]))
            self.assertIsNone(entry["server"])
        self.assertIn("operator_samples.py", generate.RUNTIME_FILES)

    def test_health_default_is_native_offline_demo_and_mutating_flags_are_rejected(self):
        entry = self.entry("healthmodel-operator-samples")
        home = self.health_home()
        args, _ = workflow.command(entry, home)
        self.assertEqual([str(home / "06_multiple_models.py"), "--demo"], args)
        config = self.config({"model_id": "/subscriptions/approved/model", "apply": True})
        with self.assertRaisesRegex(ValueError, "Unsupported"):
            workflow.command(entry, home, config=config, entry_script="02_alerts.py")
        with self.assertRaisesRegex(ValueError, "EntryScript"):
            workflow.command(entry, home, entry_script="../aif_healthmodel.py")

    def test_health_reads_and_paid_triage_require_cloud_consent_before_process(self):
        entry = self.entry("healthmodel-operator-samples")
        with patch("subprocess.run", side_effect=AssertionError("process before consent")), \
             patch("subprocess.Popen", side_effect=AssertionError("process before consent")):
            for sample in ("01_read_health.py", "02_alerts.py", "04_ai_triage.py", "05_mcp_tools.py"):
                with self.assertRaisesRegex(ValueError, "AllowAzure"):
                    workflow.execute(entry, self.scratch, "Run", allow_write=True, entry_script=sample)
        args, _ = workflow.command(entry, self.scratch, entry_script="03_external_signals.py",
                                   config=self.config({"model_id": "/subscriptions/approved/model",
                                                       "annotate_release": "reviewed-version"}))
        self.assertIn("--annotate-release", args)
        self.assertNotIn("--apply", args)
        self.assertNotIn("--url", args)

    def test_health_native_demo_is_offline_and_cleans_local_preparation(self):
        home = self.health_home()
        if not (home / "06_multiple_models.py").is_file():
            self.assertNotIn("healthmodel-operator-samples",
                             {entry["id"] for entry in catalog.build(ROOT)["entries"]})
            return
        entry = self.entry("healthmodel-operator-samples")
        args, _ = workflow.command(entry, home)
        code = (
            "import runpy,sys,socket,subprocess,pathlib,builtins,os;"
            "deny=lambda *a,**k: (_ for _ in ()).throw(AssertionError('unexpected side effect'));"
            "socket.socket=deny;socket.create_connection=deny;subprocess.Popen=deny;"
            "original=pathlib.Path.write_text;"
            "pathlib.Path.write_text=lambda p,*a,**k: original(p,*a,**k) if p.parent.name.startswith('.healthmodel-') else deny();"
            "sys.argv=sys.argv[1:];runpy.run_path(sys.argv[0],run_name='__main__')"
        )
        before = set(home.parent.glob(".healthmodel-*"))
        result = subprocess.run([sys.executable, "-B", "-c", code, *args], text=True, capture_output=True)
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        self.assertIn("would:", result.stdout)
        self.assertNotIn("did:", result.stdout)
        self.assertEqual(before, set(home.parent.glob(".healthmodel-*")))

    def test_esml_routes_only_offline_prepare_with_reviewed_inputs(self):
        entry = self.entry("esml-operator-samples")
        config = self.config({"reviewed": True})
        args, _ = workflow.command(entry, self.scratch, config=config, sources=self.scratch,
                                   output=self.scratch / "new-output")
        self.assertEqual(str(self.scratch / "plan_azureml_scenarios.py"), args[0])
        self.assertEqual(str(self.scratch), args[args.index("--scenarios") + 1])
        selection = self.config({"model_number": 49, "mode": "custom", "date": "2026-10-08",
                                 "run_id": "reviewed-run", "data_version": "v1"}, "selection.json")
        args, _ = workflow.command(entry, self.scratch, config=config, runtime=selection,
                                   entry_script="azureml_rollout.py", output=self.scratch / "new-output")
        self.assertIn("prepare", args)
        self.assertNotIn("--execute", args)
        self.assertIn("--model-number", args)
        self.assertEqual("49", args[args.index("--model-number") + 1])
        selection.write_text('{"execute":true}', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Unsupported"):
            workflow.command(entry, self.scratch, config=config, runtime=selection,
                             entry_script="azureml_rollout.py", output=self.scratch / "new-output")

    def test_operator_notebook_defaults_have_no_process_network_or_write(self):
        for key in ("healthmodel-operator-samples", "esml-operator-samples"):
            entry = self.entry(key)
            home = self.scratch / entry["path"]
            home.mkdir(parents=True)
            for relative in entry["evidence"]:
                evidence = home / relative
                evidence.parent.mkdir(parents=True, exist_ok=True)
                evidence.write_text("{}" if evidence.suffix == ".json" else "# Fixture source.\n", encoding="utf-8")
            helper = self.scratch / entry["path"].split("/")[0] / ".local-workflow"
            helper.mkdir()
            for name in generate.RUNTIME_FILES:
                shutil.copyfile(HERE / name, helper / name)
            (helper / "manifest.json").write_text(json.dumps({"schema": 1, "entries": [entry]}), encoding="utf-8")
            notebook = generate.notebook(entry)
            (home / "quickstart.ipynb").write_text(notebook, encoding="utf-8")
            previous = Path.cwd()
            try:
                os.chdir(home)
                with patch("subprocess.run", side_effect=AssertionError("default process")), \
                     patch("subprocess.Popen", side_effect=AssertionError("default process")), \
                     patch("socket.socket", side_effect=AssertionError("default network")), \
                     patch.object(Path, "write_text", side_effect=AssertionError("default write")), \
                     patch.object(Path, "mkdir", side_effect=AssertionError("default mkdir")), \
                     contextlib.redirect_stdout(io.StringIO()):
                    namespace = {}
                    for cell in json.loads(notebook)["cells"]:
                        if cell["cell_type"] == "code":
                            exec(compile(cell["source"], key, "exec"), namespace)
            finally:
                os.chdir(previous)


if __name__ == "__main__":
    unittest.main()
