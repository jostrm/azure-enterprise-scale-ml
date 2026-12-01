import asyncio
import importlib.util
import json
import logging
import sys
import tarfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest
from openai import APIConnectionError, RateLimitError
from pydantic import ValidationError

import deploy
from aifactory_agent import foundry
from aifactory_agent.config import Settings, load_settings
from test_conversation import FakeItem, caller, injected, response
from test_skill_packaging import package_inputs


ROOT = Path(__file__).resolve().parents[4]
COMPONENT = Path(__file__).resolve().parents[1]
CANONICAL = ROOT / "environment_setup/aifactory/bicep/copy_to_local_settings/automation/coreteam/finops/ai_gateway_finops.py"
TARGET = "/subscriptions/00000000-0000-0000-0000-000000000001/resourceGroups/shared-foundry/providers/Microsoft.CognitiveServices/accounts/foundry-account"
CLIENT = "22222222-2222-4222-8222-222222222222"


@pytest.fixture
def tracked(monkeypatch):
    from aifactory_agent import model_usage
    data = load_settings(COMPONENT / "config.example.json").model_dump(mode="json")
    data["azure"].update(foundry_account="foundry-account", foundry_project="project",
                         project_endpoint="https://foundry-account.services.ai.azure.com/api/projects/project",
                         openai_endpoint="https://foundry-account.openai.azure.com",
                         application_insights_connection_string="InstrumentationKey=secret")
    data["usage_tracking"] = {"enabled": True, "foundry_resource_id": TARGET}
    settings = Settings.model_validate(data)
    spec = importlib.util.spec_from_file_location("aifactory_agent._finops_usage", CANONICAL)
    producer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(producer)
    monkeypatch.setitem(sys.modules, spec.name, producer)
    records, events = [], []
    audit = Mock()
    audit.write.side_effect = lambda phase, event: records.append((phase, json.loads(json.dumps(event))))
    monkeypatch.setattr(model_usage, "UsageAudit", lambda settings: audit)
    export = model_usage._export
    monkeypatch.setattr(model_usage, "_export", lambda event: events.append(event))
    return SimpleNamespace(settings=settings, records=records, events=events, audit=audit, module=model_usage,
                           export=export)


def payload(event):
    return json.loads(event["properties"]["finops"])


def provider_response(**changes):
    result = response(**changes)
    result.model = "gpt-4.1-2025-04-14"
    result._request_id = "provider-request-1"
    result.usage = SimpleNamespace(
        input_tokens=10, output_tokens=3,
        model_dump=lambda: {"input_tokens": 10, "output_tokens": 3, "total_tokens": 13,
                            "input_tokens_details": {"cached_tokens": 6},
                            "output_tokens_details": {"reasoning_tokens": 1}},
    )
    return result


def test_each_tool_round_has_distinct_request_and_shared_validated_principal(tracked):
    client = SimpleNamespace(responses=SimpleNamespace(create=Mock(side_effect=[
        provider_response(calls=[FakeItem("knowledge_status")]), provider_response(),
    ])))
    harness = injected(tracked.settings)
    from contextlib import contextmanager

    @contextmanager
    def open_session(settings):
        yield foundry.FoundryModelSession(client, settings)

    harness.conversation.model_gateway = SimpleNamespace(open=open_session)
    principal = caller(tracked.settings, client_id=CLIENT)
    result = harness.conversation.answer("private question", "project", principal, "project001-dev")
    assert len(tracked.events) == 2
    values = [payload(event) for event in tracked.events]
    assert len({value["correlation_id"] for value in values}) == 2
    assert len({value["event_id"] for value in values}) == 2
    assert {value["conversation_id"] for value in values} == {result["correlation_id"]}
    assert {value["entra_object_id"] for value in values} == {principal.object_id}
    assert {value["validated_application_id"] for value in values} == {CLIENT}
    assert all(value["identity_validated"] and value["requester_kind"] == "user" for value in values)
    assert all(value["foundry_resource_id"] == TARGET.lower() for value in values)
    assert all(value["cached_input_tokens"] == 6 and value["usage_complete"] for value in values)
    assert all(value["model"] == "gpt-4.1-2025-04-14" for value in values)
    assert all(value["provider_request_id"] == "provider-request-1" for value in values)
    assert all(not value["text_only"] for value in values)  # Server agent tools are not verified locally.
    assert [phase for phase, _ in tracked.records] == ["start", "end", "start", "end"]
    serialized = json.dumps(tracked.records + tracked.events)
    assert "private question" not in serialized and "InstrumentationKey" not in serialized
    assert "An evidenced answer" not in serialized
    assert client.responses.create.call_args_list[0].kwargs["extra_headers"]["x-ms-client-request-id"] == values[0]["correlation_id"]


