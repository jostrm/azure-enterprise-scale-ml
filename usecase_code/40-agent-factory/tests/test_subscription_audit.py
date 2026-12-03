"""The audit cache is explicit, principal-pinned and never the deployment cache."""
import base64
import json
import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from agent_factory.azure import ARM
from agent_factory import azure
from agent_factory import cli
from agent_factory.cli import parser
from agent_factory.subscription_audit import SubscriptionAuditSession

TENANT = "11111111-1111-1111-1111-111111111111"
SUB = "22222222-2222-2222-2222-222222222222"
AUDITOR = "88888888-8888-8888-8888-888888888888"


def document(**changes):
    claims = {"tid": TENANT, "oid": AUDITOR, "aud": ARM, "exp": 9999999999}
    claims.update(changes.pop("claims", {}))
    payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    return {"tenant": TENANT, "subscription": SUB, "expires_on": 9999999999,
            "accessToken": f"header.{payload}.signature", **changes}


class SubscriptionAuditTests(unittest.TestCase):
    def session(self):
        return SubscriptionAuditSession(SUB, TENANT, Path(__file__).parent, AUDITOR)

    def token(self, value):
        response = SimpleNamespace(returncode=0, stdout=json.dumps(value))
        with patch("agent_factory.subscription_audit.shutil.which", return_value="az"), \
                patch("agent_factory.subscription_audit.subprocess.run", return_value=response) as run:
            result = self.session().token(ARM)
        return result, run

    def test_explicit_child_process_cache_and_subscription_no_global_change(self):
        before = dict(os.environ)
        value = document()
        token, run = self.token(value)
        self.assertEqual(value["accessToken"], token)
        args, kwargs = run.call_args
        self.assertEqual(str(Path(__file__).parent.resolve()), kwargs["env"]["AZURE_CONFIG_DIR"])
        self.assertIn("--subscription", args[0])
        self.assertIn(SUB, args[0])
        self.assertNotIn("login", args[0])
        self.assertNotIn("set", args[0])
        self.assertEqual(before, dict(os.environ))

    def test_wrong_tenant_subscription_principal_and_audience_fail(self):
        for value in (document(tenant=AUDITOR), document(subscription=AUDITOR),
                      document(claims={"tid": AUDITOR}), document(claims={"oid": SUB}),
                      document(claims={"aud": "https://graph.microsoft.com"}),
                      document(accessToken="opaque"), document(claims={"exp": 1})):
            with self.subTest(value=value), self.assertRaises((RuntimeError, ValueError)):
                self.token(value)

    def test_cache_must_exist_and_principal_is_mandatory(self):
        with self.assertRaises(ValueError):
            SubscriptionAuditSession(SUB, TENANT, Path(__file__) / "missing", AUDITOR)
        with self.assertRaises(ValueError):
            SubscriptionAuditSession(SUB, TENANT, Path(__file__).parent, "")

    def test_audit_session_only_accepts_subscription_assignment_reads(self):
        session = self.session()
        for method, url in (
            ("PUT", f"{ARM}/subscriptions/{SUB}/providers/Microsoft.Authorization/roleAssignments"),
            ("GET", f"{ARM}/subscriptions/{AUDITOR}/providers/Microsoft.Authorization/roleAssignments"),
            ("GET", f"{ARM}/subscriptions/{SUB}/resources"),
            ("GET", "https://graph.microsoft.com/v1.0/me"),
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                session.request(method, url)

    def test_request_uses_selected_auditor_bearer_token(self):
        response = SimpleNamespace(returncode=0, stdout=json.dumps(document()))
        from unittest.mock import MagicMock
        opener = MagicMock()
        opener.open.return_value.__enter__.return_value.read.return_value = b'{"value":[]}'
        with patch("agent_factory.subscription_audit.shutil.which", return_value="az"), \
                patch("agent_factory.subscription_audit.subprocess.run", return_value=response), \
                patch.object(azure, "build_opener", return_value=opener):
            self.session().request("GET", f"{ARM}/subscriptions/{SUB}/providers/Microsoft.Authorization/roleAssignments")
        request = opener.open.call_args.args[0]
        self.assertEqual("Bearer " + document()["accessToken"], request.get_header("Authorization"))

    def test_cli_and_config_pin_the_approved_auditor(self):
        args = parser().parse_args(["configure-azure-mcp", "--config", "config.json",
                                   "--subscription-audit-config", "audit.json", "--apply"])
        self.assertEqual(Path("audit.json"), args.subscription_audit_config)
        config = {"subscription_id": SUB, "tenant_id": TENANT, "principal_id": AUDITOR,
                  "azure_config_dir": str(Path(__file__).parent)}
        target = SimpleNamespace(subscription_id=SUB, tenant_id=TENANT)
        with patch.object(Path, "read_text", return_value=json.dumps(config)):
            self.assertEqual(AUDITOR, SubscriptionAuditSession.from_config(Path("audit.json"), target).principal_id)
            for field in ("tenant_id", "subscription_id"):
                wrong = SimpleNamespace(**{**vars(target), field: AUDITOR})
                with self.subTest(field=field), self.assertRaises(ValueError):
                    SubscriptionAuditSession.from_config(Path("audit.json"), wrong)
        with patch.object(Path, "read_text", return_value=json.dumps({**config, "client_secret": "not-allowed"})):
            with self.assertRaises(ValueError):
                SubscriptionAuditSession.from_config(Path("audit.json"), target)

    def test_cli_routes_audit_only_to_connection_not_normal_discovery(self):
        target = SimpleNamespace(subscription_id=SUB, tenant_id=TENANT,
                                 account_name="foundry", project_name="project",
                                 storage_summary=lambda **kwargs: {}, to_dict=lambda: {})
        normal, auditor = object(), object()
        for command in ("configure-azure-mcp", "discover"):
            args = parser().parse_args([command, "--config", "config.json",
                                       "--subscription-audit-config", "audit.json", "--apply"])
            with self.subTest(command=command), \
                    patch.object(cli, "load_selection", return_value=({}, target, {})), \
                    patch.object(cli, "AzureSession", return_value=normal), \
                    patch.object(cli, "discover", return_value=target) as discover, \
                    patch.object(cli, "write_json"), \
                    patch.object(Path, "read_text", return_value="{}"), \
                    patch.object(SubscriptionAuditSession, "from_config", return_value=auditor) as approved, \
                    patch("agent_factory.mcp_control.build_mcp_plan", return_value={}), \
                    patch("agent_factory.mcp_connection.configure_mcp_connection", return_value={}) as configure:
                cli.run(args)
                self.assertIs(normal, discover.call_args.args[1])
                if command == "configure-azure-mcp":
                    self.assertIs(normal, configure.call_args.args[0])
                    self.assertIs(auditor, configure.call_args.kwargs["audit_session"])
                    approved.assert_called_once()
                else:
                    approved.assert_not_called()
                    configure.assert_not_called()
