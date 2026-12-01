from opentelemetry import metrics

METER = metrics.get_meter("aifactory_agent")
RETRIEVAL_REQUESTS = METER.create_counter("aifactory.retrieval.requests")
RETRIEVAL_FAILURES = METER.create_counter("aifactory.retrieval.failures")
ANSWER_LATENCY = METER.create_histogram("aifactory.answer.duration", unit="s")
MODEL_TOKENS = METER.create_counter("aifactory.model.tokens")
TOOL_CALLS = METER.create_counter("aifactory.tool.calls")
TOOL_FAILURES = METER.create_counter("aifactory.tool.failures")
MODEL_FAILURES = METER.create_counter("aifactory.model.failures")
USAGE_TRACKING_FAILURES = METER.create_counter("aifactory.model.usage_tracking.failures")
VOICE_SESSIONS = METER.create_counter("aifactory.voice.sessions")
VOICE_SESSION_SECONDS = METER.create_histogram("aifactory.voice.session.duration", unit="s")
VOICE_TURNS = METER.create_counter("aifactory.voice.turns")
VOICE_FAILURES = METER.create_counter("aifactory.voice.failures")
VOICE_FIRST_AUDIO = METER.create_histogram("aifactory.voice.first_audio.duration", unit="s")
VOICE_GROUNDING = METER.create_histogram("aifactory.voice.grounding.duration", unit="s")


def configure(settings):
    settings.require_runtime_usage_sink()
    connection = settings.azure.application_insights_connection_string
    if connection:
        from azure.monitor.opentelemetry import configure_azure_monitor
        configure_azure_monitor(
            connection_string=connection, logger_name="aifactory_agent",
            disable_offline_storage=not settings.usage_tracking.enabled,
            **({"storage_directory": str(settings.usage_tracking.offline_storage_directory)}
               if settings.usage_tracking.enabled else {}),
            # aifactory.chat custom events are counted 1:1 by My Project "Usage & outcomes": never sample logs.
            enable_trace_based_sampling_for_logs=False,
            instrumentation_options={
                "azure_sdk": {"enabled": False}, "httpx": {"enabled": False},
                "requests": {"enabled": False}, "urllib": {"enabled": False},
                "urllib3": {"enabled": False},
            },
        )


def flush(*, required=False, timeout_millis=10000):
    from opentelemetry import _logs, trace
    providers = (_logs.get_logger_provider(), metrics.get_meter_provider(), trace.get_tracer_provider())
    failures = 0
    for index, provider in enumerate(providers):
        drain = getattr(provider, "force_flush", None)
        if not callable(drain):
            failures += int(required and index == 0)
            continue
        try:
            if drain(timeout_millis=timeout_millis) is False:
                failures += 1
        except Exception:
            failures += 1
    if failures:
        import logging
        logging.getLogger("aifactory_agent.usage").error("model_usage_tracking_failed stage=flush")
        USAGE_TRACKING_FAILURES.add(1, {"stage": "flush"})
        raise RuntimeError("Telemetry flush failed; durable usage audits remain available for reconciliation.") from None
