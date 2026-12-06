"""Metadata-only physical request accounting; Blob audit is not exporter acknowledgement.

An immutable start precedes each request. An end contains the canonical usage event
for reconciliation/replay; a start without an end is an unknown/pending request,
never evidence of zero usage. Logs are at-least-once/best effort, not exactly-once.

Opt in with usage_tracking.enabled, the operator-verified foundry_resource_id,
and azure.application_insights_connection_string. Deployment configuration may
instead supply application_insights_name for packaging to resolve; runtime
startup and request producers require the resolved connection string.
The deployment bundle copies the canonical stdlib producer. CLI-authenticated
source commands may load that same producer from the explicitly configured
knowledge repository root (template or copied consumer layout); managed runtime
never executes retrieval corpus as a missing dependency fallback.
Blob retention/access must cover the opted-in Entra IDs.
Optional workload_principal binds operator-verified tenant/object/client GUIDs
to the explicit managed-identity credential for background requests only. Human
request context always wins. Refresh jobs must supply their own binding through
AIFACTORY_WORKLOAD_PRINCIPAL JSON; without it bootstrap clears the app binding.
Reconcile audit/model-requests/* start/end pairs and alert on
aifactory.model.usage_tracking.failures. End records retain replayable events;
deduplicate by event_id (or correlation_id), never count start files as usage.
Exporter delivery is unconfirmed: there is no automatic Blob replay worker.
Server-hosted tools are unverified, so Responses tokens are reported but not
asserted text-only. Embeddings/native voice preserve allowlisted provider usage
but are not priced by the text-token contract. Continuous audio/transcription
outside native response lifecycles remains an explicit monitoring gap.
"""
from __future__ import annotations

import asyncio
import json
import logging
import math
import re
import time
from collections import deque
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timezone
from types import SimpleNamespace
from urllib.parse import urlsplit
from uuid import NAMESPACE_URL, uuid4, uuid5

from azure.storage.blob import ContainerClient

from .config import credential

LOGGER = logging.getLogger("aifactory_agent.usage")
LOGGER.setLevel(logging.INFO)
_CONTEXT = ContextVar("aifactory_model_request", default=None)


class UsageTelemetryError(RuntimeError):
    """A metadata audit/export failure with no provider or credential contents."""


@dataclass(frozen=True)
class RequestContext:
    principal: object
    scope_key: str
    conversation_id: str
    channel_conversation_id: str = ""


@contextmanager
def request_context(settings, principal, scope_key, conversation_id=None):
    parent = _CONTEXT.get()
    context = RequestContext(principal, scope_key, conversation_id or str(uuid4()),
                             parent.conversation_id if parent else "")
    token = _CONTEXT.set(context)
    try:
        yield context
    finally:
        _CONTEXT.reset(token)


def conversation_id():
    context = _CONTEXT.get()
    return context.conversation_id if context else None


class UsageAudit:
    def __init__(self, settings):
        self.agent_name = settings.agent_name
        self.container = ContainerClient(
            settings.azure.storage_endpoint, settings.azure.storage_container,
            credential=credential(settings), retry_total=0,
        )

    def write(self, phase, event):
        value = json.loads(event["properties"]["finops"])
        path = (f"audit/model-requests/{self.agent_name}/{value['conversation_id']}/"
                f"{value['correlation_id']}/{phase}.json")
        self.container.get_blob_client(path).upload_blob(
            json.dumps(event, sort_keys=True, allow_nan=False), overwrite=False,
        )

    def close(self):
        self.container.close()


def _export(event):
    LOGGER.info(event["name"], extra={"microsoft.custom_event.name": event["name"], **event["properties"]})


def _metadata(value):
    return value if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_.:/-]{1,256}", value) else ""


def _usage(response):
    usage = getattr(response, "usage", None)
    if hasattr(usage, "model_dump"):
        usage = usage.model_dump()
    return usage if isinstance(usage, dict) else None