def test_every_retry_and_exception_records_unknown_usage_without_exception_body(tracked, monkeypatch):
    request = httpx.Request("POST", "https://example.com")
    throttle = RateLimitError("secret response", response=httpx.Response(429, request=request, headers={"retry-after": "1"}), body={"secret": "body"})
    client = SimpleNamespace(responses=SimpleNamespace(create=Mock(side_effect=[
        throttle, APIConnectionError(message="private transport details", request=request),
    ])))
    monkeypatch.setattr(foundry.time, "sleep", lambda delay: None)
    with tracked.module.request_context(tracked.settings, caller(tracked.settings, client_id=CLIENT), "project001-dev"):
        with pytest.raises(APIConnectionError):
            foundry.create_response(client, tracked.settings, [{"content": "secret prompt"}], {})
    assert len(tracked.events) == 2
    values = [payload(event) for event in tracked.events]
    assert [value["attempt"] for value in values] == [1, 2]
    assert all(value["outcome"] == "error" and value["input_tokens"] is None
               and value["usage_complete"] is False for value in values)
    assert values[0]["error_type"] == "RateLimitError"
    assert "secret" not in json.dumps(tracked.records + tracked.events)
    assert "private transport" not in json.dumps(tracked.records + tracked.events)


def test_audit_failure_blocks_request_and_export_failure_is_visible(tracked, monkeypatch):
    client = SimpleNamespace(responses=SimpleNamespace(create=Mock(return_value=provider_response())))
    tracked.audit.write.side_effect = RuntimeError("secret storage credentials")
    with pytest.raises(tracked.module.UsageTelemetryError, match="durable"):
        foundry.create_response(client, tracked.settings, [], {})
    client.responses.create.assert_not_called()
    tracked.audit.write.side_effect = lambda phase, event: tracked.records.append((phase, event))
    monkeypatch.setattr(tracked.module, "_export", Mock(side_effect=RuntimeError("secret exporter body")))
    with pytest.raises(tracked.module.UsageTelemetryError, match="export"):
        foundry.create_response(client, tracked.settings, [], {})
    assert [phase for phase, _ in tracked.records] == ["start", "end"]


def test_parallel_contexts_are_isolated_and_unbound_calls_are_unknown(tracked):
    barrier = Barrier(2)
    principals = [caller(tracked.settings, client_id=CLIENT),
                  caller(tracked.settings, object_id="33333333-3333-4333-8333-333333333333")]

    def work(principal):
        with tracked.module.request_context(tracked.settings, principal, "project001-dev"):
            barrier.wait(timeout=10)
            client = SimpleNamespace(responses=SimpleNamespace(create=lambda **kwargs: provider_response()))
            foundry.create_response(client, tracked.settings, [], {})

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(work, principals))
    assert {payload(event)["entra_object_id"] for event in tracked.events} == {p.object_id for p in principals}
    client = SimpleNamespace(responses=SimpleNamespace(create=lambda **kwargs: provider_response()))
    foundry.create_response(client, tracked.settings, [], {})
    assert payload(tracked.events[-1])["identity_validated"] is False
    assert payload(tracked.events[-1])["entra_object_id"] == ""


@pytest.mark.parametrize("usage,status", [(None, "completed"), (None, "incomplete")])
def test_partial_or_missing_usage_remains_unknown(tracked, usage, status):
    result = provider_response(status=status)
    result.usage = usage
    client = SimpleNamespace(responses=SimpleNamespace(create=lambda **kwargs: result))
    foundry.create_response(client, tracked.settings, [], {})
    value = payload(tracked.events[0])
    assert value["usage_complete"] is False and value["input_tokens"] is None
    assert value["outcome"] == ("success" if status == "completed" else "incomplete")


