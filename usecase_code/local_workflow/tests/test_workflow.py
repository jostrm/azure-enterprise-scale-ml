"""Offline contract tests. Never install packages, sign in, or start a cloud app."""
import contextlib
import builtins
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import shutil
import subprocess
import unittest
from unittest.mock import patch, Mock
from uuid import uuid4

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import catalog
import generate
import workflow
import process_control


class CoverageTests(unittest.TestCase):
    def test_inventory_handles_absent_ml_catalog_without_restoring_templates(self):
        scratch = HERE / ".test-artifacts" / uuid4().hex
        try:
            home = scratch / "00-install-prereqs"
            home.mkdir(parents=True)
            (home / "Install_VSCode_SDKs_RunAsAdmin.bat").write_text("@echo off\n", encoding="utf-8")
            for partial_ml in (False, True):
                with self.subTest(partial_ml=partial_ml):
                    if partial_ml:
                        (scratch / "50-ml-model-factory").mkdir()
                    manifest = catalog.build(scratch)
                    self.assertEqual(["prerequisites"], [entry["id"] for entry in manifest["entries"]])
                    excluded = {entry["path"]: entry["reason"] for entry in manifest["exclusions"]}
                    self.assertIn("catalog", excluded["50-ml-model-factory"])
                    self.assertFalse((scratch / "40-agent-factory").exists())
        finally:
            shutil.rmtree(scratch)

    def test_generated_manifest_stays_in_requested_checkout(self):
        scratch = HERE / ".test-artifacts" / uuid4().hex
        manifest = {"schema": 1, "roots": {}, "entries": [], "exclusions": []}
        with patch.object(generate, "build", return_value=manifest):
            outputs = list(generate.outputs(scratch))
        self.assertEqual([scratch / "local_workflow/manifest.json"], [path for path, _ in outputs])

    def test_inventory_excludes_templates_absent_from_branch_source(self):
        absent = {
            ROOT / "00-install-prereqs/Install_VSCode_SDKs_RunAsAdmin.bat",
            ROOT / "40-agent-factory/43-data-fabric-sharepoint/chat.py",
        }
        original = Path.is_file
        with patch.object(Path, "is_file", lambda path: path not in absent and original(path)):
            manifest = catalog.build(ROOT)
        ids = {entry["id"] for entry in manifest["entries"]}
        self.assertNotIn("prerequisites", ids)
        self.assertNotIn("fabric-sharepoint", ids)
        self.assertIn("fabric-iq", ids)
        exclusions = {entry["path"]: entry["reason"] for entry in manifest["exclusions"]}
        self.assertIn("source", exclusions["40-agent-factory/43-data-fabric-sharepoint"])
        self.assertIn("source", exclusions["00-install-prereqs"])

    def test_inventory_never_restores_missing_directory_from_shared_evidence(self):
        absent = ROOT / "40-agent-factory/41-single-agent/prompt-agent"
        original = Path.is_dir
        with patch.object(Path, "is_dir", lambda path: path != absent and original(path)):
            manifest = catalog.build(ROOT)
            outputs = [path for path, _ in generate.outputs(ROOT)]
        self.assertNotIn("prompt-agent", {entry["id"] for entry in manifest["entries"]})
        self.assertFalse(any(path.is_relative_to(absent) for path in outputs))

    def test_moved_packages_are_classified_without_inventing_application_entries(self):
        names = ("esml-v2", "mcp", "healthmodel", "copy_my_subfolders_to_my_grandparent")
        moved = {ROOT / name for name in names}
        original = Path.is_dir
        with patch.object(Path, "is_dir", lambda path: path in moved or original(path)):
            manifest = catalog.build(ROOT)
        for name in names:
            self.assertIn(name, manifest["roots"])
        self.assertIn("operator samples", manifest["roots"]["mcp"])
        for entry in manifest["entries"]:
            if entry["path"].split("/")[0] in names:
                self.assertIn(entry["kind"], ("cli", "mcp-samples", "healthmodel-samples", "esml-samples"))
                self.assertTrue(entry["evidence"])
                self.assertTrue(all((ROOT / entry["path"] / source).is_file()
                                    for source in entry["evidence"]))
                self.assertNotIn("Start", entry["actions"])
                self.assertNotIn("Stop", entry["actions"])

    def test_powershell_contract_accepts_smaller_branch_inventory(self):
        executable = shutil.which("pwsh")
        if not executable:
            self.skipTest("PowerShell 7 not installed; no installation attempted.")
        scratch = HERE / ".test-artifacts" / uuid4().hex
        entry = next(e for e in catalog.build(ROOT)["entries"] if e["id"] == "factory-agent")
        try:
            helper = scratch / "40-agent-factory/.local-workflow/workflow.py"
            helper.parent.mkdir(parents=True)
            helper.write_text("# Mocked Python dispatch only.\n", encoding="utf-8")
            home = scratch / entry["path"]
            home.mkdir(parents=True)
            (home / "Start-Local.ps1").write_text(generate.powershell(entry), encoding="utf-8")
            manifest = scratch / "local_workflow/manifest.json"
            manifest.parent.mkdir()
            manifest.write_text(json.dumps({"entries": [entry]}), encoding="utf-8")
            result = subprocess.run(
                [executable, "-NoLogo", "-NoProfile", "-NonInteractive", "-File",
                 str(HERE / "tests/test_launchers.ps1"), "-UsecaseRoot", str(scratch)],
                text=True, capture_output=True)
            self.assertEqual(0, result.returncode, result.stdout + result.stderr)
            self.assertIn("Parsed 1 launchers", result.stdout)
        finally:
            if scratch.exists():
                shutil.rmtree(scratch)
            try:
                scratch.parent.rmdir()
            except OSError:
                pass

    def test_inventory_and_generated_drift(self):
        manifest = catalog.build(ROOT)
        self.assertGreaterEqual(sum(e["kind"] == "ml" for e in manifest["entries"]), 124)
        self.assertEqual([], generate.generate(ROOT, write=False))
        for entry in manifest["entries"]:
            self.assertTrue((ROOT / entry["path"] / "quickstart.ipynb").is_file(), entry["id"])
        for root in ROOT.iterdir():
            if root.is_dir() and root.name[:2].isdigit():
                self.assertIn(root.name, manifest["roots"])

    def test_every_default_notebook_cell_is_offline_and_readonly(self):
        with patch("subprocess.run", side_effect=AssertionError("default subprocess")), \
             patch("subprocess.Popen", side_effect=AssertionError("default process")), \
             patch("socket.socket", side_effect=AssertionError("default network")), \
             patch.object(Path, "write_text", side_effect=AssertionError("default write")), \
             patch.object(Path, "mkdir", side_effect=AssertionError("default mkdir")), \
             patch("shutil.which", return_value=None), \
             contextlib.redirect_stdout(io.StringIO()):
            for entry in catalog.build(ROOT)["entries"]:
                if entry.get("existing"):
                    continue
                notebook = ROOT / entry["path"] / "quickstart.ipynb"
                namespace = {"__name__": "__main__"}
                previous = Path.cwd()
                try:
                    os.chdir(notebook.parent)
                    for cell in json.loads(notebook.read_text(encoding="utf-8"))["cells"]:
                        if cell["cell_type"] == "code":
                            code = "".join(cell["source"])
                            exec(compile(code, str(notebook), "exec"), namespace)
                finally:
                    os.chdir(previous)

    def test_preserve_original_teaching_notebooks(self):
        for path, _ in generate.outputs(ROOT):
            if path.suffix == ".ipynb":
                self.assertEqual("quickstart.ipynb", path.name)

    def test_ml_quickstarts_explain_project_output_and_actual_upload_bindings(self):
        for entry in catalog.build(ROOT)["entries"]:
            if entry["kind"] not in ("ml", "ml-root"):
                continue
            notebook = json.loads(generate.notebook(entry))
            prose = "\n".join(cell["source"] for cell in notebook["cells"] if cell["cell_type"] == "markdown")
            for requirement in ("output_storage", "artifact_storage", "groups-v1",
                                "managed_identity_resource_id", "job_identity", "workspaceblobstore",
                                "Common source read", "full runtime", "actual compute attachment",
                                "project_data", "authorized project preflight/apply",
                                "Legacy teaching examples", "settings.default_datastore",
                                "same account/container", "LocalUpload", "no secret fallback"):
                self.assertIn(requirement, prose, entry["id"])
            self.assertIn("does not submit, upload or publish", prose, entry["id"])

    def test_rag_and_training_publication_boundaries_are_documented(self):
        entries = {entry["id"]: entry for entry in catalog.build(ROOT)["entries"]}
        requirements = {
            "rag-plan": ("staging_storage_account_resource_id", "staging_container",
                         "project resource group", "Common", "reads the selected corpus"),
            "split-tables": ("consume-existing --config", "read-only", "publish --apply"),
            "churn-training": ("create-usecase", "prepublished", "publish-shared", "approved-plan"),
        }
        for key, phrases in requirements.items():
            notebook = json.loads(generate.notebook(entries[key]))
            prose = "\n".join(cell["source"] for cell in notebook["cells"] if cell["cell_type"] == "markdown")
            for phrase in phrases:
                self.assertIn(phrase, prose, key)
            self.assertNotIn("publish", entries[key]["run"])
            self.assertNotIn("publish-shared", entries[key]["run"])
        self.assertEqual(["main.py", "generate", "--output", "{output}"], entries["split-tables"]["run"])
        self.assertEqual(["main.py", "offline", "--config", "{config}", "--work", "{output}"],
                         entries["churn-training"]["run"])

    def test_powershell_parse_and_mocked_dispatch(self):
        executable = shutil.which("pwsh")
        if not executable:
            self.skipTest("PowerShell 7 not installed; no installation attempted.")
        result = subprocess.run([executable, "-NoLogo", "-NoProfile", "-NonInteractive", "-File",
                                 str(HERE / "tests/test_launchers.ps1")], text=True, capture_output=True)
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)

    def test_ml_instantiate_includes_helpers_and_entries(self):
        mlroot = ROOT / "50-ml-model-factory"
        sys.path.insert(0, str(mlroot / "accelerator/src"))
        from ml_model_factory.templates import _template_files
        files = {path.relative_to(mlroot).as_posix() for path in _template_files(mlroot)}
        self.assertIn(".local-workflow/workflow.py", files)
        self.assertIn(".local-workflow/manifest.json", files)
        for entry in catalog.build(ROOT)["entries"]:
            if entry["kind"] == "ml":
                local = Path(entry["path"]).relative_to("50-ml-model-factory").as_posix()
                self.assertIn(local + "/quickstart.ipynb", files)
                self.assertIn(local + "/Start-Local.ps1", files)

    def test_all_agent_directories_are_classified(self):
        manifest = catalog.build(ROOT)
        paths = {e["path"] for e in manifest["entries"] + manifest["exclusions"]}
        for directory in (ROOT / "40-agent-factory").iterdir():
            if directory.is_dir() and directory.name[:2].isdigit():
                relative = directory.relative_to(ROOT).as_posix()
                self.assertTrue(any(p == relative or p.startswith(relative + "/") for p in paths), relative)

    def test_existing_voice_notebook_defaults_only_check(self):
        entry = next(e for e in catalog.build(ROOT)["entries"] if e["existing"])
        notebook = ROOT / entry["path"] / "quickstart.ipynb"
        previous = Path.cwd()
        try:
            os.chdir(notebook.parent)
            with patch("shutil.which", return_value="pwsh"), patch("subprocess.run") as run, \
                 patch("subprocess.Popen", side_effect=AssertionError("unexpected process")), \
                 contextlib.redirect_stdout(io.StringIO()):
                namespace = {}
                for cell in json.loads(notebook.read_text(encoding="utf-8"))["cells"]:
                    if cell["cell_type"] == "code":
                        exec(compile("".join(cell["source"]), str(notebook), "exec"), namespace)
                self.assertGreaterEqual(run.call_count, 1)
                for call in run.call_args_list:
                    args = call.args[0]
                    self.assertIn(args[args.index("-Action") + 1], ("Check", "Validate"))
        finally:
            os.chdir(previous)


