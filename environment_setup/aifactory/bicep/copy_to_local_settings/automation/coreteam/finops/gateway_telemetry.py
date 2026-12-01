"""Scoped APIM Entra identity and unsampled, metadata-only native gateway logs.

Run ``python gateway_telemetry.py plan --config gateway.json`` before ``apply``.
The config contains only gatewayResourceId, workspaceResourceId, apiIds, tenantId,
audiences, and optionally monitorSettingName (default aifactory-gateway-finops).
Both resources must already exist in the current Azure CLI subscription/tenant.
No login, account switch, resource hosting or RBAC creation is performed.
The exact APIM child loggers/azuremonitor is created only when absent, with
loggerType azureMonitor and no credentials, resource target or buffering override.
Compatible existing native loggers are reused without updating their settings;
Application Insights/Event Hub loggers and credential-bearing loggers are rejected.
API diagnostics use 2025-09-01-preview to enable LLM metadata logs, never request
or response message collection. Other APIM resources retain API 2024-05-01.
Only exact legacy metadata-only diagnostics with an already-owned identity policy
can be upgraded to LLM metadata collection, using the diagnostic's current ETag.

Re-run after API policy publication; this is a post-provisioning overlay, not a
replacement for the API publisher's policies. Apply re-reads current state, uses
JSON policy responses with ETags, and normalizes the extra expression-entity layer
only for returned format=xml documents. Rawxml inputs and non-expression values
are not entity-decoded. It is not a transaction:
on a failed write, stop, inspect the reported scope, and re-plan; do not roll
back unrelated or concurrent changes. No credentials or policy bodies are saved.
After a write, stale readback is re-observed at most three times, three seconds
apart. PUTs are never retried; read permission and transport failures stop at once.

Identity TraceRecords use source/message aifactory.ai-gateway.identity and
metadata finopsIdentity (JSON, schema aifactory.ai-gateway.identity/v1).
Outbound and on-error policies return x-aifactory-request-id from the gateway's
context.RequestId for caller/native-log joins. Backend apim-request-id is retained.
Existing owned identity policies can add these response headers without replacing
their validation/claims/trace nodes; conflicting response header policies fail closed.
Rejected JWTs have no identity trace. Native request logs remain authoritative
for failed requests; native LLM token counts are used only when available.
100% sampling is operational collection, not durable/exactly-once delivery.
Direct Foundry calls and policies at other scopes are outside this runner.

REST schema: https://learn.microsoft.com/rest/api/apimanagement/api-diagnostic/create-or-update
Logger: https://learn.microsoft.com/rest/api/apimanagement/logger/create-or-update
Trace: https://learn.microsoft.com/azure/api-management/trace-policy
"""
from __future__ import annotations

import argparse
from copy import deepcopy
import html
import importlib.util
import json
from pathlib import Path
import re
import subprocess
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener
import uuid
import xml.etree.ElementTree as ET


APIM_API = "2024-05-01"
DIAGNOSTIC_API = "2025-09-01-preview"
MONITOR_API = "2021-05-01-preview"
WORKSPACE_API = "2023-09-01"
SOURCE = "aifactory.ai-gateway.identity"
SCHEMA = SOURCE + "/v1"
TOKEN_VARIABLE = "aifactory-finops-principal"
POLICY_IDS = ("aifactory-finops-validate-v1", "aifactory-finops-claims-v1", "aifactory-finops-trace-v1")
CORRELATION_HEADER = "x-aifactory-request-id"
CORRELATION_POLICY_IDS = ("aifactory-finops-correlation-outbound-v1", "aifactory-finops-correlation-error-v1")
SECRET_PARAMETERS = ("subscription-key", "api-key", "code", "token", "authorization")
DEFAULT_POLICY = "<policies><inbound><base /></inbound><backend><base /></backend><outbound><base /></outbound><on-error><base /></on-error></policies>"
RESOURCE = re.compile(
    r"/subscriptions/([0-9a-fA-F-]{36})/resourceGroups/([A-Za-z0-9_.()-]{1,90})/"
    r"providers/(Microsoft\.ApiManagement/service|Microsoft\.OperationalInsights/workspaces)/([A-Za-z0-9_-]{1,80})",
    re.I,
)


