import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from aifactory_agent import telemetry
from aifactory_agent.__main__ import main
from aifactory_agent.services import AgentDependencies, AgentServices
from test_conversation import caller
from test_model_usage import CANONICAL, payload, tracked


SOURCE_LAYOUTS = [
    Path("environment_setup/aifactory/bicep/copy_to_local_settings/automation/coreteam/finops/ai_gateway_finops.py"),
    Path("aifactory/automation/coreteam/finops/ai_gateway_finops.py"),
]


@pytest.mark.parametrize("relative", SOURCE_LAYOUTS)
def test_source_ingest_uses_canonical_producer_before_packaging(tracked, tmp_path, monkeypatch, relative):
    source = tmp_path / relative
    source.parent.mkdir(parents=True)
    source.write_bytes(CANONICAL.read_bytes())
    settings = tracked.settings.model_copy(update={"knowledge": tracked.settings.knowledge.model_copy(update={
        "repository_root": tmp_path,
    })})
    monkeypatch.delitem(sys.modules, "aifactory_agent._finops_usage")
    response = SimpleNamespace(model="embedding-model", usage={"prompt_tokens": 2, "total_tokens": 2})
    client = SimpleNamespace(embeddings=SimpleNamespace(create=Mock(return_value=response)))
    assert tracked.module.embedding_request(settings, client, ["private source text"]) is response
    assert payload(tracked.events[0])["api_kind"] == "embeddings"
    assert "private source text" not in json.dumps(tracked.records)


def test_managed_runtime_does_not_execute_knowledge_corpus_as_helper(tracked, tmp_path, monkeypatch):
    source = tmp_path / SOURCE_LAYOUTS[0]
    source.parent.mkdir(parents=True)
    source.write_text("raise AssertionError('must not execute corpus')", encoding="utf-8")
    settings = tracked.settings.model_copy(update={
        "azure": tracked.settings.azure.model_copy(update={"credential": "managed_identity"}),
        "knowledge": tracked.settings.knowledge.model_copy(update={"repository_root": tmp_path}),
    })
    monkeypatch.delitem(sys.modules, "aifactory_agent._finops_usage")
    with pytest.raises(tracked.module.UsageTelemetryError, match="producer"):
        tracked.module.UsageRequest(settings)
    assert not tracked.records


@pytest.mark.parametrize("command", ["ingest", "ask", "serve"])
@pytest.mark.parametrize("fail", [False, True])
def test_model_cli_configures_and_flushes_even_when_operation_fails(tracked, tmp_path, monkeypatch, command, fail):
    path = tmp_path / "config.json"
    path.write_text(tracked.settings.model_dump_json(), encoding="utf-8")
    calls = []
    monkeypatch.setattr(telemetry, "configure", lambda settings: calls.append("configure"))
    monkeypatch.setattr(telemetry, "flush", lambda **kwargs: calls.append("flush"), raising=False)

    def operation(*args, **kwargs):
        assert calls == ["configure"]
        calls.append(command)
        if fail:
            raise RuntimeError("model invocation failed")
        return {"status": "ready", "answer": "test"}

    knowledge = Mock()
    knowledge.refresh.side_effect = operation
    conversation = Mock()
    conversation.answer.side_effect = operation
    services = AgentServices(tracked.settings, dependencies=AgentDependencies(
        knowledge_factory=Mock(return_value=knowledge), conversation_factory=Mock(return_value=conversation),
    ))
    if command == "serve":
        monkeypatch.setattr("uvicorn.run", operation)
        monkeypatch.setattr("aifactory_agent.web.create_app", lambda *args, **kwargs: object())
    argv = ["--config", str(path), command]
    if command == "ask":
        argv.extend(["--scope", "project001-dev", "--audience", "project", "--question", "test"])
    if fail:
        with pytest.raises(RuntimeError, match="model invocation failed"):
            main(argv, services=services, principal_provider=lambda settings: caller(settings))
    else:
        main(argv, services=services, principal_provider=lambda settings: caller(settings))
    assert calls == ["configure", command, "flush"]


def test_source_ingest_resolves_named_sink_before_constructing_knowledge(tracked, tmp_path, monkeypatch):
    settings = tracked.settings.model_copy(update={"azure": tracked.settings.azure.model_copy(update={
        "application_insights_connection_string": None, "application_insights_name": "approved-insights",
    })})
    path = tmp_path / "config.json"
    path.write_text(settings.model_dump_json(), encoding="utf-8")
    calls = []
    lookup = Mock(return_value={"properties": {"ConnectionString": "InstrumentationKey=resolved"}})
    monkeypatch.setattr("aifactory_agent.config._read_insights_resource", lookup, raising=False)
    monkeypatch.setattr(telemetry, "configure", lambda current: calls.append(
        ("configure", current.azure.application_insights_connection_string)))
    monkeypatch.setattr(telemetry, "flush", lambda **kwargs: calls.append(("flush", None)), raising=False)
    knowledge = Mock()
    knowledge.refresh.return_value = {"status": "ready"}

    def factory(current):
        assert current.azure.application_insights_connection_string == "InstrumentationKey=resolved"
        assert calls == [("configure", "InstrumentationKey=resolved")]
        return knowledge

    services = AgentServices(settings, dependencies=AgentDependencies(knowledge_factory=factory))
    assert main(["--config", str(path), "ingest"], services=services) == 0
    assert lookup.call_count == 1
    assert calls[-1] == ("flush", None)
    assert json.loads(path.read_text())["azure"]["application_insights_connection_string"] is None


