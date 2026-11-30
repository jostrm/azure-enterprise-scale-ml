"""Offline: Rule S accepts Azure-created children of a resource an earlier phase of this run created.

aif92 worker 2681 (2026-11-30): the account phase created the Foundry account. In the project phase the what-if row of the
account is NoChange (it exists by then), so the account is not in that phase's written set. Azure then added four
account-level connections (mirrors of the project connections) and four private endpoint connections (one for the
project's endpoint, three for Foundry's own shared endpoints in a Microsoft subscription) under the account. All three
observation attempts named exactly these eight ids as unexplained and the worker stopped with
native-foundry-phase-observation-incomplete. aif91 worker 2674 stopped at the same check; its offline replay passed only
because it fed the reviewed Create rows in as the execution, which put the account in the written set.
"""
import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
spec = importlib.util.spec_from_file_location("factory_lifecycle_side_children_earlier_phase",
                                              ROOT / "bootstrap/lib/factory_lifecycle.py")
fl = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fl)

GROUP = "/subscriptions/bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb/resourcegroups/project-rg"
ACCOUNT = GROUP + "/providers/microsoft.cognitiveservices/accounts/foundry"
PROJECT = ACCOUNT + "/projects/project"
PROJECT_CONNECTION = PROJECT + "/connections/search"
ACCOUNT_CONNECTION = ACCOUNT + "/connections/search"
ENDPOINT_CONNECTION = ACCOUNT + "/privateendpointconnections/shared-pe-foundry-account.1234"
OTHER = GROUP + "/providers/microsoft.storage/storageaccounts/existing"
OTHER_CHILD = OTHER + "/privateendpointconnections/stray.5678"
ACCOUNT_BODY = {"id": ACCOUNT, "properties": {"provisioningState": "Succeeded"}}
OTHER_BODY = {"id": OTHER, "properties": {"provisioningState": "Succeeded"}}
PHASE = {"id": "foundry-project-phase", "step_ids": ["step-09"],
         "changes": [{"resource_id": key, "change_type": "Create"} for key in (ACCOUNT, PROJECT, PROJECT_CONNECTION)]}
EXECUTION = [{"resource_id": ACCOUNT, "change_type": "NoChange"},
             {"resource_id": PROJECT, "change_type": "Create"},
             {"resource_id": PROJECT_CONNECTION, "change_type": "Create"}]
DOCUMENT = {"locks": {"scopes": [GROUP]}, "deployment": {}}


class Cloud:
    def request(self, method, url, audience, data=None, headers=None, allowed=(200,)):
        return 200, {}, {"value": []}


@pytest.fixture
def snapshot(monkeypatch):
    bodies = {ACCOUNT: ACCOUNT_BODY, OTHER: OTHER_BODY}

    def collect(_cloud, scopes, versions=None):
        return ({"groups": [GROUP], "resources": {key: {"api_version": "2025-06-01"} for key in bodies},
                 "references": {}, "collections": {}}, dict(bodies))
    monkeypatch.setattr(fl, "collect_resource_closure", collect)
    monkeypatch.setattr(fl, "foundry_readiness_observations", lambda document, receipt: {})
    monkeypatch.setattr(fl, "foundry_closure_versions", lambda *args: {})
    monkeypatch.setattr(fl, "foundry_inventory_observations",
                        lambda document, closure, current: {key: {} for key in closure["resources"]})
    monkeypatch.setattr(fl, "verify_bootstrap_final_closure", lambda *args: None)
    return bodies


def previous():
    return {key: {"body_hash": fl.observed_digest(key, body)} for key, body in ((ACCOUNT, ACCOUNT_BODY),
                                                                                (OTHER, OTHER_BODY))}


def receipt():
    account_phase = {"id": "foundry-account-phase", "resources": previous(),
                     "executed_changes": [{"resource_id": ACCOUNT, "change_type": "Create"}]}
    return {"deployments": [], "foundry_phase_observations": [account_phase]}


def observe():
    return fl.observe_foundry_phase(Cloud(), DOCUMENT, PHASE, EXECUTION, previous(), receipt(), lambda seconds: None)


def test_children_azure_adds_under_a_resource_an_earlier_phase_created_are_side_resources(snapshot):
    for key in (PROJECT, PROJECT_CONNECTION, ACCOUNT_CONNECTION, ENDPOINT_CONNECTION):
        snapshot[key] = {"id": key, "properties": {}}
    observation = observe()
    assert observation["side_resources"] == {ACCOUNT_CONNECTION: "nested-child", ENDPOINT_CONNECTION: "nested-child"}
    assert {ACCOUNT_CONNECTION, ENDPOINT_CONNECTION} <= set(observation["resources"])


def test_a_new_child_of_a_resource_no_phase_of_this_run_created_still_blocks(snapshot):
    for key in (PROJECT, PROJECT_CONNECTION, OTHER_CHILD):
        snapshot[key] = {"id": key, "properties": {}}
    with pytest.raises(fl.Blocked, match="native-foundry-phase-observation-incomplete"):
        observe()