def test_disabled_mode_never_loads_producer_or_writes_audit(monkeypatch):
    from aifactory_agent import model_usage
    settings = load_settings(COMPONENT / "config.example.json")
    assert settings.usage_tracking.enabled is False
    monkeypatch.setattr(model_usage, "UsageAudit", Mock(side_effect=AssertionError("disabled")))
    client = SimpleNamespace(responses=SimpleNamespace(create=Mock(return_value=provider_response())))
    foundry.create_response(client, settings, [], {})
    assert "extra_headers" not in client.responses.create.call_args.kwargs


@pytest.mark.parametrize("change", ["target", "endpoint", "insights", "project"])
def test_enabled_requires_explicit_matching_target_and_insights(tracked, change):
    data = tracked.settings.model_dump(mode="json")
    if change == "target":
        data["usage_tracking"]["foundry_resource_id"] = TARGET.replace("foundry-account", "another-account")
    elif change == "endpoint":
        data["azure"]["project_endpoint"] = "https://another-account.services.ai.azure.com/api/projects/project"
    elif change == "project":
        data["azure"]["foundry_project"] = "different-project"
    else:
        data["azure"]["application_insights_connection_string"] = None
        data["azure"]["application_insights_name"] = None
    with pytest.raises(ValidationError):
        Settings.model_validate(data)


def test_bundle_contains_canonical_producer_without_checkout_runtime_resolution(package_inputs):
    settings, destination, _ = package_inputs
    deploy.package(settings, "11111111-1111-4111-8111-111111111111", destination)
    with tarfile.open(destination) as archive:
        bundled = archive.extractfile("aifactory_agent/_finops_usage.py").read()
    assert bundled == CANONICAL.read_bytes()
    source = (COMPONENT / "aifactory_agent/model_usage.py").read_text()
    assert "sys.path" not in source and ".parents[" not in source


def test_usage_logger_is_unsampled_with_resilient_storage(tracked, monkeypatch):
    from aifactory_agent import telemetry
    configured = Mock()
    monkeypatch.setattr("azure.monitor.opentelemetry.configure_azure_monitor", configured)
    telemetry.configure(tracked.settings)
    options = configured.call_args.kwargs
    assert options["disable_offline_storage"] is False
    assert options["enable_trace_based_sampling_for_logs"] is False
    assert all(not item["enabled"] for item in options["instrumentation_options"].values())
    assert logging.getLogger("aifactory_agent.usage").level == logging.INFO


def test_embeddings_are_audited_per_physical_retry_with_user_context(tracked, monkeypatch):
    from aifactory_agent.knowledge import Knowledge
    knowledge = object.__new__(Knowledge)
    knowledge.settings = tracked.settings
    request = httpx.Request("POST", "https://example.com")
    result = SimpleNamespace(
        data=[SimpleNamespace(index=0, embedding=[0.1] * tracked.settings.azure.embedding_dimensions)],
        usage=SimpleNamespace(model_dump=lambda: {"prompt_tokens": 2, "total_tokens": 2}),
        model="text-embedding-3-large", _request_id="embedding-request",
    )
    knowledge.embedding_client = SimpleNamespace(embeddings=SimpleNamespace(create=Mock(side_effect=[
        APIConnectionError(request=request), result,
    ])))
    monkeypatch.setattr("time.sleep", lambda delay: None)
    with tracked.module.request_context(tracked.settings, caller(tracked.settings, client_id=CLIENT), "project001-dev"):
        assert len(knowledge._embeddings(["private text"])[0]) == tracked.settings.azure.embedding_dimensions
    assert len(tracked.events) == 2
    values = [payload(event) for event in tracked.events]
    assert all(value["api_kind"] == "embeddings" and value["text_only"] is False for value in values)
    assert values[1]["provider_usage"] == {"prompt_tokens": 2, "total_tokens": 2}
    assert values[1]["validated_application_id"] == CLIENT
    assert values[1]["backend_host"] == "foundry-account.openai.azure.com"
    assert values[1]["usage_complete"] is False  # The canonical pricing contract does not price embeddings.
    assert "private text" not in json.dumps(tracked.records)