def _provider_usage(usage):
    # Never retain arbitrary provider fields: these may contain content or error bodies.
    result = {}
    for key in ("input_tokens", "output_tokens", "total_tokens", "prompt_tokens"):
        if type((usage or {}).get(key)) is int and usage[key] >= 0:
            result[key] = usage[key]
    for key in ("input_tokens_details", "output_tokens_details"):
        details = (usage or {}).get(key)
        if isinstance(details, dict):
            result[key] = {name: details[name] for name in (
                "cached_tokens", "reasoning_tokens", "audio_tokens", "text_tokens", "image_tokens",
            ) if type(details.get(name)) is int and details[name] >= 0}
    return result


def _text_only(messages, reference, response=None):
    # A server-hosted agent may have paid built-in tools not present in the input.
    if reference is not None:
        return False
    if not isinstance(messages, list):
        return False
    for message in messages:
        if not isinstance(message, dict) or message.get("type", "message") != "message":
            return False
        content = message.get("content")
        if not isinstance(content, list) or any(
            not isinstance(item, dict) or item.get("type") not in {"input_text", "output_text"}
            for item in content
        ):
            return False
    for item in getattr(response, "output", []) if response else []:
        if getattr(item, "type", None) not in {"message", "reasoning"}:
            return False
    return True


def tracked_request(settings, invoke, *, messages=None, reference=None, attempt=1,
                    api_kind="responses", deployment=None):
    """Invoke exactly once. SDK retries must be disabled by the owning client."""
    if not settings.usage_tracking.enabled:
        return invoke(None)
    request = UsageRequest(settings, messages=messages, reference=reference, attempt=attempt,
                           api_kind=api_kind, deployment=deployment)
    try:
        response = invoke(request.request_id)
    except Exception as error:
        request.finish(error=error)
        raise
    request.finish(response=response)
    return response


class UsageRequest:
    def __init__(self, settings, *, messages=None, reference=None, attempt=1,
                 api_kind="responses", deployment=None, context=None, monitoring_gap="", client_request_id=""):
        settings.require_runtime_usage_sink()
        self.workload_principal = settings.workload_identity()
        from .usage_producer import UsageProducerError, load_usage_producer
        try:
            self.producer = load_usage_producer(settings).make_usage_event
        except UsageProducerError:
            raise UsageTelemetryError("The canonical usage producer is unavailable in the bundle or approved source root.") from None
        self.settings, self.messages, self.reference = settings, messages, reference
        self.attempt, self.api_kind = attempt, api_kind
        self.deployment = deployment or settings.azure.model_deployment
        self.context = context or _CONTEXT.get()
        self.request_id = str(uuid4())
        self.client_request_id = client_request_id or self.request_id
        self.parent = self.context.conversation_id if self.context else str(uuid4())
        self.event_id = str(uuid5(NAMESPACE_URL, f"aifactory:model-request:{self.request_id}:end"))
        self.monitoring_gap = monitoring_gap
        self.finished = False
        try:
            self.audit = UsageAudit(settings)
            self.audit.write("start", self.event("start"))
        except Exception:
            _failure("durable_start")
            _close_audit(getattr(self, "audit", None))
            raise UsageTelemetryError("The durable model-request start audit failed; no request was sent.") from None

    def event(self, phase, response=None, error=None, outcome=None):
        settings, context = self.settings, self.context
        principal = context.principal if context else None
        identity = ({
            "identity_validated": True, "entra_tenant_id": principal.tenant_id,
            "entra_object_id": principal.object_id, "requester_kind": "user",
            "validated_application_id": principal.client_id or "",
        } if principal is not None else {})
        if principal is None and self.workload_principal is not None:
            binding = self.workload_principal
            identity = {
                "identity_validated": True, "entra_tenant_id": str(binding.tenant_id),
                "entra_object_id": str(binding.object_id), "requester_kind": "serviceprincipal",
                "validated_application_id": str(binding.client_id),
            }
        usage = _usage(response)
        completed = response is not None and (
            self.api_kind == "embeddings" or getattr(response, "status", None) == "completed")
        supported = self.api_kind == "responses"
        host = settings.azure.project_endpoint
        if self.api_kind == "embeddings":
            host = settings.azure.openai_endpoint
        elif self.api_kind == "realtime":
            host = settings.voice.endpoint or host
        value = self.producer(
            correlation_id=self.request_id, backend_host=urlsplit(host).hostname,
            foundry_resource_id=settings.usage_tracking.foundry_resource_id, target_validated=True,
            deployment=self.deployment,
            model=_metadata(getattr(response, "model", None)) or "unknown",
            api_kind="responses", usage=usage, completed=completed and supported,
            text_only=supported and _text_only(self.messages, self.reference, response), **identity,
        )
        data = json.loads(value["properties"]["finops"])
        data.update(
            event_id=self.event_id, conversation_id=self.parent, phase=phase, attempt=self.attempt,
            client_request_id=self.client_request_id,
            channel_conversation_id=context.channel_conversation_id if context else "",
            api_kind=self.api_kind, agent_name=settings.agent_name,
            scope_key=context.scope_key if context else "",
            outcome=outcome or ("pending" if phase == "start" else "error" if error is not None
                     or getattr(response, "status", None) == "failed"
                     else "cancelled" if getattr(response, "status", None) == "cancelled"
                     else "success" if completed else "incomplete"),
            response_id=_metadata(getattr(response, "id", None)),
            provider_request_id=_metadata(getattr(response, "_request_id", None)
                                          or getattr(error, "request_id", None)),
            error_type=type(error).__name__ if error is not None else "",
            provider_usage=_provider_usage(usage),
            monitoring_gap=self.monitoring_gap or (
                "unsupported_meter_not_priced" if not supported else
                "server_agent_tools_unverified" if self.reference is not None else ""),
            export_delivery="unconfirmed",
        )
        value["properties"]["finops"] = json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False)
        return value

    def finish(self, response=None, error=None, outcome=None):
        if self.finished:
            return
        # Never replay a model request because metadata processing/export failed.
        self.finished = True
        try:
            event = self.event("end", response, error, outcome)
        except Exception:
            _failure("event_encoding")
            _close_audit(self.audit)
            raise UsageTelemetryError("Usage event encoding failed; the durable start remains pending.") from None
        _finish(self.audit, event)


