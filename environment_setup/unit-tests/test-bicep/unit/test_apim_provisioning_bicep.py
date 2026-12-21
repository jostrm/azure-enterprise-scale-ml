"""Offline contracts for the isolated APIM provisioning stages; never deploy to Azure."""
from __future__ import annotations

import ast
from functools import lru_cache, reduce
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET

import pytest


ROOT = Path(__file__).resolve().parents[4]
APIM = ROOT / "environment_setup/aifactory/bicep/esml-common/ai-gateway/apim"
ENTRYPOINTS = ("network-main", "service-main", "private-endpoint-main", "main")
SUBNET_PARAMETERS = {
    "integrationSubnetId", "integrationSubnetPrefix", "networkSecurityGroupId", "routeTableId",
}
SERVICE_PARAMETERS = {
    "apimServiceName", "location", "publisherName", "publisherEmail", "skuCapacity",
    "integrationSubnetId", "publicNetworkAccess", "ownershipId", "tags",
}
ENDPOINT_PARAMETERS = {
    "apimServiceName", "location", "privateEndpointSubnetId", "privateEndpointName",
    "privateDnsMode", "privateDnsZoneId", "tags", "ownershipId",
}
SERVICE_SCOPE_PARAMETERS = {"apimResourceGroupName", "apimSubscriptionId"}
OWNER_TAG = "aifactory-gateway-owner"


def test_existing_pool_policy_is_rawxml_and_retains_retry_expression():
    # main deploys policy.xml as rawxml after token replacement, so policy expressions stay unescaped.
    assert "format: 'rawxml'" in (APIM / "apim-configuration.bicep").read_text(encoding="utf-8")
    policy = (APIM / "policy.xml").read_text(encoding="utf-8")
    assert '<retry condition="@(context.Response != null && context.Response.StatusCode == 429)"' in policy
    sample = re.sub(r"__[A-Z_]+__", "", policy).replace("&&", "&amp;&amp;")
    assert ET.fromstring(sample).find("backend/retry") is not None


@pytest.mark.parametrize(("name", "scope", "parameters"), [
    ("network-main", "subscription", SUBNET_PARAMETERS | {"location"}),
    ("network-subnet", "resourceGroup", SUBNET_PARAMETERS),
    ("service-main", "subscription", SERVICE_PARAMETERS | SERVICE_SCOPE_PARAMETERS),
    ("apim-service", "resourceGroup", SERVICE_PARAMETERS),
    ("private-endpoint-main", "subscription", ENDPOINT_PARAMETERS | SERVICE_SCOPE_PARAMETERS),
    ("private-endpoint", "resourceGroup", ENDPOINT_PARAMETERS),
])
def test_source_parameter_and_scope_contract(name, scope, parameters):
    source = (APIM / f"{name}.bicep").read_text(encoding="utf-8")
    assert f"targetScope = '{scope}'" in source
    assert set(re.findall(r"^param (\w+) ", source, re.MULTILINE)) == parameters
    assert not re.search(r"\b(?:https?|br|ts):", source)


@pytest.mark.parametrize("name", ["service-main", "apim-service"])
def test_source_service_default_is_private_even_without_compiler(name):
    source = (APIM / f"{name}.bicep").read_text(encoding="utf-8")
    assert "param publicNetworkAccess string = 'Disabled'" in source
    assert "param ownershipId string\n" in source
    assert "param integrationSubnetId string\n" in source
    assert "param skuCapacity int = 1" in source
    assert "@minValue(1)\n@maxValue(10)\nparam skuCapacity int = 1" in source


@pytest.mark.parametrize("name", ["private-endpoint-main", "private-endpoint"])
def test_source_policy_dns_is_default_even_without_compiler(name):
    source = (APIM / f"{name}.bicep").read_text(encoding="utf-8")
    assert "param privateDnsMode string = 'policy'" in source
    assert "param privateDnsZoneId string = ''" in source


