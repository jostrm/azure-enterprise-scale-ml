"""Project uploads and actual AML workload identities never receive Common writers."""

from copy import deepcopy

import pytest

from test_persona_access import Azure, GROUPS, PROJECT, SUB, manifest
from personas import access, policy, groups, lake


ACCOUNT = (PROJECT + "/providers/Microsoft.Storage/storageAccounts/projectstore").lower()
CONTAINER = ACCOUNT + "/blobservices/default/containers/uploads"
WORKSPACE = (PROJECT + "/providers/Microsoft.MachineLearningServices/workspaces/ml").lower()
IDENTITY = (PROJECT + "/providers/Microsoft.ManagedIdentity/userAssignedIdentities/runtime").lower()
COMPUTE = WORKSPACE + "/computes/cpu"
PRINCIPAL = "33333333-3333-3333-3333-333333333333"
CLIENT = "44444444-4444-4444-4444-444444444444"
HUB = (PROJECT + "/providers/Microsoft.EventHub/namespaces/events/eventhubs/scoring").lower()


def configured():
    value = manifest()
    value["project_data"] = {
        "container_resource_ids": [CONTAINER],
        "aml_workspace_resource_ids": [WORKSPACE],
        "runtimes": [{
            "identity_resource_id": IDENTITY, "compute_resource_ids": [COMPUTE],
            "container_resource_ids": [CONTAINER], "source_read": False,
            "eventhub_resource_ids": [HUB],
        }],
    }
    return value


class ProjectAzure(Azure):
    def __init__(self):
        super().__init__()
        self.default_account = ACCOUNT
        self.attached = True
        self.resources += [
            {"id": ACCOUNT, "type": "Microsoft.Storage/storageAccounts"},
            {"id": WORKSPACE, "type": "Microsoft.MachineLearningServices/workspaces"},
        ]

    def __call__(self, *args):
        if args[:2] == ("resource", "show"):
            self.calls.append(args)
            identity = args[args.index("--ids") + 1]
            result = {"id": identity, "type": policy.resource_type(identity)}
            if identity == WORKSPACE:
                result["properties"] = {"storageAccount": self.default_account}
            if identity == COMPUTE:
                result["identity"] = {"userAssignedIdentities": {IDENTITY: {}} if self.attached else {}}
            return result
        if args[:2] == ("identity", "show"):
            self.calls.append(args)
            return {"id": IDENTITY, "principalId": PRINCIPAL, "clientId": CLIENT}
        if args[:3] == ("ml", "datastore", "list"):
            self.calls.append(args)
            return [{"name": "workspaceblobstore", "is_default": True, "type": "azure_blob",
                     "account_name": self.default_account.rsplit("/", 1)[1],
                     "container_name": "azureml-blobstore-real"}]
        if args[:3] == ("role", "assignment", "create") and args[args.index("--assignee-principal-type") + 1] == "ServicePrincipal":
            rewritten = list(args)
            rewritten[rewritten.index("--assignee-principal-type") + 1] = "Group"
            result = super().__call__(*rewritten)
            self.assignments[-1]["principalType"] = "ServicePrincipal"
            return {**result, "principalType": "ServicePrincipal"}
        return super().__call__(*args)


def test_project_upload_and_actual_aml_default_container_are_discovered():
    from personas.project_data import discover
    value = policy.validate_manifest(configured())
    report = discover(value, ProjectAzure())
    assert set(report["container_resource_ids"]) == {
        CONTAINER, ACCOUNT + "/blobservices/default/containers/azureml-blobstore-real"}
    assert report["runtimes"][0]["principal_id"] == PRINCIPAL
    assert report["runtimes"][0]["client_id"] == CLIENT


@pytest.mark.parametrize("change", ["common-container", "wrong-default", "unattached", "trusted-writer"])
def test_project_data_rejects_unsafe_scope_or_unbound_identity(change):
    from personas.project_data import discover
    value, cli = configured(), ProjectAzure()
    if change == "common-container":
        value["project_data"]["container_resource_ids"] = [CONTAINER.replace("project-rg", "common-rg")]
    elif change == "wrong-default":
        cli.default_account = ACCOUNT.replace("project-rg", "common-rg")
    elif change == "unattached":
        cli.attached = False
    else:
        value["adoption"] = {"trusted_lake_admin_principal_ids": [PRINCIPAL]}
    with pytest.raises(ValueError):
        discover(policy.validate_manifest(value), cli)


def test_plan_scopes_human_blob_and_actual_local_upload_and_workload_eventhub_grants():
    from personas.project_data import discover
    value = policy.validate_manifest(configured())
    value["_project_data"] = discover(value, ProjectAzure())
    definitions, assignments = access._plan(value, "project", GROUPS, {})
    blobs = [item for item in assignments if item["role_key"] == "project-artifacts"]
    assert blobs
    assert all(item["scope"].startswith(ACCOUNT + "/blobservices/default/containers/") for item in blobs)
    assert {item["persona"] for item in blobs if item["principalType"] == "Group"} == {
        "persona200", "persona201", "persona210", "persona211", "persona213"}
    runtime = [item for item in assignments if item["principalId"] == PRINCIPAL]
    assert runtime and all(item["principalType"] == "ServicePrincipal" for item in runtime)
    assert any(item["role_key"] == "eventhub-receiver" and item["scope"] == HUB for item in runtime)
    assert any(item["scope"].endswith("/containers/azureml-blobstore-real") for item in blobs)
    assert "Microsoft.MachineLearningServices/workspaces/datastores/listsecrets/action" not in str(
        [item for item in definitions if item["key"] == "project-artifacts"])
    assert any(item["role_key"] == "runtime-identity-user" and item["scope"] == IDENTITY
               for item in assignments if item["principalType"] == "Group")


def test_project_data_real_reconcile_is_idempotent_and_clears_untrusted_discovery(monkeypatch):
    value, cli = configured(), ProjectAzure()
    value["_project_data"] = {"runtimes": [{"principal_id": "untrusted"}]}
    assert "_project_data" not in policy.validate_manifest(value)
    monkeypatch.setattr(groups, "resolve_seeded_groups", lambda *args: GROUPS)
    monkeypatch.setattr(lake, "provision_lake", lambda *args: {"state": "complete", "blockers": []})
    result = access.provision(value, execute=True, cli=cli)
    assert result["state"] == "applied"
    assert any(item["principalId"] == PRINCIPAL for item in result["assignments"])
    cli.calls.clear()
    assert access.provision(value, execute=True, cli=cli)["state"] == "applied"
    assert not cli.mutations
