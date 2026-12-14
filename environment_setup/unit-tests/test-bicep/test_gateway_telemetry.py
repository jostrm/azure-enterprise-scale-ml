"""Offline contracts for scoped, metadata-only gateway identity collection."""
import copy
import hashlib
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


def project_config():
    return {**config(), "projects": [{
        "projectId": "research-agent", "costCenterId": "engineering-42", "synthetic": False,
        "allowedCallers": [{"objectId": "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
                            "clientId": "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb",
                            "requesterKind": "serviceprincipal"}],
    }, {
        "projectId": "synthetic-probe", "costCenterId": "operations", "synthetic": True,
        "allowedCallers": [{"objectId": "cccccccc-cccc-cccc-cccc-cccccccccccc",
                            "clientId": "dddddddd-dddd-dddd-dddd-dddddddddddd",
                            "requesterKind": "user"}],
    }]}


def legacy_policy(module, with_headers=True):
    root = ET.fromstring(POLICY)
    for index, node in enumerate(module._identity_policies(module.validate_config(config()))):
        root.find("inbound").insert(index, node)
    if with_headers:
        for section, node in module._correlation_policies().items():
            root.find(section).append(node)
    return ET.tostring(root, encoding="unicode")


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


def billed():
    c = project_config()
    c["projects"][0]["billing"] = {"pattern": "A", "backendPoolName": "engineering"}
    c["projects"][1]["billing"] = {"pattern": "B", "backendPoolName": "shared",
        "deployments": {"gpt-5.1": "gpt-5.1--synthetic-probe"}}
    return c