def test_flush_drains_all_providers_and_surfaces_failure_without_bodies(monkeypatch):
    from opentelemetry import _logs, metrics, trace
    providers = [Mock(), Mock(), Mock()]
    providers[0].force_flush.side_effect = RuntimeError("secret exporter body")
    providers[1].force_flush.return_value = True
    providers[2].force_flush.return_value = False
    monkeypatch.setattr(_logs, "get_logger_provider", lambda: providers[0])
    monkeypatch.setattr(metrics, "get_meter_provider", lambda: providers[1])
    monkeypatch.setattr(trace, "get_tracer_provider", lambda: providers[2])
    with pytest.raises(RuntimeError, match="flush") as error:
        telemetry.flush(required=True)
    assert "secret" not in str(error.value)
    for provider in providers:
        provider.force_flush.assert_called_once()


def test_voice_close_finalizes_all_and_closes_upstream_before_raising(tracked):
    async def exercise():
        upstream = SimpleNamespace(close=AsyncMock(side_effect=RuntimeError("private socket body")))
        wrapper = tracked.module.UsageVoiceUpstream(upstream, tracked.settings, caller(tracked.settings),
                                                    "project001-dev", "voice-session")
        requests = [SimpleNamespace(finish=Mock(side_effect=RuntimeError("private audit body"))),
                    SimpleNamespace(finish=Mock()), SimpleNamespace(finish=Mock())]
        wrapper.pending.extend(requests[:2])
        wrapper.responses["r3"] = requests[2]
        with pytest.raises(tracked.module.UsageTelemetryError, match="finaliz") as error:
            await wrapper.close()
        assert "private" not in str(error.value)
        for request in requests:
            request.finish.assert_called_once_with(outcome="unknown")
        upstream.close.assert_awaited_once()
        assert wrapper.closed and not wrapper.pending and not wrapper.responses
        await wrapper.close()
        upstream.close.assert_awaited_once()

    asyncio.run(exercise())


def test_managed_refresh_requires_bundled_sink_without_cli_lookup(tracked, tmp_path, monkeypatch):
    settings = tracked.settings.model_copy(update={"azure": tracked.settings.azure.model_copy(update={
        "credential": "managed_identity", "application_insights_connection_string": None,
        "application_insights_name": "approved-insights",
    })})
    path = tmp_path / "config.json"
    path.write_text(settings.model_dump_json(), encoding="utf-8")
    reader = Mock(side_effect=AssertionError("Managed refresh must not launch Azure CLI discovery"))
    monkeypatch.setattr("aifactory_agent.config._read_insights_resource", reader)
    factory = Mock()
    services = AgentServices(settings, dependencies=AgentDependencies(knowledge_factory=factory))
    with pytest.raises(ValueError, match="resolved Application Insights connection string"):
        main(["--config", str(path), "ingest"], services=services)
    reader.assert_not_called()
    factory.assert_not_called()


def test_operator_insights_lookup_is_read_only_bounded_and_never_prints_secret(tracked, monkeypatch, capsys):
    import shutil
    import subprocess
    from aifactory_agent.config import resolve_application_insights
    settings = tracked.settings.model_copy(update={"azure": tracked.settings.azure.model_copy(update={
        "application_insights_connection_string": None, "application_insights_name": "approved-insights",
    })})
    monkeypatch.setattr(shutil, "which", lambda command: "az")
    run = Mock(return_value=SimpleNamespace(stdout=json.dumps({
        "properties": {"ConnectionString": "InstrumentationKey=never-print"},
    })))
    monkeypatch.setattr(subprocess, "run", run)
    resolved = resolve_application_insights(settings)
    args = run.call_args.args[0]
    assert args[:3] == ["az", "resource", "show"]
    assert args[args.index("--subscription") + 1] == str(next(iter(settings.scopes.values())).subscription_id)
    assert run.call_args.kwargs == {"check": True, "capture_output": True, "text": True, "timeout": 60}
    assert resolved.azure.application_insights_connection_string == "InstrumentationKey=never-print"
    assert "never-print" not in str(args) + capsys.readouterr().out
    assert settings.azure.application_insights_connection_string is None


@pytest.mark.parametrize("relative", SOURCE_LAYOUTS)
def test_bundle_source_selection_supports_both_operator_layouts(tmp_path, relative):
    from aifactory_agent.usage_producer import producer_source
    source = tmp_path / relative
    source.parent.mkdir(parents=True)
    source.write_bytes(CANONICAL.read_bytes())
    assert producer_source(tmp_path) == source