class SafetyTests(unittest.TestCase):
    def setUp(self):
        self.manifest = catalog.build(ROOT)
        self.entry = next(e for e in self.manifest["entries"] if e["id"] == "factory-agent")
        self.home = ROOT / self.entry["path"]

    def test_cloud_start_requires_both_flags_before_any_subprocess(self):
        with patch("subprocess.run", side_effect=AssertionError("subprocess")), \
             patch("subprocess.Popen", side_effect=AssertionError("process")):
            for kwargs in ({}, {"allow_azure": True}, {"allow_write": True}):
                with self.assertRaisesRegex(ValueError, "AllowAzure|AllowWrite"):
                    workflow.execute(self.entry, self.home, "Start", **kwargs)

    def test_rag_plan_requires_cloud_consent_before_any_subprocess(self):
        entry = next(e for e in self.manifest["entries"] if e["id"] == "rag-plan")
        with patch("subprocess.run", side_effect=AssertionError("unexpected network-enabled command")):
            with self.assertRaisesRegex(ValueError, "AllowAzure"):
                workflow.execute(entry, ROOT / entry["path"], "Run", allow_write=True)

    def test_unsupported_server_is_rejected(self):
        entry = next(e for e in self.manifest["entries"] if e["kind"] == "ml")
        with self.assertRaisesRegex(ValueError, "not supported"):
            workflow.execute(entry, ROOT / entry["path"], "Start", allow_write=True, allow_azure=True)

    def test_pid_reuse_never_terminates(self):
        process = Mock(start_time="new", executable=sys.executable)
        record = {"pid": 42, "start_time": "old", "executable": sys.executable}
        with patch.object(process_control, "ProcessIdentity", return_value=process):
            with self.assertRaisesRegex(RuntimeError, "identity"):
                process_control.verified_process(record)
        process.terminate.assert_not_called()
        process.close.assert_called_once()

    def test_stop_requires_matching_root(self):
        record = {"version": 1, "pid": 42, "root": str(ROOT / "different"),
                  "start_time": "1", "executable": sys.executable, "port": 8765}
        with patch.object(Path, "read_text", return_value=json.dumps(record)):
            with self.assertRaisesRegex(RuntimeError, "root"):
                process_control.load_record(ROOT / "record.json", ROOT)

    def test_setup_requires_install_and_write_before_any_subprocess(self):
        with patch("subprocess.run", side_effect=AssertionError("installation")):
            for kwargs in ({}, {"allow_install": True}, {"allow_write": True}):
                with self.assertRaisesRegex(ValueError, "AllowWrite|AllowInstall"):
                    workflow.execute(self.entry, self.home, "Setup", **kwargs)

    def test_environment_values_are_process_local_and_not_executed(self):
        original = dict(os.environ)
        with patch.object(Path, "read_text", return_value='NAME="a value" # comment\nendpoint=https://example.invalid\n'):
            env = workflow.load_environment(ROOT / "settings.env", {})
        self.assertEqual("a value", env["NAME"])
        self.assertEqual(original, dict(os.environ))
        with patch.object(Path, "read_text", return_value="NAME=${TOKEN}"):
            with self.assertRaisesRegex(ValueError, "interpolation"):
                workflow.load_environment(ROOT / "settings.env", {})

    def test_script_run_is_argv_and_never_uses_shell(self):
        entry = next(e for e in self.manifest["entries"] if e["id"] == "prompt-agent")
        with patch.object(Path, "is_file", return_value=True), \
             patch.object(Path, "read_text", return_value='{"agent_prefix": "test"}'), \
             patch("subprocess.run") as run:
            workflow.execute(entry, ROOT / entry["path"], "Run", allow_write=True,
                             config=str(ROOT / "approved configuration.json"), target="one-target")
        self.assertNotIn("shell", run.call_args.kwargs)
        self.assertIn("plan", run.call_args.args[0])
        self.assertIn(str(ROOT / "approved configuration.json"), run.call_args.args[0])
        self.assertIn("test-knowledge", run.call_args.args[0])
        self.assertNotIn("--include-hosted", run.call_args.args[0])

    def test_wrong_scenario_is_blocked_before_rendering(self):
        entry = next(e for e in self.manifest["entries"] if e["kind"] == "ml")
        with self.assertRaisesRegex(ValueError, "Scenario"):
            workflow.command(entry, ROOT / entry["path"], scenario="wrong-task")

    def test_churn_run_passes_reviewed_configuration_to_native_cli(self):
        entry = next(e for e in self.manifest["entries"] if e["id"] == "churn-training")
        config = str((ROOT / "approved configuration.json").resolve())
        output = str((ROOT.parent.parent / "churn-output").resolve())
        with patch.object(Path, "is_file", return_value=True), \
             patch("subprocess.run") as run:
            workflow.execute(entry, ROOT / entry["path"], "Run", allow_write=True,
                             config=config, output=output)
        args = run.call_args.args[0]
        self.assertIn("--config", args)
        self.assertEqual(config, args[args.index("--config") + 1])
        self.assertEqual(output, args[args.index("--work") + 1])
        self.assertNotIn("shell", run.call_args.kwargs)

    def test_test_action_blocks_ambient_live_optins(self):
        gates = ("AIF49_LIVE", "AIF48_LIVE_EVALUATIONS", "AIF48_ALLOW_PAID",
                 "AIF48_SERVICE_TESTS", "AIF48_GRAPH_SERVICE_TESTS", "AIF48_GRAPH_SOURCE_READ_APPROVED")
        with patch.dict(os.environ, {name: "1" for name in gates}), \
             patch.object(Path, "is_file", return_value=True), \
             patch.object(Path, "mkdir"), patch.object(Path, "write_text"), \
             patch("subprocess.run") as run:
            workflow.execute(self.entry, self.home, "Test", allow_write=True)
        child_env = run.call_args.kwargs["env"]
        self.assertTrue(all(child_env[name] == "0" for name in gates))


class LifecycleTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "Windows handle contract")
    def test_current_process_handle_can_be_verified_without_stopping_it(self):
        identity = process_control.ProcessIdentity(os.getpid())
        try:
            self.assertTrue(identity.alive())
            self.assertTrue(identity.start_time.isdigit())
            self.assertTrue(process_control.same_path(identity.executable, sys._base_executable))
        finally:
            identity.close()

    @unittest.skipUnless(os.name == "nt", "Windows virtualenv redirector")
    def test_selected_virtualenv_runs_in_the_exact_owned_process(self):
        command = [sys.executable, "-B", "-c",
                   "import os,sys,json; print(json.dumps([os.getpid(),sys.prefix]),flush=True); input()"]
        command, env = process_control.python_command(command, dict(os.environ))
        child = subprocess.Popen(command, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, text=True)
        try:
            identity = process_control.ProcessIdentity(child.pid)
            try:
                self.assertTrue(process_control.same_path(identity.executable, command[0]))
                output, error = child.communicate("\n", timeout=30)
                self.assertEqual(0, child.returncode, error)
                pid, prefix = json.loads(output)
                self.assertEqual(child.pid, pid)
                self.assertTrue(process_control.same_path(prefix, sys.prefix))
            finally:
                identity.close()
        finally:
            if child.poll() is None:
                child.terminate()
                child.wait(timeout=5)

    def test_matching_stop_uses_verified_handle_only(self):
        identity = Mock()
        record = {"version": 1, "pid": 42, "root": str(ROOT), "start_time": "1",
                  "executable": sys.executable, "port": 8765, "command": ["python"]}
        with patch.object(Path, "is_file", return_value=True), \
             patch.object(process_control, "control_lock", return_value=contextlib.nullcontext()), \
             patch.object(process_control, "load_record", return_value=record), \
             patch.object(process_control, "verified_process", return_value=identity), \
             patch.object(Path, "unlink") as unlink, contextlib.redirect_stdout(io.StringIO()):
            process_control.stop(ROOT)
        identity.terminate.assert_called_once()
        identity.close.assert_called_once()
        unlink.assert_called_once()


