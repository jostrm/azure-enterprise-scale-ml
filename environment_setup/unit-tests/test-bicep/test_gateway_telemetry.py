"""Offline contracts for scoped, metadata-only gateway identity collection."""
import copy
import html
import importlib.util
import json
from pathlib import Path
import re
import unittest
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError
from urllib.parse import urlsplit
import xml.etree.ElementTree as ET


ROOT = Path(__file__).resolve().parents[3]
HELPER = ROOT / "environment_setup/aifactory/bicep/copy_to_local_settings/automation/coreteam/finops/gateway_telemetry.py"
SUB = "11111111-1111-1111-1111-111111111111"
TENANT = "22222222-2222-2222-2222-222222222222"
GATEWAY = f"/subscriptions/{SUB}/resourceGroups/common/providers/Microsoft.ApiManagement/service/gateway"
WORKSPACE = f"/subscriptions/{SUB}/resourceGroups/common/providers/Microsoft.OperationalInsights/workspaces/logs"
SOURCE = "aifactory.ai-gateway.identity"
POLICY = """<policies>
<inbound><base /><!-- keep --><rate-limit-by-key calls="100" renewal-period="60" counter-key="@(context.Subscription.Id)" />
<ip-filter action="allow"><address>10.1.1.1</address></ip-filter>
<authentication-managed-identity resource="https://cognitiveservices.azure.com" /></inbound>
<backend><retry condition="@(true)" count="2" interval="1"><forward-request /></retry></backend>
<outbound><base /></outbound><on-error><base /></on-error></policies>"""