def _failure(stage):
    LOGGER.error("model_usage_tracking_failed stage=%s", stage)
    from .telemetry import USAGE_TRACKING_FAILURES
    USAGE_TRACKING_FAILURES.add(1, {"stage": stage})


def _finish(audit, event):
    try:
        try:
            audit.write("end", event)
        except Exception:
            _failure("durable_end")
            raise UsageTelemetryError("The durable model-request end audit failed; the start remains pending.") from None
        try:
            _export(event)
        except Exception:
            _failure("export")
            raise UsageTelemetryError("The usage export failed; the durable end audit is available for reconciliation.") from None
    finally:
        _close_audit(audit)


def _close_audit(audit):
    close = getattr(audit, "close", None)
    if callable(close):
        try:
            close()
        except Exception:
            _failure("audit_close")
            raise UsageTelemetryError("The model-request audit transport could not be closed.") from None


def record_auth_rejection(settings, transport):
    if not settings.usage_tracking.enabled:
        return
    settings.require_runtime_usage_sink()
    identifier = str(uuid4())
    data = {
        "schema": "aifactory.model-request.rejected/v1", "event_id": identifier,
        "correlation_id": identifier, "conversation_id": identifier,
        "identity_validated": False, "outcome": "authentication_failed",
        "upstream_request_sent": False, "transport": transport,
        "observed_at": datetime.now(timezone.utc).isoformat(),
    }
    event = {"name": "aifactory.model-request.rejected",
             "properties": {"finops": json.dumps(data, sort_keys=True)}}
    try:
        audit = UsageAudit(settings)
    except Exception:
        _failure("rejection_audit")
        raise UsageTelemetryError("The authentication-rejection audit could not be opened.") from None
    _finish(audit, event)


