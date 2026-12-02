import json
import re
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest
from pydantic import ValidationError

import deploy
from aifactory_agent import config, foundry
from aifactory_agent.config import Settings
from test_conversation import caller
from test_model_usage import COMPONENT, payload, provider_response, tracked
from test_skill_packaging import package_inputs


APP_CLIENT = "11111111-1111-4111-8111-111111111111"
APP_OBJECT = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
JOB_CLIENT = "33333333-3333-4333-8333-333333333333"
JOB_OBJECT = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"


def bound_data(tracked):
    data = tracked.settings.model_dump(mode="json")
    data["azure"].update(credential="managed_identity", managed_identity_client_id=APP_CLIENT)
    data["usage_tracking"]["workload_principal"] = {
        "tenant_id": tracked.settings.tenant_id, "object_id": APP_OBJECT, "client_id": APP_CLIENT,
    }
    return data


def request(settings):
    client = SimpleNamespace(responses=SimpleNamespace(create=Mock(return_value=provider_response())))
    foundry.create_response(client, settings, [], {})
    return client


@pytest.mark.parametrize("api_kind", ["responses", "embeddings"])
def test_background_binding_is_serviceprincipal_with_canonical_ids(tracked, api_kind):
    data = bound_data(tracked)
    data["usage_tracking"]["workload_principal"]["object_id"] = APP_OBJECT.upper()
    settings = Settings.model_validate(data)
    if api_kind == "responses":
        request(settings)
    else:
        client = SimpleNamespace(embeddings=SimpleNamespace(create=Mock(return_value=provider_response())))
        tracked.module.embedding_request(settings, client, ["private source text"])
    value = payload(tracked.events[0])
    assert value["identity_validated"] is True and value["requester_kind"] == "serviceprincipal"
    assert value["entra_tenant_id"] == settings.tenant_id
    assert value["entra_object_id"] == APP_OBJECT and value["validated_application_id"] == APP_CLIENT
    assert settings.usage_tracking.workload_principal.model_dump(mode="json")["object_id"] == APP_OBJECT
    assert [phase for phase, _ in tracked.records] == ["start", "end"]
    assert value["api_kind"] == api_kind


@pytest.mark.parametrize("client_id", ["22222222-2222-4222-8222-222222222222", None])
def test_workload_binding_never_overrides_human_context_or_its_application(tracked, client_id):
    settings = Settings.model_validate(bound_data(tracked))
    principal = caller(settings, client_id=client_id)
    with tracked.module.request_context(settings, principal, "project001-dev"):
        request(settings)
    value = payload(tracked.events[0])
    assert value["requester_kind"] == "user" and value["entra_object_id"] == principal.object_id
    assert value["validated_application_id"] == (client_id or "")
    assert value["entra_object_id"] != APP_OBJECT


def test_cli_background_ignores_dormant_managed_identity_binding(tracked):
    data = bound_data(tracked)
    data["azure"]["credential"] = "cli"
    settings = Settings.model_validate(data)
    request(settings)
    value = payload(tracked.events[0])
    assert value["identity_validated"] is False
    assert value["requester_kind"] == value["entra_object_id"] == value["validated_application_id"] == ""


def test_managed_identity_without_explicit_binding_remains_unknown(tracked):
    data = bound_data(tracked)
    data["usage_tracking"].pop("workload_principal")
    request(Settings.model_validate(data))
    assert payload(tracked.events[0])["identity_validated"] is False


@pytest.mark.parametrize("change", ["tenant", "client", "missing_client", "invalid_object"])
def test_invalid_or_mismatched_workload_binding_fails_config_validation(tracked, change):
    data = bound_data(tracked)
    if change == "tenant":
        data["usage_tracking"]["workload_principal"]["tenant_id"] = JOB_CLIENT
    elif change == "client":
        data["azure"]["managed_identity_client_id"] = JOB_CLIENT
    elif change == "missing_client":
        data["azure"]["managed_identity_client_id"] = None
    else:
        data["usage_tracking"]["workload_principal"]["object_id"] = "not-a-guid"
    with pytest.raises(ValidationError):
        Settings.model_validate(data)


def test_runtime_guard_blocks_mismatch_before_request_even_if_validation_was_bypassed(tracked):
    settings = Settings.model_validate(bound_data(tracked))
    settings = settings.model_copy(update={"azure": settings.azure.model_copy(update={
        "managed_identity_client_id": JOB_CLIENT,
    })})
    client = SimpleNamespace(responses=SimpleNamespace(create=Mock(return_value=provider_response())))
    with pytest.raises(ValueError, match="workload|identity"):
        foundry.create_response(client, settings, [], {})
    client.responses.create.assert_not_called()
    assert not tracked.records