class ConsumerCopyTests(unittest.TestCase):
    def setUp(self):
        self.work = HERE / ".test-artifacts" / uuid4().hex
        self.work.mkdir(parents=True)
        self.entry = next(e for e in catalog.build(ROOT)["entries"] if e["kind"] == "ml"
                          and e["technology"] == "notebook" and e["task"] == "classification")

    def tearDown(self):
        shutil.rmtree(self.work)
        try:
            self.work.parent.rmdir()
        except OSError:
            pass

    def execute_defaults(self, folder):
        notebook = folder / "quickstart.ipynb"
        previous = Path.cwd()
        try:
            os.chdir(folder)
            namespace = {}
            with patch("subprocess.run", side_effect=AssertionError("copy default subprocess")), \
                 patch("shutil.which", return_value=None), contextlib.redirect_stdout(io.StringIO()):
                for cell in json.loads(notebook.read_text(encoding="utf-8"))["cells"]:
                    if cell["cell_type"] == "code":
                        exec(compile(cell["source"], str(notebook), "exec"), namespace)
            return namespace
        finally:
            os.chdir(previous)

    def test_isolated_leaf_fails_with_restore_instruction(self):
        (self.work / "quickstart.ipynb").write_text(generate.notebook(self.entry), encoding="utf-8")
        with self.assertRaisesRegex(RuntimeError, "restore the complete numbered usecase subtree"):
            self.execute_defaults(self.work)

    def test_copied_numbered_subtree_uses_its_own_helper(self):
        original = ROOT / "50-ml-model-factory"
        copied = self.work / "50-ml-model-factory"
        leaf = copied / Path(self.entry["path"]).relative_to("50-ml-model-factory")
        leaf.mkdir(parents=True)
        shutil.copytree(original / ".local-workflow", copied / ".local-workflow")
        (leaf / "quickstart.ipynb").write_text(generate.notebook(self.entry), encoding="utf-8")
        for relative in ("accelerator/src/ml_model_factory/cli.py",
                         "user-config/model/scenarios/churn.json"):
            target = copied / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(original / relative, target)
        # All listed scenarios are metadata; only the selected first scenario is inspected.
        selected = self.entry["scenarios"][0]
        source = original / "user-config/model/scenarios" / (selected + ".json")
        shutil.copyfile(source, copied / "user-config/model/scenarios" / source.name)
        namespace = self.execute_defaults(leaf)
        self.assertEqual(leaf, namespace["ROOT"])
        self.assertEqual(copied / ".local-workflow/workflow.py", namespace["HELPER"])