class BillingPolicies(unittest.TestCase):
    def test_live_inventory_checks_pool_membership_and_operation_inheritance(self):
        m = load()
        review = json.loads((HELPER.parents[3] / "ai-gateway/apim.billing.dev.example.json").read_text())
        t, c, shared = m._combined(review)
        arm = FakeArm(m)
        prefix = t["gatewayResourceId"] + "/backends/"
        ops = t["gatewayResourceId"] + "/apis/example-openai/operations"
        arm.resources[ops] = {"value": [{"name": name, "properties": {"method": "POST", "urlTemplate": url}}
                                       for name, url in m.OPERATIONS.items()]}
        for b in c["api"]["azureOpenAIBackends"]:
            rid = b["resourceId"]
            arm.resources[rid] = {"id": rid, "kind": "AIServices", "tags": {"costCenter": b["costCenterId"]},
                "properties": {"endpoints": {"OpenAI Language Model Instance API": b["endpoint"] + "/"}}}
            arm.resources[prefix+b["name"]] = {"id": prefix+b["name"],
                "properties": {"resourceId": rid, "url": b["endpoint"] + "/openai"}}
        arm.resources[rid+"/deployments"] = {"value": [{"id": rid+"/deployments/gpt-5.1--design",
            "name": "gpt-5.1--design", "tags": {"costCenter": "engineering", "aifProjectId": "design"},
            "properties": {}}]}
        for pool in c["api"]["billingPools"] + [{"name":"default-pool", "backends":["default-west"]}]:
            path = prefix + pool["name"]
            arm.resources[path] = {"id": path, "properties": {"type": "Pool", "pool": {
                "services": [{"id": prefix + name} for name in pool["backends"]]}}}
        m._billing_preflight(arm, c, shared)
        path = ops + "/responses/policies/policy"
        arm.resources[path] = {"properties": {"format": "rawxml", "value": POLICY}}
        with self.assertRaisesRegex(m.GatewayError, "inherit"):
            m._billing_preflight(arm, c, shared)
        del arm.resources[path]
        services = arm.resources[prefix+"finance-pool"]["properties"]["pool"]["services"]
        services[1]["id"] = prefix + "default-west"
        with self.assertRaisesRegex(m.GatewayError, "membership"):
            m._billing_preflight(arm, c, shared)
        self.assertEqual({r[0] for r in arm.calls}, {"GET"})

    def test_live_plan_rejects_drift_before_writes(self):
        m = load()
        review = json.loads((HELPER.parents[3] / "ai-gateway/apim.billing.dev.example.json").read_text())
        arm = FakeArm(m)
        arm.account_value = {"id": review["subscriptionId"], "tenantId": review["tenantId"]}
        members = review["api"]["azureOpenAIBackends"]
        for b in members:
            rid = b["resourceId"]
            arm.resources[rid] = {"id": rid, "kind": "OpenAI", "properties": {"endpoint": b["endpoint"]},
                                  "tags": {"costCenter": b["costCenterId"]}}
        with self.assertRaisesRegex(m.GatewayError, "tag"):
            arm.resources[members[2]["resourceId"]]["tags"] = {}
            m.run(review, apply=True, client=arm)
        self.assertNotIn("PUT", [call[0] for call in arm.calls])

    def test_retry_cannot_change_cost_owner(self):
        m = load()
        root = ET.fromstring(POLICY)
        for backend in ('"default"', 'context.Request.Headers["pool"][0]'):
            retry = root.find("backend/retry")
            retry.insert(0, ET.Element("set-backend-service", {"backend-id": "@(" + backend + ")"}))
            with self.assertRaisesRegex(m.GatewayError, "billing"):
                m.build_policy(ET.tostring(root, encoding="unicode"), billed(), default_pool="default")

    def test_legacy_bytes(self):
        for c, digest in [(config(), "e47a15be5bbeff82c08e243bbb21f0fd11b48c2a84200d89c02dfc449803effb"),
                          (project_config(), "6240d3eafb1dd16d9f15c55ab6437207cb1bb8a01b4f0a87bdfc9238a290c91b")]:
            self.assertEqual(hashlib.sha256(load().build_policy(POLICY, c).encode()).hexdigest(), digest)

    def test_only_authorized_metadata_selects_target(self):
        m = load()
        node = m._project_policies(m.validate_config(billed()))["inbound"].find("when")
        route = node.find("choose[last()]")
        self.assertLess(list(node).index(node.find("choose[2]")), list(node).index(route))
        self.assertEqual(node.find("choose[2]//set-status").get("code"), "403")
        self.assertIn(m.PROJECT_VARIABLE, node.find("set-variable[@name='aifactory-billing-project']").get("value"))
        self.assertNotIn("Request.Headers", ET.tostring(route, encoding="unicode"))
        a, b = route.findall("when")
        self.assertIn("research-agent", a.get("condition"))
        self.assertEqual(a.find("set-variable").get("value"), "engineering")
        self.assertIsNone(a.find(".//set-body"))
        self.assertEqual(b.find("set-variable").get("value"), "shared")
        mapping = b.find("set-variable[@name='aifactory-billing-deployment']").get("value")
        for part in ('MatchedParameters', '"deployment"', '"responses"', '"v1-responses"', 'preserveContent: true',
                     '["model"]', '== "gpt-5.1"', 'return "gpt-5.1--synthetic-probe"', 'return "";'):
            self.assertIn(part, mapping)
        self.assertEqual(b.find("choose//set-status").get("code"), "403")
        self.assertIn("IsNullOrEmpty", b.find("choose/when").get("condition"))
        self.assertIn("aifactory-billing-deployment", b.find(".//rewrite-uri").get("template"))
        self.assertIn('["model"] =', b.find(".//set-body").text)
        self.assertIsNone(b.find(".//trace"))
        self.assertNotIn("Request.Body", ET.tostring(node.find("trace"), encoding="unicode"))

    def test_billing_requires_reviewed_pair_and_retry(self):
        m = load()
        with self.assertRaisesRegex(m.GatewayError, "combined"):
            m.run(billed(), client=FakeArm(m))
        with self.assertRaisesRegex(m.GatewayError, "billing"):
            m.build_policy(POLICY, billed())

    def test_reject_invalid_billing(self):
        m = load()
        b = billed()["projects"][1]["billing"]
        for bad in [None, {}, dict(b, pattern="C"), dict(b, pattern="A"), dict(b, extra=True),
                    dict(b, backendPoolName="a/b"), dict(b, deployments={}),
                    *(dict(b, deployments={model: target}) for model, target in [
                        ("x", "x--another"), ("x?", "x?--synthetic-probe"),
                        ("x"*49, "x"*49+"--synthetic-probe"), ("x", None)])]:
            c = billed()
            c["projects"][1]["billing"] = bad
            with self.subTest(bad=bad), self.assertRaises(m.GatewayError):
                m.validate_config(c)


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
            preserved = [node for node in root.find(section)
                         if node.get("name") != "x-aifactory-request-id" and
                         node.get("id") not in self.module.PROJECT_POLICY_IDS]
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
        self.assertEqual(len(root.findall("./*/set-header[@name='x-aifactory-request-id']")), 2)
        self.assertEqual(len(root.findall(".//return-response/set-header[@name='x-aifactory-request-id']")), 2)

    def test_owned_three_node_policy_upgrade_preserves_identity_and_adds_separate_project_guard(self):
        existing = ET.fromstring(legacy_policy(self.module, with_headers=False))
        identity = [self.module._element_signature(node) for node in list(existing.find("inbound"))[:3]]
        result = self.module.build_policy(ET.tostring(existing, encoding="unicode"), config())
        root = ET.fromstring(result)
        self.assertEqual([self.module._element_signature(node) for node in list(root.find("inbound"))[:3]], identity)
        self.assertEqual(len(root.findall("./*/set-header[@name='x-aifactory-request-id']")), 2)
        self.assertEqual(len(root.findall(".//trace[@source='" + SOURCE + "']")), 1)
        self.assertIsNotNone(root.find("inbound/choose[@id='aifactory-finops-project-inbound-v1']"))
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
                self.assertEqual(len(ET.fromstring(result).findall(".//trace[@source='" + SOURCE + "']")), 1)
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