def test_voice_tracks_every_create_done_and_abandoned_request_without_audio(tracked):
    from aifactory_agent.model_usage import UsageVoiceUpstream
    events = [
        {"type": "response.created", "response": {"id": "r1"}},
        {"type": "response.done", "response": {"id": "r1", "status": "completed", "model": "voice-model",
                                               "usage": {"input_tokens": 10, "output_tokens": 20, "total_tokens": 30}}},
    ]

    class Upstream:
        async def send(self, event):
            pass

        async def close(self):
            pass

        def __aiter__(self):
            async def stream():
                for event in events:
                    yield event
            return stream()

    async def exercise():
        upstream = UsageVoiceUpstream(Upstream(), tracked.settings, caller(tracked.settings, client_id=CLIENT),
                                     "project001-dev", "voice-conversation")
        await upstream.send({"type": "response.create", "response": {"instructions": "private instructions"}})
        assert [event async for event in upstream] == events
        await upstream.send({"type": "response.create"})
        await upstream.close()

    asyncio.run(exercise())
    assert len(tracked.events) == 2
    values = [payload(event) for event in tracked.events]
    assert values[0]["api_kind"] == "realtime" and values[0]["provider_usage"]["input_tokens"] == 10
    assert values[0]["response_id"] == "r1" and values[0]["text_only"] is False
    assert values[1]["outcome"] == "unknown" and values[1]["usage_complete"] is False
    assert {value["conversation_id"] for value in values} == {"voice-conversation"}
    assert {value["validated_application_id"] for value in values} == {CLIENT}
    assert "private instructions" not in json.dumps(tracked.records)


def test_end_audit_failure_cannot_turn_into_success_or_zero_usage(tracked):
    tracked.audit.write.side_effect = [None, RuntimeError("private blob error")]
    client = SimpleNamespace(responses=SimpleNamespace(create=lambda **kwargs: provider_response()))
    with pytest.raises(tracked.module.UsageTelemetryError, match="pending"):
        foundry.create_response(client, tracked.settings, [], {})
    assert tracked.events == []


def test_actual_blob_audit_is_append_only_and_contains_no_connection_string(tracked, monkeypatch):
    from aifactory_agent import model_usage
    # Reload restores the real storage adapter, then inject only its cloud boundaries.
    module = importlib.reload(model_usage)
    blob = Mock()
    container = Mock()
    container.get_blob_client.return_value = blob
    monkeypatch.setattr(module, "ContainerClient", Mock(return_value=container))
    monkeypatch.setattr(module, "credential", lambda settings: object())
    monkeypatch.setattr(module, "_export", lambda event: None)
    client = SimpleNamespace(responses=SimpleNamespace(create=lambda **kwargs: provider_response()))
    foundry.create_response(client, tracked.settings, [], {})
    paths = [call.args[0] for call in container.get_blob_client.call_args_list]
    assert paths[0].endswith("/start.json") and paths[1].endswith("/end.json")
    assert paths[0].rsplit("/", 1)[0] == paths[1].rsplit("/", 1)[0]
    assert all(call.kwargs == {"overwrite": False} for call in blob.upload_blob.call_args_list)
    assert "InstrumentationKey" not in str(blob.upload_blob.call_args_list)


def test_auth_rejections_have_no_identity_and_are_not_model_usage_events(tracked):
    with tracked.module.request_context(tracked.settings, caller(tracked.settings, client_id=CLIENT), "project001-dev"):
        tracked.module.record_auth_rejection(tracked.settings, "chat")
    assert len(tracked.events) == 1
    event = tracked.events[0]
    assert event["name"] == "aifactory.model-request.rejected"
    value = payload(event)
    assert value["identity_validated"] is False
    assert "entra_object_id" not in value and "validated_application_id" not in value
    assert value["outcome"] == "authentication_failed" and value["upstream_request_sent"] is False


def test_request_with_images_or_builtin_tool_output_is_never_text_only(tracked):
    module = tracked.module
    assert module._text_only([{"type": "message", "content": [{"type": "input_image", "image_url": "private"}]}], None) is False
    result = provider_response()
    result.output = [SimpleNamespace(type="web_search_call")]
    assert module._text_only([{"type": "message", "content": [{"type": "input_text", "text": "private"}]}], None, result) is False
    result.usage.model_dump = lambda: {
        "input_tokens": 10, "output_tokens": 3, "total_tokens": 13,
        "input_tokens_details": {"audio_tokens": 5},
    }
    client = SimpleNamespace(responses=SimpleNamespace(create=lambda **kwargs: result))
    foundry.create_response(client, tracked.settings, [], {})
    assert payload(tracked.events[-1])["text_only"] is False


