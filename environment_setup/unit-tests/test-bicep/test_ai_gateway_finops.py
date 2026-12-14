"""Credential-free contracts for the log-based AI gateway FinOps workbook."""
import copy
from decimal import Decimal
import importlib.util
import json
from pathlib import Path
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[3]
FINOPS = ROOT / "environment_setup/aifactory/bicep/copy_to_local_settings/automation/coreteam/finops"
GATEWAY = "/subscriptions/11111111-1111-1111-1111-111111111111/resourceGroups/common/providers/Microsoft.ApiManagement/service/gateway"
COMPONENT = "/subscriptions/11111111-1111-1111-1111-111111111111/resourceGroups/apps/providers/Microsoft.Insights/components/app"
FOUNDRY = "/subscriptions/11111111-1111-1111-1111-111111111111/resourceGroups/ai/providers/Microsoft.CognitiveServices/accounts/foundry"
TENANT = "22222222-2222-2222-2222-222222222222"
OBJECT = "33333333-3333-3333-3333-333333333333"
CLIENT = "44444444-4444-4444-4444-444444444444"
CORRELATION = "55555555-5555-5555-5555-555555555555"
CONTAINER = "/subscriptions/11111111-1111-1111-1111-111111111111/resourceGroups/common/providers/Microsoft.ContainerInstance/containerGroups/kong"
EDGE = "66666666-6666-4666-8666-666666666666"


