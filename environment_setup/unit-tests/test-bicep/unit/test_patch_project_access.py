"""Offline contract tests for the existing-project access-only entry point."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from unittest.mock import Mock

import pytest


BICEP = Path(__file__).resolve().parents[3] / "aifactory" / "bicep"
SCRIPT = BICEP / "scripts" / "patch-project-access.py"
SUB = "11111111-1111-1111-1111-111111111111"
TENANT = "22222222-2222-2222-2222-222222222222"
HUMAN = "33333333-3333-3333-3333-333333333333"
MI = "44444444-4444-4444-4444-444444444444"
SP = "55555555-5555-5555-5555-555555555555"
COMMON = f"/subscriptions/{SUB}/resourceGroups/demo-esml-common-swe-dev-002"
PROJECT = f"/subscriptions/{SUB}/resourceGroups/demo-esml-project012-swe-dev-002-rg"
REGISTRY = COMMON + "/providers/Microsoft.ContainerRegistry/registries/acrcommonabcdeswe001dev"
IDENTITY = PROJECT + "/providers/Microsoft.ManagedIdentity/userAssignedIdentities/mi-prj012-swe-dev-abcde0123456789-001"


@pytest.fixture
def patcher():
    spec = importlib.util.spec_from_file_location("project_access_patch", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def config(tmp_path):
    payload = {"dev": {
        "tenantId": TENANT, "dev_sub_id": SUB, "project_number_000": "012",
        "admin_aifactoryPrefixRG": "demo-", "admin_aifactorySuffixRG": "-002",
        "admin_locationSuffix": "swe", "admin_commonResourceSuffix": "-001",
        "admin_prjResourceSuffix": "-001", "projectPrefix": "esml-", "projectSuffix": "-rg",
        "vnetResourceGroupBase": "esml-common", "useCommonACR": True,
        "updateCommonACR": False, "acr_adminUserEnabled": False,
        "technical_admins_ad_object_id": f" {HUMAN.upper()}, {HUMAN} ",
        "use_ad_groups": True, "enablePersonas": False,
        "dev_service_connection": "existing-project-connection",
        "project_service_principal_OID_seeding_kv_name": "<optional>project-sp-oid",
        "tagsProject": '{"unchanged":"$(macro)"}',
    }}
    path = tmp_path / "variables.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


class Azure:
    def __init__(self):
        self.calls = []
        self.assignments = []
        self.account = {"id": SUB, "tenantId": TENANT}
        self.registries = [{"id": REGISTRY, "name": REGISTRY.split("/")[-1]}]
        self.identities = [{"id": IDENTITY, "name": IDENTITY.split("/")[-1],
                            "principalId": MI, "tenantId": TENANT}]
        self.tags = {}
        self.parameters = None

    def __call__(self, *args):
        self.calls.append(args)
        if args[:2] == ("account", "show"):
            return self.account
        if args[:2] == ("group", "show"):
            name = args[args.index("--name") + 1]
            return {"id": f"/subscriptions/{SUB}/resourceGroups/{name}", "tags": self.tags}
        if args[:2] == ("acr", "list"):
            return self.registries
        if args[:2] == ("acr", "show"):
            return {**self.registries[0], "roleAssignmentMode": "LegacyRegistryPermissions"}
        if args[:2] == ("identity", "list"):
            return self.identities
        if args[:3] == ("keyvault", "secret", "show"):
            return {"value": SP}
        if args[:3] == ("role", "assignment", "list"):
            return self.assignments
        if args[:3] == ("deployment", "group", "create"):
            path = args[args.index("--parameters") + 1].removeprefix("@")
            self.parameters = json.loads(Path(path).read_text())["parameters"]
            contract = {
                "registryId": REGISTRY,
                "pushRoleId": f"/subscriptions/{SUB}/providers/Microsoft.Authorization/roleDefinitions/8311e382-0749-4cb8-b61a-304f252e45ec",
                "readerRoleId": f"/subscriptions/{SUB}/providers/Microsoft.Authorization/roleDefinitions/acdd72a7-3385-48ef-bd42-f606fba81ae7",
                "credentialRoleId": f"/subscriptions/{SUB}/providers/Microsoft.Authorization/roleDefinitions/66666666-6666-6666-6666-666666666666",
            }
            humans = self.parameters["acrReaderUserObjectIds"]["value"]
            workloads = self.parameters["acrReaderServicePrincipalIds"]["value"]
            for principal in humans + workloads:
                for role in ("pushRoleId", "readerRoleId", *(("credentialRoleId",) if principal in humans else ())):
                    self.assignments.append({"principalId": principal, "scope": COMMON if role == "pushRoleId" else REGISTRY,
                                             "roleDefinitionId": contract[role]})
            return {"properties": {"provisioningState": "Succeeded", "outputs": {"registryAccess": {"value": contract}}}}
        raise AssertionError(f"Unexpected Azure command: {args}")


def invoke(patcher, config, azure, *extra):
    args = patcher.parse_args(["--variables-json", str(config), "--environment", "dev", *extra])
    return patcher.run(args, cli=azure)


def test_plan_reads_full_config_without_mutation_or_infrastructure_writes(patcher, config):
    before = config.read_bytes()
    azure = Azure()
    result = invoke(patcher, config, azure)
    assert result["mode"] == "plan"
    assert result["acr"]["registry"] == REGISTRY
    assert result["acr"]["humans"] == [HUMAN]
    assert result["acr"]["workloads"] == [MI]
    assert all(call[:2] != ("deployment", "group") for call in azure.calls)
    assert all(call[:2] != ("account", "set") for call in azure.calls)
    assert config.read_bytes() == before


def test_apply_only_calls_shared_rbac_module_and_keeps_unfiltered_read_lists(patcher, config):
    azure = Azure()
    azure.assignments = [{"principalId": HUMAN, "scope": COMMON,
                          "roleDefinitionId": f"/subscriptions/{SUB}/providers/Microsoft.Authorization/roleDefinitions/8311e382-0749-4cb8-b61a-304f252e45ec"}]
    result = invoke(patcher, config, azure, "--mode", "apply",
                    "--service-connection", "existing-project-connection")
    assert result["status"] == "applied"
    call = next(c for c in azure.calls if c[:3] == ("deployment", "group", "create"))
    assert Path(call[call.index("--template-file") + 1]) == BICEP / "modules" / "commonRGRbac.bicep"
    assert call[call.index("--mode") + 1] == "Incremental"
    assert azure.parameters["userObjectIds"]["value"] == []
    assert azure.parameters["acrReaderUserObjectIds"]["value"] == [HUMAN]
    assert azure.parameters["servicePrincipleAndMIArray"]["value"] == [MI]
    assert "adminUserEnabled" not in azure.parameters
    assert not Path(call[call.index("--parameters") + 1].removeprefix("@")).exists()


@pytest.mark.parametrize("field,value", [
    ("tenantId", SP), ("id", SP),
])
def test_wrong_login_fails_before_resource_reads(patcher, config, field, value):
    azure = Azure()
    azure.account[field] = value
    with pytest.raises(ValueError, match="tenant/subscription"):
        invoke(patcher, config, azure, "--mode", "apply")
    assert len(azure.calls) == 1


def test_service_connection_disagreement_fails_before_azure(patcher, config):
    azure = Azure()
    with pytest.raises(ValueError, match="service connection"):
        invoke(patcher, config, azure, "--service-connection", "different")
    assert azure.calls == []


@pytest.mark.parametrize("collection", ["registries", "identities"])
def test_ambiguous_live_resources_are_not_guessed(patcher, config, collection):
    azure = Azure()
    getattr(azure, collection).append(dict(getattr(azure, collection)[0]))
    with pytest.raises(ValueError, match="exactly one"):
        invoke(patcher, config, azure, "--mode", "apply")
    assert azure.parameters is None


def test_groups_v1_cannot_be_downgraded_by_a_legacy_file(patcher, config):
    azure = Azure()
    azure.tags["AIF-Persona-Access"] = "groups-v1"
    with pytest.raises(ValueError, match="groups-v1"):
        invoke(patcher, config, azure, "--mode", "apply")
    assert azure.parameters is None


def test_selected_seeding_secret_reads_only_oid_not_credentials(patcher, config):
    payload = json.loads(config.read_text())
    payload["dev"].update({
        "project_service_principal_OID_seeding_kv_name": "project012-sp-oid",
        "dev_admin_bicep_kv_fw": "seed-vault",
        "dev_admin_bicep_input_keyvault_subscription": SUB,
    })
    config.write_text(json.dumps(payload))
    azure = Azure()
    result = invoke(patcher, config, azure)
    assert result["acr"]["workloads"] == [MI, SP]
    calls = [c for c in azure.calls if c[:2] == ("keyvault", "secret")]
    assert len(calls) == 1
    assert "project012-sp-oid" in calls[0]


def test_stage_uses_release_section_and_common_rg_override(patcher, config):
    payload = json.loads(config.read_text())
    payload["stage_prod"] = {**payload["dev"], "test_sub_id": SUB,
                             "admin_locationSuffix": "swc", "commonResourceGroup_param": "existing-common"}
    config.write_text(json.dumps(payload))
    values = patcher.load_values(config, "stage")
    scopes = patcher.scopes(values, "test")
    assert scopes["common"].endswith("/existing-common")
    assert scopes["project"].endswith("/demo-esml-project012-swc-test-002-rg")


def test_pipeline_uses_original_connections_and_passes_config_as_data():
    pipeline = BICEP / "copy_to_local_settings/azure-devops/esml-yaml-pipelines/esml-infra-project/infra-project-access.yaml"
    text = pipeline.read_text(encoding="utf-8")
    for environment in ("dev", "test", "prod"):
        assert f"variables.{environment}_service_connection" in text
    assert "template: ../variables/variables.yaml" in text
    assert "scriptType: bash" in text
    assert "default: plan" in text
    assert 'CONFIG_FILE: ${{ parameters.configFile }}' in text
    assert '--variables-json "$CONFIG_FILE"' in text
    assert "continueOnError: true" not in text
    assert "trigger: none" in text and "pr: none" in text


def test_bash_wrapper_passes_arguments_without_eval():
    text = (BICEP / "scripts/patch-project-access.sh").read_text()
    assert '"$@"' in text
    assert "set -euo pipefail" in text
    assert "eval " not in text


def test_bash_client_runs_on_supported_host():
    bash = r"C:\Program Files\Git\bin\bash.exe" if os.name == "nt" else shutil.which("bash")
    result = subprocess.run([bash, str(BICEP / "scripts/patch-project-access.sh"), "--help"],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert "--variables-json" in result.stdout


def test_common_registry_disabled_does_not_discover_or_mutate_acr(patcher, config):
    payload = json.loads(config.read_text())
    payload["dev"]["useCommonACR"] = False
    config.write_text(json.dumps(payload))
    azure = Azure()
    result = invoke(patcher, config, azure, "--mode", "apply")
    assert result["acr"]["status"] == "skipped"
    assert not any(c[0] in ("acr", "identity", "deployment") for c in azure.calls)


@pytest.mark.parametrize("error", ["transport", "failed-deployment", "abac", "wrong-resource"])
def test_cloud_errors_cannot_be_reported_as_success(patcher, config, error):
    azure = Azure()
    def cli(*args):
        response = azure(*args)
        if args[:2] == ("acr", "show"):
            if error == "transport":
                raise RuntimeError("AuthorizationFailed")
            if error == "abac":
                response["roleAssignmentMode"] = "AbacRepositoryPermissions"
            if error == "wrong-resource":
                response["id"] = REGISTRY + "other"
        if args[:3] == ("deployment", "group", "create") and error == "failed-deployment":
            response["properties"]["provisioningState"] = "Failed"
        return response
    with pytest.raises((ValueError, RuntimeError)):
        invoke(patcher, config, cli, "--mode", "apply")


def test_personas_reuse_reviewed_engine_and_suppress_legacy_humans(patcher, config, monkeypatch):
    payload = json.loads(config.read_text())
    payload["dev"]["enablePersonas"] = True
    config.write_text(json.dumps(payload))
    bridge = Mock()
    bridge.access.provision.return_value = {"state": "applied"}
    manifest = {"reviewed": True}
    preview = Mock(return_value=(bridge, manifest, {"state": "preview"}))
    monkeypatch.setattr(patcher, "persona_preview", preview)
    azure = Azure()
    result = invoke(patcher, config, azure, "--mode", "apply")
    assert result["acr"]["humans"] == []
    assert azure.parameters["acrReaderUserObjectIds"]["value"] == []
    bridge.access.provision.assert_called_once_with(manifest, scope="project", execute=True, cli=azure)


def test_blocked_personas_prevent_acr_writes(patcher, config, monkeypatch):
    payload = json.loads(config.read_text())
    payload["dev"]["enablePersonas"] = True
    config.write_text(json.dumps(payload))
    monkeypatch.setattr(patcher, "persona_preview", Mock(side_effect=ValueError("Persona access preview blocked")))
    azure = Azure()
    with pytest.raises(ValueError, match="blocked"):
        invoke(patcher, config, azure, "--mode", "apply")
    assert azure.parameters is None


def test_release_does_not_import_or_silently_emulate_personas(patcher, config):
    assert not (BICEP / "personas/pipeline.py").is_file()
    values = patcher.load_values(config, "dev")
    with pytest.raises(ValueError, match="no groups-v1 engine"):
        patcher.persona_preview(values, "dev", config.parent, Azure())


def test_release_does_not_silently_accept_newer_exact_environment_sections(patcher, config):
    payload = json.loads(config.read_text())
    payload["test"] = {"test_sub_id": SUB}
    config.write_text(json.dumps(payload))
    with pytest.raises(SystemExit):
        patcher.load_values(config, "test")


def test_existing_registry_reader_is_not_recreated_with_a_different_name(patcher, config):
    azure = Azure()
    azure.assignments = [{"principalId": HUMAN, "scope": REGISTRY,
                          "roleDefinitionId": f"/subscriptions/{SUB}/providers/Microsoft.Authorization/roleDefinitions/acdd72a7-3385-48ef-bd42-f606fba81ae7"}]
    invoke(patcher, config, azure, "--mode", "apply")
    assert azure.parameters["existingAcrReaderPrincipalIds"]["value"] == [HUMAN]
    module = (BICEP / "modules/commonRGRbac.bicep").read_text()
    assert "param existingAcrReaderPrincipalIds array = []" in module
    assert module.count("if (!contains(existingAcrReaderPrincipalIds, principalId))") == 2


def test_missing_live_grant_after_deployment_is_not_success(patcher, config):
    azure = Azure()
    def cli(*args):
        response = azure(*args)
        if args[:3] == ("role", "assignment", "list") and azure.parameters is not None:
            return []
        return response
    with pytest.raises(RuntimeError, match="missing"):
        invoke(patcher, config, cli, "--mode", "apply")


def test_role_verification_accepts_azure_normalized_custom_role_id(patcher, config):
    azure = Azure()
    def cli(*args):
        response = azure(*args)
        if args[:3] == ("deployment", "group", "create"):
            contract = response["properties"]["outputs"]["registryAccess"]["value"]
            contract["credentialRoleId"] = contract["credentialRoleId"].replace(
                f"/subscriptions/{SUB}/providers/", COMMON + "/providers/")
        return response
    assert invoke(patcher, config, cli, "--mode", "apply")["status"] == "applied"