@pytest.fixture(scope="module")
def compiled():
    compiler = shutil.which("bicep")
    if not compiler:
        cache = Path(os.environ.get("AZURE_CONFIG_DIR", str(Path.home() / ".azure")))
        binary = cache / "bin" / ("bicep.exe" if os.name == "nt" else "bicep")
        compiler = str(binary) if binary.is_file() else None
    if not compiler:
        pytest.skip("Installed Bicep required; offline tests never install or download it")
    result = {}
    for name in ENTRYPOINTS:
        process = subprocess.run(
            [compiler, "build", str(APIM / f"{name}.bicep"), "--stdout", "--no-restore"],
            capture_output=True, text=True, timeout=120, cwd=ROOT,
        )
        assert process.returncode == 0, process.stdout + process.stderr
        result[name] = json.loads(process.stdout)
    return result


def nested(compiled, name):
    resources = compiled[name]["resources"]
    assert len(resources) == 1
    deployment = resources[0]
    assert deployment["type"] == "Microsoft.Resources/deployments"
    assert deployment["properties"]["mode"] == "Incremental"
    return deployment["properties"]["template"]


def evaluate(value, parameters, template=None, index=0):
    """Interpret a small allowlist of pure compiled ARM functions, never arbitrary Python."""
    @lru_cache(None)
    def variable(name):
        return evaluate(template["variables"][name], parameters, template, index)

    if isinstance(value, dict):
        return {key: evaluate(item, parameters, template, index) for key, item in value.items()}
    if isinstance(value, list):
        return [evaluate(item, parameters, template, index) for item in value]
    if not isinstance(value, str) or not value.startswith("["):
        return value
    functions = {
        "parameters": lambda name: parameters[name],
        "variables": variable,
        "copyIndex": lambda: index,
        "union": lambda *objects: (list(dict.fromkeys(sum(objects, []))) if isinstance(objects[0], list)
                                   else {key: item for obj in objects for key, item in obj.items()}),
        "createObject": lambda *pairs: dict(zip(pairs[::2], pairs[1::2])),
        "createArray": lambda *items: list(items),
        "empty": lambda item: not item,
        "true": lambda: True,
        "false": lambda: False,
        "arm_not": lambda x: not x,
        "arm_or": lambda *xs: any(xs),
        "arm_and": lambda *xs: all(xs),
        "greater": lambda a, b: a > b,
        "lessOrEquals": lambda a, b: a <= b,
        "greaterOrEquals": lambda a, b: a >= b,
        "length": len,
        "toLower": str.lower,
        "first": lambda text: text[:1],
        "endsWith": str.endswith,
        "take": lambda xs, count: xs[:count],
        "sub": lambda a, b: a - b,
        "substring": lambda s, start, count: s[start:start + count],
        "range": lambda start, count: range(start, start + count),
        "string": str,
        "concat": lambda *arrays: sum(arrays, []),
        "contains": lambda xs, x: x in xs,
        "replace": str.replace,
        "join": lambda xs, separator: separator.join(xs),
        "flatten": lambda xs: sum(xs, []),
        "filter": lambda xs, f: list(filter(f, xs)),
        "map": lambda xs, f: list(map(f, xs)),
        "reduce": lambda xs, initial, f: reduce(f, xs, initial),
        "tryGet": lambda obj, key: obj.get(key),
        "coalesce": lambda *xs: next(x for x in xs if x is not None),
        "resourceId": lambda kind, service, name: f"{kind}/{service}/{name}",
        "equals": lambda left, right: left == right,
        "split": lambda text, separator: text.split(separator),
        "format": lambda text, *args: text.format(*args),
    }

    def walk(node, bindings=None):
        def visit(child):
            return walk(child, bindings)

        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.Attribute):
            return visit(node.value)[node.attr]
        if isinstance(node, ast.Subscript):
            return visit(node.value)[visit(node.slice)]
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            namespace = next(ns for ns in template["functions"] if ns["namespace"] == node.func.value.id)
            definition = namespace["members"][node.func.attr]
            args = {p["name"]: visit(arg) for p, arg in zip(definition["parameters"], node.args, strict=True)}
            return evaluate(definition["output"]["value"], args, template)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            name, args = node.func.id, node.args
            if name == "arm_if":
                return visit(args[1] if visit(args[0]) else args[2])
            if name == "arm_lambda":
                names = list(map(visit, args[:-1]))
                return lambda *xs: walk(args[-1], {**(bindings or {}), **dict(zip(names, xs, strict=True))})
            if name == "lambdaVariables":
                return bindings[visit(args[0])]
            if name == "fail":
                raise ValueError(visit(args[0]))
            return functions[name](*map(visit, args))
        raise AssertionError(f"Unreviewed ARM expression: {value}")

    expression = re.sub(r"\b(if|and|or|not|lambda)\(", r"arm_\1(", value[1:-1])
    return walk(ast.parse(expression, mode="eval").body)