def load():
    spec = importlib.util.spec_from_file_location("gateway_telemetry", HELPER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def config():
    return {
        "gatewayResourceId": GATEWAY, "workspaceResourceId": WORKSPACE,
        "apiIds": ["model-api", "project-model"], "tenantId": TENANT,
        "audiences": ["https://cognitiveservices.azure.com"],
    }


def xml_response(policy):
    root = ET.fromstring(policy)
    def encode(value):
        return html.escape(value, quote=True).replace("\n", "&#10;")
    for node in root.iter():
        node.attrib.update({key: encode(value) for key, value in node.attrib.items()
                            if value.lstrip().startswith(("@(", "@{"))})
        if node.text and node.text.lstrip().startswith(("@(", "@{")):
            node.text = encode(node.text)
    return {"properties": {"format": "xml", "value": ET.tostring(root, encoding="unicode")}}


class FakeArm:
    def __init__(self, module):
        self.module = module
        self.calls = []
        self.api_versions = []
        self.account_value = {"id": SUB, "tenantId": TENANT}
        self.resources = {
            GATEWAY: {"id": GATEWAY, "sku": {"name": "Developer"}, "properties": {}},
            WORKSPACE: {"id": WORKSPACE, "properties": {}},
            GATEWAY + "/providers/Microsoft.Insights/diagnosticSettings": {"value": []},
            GATEWAY + "/providers/Microsoft.Insights/diagnosticSettingsCategories": {
                "value": [{"name": "GatewayLogs"}, {"name": "GatewayLlmLogs"}]},
        }
        for api in config()["apiIds"]:
            base = GATEWAY + "/apis/" + api
            self.resources[base] = {"id": base, "properties": {"subscriptionRequired": True}}
            self.resources[base + "/policies/policy"] = {"properties": {"format": "rawxml", "value": POLICY}}
            self.resources[base + "/diagnostics"] = {"value": []}
        self.etags = {path: '"original"' for path in self.resources}
        self.failure = None

    def account(self):
        self.calls.append(("ACCOUNT", "", None, {}))
        return self.account_value

    def request(self, method, resource_id, api_version, body=None, headers=None, allow_missing=False):
        self.calls.append((method, resource_id, copy.deepcopy(body), headers or {}))
        self.api_versions.append((method, resource_id, api_version))
        if self.failure:
            raise self.failure
        if method == "GET":
            value = self.resources.get(resource_id)
            if value is None and not allow_missing:
                raise self.module.GatewayError("Missing required resource")
            return copy.deepcopy(value), self.etags.get(resource_id)
        if method != "PUT":
            raise AssertionError("Unexpected method " + method)
        self.resources[resource_id] = copy.deepcopy(body)
        self.etags[resource_id] = '"updated"'
        if "/diagnostics/" in resource_id:
            collection = resource_id.rsplit("/", 1)[0]
            self.resources[collection] = {"value": [{"id": resource_id, "name": resource_id.rsplit("/", 1)[1], **body}]}
        if "/diagnosticSettings/" in resource_id:
            collection = resource_id.rsplit("/", 1)[0]
            self.resources[collection] = {"value": [{"id": resource_id, "name": resource_id.rsplit("/", 1)[1], **body}]}
        return copy.deepcopy(body), '"updated"'


class PolicyTests(unittest.TestCase):
    def setUp(self):
        self.module = load()

    def test_composition_preserves_backend_rate_network_and_managed_identity(self):
        result = self.module.build_policy(POLICY, config())
        root, before = ET.fromstring(result), ET.fromstring(POLICY)
        self.assertEqual(ET.tostring(root.find("backend")), ET.tostring(before.find("backend")))
        for section in ("outbound", "on-error"):
            preserved = [node for node in root.find(section) if node.get("name") != "x-aifactory-request-id"]
            self.assertEqual([self.module._element_signature(node) for node in preserved],
                             [self.module._element_signature(node) for node in before.find(section)])
        inbound = list(root.find("inbound"))
        self.assertEqual(inbound[0].tag, "validate-azure-ad-token")
        self.assertEqual(inbound[0].get("tenant-id"), TENANT)
        self.assertEqual(inbound[0].get("output-token-variable-name"), "aifactory-finops-principal")
        self.assertEqual(inbound[1].tag, "choose")
        self.assertEqual(inbound[2].tag, "trace")
        for tag in ("base", "rate-limit-by-key", "ip-filter", "authentication-managed-identity"):
            self.assertEqual(ET.tostring(root.find("inbound/" + tag)), ET.tostring(before.find("inbound/" + tag)))
        self.assertIn("<!-- keep -->", result)

    def test_claim_guard_and_identity_use_only_validated_claims_and_v1_v2_client_ids(self):
        result = self.module.build_policy(POLICY, config())
        root = ET.fromstring(result)
        guard = root.find("inbound/choose/when")
        for claim in ('"oid"', '"tid"', '"appid"', '"azp"', '"scp"', '"idtyp"', '"roles"'):
            self.assertIn(claim, guard.get("condition"))
        self.assertEqual(guard.find("return-response/set-status").get("code"), "401")
        trace = root.find("inbound/trace")
        self.assertEqual(trace.get("source"), SOURCE)
        self.assertEqual(trace.findtext("message"), SOURCE)
        metadata = trace.find("metadata")
        self.assertEqual(metadata.get("name"), "finopsIdentity")
        for value in ("schema", SOURCE + "/v1", "correlation_id", "gateway_resource_id",
                      "api_id", "entra_tenant_id", "entra_object_id", "validated_application_id",
                      "requester_kind", "identity_validated", "serviceprincipal", "user"):
            self.assertIn(value, metadata.get("value"))
        for value in ("AsJwt", "Request.Headers", "Request.Url", "ClientIp", "usage_complete", "prompt"):
            self.assertNotIn(value, ET.tostring(trace, encoding="unicode"))

    def test_second_composition_is_byte_identical(self):
        first = self.module.build_policy(POLICY, config())
        self.assertEqual(self.module.build_policy(first, config()), first)
        self.assertEqual(len(ET.fromstring(first).findall(".//trace")), 1)

    def test_gateway_correlation_header_uses_server_request_id_in_outbound_and_error(self):
        original = ET.fromstring(POLICY)
        preserved = ET.SubElement(original.find("outbound"), "set-header", {
            "name": "apim-request-id", "exists-action": "skip"})
        ET.SubElement(preserved, "value").text = "existing-backend-id"
        result = self.module.build_policy(ET.tostring(original, encoding="unicode"), config())
        root = ET.fromstring(result)
        for section, policy_id in (
                ("outbound", "aifactory-finops-correlation-outbound-v1"),
                ("on-error", "aifactory-finops-correlation-error-v1")):
            with self.subTest(section=section):
                header = root.find(section + "/set-header[@name='x-aifactory-request-id']")
                self.assertIsNotNone(header)
                self.assertEqual(header.get("id"), policy_id)
                self.assertEqual(header.get("exists-action"), "override")
                self.assertEqual(header.findtext("value"), "@(context.RequestId.ToString())")
                self.assertIs(list(root.find(section))[-1], header)
                self.assertNotIn("Request.Headers", ET.tostring(header, encoding="unicode"))
        self.assertEqual(root.findtext("outbound/set-header[@name='apim-request-id']/value"), "existing-backend-id")
        self.assertEqual(len(root.findall(".//set-header[@name='x-aifactory-request-id']")), 2)

    def test_owned_three_node_policy_upgrade_adds_only_correlation_headers(self):
        existing = ET.fromstring(self.module.build_policy(POLICY, config()))
        for section in ("outbound", "on-error"):
            for node in list(existing.find(section)):
                if node.get("name") == "x-aifactory-request-id":
                    existing.find(section).remove(node)
        identity = [self.module._element_signature(node) for node in list(existing.find("inbound"))[:3]]
        result = self.module.build_policy(ET.tostring(existing, encoding="unicode"), config())
        root = ET.fromstring(result)
        self.assertEqual([self.module._element_signature(node) for node in list(root.find("inbound"))[:3]], identity)
        self.assertEqual(len(root.findall(".//set-header[@name='x-aifactory-request-id']")), 2)
        self.assertEqual(len(root.findall(".//trace")), 1)
        self.assertEqual(self.module.build_policy(result, config()), result)

    def test_foreign_or_modified_correlation_response_headers_fail_closed(self):
        for section in ("outbound", "on-error"):
            for name in ("x-aifactory-request-id", "X-AIFACTORY-REQUEST-ID"):
                root = ET.fromstring(POLICY)
                header = ET.SubElement(root.find(section), "set-header", {"name": name, "exists-action": "override"})
                ET.SubElement(header, "value").text = "@(context.RequestId.ToString())"
                with self.subTest(section=section, name=name), self.assertRaises(self.module.GatewayError):
                    self.module.build_policy(ET.tostring(root, encoding="unicode"), config())
        managed = self.module.build_policy(POLICY, config())
        for mutation in ("wrong-value", "wrong-action", "partial", "wrong-position"):
            root = ET.fromstring(managed)
            header = root.find("outbound/set-header[@name='x-aifactory-request-id']")
            if mutation == "wrong-value":
                header.find("value").text = '@(context.Request.Headers.GetValueOrDefault("x-aifactory-request-id", ""))'
            elif mutation == "wrong-action":
                header.set("exists-action", "skip")
            elif mutation == "partial":
                root.find("outbound").remove(header)
            else:
                root.find("outbound").remove(header)
                root.find("outbound").insert(0, header)
            with self.subTest(mutation=mutation), self.assertRaises(self.module.GatewayError):
                self.module.build_policy(ET.tostring(root, encoding="unicode"), config())

    def test_gateway_identity_composes_exact_validated_resource_id_without_full_arm_literal(self):
        for gateway in (GATEWAY, GATEWAY.lower()):
            target = {**config(), "gatewayResourceId": gateway}
            result = self.module.build_policy(POLICY, target)
            trace = ET.fromstring(result).find("inbound/trace")
            expression = trace.find("metadata").get("value")
            assignment = re.search(r'identity\["gateway_resource_id"\] = String\.Concat\((.*?)\);', expression)
            with self.subTest(gateway=gateway):
                self.assertIsNotNone(assignment)
                pieces = re.findall(r'"[^"]*"', assignment.group(1))
                self.assertEqual("".join(json.loads(piece) for piece in pieces), gateway)
                self.assertNotIn(gateway, result)
                self.assertNotIn("context.Deployment", expression)
                self.assertEqual(trace.findtext("message"), SOURCE)
                self.assertEqual(len(ET.fromstring(result).findall(".//trace")), 1)
                self.assertEqual(self.module.build_policy(result, target), result)

    def test_format_aware_parser_decodes_only_xml_format_expressions_exactly_once(self):
        root = ET.fromstring(POLICY)
        literal = '@("literal &quot; and &amp; must remain literal")'
        ET.SubElement(root.find("inbound"), "set-variable", {
            "name": "unrelated-literal-&quot;", "value": literal})
        ET.SubElement(root.find("outbound"), "set-body").text = literal
        ET.SubElement(root.find("outbound"), "set-header", {"name": "literal-&amp;"}).text = "literal &quot; text"
        raw_xml = ET.tostring(root, encoding="unicode")
        encoded = xml_response(raw_xml)["properties"]["value"]
        normalized = self.module.parse_policy(encoded, "xml")
        self.assertEqual(self.module._element_signature(normalized), self.module._element_signature(root))
        untouched_raw = self.module.parse_policy(encoded, "rawxml")
        self.assertIn("&quot;", untouched_raw.find("inbound/set-variable").get("value"))
        self.assertNotEqual(untouched_raw.find("inbound/set-variable").get("value"), literal)
        composed = self.module.build_policy(encoded, config(), policy_format="xml")
        self.assertEqual(ET.fromstring(composed).find("inbound/set-variable").get("value"), literal)
        self.assertEqual(self.module.build_policy(composed, config()), composed)
        malformed_raw = raw_xml.replace("&quot;", '"')
        with self.assertRaises(self.module.GatewayError):
            self.module.parse_policy(malformed_raw, "rawxml")

    def test_malformed_policy_and_reserved_variables_fail_closed(self):
        for policy in ("", "<policies>", "<policies><inbound /></policies>",
                       POLICY.replace("<inbound>", "<inbound /><inbound>"),
                       '<!DOCTYPE policies [<!ENTITY x "x">]>' + POLICY,
                       POLICY.replace("<base />", '<set-variable name="aifactory-finops-principal" value="x" />', 1)):
            with self.subTest(policy=policy), self.assertRaises(self.module.GatewayError):
                self.module.build_policy(policy, config())

    def test_existing_auth_is_preserved_and_conflicting_auth_is_rejected(self):
        auth = f'<validate-azure-ad-token tenant-id="{TENANT}"><audiences><audience>https://cognitiveservices.azure.com</audience></audiences></validate-azure-ad-token>'
        policy = POLICY.replace("<base />", auth + "<base />", 1)
        result = self.module.build_policy(policy, config())
        self.assertEqual(len(ET.fromstring(result).findall(".//validate-azure-ad-token")), 2)
        with self.assertRaises(self.module.GatewayError):
            self.module.build_policy(policy.replace(TENANT, SUB), config())
        with self.assertRaises(self.module.GatewayError):
            self.module.build_policy(result.replace('severity="information"', 'severity="error"'), config())

    def test_config_has_no_wildcards_credentials_or_implicit_scope(self):
        changes = [
            {"apiIds": []}, {"apiIds": ["*"]}, {"apiIds": ["../echo"]},
            {"apiIds": ["model-api", "model-api"]}, {"tenantId": "common"},
            {"audiences": []}, {"audiences": ["@(true)"]}, {"audiences": ["https://example/?token=x"]},
            {"workspaceResourceId": WORKSPACE.replace(SUB, TENANT)},
            {"gatewayResourceId": GATEWAY + "/apis/echoapi"}, {"token": "secret"},
            {"monitorSettingName": "../other"},
        ]
        for change in changes:
            with self.subTest(change=change), self.assertRaises(self.module.GatewayError):
                self.module.validate_config({**config(), **change})


class DiagnosticTests(unittest.TestCase):
    def setUp(self):
        self.module = load()

    def test_unsampled_metadata_only_diagnostic_hides_secret_query_parameters(self):
        body = self.module.build_api_diagnostic()
        props = body["properties"]
        self.assertEqual(props["loggerId"], "/loggers/azuremonitor")
        self.assertEqual(props["sampling"], {"samplingType": "fixed", "percentage": 100})
        self.assertEqual(props["verbosity"], "information")
        self.assertEqual(props["alwaysLog"], "allErrors")
        self.assertIs(props["logClientIp"], False)
        for pipeline in ("frontend", "backend"):
            for direction in ("request", "response"):
                message = props[pipeline][direction]
                self.assertEqual(message["headers"], [])
                self.assertEqual(message["body"], {"bytes": 0})
                masks = message["dataMasking"]["queryParams"]
                self.assertEqual({row["value"] for row in masks}, {"subscription-key", "api-key", "code", "token", "authorization"})
                self.assertEqual({row["mode"] for row in masks}, {"Hide"})
        self.assertNotIn("llmSettings", props)
        self.assertEqual(props["largeLanguageModel"], {"logs": "enabled"})
        self.assertNotIn("requests", props["largeLanguageModel"])
        self.assertNotIn("responses", props["largeLanguageModel"])

    def test_llm_message_collection_is_rejected_even_when_http_bodies_are_disabled(self):
        desired = self.module.build_api_diagnostic()
        for direction in ("requests", "responses"):
            for content in ({"messages": "all"}, {"messages": "last"}, {"maxSizeInBytes": 1}):
                actual = copy.deepcopy(desired)
                actual["properties"]["largeLanguageModel"] = {"logs": "enabled", direction: content}
                with self.subTest(direction=direction, content=content):
                    self.assertFalse(self.module._safe_diagnostic(actual, desired, GATEWAY))
        actual = copy.deepcopy(desired)
        actual["properties"]["largeLanguageModel"] = {"logs": "enabled", "requests": None, "responses": {}}
        self.assertTrue(self.module._safe_diagnostic(actual, desired, GATEWAY))

    def test_native_monitor_setting_routes_two_categories_to_existing_dedicated_workspace(self):
        props = self.module.build_monitor_setting(config())["properties"]
        self.assertEqual(props["workspaceId"], WORKSPACE)
        self.assertEqual(props["logAnalyticsDestinationType"], "Dedicated")
        self.assertEqual({row["category"] for row in props["logs"]}, {"GatewayLogs", "GatewayLlmLogs"})
        self.assertTrue(all(row["enabled"] for row in props["logs"]))
        self.assertEqual(props["metrics"], [])

    def test_native_logger_builder_has_only_type_and_stable_ownership_description(self):
        body = self.module.build_monitor_logger()
        self.assertEqual(set(body), {"properties"})
        self.assertEqual(body["properties"], {
            "loggerType": "azureMonitor",
            "description": "aifactory.ai-gateway.identity/v1 native Azure Monitor collection",
        })


class RunnerTests(unittest.TestCase):
    def setUp(self):
        self.module = load()
        self.arm = FakeArm(self.module)

    def installed_collection(self):
        arm = FakeArm(self.module)
        arm.resources[GATEWAY + "/loggers/azuremonitor"] = self.module.build_monitor_logger()
        arm.resources[GATEWAY + "/providers/Microsoft.Insights/diagnosticSettings/aifactory-gateway-finops"] = (
            self.module.build_monitor_setting(config()))
        for api in config()["apiIds"]:
            arm.resources[GATEWAY + f"/apis/{api}/policies/policy"] = {
                "properties": {"format": "rawxml", "value": self.module.build_policy(POLICY, config())}}
            path = GATEWAY + f"/apis/{api}/diagnostics/azuremonitor"
            arm.resources[path] = self.module.build_api_diagnostic()
            arm.etags[path] = '"diagnostic-version"'
        return arm

    def test_owned_legacy_diagnostic_upgrades_only_llm_metadata_with_actual_diagnostic_etag(self):
        path = GATEWAY + "/apis/model-api/diagnostics/azuremonitor"
        for legacy in ("absent", None, {}, {"logs": "disabled", "requests": None, "responses": None}):
            arm = self.installed_collection()
            props = arm.resources[path]["properties"]
            if legacy == "absent":
                props.pop("largeLanguageModel", None)
            else:
                props["largeLanguageModel"] = legacy
            props["httpCorrelationProtocol"] = "None"
            with self.subTest(legacy=legacy):
                plan = self.module.run(config(), client=arm)
                self.assertEqual(plan["changes"], [{"resourceId": path, "kind": "diagnostic"}])
                self.assertFalse(any(call[0] == "PUT" for call in arm.calls))
                self.module.run(config(), apply=True, client=arm)
                writes = [call for call in arm.calls if call[0] == "PUT"]
                self.assertEqual(len(writes), 1)
                self.assertEqual(writes[0][1], path)
                self.assertEqual(writes[0][3], {"If-Match": '"diagnostic-version"'})
                self.assertEqual(writes[0][2]["properties"]["largeLanguageModel"], {"logs": "enabled"})
                self.assertEqual(writes[0][2]["properties"]["httpCorrelationProtocol"], "None")
                arm.calls.clear()
                self.assertEqual(self.module.run(config(), apply=True, client=arm)["changes"], [])
                self.assertFalse(any(call[0] == "PUT" for call in arm.calls))

    def test_legacy_upgrade_rejects_missing_etag_unowned_policy_and_any_message_logging(self):
        path = GATEWAY + "/apis/model-api/diagnostics/azuremonitor"
        for fault in ("etag", "wildcard-etag", "ownership", "requests", "responses", "headers", "body"):
            arm = self.installed_collection()
            props = arm.resources[path]["properties"]
            props["largeLanguageModel"] = None
            if fault == "etag":
                arm.etags[path] = None
            elif fault == "wildcard-etag":
                arm.etags[path] = "*"
            elif fault == "ownership":
                arm.resources[GATEWAY + "/apis/model-api/policies/policy"]["properties"]["value"] = POLICY
            elif fault in ("requests", "responses"):
                props["largeLanguageModel"] = {"logs": "disabled", fault: {"messages": "all"}}
            elif fault == "headers":
                props["frontend"]["request"]["headers"] = ["Authorization"]
            else:
                props["backend"]["response"]["body"]["bytes"] = 1
            with self.subTest(fault=fault), self.assertRaises(self.module.GatewayError):
                self.module.run(config(), apply=True, client=arm)
            self.assertFalse(any(call[0] == "PUT" for call in arm.calls))

    def test_preview_version_is_used_only_for_api_diagnostic_collections_and_resources(self):
        self.module.run(config(), apply=True, client=self.arm)
        self.assertEqual(self.module.DIAGNOSTIC_API, "2025-09-01-preview")
        for method, path, version in self.arm.api_versions:
            with self.subTest(method=method, path=path):
                if "/apis/" in path and (path.endswith("/diagnostics") or "/diagnostics/" in path):
                    self.assertEqual(version, self.module.DIAGNOSTIC_API)
                elif path.startswith(GATEWAY) and "/providers/Microsoft.Insights/" not in path:
                    self.assertEqual(version, self.module.APIM_API)

    def test_post_write_verification_observes_stale_reads_without_repeating_put(self):
        arm = self.installed_collection()
        path = GATEWAY + "/apis/model-api/diagnostics/azuremonitor"
        arm.resources[path]["properties"]["largeLanguageModel"] = None
        stale = copy.deepcopy(arm.resources[path])
        request = arm.request
        written = False
        observations = []
        def eventually_consistent(method, resource_id, version, **kwargs):
            nonlocal written
            result = request(method, resource_id, version, **kwargs)
            if resource_id == path:
                if method == "PUT":
                    written = True
                elif method == "GET" and written:
                    observations.append(resource_id)
                    if len(observations) < 4:
                        return copy.deepcopy(stale), '"stale-version"'
            return result
        arm.request = eventually_consistent
        with patch("time.sleep") as sleep:
            result = self.module.run(config(), apply=True, client=arm)
        self.assertTrue(result["verified"])
        self.assertEqual(len(observations), 4)
        self.assertEqual(sleep.call_count, 3)
        self.assertEqual([call.args for call in sleep.call_args_list], [(3,), (3,), (3,)])
        self.assertEqual([call[1] for call in arm.calls if call[0] == "PUT"], [path])

    def test_existing_owned_identity_policies_upgrade_headers_without_rewriting_diagnostics(self):
        arm = self.installed_collection()
        identity = {}
        for api in config()["apiIds"]:
            path = GATEWAY + f"/apis/{api}/policies/policy"
            root = ET.fromstring(arm.resources[path]["properties"]["value"])
            identity[path] = self.module._element_signature(root.find("inbound"))
            for section in ("outbound", "on-error"):
                for node in list(root.find(section)):
                    if node.get("name") == "x-aifactory-request-id":
                        root.find(section).remove(node)
            arm.resources[path] = xml_response(ET.tostring(root, encoding="unicode"))
        result = self.module.run(config(), apply=True, client=arm)
        self.assertEqual({change["resourceId"] for change in result["changes"]}, set(identity))
        writes = [call for call in arm.calls if call[0] == "PUT"]
        self.assertEqual(len(writes), 2)
        for call in writes:
            self.assertEqual(call[3], {"If-Match": '"original"'})
            root = ET.fromstring(call[2]["properties"]["value"])
            self.assertEqual(self.module._element_signature(root.find("inbound")), identity[call[1]])
            self.assertEqual(len(root.findall(".//set-header[@name='x-aifactory-request-id']")), 2)
        self.assertEqual(self.module.run(config(), apply=True, client=arm)["changes"], [])

    def test_permanently_different_readback_fails_after_four_reads_without_second_put(self):
        arm = self.installed_collection()
        path = GATEWAY + "/apis/model-api/diagnostics/azuremonitor"
        arm.resources[path]["properties"]["largeLanguageModel"] = None
        request = arm.request
        written = False
        observations = []
        def incorrect_readback(method, resource_id, version, **kwargs):
            nonlocal written
            document, etag = request(method, resource_id, version, **kwargs)
            if resource_id == path:
                if method == "PUT":
                    written = True
                elif method == "GET" and written:
                    observations.append(resource_id)
                    document["properties"]["frontend"]["request"]["headers"] = ["Authorization"]
            return document, etag
        arm.request = incorrect_readback
        with patch("time.sleep") as sleep, self.assertRaisesRegex(self.module.GatewayError, "verification failed"):
            self.module.run(config(), apply=True, client=arm)
        self.assertEqual(len(observations), 4)
        self.assertEqual(sleep.call_count, 3)
        self.assertEqual([call[1] for call in arm.calls if call[0] == "PUT"], [path])

    def test_readback_permission_or_transport_failures_are_immediate_without_retry(self):
        path = GATEWAY + "/apis/model-api/diagnostics/azuremonitor"
        for error in ("ARM GET failed (HTTP 403)", "ARM GET transport/JSON failure"):
            arm = self.installed_collection()
            arm.resources[path]["properties"]["largeLanguageModel"] = None
            request = arm.request
            written = False
            observations = []
            def failing_readback(method, resource_id, version, **kwargs):
                nonlocal written
                if resource_id == path and method == "GET" and written:
                    observations.append(resource_id)
                    raise self.module.GatewayError(error)
                result = request(method, resource_id, version, **kwargs)
                if resource_id == path and method == "PUT":
                    written = True
                return result
            arm.request = failing_readback
            with self.subTest(error=error), patch("time.sleep") as sleep:
                with self.assertRaises(self.module.GatewayError) as raised:
                    self.module.run(config(), apply=True, client=arm)
                self.assertEqual(str(raised.exception), error)
                self.assertEqual(len(observations), 1)
                sleep.assert_not_called()
                self.assertEqual([call[1] for call in arm.calls if call[0] == "PUT"], [path])

    def test_plan_is_read_only_scoped_and_redacts_existing_policy(self):
        result = self.module.run(config(), client=self.arm)
        self.assertTrue(all(call[0] in ("GET", "ACCOUNT") for call in self.arm.calls))
        self.assertEqual(len(result["changes"]), 6)
        self.assertEqual(result["coverageApiIds"], config()["apiIds"])
        self.assertEqual(result["collection"], "unsampled")
        self.assertIs(result["bodyLogging"], False)
        self.assertNotIn("10.1.1.1", json.dumps(result))
        self.assertNotIn("echoapi", json.dumps(self.arm.calls))

    def test_apply_only_exact_child_resources_and_uses_actual_policy_etags(self):
        self.module.run(config(), apply=True, client=self.arm)
        writes = [c for c in self.arm.calls if c[0] == "PUT"]
        expected = {GATEWAY + "/providers/Microsoft.Insights/diagnosticSettings/aifactory-gateway-finops",
                    GATEWAY + "/loggers/azuremonitor"}
        for api in config()["apiIds"]:
            expected.update({GATEWAY + f"/apis/{api}/policies/policy", GATEWAY + f"/apis/{api}/diagnostics/azuremonitor"})
        self.assertEqual({c[1] for c in writes}, expected)
        for call in writes:
            if call[1].endswith("/policies/policy"):
                self.assertEqual(call[3], {"If-Match": '"original"'})
            else:
                self.assertEqual(call[3], {"If-None-Match": "*"})
        self.assertEqual(writes[-1][1], GATEWAY + "/apis/project-model/policies/policy")
        self.arm.calls.clear()
        result = self.module.run(config(), apply=True, client=self.arm)
        self.assertEqual(result["changes"], [])
        self.assertFalse(any(c[0] == "PUT" for c in self.arm.calls))

    def test_missing_native_logger_is_preflighted_created_and_verified_before_api_diagnostics(self):
        self.module.run(config(), apply=True, client=self.arm)
        path = GATEWAY + "/loggers/azuremonitor"
        writes = [c for c in self.arm.calls if c[0] == "PUT"]
        logger = next(c for c in writes if c[1] == path)
        self.assertEqual(logger[2], self.module.build_monitor_logger())
        self.assertEqual(logger[3], {"If-None-Match": "*"})
        self.assertTrue(all(writes.index(logger) < index for index, call in enumerate(writes)
                            if "/diagnostics/" in call[1]))
        initial_get = next(i for i, call in enumerate(self.arm.calls) if call[:2] == ("GET", path))
        first_write = next(i for i, call in enumerate(self.arm.calls) if call[0] == "PUT")
        self.assertLess(initial_get, first_write)
        logger_put = self.arm.calls.index(logger)
        self.assertEqual(self.arm.calls[logger_put + 1][:2], ("GET", path))
        client = self.module.ArmClient(config())
        self.assertIn(path, client.reads)
        self.assertIn(path, client.writes)
        self.assertNotIn(GATEWAY + "/loggers/other", client.reads | client.writes)

    def test_existing_native_logger_is_reused_without_replacing_its_description_or_server_defaults(self):
        path = GATEWAY + "/loggers/azuremonitor"
        for defaults in ({}, {"isBuffered": True, "credentials": {}, "resourceId": None},
                         {"isBuffered": False, "credentials": None, "resourceId": ""}):
            arm = FakeArm(self.module)
            arm.resources[path] = {"id": path, "properties": {
                "loggerType": "azureMonitor", "description": "Existing platform native collection", **defaults}}
            with self.subTest(defaults=defaults):
                result = self.module.run(config(), client=arm)
                self.assertFalse(any(change["resourceId"] == path for change in result["changes"]))

    def test_foreign_logger_type_credentials_or_export_target_fail_before_any_write(self):
        path = GATEWAY + "/loggers/azuremonitor"
        for conflict in ({"loggerType": "applicationInsights"}, {"loggerType": "azureEventHub"},
                         {"credentials": {"instrumentationKey": "must-never-print"}},
                         {"credentials": {"connectionString": "must-never-print"}},
                         {"resourceId": WORKSPACE}):
            arm = FakeArm(self.module)
            arm.resources[path] = {"properties": {"loggerType": "azureMonitor", **conflict}}
            with self.subTest(conflict=conflict):
                with self.assertRaises(self.module.GatewayError) as raised:
                    self.module.run(config(), apply=True, client=arm)
                self.assertNotIn("must-never-print", str(raised.exception))
                self.assertFalse(any(call[0] == "PUT" for call in arm.calls))

    def test_native_logger_post_write_verification_accepts_server_defaults(self):
        request = self.arm.request
        path = GATEWAY + "/loggers/azuremonitor"
        def server_request(method, resource_id, version, **kwargs):
            result = request(method, resource_id, version, **kwargs)
            if method == "PUT" and resource_id == path:
                self.arm.resources[path]["properties"].update(isBuffered=True, credentials={}, resourceId=None)
            return result
        self.arm.request = server_request
        self.module.run(config(), apply=True, client=self.arm)
        self.assertEqual(self.arm.resources[path]["properties"]["loggerType"], "azureMonitor")

    def test_wrong_account_disabled_subscription_and_missing_etag_fail_before_any_write(self):
        for fault in ("account", "subscription", "etag"):
            with self.subTest(fault=fault):
                arm = FakeArm(self.module)
                if fault == "account":
                    arm.account_value["tenantId"] = SUB
                elif fault == "subscription":
                    arm.resources[GATEWAY + "/apis/project-model"]["properties"]["subscriptionRequired"] = False
                else:
                    arm.etags[GATEWAY + "/apis/project-model/policies/policy"] = None
                with self.assertRaises(self.module.GatewayError):
                    self.module.run(config(), apply=True, client=arm)
                self.assertFalse(any(c[0] == "PUT" for c in arm.calls))

    def test_foreign_diagnostics_are_not_replaced_or_adopted(self):
        foreign = {"id": GATEWAY + "/providers/Microsoft.Insights/diagnosticSettings/existing",
                   "name": "existing", "properties": {"workspaceId": WORKSPACE}}
        self.arm.resources[GATEWAY + "/providers/Microsoft.Insights/diagnosticSettings"]["value"] = [foreign]
        self.module.run(config(), apply=True, client=self.arm)
        self.assertFalse(any(c[0] == "PUT" and c[1] == foreign["id"] for c in self.arm.calls))
        for kind in ("monitor", "api"):
            arm = FakeArm(self.module)
            if kind == "monitor":
                path = GATEWAY + "/providers/Microsoft.Insights/diagnosticSettings/aifactory-gateway-finops"
                arm.resources[path] = {"properties": {"workspaceId": WORKSPACE, "logs": [{"category": "AuditEvent", "enabled": True}]}}
            else:
                path = GATEWAY + "/apis/model-api/diagnostics/azuremonitor"
                arm.resources[path] = {"properties": {"loggerId": "/loggers/other"}}
                arm.resources[GATEWAY + "/apis/model-api/diagnostics"]["value"] = [{"name": "azuremonitor", **arm.resources[path]}]
            with self.subTest(kind=kind), self.assertRaises(self.module.GatewayError):
                self.module.run(config(), apply=True, client=arm)
            self.assertFalse(any(c[0] == "PUT" for c in arm.calls))

    def test_denied_reads_are_not_treated_as_missing(self):
        self.arm.failure = self.module.GatewayError("ARM GET failed (HTTP 403)")
        with self.assertRaisesRegex(self.module.GatewayError, "403"):
            self.module.run(config(), apply=True, client=self.arm)
        self.assertFalse(any(c[0] == "PUT" for c in self.arm.calls))

    def test_transport_only_404_is_optional_and_errors_never_expose_response(self):
        client = self.module.ArmClient(config())
        client._token = "never-persist-this"
        for status in (403, 404, 409, 412, 500):
            error = HTTPError("https://management.azure.com", status, "secret raw response", {}, None)
            with patch.object(client.opener, "open", side_effect=error):
                if status == 404:
                    self.assertEqual(client.request("GET", GATEWAY, "2024-05-01", allow_missing=True), (None, None))
                else:
                    with self.assertRaises(self.module.GatewayError) as raised:
                        client.request("GET", GATEWAY, "2024-05-01", allow_missing=True)
                    self.assertIn(str(status), str(raised.exception))
                    self.assertNotIn("secret", str(raised.exception))

    def test_policy_get_uses_json_format_and_etag_without_requesting_malformed_raw_xml(self):
        client = self.module.ArmClient(config())
        client._token = "never-persist-this"
        root = ET.fromstring(POLICY)
        literal = '@("literal &quot; and &amp; must remain literal")'
        ET.SubElement(root.find("inbound"), "set-variable", {"name": "unrelated-literal", "value": literal})
        raw_policy = ET.tostring(root, encoding="unicode")
        document = xml_response(raw_policy)
        malformed_raw = raw_policy.replace("&quot;", '"').replace("&amp;", "&")
        with self.assertRaises(ET.ParseError):
            ET.fromstring(malformed_raw)
        def open_response(request, **kwargs):
            response = MagicMock()
            response.__enter__.return_value = response
            response.headers = {"ETag": '"live-policy-version"'}
            response.read.return_value = (malformed_raw.encode("utf-8") if "format=rawxml" in request.full_url
                                          else json.dumps(document).encode("utf-8"))
            return response
        path = GATEWAY + "/apis/model-api/policies/policy"
        with patch.object(client.opener, "open", side_effect=open_response) as opener:
            body, etag = client.request("GET", path, self.module.APIM_API)
        self.assertEqual(body, document)
        self.assertEqual(etag, '"live-policy-version"')
        self.assertEqual(opener.call_args.args[0].full_url,
                         "https://management.azure.com" + path + "?api-version=" + self.module.APIM_API)
        self.assertEqual(self.module.parse_policy(body["properties"]["value"], body["properties"]["format"]).find(
            "inbound/set-variable").get("value"), literal)

    def test_xml_policy_transport_normalizes_expression_layer_and_reruns_without_writes(self):
        client = self.module.ArmClient(config())
        client._token = "never-persist-this"
        root = ET.fromstring(POLICY)
        literal = '@("literal &quot; and &amp; must remain literal")'
        ET.SubElement(root.find("inbound"), "set-variable", {"name": "unrelated-literal", "value": literal})
        composed = self.module.build_policy(ET.tostring(root, encoding="unicode"), config())
        document = xml_response(composed)
        xml_format = document["properties"]["value"]
        self.assertIn("&quot;", ET.fromstring(xml_format).find("inbound/choose/when").get("condition"))
        for api in config()["apiIds"]:
            self.arm.resources[GATEWAY + f"/apis/{api}/policies/policy"] = document
            self.arm.resources[GATEWAY + f"/apis/{api}/diagnostics/azuremonitor"] = self.module.build_api_diagnostic()
        self.arm.resources[GATEWAY + "/loggers/azuremonitor"] = self.module.build_monitor_logger()
        self.arm.resources[GATEWAY + "/providers/Microsoft.Insights/diagnosticSettings/aifactory-gateway-finops"] = (
            self.module.build_monitor_setting(config()))
        seen_policy_urls = []
        def open_response(request, **kwargs):
            self.assertEqual(request.method, "GET")
            url = urlsplit(request.full_url)
            response = MagicMock()
            response.__enter__.return_value = response
            response.headers = {"ETag": '"live-policy-version"'}
            document = self.arm.resources[url.path]
            if url.path.endswith("/policies/policy"):
                seen_policy_urls.append(request.full_url)
            response.read.return_value = (
                composed.replace("&quot;", '"').encode("utf-8")
                if url.path.endswith("/policies/policy") and "format=rawxml" in url.query
                else json.dumps(document).encode("utf-8"))
            return response
        with patch.object(client, "account", return_value={"id": SUB, "tenantId": TENANT}), patch.object(
                client.opener, "open", side_effect=open_response):
            result = self.module.run(config(), apply=True, client=client)
        self.assertEqual(result["changes"], [])
        self.assertEqual(len(seen_policy_urls), 2)
        self.assertTrue(all("format=rawxml" not in url for url in seen_policy_urls))
        self.assertEqual(ET.fromstring(composed).find("inbound/set-variable").get("value"), literal)

    def test_partial_apply_reuses_first_policy_and_verifies_second_xml_format_readback(self):
        root = ET.fromstring(POLICY)
        literal = '@("literal &quot; and &amp; must remain literal")'
        ET.SubElement(root.find("inbound"), "set-variable", {"name": "unrelated-literal", "value": literal})
        original = ET.tostring(root, encoding="unicode")
        first = GATEWAY + "/apis/model-api/policies/policy"
        second = GATEWAY + "/apis/project-model/policies/policy"
        self.arm.resources[first] = {"properties": {
            "format": "rawxml", "value": self.module.build_policy(original, config())}}
        self.arm.resources[second] = {"properties": {"format": "rawxml", "value": original}}
        self.arm.resources[GATEWAY + "/loggers/azuremonitor"] = self.module.build_monitor_logger()
        self.arm.resources[GATEWAY + "/providers/Microsoft.Insights/diagnosticSettings/aifactory-gateway-finops"] = (
            self.module.build_monitor_setting(config()))
        for api in config()["apiIds"]:
            self.arm.resources[GATEWAY + f"/apis/{api}/diagnostics/azuremonitor"] = self.module.build_api_diagnostic()
        request = self.arm.request
        def server_request(method, resource_id, version, **kwargs):
            document, etag = request(method, resource_id, version, **kwargs)
            if method == "GET" and resource_id.endswith("/policies/policy"):
                return xml_response(document["properties"]["value"]), etag
            return document, etag
        self.arm.request = server_request
        self.module.run(config(), apply=True, client=self.arm)
        writes = [call for call in self.arm.calls if call[0] == "PUT"]
        self.assertEqual([call[1] for call in writes], [second])
        self.assertEqual(writes[0][3], {"If-Match": '"original"'})
        self.assertEqual(ET.fromstring(writes[0][2]["properties"]["value"]).find(
            "inbound/set-variable").get("value"), literal)
        self.arm.calls.clear()
        self.assertEqual(self.module.run(config(), apply=True, client=self.arm)["changes"], [])
        self.assertFalse(any(call[0] == "PUT" for call in self.arm.calls))

    def test_launcher_accepts_bom_prefixed_json_using_utf8_sig(self):
        import subprocess
        def process(command, **kwargs):
            stdout = b'\xef\xbb\xbf{"id":"safe"}'.decode(kwargs["encoding"])
            return subprocess.CompletedProcess(command, 0, stdout, "")
        with patch("shutil.which", return_value="az"), patch("subprocess.run", side_effect=process) as run:
            self.assertEqual(self.module.ArmClient(config()).account(), {"id": "safe"})
        self.assertEqual(run.call_args.kwargs["encoding"], "utf-8-sig")

    def test_native_category_collection_accepts_arm_envelope_and_rejects_partial_or_wrong_shapes(self):
        path = GATEWAY + "/providers/Microsoft.Insights/diagnosticSettingsCategories"
        categories = {"value": [
            {"id": path + "/" + name, "name": name,
             "type": "Microsoft.Insights/diagnosticSettingsCategories", "properties": {"categoryType": "Logs"}}
            for name in ("GatewayLogs", "GatewayLlmLogs")
        ]}
        self.arm.resources[path] = categories
        self.module.run(config(), client=self.arm)
        for invalid in (categories["value"], {"value": None}, {**categories, "nextLink": "https://example.com/next"}):
            arm = FakeArm(self.module)
            arm.resources[path] = invalid
            with self.subTest(invalid=invalid), self.assertRaises(self.module.GatewayError):
                self.module.run(config(), apply=True, client=arm)
            self.assertFalse(any(c[0] == "PUT" for c in arm.calls))

    def test_api_numeric_sampling_and_arm_default_fields_do_not_break_idempotence(self):
        body = self.module.build_api_diagnostic()
        body["properties"]["sampling"]["percentage"] = 100.0
        body["properties"]["metrics"] = False
        for api in config()["apiIds"]:
            self.arm.resources[GATEWAY + f"/apis/{api}/diagnostics/azuremonitor"] = copy.deepcopy(body)
        self.module.run(config(), apply=True, client=self.arm)
        self.assertFalse(any(c[0] == "PUT" and "/diagnostics/" in c[1] for c in self.arm.calls))

    def test_monitor_arm_resource_id_casing_is_not_a_foreign_destination(self):
        body = self.module.build_monitor_setting(config())
        body["properties"]["workspaceId"] = WORKSPACE.lower()
        path = GATEWAY + "/providers/Microsoft.Insights/diagnosticSettings/aifactory-gateway-finops"
        self.arm.resources[path] = body
        self.module.run(config(), apply=True, client=self.arm)
        self.assertFalse(any(c[0] == "PUT" and c[1] == path for c in self.arm.calls))

    def test_monitor_server_expanded_disabled_categories_are_benign_and_not_rewritten(self):
        body = self.module.build_monitor_setting(config())
        body["properties"]["logs"].extend(
            {"category": category, "enabled": False, "retentionPolicy": {"enabled": False, "days": 0}}
            for category in ("WebSocketConnectionLogs", "DeveloperPortalAuditLogs", "GatewayMCPLogs"))
        body["properties"]["metrics"] = [
            {"category": "AllMetrics", "enabled": False, "retentionPolicy": {"enabled": False, "days": 0}}]
        path = GATEWAY + "/providers/Microsoft.Insights/diagnosticSettings/aifactory-gateway-finops"
        self.arm.resources[path] = body
        result = self.module.run(config(), client=self.arm)
        self.assertFalse(any(change["resourceId"] == path for change in result["changes"]))
        self.assertTrue(all(call[0] in ("GET", "ACCOUNT") for call in self.arm.calls))

    def test_monitor_only_explicit_false_categories_are_ignored_and_exports_remain_rejected(self):
        desired = self.module.build_monitor_setting(config())
        for collection in ("logs", "metrics"):
            for enabled in (True, None, 0, "false", "missing"):
                actual = copy.deepcopy(desired)
                row = {"category": "OtherLogs" if collection == "logs" else "AllMetrics"}
                if enabled != "missing":
                    row["enabled"] = enabled
                actual["properties"][collection].append(row)
                with self.subTest(collection=collection, enabled=enabled):
                    self.assertFalse(self.module._safe_monitor(actual, desired))
        for destination in ("storageAccountId", "eventHubAuthorizationRuleId", "eventHubName",
                            "marketplacePartnerId", "serviceBusRuleId"):
            actual = copy.deepcopy(desired)
            actual["properties"][destination] = "unrelated-export-destination"
            actual["properties"]["metrics"] = [{"category": "AllMetrics", "enabled": False}]
            with self.subTest(destination=destination):
                self.assertFalse(self.module._safe_monitor(actual, desired))

    def test_policy_concurrency_conflict_never_retries_or_unconditionally_overwrites(self):
        original_request = self.arm.request
        def request(method, resource_id, version, **kwargs):
            if method == "PUT" and resource_id.endswith("/policies/policy"):
                self.arm.calls.append((method, resource_id, kwargs.get("body"), kwargs.get("headers")))
                raise self.module.GatewayError("ARM PUT failed (HTTP 412)")
            return original_request(method, resource_id, version, **kwargs)
        self.arm.request = request
        with self.assertRaisesRegex(self.module.GatewayError, "412"):
            self.module.run(config(), apply=True, client=self.arm)
        policies = [c for c in self.arm.calls if c[0] == "PUT" and c[1].endswith("/policies/policy")]
        self.assertEqual(len(policies), 1)
        self.assertEqual(policies[0][3], {"If-Match": '"original"'})

    def test_missing_policy_is_created_with_base_inheritance_and_no_wildcard_match(self):
        path = GATEWAY + "/apis/model-api/policies/policy"
        del self.arm.resources[path]
        self.module.run(config(), apply=True, client=self.arm)
        call = next(c for c in self.arm.calls if c[0] == "PUT" and c[1] == path)
        self.assertEqual(call[3], {"If-None-Match": "*"})
        root = ET.fromstring(call[2]["properties"]["value"])
        for section in ("inbound", "backend", "outbound", "on-error"):
            self.assertIsNotNone(root.find(section + "/base"))

    def test_transport_blocks_unconfigured_scopes_and_redirects(self):
        client = self.module.ArmClient(config())
        with patch.object(client, "_az") as azure:
            for method, path in (("PUT", GATEWAY), ("DELETE", GATEWAY), ("GET", GATEWAY + "/apis/echoapi"),
                                 ("PUT", WORKSPACE), ("GET", "https://example.com/")):
                with self.subTest(path=path), self.assertRaises(self.module.GatewayError):
                    client.request(method, path, self.module.APIM_API)
            azure.assert_not_called()
        with self.assertRaises(self.module.GatewayError):
            self.module._NoRedirect().redirect_request(None, None, 302, "", {}, "https://example.com")

    def test_launcher_uses_existing_resolution_without_login_switch_or_shell(self):
        import subprocess
        with patch("shutil.which", return_value="az"), patch(
                "subprocess.run", return_value=subprocess.CompletedProcess([], 0, '{"id":"safe"}', "")) as process:
            account = self.module.ArmClient(config()).account()
        self.assertEqual(account, {"id": "safe"})
        arguments, kwargs = process.call_args
        command = arguments[0]
        self.assertIn("account", command)
        self.assertIn("show", command)
        self.assertNotIn("login", command)
        self.assertNotIn("logout", command)
        self.assertNotIn("set", command)
        self.assertIs(kwargs["shell"], False)
        self.assertNotIn("cmd.exe", " ".join(command).lower())


if __name__ == "__main__":
    unittest.main()
