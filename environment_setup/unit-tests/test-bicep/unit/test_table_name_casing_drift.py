"""Offline: Azure re-casing a Microsoft-owned Log Analytics table's name is not an instance change.

aif-160 worker 2733 (2026-12-02): every step of the foundry-prerequisites phase succeeded, then the phase observation
stopped with native-foundry-phase-instance-changed without naming a resource. A live diff of all 959 initial
observations found exactly one: Azure renamed the common workspace's table ACSCallAutomationStreamingUsage to
AcsCallAutomationStreamingUsage (its id and name) between 10:14 and 11:19 UTC, with plan, retention and protection
level unchanged; restoring the old casing reproduced the recorded hash. ARM ids and names are case-insensitive, so a
table's identity is fingerprinted in lower case. A plan or retention change still counts, and a phase that still
finds a changed instance now names it.
"""
import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
spec = importlib.util.spec_from_file_location("factory_lifecycle_table_casing", ROOT / "bootstrap/lib/factory_lifecycle.py")
fl = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fl)

GROUP = "/subscriptions/bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb/resourcegroups/aif60-esml-common-sdc-dev-001"
WORKSPACE = GROUP + "/providers/microsoft.operationalinsights/workspaces/la-cmn-sdc-dev-wbjs3-001"
TABLE = WORKSPACE + "/tables/acscallautomationstreamingusage"
PHASE = {"id": "foundry-prerequisites", "step_ids": ["step-001-31-network"], "changes": []}
DOCUMENT = {"locks": {"scopes": [GROUP]}, "deployment": {}}


def table(name, **properties):
    workspace = ("/subscriptions/bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb/resourceGroups/aif60-esml-common-sdc-dev-001"
                 "/providers/Microsoft.OperationalInsights/workspaces/la-cmn-sdc-dev-wbjs3-001")
    return {"id": workspace + "/tables/" + name, "name": name, "properties": {
        "plan": "Analytics", "retentionInDays": 30, "totalRetentionInDays": 30, "archiveRetentionInDays": 0,
        "retentionInDaysAsDefault": True, "totalRetentionInDaysAsDefault": True, "protectionLevel": "General",
        "provisioningState": "Succeeded", "schema": {"name": name, "tableType": "Microsoft"}} | properties}


OLD = table("ACSCallAutomationStreamingUsage")
RECASED = table("AcsCallAutomationStreamingUsage")


def test_a_recased_table_name_keeps_its_fingerprint():
    assert fl.observed_digest(TABLE, RECASED) == fl.observed_digest(TABLE, OLD)


@pytest.mark.parametrize("change", [{"plan": "Basic"}, {"retentionInDays": 90}, {"protectionLevel": "Protected"}])
def test_a_table_setting_change_still_counts(change):
    assert fl.observed_digest(TABLE, table("AcsCallAutomationStreamingUsage", **change)) != fl.observed_digest(TABLE, OLD)


def test_other_resources_keep_their_exact_identity():
    vault = GROUP + "/providers/microsoft.keyvault/vaults/kv1"
    body = {"id": vault, "name": "kv1", "properties": {}}
    assert fl.observed_digest(vault, body) != fl.observed_digest(vault, body | {"name": "KV1"})


@pytest.fixture
def observed(monkeypatch):
    def run(body):
        monkeypatch.setattr(fl, "collect_resource_closure", lambda _cloud, scopes, versions=None: (
            {"groups": [GROUP], "resources": {TABLE: {"api_version": "2026-03-01"}}, "references": {},
             "collections": {}}, {TABLE: body}))
        monkeypatch.setattr(fl, "foundry_readiness_observations", lambda document, receipt: {})
        monkeypatch.setattr(fl, "foundry_closure_versions", lambda *args: {})
        monkeypatch.setattr(fl, "foundry_inventory_observations",
                            lambda document, closure, bodies: {key: {} for key in closure["resources"]})
        monkeypatch.setattr(fl, "foundry_side_resources", lambda *args: {})
        monkeypatch.setattr(fl, "verify_bootstrap_final_closure", lambda *args: None)
        previous = {TABLE: {"body_hash": fl.observed_digest(TABLE, OLD), "api_version": "2026-03-01"}}
        return fl.observe_foundry_phase(object(), DOCUMENT, PHASE, [], previous, {"deployments": []}, lambda s: None)
    return run


def test_the_phase_observation_accepts_a_recased_microsoft_table(observed):
    record = observed(RECASED)
    assert record["resources"][TABLE]["body_hash"] == fl.observed_digest(TABLE, OLD)


def test_a_changed_instance_still_blocks_and_is_named(observed, capsys):
    with pytest.raises(fl.Blocked, match="^native-foundry-phase-instance-changed$"):
        observed(table("AcsCallAutomationStreamingUsage", plan="Basic"))
    assert TABLE in capsys.readouterr().err
