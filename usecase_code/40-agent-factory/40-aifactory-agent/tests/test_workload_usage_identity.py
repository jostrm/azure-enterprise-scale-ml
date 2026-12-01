import json
from types import SimpleNamespace
from unittest.mock import Mock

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
