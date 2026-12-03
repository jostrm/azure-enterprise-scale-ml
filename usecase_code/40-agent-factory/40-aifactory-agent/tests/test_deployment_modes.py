from copy import deepcopy
import json
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

import deploy
from aifactory_agent.config import load_settings


@pytest.fixture
def update_setup(monkeypatch, tmp_path):
    settings = load_settings(Path(deploy.__file__).parent / "config.example.json")
    scope = next(iter(settings.scopes.values()))
    group = f"/subscriptions/{scope.subscription_id}/resourceGroups/{scope.resource_group}"
    args = SimpleNamespace(app_name="app", identity_name="app-mi", refresh_job_name="refresh",
                           refresh_identity_name="refresh-mi", environment="env", refresh_schedule="0 3 * * *")
    owner = {"managed-by": "enterprise-scale-ai-factory-agent"}
    environment = {"id": group + "/providers/Microsoft.App/managedEnvironments/env",
                   "properties": {"vnetConfiguration": {"internal": True}}}
    resources = {}
    for kind, name, identity_name, container in (
        ("containerApps", "app", "app-mi", "agent"), ("jobs", "refresh", "refresh-mi", "refresh"),
    ):
        identity_id = group + "/providers/Microsoft.ManagedIdentity/userAssignedIdentities/" + identity_name
        props = {"clientId": "11111111-1111-1111-1111-111111111111",
                 "principalId": "22222222-2222-2222-2222-222222222222", "tenantId": str(scope.tenant_id)}
        resources[identity_id] = {"id": identity_id, "tags": deepcopy(owner), "properties": props}
        resource_id = group + f"/providers/Microsoft.App/{kind}/{name}"
        resources[resource_id] = {
            "id": resource_id, "tags": deepcopy(owner),
            "identity": {"type": "UserAssigned", "userAssignedIdentities": {identity_id: deepcopy(props)}},
            "properties": {
                "provisioningState": "Succeeded", "environmentId": environment["id"],
                "configuration": {"triggerType": "Schedule", "scheduleTriggerConfig": {"cronExpression": "0 3 * * *"}}
                if kind == "jobs" else {"ingress": {"fqdn": "app.internal.example"}},
                "template": {"containers": [{"name": container, "env": [], "image": "old"}],
                             "scale": {"minReplicas": 1, "maxReplicas": 2}},
            },
        }
    calls = []

    def az(*argv):
        calls.append(argv)
        if argv[:2] == ("resource", "show"):
            if "--ids" in argv:
                return deepcopy(resources[argv[argv.index("--ids") + 1]])
            return deepcopy(environment)
        if argv[:1] == ("rest",):
            method = argv[argv.index("--method") + 1].lower()
            url = argv[argv.index("--url") + 1]
            if method == "get":
                roles = ["1407120a-92aa-4202-b7e9-c0e197c71c8f", "ba92f5b4-2d11-453d-a403-e96b0029c9fe",
                         "5e0bd9bd-7b93-4f28-af87-19fc36ad61bd", "142bfaed-a13f-4c2d-bed2-6db62c4a1009",
                         "eed3b665-ab3a-47b6-8f48-c9382fb1dad6", "acdd72a7-3385-48ef-bd42-f606fba81ae7",
                         "8ebe5a00-799e-43f5-93ac-243d3dce84a7"]
                role_scope = url.split("https://management.azure.com", 1)[1].split("/providers/Microsoft.Authorization")[0]
                return {"value": [{"properties": {"scope": role_scope, "principalId": props["principalId"],
                    "roleDefinitionId": f"/subscriptions/{scope.subscription_id}/providers/Microsoft.Authorization/roleDefinitions/{role}"}}
                    for role in roles]}
            assert method == "patch"
            body = json.loads(Path(argv[argv.index("--body") + 1].removeprefix("@")).read_text())
            assert "identity" not in body
            resource_id = url.split("https://management.azure.com", 1)[1].split("?")[0]
            resources[resource_id]["properties"].update(body["properties"])
            resources[resource_id]["tags"].update(body.get("tags", {}))
            return deepcopy(resources[resource_id])
        raise AssertionError(f"Forbidden call in routine update: {argv}")

    (tmp_path / "infra").mkdir()
    (tmp_path / "infra" / "bootstrap.sh").write_text("approved bootstrap")
    (tmp_path / ".build").mkdir()
    monkeypatch.setattr(deploy, "BASE", tmp_path)
    monkeypatch.setattr(deploy, "az", az)
    monkeypatch.setattr(deploy, "load_settings", lambda _: settings)
    return settings, args, environment, resources, calls


def test_update_verifies_existing_identity_and_patches_without_rbac_or_attachment(update_setup, monkeypatch, capsys):
    settings, args, _, resources, calls = update_setup
    package = MagicMock(return_value={"sha256": "a" * 64, "bytes": 42})
    blobs = MagicMock()
    blobs.return_value.__enter__.return_value.get_blob_client.return_value.get_blob_properties.return_value = SimpleNamespace(
        metadata={"sha256": "a" * 64}, size=42)
    monkeypatch.setattr(deploy, "package", package)
    monkeypatch.setattr(deploy, "BlobServiceClient", blobs)
    monkeypatch.setattr(deploy, "credential", lambda _: object())
    monkeypatch.setattr(sys, "argv", ["deploy.py", "--config", "config.json", "--environment", "env",
        "--app-name", "app", "--identity-name", "app-mi", "--refresh-job-name", "refresh",
        "--refresh-identity-name", "refresh-mi", "--mode", "update", "--apply"])
    deploy.main()
    output = json.loads(capsys.readouterr().out)
    assert output["deployment_state"] == "Succeeded"
    assert output["outputs"]["fqdn"]["value"] == "app.internal.example"
    assert output["refresh_job_outputs"]["jobId"]["value"].endswith("/jobs/refresh")
    assert package.call_count == 1
    writes = [c for c in calls if c[0] == "rest" and c[c.index("--method") + 1].lower() == "patch"]
    assert len(writes) == 2
    assert not any(c[0] == "deployment" for c in calls)
    for resource in resources.values():
        if "template" in resource.get("properties", {}):
            assert resource["properties"]["template"]["scale"] == {"minReplicas": 1, "maxReplicas": 2}
            env = {item["name"]: item.get("value") for item in resource["properties"]["template"]["containers"][0]["env"]}
            assert env["BUNDLE_SHA256"] == "a" * 64


