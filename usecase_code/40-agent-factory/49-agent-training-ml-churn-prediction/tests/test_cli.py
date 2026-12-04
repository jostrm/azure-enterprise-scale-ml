import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from unittest import mock

from tests.support import ENDPOINT, FACTORY, TEMPLATE, consumer

import main
from ml_agent.configuration import write_json
from ml_agent.usecases import CHURN


def run(*argv):
    output, errors = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
        code = main.main(list(argv))
    return code, (json.loads(output.getvalue()) if output.getvalue() else json.loads(errors.getvalue()))


class CommandTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temporary.name)
        cls.config_path = write_json(cls.root / "config.json", consumer(cls.root, instantiate=False))

    @classmethod
    def tearDownClass(cls):
        cls.temporary.cleanup()

    def test_init_config_names_the_agent_version(self):
        """aif-220, 2026-12-04: the agent stores the fingerprint of its configuration, so a configuration with a
        new champion needs its own agent version ("Persisted agent ownership/configuration does not match this
        operator binding" on the second GenAIOps run). init-config takes that version; the default stays v1."""
        orange = self.root / "versions" / "orange"
        consumer(self.root / "versions", instantiate=False)
        arguments = ["init-config", "--factory-config", str(orange / "aifactory" / "agent-factory" / "config.json"),
                     "--target", "factory-test-project001-dev", "--orange-root", str(orange),
                     "--reviewed-rollout", str(orange / "reviewed" / "esml-rollout.local.json"),
                     "--champion-receipts", str(orange / "receipts" / "mlf-mp-02-1008"),
                     "--project-endpoint", ENDPOINT, "--model-deployment", "gpt-test",
                     "--state-root", str(orange / "aifactory" / "agent-factory" / "state")]
        with mock.patch("agent_factory.cli.load_selection", return_value=(None, FACTORY, None)):
            for extra, want in (([], "v1"), (["--agent-version", "v7"], "v7")):
                output = self.root / "versions" / f"config-{want}.json"
                code, result = run(*arguments, "--output", str(output), *extra)
                self.assertEqual(code, 0, result)
                self.assertEqual(json.loads(output.read_text(encoding="utf-8"))["version"], want)
            code, result = run(*arguments, "--output", str(self.root / "versions" / "bad.json"), "--agent-version", "not ok")
            self.assertNotEqual(code, 0)

    def test_plan_prints_the_hash_to_approve(self):
        code, result = run("plan", "--config", str(self.config_path))
        self.assertEqual(code, 0)
        self.assertRegex(result["plan_sha256"], r"^[0-9a-f]{64}$")
        self.assertIn("--plan-sha256", result["approve_with"])
        self.assertEqual(result["usecases"][CHURN]["model_name"], "M49_49_agent_training_ml_churn_prediction")

    def test_live_commands_need_an_approved_plan(self):
        for command in ("create-usecase", "publish-shared", "train", "retrain", "infer"):
            with self.subTest(command):
                code, result = run(command, "--config", str(self.config_path), "--usecase", CHURN, "--apply",
                                   "--allow-paid")
                self.assertEqual(code, 2)
                self.assertIn("--approved-plan", result["error"])

    def test_publication_requires_a_separate_admin_plan(self):
        from ml_agent.configuration import read_json
        code, result = run("plan", "--config", str(self.config_path), "--publish-shared")
        self.assertEqual(code, 0)
        plan = read_json(result["plan"])
        self.assertIn("publish-shared", plan["usecases"][CHURN]["operations"])
        self.assertEqual(len(plan["usecases"][CHURN]["shared_publication_roots"]), 6)
        code, result = run("create-usecase", "--publish-shared")
        self.assertEqual(code, 2)
        self.assertIn("only", result["error"])

    def test_generated_state_cannot_be_written_inside_the_template(self):
        code, result = run("offline", "--config", str(self.config_path), "--work", str(TEMPLATE / "work"))
        self.assertEqual(code, 2)
        self.assertIn("outside the replaceable template", result["error"])


if __name__ == "__main__":
    unittest.main()
