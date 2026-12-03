"""Conditional moved-layout coverage; fixtures never call Azure or install packages."""
import contextlib
import asyncio
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch
from uuid import uuid4

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import catalog
import generate
import workflow
import mcp_samples

SAMPLES = ("foundry_connection_plan.py", "foundry_readonly.py",
           "read_only_client.py", "health_models.py")


class MovedMcpTests(unittest.TestCase):
    def setUp(self):
        self.scratch = HERE / ".test-artifacts" / uuid4().hex
        self.scratch.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, self.scratch)
        self.template = self.scratch / "mcp" / "usecase_code"
        self.template.mkdir(parents=True)
        (self.template.parent / "pyproject.toml").write_text("[project]\nname='fixture'\n", encoding="utf-8")
        for sample in SAMPLES:
            (self.template / sample).write_text("# Do not execute fixture sources.\n", encoding="utf-8")

    def entry(self):
        original_dir, original_file = Path.is_dir, Path.is_file
        def relocated(path):
            return self.scratch / path.relative_to(ROOT) if path.is_relative_to(ROOT / "mcp") else path
        with patch.object(Path, "is_dir", lambda path: original_dir(relocated(path))), \
             patch.object(Path, "is_file", lambda path: original_file(relocated(path))):
            entries = catalog.build(ROOT)["entries"]
        matches = [entry for entry in entries if entry["id"] == "mcp-operator-samples"]
        self.assertEqual(1, len(matches), "Moved MCP operator samples need a real conditional driver.")
        return matches[0]

    def test_inventory_contains_all_four_real_scripts_but_no_http_server(self):
        entry = self.entry()
        self.assertEqual("mcp/usecase_code", entry["path"])
        self.assertTrue(set(SAMPLES) <= set(entry["evidence"]))
        self.assertEqual(["Check", "Validate", "Setup", "Run"], entry["actions"])
        self.assertNotIn("Start", entry["actions"])
        self.assertIn("mcp_samples.py", generate.RUNTIME_FILES)

    def test_moved_notebook_default_executes_only_offline_inspection(self):
        entry = self.entry()
        helper = self.scratch / "mcp/.local-workflow"
        helper.mkdir()
        for name in generate.RUNTIME_FILES:
            shutil.copyfile(HERE / name, helper / name)
        (helper / "manifest.json").write_text(json.dumps({"schema": 1, "entries": [entry]}), encoding="utf-8")
        notebook = generate.notebook(entry)
        (self.template / "quickstart.ipynb").write_text(notebook, encoding="utf-8")
        previous = Path.cwd()
        try:
            os.chdir(self.template)
            with patch("subprocess.run", side_effect=AssertionError("default subprocess")), \
                 patch("subprocess.Popen", side_effect=AssertionError("default process")), \
                 patch("socket.socket", side_effect=AssertionError("default network")), \
                 patch.object(Path, "write_text", side_effect=AssertionError("default write")), \
                 patch.object(Path, "mkdir", side_effect=AssertionError("default mkdir")), \
                 contextlib.redirect_stdout(io.StringIO()):
                namespace = {}
                for cell in json.loads(notebook)["cells"]:
                    if cell["cell_type"] == "code":
                        exec(compile(cell["source"], "moved quickstart", "exec"), namespace)
        finally:
            os.chdir(previous)

    def config(self, values):
        path = self.scratch / "operator.local.json"
        path.write_text(json.dumps(values), encoding="utf-8")
        return path

    def test_plan_passes_explicit_reviewed_flags_not_generic_shell_arguments(self):
        entry = self.entry()
        values = {name: "11111111-1111-4111-8111-111111111111" for name in (
            "subscription_id", "tenant_id", "project_principal_id", "project_client_id", "mcp_application_id")}
        values.update(resource_group="rg-project", foundry_account="foundry",
                      foundry_project="project", mcp_url="https://approved.invalid/mcp", scope_key="project")
        args, workspace = workflow.command(entry, self.template, config=self.config(values))
        self.assertEqual(str(self.template.resolve()), str(workspace))
        self.assertEqual(str(self.template / SAMPLES[0]), args[0])
        for key, value in values.items():
            self.assertEqual(value, args[args.index("--" + key.replace("_", "-")) + 1])
        self.assertNotIn("--apply", args)
        values["arbitrary_args"] = ["--apply"]
        with self.assertRaisesRegex(ValueError, "Unsupported"):
            workflow.command(entry, self.template, config=self.config(values))

    def test_plan_runs_actual_source_offline_with_distinct_fixture_ids(self):
        source = ROOT.parent / "mcp/usecase_code"
        if not source.is_dir():
            source = ROOT / "mcp/usecase_code"
        if not source.is_dir():
            self.skipTest("MCP source not present on this branch.")
        values = {name: str(uuid4()) for name in (
            "subscription_id", "tenant_id", "project_principal_id", "project_client_id", "mcp_application_id")}
        values.update(resource_group="rg-project", foundry_account="foundry",
                      foundry_project="project", mcp_url="https://approved.invalid/mcp", scope_key="project")
        args, _ = mcp_samples.command(source, self.config(values))
        code = ("import runpy,socket,sys,subprocess; "
                "deny=lambda *a,**k: (_ for _ in ()).throw(AssertionError('unexpected network/process')); "
                "socket.create_connection=deny; socket.socket=deny; subprocess.Popen=deny; "
                "sys.argv=sys.argv[1:]; runpy.run_path(sys.argv[0],run_name='__main__')")
        result = subprocess.run([sys.executable, "-B", "-c", code, *args], text=True, capture_output=True)
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        plan = json.loads(result.stdout)
        self.assertTrue(plan)
        self.assertIn(values["mcp_application_id"], result.stdout)

    def test_live_reads_require_cloud_opt_in_before_starting_any_process(self):
        entry = self.entry()
        with patch("subprocess.run", side_effect=AssertionError("process before consent")), \
             patch("subprocess.Popen", side_effect=AssertionError("process before consent")):
            for sample in ("read_only_client.py", "health_models.py"):
                with self.assertRaisesRegex(ValueError, "AllowAzure"):
                    workflow.execute(entry, self.template, "Run", allow_write=True, entry_script=sample)

    def test_preview_and_health_use_exact_source_contracts(self):
        entry = self.entry()
        runtime = self.config({"not": "an actual runtime"})
        settings = self.scratch / "sample.local.json"
        settings.write_text(json.dumps({"scope": "project", "object_id": "11111111-1111-4111-8111-111111111111",
                                        "repository_root": str(ROOT.parent)}), encoding="utf-8")
        args, _ = workflow.command(entry, self.template, config=settings, runtime=runtime,
                                   entry_script="foundry_readonly.py", question="Health?")
        self.assertEqual(str(self.template / "foundry_readonly.py"), args[0])
        self.assertNotIn("--live-read-only", args)
        self.assertEqual(str(runtime), args[args.index("--config") + 1])
        self.assertEqual("Health?", args[args.index("--question") + 1])
        values = json.loads(settings.read_text(encoding="utf-8"))
        values["expected_version"] = "1.26"
        settings.write_text(json.dumps(values), encoding="utf-8")
        args, _ = workflow.command(entry, self.template, config=settings, runtime=runtime,
                                   entry_script="health_models.py")
        self.assertTrue(args[0].endswith("mcp_samples.py"))
        self.assertIn(str(self.template / "health_models.py"), args)
        self.assertIn("1.26", args)
        with self.assertRaisesRegex(ValueError, "EntryScript"):
            workflow.command(entry, self.template, config=settings, entry_script="../unreviewed.py")

    def test_health_probe_closes_its_stdio_session_on_success_and_failure(self):
        for fail in (False, True):
            events = []
            @contextlib.asynccontextmanager
            async def connect(executable, arguments, env):
                events.append((executable, arguments, env))
                try:
                    yield "session"
                finally:
                    events.append("closed")
            invoke = AsyncMock(side_effect=RuntimeError("observation failed") if fail else None,
                               return_value={"ok": True, "data": {"status": "healthy"}})
            client = SimpleNamespace(connect_stdio=connect, invoke=invoke)
            with patch.dict(sys.modules, {"aifactory_mcp.client": client}), \
                 patch.dict(os.environ, {"UNRELATED_SECRET": "not-forwarded"}), \
                 contextlib.redirect_stdout(io.StringIO()):
                if fail:
                    with self.assertRaisesRegex(RuntimeError, "observation failed"):
                        asyncio.run(mcp_samples.probe(self.template / "health_models.py", "1.26", ["--scope", "project"]))
                else:
                    self.assertEqual(0, asyncio.run(mcp_samples.probe(
                        self.template / "health_models.py", "1.26", ["--scope", "project"])))
            self.assertEqual("closed", events[-1])
            self.assertEqual([sys.executable, ["-B", str(self.template / "health_models.py"), "--scope", "project"]],
                             list(events[0][:2]))
            self.assertNotIn("UNRELATED_SECRET", events[0][2])
            invoke.assert_awaited_once_with("session", "health_api_version", {"expected_version": "1.26"})


if __name__ == "__main__":
    unittest.main()