class GatewayError(Exception):
    """A sanitized, fail-closed configuration, ownership or ARM failure."""


def _guid(value, label):
    try:
        parsed = str(uuid.UUID(value))
    except (ValueError, TypeError, AttributeError):
        raise GatewayError(f"{label} must be an explicit UUID.") from None
    if parsed != value.lower():
        raise GatewayError(f"{label} must use canonical UUID syntax.")
    return parsed


def validate_config(value):
    """Return a validated copy; reject implicit scope and credential fields."""
    required = {"gatewayResourceId", "workspaceResourceId", "apiIds", "tenantId", "audiences"}
    if not isinstance(value, dict) or set(value) - required - {"monitorSettingName"} or not required <= set(value):
        raise GatewayError("Config requires exact resource IDs, apiIds, tenantId and audiences; unknown fields are forbidden.")
    result = deepcopy(value)
    subscription = None
    for key, kind in (("gatewayResourceId", "Microsoft.ApiManagement/service"),
                      ("workspaceResourceId", "Microsoft.OperationalInsights/workspaces")):
        resource = result[key]
        match = RESOURCE.fullmatch(resource) if isinstance(resource, str) else None
        if not match or match[3].lower() != kind.lower():
            raise GatewayError(f"{key} must name one existing {kind} resource.")
        current = _guid(match[1], "subscription ID")
        if subscription and subscription != current:
            raise GatewayError("Gateway and workspace must be in the same explicitly selected subscription.")
        subscription = current
    result["tenantId"] = _guid(result["tenantId"], "tenantId")
    apis = result["apiIds"]
    if (not isinstance(apis, list) or not apis or len(apis) > 100 or
            any(not isinstance(api, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,70}(?:;rev=[1-9][0-9]{0,5})?", api) for api in apis) or
            len({api.lower() for api in apis}) != len(apis)):
        raise GatewayError("apiIds must be distinct exact API identifiers, never wildcards or paths.")
    audiences = result["audiences"]
    if (not isinstance(audiences, list) or not audiences or len(audiences) > 20 or
            any(not isinstance(aud, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9:/._-]{0,499}", aud) for aud in audiences) or
            len(set(audiences)) != len(audiences)):
        raise GatewayError("audiences must be distinct literal application IDs/URIs, without expressions, queries or secrets.")
    name = result.setdefault("monitorSettingName", "aifactory-gateway-finops")
    if not isinstance(name, str) or not re.fullmatch(r"aifactory-[A-Za-z0-9_-]{1,60}", name):
        raise GatewayError("monitorSettingName must be an explicitly owned aifactory-* name.")
    return result


def _identity_policies(config):
    validate = ET.Element("validate-azure-ad-token", {
        "id": POLICY_IDS[0], "tenant-id": config["tenantId"], "header-name": "Authorization",
        "failed-validation-httpcode": "401", "failed-validation-error-message": "A valid Microsoft Entra identity is required.",
        "output-token-variable-name": TOKEN_VARIABLE,
    })
    audiences = ET.SubElement(validate, "audiences")
    for audience in config["audiences"]:
        ET.SubElement(audiences, "audience").text = audience
    # Claims are read only from the successfully validated Jwt, never AsJwt().
    claims = f'''var jwt = (Jwt)context.Variables["{TOKEN_VARIABLE}"];
var oid = jwt.Claims.GetValueOrDefault("oid", "");
var tid = jwt.Claims.GetValueOrDefault("tid", "");
var appid = jwt.Claims.GetValueOrDefault("appid", "");
var azp = jwt.Claims.GetValueOrDefault("azp", "");
var client = String.IsNullOrEmpty(azp) ? appid : azp;
var scp = jwt.Claims.GetValueOrDefault("scp", "");
var idtyp = jwt.Claims.GetValueOrDefault("idtyp", "");
var roles = jwt.Claims.GetValueOrDefault("roles", "");
var delegated = !String.IsNullOrEmpty(scp) && idtyp != "app";
var application = String.IsNullOrEmpty(scp) && (idtyp == "app" || !String.IsNullOrEmpty(roles));'''
    choose = ET.Element("choose", {"id": POLICY_IDS[1]})
    condition = ('@{\n' + claims + '\nreturn String.IsNullOrEmpty(oid) || tid != "' + config["tenantId"] +
                 '" || String.IsNullOrEmpty(client) || (!delegated && !application);\n}')
    when = ET.SubElement(choose, "when", {"condition": condition})
    response = ET.SubElement(when, "return-response")
    ET.SubElement(response, "set-status", {"code": "401", "reason": "Validated caller identity claims required"})
    trace = ET.Element("trace", {"id": POLICY_IDS[2], "source": SOURCE, "severity": "information"})
    ET.SubElement(trace, "message").text = SOURCE
    # APIM treats full ARM literals in XML attributes as policy resource references.
    gateway_parts = ["/" + part for part in config["gatewayResourceId"].split("/")[1:]]
    gateway_expression = "String.Concat(" + ", ".join(json.dumps(part) for part in gateway_parts) + ")"
    metadata = '''@{
''' + claims + '''
var identity = new Newtonsoft.Json.Linq.JObject();
identity["schema"] = "''' + SCHEMA + '''";
identity["correlation_id"] = context.RequestId.ToString();
identity["gateway_resource_id"] = ''' + gateway_expression + ''';
identity["api_id"] = context.Api.Id;
identity["entra_tenant_id"] = tid;
identity["entra_object_id"] = oid;
identity["validated_application_id"] = client;
identity["requester_kind"] = delegated ? "user" : "serviceprincipal";
identity["identity_validated"] = true;
return identity.ToString(Newtonsoft.Json.Formatting.None);
}'''
    ET.SubElement(trace, "metadata", {"name": "finopsIdentity", "value": metadata})
    return [validate, choose, trace]


def _element_signature(element):
    return (element.tag, sorted(element.attrib.items()), (element.text or "").strip(),
            [_element_signature(child) for child in element])


def _correlation_policies():
    policies = {}
    for section, policy_id in zip(("outbound", "on-error"), CORRELATION_POLICY_IDS):
        header = ET.Element("set-header", {"id": policy_id, "name": CORRELATION_HEADER, "exists-action": "override"})
        ET.SubElement(header, "value").text = "@(context.RequestId.ToString())"
        policies[section] = header
    return policies


def parse_policy(policy_xml, policy_format="rawxml"):
    """Parse inline policy XML; decode only the xml response's extra expression layer."""
    if policy_format not in ("xml", "rawxml"):
        raise GatewayError("Only inline xml and rawxml policy formats are supported.")
    if not isinstance(policy_xml, str) or re.search(r"<!\s*(DOCTYPE|ENTITY)", policy_xml, re.I):
        raise GatewayError("Policy must be XML without document types or entities.")
    try:
        parser = ET.XMLParser(target=ET.TreeBuilder(insert_comments=True))
        root = ET.fromstring(policy_xml, parser=parser)
    except ET.ParseError:
        raise GatewayError("Malformed API policy XML.") from None
    if policy_format == "xml":
        for node in root.iter():
            if not isinstance(node.tag, str):
                continue
            for name, value in node.attrib.items():
                if value.lstrip().startswith(("@(", "@{")):
                    node.set(name, html.unescape(value))
            if node.text and node.text.lstrip().startswith(("@(", "@{")):
                node.text = html.unescape(node.text)
    return root


def build_policy(policy_xml, config, policy_format="rawxml"):
    """Prepend authentication, claims guard and metadata trace; preserve other policies."""
    config = validate_config(config)
    root = parse_policy(policy_xml, policy_format)
    sections = [child.tag for child in root if isinstance(child.tag, str)]
    if root.tag != "policies" or sections != ["inbound", "backend", "outbound", "on-error"]:
        raise GatewayError("Policy must have exactly the four standard policy sections in order.")
    inbound = root.find("inbound")
    generated = _identity_policies(config)
    owned = [node for node in root.iter() if node.get("id") in POLICY_IDS]
    if owned:
        first = [node for node in inbound if isinstance(node.tag, str)][:3]
        if (len(owned) != 3 or first != owned or
                [_element_signature(n) for n in owned] != [_element_signature(n) for n in generated]):
            raise GatewayError("Existing identity policy has conflicting configuration or ownership; review it explicitly.")
    correlation = _correlation_policies()
    owned_headers = [node for node in root.iter() if node.get("id") in CORRELATION_POLICY_IDS]
    if owned_headers:
        if len(owned_headers) != 2:
            raise GatewayError("Existing correlation header policy has incomplete or duplicate ownership.")
        for section, expected in correlation.items():
            nodes = [node for node in root.find(section) if isinstance(node.tag, str)]
            actual = [node for node in owned_headers if node.get("id") == expected.get("id")]
            if (len(actual) != 1 or not nodes or nodes[-1] is not actual[0] or
                    _element_signature(actual[0]) != _element_signature(expected)):
                raise GatewayError("Existing correlation header policy has conflicting settings or position.")
    for section in correlation:
        for node in root.find(section).iter():
            if (node.tag == "set-header" and node.get("name", "").lower() == CORRELATION_HEADER and
                    node not in owned_headers):
                raise GatewayError("Existing response correlation header is not owned by this runner; refusing replacement.")
    for node in root.iter():
        if node in owned or any(node in list(owner.iter())[1:] for owner in owned):
            continue
        if (node.get("name") == TOKEN_VARIABLE or node.get("output-token-variable-name") == TOKEN_VARIABLE or
                any(TOKEN_VARIABLE in val for val in node.attrib.values()) or
                node.get("source") == SOURCE):
            raise GatewayError("Reserved identity variable/source conflicts with existing policy.")
        if node.tag == "validate-jwt":
            raise GatewayError("Existing generic JWT validation requires explicit compatibility review; it will not be removed.")
        if node.tag == "validate-azure-ad-token":
            tenant = node.get("tenant-id", "").lower()
            audiences = {item.text for item in node.findall("audiences/audience")}
            if tenant != config["tenantId"] or (audiences and not audiences.intersection(config["audiences"])):
                raise GatewayError("Existing Entra validation conflicts with the exact tenant/audiences; it will not be removed.")
    if owned and owned_headers:
        return policy_xml if policy_format == "rawxml" else ET.tostring(root, encoding="unicode")
    if not owned:
        for index, node in enumerate(generated):
            inbound.insert(index, node)
    if not owned_headers:
        for section, header in correlation.items():
            root.find(section).append(header)
    return ET.tostring(root, encoding="unicode")


def build_api_diagnostic():
    """Preview diagnostic: native request and LLM metadata, never LLM messages."""
    message = {
        "headers": [], "body": {"bytes": 0},
        "dataMasking": {"queryParams": [{"value": key, "mode": "Hide"} for key in SECRET_PARAMETERS]},
    }
    return {"properties": {
        "loggerId": "/loggers/azuremonitor", "alwaysLog": "allErrors",
        "sampling": {"samplingType": "fixed", "percentage": 100},
        "logClientIp": False, "verbosity": "information",
        "largeLanguageModel": {"logs": "enabled"},
        "frontend": {"request": deepcopy(message), "response": deepcopy(message)},
        "backend": {"request": deepcopy(message), "response": deepcopy(message)},
    }}


def build_monitor_setting(config):
    config = validate_config(config)
    return {"properties": {
        "workspaceId": config["workspaceResourceId"], "logAnalyticsDestinationType": "Dedicated",
        "logs": [{"category": category, "enabled": True} for category in ("GatewayLogs", "GatewayLlmLogs")],
        "metrics": [],
    }}


def build_monitor_logger():
    """Native collection dependency, not an Application Insights/Event Hub sink."""
    return {"properties": {
        "loggerType": "azureMonitor",
        "description": SCHEMA + " native Azure Monitor collection",
    }}


def _paths(config):
    gateway = config["gatewayResourceId"]
    monitor = gateway + "/providers/Microsoft.Insights/diagnosticSettings"
    logger = gateway + "/loggers/azuremonitor"
    reads = {
        gateway, config["workspaceResourceId"], monitor, logger,
        gateway + "/providers/Microsoft.Insights/diagnosticSettingsCategories",
        monitor + "/" + config["monitorSettingName"],
    }
    writes = {monitor + "/" + config["monitorSettingName"], logger}
    for api in config["apiIds"]:
        base = gateway + "/apis/" + api
        reads.update({base, base + "/policies/policy", base + "/diagnostics", base + "/diagnostics/azuremonitor"})
        writes.update({base + "/policies/policy", base + "/diagnostics/azuremonitor"})
    return reads, writes


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise GatewayError("ARM redirects are not permitted.")


class ArmClient:
    """In-memory ARM transport with the repository's existing Azure CLI launcher."""
    def __init__(self, config):
        self.config = validate_config(config)
        self.reads, self.writes = _paths(self.config)
        self._token = None
        self.opener = build_opener(_NoRedirect())

    @staticmethod
    def _az(arguments):
        helper = Path(__file__).resolve().parents[2] / "report_compute.py"
        spec = importlib.util.spec_from_file_location("_gateway_report_compute", helper)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        try:
            command = module._az_command()
            process = subprocess.run(
                command + arguments + ["--only-show-errors", "--output", "json"],
                shell=False, stdin=subprocess.DEVNULL, capture_output=True,
                encoding="utf-8-sig", timeout=120,
            )
            if process.returncode:
                raise GatewayError("Azure CLI failed; verify the existing sign-in and exact scope. No account changes were made.")
            return json.loads(process.stdout)
        except (OSError, subprocess.TimeoutExpired, ValueError, module.ReportError):
            raise GatewayError("Azure CLI launcher failed or returned invalid JSON.") from None

    def account(self):
        return self._az(["account", "show"])

    def request(self, method, resource_id, api_version, body=None, headers=None, allow_missing=False):
        if ((method == "GET" and resource_id not in self.reads) or
                (method == "PUT" and resource_id not in self.writes) or method not in ("GET", "PUT")):
            raise GatewayError("Refusing an ARM request outside the explicitly configured child-resource scopes.")
        if api_version not in (APIM_API, DIAGNOSTIC_API, MONITOR_API, WORKSPACE_API):
            raise GatewayError("Unsupported ARM API version.")
        if api_version == DIAGNOSTIC_API and not (
                "/apis/" in resource_id and
                (resource_id.endswith("/diagnostics") or resource_id.endswith("/diagnostics/azuremonitor"))):
            raise GatewayError("The preview API version is restricted to configured API diagnostics.")
        if not self._token:
            subscription = RESOURCE.fullmatch(self.config["gatewayResourceId"])[1]
            token = self._az(["account", "get-access-token", "--subscription", subscription,
                              "--resource", "https://management.azure.com/"])
            if (str(token.get("subscription", "")).lower() != subscription.lower() or
                    str(token.get("tenant", "")).lower() != self.config["tenantId"] or
                    not isinstance(token.get("accessToken"), str) or not token["accessToken"]):
                raise GatewayError("ARM token does not match the exact configured subscription and tenant.")
            self._token = token["accessToken"]
        url = "https://management.azure.com" + resource_id + "?api-version=" + api_version
        request = Request(url, method=method, headers={
            "Authorization": "Bearer " + self._token, "Content-Type": "application/json",
            **(headers or {}),
        }, data=json.dumps(body).encode("utf-8") if body is not None else None)
        try:
            with self.opener.open(request, timeout=120) as response:
                raw = response.read()
                return (json.loads(raw) if raw else {}), response.headers.get("ETag")
        except HTTPError as error:
            if method == "GET" and allow_missing and error.code == 404:
                return None, None
            raise GatewayError(f"ARM {method} failed (HTTP {error.code}) at {resource_id}; no automatic overwrite/retry.") from None
        except (URLError, TimeoutError, ValueError):
            raise GatewayError(f"ARM {method} transport/JSON failure at {resource_id}.") from None


def _collection(document, label):
    if not isinstance(document, dict) or not isinstance(document.get("value"), list) or document.get("nextLink"):
        raise GatewayError(f"{label} returned an invalid or incomplete collection; refusing partial discovery.")
    return document["value"]


def _matches(actual, expected):
    if isinstance(expected, dict):
        return isinstance(actual, dict) and all(key in actual and _matches(actual[key], val) for key, val in expected.items())
    if isinstance(expected, list):
        return (isinstance(actual, list) and len(actual) == len(expected) and
                all(any(_matches(item, wanted) for item in actual) for wanted in expected))
    if type(expected) in (int, float):
        return type(actual) in (int, float) and actual == expected
    return type(actual) is type(expected) and actual == expected


def _safe_diagnostic(actual, desired, gateway):
    props = actual.get("properties", {})
    # Normalize the ARM-expanded native logger ID, but never accept another logger.
    props = deepcopy(props)
    logger = props.get("loggerId", "")
    if isinstance(logger, str) and logger.lower() in (
            "/loggers/azuremonitor", gateway.lower() + "/loggers/azuremonitor"):
        props["loggerId"] = "/loggers/azuremonitor"
    if props.get("llmSettings"):
        return False
    llm = props.get("largeLanguageModel")
    if llm is not None:
        if (not isinstance(llm, dict) or set(llm) - {"logs", "requests", "responses"} or
                any(llm.get(direction) not in (None, {}) for direction in ("requests", "responses"))):
            return False
    return _matches(props, desired["properties"])


def _legacy_diagnostic_upgrade(actual, desired, gateway):
    legacy = deepcopy(desired)
    legacy["properties"].pop("largeLanguageModel")
    if not _safe_diagnostic(actual, legacy, gateway):
        return None
    llm = actual["properties"].get("largeLanguageModel")
    if llm is not None and llm.get("logs") not in (None, "disabled"):
        return None
    upgraded = {"properties": deepcopy(actual["properties"])}
    upgraded["properties"]["largeLanguageModel"] = {"logs": "enabled"}
    return upgraded


def _safe_monitor(actual, desired):
    props = deepcopy(actual.get("properties", {}))
    if any(props.get(name) for name in ("storageAccountId", "eventHubAuthorizationRuleId", "eventHubName", "marketplacePartnerId", "serviceBusRuleId")):
        return False
    for collection in ("logs", "metrics"):
        if isinstance(props.get(collection), list):
            props[collection] = [
                row for row in props[collection]
                if not (isinstance(row, dict) and row.get("enabled") is False)
            ]
    workspace = props.get("workspaceId")
    if isinstance(workspace, str) and workspace.lower() == desired["properties"]["workspaceId"].lower():
        props["workspaceId"] = desired["properties"]["workspaceId"]
    return _matches(props, desired["properties"])


def _safe_logger(actual, resource_id):
    props = actual.get("properties", {})
    return (
        isinstance(props, dict) and props.get("loggerType") == "azureMonitor" and
        props.get("credentials") in (None, {}) and props.get("resourceId") in (None, "") and
        ("id" not in actual or str(actual["id"]).lower() == resource_id.lower())
    )


def _persisted_change_matches(stored, change, gateway):
    if not stored:
        return False
    if change["kind"] == "policy":
        expected = change["body"]["properties"]["value"]
        actual = stored.get("properties", {})
        try:
            return _element_signature(parse_policy(actual.get("value"), actual.get("format"))) == _element_signature(parse_policy(expected))
        except GatewayError:
            return False
    if change["kind"] == "logger":
        return _safe_logger(stored, change["resourceId"])
    if change["kind"] == "monitor":
        return _safe_monitor(stored, change["body"])
    return _safe_diagnostic(stored, change["body"], gateway)


def _verify_change(client, change, gateway):
    for observation in range(4):
        stored, _ = client.request("GET", change["resourceId"], change["version"])
        if _persisted_change_matches(stored, change, gateway):
            return
        if observation < 3:
            time.sleep(3)
    raise GatewayError("Persisted configuration verification failed at " + change["resourceId"] + "; stop and re-plan.")


def run(config, apply=False, client=None):
    """Plan with GETs only, or preflight all targets, apply exact child writes and verify."""
    config = validate_config(config)
    if type(apply) is not bool:
        raise GatewayError("apply must be a boolean.")
    client = client or ArmClient(config)
    account = client.account()
    gateway = config["gatewayResourceId"]
    subscription = RESOURCE.fullmatch(gateway)[1].lower()
    if (str(account.get("id", "")).lower() != subscription or
            str(account.get("tenantId", "")).lower() != config["tenantId"]):
        raise GatewayError("Current Azure CLI account must match the exact configured subscription and tenant.")
    for resource, version in ((gateway, APIM_API), (config["workspaceResourceId"], WORKSPACE_API)):
        existing, _ = client.request("GET", resource, version)
        if not existing or str(existing.get("id", "")).lower() != resource.lower():
            raise GatewayError("Required existing resource does not match the configured resource ID.")
        if resource == gateway and existing.get("sku", {}).get("name", "").lower() == "consumption":
            raise GatewayError("Consumption APIM does not support native resource log collection.")
    monitor_base = gateway + "/providers/Microsoft.Insights/diagnosticSettings"
    categories, _ = client.request("GET", gateway + "/providers/Microsoft.Insights/diagnosticSettingsCategories", MONITOR_API)
    supported = {row.get("name") for row in _collection(categories, "Diagnostic categories")}
    if not {"GatewayLogs", "GatewayLlmLogs"} <= supported:
        raise GatewayError("GatewayLogs and GatewayLlmLogs must both be supported by this existing gateway.")
    existing_settings, _ = client.request("GET", monitor_base, MONITOR_API)
    settings = _collection(existing_settings, "Monitor settings")
    monitor_id = monitor_base + "/" + config["monitorSettingName"]
    monitor, _ = client.request("GET", monitor_id, MONITOR_API, allow_missing=True)
    desired_monitor = build_monitor_setting(config)
    changes = []
    if monitor:
        if not _safe_monitor(monitor, desired_monitor):
            raise GatewayError("Named Monitor setting is not the exact owned metadata-only destination; refusing replacement.")
    else:
        if len(settings) >= 5:
            raise GatewayError("APIM already has five Monitor settings; unrelated settings will not be deleted.")
        changes.append({"resourceId": monitor_id, "version": MONITOR_API, "body": desired_monitor,
                        "headers": {"If-None-Match": "*"}, "kind": "monitor"})
    logger_id = gateway + "/loggers/azuremonitor"
    logger, _ = client.request("GET", logger_id, APIM_API, allow_missing=True)
    if logger:
        if not _safe_logger(logger, logger_id):
            raise GatewayError("Existing azuremonitor logger is not a credential-free native Azure Monitor dependency; refusing replacement.")
    else:
        changes.append({"resourceId": logger_id, "version": APIM_API, "body": build_monitor_logger(),
                        "headers": {"If-None-Match": "*"}, "kind": "logger"})
    policies = []
    for api in config["apiIds"]:
        base = gateway + "/apis/" + api
        metadata, _ = client.request("GET", base, APIM_API)
        if not metadata or str(metadata.get("id", "")).lower() != base.lower():
            raise GatewayError("Configured API must already exist at its exact resource ID.")
        props = metadata.get("properties", {})
        if props.get("subscriptionRequired") is not True:
            raise GatewayError(f"API {api} must retain subscriptionRequired=true; this runner does not change subscription settings.")
        query_key = props.get("subscriptionKeyParameterNames", {}).get("query", "subscription-key")
        if query_key.lower() not in SECRET_PARAMETERS:
            raise GatewayError("Custom subscription-key query parameter is not covered by the approved masking list.")
        policy_id = base + "/policies/policy"
        policy, etag = client.request("GET", policy_id, APIM_API, allow_missing=True)
        if policy:
            policy_props = policy.get("properties", {})
            if policy_props.get("format") not in ("rawxml", "xml"):
                raise GatewayError("Only inline XML policies are supported.")
            if not etag or etag == "*":
                raise GatewayError("Existing API policy must return an explicit ETag before any writes.")
            original = policy_props.get("value")
            policy_format = policy_props["format"]
        else:
            original = DEFAULT_POLICY
            policy_format = "rawxml"
        composed = build_policy(original, config, policy_format=policy_format)
        original_tree = parse_policy(original, policy_format)
        policy_current = bool(policy) and _element_signature(parse_policy(composed)) == _element_signature(original_tree)
        identity_owned = bool(policy) and any(node.get("id") == POLICY_IDS[0] for node in original_tree.iter())
        if not policy_current:
            policies.append({"resourceId": policy_id, "version": APIM_API,
                             "body": {"properties": {"format": "rawxml", "value": composed}},
                             "headers": {"If-Match": etag} if policy else {"If-None-Match": "*"},
                             "kind": "policy"})
        diagnostics, _ = client.request("GET", base + "/diagnostics", DIAGNOSTIC_API)
        _collection(diagnostics, "API diagnostics")
        diagnostic_id = base + "/diagnostics/azuremonitor"
        diagnostic, diagnostic_etag = client.request("GET", diagnostic_id, DIAGNOSTIC_API, allow_missing=True)
        desired = build_api_diagnostic()
        if diagnostic:
            if not _safe_diagnostic(diagnostic, desired, gateway):
                upgraded = _legacy_diagnostic_upgrade(diagnostic, desired, gateway) if identity_owned else None
                if upgraded is None:
                    raise GatewayError("Existing API Azure Monitor diagnostic differs from the owned metadata-only contract; refusing replacement.")
                if not diagnostic_etag or diagnostic_etag == "*":
                    raise GatewayError("Existing API diagnostic must return an explicit ETag before its metadata-only upgrade.")
                changes.append({"resourceId": diagnostic_id, "version": DIAGNOSTIC_API, "body": upgraded,
                                "headers": {"If-Match": diagnostic_etag}, "kind": "diagnostic"})
        else:
            changes.append({"resourceId": diagnostic_id, "version": DIAGNOSTIC_API, "body": desired,
                            "headers": {"If-None-Match": "*"}, "kind": "diagnostic"})
    # Establish collection before enforcing identities; retain every existing policy.
    changes.extend(policies)
    if apply:
        for change in changes:
            client.request("PUT", change["resourceId"], change["version"], body=change["body"], headers=change["headers"])
            _verify_change(client, change, gateway)
    return {
        "mode": "apply" if apply else "plan", "gatewayResourceId": gateway,
        "nativeLoggerResourceId": logger_id,
        "workspaceResourceId": config["workspaceResourceId"], "coverageApiIds": config["apiIds"],
        "collection": "unsampled", "samplingPercentage": 100, "bodyLogging": False,
        "llmMetadataLogging": True, "llmMessageLogging": False,
        "responseCorrelationHeader": CORRELATION_HEADER,
        "authRequirement": "Microsoft Entra validated tenant/audience/oid/client identity AND existing APIM subscription key",
        "identitySchema": SCHEMA, "verified": bool(apply),
        "changes": [{"resourceId": item["resourceId"], "kind": item["kind"]} for item in changes],
        "warnings": [
            "Native logs are operational delivery, not durable or exactly-once audit.",
            "Rejected identities, interrupted token usage and direct Foundry callers remain unknown/uncovered.",
            "Only listed API-level policies/diagnostics are managed; review inherited and operation policies separately.",
            "Re-run this overlay after API policy publication; publisher redeployment can overwrite it.",
            "Existing unrelated diagnostics are untouched and may have different privacy settings.",
        ],
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=("plan", "apply"))
    parser.add_argument("--config", required=True, help="JSON file containing exact non-secret deployment scope")
    args = parser.parse_args(argv)
    try:
        config = json.loads(Path(args.config).read_text(encoding="utf-8-sig"))
        print(json.dumps(run(config, apply=args.action == "apply"), indent=2))
        return 0
    except (GatewayError, OSError, ValueError) as error:
        message = str(error) if isinstance(error, GatewayError) else "Cannot read valid non-secret gateway configuration."
        print(json.dumps({"status": "failed", "error": message}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