def test_refresh_drops_app_binding_when_no_job_metadata_is_supplied(tracked, tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps(bound_data(tracked)), encoding="utf-8")
    config.configure_refresh_identity(path, client_id=JOB_CLIENT)
    settings = Settings.model_validate_json(path.read_text())
    assert settings.azure.managed_identity_client_id == JOB_CLIENT
    assert settings.usage_tracking.workload_principal is None
    request(settings)
    assert payload(tracked.events[0])["identity_validated"] is False


def test_refresh_accepts_only_explicit_verified_job_binding(tracked, tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps(bound_data(tracked)), encoding="utf-8")
    binding = {"tenant_id": tracked.settings.tenant_id, "object_id": JOB_OBJECT, "client_id": JOB_CLIENT}
    config.configure_refresh_identity(path, client_id=JOB_CLIENT, workload_principal_json=json.dumps(binding))
    request(Settings.model_validate_json(path.read_text()))
    value = payload(tracked.events[0])
    assert value["requester_kind"] == "serviceprincipal"
    assert value["entra_object_id"] == JOB_OBJECT and value["validated_application_id"] == JOB_CLIENT
    assert APP_OBJECT not in json.dumps(tracked.records)


@pytest.mark.parametrize("binding", ["invalid-json", "{}", '{"tenant_id": "not-a-guid"}', "app"])
def test_refresh_rejects_bad_metadata_without_rewriting_config(tracked, tmp_path, binding):
    data = bound_data(tracked)
    path = tmp_path / "config.json"
    original = json.dumps(data)
    path.write_text(original, encoding="utf-8")
    if binding == "app":
        binding = json.dumps(data["usage_tracking"]["workload_principal"])
    with pytest.raises(ValueError):
        config.configure_refresh_identity(path, client_id=JOB_CLIENT, workload_principal_json=binding)
    assert path.read_text() == original


def test_refresh_bootstrap_uses_explicit_job_binding_override():
    source = (COMPONENT / "infra/bootstrap.sh").read_text()
    assert 'os.environ.get("AIFACTORY_WORKLOAD_PRINCIPAL")' in source
    assert "configure_refresh_identity" in source


def test_workload_binding_does_not_attribute_failed_auth_to_managed_identity(tracked):
    settings = Settings.model_validate(bound_data(tracked))
    tracked.module.record_auth_rejection(settings, "chat")
    value = payload(tracked.events[0])
    assert value["identity_validated"] is False
    assert APP_OBJECT not in json.dumps(value) and APP_CLIENT not in json.dumps(value)


def test_bundle_revalidates_binding_against_packaged_runtime_client_id(tracked, package_inputs):
    original, destination, _ = package_inputs
    data = original.model_dump(mode="json")
    bound = bound_data(tracked)
    data["azure"] = {**bound["azure"], "credential": "cli", "application_insights_name": None}
    data["usage_tracking"] = bound["usage_tracking"]
    settings = Settings.model_validate(data)
    with pytest.raises(ValidationError, match="workload identity client ID"):
        deploy.package(settings, JOB_CLIENT, destination)
    assert not destination.exists()