@pytest.mark.parametrize("change", ["missing", "foreign", "attachment", "client", "tenant", "environment"])
def test_update_rejects_missing_or_mismatched_bootstrap_before_packaging(update_setup, monkeypatch, change):
    settings, args, environment, resources, calls = update_setup
    app_id = next(key for key in resources if "/containerApps/" in key)
    app = resources[app_id]
    identity_id = next(iter(app["identity"]["userAssignedIdentities"]))
    if change == "missing":
        resources.pop(app_id)
    elif change == "foreign":
        app["tags"] = {}
    elif change == "attachment":
        app["identity"]["userAssignedIdentities"] = {identity_id + "-other": {}}
    elif change == "client":
        app["identity"]["userAssignedIdentities"][identity_id]["clientId"] = "33333333-3333-3333-3333-333333333333"
    elif change == "tenant":
        resources[identity_id]["properties"]["tenantId"] = "33333333-3333-3333-3333-333333333333"
    else:
        app["properties"]["environmentId"] += "-other"
    with pytest.raises((RuntimeError, ValueError, KeyError)):
        deploy.approved_update_resources(settings, args, environment)
    assert not any(c[0] == "deployment" or "--body" in c for c in calls)


def test_update_missing_required_role_is_not_recreated(update_setup, monkeypatch):
    settings, args, environment, _, calls = update_setup
    original = deploy.az
    monkeypatch.setattr(deploy, "az", lambda *argv: {"value": []} if argv[0] == "rest" else original(*argv))
    with pytest.raises(RuntimeError, match="bootstrap|role"):
        deploy.approved_update_resources(settings, args, environment)


@pytest.mark.parametrize("mode", ["full", "bootstrap"])
def test_full_and_explicit_bootstrap_retain_privileged_templates(update_setup, monkeypatch, mode):
    settings, args, environment, _, _ = update_setup
    assert not settings.voice.enabled
    calls = []

    def az(*argv):
        calls.append(argv)
        if argv[:2] == ("resource", "show"):
            return environment
        if argv[:2] == ("resource", "list"):
            return []
        assert argv[:3] == ("deployment", "group", "create")
        return {"properties": {"provisioningState": "Succeeded",
                               "outputs": {"clientId": {"value": "11111111-1111-1111-1111-111111111111"}}}}

    monkeypatch.setattr(deploy, "az", az)
    monkeypatch.setattr(deploy, "package", lambda *args: {"sha256": "a" * 64, "bytes": 42})
    blobs = MagicMock()
    blobs.return_value.__enter__.return_value.get_blob_client.return_value.get_blob_properties.return_value = SimpleNamespace(
        metadata={"sha256": "a" * 64}, size=42)
    monkeypatch.setattr(deploy, "BlobServiceClient", blobs)
    monkeypatch.setattr(deploy, "credential", lambda _: object())
    monkeypatch.setattr(sys, "argv", ["deploy.py", "--config", "config.json", "--environment", "env",
                                    "--mode", mode, "--apply"])
    deploy.main()
    assert [call[call.index("--name") + 1] for call in calls if call[0] == "deployment"] == [
        "aifactory-agent-identity", "aifactory-agent-app", "aifactory-agent-refresh"]


def test_update_rejects_forbidden_preflight_without_falling_back(update_setup, monkeypatch):
    settings, args, environment, _, _ = update_setup
    original = deploy.az

    def az(*argv):
        if argv[0] == "rest":
            raise deploy.subprocess.CalledProcessError(1, ["az", "rest"], stderr="HTTP 403")
        return original(*argv)

    monkeypatch.setattr(deploy, "az", az)
    with pytest.raises(deploy.subprocess.CalledProcessError):
        deploy.approved_update_resources(settings, args, environment)


def test_update_waits_for_persisted_template_not_old_succeeded_state(update_setup, monkeypatch):
    settings, args, environment, resources, calls = update_setup
    approved = deploy.approved_update_resources(settings, args, environment)
    original, stale = deploy.az, {}
    sleeps = []

    def az(*argv):
        if argv[0] == "rest" and argv[argv.index("--method") + 1] == "patch":
            resource_id = argv[argv.index("--url") + 1].split(deploy.ARM)[1].split("?")[0]
            stale[resource_id] = deepcopy(resources[resource_id])
        elif argv[:2] == ("resource", "show") and "--ids" in argv:
            resource_id = argv[argv.index("--ids") + 1]
            if resource_id in stale:
                return stale.pop(resource_id)
        return original(*argv)

    monkeypatch.setattr(deploy, "az", az)
    monkeypatch.setattr(deploy.time, "sleep", sleeps.append)
    result = deploy.update_applications(settings, args, approved, "deployments/bundle", "a" * 64)
    assert set(result) == {"app", "refresh"}
    assert len(sleeps) == 2
    assert len([call for call in calls if "--body" in call]) == 2