@pytest.mark.parametrize(("name", "child_parameters"), [
    ("network-main", SUBNET_PARAMETERS),
    ("service-main", SERVICE_PARAMETERS),
    ("private-endpoint-main", ENDPOINT_PARAMETERS),
])
def test_stage_wrappers_forward_only_their_own_parameters(compiled, name, child_parameters):
    template = compiled[name]
    assert "/subscriptionDeploymentTemplate.json#" in template["$schema"]
    child = nested(compiled, name)
    assert "/deploymentTemplate.json#" in child["$schema"]
    passed = template["resources"][0]["properties"]["parameters"]
    assert set(passed) == child_parameters
    assert passed == {key: {"value": f"[parameters('{key}')]"} for key in child_parameters}


def test_network_scope_is_only_the_existing_vnet_resource_group_in_this_subscription(compiled):
    deployment = compiled["network-main"]["resources"][0]
    assert deployment["subscriptionId"] == "[subscription().subscriptionId]"
    assert deployment["resourceGroup"] == "[split(parameters('integrationSubnetId'), '/')[4]]"
    for name in ("integrationSubnetId", "integrationSubnetPrefix", "networkSecurityGroupId", "location"):
        assert "defaultValue" not in compiled["network-main"]["parameters"][name]
    assert compiled["network-main"]["parameters"]["routeTableId"]["defaultValue"] == ""


@pytest.mark.parametrize("name", ["service-main", "private-endpoint-main"])
def test_apim_stages_use_explicit_service_subscription_and_group(compiled, name):
    deployment = compiled[name]["resources"][0]
    assert deployment["subscriptionId"] == "[parameters('apimSubscriptionId')]"
    assert deployment["resourceGroup"] == "[parameters('apimResourceGroupName')]"
    assert compiled[name]["parameters"]["apimSubscriptionId"]["defaultValue"] == "[subscription().subscriptionId]"


@pytest.mark.parametrize(("name", "allowed_types"), [
    ("network-main", {"Microsoft.Network/virtualNetworks/subnets"}),
    ("service-main", {"Microsoft.ApiManagement/service"}),
    ("private-endpoint-main", {
        "Microsoft.Network/privateEndpoints", "Microsoft.Network/privateEndpoints/privateDnsZoneGroups",
    }),
])
def test_mutation_footprint_never_replaces_shared_network_dns_or_rbac(compiled, name, allowed_types):
    resources = nested(compiled, name)["resources"]
    assert {resource["type"] for resource in resources} == allowed_types
    assert len(resources) == len(allowed_types)


@pytest.mark.parametrize("route_table", ["", "/subscriptions/sub/resourceGroups/net/providers/Microsoft.Network/routeTables/approved"])
def test_network_creates_only_explicit_child_prefix_delegation_and_existing_associations(compiled, route_table):
    params = {
        "integrationSubnetId": "/subscriptions/sub/resourceGroups/net/providers/Microsoft.Network/virtualNetworks/shared/subnets/apim-new",
        "integrationSubnetPrefix": "10.20.30.0/27",
        "networkSecurityGroupId": "/subscriptions/sub/resourceGroups/net/providers/Microsoft.Network/networkSecurityGroups/approved",
        "routeTableId": route_table,
    }
    resource = nested(compiled, "network-main")["resources"][0]
    assert evaluate(resource["name"], params) == "shared/apim-new"
    expected = {
        "addressPrefix": params["integrationSubnetPrefix"],
        "networkSecurityGroup": {"id": params["networkSecurityGroupId"]},
        "delegations": [{
            "name": "apim-v2-integration",
            "properties": {"serviceName": "Microsoft.Web/serverFarms"},
        }],
    }
    if route_table:
        expected["routeTable"] = {"id": route_table}
    assert evaluate(resource["properties"], params) == expected
    assert set(nested(compiled, "network-main")["outputs"]) == {"subnetId"}
    assert set(compiled["network-main"]["outputs"]) == {"subnetId"}