class ProcessStartTests(unittest.TestCase):
    def test_occupied_port_never_starts_or_stops_an_unrelated_process(self):
        with patch.object(process_control, "control_lock", return_value=contextlib.nullcontext()), \
             patch.object(Path, "exists", return_value=False), \
             patch.object(process_control.socket, "socket") as socket, \
             patch.object(process_control.subprocess, "Popen") as popen:
            socket.return_value.__enter__.return_value.bind.side_effect = OSError("occupied")
            with self.assertRaisesRegex(RuntimeError, "occupied"):
                process_control.start(ROOT, ["python"], ROOT, {}, 8765, "/health/ready")
        popen.assert_not_called()

    def test_start_requires_readiness_and_records_ownership(self):
        identity = Mock(start_time="123", executable=sys.executable)
        child = Mock(pid=42)
        child.poll.return_value = None
        command = [sys.executable, "serve.py"]
        record_text = []
        with patch.object(process_control, "control_lock", return_value=contextlib.nullcontext()), \
             patch.object(Path, "exists", return_value=False), \
             patch.object(Path, "open", return_value=contextlib.nullcontext(io.BytesIO())), \
             patch.object(Path, "write_text", side_effect=lambda text, **kw: record_text.append(text)), \
             patch.object(Path, "replace"), \
             patch.object(process_control, "ProcessIdentity", return_value=identity), \
             patch.object(process_control, "healthy", return_value=True), \
             patch.object(process_control.socket, "socket"), \
             patch.object(process_control.subprocess, "Popen", return_value=child) as popen, \
             patch.object(process_control.time, "sleep"), contextlib.redirect_stdout(io.StringIO()):
            process_control.start(ROOT, command, ROOT, {}, 8765, "/health/ready")
        record = json.loads(record_text[0])
        self.assertEqual({"pid": 42, "root": str(ROOT), "start_time": "123", "executable": sys.executable},
                         {key: record[key] for key in ("pid", "root", "start_time", "executable")})
        identity.terminate.assert_not_called()
        identity.close.assert_called_once()
        self.assertNotIn("shell", popen.call_args.kwargs)

    def test_failed_start_cleans_up_only_owned_process(self):
        identity = Mock(start_time="123", executable=sys.executable)
        child = Mock(pid=42)
        child.poll.return_value = 1
        with patch.object(process_control, "control_lock", return_value=contextlib.nullcontext()), \
             patch.object(Path, "exists", return_value=False), \
             patch.object(Path, "open", return_value=contextlib.nullcontext(io.BytesIO())), \
             patch.object(Path, "write_text"), patch.object(Path, "replace"), patch.object(Path, "unlink"), \
             patch.object(process_control, "ProcessIdentity", return_value=identity), \
             patch.object(process_control.socket, "socket"), \
             patch.object(process_control.subprocess, "Popen", return_value=child):
            with self.assertRaisesRegex(RuntimeError, "exited"):
                process_control.start(ROOT, ["python"], ROOT, {}, 8765, "/health/ready")
        identity.terminate.assert_called_once()
        identity.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