def embedding_request(settings, client, texts):
    from openai import APIConnectionError, APIStatusError
    for attempt in range(3):
        try:
            return tracked_request(settings, lambda request_id: client.embeddings.create(
                model=settings.azure.embedding_deployment, input=texts,
                dimensions=settings.azure.embedding_dimensions, encoding_format="float",
                **({"extra_headers": {"x-ms-client-request-id": request_id}} if request_id else {}),
            ), api_kind="embeddings", deployment=settings.azure.embedding_deployment, attempt=attempt + 1)
        except (APIConnectionError, APIStatusError) as error:
            if not settings.usage_tracking.enabled or attempt == 2:
                raise
            if isinstance(error, APIStatusError):
                retry = error.response.headers.get("x-should-retry")
                if retry == "false" or (retry != "true" and error.status_code not in {408, 409, 429}
                                        and error.status_code < 500):
                    raise
            delay = 0.5 * (2 ** attempt)
            headers = getattr(getattr(error, "response", None), "headers", {})
            try:
                hint = (float(headers["retry-after-ms"]) / 1000 if "retry-after-ms" in headers
                        else float(headers.get("retry-after", delay)))
                if math.isfinite(hint) and 0 < hint <= 60:
                    delay = hint
            except (TypeError, ValueError):
                pass
            time.sleep(delay)


class UsageVoiceUpstream:
    """Observe explicit native requests without retaining audio, transcripts or tool arguments."""

    def __init__(self, upstream, settings, principal, scope_key, session_id):
        self.upstream, self.settings = upstream, settings
        self.context = RequestContext(principal, scope_key, session_id)
        self.pending = deque()
        self.responses = {}
        self.completed = set()
        self.closed = False
        self._close_lock = asyncio.Lock()
        LOGGER.warning("model_usage_coverage_gap native_continuous_audio_and_transcription_meters_unknown")

    async def send(self, event):
        request = None
        if event.get("type") == "response.create":
            request = await asyncio.to_thread(
                UsageRequest, self.settings, api_kind="realtime", deployment=self.settings.voice.model,
                context=self.context, monitoring_gap="native_audio_and_tool_meters_not_priced",
                client_request_id=_metadata(event.get("event_id")),
            )
            self.pending.append(request)
            event = {**event, "event_id": request.client_request_id}
        try:
            await self.upstream.send(event)
        except Exception as error:
            if request is not None:
                if request in self.pending:
                    self.pending.remove(request)
                await asyncio.to_thread(request.finish, error=error)
            raise

    def __aiter__(self):
        return self._events()

    async def _events(self):
        async for event in self.upstream:
            response = event.get("response") or {}
            identifier = _metadata(response.get("id")) if isinstance(response, dict) else ""
            if event.get("type") == "response.created" and identifier and (
                    identifier not in self.responses and identifier not in self.completed):
                request = self.pending.popleft() if self.pending else await asyncio.to_thread(
                    UsageRequest, self.settings, api_kind="realtime", deployment=self.settings.voice.model,
                    context=self.context, monitoring_gap="server_created_response_start_observed_after_send",
                )
                self.responses[identifier] = request
            elif event.get("type") == "response.done" and identifier and identifier not in self.completed:
                request = self.responses.pop(identifier, None)
                if request is None:
                    request = self.pending.popleft() if self.pending else await asyncio.to_thread(
                        UsageRequest, self.settings, api_kind="realtime", deployment=self.settings.voice.model,
                        context=self.context, monitoring_gap="server_response_start_not_observed",
                    )
                self.completed.add(identifier)
                await asyncio.to_thread(request.finish, response=SimpleNamespace(
                    id=identifier, status=response.get("status"), model=response.get("model"),
                    usage=response.get("usage"),
                ))
            elif event.get("type") == "error":
                error = event.get("error")
                client_id = _metadata(error.get("event_id")) if isinstance(error, dict) else ""
                request = next((item for item in self.pending if item.client_request_id == client_id), None)
                if request is not None:
                    self.pending.remove(request)
                    await asyncio.to_thread(request.finish, outcome="error")
            yield event

    async def close(self):
        async with self._close_lock:
            if self.closed:
                return
            failures = 0
            for request in [*self.pending, *self.responses.values()]:
                try:
                    await asyncio.to_thread(request.finish, outcome="unknown")
                except Exception:
                    failures += 1
            try:
                await self.upstream.close()
            except Exception:
                failures += 1
            self.pending.clear()
            self.responses.clear()
            self.closed = True
            if failures:
                _failure("voice_finalize")
                raise UsageTelemetryError(
                    f"Native voice finalization failed for {failures} operation(s); durable audits may remain pending."
                ) from None