def test_service_secure_default_fixed_sku_system_identity_and_exact_network(compiled):
    child = nested(compiled, "service-main")
    for template in (compiled["service-main"], child):
        parameters = template["parameters"]
        assert parameters["publicNetworkAccess"]["defaultValue"] == "Disabled"
        assert set(parameters["publicNetworkAccess"]["allowedValues"]) == {"Enabled", "Disabled"}
        assert parameters["skuCapacity"]["defaultValue"] == 1
        assert parameters["skuCapacity"]["minValue"] == 1
        assert "defaultValue" not in parameters["ownershipId"]
        assert parameters["ownershipId"]["minLength"] == 1
    service = child["resources"][0]
    assert service["sku"] == {"name": "StandardV2", "capacity": "[parameters('skuCapacity')]"}
    assert service["identity"] == {"type": "SystemAssigned"}
    assert service["properties"] == {
        "publisherName": "[parameters('publisherName')]",
        "publisherEmail": "[parameters('publisherEmail')]",
        "developerPortalStatus": "Disabled",
        "publicNetworkAccess": "[parameters('publicNetworkAccess')]",
        "virtualNetworkType": "External",
        "virtualNetworkConfiguration": {"subnetResourceId": "[parameters('integrationSubnetId')]"},
    }


@pytest.mark.parametrize("name", ["service-main", "private-endpoint-main"])
def test_owner_tag_overrides_caller_tags_including_case_variants(compiled, name):
    child = nested(compiled, name)
    assert child["variables"]["callerTags"] == (
        "[toObject(filter(items(parameters('tags')), lambda('tag', "
        f"not(equals(toLower(lambdaVariables('tag').key), '{OWNER_TAG}')))), "
        "lambda('tag', lambdaVariables('tag').key), lambda('tag', lambdaVariables('tag').value))]"
    )
    assert child["resources"][0]["tags"] == (
        f"[union(variables('callerTags'), createObject('{OWNER_TAG}', parameters('ownershipId')))]"
    )


def test_service_outputs_are_real_resource_values_not_caller_supplied_identity_or_url(compiled):
    child = nested(compiled, "service-main")
    expected = {"apimResourceId", "managedIdentityPrincipalId", "gatewayUrl"}
    assert set(child["outputs"]) == set(compiled["service-main"]["outputs"]) == expected
    assert child["outputs"]["apimResourceId"]["value"] == "[resourceId('Microsoft.ApiManagement/service', parameters('apimServiceName'))]"
    assert child["outputs"]["managedIdentityPrincipalId"]["value"].endswith("'full').identity.principalId]")
    assert child["outputs"]["gatewayUrl"]["value"].endswith("'2024-05-01').gatewayUrl]")
    for name in ("managedIdentityPrincipalId", "gatewayUrl"):
        assert "reference(resourceId('Microsoft.ApiManagement/service'" in child["outputs"][name]["value"]


def test_private_endpoint_uses_existing_service_gateway_and_subnet_without_approving_connection(compiled):
    child = nested(compiled, "private-endpoint-main")
    endpoint = child["resources"][0]
    assert endpoint["properties"] == {
        "subnet": {"id": "[parameters('privateEndpointSubnetId')]"},
        "privateLinkServiceConnections": [{
            "name": "[parameters('privateEndpointName')]",
            "properties": {
                "privateLinkServiceId": "[resourceId('Microsoft.ApiManagement/service', parameters('apimServiceName'))]",
                "groupIds": ["Gateway"],
            },
        }],
    }
    assert set(child["outputs"]) == set(compiled["private-endpoint-main"]["outputs"]) == {
        "privateEndpointResourceId", "apimResourceId",
    }


