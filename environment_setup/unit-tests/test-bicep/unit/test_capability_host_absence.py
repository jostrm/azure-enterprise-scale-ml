"""A deleted Cognitive Services capability host proves its absence with the provider's own 404 answer.

aif-156 (2026-12-06, video 11 Scenario 6, ADO run 2822): after a Foundry account's and project's capability hosts
were deleted, reconciliation refused them with reconciliation-pending-delete-absence-unverified. A GET for a deleted
capability host (api-version 2025-06-01) answers 404 with error code UserError and an additionalInfo InnerError
whose code is NotFoundError, not ResourceNotFound. UserError alone is any caller mistake, so it proves absence only
with that inner NotFoundError and only for an account- or project-level capability host. Every absence check asks
fl.proves_absence, so the rule lives in one place.
"""

import importlib
import re
import sys

import pytest

from .test_factory_lifecycle import ROOT, fl

sys.path.insert(0, str(ROOT / "bootstrap" / "lib"))

GROUP = "/subscriptions/f0fe8b33-73bf-41e4-9997-e3920d793c06/resourceGroups/aif24-esml-project001-sdc-dev-rg"
ACCOUNT = GROUP + "/providers/Microsoft.CognitiveServices/accounts/aif24i3cl4ff001dev"
ACCOUNT_HOST = ACCOUNT + "/capabilityHosts/aif24i3cl4ff001devcaphost"
PROJECT = ACCOUNT + "/projects/aif24i3cl4ff001devproj"
PROJECT_HOST = PROJECT + "/capabilityHosts/aif24i3cl4ff001devproj@aml_aiagentservice"
NSG = GROUP + "/providers/Microsoft.Network/networkSecurityGroups/n"
ROLE = GROUP + "/providers/Microsoft.Authorization/roleAssignments/3687e26c-665e-598b-afc3-3330963342f5"
BASE = ("ResourceNotFound", "ParentResourceNotFound")


def user_error(inner="NotFoundError", info_type="InnerError"):
    """The real 404 body of a deleted capability host (run 2822, trimmed), with a chosen inner error."""
    return {"error": {
        "code": "UserError",
        "message": "CapabilityHost 'aif24i3cl4ff001devcaphost' not found in workspace 'aif24i3cl4ff001dev@AML'",
        "details": [],
        "additionalInfo": [
            {"type": "ComponentName", "info": {"value": "managementfrontend"}},
            {"type": info_type, "info": {"value": {"code": inner, "innerError": None}}},
        ]}}


@pytest.mark.parametrize("resource_id", [ACCOUNT_HOST, PROJECT_HOST, PROJECT_HOST.lower(), ACCOUNT_HOST.upper()])
def test_a_capability_host_user_error_with_inner_not_found_proves_absence(resource_id):
    assert fl.proves_absence(resource_id, user_error(), BASE)


@pytest.mark.parametrize("body", [
    {"error": {"code": "UserError", "message": "CapabilityHost 'h' not found"}},
    {"error": {"code": "UserError", "additionalInfo": []}},
    {"error": {"code": "UserError", "additionalInfo": None}},
    {"error": {"code": "UserError", "additionalInfo": "NotFoundError"}},
    user_error(inner="ValidationError"),
    user_error(inner=None),
    user_error(info_type="ComponentName"),
    {"error": {"code": "UserError", "additionalInfo": [{"type": "InnerError", "info": {"value": "NotFoundError"}}]}},
    {"error": {"code": "UserError", "additionalInfo": [{"type": "InnerError", "info": None}]}},
    {"error": {"code": "BadRequest", "additionalInfo": user_error()["error"]["additionalInfo"]}},
], ids=["no-additional-info", "empty", "null", "string", "other-inner", "null-inner", "not-inner-error",
        "inner-value-string", "inner-info-null", "other-outer-code"])
@pytest.mark.parametrize("resource_id", [ACCOUNT_HOST, PROJECT_HOST])
def test_a_capability_host_without_that_inner_not_found_stays_unproven(resource_id, body):
    assert not fl.proves_absence(resource_id, body, BASE)


@pytest.mark.parametrize("resource_id", [ACCOUNT, PROJECT, NSG, GROUP, ROLE, ACCOUNT_HOST + "/other/x",
                                         GROUP + "/providers/Microsoft.MachineLearningServices/workspaces/w"
                                         "/capabilityHosts/h", None])
def test_user_error_never_proves_absence_of_any_other_resource(resource_id):
    assert not fl.proves_absence(resource_id, user_error(), BASE)


@pytest.mark.parametrize("resource_id", [ACCOUNT_HOST, PROJECT_HOST])
@pytest.mark.parametrize("code", BASE)
def test_a_capability_host_keeps_the_standard_codes(resource_id, code):
    assert fl.proves_absence(resource_id, {"error": {"code": code}}, BASE)


@pytest.mark.parametrize("resource_id,body,accepted", [
    (ROLE, {"error": {"code": "RoleAssignmentNotFound"}}, True),
    (NSG, {"error": {"code": "RoleAssignmentNotFound"}}, False),
    (NSG, {"error": {"code": "ResourceNotFound"}}, True),
    (NSG, {"error": {"code": "AuthorizationFailed"}}, False),
    (NSG, {}, False),
    (NSG, "<html>proxy failure</html>", False),
    (ACCOUNT_HOST, "<html>proxy failure</html>", False),
])
def test_every_other_answer_keeps_its_rule(resource_id, body, accepted):
    assert fl.proves_absence(resource_id, body, BASE) is accepted


@pytest.fixture
def reconciliation(monkeypatch):
    module = importlib.import_module("pipeline_lifecycle_reconciliation")
    monkeypatch.setattr(module, "fl", fl)
    return module


def test_the_reconciliation_absence_check_accepts_a_deleted_capability_host(reconciliation):
    reconciliation._not_found(user_error(), fl.absence_codes(PROJECT_HOST, BASE),
                              "reconciliation-pending-delete-absence-unverified", PROJECT_HOST)


@pytest.mark.parametrize("resource_id", [None, NSG])
def test_the_reconciliation_absence_check_refuses_user_error_elsewhere(reconciliation, resource_id):
    with pytest.raises(ValueError, match="reconciliation-pending-delete-absence-unverified"):
        reconciliation._not_found(user_error(), fl.absence_codes(resource_id, BASE),
                                  "reconciliation-pending-delete-absence-unverified", resource_id)


def test_every_resource_absence_check_names_the_resource_it_proves_gone():
    lib = ROOT / "bootstrap" / "lib"
    sources = "".join((lib / name).read_text(encoding="utf-8")
                      for name in ("pipeline_lifecycle_adapters.py", "pipeline_lifecycle_reconciliation.py"))
    for code in ("deleted-resource-absence-unverified", "reconciliation-pending-delete-absence-unverified",
                 "reconciliation-completed-delete-absence-unverified"):
        calls = re.findall(r"(?<!def )_not_found\(body,\s*fl\.absence_codes\(([^,]+),(?:(?!_not_found\().)*?\""
                           + code + r"\",\s*([^)]+?)\s*\)", sources, re.S)
        assert calls and all(checked.strip() == named.strip() for checked, named in calls), code
