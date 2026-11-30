"""Offline: in the Execute ownership walk, a resource whose own receipt row's body hash drifted warns, never blocks.

aif90 worker 2667 (2026-11-30): COMMON's receipt (08:29 UTC) recorded all 699 Log Analytics tables of the common
workspace. By 09:08 UTC Azure had updated the schema of one Microsoft-owned table (ACSCallAutomationStreamingUsage),
so its body hash no longer matched its receipt row, and the project's Execute stopped with
child-instance-ownership-unverified before any write. Standing rule (2026-10-30): hash comparisons warn and the live
check decides; the delete walk already does this (aif-145 Scenario 4). The receipt row for exactly this resource id
still has to exist and name this factory and scale set; inherited ownership (Rule T tables, Rule D topics) stays strict.
"""
import json

import pytest

from .test_factory_lifecycle import fl, ROOT, COMMON

RUN = "11111111-2222-4333-8444-555555555555"
WORKSPACE = (COMMON + "/providers/Microsoft.OperationalInsights/workspaces/la-common").lower()
TABLE = WORKSPACE + "/tables/acscallautomationstreamingusage"
TARGET = {"factory_id": "factory-a", "scaleset_id": "Stage001"}


class Receipts:
    def __init__(self, body):
        self.body = body

    def request(self, method, name, data=None, headers=None, allowed=(200,), query=""):
        assert method == "GET" and name == "runs/" + RUN + ".worker.json"
        return 200, {}, json.loads(json.dumps(self.body))


def walk(owner=TARGET, own_rows=(WORKSPACE, TABLE), known_ids=(WORKSPACE, TABLE)):
    body = {"schema": 1, "run_id": RUN, "status": "succeeded", "manifest_hash": fl.digest({"m": 1}),
            "target": dict(TARGET),
            "ownership": [{"resource_id": key, "owner": dict(owner), "body_hash": fl.digest({"id": key})}
                          for key in own_rows]}
    evidence = {"run_id": RUN, "receipt_hash": fl.digest(body)}
    known = {key: dict(evidence) for key in known_ids}
    resources = {key: {"body_hash": fl.digest({"id": key})} for key in (WORKSPACE, TABLE)}
    return Receipts(body), known, resources


def test_own_receipt_row_drift_is_recorded_and_the_owner_kept():
    locks, known, resources = walk()
    resources[TABLE]["body_hash"] = fl.digest({"schema": "updated by Azure"})
    drift = []
    assert fl.existing_receipt_owner(locks, known, TABLE, resources, {}, drift=drift) == TARGET
    assert drift == [TABLE]


def test_without_a_drift_list_own_receipt_row_drift_still_blocks():
    locks, known, resources = walk()
    resources[TABLE]["body_hash"] = fl.digest({"schema": "updated by Azure"})
    with pytest.raises(fl.Blocked, match="child-instance-ownership-unverified"):
        fl.existing_receipt_owner(locks, known, TABLE, resources, {})


def test_drifted_row_of_another_factory_still_blocks():
    locks, known, resources = walk(owner={"factory_id": "factory-b", "scaleset_id": "Stage001"})
    resources[TABLE]["body_hash"] = fl.digest({"schema": "updated by Azure"})
    with pytest.raises(fl.Blocked, match="child-receipt-target-mismatch"):
        fl.existing_receipt_owner(locks, known, TABLE, resources, {}, drift=[])


def test_resource_missing_from_its_receipt_still_blocks():
    locks, known, resources = walk(own_rows=(WORKSPACE,))
    with pytest.raises(fl.Blocked, match="child-instance-ownership-unverified"):
        fl.existing_receipt_owner(locks, known, TABLE, resources, {}, drift=[])


def test_inherited_table_ownership_stays_strict_on_a_changed_workspace():
    locks, known, resources = walk(own_rows=(WORKSPACE,), known_ids=(WORKSPACE,))
    resources[WORKSPACE]["body_hash"] = fl.digest({"changed": True})
    drift = []
    with pytest.raises(fl.Blocked, match="child-instance-ownership-unverified"):
        fl.existing_receipt_owner(locks, known, TABLE, resources, {}, drift=drift)
    assert drift == []


def test_execute_walk_passes_a_drift_list_and_reports_it():
    source = (ROOT / "bootstrap" / "lib" / "factory_lifecycle.py").read_text(encoding="utf-8")
    start = source.index('evidence = document["deployment"].get("known_ownership", {}).get(key, {})')
    walk_source = source[start:start + 1200]
    assert "bodies=current_bodies, drift=receipt_drift)" in walk_source
    assert '"event": "existing-resource-receipt-drift"' in source