@pytest.mark.parametrize(("mode", "creates_group"), [("policy", False), ("existingZone", True)])
def test_dns_policy_ownership_or_exact_existing_zone_only(compiled, mode, creates_group):
    child = nested(compiled, "private-endpoint-main")
    for template in (compiled["private-endpoint-main"], child):
        assert template["parameters"]["privateDnsMode"]["defaultValue"] == "policy"
        assert set(template["parameters"]["privateDnsMode"]["allowedValues"]) == {"policy", "existingZone"}
        assert template["parameters"]["privateDnsZoneId"]["defaultValue"] == ""
    zone_group = child["resources"][1]
    zone_id = "/subscriptions/dns/resourceGroups/hub/providers/Microsoft.Network/privateDnsZones/privatelink.azure-api.net"
    params = {"privateDnsMode": mode, "privateDnsZoneId": zone_id}
    assert evaluate(zone_group["condition"], params) is creates_group
    assert evaluate(zone_group["properties"], params) == {
        "privateDnsZoneConfigs": [{
            "name": "privatelink.azure-api.net", "properties": {"privateDnsZoneId": zone_id},
        }],
    }
    assert zone_group["dependsOn"] == ["[resourceId('Microsoft.Network/privateEndpoints', parameters('privateEndpointName'))]"]


def test_configuration_entrypoint_remains_existing_only_with_read_free_actual_id_output(compiled):
    template = compiled["main"]
    assert template["parameters"]["assignOpenAIUserRole"]["defaultValue"] is False
    assert template["parameters"]["mcpServers"]["defaultValue"] == []
    assert template["outputs"]["apimResourceId"]["value"] == (
        "[resourceId(parameters('apimSubscriptionId'), parameters('apimResourceGroupName'), "
        "'Microsoft.ApiManagement/service', parameters('apimServiceName'))]"
    )
    assert set(template["outputs"]) == {
        "apimApiId", "apimApiPath", "backendPoolResourceId", "policyFeatures", "mcpGatewayUrls",
        "requiredRoleDefinitionId", "apimResourceId",
    }
    configuration, diagnostics, mcp_servers, assignments = template["resources"]
    assert "apim-aoai-pool-" in configuration["name"]
    # Resource logs only when the gateway configuration names a workspace (modules/diagnostics/readme.md).
    assert "apim-diag-" in diagnostics["name"]
    assert diagnostics["condition"] == "[not(empty(parameters('logAnalyticsWorkspaceId')))]"
    assert template["parameters"]["logAnalyticsWorkspaceId"]["defaultValue"] == ""
    assert mcp_servers["copy"]["count"] == "[length(parameters('mcpServers'))]"
    assert "parameters('assignOpenAIUserRole')" in assignments["condition"]
    children = configuration["properties"]["template"]["resources"]
    children = children.values() if isinstance(children, dict) else children
    # The policy package adds only switch-gated resources; with main's defaults the footprint is unchanged.
    assert {child["type"] for child in children if not child.get("existing") and "condition" not in child} == {
        "Microsoft.ApiManagement/service/backends",
        "Microsoft.ApiManagement/service/apis",
        "Microsoft.ApiManagement/service/apis/operations",
        "Microsoft.ApiManagement/service/apis/policies",
    }
    assert {child["condition"] for child in children if "condition" in child} == {
        "[parameters('enableSemanticCache')]", "[parameters('emitTokenMetrics')]",
    }


def backend(name, owner):
    return {"name": name, "endpoint": f"https://{name}.openai.azure.com",
            "resourceId": f"/accounts/{name}", "costCenterId": owner, "weight": 7, "priority": 2}


@pytest.fixture
def gateway(compiled):
    template = compiled["main"]["resources"][0]["properties"]["template"]
    params = {name: spec.get("defaultValue") for name, spec in template["parameters"].items()}
    params.update(apimServiceName="gateway", backendPoolName="shared-pool",
                  aggregateTokensPerMinute=99000, callerTokensPerMinute=1234, retryCount=2,
                  azureOpenAIBackends=[backend("aa1", "aa"), backend("bb1", "bb"), backend("cc1", "cc")],
                  billingPools=[{"name": "pool-a", "costCenterId": "aa", "backends": ["aa1"]},
                                {"name": "pool-c", "costCenterId": "cc", "backends": ["cc1"]}])
    return template, params


