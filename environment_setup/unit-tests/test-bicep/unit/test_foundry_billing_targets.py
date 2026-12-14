"""Exercise the opt-in Foundry billing target in compiled ARM, without Azure."""
import json
from pathlib import Path

import pytest

from base.arm_expressions import arm_value, compile_bicep, parameters_with_defaults, resources


BICEP = Path(__file__).resolve().parents[3] / "aifactory/bicep"
TARGET = BICEP / "modules/csFoundry/foundryBillingTarget.bicep"
POLICY = BICEP / "esml-util/policyset/Audit-FoundryBillingTag.json"
ACCOUNT = "Microsoft.CognitiveServices/accounts"
MODEL = dict(modelName="gpt-5.4-mini", modelVersion="2026-03-17", projectId="prj001", capacity=10)


def writes(pattern=None, existing=None, **values):
    arm = compile_bicep(TARGET)
    values.setdefault("accountName", "foundry-demo")
    values.setdefault("costCenter", "cc-100")
    if pattern:
        values["pattern"] = pattern
    params = parameters_with_defaults(arm, values)

    def reference(*args):
        assert pattern == "A"
        return {"tags": existing} if existing is not None else {}

    context = {
        "reference": reference,
        "resourceId": lambda *parts: "/".join(parts),
        "tryGet": lambda obj, key: obj.get(key),
        "coalesce": lambda *args: next(arg for arg in args if arg is not None),
        "items": lambda obj: [{"key": k, "value": v} for k, v in obj.items()],
        "union": lambda *objs: {k: v for obj in objs for k, v in obj.items()},
    }

    def evaluate(value):
        if isinstance(value, dict):
            return {evaluate(k): evaluate(v) for k, v in value.items()}
        return arm_value(value, params, arm, context)

    # ARM can resolve resource identities before evaluating deployment conditions.
    for resource in resources(arm):
        assert all(evaluate(resource["name"]).split("/"))
    return [evaluate(r) for r in resources(arm)
            if not r.get("existing") and evaluate(r.get("condition", True))]


def test_default_does_not_mutate_any_resource():
    assert writes() == []


@pytest.mark.parametrize("existing", [None, {"owner": "platform", "environment": "test"}])
def test_pattern_a_only_merges_the_configured_key_on_the_account(existing):
    (resource,) = writes("A", existing, billingTagKey="finance.id")
    assert resource["type"] == "Microsoft.Resources/tags"
    assert resource["name"] == "default"
    assert resource["scope"] == ACCOUNT + "/foundry-demo"
    assert resource["properties"]["tags"] == {**(existing or {}), "finance.id": "cc-100"}


def test_pattern_a_does_not_overwrite_or_duplicate_an_existing_key():
    tags = {"CostCenter": "cc-100", "env": "dev"}
    (resource,) = writes("A", tags)
    assert resource["properties"]["tags"] == tags
    with pytest.raises(ValueError, match="conflict"):
        writes("A", tags, costCenter="cc-200")


@pytest.mark.parametrize("key", ["costCenter", "Dept.id_3-x", "X" * 64])
def test_pattern_b_only_provisions_the_named_dedicated_model(key):
    (resource,) = writes("B", **MODEL, billingTagKey=key)
    assert resource["type"] == ACCOUNT + "/deployments"
    assert resource["apiVersion"] == "2025-06-01"
    assert resource["name"] == "foundry-demo/gpt-5.4-mini--prj001"
    assert resource["properties"]["model"] == {
        "name": MODEL["modelName"], "format": "OpenAI", "version": MODEL["modelVersion"],
    }
    assert resource["sku"] == {"name": "DataZoneStandard", "capacity": 10}
    expected = {"costCenter": "cc-100", "aifProjectId": "prj001"}
    if key.lower() != "costcenter":
        expected[key] = "cc-100"
    assert resource["tags"] == expected


@pytest.mark.parametrize("pattern", ["A", "B"])
@pytest.mark.parametrize("key", [
    "Deployment", "PROJECT", "Agent.Name", "aifProjectID", "COSTCENTER", "", "1key", "key[]", "x y", "é", "x" * 65,
])
def test_invalid_or_reserved_billing_key_fails_before_writing(pattern, key):
    with pytest.raises(ValueError, match="billingTagKey"):
        writes(pattern, billingTagKey=key, **MODEL)


@pytest.mark.parametrize("overrides", [
    {"modelName": ""}, {"modelName": "model/v1"}, {"modelName": "_model"}, {"projectId": ""},
    {"projectId": ".foo"}, {"projectId": "ABC"}, {"costCenter": "Finance"}, {"costCenter": "foo@bar"},
    {"projectId": "a b"}, {"projectId": "p" * 51}, {"modelVersion": " "}, {"costCenter": " "},
])
def test_pattern_b_rejects_ambiguous_incomplete_or_overlong_inputs(overrides):
    with pytest.raises(ValueError):
        writes("B", **(MODEL | overrides))


def test_pattern_b_exact_length_limit_is_not_truncated():
    project = "p" * (64 - len(MODEL["modelName"]) - 2)
    (resource,) = writes("B", **(MODEL | {"projectId": project}))
    assert resource["name"] == "foundry-demo/gpt-5.4-mini--" + project
    assert resource["tags"] == {"costCenter": "cc-100", "aifProjectId": project}


def test_policy_is_only_an_audit_definition_for_the_selected_billing_surface():
    definition = json.loads(POLICY.read_text(encoding="utf-8"))
    assert definition["type"] == "Microsoft.Authorization/policyDefinitions"
    props = definition["properties"]
    assert props["mode"] == "All"  # include child resources
    assert props["parameters"]["billingTagKey"]["defaultValue"] == "costCenter"
    assert props["parameters"]["pattern"]["allowedValues"] == ["A", "B"]
    rule = props["policyRule"]
    assert rule["then"] == {"effect": "Audit"}
    targets, missing = rule["if"]["allOf"]
    for branch, pattern, resource_type in zip(targets["anyOf"], ["A", "B"], [ACCOUNT, ACCOUNT + "/deployments"], strict=True):
        assert {"value": "[parameters('pattern')]", "equals": pattern} in branch["allOf"]
        assert {"field": "type", "equals": resource_type} in branch["allOf"]
    assert {"field": "kind", "equals": "AIServices"} in targets["anyOf"][0]["allOf"]
    field = "[concat('tags[', parameters('billingTagKey'), ']')]"
    assert missing["anyOf"] == [{"field": field, "exists": "false"}, {"field": field, "equals": ""}]