def test_native_voice_done_failure_does_not_report_success(tracked):
    request = tracked.module.UsageRequest(tracked.settings, api_kind="realtime")
    request.finish(response=SimpleNamespace(id="failed", status="failed", model="voice-model", usage=None))
    assert payload(tracked.events[-1])["outcome"] == "error"


def test_native_error_and_missing_created_have_terminal_events_without_duplicates(tracked):
    class Upstream:
        def __init__(self):
            self.events = []

        async def send(self, event):
            self.events.extend([
                {"type": "error", "error": {"event_id": event["event_id"], "message": "secret message"}},
            ])

        async def close(self):
            pass

        def __aiter__(self):
            async def stream():
                for event in self.events:
                    yield event
                self.events.clear()
            return stream()

    async def exercise():
        raw = Upstream()
        upstream = tracked.module.UsageVoiceUpstream(raw, tracked.settings, caller(tracked.settings),
                                                     "project001-dev", "voice-session")
        await upstream.send({"type": "response.create", "event_id": "client-request-1"})
        assert [event async for event in upstream]
        assert len(tracked.events) == 1
        assert payload(tracked.events[0])["outcome"] == "error"
        assert payload(tracked.events[0])["client_request_id"] == "client-request-1"
        raw.events.extend([{"type": "response.done", "response": {"id": "unsolicited", "status": "completed"}}] * 2)
        assert len([event async for event in upstream]) == 2
        await upstream.close()

    asyncio.run(exercise())
    assert len(tracked.events) == 2
    assert payload(tracked.events[1])["monitoring_gap"] == "server_response_start_not_observed"
    assert "secret message" not in json.dumps(tracked.records)


def test_usage_event_exports_as_unsampled_custom_event(tracked):
    from azure.monitor.opentelemetry.exporter.export.logs._exporter import _convert_log_to_envelope
    from opentelemetry.sdk._logs import LoggerProvider, LoggingHandler
    from opentelemetry.sdk._logs.export import InMemoryLogExporter, SimpleLogRecordProcessor
    exporter = InMemoryLogExporter()
    provider = LoggerProvider()
    provider.add_log_record_processor(SimpleLogRecordProcessor(exporter))
    handler = LoggingHandler(logger_provider=provider)
    tracked.module.LOGGER.addHandler(handler)
    try:
        request = tracked.module.UsageRequest(tracked.settings)
        tracked.export(request.event("end", provider_response()))
    finally:
        tracked.module.LOGGER.removeHandler(handler)
    [record] = exporter.get_finished_logs()
    envelope = _convert_log_to_envelope(record)
    assert envelope.data.base_type == "EventData"
    assert envelope.data.base_data.name == "aifactory.ai-gateway.usage"
    assert envelope.sample_rate in (None, 100, 100.0)
    assert json.loads(envelope.data.base_data.properties["finops"])["usage_complete"] is True
    provider.shutdown()


def test_voice_answer_callback_preserves_validated_identity_in_thread(tracked):
    from aifactory_agent.voice_routes import _answerer
    principal = caller(tracked.settings, client_id=CLIENT)
    client = SimpleNamespace(responses=SimpleNamespace(create=lambda **kwargs: provider_response()))

    def answer(question, audience, identity, scope):
        assert identity is principal
        foundry.create_response(client, tracked.settings, [], {})
        return {"answer": "private spoken answer"}

    services = SimpleNamespace(
        settings=tracked.settings, knowledge=lambda: None,
        conversation=lambda knowledge: SimpleNamespace(answer=answer),
    )
    app = SimpleNamespace(state=SimpleNamespace(settings=tracked.settings, services=services))
    asyncio.run(_answerer(app, principal, "project001-dev", "project",
                         conversation_id="voice-session")("private spoken question"))
    value = payload(tracked.events[0])
    assert value["entra_object_id"] == principal.object_id and value["validated_application_id"] == CLIENT
    assert value["conversation_id"] == "voice-session"
    assert "private spoken" not in json.dumps(tracked.records)