def policy(template, params):
    return evaluate(template["resources"]["apiPolicy"]["properties"]["value"], params, template)


def test_no_billing_preserves_compiled_policy_bytes(compiled, gateway):
    template, params = gateway
    params["billingPools"] = []
    for item in params["azureOpenAIBackends"]:
        del item["costCenterId"]
    # Rendered at ca61b12; loadTextContent preserves the checkout's line endings.
    expected = ("4c0b322ce33d8814df76384a4942c024e0d5167e4a72aa257472919155e12fda"
                if b"\r\n" in (APIM / "policy.xml").read_bytes() else
                "55080fc417e603ab65da07e3e37f678c62b6a0cd7c16ac9f1cb943930523388a")
    assert hashlib.sha256(policy(template, params).encode()).hexdigest() == expected
    for entry in (compiled["main"], template):
        assert entry["parameters"]["billingPools"]["defaultValue"] == []
    assert evaluate(template["resources"]["billingBackendPools"]["copy"]["count"], params, template) == 0


def test_billing_pool_partitions_and_role_assignments(compiled, gateway):
    template, params = gateway
    configuration, _, _, assignments = compiled["main"]["resources"]
    assert configuration["properties"]["parameters"]["billingPools"]["value"] == "[parameters('billingPools')]"
    assert assignments["copy"]["count"] == "[length(parameters('azureOpenAIBackends'))]"
    resources = template["resources"]
    assert "billingBackendPools" in resources["apiPolicy"]["dependsOn"]
    assert evaluate(resources["billingBackendPools"]["copy"]["count"], params, template) == 2
    for resource, i, name, member in [("backendPool", 0, "shared-pool", "bb1"),
                                      ("billingBackendPools", 0, "pool-a", "aa1"),
                                      ("billingBackendPools", 1, "pool-c", "cc1")]:
        pool = resources[resource]
        assert "openAIBackends" in pool["dependsOn"]
        assert evaluate(pool["name"], params, template, i) == "gateway/" + name
        services = evaluate(pool["properties"]["pool"]["services"], params, template, i)
        assert services == [{"id": f"Microsoft.ApiManagement/service/backends/gateway/{member}",
                             "priority": 2, "weight": 7}]


@pytest.mark.parametrize("change", [
    lambda p, b: p[0].update(backends=[]),
    lambda p, b: p[0].update(backends=["unknown"]),
    lambda p, b: p[0].update(backends=["aa1", "aa1"]),
    lambda p, b: p[1].update(backends=["cc1", "aa1"]),
    lambda p, b: p[0].update(costCenterId="bb"),
    lambda p, b: b[1].pop("costCenterId"),
    lambda p, b: b[1].update(costCenterId=""),
    lambda p, b: b.append(backend("dd1", "dd")),
    lambda p, b: b.pop(1),
    lambda p, b: p[1].update(name="POOL-A"),
    lambda p, b: p[1].update(name="Shared-Pool"),
    lambda p, b: b[1].update(name="POOL-A"),
    lambda p, b: b[1].update(resourceId=b[0]["resourceId"].upper()),
    lambda p, b: b[1].update(endpoint=b[0]["endpoint"] + "/"),
    lambda p, b: b.extend(backend(f"bb{i}", "bb") for i in range(2, 32)),
    lambda p, b: (b.extend(backend(f"aa{i}", "aa") for i in range(2, 32)),
                  p[0].update(backends=[f"aa{i}" for i in range(1, 32)])),
])
def test_billing_rejects_invalid_partitions_in_template(gateway, change):
    template, params = gateway
    change(params["billingPools"], params["azureOpenAIBackends"])
    with pytest.raises(ValueError, match="billing"):
        evaluate(template["resources"]["openAIBackends"]["copy"]["count"], params, template)


@pytest.mark.parametrize("name", ['pool"bad', "pool\\bad", "pool&bad", "pool__RETRY_COUNT__"])
def test_billing_refuses_unsafe_default_pool(gateway, name):
    template, params = gateway
    params["backendPoolName"] = name
    with pytest.raises(ValueError, match="billing"):
        evaluate(template["resources"]["openAIBackends"]["copy"]["count"], params, template)