class ProjectPolicyTests(unittest.TestCase):
    def setUp(self):
        self.module = load()

    def test_config_json_duplicate_keys_fail_before_runner_without_exposing_values(self):
        for duplicate in ('"projects": [], "projects": []',
                          '"projects": [{"projectId": "must-not-echo", "projectId": "override"}]',
                          '"projects": [{"allowedCallers": [{"objectId": "one", "objectId": "two"}]}]'):
            raw = json.dumps(config())[:-1] + ", " + duplicate + "}"
            with self.subTest(duplicate=duplicate), patch.object(Path, "read_text", return_value=raw), patch.object(
                    self.module, "run", return_value={}) as run, patch("sys.stderr") as stderr:
                self.assertEqual(self.module.main(["plan", "--config", "unused.json"]), 1)
                run.assert_not_called()
                self.assertNotIn("must-not-echo", str(stderr.write.call_args_list))

    def test_project_config_is_optional_exact_bounded_and_normalizes_guid_case(self):
        self.assertNotIn("projects", self.module.validate_config(config()))
        self.assertEqual(self.module.validate_config({**config(), "projects": []})["projects"], [])
        target = project_config()
        original = copy.deepcopy(target)
        target["projects"][0]["allowedCallers"][0]["objectId"] = "AAAAAAAA-AAAA-AAAA-AAAA-AAAAAAAAAAAA"
        validated = self.module.validate_config(target)
        self.assertEqual(validated["projects"], original["projects"])
        self.assertEqual(target["projects"][0]["allowedCallers"][0]["objectId"],
                         "AAAAAAAA-AAAA-AAAA-AAAA-AAAAAAAAAAAA")
        for name in ("projectId", "costCenterId"):
            for value in ("A", "-bad", "", "a" * 65, "bad\n", "a,b", "a b", "@(true)", None, 123):
                invalid = project_config()
                invalid["projects"][0][name] = value
                with self.subTest(name=name, value=value), self.assertRaises(self.module.GatewayError):
                    self.module.validate_config(invalid)
        for value in (None, {}, "project", [None], [1]):
            with self.subTest(value=value), self.assertRaises(self.module.GatewayError):
                self.module.validate_config({**config(), "projects": value})
        for name in ("projectId", "costCenterId", "synthetic", "allowedCallers"):
            invalid = project_config()
            invalid["projects"][0].pop(name)
            with self.subTest(missing=name), self.assertRaises(self.module.GatewayError):
                self.module.validate_config(invalid)
        for mutation in ({"unknown": True}, {"synthetic": 1}, {"synthetic": "false"},
                         {"synthetic": None}, {"allowedCallers": []}, {"allowedCallers": {}},
                         {"allowedCallers": [None]}, {"allowedCallers": [{}]}):
            invalid = project_config()
            invalid["projects"][0].update(mutation)
            with self.subTest(mutation=mutation), self.assertRaises(self.module.GatewayError):
                self.module.validate_config(invalid)
        for mutation in ({"objectId": "common"}, {"clientId": "x"}, {"requesterKind": "app"},
                         {"requesterKind": "User"}, {"tenantId": TENANT}, {"synthetic": True}):
            invalid = project_config()
            invalid["projects"][0]["allowedCallers"][0].update(mutation)
            with self.subTest(mutation=mutation), self.assertRaises(self.module.GatewayError):
                self.module.validate_config(invalid)
        for name in ("objectId", "clientId", "requesterKind"):
            invalid = project_config()
            invalid["projects"][0]["allowedCallers"][0].pop(name)
            with self.subTest(missing=name), self.assertRaises(self.module.GatewayError):
                self.module.validate_config(invalid)

    def test_duplicate_projects_and_normalized_caller_tuples_fail_and_lists_are_capped(self):
        invalid = project_config()
        invalid["projects"].append(copy.deepcopy(invalid["projects"][0]))
        with self.assertRaises(self.module.GatewayError):
            self.module.validate_config(invalid)
        invalid = project_config()
        duplicate = copy.deepcopy(invalid["projects"][0]["allowedCallers"][0])
        duplicate["objectId"] = duplicate["objectId"].upper()
        invalid["projects"][0]["allowedCallers"].append(duplicate)
        with self.assertRaises(self.module.GatewayError):
            self.module.validate_config(invalid)
        def callers(count):
            return [{"objectId": f"{index:08x}-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
                     "clientId": "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb", "requesterKind": "user"}
                    for index in range(count)]
        for project_count, caller_count in ((101, 1), (1, 101), (11, 100)):
            invalid = {**config(), "projects": [
                {"projectId": f"p-{i}", "costCenterId": "cost", "synthetic": False,
                 "allowedCallers": callers(caller_count)} for i in range(project_count)]}
            with self.subTest(projects=project_count, callers=caller_count), self.assertRaises(self.module.GatewayError):
                self.module.validate_config(invalid)
        valid = project_config()
        valid["projects"][1]["allowedCallers"] = copy.deepcopy(valid["projects"][0]["allowedCallers"])
        self.assertEqual(len(self.module.validate_config(valid)["projects"]), 2)

    def test_upgrade_preserves_legacy_identity_backend_retry_and_other_policies(self):
        for with_headers in (False, True):
            original = legacy_policy(self.module, with_headers)
            before = ET.fromstring(original)
            upgraded = self.module.build_policy(original, project_config())
            root = ET.fromstring(upgraded)
            self.assertEqual([self.module._element_signature(n) for n in list(root.find("inbound"))[:3]],
                             [self.module._element_signature(n) for n in list(before.find("inbound"))[:3]])
            self.assertEqual(self.module._element_signature(root.find("backend")),
                             self.module._element_signature(before.find("backend")))
            self.assertEqual([self.module._element_signature(n) for n in list(root.find("inbound"))[4:]],
                             [self.module._element_signature(n) for n in list(before.find("inbound"))[3:]])
            self.assertEqual(list(root.find("inbound"))[3].get("id"), "aifactory-finops-project-inbound-v1")
            self.assertEqual(self.module.build_policy(upgraded, project_config()), upgraded)
            encoded = xml_response(upgraded)["properties"]["value"]
            decoded = self.module.build_policy(encoded, project_config(), "xml")
            self.assertEqual(self.module._element_signature(ET.fromstring(decoded)),
                             self.module._element_signature(root))
        reordered = project_config()
        reordered["projects"].reverse()
        self.assertEqual(self.module.build_policy(upgraded, reordered), upgraded)

    def test_optional_header_and_exact_validation_precede_authorization_and_trace(self):
        root = ET.fromstring(self.module.build_policy(POLICY, project_config()))
        project = root.find("inbound/choose[@id='aifactory-finops-project-inbound-v1']")
        self.assertIsNotNone(project)
        when = project.find("when")
        self.assertEqual(when.get("condition"), '@(context.Request.Headers.ContainsKey("x-aifactory-project-id"))')
        self.assertIsNone(project.find("otherwise"))
        children = list(when)
        self.assertEqual([child.tag for child in children], ["choose", "set-variable", "choose", "trace"])
        malformed = children[0].find("when")
        expression = malformed.get("condition")
        self.assertIn('context.Request.Headers["x-aifactory-project-id"]', expression)
        self.assertIn("values.Length != 1", expression)
        pattern = re.search(r'Regex.IsMatch\(values\[0\], @"([^"]+)"\)', expression).group(1)
        self.assertEqual(pattern, r"\A[a-z0-9][a-z0-9._-]{0,63}\z")
        python_pattern = pattern.replace(r"\z", r"\Z")
        for values in ([], ["research-agent", "research-agent"], ["a,b"], [""], ["UPPER"],
                       ["a\n"], [" a"], ["a "], ["a" * 65]):
            self.assertTrue(len(values) != 1 or re.search(python_pattern, values[0]) is None)
        self.assertIsNotNone(re.search(python_pattern, "a-_.0"))
        for guard, code in ((malformed, "400"), (children[2].find("when"), "403")):
            response = guard.find("return-response")
            self.assertEqual(response.find("set-status").get("code"), code)
            self.assertEqual(response.findtext("set-header[@name='x-aifactory-request-id']/value"),
                             "@(context.RequestId.ToString())")
        self.assertEqual(children[1].get("name"), "aifactory-finops-project")
        self.assertIn('String.IsNullOrEmpty((string)context.Variables["aifactory-finops-project"])',
                      children[2].find("when").get("condition"))

    def test_authorization_and_project_metadata_are_from_exact_validated_tuple_and_server_mapping(self):
        root = ET.fromstring(self.module.build_policy(POLICY, project_config()))
        expression = root.find(".//set-variable[@name='aifactory-finops-project']").get("value")
        self.assertIn('(Jwt)context.Variables["aifactory-finops-principal"]', expression)
        for claim in ('"oid"', '"tid"', '"appid"', '"azp"', '"scp"', '"idtyp"', '"roles"'):
            self.assertIn(claim, expression)
        self.assertIn('String.IsNullOrEmpty(azp) ? appid : azp', expression)
        self.assertIn('tid != "' + TENANT + '"', expression)
        self.assertIn('delegated ? "user" : "serviceprincipal"', expression)
        for project in project_config()["projects"]:
            self.assertIn('projectId == "' + project["projectId"] + '"', expression)
            caller = project["allowedCallers"][0]
            exact = (f'(oid.Equals("{caller["objectId"]}", StringComparison.OrdinalIgnoreCase) && '
                     f'client.Equals("{caller["clientId"]}", StringComparison.OrdinalIgnoreCase) && '
                     f'kind == "{caller["requesterKind"]}")')
            self.assertIn(exact, expression)
            for key, value in (("project_id", project["projectId"]), ("cost_center_id", project["costCenterId"]),
                               ("synthetic", project["synthetic"])):
                self.assertIn(f'project["{key}"] = {json.dumps(value)};', expression)
        for key in ("schema", "gateway_resource_id", "api_id", "correlation_id", "project_id",
                    "cost_center_id", "project_validated", "synthetic"):
            self.assertIn('project["' + key + '"]', expression)
        self.assertIn('project["schema"] = "aifactory.ai-gateway.project/v1";', expression)
        self.assertIn('project["project_validated"] = true;', expression)
        self.assertIn('project["correlation_id"] = context.RequestId.ToString();', expression)
        self.assertNotIn(GATEWAY, expression)
        self.assertIn("String.Concat(", expression)
        trace = root.find(".//trace[@source='aifactory.ai-gateway.project']")
        self.assertEqual(trace.findtext("message"), "aifactory.ai-gateway.project")
        self.assertEqual(trace.find("metadata").get("name"), "finopsProject")
        self.assertEqual(trace.find("metadata").get("value"), '@((string)context.Variables["aifactory-finops-project"])')
        for forbidden in ("AsJwt", "Request.Body", "Request.Url", "ClientIp", "cost-center", "x-aifactory-synthetic"):
            self.assertNotIn(forbidden, expression)
        self.assertEqual(expression.count("Request.Headers"), 1)

    def test_multiple_caller_bindings_are_or_of_complete_tuples_not_independent_claim_lists(self):
        target = project_config()
        second = copy.deepcopy(target["projects"][1]["allowedCallers"][0])
        target["projects"][0]["allowedCallers"].append(second)
        first = self.module.build_policy(POLICY, target)
        expression = ET.fromstring(first).find(".//set-variable[@name='aifactory-finops-project']").get("value")
        allowed = target["projects"][0]["allowedCallers"]
        tuples = [f'(oid.Equals("{caller["objectId"]}", StringComparison.OrdinalIgnoreCase) && '
                  f'client.Equals("{caller["clientId"]}", StringComparison.OrdinalIgnoreCase) && '
                  f'kind == "{caller["requesterKind"]}")' for caller in allowed]
        self.assertIn('if (projectId == "research-agent" && (' + " || ".join(tuples) + ")) {", expression)
        target["projects"][0]["allowedCallers"].reverse()
        self.assertEqual(self.module.build_policy(first, target), first)

    def test_no_project_config_rejects_all_supplied_tags_without_attribution(self):
        for target in (config(), {**config(), "projects": []}):
            root = ET.fromstring(self.module.build_policy(POLICY, target))
            expression = root.find(".//set-variable[@name='aifactory-finops-project']").get("value")
            self.assertEqual(expression, '@("")')
            self.assertEqual(root.find(".//choose[@id='aifactory-finops-project-inbound-v1']/when/choose[2]/when/return-response/set-status").get("code"), "403")
            self.assertIsNone(root.find(".//trace[@source='aifactory.ai-gateway.project']"))

    def test_authoritative_project_header_only_after_authorization_and_correlation_is_last(self):
        root = ET.fromstring(self.module.build_policy(POLICY, project_config()))
        for section, suffix in (("outbound", "outbound"), ("on-error", "error")):
            choose = root.find(f"{section}/choose[@id='aifactory-finops-project-{suffix}-v1']")
            self.assertIsNotNone(choose)
            condition = choose.find("when").get("condition")
            self.assertIn('context.Variables.ContainsKey("aifactory-finops-project")', condition)
            self.assertIn('!String.IsNullOrEmpty((string)context.Variables["aifactory-finops-project"])', condition)
            header = choose.find("when/set-header")
            self.assertEqual(header.attrib, {"name": "x-aifactory-project-id", "exists-action": "override"})
            self.assertIn('["project_id"]', header.findtext("value"))
            self.assertNotIn("Request.Headers", ET.tostring(choose, encoding="unicode"))
            self.assertEqual(choose.find("otherwise/set-header").attrib,
                             {"name": "x-aifactory-project-id", "exists-action": "delete"})
            self.assertIs(list(root.find(section))[-2], choose)
            self.assertEqual(list(root.find(section))[-1].get("name"), "x-aifactory-request-id")

    def test_project_ownership_conflicts_unknown_ids_and_configuration_drift_fail_closed(self):
        managed = self.module.build_policy(POLICY, project_config())
        for mutation in ("partial", "duplicate", "moved", "changed", "foreign-header", "unknown-id",
                         "foreign-variable", "foreign-reference", "foreign-source", "missing-identity"):
            root = ET.fromstring(managed)
            inbound = root.find("inbound")
            node = inbound.find("choose[@id='aifactory-finops-project-inbound-v1']")
            if mutation == "partial":
                inbound.remove(node)
            elif mutation == "duplicate":
                inbound.append(copy.deepcopy(node))
            elif mutation == "moved":
                inbound.remove(node)
                inbound.append(node)
            elif mutation == "changed":
                node.find("when").set("condition", "@(true)")
            elif mutation == "foreign-header":
                ET.SubElement(root.find("outbound"), "set-header", {"name": "X-AIFACTORY-PROJECT-ID"})
            elif mutation == "unknown-id":
                ET.SubElement(inbound, "choose", {"id": "aifactory-finops-project-unknown-v9"})
            elif mutation == "foreign-variable":
                ET.SubElement(inbound, "set-variable", {"name": "aifactory-finops-project", "value": "forged"})
            elif mutation == "foreign-reference":
                ET.SubElement(inbound, "set-body").text = '@((string)context.Variables["aifactory-finops-project"])'
            elif mutation == "foreign-source":
                ET.SubElement(inbound, "trace", {"source": "aifactory.ai-gateway.project"})
            else:
                for identity in list(inbound)[:3]:
                    inbound.remove(identity)
            with self.subTest(mutation=mutation), self.assertRaises(self.module.GatewayError):
                self.module.build_policy(ET.tostring(root, encoding="unicode"), project_config())
        for change in (None, "costCenterId", "synthetic", "allowedCallers"):
            target = project_config()
            if change is None:
                target.pop("projects")
            elif change == "synthetic":
                target["projects"][0][change] = True
            elif change == "allowedCallers":
                target["projects"][0][change][0]["objectId"] = TENANT
            else:
                target["projects"][0][change] = "changed"
            with self.subTest(change=change), self.assertRaises(self.module.GatewayError):
                self.module.build_policy(managed, target)