@pytest.mark.parametrize("enabled", [False, True])
@pytest.mark.parametrize("apply", [False, True])
def test_standard_deployment_persists_refresh_binding_opt_in(
    tracked, tmp_path, monkeypatch, capsys, enabled, apply,
):
    data = bound_data(tracked)
    data["usage_tracking"]["enabled"] = enabled
    data["voice"]["enabled"] = False
    settings = Settings.model_validate(data)
    (tmp_path / ".build").mkdir()
    (tmp_path / "infra").mkdir()
    bootstrap = (COMPONENT / "infra/bootstrap.sh").read_text(encoding="utf-8")
    (tmp_path / "infra/bootstrap.sh").write_text(bootstrap, encoding="utf-8")
    result = {"sha256": "a" * 64, "bytes": 42}
    service = MagicMock()
    service.__enter__.return_value = service
    blob = service.get_blob_client.return_value
    blob.get_blob_properties.return_value = SimpleNamespace(
        metadata={"sha256": result["sha256"]}, size=result["bytes"],
    )
    blob_factory = Mock(return_value=service)
    package = Mock(return_value=result)
    writes = []
    refresh_parameters = []
    reads = []

    def fake_az(*args):
        if args[:2] == ("resource", "show"):
            reads.append(args)
            return {"properties": {"vnetConfiguration": {"internal": True}}}
        if args[:2] == ("resource", "list"):
            return []
        assert args[:3] == ("deployment", "group", "create")
        name = args[args.index("--name") + 1]
        assert name in {"aifactory-agent-identity", "aifactory-agent-app", "aifactory-agent-refresh"}
        writes.append(name)
        if name == "aifactory-agent-refresh":
            parameter_file = args[args.index("--parameters") + 1]
            assert parameter_file.startswith("@")
            refresh_parameters.append(json.loads(Path(parameter_file[1:]).read_text())["parameters"])
        return {"properties": {
            "provisioningState": "Succeeded",
            "outputs": {"clientId": {"value": APP_CLIENT}},
        }}

    monkeypatch.setattr(deploy, "BASE", tmp_path)
    monkeypatch.setattr(deploy, "load_settings", lambda _: settings)
    monkeypatch.setattr(deploy, "az", fake_az)
    monkeypatch.setattr(deploy, "package", package)
    monkeypatch.setattr(deploy, "BlobServiceClient", blob_factory)
    monkeypatch.setattr(deploy, "credential", Mock(return_value=object()))
    monkeypatch.setattr(deploy.subprocess, "run", Mock(side_effect=AssertionError("No Azure commands")))
    monkeypatch.setattr("sys.argv", [
        "deploy.py", "--config", "unused.json", "--environment", "private-env",
        "--refresh-identity-name", "mi-distinct-refresh",
        *(["--apply"] if apply else []),
    ])
    for _ in range(2):
        deploy.main()
        output = json.loads(capsys.readouterr().out)
        plan = output["plan"] if apply else output
        assert plan["refresh_job"]["bind_workload_identity"] is enabled
        if apply:
            parameters = refresh_parameters[-1]
            assert parameters["bindWorkloadIdentity"] == {"value": enabled}
            assert parameters["identityName"] == {"value": "mi-distinct-refresh"}
            assert parameters["bootstrapCommand"] == {"value": bootstrap}
            assert APP_OBJECT not in json.dumps(parameters)
            assert APP_CLIENT not in json.dumps(parameters)
    assert len(reads) == 2
    if apply:
        assert writes == ["aifactory-agent-identity", "aifactory-agent-app", "aifactory-agent-refresh"] * 2
        assert refresh_parameters[0] == refresh_parameters[1]
        assert package.call_count == blob_factory.call_count == 2
        blob.upload_blob.assert_not_called()
    else:
        assert not writes
        package.assert_not_called()
        blob_factory.assert_not_called()


def test_refresh_template_binds_only_its_attached_arm_identity_when_opted_in():
    source = (COMPONENT / "infra/refresh.bicep").read_text(encoding="utf-8")
    assert "param bindWorkloadIdentity bool = false" in source
    job = source.split("resource job ", 1)[1]
    assert "userAssignedIdentities: { '${identity.id}': {} }" in job
    assert "{ name: 'AZURE_CLIENT_ID', value: identity.properties.clientId }" in job
    assert "env: concat([" in job
    binding = re.search(
        r"bindWorkloadIdentity \? \[\{\s*name: 'AIFACTORY_WORKLOAD_PRINCIPAL'\s*"
        r"value: string\(\{(.*?)\}\)\s*\}\] : \[\]\)",
        job, re.S,
    )
    assert binding, "The default-disabled JSON binding must be included in the job environment"
    assert dict(re.findall(r"(\w+): identity\.properties\.(\w+)", binding[1])) == {
        "tenant_id": "tenantId", "object_id": "principalId", "client_id": "clientId",
    }


def test_refresh_repeated_bootstrap_preserves_the_explicit_job_binding(tracked, tmp_path):
    path = tmp_path / "config.json"
    original = json.dumps(bound_data(tracked))
    binding = {"tenant_id": tracked.settings.tenant_id, "object_id": JOB_OBJECT, "client_id": JOB_CLIENT}
    for _ in range(2):
        path.write_text(original, encoding="utf-8")
        config.configure_refresh_identity(path, client_id=JOB_CLIENT, workload_principal_json=json.dumps(binding))
        settings = Settings.model_validate_json(path.read_text())
        assert settings.workload_identity().model_dump(mode="json") == binding
        assert settings.azure.managed_identity_client_id == JOB_CLIENT
        assert APP_OBJECT not in path.read_text()
