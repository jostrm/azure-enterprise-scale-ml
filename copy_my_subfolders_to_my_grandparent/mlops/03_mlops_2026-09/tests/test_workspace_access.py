import base64
import importlib.util
import json
from pathlib import Path
import unittest

TEMPLATE = Path(__file__).parents[1]
SPEC = importlib.util.spec_from_file_location("workspace_access", TEMPLATE / "scripts" / "workspace_access.py")
access = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(access)

SUBSCRIPTION = "00000000-0000-0000-0000-00000000aaaa"
PRINCIPAL = "11111111-2222-3333-4444-555555555555"
WORKSPACE = (f"/subscriptions/{SUBSCRIPTION}/resourceGroups/acme-project001-prod-rg"
             "/providers/Microsoft.MachineLearningServices/workspaces/aml-001-prod")
STORAGE = (f"/subscriptions/{SUBSCRIPTION}/resourceGroups/acme-project001-prod-rg"
           "/providers/Microsoft.Storage/storageAccounts/saprj001prod")
CONFIG = {"runtime": {"subscription_id": SUBSCRIPTION, "resource_group": "acme-project001-prod-rg",
                      "workspace_name": "aml-001-prod", "environment_name": "prod"}}


def token(claims):
    body = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    return f"e30.{body}.signature"


class FakeAz:
    """Answers the three az calls of the script and records them; `create` is (exit code, stdout, stderr)."""

    def __init__(self, create=(0, "{}", ""), workspace=None):
        self.calls, self.create = [], create
        self.workspace = {"properties": {"storageAccount": STORAGE}} if workspace is None else workspace

    def __call__(self, arguments):
        self.calls.append(arguments)
        if arguments[:2] == ["account", "get-access-token"]:
            return 0, json.dumps({"accessToken": token({"oid": PRINCIPAL, "appid": "client"})}), ""
        if arguments[:1] == ["rest"]:
            return 0, json.dumps(self.workspace), ""
        if arguments[:3] == ["role", "assignment", "create"]:
            return self.create
        raise AssertionError(f"unexpected az call: {arguments}")

    def created(self):
        return [call for call in self.calls if call[:3] == ["role", "assignment", "create"]]


def option(call, name):
    return call[call.index(name) + 1]


class WorkspaceAccessTests(unittest.TestCase):
    def test_the_principal_is_the_oid_of_the_signed_in_identity(self):
        self.assertEqual(access.principal_of(token({"oid": PRINCIPAL})), PRINCIPAL)
        for bad in ("not-a-token", token({"sub": "x"}), token({"oid": "not-a-guid"})):
            with self.assertRaises(ValueError):
                access.principal_of(bad)

    def test_the_workspace_is_read_from_the_rollout_configuration(self):
        self.assertEqual(access.workspace_id(CONFIG), WORKSPACE)
        with self.assertRaises(ValueError):
            access.workspace_id({"runtime": {"subscription_id": SUBSCRIPTION, "resource_group": "rg"}})

    def test_the_identity_gets_blob_data_contributor_on_the_workspace_storage_account_only(self):
        az = FakeAz()
        result = access.ensure(CONFIG, az)
        self.assertEqual(result, {"storage_account": "saprj001prod", "principal": PRINCIPAL,
                                  "role": "Storage Blob Data Contributor", "assignment": "created"})
        (create,) = az.created()
        self.assertEqual(option(create, "--scope"), STORAGE)
        self.assertEqual(option(create, "--role"), access.BLOB_DATA_CONTRIBUTOR)
        self.assertEqual(option(create, "--assignee-object-id"), PRINCIPAL)
        self.assertEqual(option(create, "--assignee-principal-type"), "ServicePrincipal")
        rest = next(call for call in az.calls if call[:1] == ["rest"])
        self.assertIn(f"https://management.azure.com{WORKSPACE}?api-version=", option(rest, "--url"))

    def test_a_second_run_is_the_same_assignment_and_an_existing_one_is_fine(self):
        first, second = FakeAz(), FakeAz()
        access.ensure(CONFIG, first)
        access.ensure(CONFIG, second)
        self.assertEqual(option(first.created()[0], "--name"), option(second.created()[0], "--name"))
        exists = FakeAz(create=(1, "", "(RoleAssignmentExists) The role assignment already exists."))
        self.assertEqual(access.ensure(CONFIG, exists)["assignment"], "already there")

    def test_any_other_failure_stops_the_setup_with_the_reason(self):
        denied = FakeAz(create=(1, "", "(AuthorizationFailed) The client does not have authorization."))
        with self.assertRaises(RuntimeError) as raised:
            access.ensure(CONFIG, denied)
        self.assertIn("AuthorizationFailed", str(raised.exception))

    def test_a_workspace_without_a_storage_account_in_its_own_subscription_is_refused(self):
        for workspace in ({"properties": {}}, {"properties": {"storageAccount": STORAGE.replace("aaaa", "bbbb")}},
                          {"properties": {"storageAccount": WORKSPACE}}):
            az = FakeAz(workspace=workspace)
            with self.assertRaises(ValueError):
                access.ensure(CONFIG, az)
            self.assertEqual(az.created(), [])


if __name__ == "__main__":
    unittest.main()