def load_helper():
    spec = importlib.util.spec_from_file_location("ai_gateway_finops", FINOPS / "ai_gateway_finops.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def config():
    return {
        "applications": [{
            "gatewayResourceId": GATEWAY, "apimSubscriptionId": "consumer-17",
            "applicationId": "app-17", "teamId": "team-3",
        }],
        "trustedTelemetryResourceIds": [COMPONENT],
        "rates": [{
            "gatewayResourceId": GATEWAY, "backendHost": "example.openai.azure.com",
            "deployment": "deployment-a", "model": "model-version-a",
            "validFrom": "2026-01-01T00:00:00Z", "validTo": "2027-01-01T00:00:00Z",
            "currency": "USD", "meter": "openai-text-tokens", "billingMode": "consumption",
            "inputPerMillion": 2, "cachedInputPerMillion": 0.5, "outputPerMillion": 6,
        }],
    }


def all_items(items):
    for item in items:
        yield item
        if item.get("type") == 12:
            yield from all_items(item["content"]["items"])


def all_parameters(workbook):
    return [p for item in all_items(workbook["items"]) if item["type"] == 9
            for p in item["content"]["parameters"]]


class FinOpsTests(unittest.TestCase):
    def setUp(self):
        self.module = load_helper()

    def event(self, **overrides):
        kwargs = dict(
            gateway_resource_id=GATEWAY, correlation_id="request-1",
            apim_subscription_id="consumer-17", backend_host="example.openai.azure.com",
            deployment="deployment-a", model="model-version-a", api_kind="chat",
            usage={"prompt_tokens": 1000, "completion_tokens": 100, "total_tokens": 1100,
                   "prompt_tokens_details": {"cached_tokens": 400},
                   "completion_tokens_details": {"reasoning_tokens": 70}},
            completed=True, text_only=True, observed_at="2026-06-01T12:00:00Z",
        )
        kwargs.update(overrides)
        return self.module.make_usage_event(**kwargs)

    def payload(self, **overrides):
        return json.loads(self.event(**overrides)["properties"]["finops"])

    def gateway_config(self):
        return {**config(), "gatewayApis": [{"gatewayResourceId": GATEWAY, "apiIds": ["model-api"]}]}

    def gateway_log(self, **overrides):
        identity = {
            "schema": "aifactory.ai-gateway.identity/v1", "correlation_id": CORRELATION,
            "gateway_resource_id": GATEWAY, "entra_tenant_id": TENANT, "entra_object_id": OBJECT,
            "validated_application_id": CLIENT, "requester_kind": "user", "identity_validated": True,
        }
        return {
            "TimeGenerated": "2026-06-01T12:00:00Z", "_ResourceId": GATEWAY,
            "CorrelationId": CORRELATION, "ApiId": "model-api", "ApimSubscriptionId": "consumer-17",
            "BackendUrl": "https://example.openai.azure.com/path", "ResponseCode": 200,
            "IsRequestSuccess": True, "TraceRecords": [{
                "source": "aifactory.ai-gateway.identity", "message": "aifactory.ai-gateway.identity",
                "metadata": {"finopsIdentity": json.dumps(identity)},
            }], **overrides,
        }

    def project_log(self, **overrides):
        row = self.gateway_log()
        project = {
            "schema": "aifactory.ai-gateway.project/v1", "gateway_resource_id": GATEWAY,
            "api_id": "model-api", "correlation_id": CORRELATION,
            "project_id": "project-a", "cost_center_id": "finance-1",
            "project_validated": True, "synthetic": False, **overrides,
        }
        row["TraceRecords"].append({
            "source": "aifactory.ai-gateway.project", "message": "aifactory.ai-gateway.project",
            "metadata": {"finopsProject": json.dumps(project)},
        })
        return row

    def kong_config(self):
        return {**self.gateway_config(), "kongGateways": [{
            "containerGroupResourceId": CONTAINER, "gatewayResourceId": GATEWAY}]}

    def edge_log(self, **overrides):
        return {"TimeGenerated": "2026-06-01T12:00:00Z", "_ResourceId": CONTAINER,
                "ContainerName_s": "kong-gateway", "Message": json.dumps({"finops": {
                    "schema": "aifactory.ai-gateway.kong-edge/v1", "edge_request_id": EDGE,
                    "gateway_correlation_id": CORRELATION, "response_code": 200,
                    "duration_ms": 12.5, "project_id": "not-authority", **overrides}})}

    def test_project_tags_require_native_identity_scope_and_strict_contract(self):
        audit = self.module.request_audit(self.gateway_config(), gateway_logs=[self.project_log()])
        self.assertEqual((audit[0]["Project"], audit[0]["CostCenter"], audit[0]["Synthetic"]),
                         ("project-a", "finance-1", False))
        invalid = [{"project_validated": "true"}, {"synthetic": "false"}, {"synthetic": None},
                   {"project_id": "UPPER"}, {"project_id": "a" * 65}, {"cost_center_id": "a/b"},
                   {"api_id": "another-api"}, {"correlation_id": OBJECT},
                   {"gateway_resource_id": GATEWAY + "-foreign"}, {"schema": "other"}]
        for override in invalid:
            with self.subTest(override=override):
                row = self.module.request_audit(self.gateway_config(), gateway_logs=[self.project_log(**override)])[0]
                self.assertEqual((row["Project"], row["CostCenter"], row["Synthetic"]), ("Unknown", "Unknown", None))
        no_identity = self.project_log()
        no_identity["TraceRecords"] = no_identity["TraceRecords"][1:]
        split_identity = self.module.request_audit(
            self.gateway_config(), gateway_logs=[self.gateway_log(), no_identity])[0]
        self.assertEqual(split_identity["Project"], "Unknown")
        for row in (no_identity, self.gateway_log(), self.project_log()):
            card = config() if row == self.project_log() else self.gateway_config()
            result = self.module.request_audit(card, gateway_logs=[row])
            self.assertTrue(not result or result[0]["Project"] == "Unknown")

    def test_project_repeated_tags_are_conflict_safe_and_events_cannot_tag(self):
        row = self.project_log()
        row["TraceRecords"].append(copy.deepcopy(row["TraceRecords"][-1]))
        result = self.module.request_audit(self.gateway_config(), gateway_logs=[row, row])
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["Project"], "project-a")
        for other in (self.project_log(project_id="other"), self.project_log(synthetic=True),
                      self.project_log(project_validated=False)):
            result = self.module.request_audit(self.gateway_config(), gateway_logs=[row, other])
            self.assertEqual(result[0]["Project"], "Unknown")
        spoof = {**self.payload(correlation_id=CORRELATION), "project_id": "spoof",
                 "cost_center_id": "spoof", "project_validated": True, "synthetic": False}
        result = self.module.request_audit(self.gateway_config(), events=[
            {"_ResourceId": COMPONENT, "Properties": {"finops": json.dumps(spoof)}}])
        self.assertEqual(result[0]["Project"], "Unknown")

    def test_kong_config_exact_optional_and_unambiguous(self):
        self.assertNotIn("kongGateways", self.module.validate_config(config()))
        normalized = self.module.validate_config(self.kong_config())
        self.assertEqual(normalized["kongGateways"][0]["containerGroupResourceId"], CONTAINER.lower())
        entry = self.kong_config()["kongGateways"][0]
        for entries in (None, {}, [entry, entry], [{**entry, "projectId": "client"}],
                        [{**entry, "containerGroupResourceId": "kong"}],
                        [entry, {**entry, "gatewayResourceId": GATEWAY + "-other"}]):
            with self.subTest(entries=entries), self.assertRaises(ValueError):
                self.module.validate_config({**config(), "kongGateways": entries})

    def test_kong_duplicates_and_retries_never_duplicate_authoritative_usage(self):
        native = {**self.gateway_log(), "PromptTokens": 91, "CompletionTokens": 9, "TotalTokens": 100,
                  "DeploymentName": "deployment-a", "ModelName": "model-version-a", "RequestId": "provider-1"}
        logs = [self.edge_log(), self.edge_log(), self.edge_log(edge_request_id=OBJECT)]
        result = self.module.kong_summary(self.kong_config(), container_logs=logs,
                                          native_logs=[native, native], gateway_logs=[self.project_log()])
        self.assertEqual(len(result["usage"]), 1)
        self.assertEqual(result["usage"][0]["InputTokens"], 91)
        self.assertEqual(result["usage"][0]["Project"], "project-a")
        self.assertEqual(result["usage"][0]["GatewayPath"], "Kong → APIM")
        self.assertEqual(result["coverage"]["LinkedApimRequests"], 1)
        self.assertEqual(result["coverage"]["EdgeRequests"], 2)

    def test_kong_unmatched_invalid_conflicts_and_spoofed_resources_not_priced(self):
        logs = [self.edge_log(gateway_correlation_id=None, response_code=401),
                self.edge_log(edge_request_id=OBJECT, gateway_correlation_id=CLIENT)]
        result = self.module.kong_summary(self.kong_config(), container_logs=logs)
        self.assertEqual(result["usage"], [])
        self.assertEqual(result["coverage"]["UnmatchedEdgeRequests"], 2)
        self.assertEqual(result["coverage"]["FailedEdgeRequests"], 1)
        self.assertTrue(all(row["EstimatedCost"] is None for row in result["edges"]))
        conflict = self.module.kong_summary(self.kong_config(), container_logs=[
            self.edge_log(), self.edge_log(gateway_correlation_id=OBJECT)], gateway_logs=[self.project_log()])
        self.assertEqual(conflict["coverage"]["ConflictingEdgeRequests"], 1)
        self.assertEqual(conflict["coverage"]["LinkedApimRequests"], 0)
        self.assertEqual(conflict["usage"][0]["GatewayPath"], "No verified Kong link")
        spoof = {**self.edge_log(gateway_resource_id=GATEWAY), "_ResourceId": CONTAINER + "-foreign"}
        wrong_name = {**self.edge_log(), "ContainerName_s": "untrusted-container"}
        self.assertEqual(self.module.kong_summary(self.kong_config(), container_logs=[spoof, wrong_name])["edges"], [])
        invalid = self.module.kong_summary(self.kong_config(), container_logs=[
            self.edge_log(response_code="200")], gateway_logs=[self.gateway_log()])
        self.assertEqual(invalid["coverage"]["LinkedApimRequests"], 0)
        self.assertEqual(invalid["coverage"]["InvalidEdgeRequests"], 1)

    def test_kong_legacy_schema_variants_missing_config_and_event_only_link(self):
        legacy = self.edge_log()
        legacy.pop("ContainerName_s")
        modern = {**legacy, "ContainerName": "kong-gateway", "Message_s": legacy.pop("Message")}
        modern.pop("Message", None)
        for row in (self.edge_log(), modern, {**legacy, "Message": self.edge_log()["Message"]}):
            summary = self.module.kong_summary(self.kong_config(), container_logs=[row],
                                               gateway_logs=[self.gateway_log()])
            self.assertEqual(summary["coverage"]["LinkedApimRequests"], 1)
        missing = self.module.kong_summary(config(), container_logs=[self.edge_log()])
        self.assertEqual(missing["coverage"]["Status"], "Not configured")
        empty = self.module.kong_summary(self.kong_config())
        self.assertEqual(empty["coverage"]["Status"], "Unavailable: no trusted edge observations")
        event = {"_ResourceId": COMPONENT, "Properties": {"finops": json.dumps(self.payload(correlation_id=CORRELATION))}}
        summary = self.module.kong_summary(self.kong_config(), container_logs=[self.edge_log()], events=[event])
        self.assertEqual(summary["coverage"]["LinkedApimRequests"], 0)

    def test_kong_payload_resources_projects_and_tokens_are_never_authority(self):
        foreign = self.project_log()
        foreign["_ResourceId"] = GATEWAY + "-foreign"
        spoof = self.edge_log(gateway_resource_id=GATEWAY + "-foreign", project_id="spoof",
                              cost_center_id="spoof", input_tokens=999, estimated_cost=999,
                              prompt="secret request content")
        summary = self.module.kong_summary(self.kong_config(), container_logs=[
            spoof, self.edge_log(project_id="changed")], gateway_logs=[self.project_log()])
        self.assertEqual(summary["coverage"]["EdgeRequests"], 1)
        self.assertEqual(summary["coverage"]["LinkedApimRequests"], 1)
        self.assertEqual(summary["usage"][0]["Project"], "project-a")
        self.assertIsNone(summary["usage"][0]["InputTokens"])
        self.assertNotIn("secret request content", json.dumps(summary))
        card = self.kong_config()
        card["gatewayApis"].append({"gatewayResourceId": GATEWAY + "-foreign", "apiIds": ["model-api"]})
        summary = self.module.kong_summary(card, container_logs=[spoof], gateway_logs=[foreign])
        self.assertEqual(summary["coverage"]["LinkedApimRequests"], 0)
        self.assertEqual(summary["coverage"]["UnmatchedEdgeRequests"], 1)
        bounded = self.module.kong_summary(self.kong_config(), gateway_logs=[self.gateway_log()],
                                           container_logs=[self.edge_log(edge_request_id="server-generated_01")])
        self.assertEqual(bounded["coverage"]["LinkedApimRequests"], 1)

    def test_project_and_kong_workbook_contracts_preserve_billing_and_unknowns(self):
        workbook = self.module.build_workbook()
        parameters = {p["name"]: p for p in all_parameters(workbook)}
        self.assertIn("Project", self.module.GROUPS)
        self.assertIn("Cost center", self.module.GROUPS)
        self.assertEqual(parameters["GatewayPath"]["value"], "All observed")
        self.assertEqual(parameters["TimeRange"]["value"]["durationMs"], 2592000000)
        items = {item["name"]: item for item in all_items(workbook["items"])}
        for name in ("project-totals", "project-hierarchy", "kong-coverage", "kong-unmatched"):
            self.assertIn(name, items)
        hierarchy = items["project-hierarchy"]["content"]
        self.assertEqual(hierarchy["gridSettings"]["hierarchySettings"]["parentColumn"], "ParentId")
        self.assertIn("UnpricedRequests", hierarchy["query"])
        self.assertIn("Currency", hierarchy["query"])
        query = (FINOPS / "ai-gateway-finops.kql").read_text(encoding="utf-8")
        for fragment in ("ContainerInstanceLog_CL", "column_ifexists('Message_s'", "finopsProject",
                         "ProjectInvalid", "ProjectVariants", "KongLinks", "UnfilteredUsage"):
            self.assertIn(fragment, query)
        saved = self.module.build_workbook(self.kong_config())
        next(p for p in all_parameters(saved) if p["name"] == "GatewayPath")["value"] = "Kong → APIM"
        refreshed = self.module.render_workbook(existing=saved)
        self.assertEqual(next(p for p in all_parameters(refreshed) if p["name"] == "GatewayPath")["value"], "Kong → APIM")
        next(p for p in all_parameters(saved) if p["name"] == "GatewayPath")["value"] = "Client-asserted Kong"
        with self.assertRaises(ValueError):
            self.module.render_workbook(existing=saved)

    def test_project_summary_spans_users_once_and_retains_unknown_unpriced_and_currencies(self):
        card = self.kong_config()
        card["rates"][0]["foundryResourceId"] = FOUNDRY
        eur = {**card["rates"][0], "deployment": "deployment-eur", "currency": "EUR"}
        card["rates"].append(eur)
        gateway_logs, events = [], []
        for correlation, principal, deployment in (
                (CORRELATION, OBJECT, "deployment-a"), (OBJECT, CLIENT, "deployment-a"),
                (CLIENT, CLIENT, "deployment-eur"), (TENANT, OBJECT, "unpriced")):
            row = self.project_log(correlation_id=correlation)
            row["CorrelationId"] = correlation
            identity = json.loads(row["TraceRecords"][0]["metadata"]["finopsIdentity"])
            identity.update(correlation_id=correlation, entra_object_id=principal)
            row["TraceRecords"][0]["metadata"]["finopsIdentity"] = json.dumps(identity)
            gateway_logs.append(row)
            event = self.event(correlation_id=correlation, deployment=deployment, identity_validated=True,
                               entra_tenant_id=TENANT, entra_object_id=principal, requester_kind="user")
            events.append({"_ResourceId": COMPONENT, "Properties": event["properties"]})
        events.append(copy.deepcopy(events[0]))
        events.append({"_ResourceId": COMPONENT, "Properties": self.event(
            correlation_id=EDGE, deployment="no-rate")["properties"]})
        result = self.module.summarize_projects(card, gateway_logs=gateway_logs, events=events)
        totals = {(row["Project"], row["Currency"]): row for row in result["totals"]}
        self.assertEqual(totals["project-a", "USD"]["Requests"], 2)
        self.assertEqual(totals["project-a", "USD"]["EstimatedSubtotal"], Decimal("0.004"))
        self.assertEqual(totals["project-a", "EUR"]["EstimatedSubtotal"], Decimal("0.002"))
        self.assertEqual(totals["project-a", "Unpriced"]["UnpricedRequests"], 1)
        self.assertIsNone(totals["project-a", "Unpriced"]["EstimatedSubtotal"])
        self.assertIsNone(totals["Unknown", "Unpriced"]["EstimatedSubtotal"])
        usd_requesters = [row for row in result["tree"] if row["Kind"] == "Requester" and row["Currency"] == "USD"]
        self.assertEqual(len(usd_requesters), 2)
        usd_days = [row for row in result["tree"] if row["Kind"] == "Day" and row["Currency"] == "USD"]
        self.assertEqual(
            (totals["project-a", "USD"]["Requests"], totals["project-a", "USD"]["EstimatedSubtotal"]),
            (sum(row["Requests"] for row in usd_days), sum(row["EstimatedSubtotal"] for row in usd_days)))
        ids = {row["Id"] for row in result["tree"]}
        self.assertTrue(all(not row["ParentId"] or row["ParentId"] in ids for row in result["tree"]))
        linked = self.module.summarize_projects(card, gateway_logs=gateway_logs, events=events,
                                               container_logs=[self.edge_log(), self.edge_log()],
                                               gateway_path="Kong → APIM")
        self.assertEqual(sum(row["Requests"] for row in linked["totals"]), 1)
        self.assertEqual(linked["totals"][0]["EstimatedSubtotal"], Decimal("0.002"))

    def test_project_summary_preserves_incomplete_pricing_and_unknown_cache_categories(self):
        card = self.gateway_config()
        card["rates"][0]["cachedInputPerMillion"] = 2
        usage = {"prompt_tokens": 1000, "completion_tokens": 100, "total_tokens": 1100}
        event = {"_ResourceId": COMPONENT, "Properties": self.event(
            correlation_id=CORRELATION, usage=usage)["properties"]}
        incomplete = {"_ResourceId": COMPONENT, "Properties": self.event(
            correlation_id=OBJECT, completed=False)["properties"]}
        other = self.project_log(correlation_id=OBJECT)
        other["CorrelationId"] = OBJECT
        identity = json.loads(other["TraceRecords"][0]["metadata"]["finopsIdentity"])
        identity["correlation_id"] = OBJECT
        other["TraceRecords"][0]["metadata"]["finopsIdentity"] = json.dumps(identity)
        result = self.module.summarize_projects(card, gateway_logs=[self.project_log(), other],
                                                events=[event, incomplete])
        total = result["totals"][0]
        self.assertEqual(total["Requests"], 2)
        self.assertEqual(total["UnpricedRequests"], 1)
        self.assertEqual(total["UnknownCategoryRequests"], 1)
        self.assertIsNone(total["InputCost"])
        self.assertIsNone(total["CachedInputCost"])
        self.assertEqual(total["EstimatedSubtotal"], Decimal("0.0026"))
        self.assertEqual(len(result["daily"]), 1)
        self.assertEqual(result["daily"][0]["Requests"], 2)
        sampled = self.module.summarize_projects(card, gateway_logs=[self.project_log()],
                                                 events=[{**event, "ItemCount": 2}])
        self.assertIsNone(sampled["totals"][0]["EstimatedSubtotal"])
        self.assertEqual(sampled["totals"][0]["UnpricedRequests"], 1)
        native_only = self.module.summarize_projects(card, gateway_logs=[self.project_log()])
        self.assertIsNone(native_only["totals"][0]["EstimatedSubtotal"])

    def test_project_summary_rejects_native_event_metadata_conflicts_before_pricing(self):
        card = self.gateway_config()
        card["rates"][0]["foundryResourceId"] = FOUNDRY
        native = {**self.gateway_log(), "PromptTokens": 1000, "CompletionTokens": 100, "TotalTokens": 1100,
                  "DeploymentName": "deployment-a", "ModelName": "model-version-a", "RequestId": "provider-1"}
        for override in ({"backend_host": "other.openai.azure.com"},
                         {"apim_subscription_id": "other-consumer"},
                         {"deployment": "other-deployment"}, {"model": "other-model"}):
            event = {"_ResourceId": COMPONENT, "Properties": self.event(
                correlation_id=CORRELATION, foundry_resource_id=FOUNDRY, target_validated=True,
                **override)["properties"]}
            native_logs = [native] if "deployment" in override or "model" in override else []
            with self.subTest(override=override):
                audit = self.module.request_audit(
                    card, gateway_logs=[self.project_log()], native_logs=native_logs, events=[event])
                self.assertFalse(audit[0]["UsageKnown"])
                self.assertTrue(audit[0]["UsageConflict"])
                self.assertIsNone(audit[0]["InputTokens"])
                summary = self.module.summarize_projects(
                    card, gateway_logs=[self.project_log()], native_logs=native_logs, events=[event])
                self.assertEqual(summary["totals"][0]["PricedRequests"], 0)
                self.assertEqual(summary["totals"][0]["UnpricedRequests"], 1)
                self.assertIsNone(summary["totals"][0]["EstimatedSubtotal"])
                self.assertEqual(summary["daily"][0]["FoundryResourceId"], "Unknown")

    def test_synthetic_status_is_explicit_in_every_usage_cost_rollup(self):
        wb = self.module.build_workbook()
        items = {item["name"]: item for item in all_items(wb["items"])}
        for name in ("requester-totals", "requester-daily", "requester-hierarchy", "breakdown",
                     "cost-by-currency", "cost-trend", "token-trend", "gaps"):
            query = items[name]["content"]["query"].split("let ProjectLeaves = materialize(", 1)[-1]
            suffix = query.split(");", 1)[-1]
            with self.subTest(name=name):
                self.assertIn("Synthetic", suffix)
        hierarchy = items["requester-hierarchy"]["content"]["query"]
        self.assertIn("pack_array(RequesterKey, Currency, Synthetic)", hierarchy)
        self.assertIn("UnknownSyntheticRequests", items["coverage"]["content"]["query"])
        self.assertIn("UnknownProjectRequests", items["requester-coverage"]["content"]["query"])
        row = self.project_log(synthetic=True)
        other = self.project_log(synthetic=False, correlation_id=OBJECT)
        other["CorrelationId"] = OBJECT
        identity = json.loads(other["TraceRecords"][0]["metadata"]["finopsIdentity"])
        identity["correlation_id"] = OBJECT
        other["TraceRecords"][0]["metadata"]["finopsIdentity"] = json.dumps(identity)
        summary = self.module.summarize_projects(self.gateway_config(), gateway_logs=[row, other])
        self.assertEqual(len(summary["totals"]), 2)
        self.assertEqual({value["Synthetic"] for value in summary["totals"]}, {True, False})

    def test_gateway_api_configuration_is_optional_exact_and_bounded(self):
        self.assertNotIn("gatewayApis", self.module.validate_config(config()))
        normalized = self.module.validate_config(self.gateway_config())
        self.assertEqual(normalized["gatewayApis"][0]["gatewayResourceId"], GATEWAY.lower())
        for value in (None, {}, [{"gatewayResourceId": "gateway", "apiIds": ["api"]}],
                      [{"gatewayResourceId": GATEWAY, "apiIds": "api"}],
                      [{"gatewayResourceId": GATEWAY, "apiIds": ["' | union secrets"]}],
                      [{"gatewayResourceId": GATEWAY, "apiIds": ["a" * 257]}],
                      [{"gatewayResourceId": GATEWAY, "apiIds": ["api"], "trustAll": True}]):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.module.validate_config({**config(), "gatewayApis": value})
        duplicate = self.gateway_config()
        duplicate["gatewayApis"].append(copy.deepcopy(duplicate["gatewayApis"][0]))
        with self.assertRaises(ValueError):
            self.module.validate_config(duplicate)

    def test_gateway_identity_requires_native_scope_and_validated_claims(self):
        row = self.gateway_log()
        self.assertEqual(self.module.gateway_identity(row, self.gateway_config())["entra_object_id"], OBJECT)
        self.assertEqual(self.module.gateway_identity(row, config()), {})
        for overrides in ({"_ResourceId": GATEWAY + "-foreign"}, {"ApiId": "other-api"},
                          {"CorrelationId": OBJECT}):
            self.assertEqual(self.module.gateway_identity({**row, **overrides}, self.gateway_config()), {})
        for override in ({"identity_validated": "true"}, {"identity_validated": False},
                         {"entra_tenant_id": "workspace-tenant"}, {"entra_object_id": ""},
                         {"requester_kind": "owner"}, {"validated_application_id": "arbitrary-app"},
                         {"gateway_resource_id": GATEWAY + "-foreign"}, {"correlation_id": OBJECT}):
            candidate = copy.deepcopy(row)
            trace = candidate["TraceRecords"][0]
            trace["metadata"]["finopsIdentity"] = json.dumps({
                **json.loads(trace["metadata"]["finopsIdentity"]), **override})
            with self.subTest(override=override):
                self.assertEqual(self.module.gateway_identity(candidate, self.gateway_config()), {})

    def test_gateway_identity_deduplicates_but_rejects_conflicting_or_client_claims(self):
        row = self.gateway_log()
        row["TraceRecords"].append(copy.deepcopy(row["TraceRecords"][0]))
        self.assertEqual(self.module.gateway_identity(row, self.gateway_config())["entra_object_id"], OBJECT)
        row["TraceRecords"][1]["metadata"]["finopsIdentity"] = json.dumps({
            **json.loads(row["TraceRecords"][1]["metadata"]["finopsIdentity"]), "entra_object_id": CLIENT})
        self.assertEqual(self.module.gateway_identity(row, self.gateway_config()), {})
        spoof = self.gateway_log(TraceRecords=[])
        spoof["RequestHeaders"] = {"finopsIdentity": json.dumps({"entra_object_id": OBJECT})}
        self.assertEqual(self.module.gateway_identity(spoof, self.gateway_config()), {})
        spoof = self.gateway_log()
        spoof["TraceRecords"][0]["source"] = "client"
        self.assertEqual(self.module.gateway_identity(spoof, self.gateway_config()), {})

    def test_request_audit_retains_gateway_rejections_and_unknown_usage(self):
        rejected = self.gateway_log(ResponseCode=401, IsRequestSuccess=False, TraceRecords=[])
        audit = self.module.request_audit(self.gateway_config(), gateway_logs=[rejected, rejected])
        self.assertEqual(len(audit), 1)
        self.assertEqual(audit[0]["RequestStatus"], "error")
        self.assertEqual(audit[0]["RequesterKind"], "unknown")
        self.assertIsNone(audit[0]["InputTokens"])
        self.assertEqual(self.module.request_audit(config(), gateway_logs=[rejected]), [])
        self.assertEqual(self.module.request_audit(self.gateway_config(), gateway_logs=[
            self.gateway_log(ApiId="not-a-model-api")]), [])

    def test_kql_tuple_variants_are_serialized_before_set_aggregation(self):
        query = (FINOPS / "ai-gateway-finops.kql").read_text(encoding="utf-8")
        for variant in ("NativeUsageVariants", "IdentityVariants", "GatewayVariants", "ProjectVariants", "EdgeVariants"):
            with self.subTest(variant=variant):
                self.assertRegex(query, rf"{variant}=make_set(?:_if)?\(tostring\(pack_array\(")
                self.assertIn(f"parse_json(tostring({variant}[0]))", query)
                self.assertNotRegex(query, rf"{variant}\[0\]\[\d+\]")
        self.assertNotRegex(query, r"make_set(?:_if)?\(pack_array\(")

    def test_gateway_six_observations_keep_status_and_single_identity_without_tokens(self):
        successful = self.gateway_log()
        rejected = [self.gateway_log(
            CorrelationId=f"55555555-5555-5555-5555-{index:012d}",
            ResponseCode=401, IsRequestSuccess=False, TraceRecords=[]) for index in range(5)]
        audit = self.module.request_audit(self.gateway_config(), gateway_logs=[
            successful, copy.deepcopy(successful), *rejected])
        self.assertEqual(len(audit), 6)
        self.assertEqual(sum(row["HasGatewayIdentity"] for row in audit), 1)
        self.assertEqual(sum(row["RequesterKind"] != "unknown" for row in audit), 1)
        self.assertEqual(sum(row["ResponseCode"] == 401 for row in audit), 5)
        self.assertEqual(sum(row["RequestStatus"] == "error" for row in audit), 5)
        self.assertEqual(sum(row["RequestStatus"] == "success" for row in audit), 1)
        self.assertTrue(all(row["ApiId"] == "model-api" for row in audit))
        self.assertTrue(all(row["InputTokens"] is None and not row["HasEvent"] for row in audit))

    def test_identity_metadata_never_replaces_native_usage(self):
        native = {**self.gateway_log(), "PromptTokens": 91, "CompletionTokens": 9, "TotalTokens": 100,
                  "DeploymentName": "deployment-a", "ModelName": "model-version-a", "RequestId": "provider-1"}
        audit = self.module.request_audit(self.gateway_config(), native_logs=[native, native],
                                         gateway_logs=[self.gateway_log()])
        self.assertEqual(len(audit), 1)
        self.assertEqual(audit[0]["InputTokens"], 91)
        self.assertEqual(audit[0]["OutputTokens"], 9)
        self.assertEqual(audit[0]["RequesterKind"], "user")
        self.assertEqual(audit[0]["ValidatedApplication"], CLIENT)
        self.assertIsNone(audit[0]["CachedInputTokens"])
        self.assertFalse(audit[0]["HasEvent"])
        other = self.gateway_log(_ResourceId=GATEWAY + "-other")
        card = self.gateway_config()
        card["gatewayApis"].append({"gatewayResourceId": GATEWAY + "-other", "apiIds": ["model-api"]})
        self.assertEqual(len(self.module.request_audit(card, gateway_logs=[self.gateway_log(), other])), 2)

    def test_conflicting_native_copies_or_trace_variants_never_invent_usage_or_identity(self):
        native = {**self.gateway_log(), "PromptTokens": 91, "CompletionTokens": 9, "TotalTokens": 100,
                  "DeploymentName": "deployment-a", "ModelName": "model-version-a", "RequestId": "provider-1"}
        audit = self.module.request_audit(self.gateway_config(), native_logs=[
            native, {**native, "PromptTokens": 90, "TotalTokens": 99}])
        self.assertEqual(len(audit), 1)
        self.assertIsNone(audit[0]["InputTokens"])
        row = self.gateway_log()
        invalid = copy.deepcopy(row)
        invalid["TraceRecords"][0]["metadata"]["finopsIdentity"] = "{}"
        audit = self.module.request_audit(self.gateway_config(), gateway_logs=[row, invalid])
        self.assertEqual(audit[0]["RequesterKind"], "unknown")
        self.assertFalse(audit[0]["HasGatewayIdentity"])

    def test_audit_excludes_start_and_preserves_attempt_and_nontext_provider_usage(self):
        event = {**self.payload(gateway_resource_id=None, apim_subscription_id="",
                               foundry_resource_id=FOUNDRY, target_validated=True, completed=False),
                 "phase": "end", "attempt": 2, "outcome": "incomplete", "api_kind": "realtime",
                 "provider_request_id": "provider-2",
                 "provider_usage": {"input_tokens": 15, "input_tokens_details": {"audio_tokens": 12},
                                    "prompt": "must not display"}}
        raw = {"_ResourceId": COMPONENT, "Properties": {"finops": json.dumps(event)}}
        start = {**raw, "Properties": {"finops": json.dumps({**event, "phase": "start"})}}
        audit = self.module.request_audit(config(), events=[start, raw, raw])
        self.assertEqual(len(audit), 1)
        self.assertEqual(audit[0]["Attempt"], 2)
        self.assertEqual(audit[0]["Outcome"], "incomplete")
        self.assertEqual(audit[0]["Source"], "Foundry")
        self.assertEqual(audit[0]["ProviderUsage"]["input_tokens_details"]["audio_tokens"], 12)
        self.assertNotIn("prompt", audit[0]["ProviderUsage"])
        self.assertIsNone(audit[0]["InputTokens"])
        self.assertEqual(self.module.request_audit(config(), events=[{**raw, "_ResourceId": COMPONENT + "-other"}]), [])

    def test_start_or_failed_final_event_is_not_priced_and_http_200_does_not_hide_failure(self):
        payload = self.payload()
        for mutation in ({"phase": "start"}, {"phase": "end", "outcome": "error"}):
            with self.subTest(mutation=mutation):
                self.assertIsNone(self.module.estimate_cost({**payload, **mutation}, config())["amount"])
        self.assertEqual(self.module.summarize_requesters([{**payload, "phase": "start"}], config())["totals"], [])
        failed = {**payload, "phase": "end", "outcome": "error", "correlation_id": CORRELATION}
        audit = self.module.request_audit(self.gateway_config(), gateway_logs=[self.gateway_log()],
                                         events=[{"_ResourceId": COMPONENT, "Properties": {"finops": json.dumps(failed)}}])
        self.assertEqual(audit[0]["RequestStatus"], "error")
        self.assertIsNone(audit[0]["InputTokens"])

    def test_workbook_request_audit_and_coverage_separate_identity_from_usage(self):
        sections = {item["name"]: item["content"] for item in all_items(self.module.build_workbook()["items"])}
        for name in ("requester-audit", "usage-request-audit"):
            self.assertIn(name, sections)
            for field in ("RequestStatus", "Outcome", "Attempt", "ValidatedApplication", "ProviderUsage"):
                self.assertIn(field, sections[name]["query"])
        self.assertIn("NativeIdentityRequests", sections["requester-coverage"]["query"])
        self.assertIn("TrustedAppEvents", sections["requester-coverage"]["query"])
        query = (FINOPS / "ai-gateway-finops.kql").read_text(encoding="utf-8")
        self.assertIn("TrustedGatewayApis", query)
        self.assertIn("GatewayIdentity", query)
        self.assertIn("isempty(tostring(E.phase)) or tostring(E.phase) == 'end'", query)
        self.assertIn("HasNative or HasEvent or GatewayAuditAllowed", query)

    def test_static_workbook_is_current_and_has_no_resource_bindings(self):
        path = FINOPS / "ai-gateway-finops.workbook.json"
        workbook = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(workbook, self.module.build_workbook())
        self.assertEqual(workbook["version"], "Notebook/1.0")
        self.assertEqual(workbook["fallbackResourceIds"], ["Azure Monitor"])
        self.assertNotIn(GATEWAY, json.dumps(workbook))
        params = {p["name"]: p for p in all_parameters(workbook)}
        self.assertEqual(params["Workspaces"]["type"], 5)
        self.assertTrue(params["Workspaces"]["multiSelect"])
        self.assertIn("microsoft.operationalinsights/workspaces", params["Workspaces"]["query"])
        self.assertEqual(params["Workspaces"]["queryType"], 1)
        self.assertIn("Resources", params["Workspaces"]["query"])
        self.assertEqual(params["TimeRange"]["value"]["durationMs"], 2592000000)
        self.assertTrue(params["Configuration"]["typeSettings"]["multiLineText"])
        self.assertEqual(json.loads(params["Configuration"]["value"])["rates"], [])
        groups = {v["value"] for v in json.loads(params["GroupBy"]["jsonData"])}
        self.assertEqual(groups, {"Project", "Cost center", "Application", "APIM subscription",
                                  "User", "Team", "Deployment", "Model", "Day"})
        queries = [item["content"] for item in all_items(workbook["items"])
                   if item["type"] == 3 and item["content"].get("queryType") == 0]
        self.assertGreaterEqual(len(queries), 4)
        for content in queries:
            self.assertEqual(content["crossComponentResources"], ["{Workspaces}"])
            self.assertEqual(content["timeContextFromParameter"], "TimeRange")
            self.assertIn("base64_decode_tostring('{Configuration:base64}')", content["query"])
            self.assertNotIn("{Configuration}", content["query"])
            self.assertEqual(content["resourceType"], "microsoft.operationalinsights/workspaces")

    def test_generated_workbook_includes_independent_live_billing_drilldown(self):
        workbook = self.module.build_workbook()
        parameters = {p["name"]: p for p in all_parameters(workbook)}
        self.assertIn("BillingSubscription", parameters)
        self.assertIn("BillingResource", parameters)
        billing = next(item for item in all_items(workbook["items"]) if item["name"] == "billing-deployments")
        self.assertEqual(billing["content"]["queryType"], 8)
        endpoint = json.loads(next(p["query"] for p in all_parameters(workbook)
                                   if p["name"] == "BillingData_billing_deployments"))
        self.assertEqual(endpoint["method"], "POST")
        self.assertEqual(json.loads(endpoint["data"])["type"], "ActualCost")
        self.assertNotIn("{Workspaces}", json.dumps(billing))
        names = [item["name"] for item in all_items(workbook["items"])]
        self.assertLess(names.index("billing-heading"), names.index("requester-totals"))

    def test_billing_tag_config_is_optional_exact_and_bounded(self):
        self.assertNotIn("billingTagKey", self.module.validate_config(config()))
        for key in ("A", "Tag_1.a-b", "Z" * 64):
            with self.subTest(key=key):
                card = {**config(), "billingTagKey": key}
                self.assertEqual(self.module.validate_config(card)["billingTagKey"], key)
        for key in (None, True, 1, [], {}, "", "1tag", "_tag", "tag ", "tag\n", "Täg",
                    "a" * 65, "a/b", "{BillingResource}", "DePloyment", "PROJECT", "Agent.Name", "AIFProjectID"):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "billingTagKey"):
                self.module.validate_config({**config(), "billingTagKey": key})

    def test_custom_billing_tag_survives_refresh_without_changing_deployment_or_estimates(self):
        original = self.module.build_workbook(self.kong_config())
        params = {p["name"]: p for p in all_parameters(original)}
        self.assertNotIn("billingTagKey", json.loads(params["Configuration"]["value"]))
        key = "Finance.CC_1-Org"
        card = {**self.kong_config(), "billingTagKey": key}
        workbook = self.module.build_workbook(card)
        saved = {p["name"]: p for p in all_parameters(workbook)}
        self.assertEqual(json.loads(saved["Configuration"]["value"]), self.module.validate_config(card))
        source = saved["BillingData_billing_tags"]
        body = json.loads(json.loads(source["query"])["data"])
        self.assertEqual(body["dataset"]["grouping"], [{"type": "TagKey", "name": key}])
        self.assertEqual(saved["BillingData_billing_deployments"], params["BillingData_billing_deployments"])
        items = {i["name"]: i["content"] for i in all_items(workbook["items"])}
        self.assertIn(key, items["billing-tag-details"]["loadButtonText"])
        self.assertIn(key, items["billing-tags"]["title"])
        for item in original["items"]:
            if item["name"] in ("requester-view", "usage-view"):
                self.assertEqual(items[item["name"]], item["content"])
        source["value"] = '{"rows":[["STALE COST"]]}'
        self.assertEqual(self.module.render_workbook(existing=json.dumps(workbook)), self.module.build_workbook(card))
        saved["Configuration"]["value"] = json.dumps({**card, "billingTagKey": "Project"})
        with self.assertRaisesRegex(ValueError, "billingTagKey"):
            self.module.render_workbook(existing=workbook)

    def test_query_resource_pickers_follow_native_serialized_contract(self):
        parameters = all_parameters(self.module.build_workbook())
        for parameter in parameters:
            self.assertEqual(parameter["version"], "KqlParameterItem/1.0")
            if parameter["type"] == 5:
                self.assertNotIn("resourceTypeFilter", parameter["typeSettings"])

    def test_billing_selection_is_preserved_and_validated(self):
        workbook = self.module.build_workbook()
        parameters = {p["name"]: p for p in all_parameters(workbook)}
        subscription = "11111111-1111-1111-1111-111111111111"
        resource = f"/subscriptions/{subscription}/resourceGroups/apps/providers/Microsoft.CognitiveServices/accounts/foundry"
        parameters["BillingSubscription"]["value"] = subscription
        parameters["BillingResource"]["value"] = resource
        rendered = self.module.render_workbook(existing=workbook)
        saved = {p["name"]: p for p in all_parameters(rendered)}
        self.assertEqual(saved["BillingSubscription"]["value"], subscription)
        self.assertEqual(saved["BillingResource"]["value"], resource)
        for name in ("BillingSubscription", "BillingResource"):
            bad = copy.deepcopy(workbook)
            next(p for p in all_parameters(bad) if p["name"] == name)["value"] = "'bad\""
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.module.render_workbook(existing=bad)

    def test_queries_reduce_chunks_and_join_cardinality_before_pricing(self):
        query = (FINOPS / "ai-gateway-finops.kql").read_text(encoding="utf-8")
        for token in ("ApiManagementGatewayLlmLog", "ApiManagementGatewayLogs",
                      "AppEvents", "AppTraces", "datatable(",
                      "make_set_if", "NativeUsageVariants", "GatewayVariants",
                      "EventVariants", "RateMatches", "ApplicationMatches",
                      "leftouter", "fullouter", "real(null)",
                      "MissingCacheSplit", "UsageConflict", "TrustedSources"):
            self.assertIn(token, query)
        for forbidden in ("RequestMessages", "ResponseMessages", "RequestHeaders",
                          "ResponseHeaders", "CallerIpAddress", "best_effort", "customMetrics",
                          "sum(PromptTokens)", "sum(CompletionTokens)", "UserId"):
            self.assertNotIn(forbidden, query)
        self.assertIn("union isfuzzy=true", query)
        self.assertIn("CachedInputTokens", query)
        self.assertIn("InputTokens - CachedInputTokens", query)
        self.assertEqual(query.count("CorrelationId=tolower(CorrelationId)"), 2)
        self.assertIn("CorrelationId=tolower(tostring(E.correlation_id))", query)

    def test_workspace_resource_graph_picker_has_independent_subscription_scope(self):
        workbook = self.module.build_workbook()
        workspace = next(p for p in all_parameters(workbook) if p["name"] == "Workspaces")
        self.assertEqual(workspace["queryType"], 1)
        self.assertEqual(workspace["crossComponentResources"], ["value::all"])
        self.assertNotIn("{Workspaces}", workspace["crossComponentResources"])
        selected = "/subscriptions/11111111-1111-1111-1111-111111111111/resourceGroups/common/providers/Microsoft.OperationalInsights/workspaces/logs"
        workspace["value"] = [selected]
        rendered = self.module.render_workbook(existing=workbook)
        restored = next(p for p in all_parameters(rendered) if p["name"] == "Workspaces")
        self.assertEqual(restored["value"], [selected])
        self.assertEqual(restored["crossComponentResources"], ["value::all"])
        for item in all_items(rendered["items"]):
            if item["type"] == 3 and item["content"].get("queryType") == 0:
                self.assertEqual(item["content"]["crossComponentResources"], ["{Workspaces}"])
                self.assertIn("noDataMessage", item["content"])

    def test_gateway_correlation_ids_are_case_normalized(self):
        self.assertEqual(self.payload(correlation_id="AABBCCDD-0000-1111-2222-1234567890AB")["correlation_id"],
                         "aabbccdd-0000-1111-2222-1234567890ab")

    def test_cache_subset_and_reasoning_are_not_double_counted(self):
        payload = self.payload()
        self.assertEqual(payload["input_tokens"], 1000)
        self.assertEqual(payload["output_tokens"], 100)
        estimate = self.module.estimate_cost(payload, config())
        self.assertEqual(str(estimate["amount"]), "0.002")
        self.assertEqual(estimate["currency"], "USD")

    def test_fractional_rates_accept_kusto_dynamic_double_type(self):
        query = (FINOPS / "ai-gateway-finops.kql").read_text(encoding="utf-8")
        for field in ("inputPerMillion", "cachedInputPerMillion", "outputPerMillion"):
            self.assertIn(f"gettype(R.{field}) in ('long', 'double')", query)

    def test_separate_cost_categories_add_to_subtotal_without_reasoning_double_count(self):
        estimate = self.module.estimate_cost(self.payload(), config())
        self.assertEqual(estimate["input_cost"], Decimal("0.0012"))
        self.assertEqual(estimate["cached_input_cost"], Decimal("0.0002"))
        self.assertEqual(estimate["output_cost"], Decimal("0.0006"))
        self.assertEqual(estimate["combined_input_cost"], Decimal("0.0014"))
        self.assertEqual(sum(estimate[key] for key in ("input_cost", "cached_input_cost", "output_cost")),
                         estimate["amount"])

    def test_equal_rates_allow_subtotal_but_never_invent_cache_categories(self):
        card = config()
        card["rates"][0]["cachedInputPerMillion"] = 2
        estimate = self.module.estimate_cost(self.payload(usage={
            "prompt_tokens": 1000, "completion_tokens": 100, "total_tokens": 1100}), card)
        self.assertEqual(estimate["amount"], Decimal("0.0026"))
        self.assertEqual(estimate["combined_input_cost"], Decimal("0.002"))
        self.assertIsNone(estimate["input_cost"])
        self.assertIsNone(estimate["cached_input_cost"])
        self.assertEqual(estimate["category_coverage"], "Unknown cache split")

    def test_entra_identity_is_explicit_validated_tid_oid_kind_not_email(self):
        payload = self.payload(entra_tenant_id=TENANT, entra_object_id=OBJECT,
                               requester_kind="user", identity_validated=True)
        identity = self.module.requester_identity(payload)
        self.assertEqual(identity["kind"], "user")
        self.assertIn(TENANT, identity["key"])
        self.assertIn(OBJECT, identity["key"])
        self.assertEqual(payload["user_id"], "")
        for overrides in (
            {"entra_tenant_id": TENANT},
            {"entra_object_id": OBJECT},
            {"entra_tenant_id": TENANT, "entra_object_id": OBJECT},
            {"entra_tenant_id": TENANT, "entra_object_id": OBJECT, "requester_kind": "user"},
            {"entra_tenant_id": "someone@example.com", "entra_object_id": OBJECT,
             "requester_kind": "user", "identity_validated": True},
            {"entra_tenant_id": TENANT, "entra_object_id": OBJECT,
             "requester_kind": "managed-identity-owner", "identity_validated": True},
        ):
            with self.subTest(overrides=overrides), self.assertRaises(ValueError):
                self.event(**overrides)

    def test_entra_namespace_separates_tenant_and_principal_kind(self):
        base = dict(entra_tenant_id=TENANT, entra_object_id=OBJECT,
                    requester_kind="user", identity_validated=True)
        first = self.module.requester_identity(self.payload(**base))
        service = self.module.requester_identity(self.payload(**{**base, "requester_kind": "serviceprincipal"}))
        tenant = self.module.requester_identity(self.payload(**{**base, "entra_tenant_id": OBJECT}))
        self.assertEqual(len({first["key"], service["key"], tenant["key"]}), 3)
        for broken in ({"identity_validated": False}, {"entra_object_id": ""}, {"requester_kind": ""}):
            payload = {**self.payload(**base), **broken}
            self.assertEqual(self.module.requester_identity(payload)["kind"], "unknown")

    def test_pseudonyms_remain_gateway_scoped_and_v1_payloads_work(self):
        kwargs = dict(authenticated_subject="private subject", pseudonym_key=b"k" * 32,
                      identity_validated=True)
        first = self.payload(**kwargs)
        second = self.payload(**kwargs, gateway_resource_id=GATEWAY + "-two")
        self.assertNotEqual(first["user_id"], second["user_id"])
        second["user_id"] = first["user_id"]
        self.assertNotEqual(self.module.requester_identity(first)["key"],
                            self.module.requester_identity(second)["key"])
        legacy = {key: value for key, value in first.items()
                  if key not in {"identity_validated", "requester_kind", "entra_tenant_id", "entra_object_id",
                                 "foundry_resource_id", "target_validated"}}
        self.assertEqual(self.module.requester_identity(legacy)["key"],
                         self.module.requester_identity(first)["key"])
        self.assertEqual(self.module.estimate_cost(legacy, config())["amount"], Decimal("0.002"))

    def test_foundry_target_requires_trusted_producer_or_reviewed_exact_mapping(self):
        unknown = self.module.estimate_cost(self.payload(), config())
        self.assertEqual(unknown["foundry_resource_id"], "Unknown")
        with self.assertRaises(ValueError):
            self.event(foundry_resource_id=FOUNDRY)
        with self.assertRaises(ValueError):
            self.event(foundry_resource_id=GATEWAY, target_validated=True)
        direct_target = self.payload(foundry_resource_id=FOUNDRY, target_validated=True)
        self.assertEqual(self.module.estimate_cost(direct_target, config())["foundry_resource_id"], FOUNDRY.lower())
        card = config()
        card["rates"][0]["foundryResourceId"] = FOUNDRY
        self.assertEqual(self.module.estimate_cost(self.payload(), card)["foundry_resource_id"], FOUNDRY.lower())
        conflict = self.module.estimate_cost(
            self.payload(foundry_resource_id=FOUNDRY + "-other", target_validated=True), card)
        self.assertIsNone(conflict["amount"])
        self.assertEqual(conflict["foundry_resource_id"], "Unknown")

    def test_direct_foundry_usage_is_not_disguised_as_apim(self):
        payload = self.payload(gateway_resource_id=None, apim_subscription_id="",
                               foundry_resource_id=FOUNDRY, target_validated=True)
        self.assertEqual(payload["gateway_resource_id"], "")
        card = config()
        card["rates"][0].pop("gatewayResourceId")
        card["rates"][0]["foundryResourceId"] = FOUNDRY
        self.assertEqual(self.module.estimate_cost(payload, card)["amount"], Decimal("0.002"))
        self.assertIsNone(self.module.estimate_cost(self.payload(), card)["amount"])
        with self.assertRaises(ValueError):
            self.event(gateway_resource_id=None)
        with self.assertRaises(ValueError):
            self.event(gateway_resource_id=None, foundry_resource_id=FOUNDRY,
                       target_validated=True, apim_subscription_id="not-an-apim-call")
        for invalid_gateway in (False, 0, []):
            with self.subTest(gateway=invalid_gateway), self.assertRaises(ValueError):
                self.event(gateway_resource_id=invalid_gateway, foundry_resource_id=FOUNDRY,
                           target_validated=True, apim_subscription_id="")

    def test_new_rate_contract_is_optional_and_validated(self):
        original = config()
        self.assertEqual(set(self.module.validate_config(original)["rates"][0]), set(original["rates"][0]))
        for change in ({"foundryResourceId": GATEWAY}, {"gatewayResourceId": ""},
                       {"foundryResourceId": FOUNDRY, "unreviewed": True}):
            card = config()
            card["rates"][0].update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.module.validate_config(card)
        card = config()
        card["rates"][0]["foundryResourceId"] = FOUNDRY
        second = copy.deepcopy(card["rates"][0])
        second["foundryResourceId"] = FOUNDRY + "-other"
        card["rates"].append(second)
        with self.assertRaises(ValueError):
            self.module.validate_config(card)

    def test_scoped_pseudonyms_never_become_cross_gateway_totals(self):
        card = config()
        second_rate = copy.deepcopy(card["rates"][0])
        second_rate["gatewayResourceId"] = GATEWAY + "-two"
        card["rates"].append(second_rate)
        first = self.payload(authenticated_subject="private subject", pseudonym_key=b"k" * 32,
                             identity_validated=True)
        second = {**first, "gateway_resource_id": (GATEWAY + "-two").lower()}
        totals = self.module.summarize_requesters([first, second], card)["totals"]
        self.assertEqual(len(totals), 2)
        self.assertTrue(all(row["Requests"] == 1 for row in totals))
        self.assertEqual(len({row["RequesterKey"] for row in totals}), 2)

    def test_hierarchy_identifiers_roundtrip_scopes_and_delimiters(self):
        card = config()
        card["rates"][0]["deployment"] = "name|with:delimiters,\"and quotes\""
        payload = self.payload(deployment=card["rates"][0]["deployment"])
        tree = self.module.summarize_requesters([payload], card)["tree"]
        self.assertEqual(len(tree), 4)
        for row in tree:
            parts = json.loads(row["Id"])
            if row["ParentId"]:
                self.assertEqual(json.loads(row["ParentId"]), parts[:-1])
        self.assertEqual(next(row["Name"] for row in tree if row["Kind"] == "Deployment"),
                         card["rates"][0]["deployment"])

    def test_requester_hierarchy_deduplicates_and_rolls_up_leaves_once(self):
        card = config()
        card["rates"][0]["foundryResourceId"] = FOUNDRY
        second_rate = copy.deepcopy(card["rates"][0])
        second_rate.update(gatewayResourceId=GATEWAY + "-two", foundryResourceId=FOUNDRY + "-two")
        card["rates"].append(second_rate)
        identity = dict(entra_tenant_id=TENANT, entra_object_id=OBJECT,
                        requester_kind="user", identity_validated=True)
        first = self.payload(**identity)
        second = self.payload(**identity, gateway_resource_id=GATEWAY + "-two",
                              observed_at="2026-06-02T12:00:00Z")
        summary = self.module.summarize_requesters([first, copy.deepcopy(first), second], card)
        self.assertEqual(len(summary["totals"]), 1)
        self.assertEqual(summary["totals"][0]["Requests"], 2)
        self.assertEqual(summary["totals"][0]["EstimatedSubtotal"], Decimal("0.004"))
        self.assertEqual(len(summary["daily"]), 2)
        tree = summary["tree"]
        self.assertEqual(len(tree), 7)
        self.assertEqual(len({row["Id"] for row in tree}), len(tree))
        self.assertEqual(sum(row["EstimatedSubtotal"] for row in tree if row["Kind"] == "Day"),
                         summary["totals"][0]["EstimatedSubtotal"])
        for parent in (row for row in tree if row["Kind"] != "Day"):
            children = [row for row in tree if row["ParentId"] == parent["Id"]]
            self.assertEqual(sum(row["EstimatedSubtotal"] for row in children), parent["EstimatedSubtotal"])

    def test_requester_summary_keeps_currencies_unknowns_and_missing_categories(self):
        card = config()
        card["rates"][0]["cachedInputPerMillion"] = 2
        second = copy.deepcopy(card["rates"][0])
        second.update(gatewayResourceId=GATEWAY + "-two", currency="EUR")
        card["rates"].append(second)
        identity = dict(entra_tenant_id=TENANT, entra_object_id=OBJECT,
                        requester_kind="user", identity_validated=True)
        rows = [self.payload(**identity),
                self.payload(**identity, correlation_id="request-2", usage={
                    "prompt_tokens": 1000, "completion_tokens": 100, "total_tokens": 1100}),
                self.payload(**identity, gateway_resource_id=GATEWAY + "-two"),
                self.payload(**identity, correlation_id="request-3", model="not-reviewed")]
        summary = self.module.summarize_requesters(rows, card)
        self.assertEqual({row["Currency"] for row in summary["totals"]}, {"USD", "EUR", "Unpriced"})
        usd = next(row for row in summary["totals"] if row["Currency"] == "USD")
        self.assertEqual(usd["EstimatedSubtotal"], Decimal("0.0052"))
        self.assertIsNone(usd["InputCost"])
        self.assertIsNone(usd["CachedInputCost"])
        self.assertEqual(usd["UnknownCategoryRequests"], 1)
        self.assertEqual(sum(row["UnpricedRequests"] for row in summary["totals"]), 1)
        self.assertTrue(all(row["FoundryResourceId"] == "Unknown" for row in summary["daily"]))

    def test_conflicting_copies_are_not_arbitrarily_assigned_or_charged(self):
        first = self.payload()
        conflicting = {**first, "user_id": "b" * 64}
        summary = self.module.summarize_requesters([first, conflicting], config())
        self.assertEqual(len(summary["totals"]), 1)
        self.assertEqual(summary["totals"][0]["RequesterKind"], "unknown")
        self.assertEqual(summary["totals"][0]["Requests"], 1)
        self.assertEqual(summary["totals"][0]["UnpricedRequests"], 1)
        self.assertIsNone(summary["totals"][0]["EstimatedSubtotal"])

    def test_requester_workbook_has_native_tree_and_explicit_no_data_coverage(self):
        workbook = self.module.build_workbook()
        sections = {item["name"]: item["content"] for item in all_items(workbook["items"])}
        for name in ("requester-coverage", "requester-totals", "requester-daily",
                     "requester-daily-trend", "requester-hierarchy"):
            self.assertIn(name, sections)
        tree = sections["requester-hierarchy"]
        self.assertEqual(tree["visualization"], "table")
        self.assertEqual(tree["gridSettings"]["hierarchySettings"], {
            "treeType": 0, "idColumn": "Id", "parentColumn": "ParentId",
            "expanderColumn": "Name", "expandTopLevel": True})
        for column in ("InputCost", "OutputCost", "CachedInputCost", "EstimatedSubtotal", "UnpricedRequests"):
            self.assertIn(column, tree["query"])
        self.assertIn("pack_array", tree["query"])
        self.assertIn("Collection not configured", sections["requester-coverage"]["query"])
        self.assertIn("not an invoice", sections["overview"]["json"])

    def test_responses_usage_supported(self):
        payload = self.payload(api_kind="responses", usage={
            "input_tokens": 1000, "output_tokens": 100, "total_tokens": 1100,
            "input_tokens_details": {"cached_tokens": 400},
            "output_tokens_details": {"reasoning_tokens": 70},
        })
        self.assertEqual(self.module.estimate_cost(payload, config())["amount"],
                         self.module.estimate_cost(self.payload(), config())["amount"])

    def test_missing_cache_is_unknown_not_zero_unless_rates_identical(self):
        usage = {"prompt_tokens": 1000, "completion_tokens": 100, "total_tokens": 1100}
        payload = self.payload(usage=usage)
        self.assertIsNone(payload["cached_input_tokens"])
        self.assertIsNone(self.module.estimate_cost(payload, config())["amount"])
        uniform = config()
        uniform["rates"][0]["cachedInputPerMillion"] = 2
        self.assertEqual(str(self.module.estimate_cost(payload, uniform)["amount"]), "0.0026")

    def test_partial_stream_does_not_become_zero(self):
        payload = self.payload(completed=False, usage=None)
        self.assertFalse(payload["usage_complete"])
        self.assertIsNone(payload["input_tokens"])
        self.assertIsNone(self.module.estimate_cost(payload, config())["amount"])

    def test_pool_backend_may_be_resolved_only_by_correlated_gateway_log(self):
        payload = self.payload(backend_host="")
        self.assertEqual(payload["backend_host"], "")
        self.assertIsNone(self.module.estimate_cost(payload, config())["amount"])

    def test_missing_rate_wrong_model_and_exclusive_valid_to(self):
        for payload, card in [
            (self.payload(), {"applications": [], "rates": [], "trustedTelemetryResourceIds": []}),
            (self.payload(model="model-other"), config()),
            (self.payload(observed_at="2027-01-01T00:00:00Z"), config()),
            (self.payload(backend_host="other.openai.azure.com"), config()),
        ]:
            self.assertIsNone(self.module.estimate_cost(payload, card)["amount"])

    def test_invalid_usage_and_nontext_are_never_priced(self):
        usages = [
            {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 11},
            {"prompt_tokens": -1, "completion_tokens": 2, "total_tokens": 1},
            {"prompt_tokens": True, "completion_tokens": 2, "total_tokens": 3},
            {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12,
             "prompt_tokens_details": {"cached_tokens": 11}},
            {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12,
             "prompt_tokens_details": {"audio_tokens": 1}},
            {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12,
             "prompt_tokens_details": []},
        ]
        for usage in usages:
            with self.subTest(usage=usage):
                payload = self.payload(usage=usage)
                self.assertIsNone(self.module.estimate_cost(payload, config())["amount"])
        self.assertIsNone(self.module.estimate_cost(self.payload(text_only=False), config())["amount"])

    def test_metadata_only_pseudonymous_end_user_contract(self):
        event = self.event(authenticated_subject="tenant-1:opaque-object-1",
                           pseudonym_key=b"k" * 32, identity_validated=True,
                           validated_application_id="validated-app-1")
        payload = json.loads(event["properties"]["finops"])
        self.assertEqual(len(payload["user_id"]), 64)
        self.assertNotIn("tenant-1:opaque-object-1", json.dumps(event))
        self.assertNotIn("k" * 32, json.dumps(event))
        self.assertEqual(payload["validated_application_id"], "validated-app-1")
        self.assertEqual(payload["user_id"], self.payload(
            authenticated_subject="tenant-1:opaque-object-1", pseudonym_key=b"k" * 32,
            identity_validated=True, validated_application_id="validated-app-1")["user_id"])
        self.assertEqual(self.payload()["user_id"], "")
        with self.assertRaises(ValueError):
            self.event(authenticated_subject="caller-header", pseudonym_key=b"k" * 32)
        with self.assertRaises(ValueError):
            self.event(identity_validated=True, authenticated_subject="subject", pseudonym_key=b"short")

    def test_producer_does_not_emit_input_payload_or_unknown_keys(self):
        usage = {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12,
                 "messages": "PRIVATE PROMPT", "api_key": "SECRET"}
        serialized = json.dumps(self.event(usage=usage))
        self.assertNotIn("PRIVATE PROMPT", serialized)
        self.assertNotIn("SECRET", serialized)
        self.assertNotIn("messages", serialized)

    def test_emit_uses_existing_logger_no_exporter_or_network_setup(self):
        class Logger:
            def info(self, message, *, extra):
                self.message, self.extra = message, extra
        logger = Logger()
        self.module.emit_usage_event(logger, self.event())
        self.assertEqual(logger.extra["microsoft.custom_event.name"], self.module.EVENT_NAME)
        self.assertIn("finops", logger.extra)

    def test_reject_ambiguous_mappings_overlapping_rates_and_ptu(self):
        for mutation in ("duplicate-map", "overlap", "ptu", "currency", "negative", "nan", "date"):
            card = config()
            if mutation == "duplicate-map":
                card["applications"].append(copy.deepcopy(card["applications"][0]))
            elif mutation == "overlap":
                card["rates"].append(copy.deepcopy(card["rates"][0]))
            elif mutation == "ptu":
                card["rates"][0]["billingMode"] = "PTU"
            elif mutation == "currency":
                card["rates"][0]["currency"] = "usd"
            elif mutation == "negative":
                card["rates"][0]["inputPerMillion"] = -1
            elif mutation == "nan":
                card["rates"][0]["inputPerMillion"] = float("nan")
            else:
                card["rates"][0]["validTo"] = card["rates"][0]["validFrom"]
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                self.module.validate_config(card)

    def test_nonoverlapping_rate_changes_and_multiple_currencies_supported(self):
        card = config()
        future = copy.deepcopy(card["rates"][0])
        future.update(validFrom="2027-01-01T00:00:00Z", validTo="2028-01-01T00:00:00Z", currency="EUR")
        card["rates"].append(future)
        self.module.validate_config(card)
        self.assertEqual(self.module.estimate_cost(
            self.payload(observed_at="2027-01-01T00:00:00Z"), card)["currency"], "EUR")
        query = (FINOPS / "ai-gateway-finops.kql").read_text(encoding="utf-8")
        self.assertIn("Currency", query)
        workbook = self.module.build_workbook(card)
        costs = next(i["content"]["query"] for i in all_items(workbook["items"]) if i["name"] == "cost-by-currency")
        self.assertIn("by Currency", costs)

    def test_generated_configuration_is_not_interpolated_into_kql(self):
        card = config()
        card["applications"][0]["applicationId"] = "app'\\\n| union secrets //"
        workbook = self.module.build_workbook(card)
        for item in all_items(workbook["items"]):
            if item["type"] == 3:
                self.assertNotIn(card["applications"][0]["applicationId"], item["content"]["query"])

    def test_redeployment_preserves_saved_configuration_without_explicit_file(self):
        existing = self.module.build_workbook(config())
        parameters = {p["name"]: p for p in all_parameters(existing)}
        parameters["GroupBy"]["value"] = "User"
        parameters["TimeRange"]["value"] = {"durationMs": 86400000}
        parameters["Workspaces"]["value"] = [
            "/subscriptions/11111111-1111-1111-1111-111111111111/resourceGroups/common/providers/Microsoft.OperationalInsights/workspaces/logs"
        ]
        rendered = self.module.render_workbook(existing_serialized_data=json.dumps(existing))
        self.assertEqual(rendered, existing)
        self.assertEqual(self.module.render_workbook(), self.module.build_workbook())

    def test_integration_keyword_aliases_accept_parsed_or_serialized_existing(self):
        existing = self.module.build_workbook(config())
        self.assertEqual(self.module.render_workbook(config=None, existing=existing), existing)
        self.assertEqual(self.module.render_workbook(config=None, existing=json.dumps(existing)), existing)
        self.assertEqual(self.module.render_workbook(config=self.module.EMPTY_CONFIG, existing=existing),
                         self.module.build_workbook())
        with self.assertRaises(ValueError):
            self.module.render_workbook(configuration=config(), config=config())
        with self.assertRaises(ValueError):
            self.module.render_workbook(existing=existing, existing_serialized_data=json.dumps(existing))

    def test_saved_resource_time_and_group_parameters_are_validated(self):
        for name, value in [
            ("Workspaces", ["' | union secret"]),
            ("Workspaces", COMPONENT),
            ("TimeRange", {"durationMs": -1}),
            ("TimeRange", {"startTime": "2026-06-02T00:00:00Z", "endTime": "2026-06-01T00:00:00Z"}),
            ("GroupBy", "injected group"),
        ]:
            existing = self.module.build_workbook(config())
            next(p for p in all_parameters(existing)
                 if p["name"] == name)["value"] = value
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.module.render_workbook(existing_serialized_data=json.dumps(existing))

    def test_explicit_config_is_authoritative_even_when_empty(self):
        existing = json.dumps(self.module.build_workbook(config()))
        rendered = self.module.render_workbook(
            configuration=self.module.EMPTY_CONFIG, existing_serialized_data=existing)
        self.assertEqual(rendered, self.module.build_workbook())
        self.assertEqual(self.module.render_workbook(
            configuration=config(), existing_serialized_data="malformed legacy content"),
            self.module.build_workbook(config()))

    def test_existing_missing_invalid_or_duplicate_configuration_fails_closed(self):
        existing = self.module.build_workbook(config())
        missing = copy.deepcopy(existing)
        for item in all_items(missing["items"]):
            if item["type"] == 9:
                item["content"]["parameters"] = [p for p in item["content"]["parameters"] if p["name"] != "Configuration"]
        duplicate = copy.deepcopy(existing)
        duplicate["items"].append(copy.deepcopy(duplicate["items"][1]))
        invalid = copy.deepcopy(existing)
        parameter = next(p for p in all_parameters(invalid)
                         if p["name"] == "Configuration")
        parameter["value"] = '{"applications":[],"applications":[],"rates":[],"trustedTelemetryResourceIds":[]}'
        null_value = copy.deepcopy(existing)
        next(p for p in all_parameters(null_value)
             if p["name"] == "Configuration")["value"] = "null"
        for content in ("", "not-json", "null", json.dumps(missing), json.dumps(duplicate),
                        json.dumps(invalid), json.dumps(null_value)):
            with self.subTest(content=content[:40]), self.assertRaises(ValueError):
                self.module.render_workbook(existing_serialized_data=content)

    def test_load_config_rejects_duplicate_json_keys(self):
        with patch.object(Path, "read_text", return_value=json.dumps(config())) as read:
            self.assertEqual(self.module.load_config("reviewed.json"), self.module.validate_config(config()))
            read.assert_called_once_with(encoding="utf-8-sig")
        with patch.object(Path, "read_text", return_value='{"rates": [], "rates": []}'):
            with self.assertRaises(ValueError):
                self.module.load_config("duplicate.json")

    def test_compact_views_keep_billing_out_of_requester_report(self):
        wb = self.module.build_workbook()
        sections = {item["name"]: item for item in wb["items"]}
        parameters = {p["name"]: p for p in all_parameters(wb)}
        self.assertEqual(parameters["ReportView"]["value"], "Billed costs")
        for name, view in (("billed-view", "Billed costs"), ("requester-view", "Requester costs"),
                           ("usage-view", "Usage details")):
            self.assertEqual(sections[name]["conditionalVisibility"],
                             {"parameterName": "ReportView", "comparison": "isEqualTo", "value": view})
        requester = list(all_items(sections["requester-view"]["content"]["items"]))
        self.assertFalse(any(i.get("content", {}).get("queryType") == 12 for i in requester))
        self.assertTrue(parameters["Configuration"]["isHiddenWhenLocked"])
        daily = next(i for i in requester if i["name"] == "requester-daily")
        for label in ("Requester", "FoundryResourceId", "Deployment"):
            self.assertIn(label, daily["content"]["query"])
        self.assertLessEqual(len(sections["overview"]["content"]["json"]), 500)
        coverage = next(i for i in requester if i["name"] == "requester-coverage")
        self.assertEqual(coverage["content"]["size"], 4)
        self.assertIn("project Status", coverage["content"]["query"])
        for item in requester:
            if item.get("type") == 3:
                self.assertIn(item["content"]["size"], (1, 4))

    def test_report_view_persists_but_fetched_billing_data_does_not(self):
        wb = self.module.build_workbook()
        params = {p["name"]: p for p in all_parameters(wb)}
        params["ReportView"]["value"] = "Requester costs"
        producer = next(p for p in params.values() if p["name"].startswith("BillingData_"))
        producer["value"] = '{"rows":[["STALE COST"]]}'
        rendered = self.module.render_workbook(existing=wb)
        params = {p["name"]: p for p in all_parameters(rendered)}
        self.assertEqual(params["ReportView"]["value"], "Requester costs")
        self.assertNotIn("STALE COST", json.dumps(rendered))
        params["ReportView"]["value"] = "unexpected"
        with self.assertRaises(ValueError):
            self.module.render_workbook(existing=rendered)


if __name__ == "__main__":
    unittest.main()