@pytest.mark.parametrize("extras", [False, True])
def test_billing_guard_route_limits_and_cache_are_bound_to_overlay(gateway, extras):
    template, params = gateway
    if extras:
        params.update(enableSemanticCache=True, embeddingsBackendUrl="https://example.invalid",
                      semanticCacheConnectionString="offline", entraTenantId="tenant",
                      entraAudiences=["api://test"], userTokensPerMinute=100, emitTokenMetrics=True,
                      applicationInsightsLoggerName="logger")
    root = ET.fromstring(policy(template, params))
    inbound = root.find("inbound")
    guard = inbound[0]
    assert guard.tag == "choose" and guard.get("id") == "aifactory-billing-guard"
    assert inbound[1].tag == "base" and [node.tag for node in guard] == ["when"]
    project = 'context.Variables.GetValueOrDefault<string>("aifactory-billing-project", "")'
    assert guard.find("when").get("condition") == (
        '@(context.Request.Headers.ContainsKey("x-aifactory-project-id") && '
        '!context.Variables.ContainsKey("aifactory-billing-project"))')
    assert guard.find("when/return-response/set-status").get("code") == "503"
    pool = '@(context.Variables.GetValueOrDefault<string>("aifactory-billing-pool", "shared-pool"))'
    assert root.find("backend/retry/set-backend-service").get("backend-id") == pool
    assert root.find("backend/retry").get("condition") == "@(context.Response != null && context.Response.StatusCode == 429)"
    limits = inbound.findall("llm-token-limit")
    assert [(x.get("counter-key"), x.get("tokens-per-minute")) for x in limits[:2]] == [
        (pool, "99000"), ("@(context.Subscription.Id)", "1234")]
    vary = inbound.findall("llm-semantic-cache-lookup/vary-by")
    if extras:
        assert [node.text for node in vary] == ["@(context.Subscription.Id)", limits[2].get("counter-key"), f"@({project})"]
    else:
        assert not vary


def test_compiled_policy_composes_with_reviewed_overlay_and_rejects_drift(gateway):
    import importlib.util
    path = APIM.parents[2] / "copy_to_local_settings/automation/coreteam/finops/gateway_telemetry.py"
    spec = importlib.util.spec_from_file_location("gateway_telemetry", path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    example = path.parents[3] / "ai-gateway/apim.billing.dev.example.json"
    config, review, _ = m._combined(json.loads(example.read_text()))
    template, params = gateway
    params.update(review["api"], enableSemanticCache=True, embeddingsBackendUrl="https://example.invalid",
                  semanticCacheConnectionString="offline")
    pool = params["backendPoolName"]
    original = policy(template, params)
    xml = m.build_policy(original, config, default_pool=pool)
    assert m.build_policy(xml, config, default_pool=pool) == xml
    root = ET.fromstring(xml)
    assert root.find("inbound")[3].get("id") == m.PROJECT_POLICY_IDS[0]
    assert root.find("inbound")[4].get("id") == "aifactory-billing-guard"
    assert ET.tostring(root.find("backend")) == ET.tostring(ET.fromstring(original).find("backend"))
    assert root.find(".//rewrite-uri") is not None and root.find(".//set-body") is not None
    previous = json.loads(json.dumps(config))
    config["projects"][0]["allowedCallers"][0]["clientId"] = config["tenantId"]
    migrated = m.build_policy(xml, config, previous_config=previous, default_pool=pool)
    assert migrated != xml
    for xpath, attr, replacement in [
        ("backend/retry/set-backend-service", "backend-id", "default-pool"),
        ("inbound/llm-token-limit", "counter-key", "shared"),
        ("inbound/choose[2]/when", "condition", "@(false)"),
        ("inbound/llm-semantic-cache-lookup/vary-by[last()]", None, '@("aifactory-billing-project")'),
    ]:
        changed = ET.fromstring(migrated)
        node = changed.find(xpath)
        if attr:
            node.set(attr, replacement)
        else:
            node.text = replacement
        with pytest.raises(m.GatewayError):
            m.build_policy(ET.tostring(changed, encoding="unicode"), config, default_pool=pool)