class ProjectMigrationTests(unittest.TestCase):
    def setUp(self):
        self.module = load()

    def assert_nonproject_policies_equal(self, before, after):
        for root in (before, after):
            for section in ("inbound", "outbound", "on-error"):
                parent = root.find(section)
                for node in list(parent):
                    if node.get("id") in self.module.PROJECT_POLICY_IDS:
                        parent.remove(node)
        self.assertEqual(self.module._element_signature(before), self.module._element_signature(after))

    def test_explicit_previous_config_changes_only_project_nodes_and_retries_are_noops(self):
        previous = project_config()
        original = self.module.build_policy(POLICY, previous)
        for change in ("caller", "cost-center", "new-project", "synthetic"):
            target = copy.deepcopy(previous)
            if change == "caller":
                target["projects"][0]["allowedCallers"].append({
                    "objectId": TENANT, "clientId": SUB, "requesterKind": "user"})
            elif change == "cost-center":
                target["projects"][0]["costCenterId"] = "reviewed-new-center"
            elif change == "new-project":
                extra = copy.deepcopy(target["projects"][0])
                extra["projectId"] = "new-reviewed-project"
                target["projects"].append(extra)
            else:
                target["projects"][0]["synthetic"] = True
            with self.subTest(change=change):
                with self.assertRaises(self.module.GatewayError):
                    self.module.build_policy(original, target)
                migrated = self.module.build_policy(original, target, previous_config=previous)
                self.assertEqual(migrated, self.module.build_policy(POLICY, target))
                self.assert_nonproject_policies_equal(ET.fromstring(original), ET.fromstring(migrated))
                self.assertEqual(self.module.build_policy(migrated, target, previous_config=previous), migrated)
                self.assertEqual(self.module.build_policy(original, previous, previous_config=previous), original)
                encoded = xml_response(original)["properties"]["value"]
                from_xml = self.module.build_policy(encoded, target, "xml", previous_config=previous)
                self.assertEqual(self.module._element_signature(ET.fromstring(from_xml)),
                                 self.module._element_signature(ET.fromstring(migrated)))

    def test_wrong_previous_mapping_or_tampered_current_ownership_cannot_be_adopted(self):
        previous = project_config()
        original = self.module.build_policy(POLICY, previous)
        target = copy.deepcopy(previous)
        target["projects"][0]["costCenterId"] = "reviewed-new-center"
        for fault in ("wrong-previous", "missing-previous-projects", "partial", "tampered", "unowned"):
            reviewed = copy.deepcopy(previous)
            current = original
            if fault == "wrong-previous":
                reviewed["projects"][0]["allowedCallers"][0]["clientId"] = TENANT
            elif fault == "missing-previous-projects":
                reviewed.pop("projects")
            elif fault == "partial":
                root = ET.fromstring(current)
                root.find("outbound").remove(root.find("outbound/choose"))
                current = ET.tostring(root, encoding="unicode")
            elif fault == "tampered":
                current = current.replace('source="aifactory.ai-gateway.project"', 'source="foreign"')
            else:
                current = POLICY
            with self.subTest(fault=fault), self.assertRaises(self.module.GatewayError):
                self.module.build_policy(current, target, previous_config=reviewed)
        with self.assertRaises(self.module.GatewayError):
            self.module.build_policy(legacy_policy(self.module), target, previous_config=previous)

    def test_previous_config_cannot_change_any_scope_auth_or_collection_settings(self):
        previous = project_config()
        for key, value in (
                ("gatewayResourceId", GATEWAY + "-other"), ("workspaceResourceId", WORKSPACE + "-other"),
                ("tenantId", SUB), ("apiIds", ["model-api"]), ("apiIds", ["model-api", "project-model", "extra"]),
                ("audiences", ["other-audience"]), ("audiences", config()["audiences"] + ["extra-audience"]),
                ("monitorSettingName", "aifactory-other")):
            target = {**copy.deepcopy(previous), key: value}
            arm = FakeArm(self.module)
            with self.subTest(key=key, value=value), self.assertRaises(self.module.GatewayError):
                self.module.run(target, apply=True, client=arm, previous_config=previous)
            self.assertEqual(arm.calls, [])
        target = project_config()
        with self.assertRaises(self.module.GatewayError):
            self.module.build_policy(POLICY, target, previous_config={})

    def test_reviewed_empty_mapping_can_upgrade_and_explicit_clear_retains_deny_guards(self):
        for original in (legacy_policy(self.module), self.module.build_policy(POLICY, config())):
            migrated = self.module.build_policy(original, project_config(), previous_config=config())
            self.assertEqual(self.module._element_signature(ET.fromstring(migrated)),
                             self.module._element_signature(ET.fromstring(self.module.build_policy(POLICY, project_config()))))
        original = self.module.build_policy(POLICY, project_config())
        cleared = self.module.build_policy(original, config(), previous_config=project_config())
        root = ET.fromstring(cleared)
        self.assertIsNotNone(root.find("inbound/choose[@id='aifactory-finops-project-inbound-v1']"))
        self.assertIsNone(root.find(".//trace[@source='aifactory.ai-gateway.project']"))
        self.assertEqual(root.find(".//set-variable[@name='aifactory-finops-project']").get("value"), '@("")')
        self.assert_nonproject_policies_equal(ET.fromstring(original), root)
        self.assertEqual(self.module.build_policy(cleared, config(), previous_config=project_config()), cleared)

    def test_cli_loads_reviewed_previous_config_with_strict_json_and_passes_it_to_runner(self):
        documents = {"target.json": json.dumps(project_config()), "previous.json": json.dumps(config())}
        def read(path, **kwargs):
            self.assertEqual(kwargs["encoding"], "utf-8-sig")
            return documents[str(path)]
        with patch.object(Path, "read_text", read), patch.object(self.module, "run", return_value={}) as run:
            self.assertEqual(self.module.main(["plan", "--config", "target.json",
                                              "--previous-config", "previous.json"]), 0)
        run.assert_called_once_with(project_config(), apply=False, previous_config=config())
        documents["previous.json"] = '{"projects": [], "projects": []}'
        with patch.object(Path, "read_text", read), patch.object(self.module, "run") as run, patch("sys.stderr"):
            self.assertEqual(self.module.main(["apply", "--config", "target.json",
                                              "--previous-config", "previous.json"]), 1)
            run.assert_not_called()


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

    def test_project_upgrade_plan_apply_etags_xml_readback_and_idempotence(self):
        arm = self.installed_collection()
        for api in config()["apiIds"]:
            path = GATEWAY + f"/apis/{api}/policies/policy"
            arm.resources[path] = xml_response(legacy_policy(self.module))
        plan = self.module.run(project_config(), client=arm)
        self.assertEqual(plan["changes"], [
            {"resourceId": GATEWAY + f"/apis/{api}/policies/policy", "kind": "policy"}
            for api in config()["apiIds"]])
        self.assertFalse(any(call[0] == "PUT" for call in arm.calls))
        request = arm.request
        def xml_readback(method, resource_id, version, **kwargs):
            document, etag = request(method, resource_id, version, **kwargs)
            if (method == "GET" and resource_id.endswith("/policies/policy") and
                    document["properties"]["format"] == "rawxml"):
                return xml_response(document["properties"]["value"]), etag
            return document, etag
        arm.request = xml_readback
        result = self.module.run(project_config(), apply=True, client=arm)
        self.assertTrue(result["verified"])
        writes = [call for call in arm.calls if call[0] == "PUT"]
        self.assertEqual(len(writes), 2)
        self.assertTrue(all(call[3] == {"If-Match": '"original"'} for call in writes))
        self.assertNotIn("allowedCallers", json.dumps(result))
        self.assertNotIn("engineering-42", json.dumps(result))
        arm.calls.clear()
        self.assertEqual(self.module.run(project_config(), apply=True, client=arm)["changes"], [])
        self.assertFalse(any(call[0] == "PUT" for call in arm.calls))

    def test_project_drift_is_detected_during_plan_and_apply_before_any_writes(self):
        for apply in (False, True):
            for fault in ("policy", "config", "optional-removed"):
                arm = self.installed_collection()
                for api in config()["apiIds"]:
                    path = GATEWAY + f"/apis/{api}/policies/policy"
                    arm.resources[path]["properties"]["value"] = self.module.build_policy(POLICY, project_config())
                target = project_config()
                if fault == "policy":
                    path = GATEWAY + "/apis/project-model/policies/policy"
                    arm.resources[path]["properties"]["value"] = arm.resources[path]["properties"]["value"].replace(
                        'source="aifactory.ai-gateway.project"', 'source="unowned"')
                elif fault == "config":
                    target["projects"][0]["synthetic"] = True
                else:
                    target.pop("projects")
                with self.subTest(apply=apply, fault=fault), self.assertRaises(self.module.GatewayError):
                    self.module.run(target, apply=apply, client=arm)
                self.assertFalse(any(call[0] == "PUT" for call in arm.calls))

    def test_reviewed_project_migration_preflights_every_api_and_uses_existing_policy_etags_only(self):
        previous = project_config()
        target = copy.deepcopy(previous)
        target["projects"][0]["costCenterId"] = "reviewed-new-center"
        target["projects"][1]["allowedCallers"].append({
            "objectId": TENANT, "clientId": SUB, "requesterKind": "user"})
        extra = copy.deepcopy(target["projects"][1])
        extra["projectId"] = "third-reviewed-project"
        target["projects"].append(extra)
        for tampered in (False, True):
            arm = self.installed_collection()
            for api in config()["apiIds"]:
                path = GATEWAY + f"/apis/{api}/policies/policy"
                arm.resources[path] = xml_response(self.module.build_policy(POLICY, previous))
            second = GATEWAY + "/apis/project-model/policies/policy"
            if tampered:
                arm.resources[second]["properties"]["value"] = arm.resources[second]["properties"]["value"].replace(
                    'source="aifactory.ai-gateway.project"', 'source="foreign"')
                for apply in (False, True):
                    with self.assertRaises(self.module.GatewayError):
                        self.module.run(target, apply=apply, client=arm, previous_config=previous)
                    self.assertFalse(any(call[0] == "PUT" for call in arm.calls))
                continue
            plan = self.module.run(target, client=arm, previous_config=previous)
            self.assertEqual(plan["changes"], [
                {"resourceId": GATEWAY + f"/apis/{api}/policies/policy", "kind": "policy"}
                for api in config()["apiIds"]])
            self.assertFalse(any(call[0] == "PUT" for call in arm.calls))
            self.module.run(target, apply=True, client=arm, previous_config=previous)
            writes = [call for call in arm.calls if call[0] == "PUT"]
            self.assertEqual(len(writes), 2)
            self.assertTrue(all(call[3] == {"If-Match": '"original"'} for call in writes))
            self.assertTrue(all(call[1].endswith("/policies/policy") for call in writes))
            arm.calls.clear()
            self.assertEqual(self.module.run(target, apply=True, client=arm, previous_config=previous)["changes"], [])
            self.assertFalse(any(call[0] == "PUT" for call in arm.calls))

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
            root = ET.fromstring(legacy_policy(self.module, with_headers=False))
            identity[path] = [self.module._element_signature(n) for n in root.find("inbound")]
            arm.resources[path] = xml_response(ET.tostring(root, encoding="unicode"))
        result = self.module.run(config(), apply=True, client=arm)
        self.assertEqual({change["resourceId"] for change in result["changes"]}, set(identity))
        writes = [call for call in arm.calls if call[0] == "PUT"]
        self.assertEqual(len(writes), 2)
        for call in writes:
            self.assertEqual(call[3], {"If-Match": '"original"'})
            root = ET.fromstring(call[2]["properties"]["value"])
            self.assertEqual([self.module._element_signature(n) for n in root.find("inbound")
                              if n.get("id") != "aifactory-finops-project-inbound-v1"], identity[call[1]])
            self.assertEqual(len(root.findall("./*/set-header[@name='x-aifactory-request-id']")), 2)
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