def test_http_auth_failure_records_unknown_attempt_without_decoding_token(tracked):
    from fastapi.testclient import TestClient
    from test_voice_routes import build, Conversation, FakeGateway
    auth = tracked.settings.auth.model_copy(update={"client_id": CLIENT, "audience": "api://" + CLIENT})
    settings = tracked.settings.model_copy(update={"auth": auth})
    app = build(settings, Conversation(), FakeGateway())
    with TestClient(app) as client:
        result = client.post("/api/chat", headers={"Authorization": "Bearer forged-secret-token"}, json={
            "question": "private question", "scope_key": "project001-dev", "audience": "project",
        })
    assert result.status_code == 401
    assert len(tracked.events) == 1 and payload(tracked.events[0])["identity_validated"] is False
    assert "forged-secret-token" not in json.dumps(tracked.records)


def test_usage_encoding_failure_closes_audit_and_preserves_pending_start(tracked):
    result = provider_response()
    result.usage.model_dump = Mock(side_effect=RuntimeError("private provider body"))
    client = SimpleNamespace(responses=SimpleNamespace(create=lambda **kwargs: result))
    with pytest.raises(tracked.module.UsageTelemetryError, match="pending") as error:
        foundry.create_response(client, tracked.settings, [], {})
    assert "private provider" not in str(error.value)
    assert [phase for phase, _ in tracked.records] == ["start"]
    tracked.audit.close.assert_called_once()


def test_enabled_usage_accepts_unresolved_named_sink_for_packaging(tracked):
    data = tracked.settings.model_dump(mode="json")
    data["azure"]["application_insights_connection_string"] = None
    data["azure"]["application_insights_name"] = "approved-insights"
    settings = Settings.model_validate(data)
    assert settings.usage_tracking.enabled is True
    assert settings.azure.application_insights_name == "approved-insights"


@pytest.mark.parametrize("connection", [None, "", "   "])
def test_runtime_configure_refuses_unresolved_usage_sink(tracked, monkeypatch, connection):
    from aifactory_agent import telemetry
    settings = tracked.settings.model_copy(update={"azure": tracked.settings.azure.model_copy(update={
        "application_insights_connection_string": connection, "application_insights_name": "approved-insights",
    })})
    configure = Mock()
    monkeypatch.setattr("azure.monitor.opentelemetry.configure_azure_monitor", configure)
    with pytest.raises(ValueError, match="resolved Application Insights connection string"):
        telemetry.configure(settings)
    configure.assert_not_called()


def test_physical_request_refuses_unresolved_sink_even_without_startup_configure(tracked):
    settings = tracked.settings.model_copy(update={"azure": tracked.settings.azure.model_copy(update={
        "application_insights_connection_string": None, "application_insights_name": "approved-insights",
    })})
    client = SimpleNamespace(responses=SimpleNamespace(create=Mock(return_value=provider_response())))
    with pytest.raises(ValueError, match="resolved Application Insights connection string"):
        foundry.create_response(client, settings, [], {})
    client.responses.create.assert_not_called()
    tracked.audit.write.assert_not_called()
    assert tracked.events == []


@pytest.mark.parametrize("connection", ["InstrumentationKey=resolved-test-key", None, "", "   "])
def test_packaging_resolves_named_sink_before_runtime_validation(package_inputs, tracked, monkeypatch, connection):
    base, destination, _ = package_inputs
    data = base.model_dump(mode="json")
    data["azure"].update(tracked.settings.azure.model_dump(mode="json"))
    data["azure"].update(application_insights_name="approved-insights", application_insights_connection_string=None)
    data["usage_tracking"] = tracked.settings.usage_tracking.model_dump(mode="json")
    settings = Settings.model_validate(data)
    lookup = Mock(return_value={"properties": {"ConnectionString": connection}})
    monkeypatch.setattr(deploy, "az", lookup)
    if not connection or not connection.strip():
        with pytest.raises(ValueError, match="resolved Application Insights connection string"):
            deploy.package(settings, CLIENT, destination)
        assert not destination.exists()
        return
    deploy.package(settings, CLIENT, destination)
    with tarfile.open(destination) as archive:
        cloud = Settings.model_validate(json.load(archive.extractfile("config.json")))
    assert cloud.azure.application_insights_connection_string == connection
    assert cloud.usage_tracking.enabled is True
    assert lookup.call_count == 1
    assert lookup.call_args.args[lookup.call_args.args.index("--name") + 1] == "approved-insights"
    from aifactory_agent import telemetry
    configure = Mock()
    monkeypatch.setattr("azure.monitor.opentelemetry.configure_azure_monitor", configure)
    telemetry.configure(cloud)
    assert configure.call_args.kwargs["connection_string"] == connection
