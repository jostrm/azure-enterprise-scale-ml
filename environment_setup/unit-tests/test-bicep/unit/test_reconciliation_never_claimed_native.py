"""Offline: an operation whose native stage refused before any native claim reconciles as not completed.

aif-156 (2026-12-09, video 11 Scenario 6, continuation 39db60f1, run 2867): the continuation waited 4 h 15 min for
approval while the laptop was offline, so its deletion manifest had expired when Execute started. The outer admission
claim was taken, then validate_manifest refused before any native claim: no runs/<id>.claim.json, run receipt, worker
receipt or cohort record exists, and no native claim is active. The stage was left reconciliation-required, and its
recovery (run 2869) refused with reconciliation-cohort-receipt-required, so nothing could move the factory deletion.
Nothing native ran, so reconciliation hands the outer claim over as not completed and the residual is planned fresh.
A partial absence (any record left, or a native claim still active) keeps failing closed.
"""
import copy

import pytest

from .test_pipeline_lifecycle_reconciliation import (  # noqa: F401 (fixture)
    reconciliation, fixture, install_native_evidence, reprepare, acquire_and_execute,
)


def never_claimed(case):
    store, stage = case[1], case[4]
    document = stage["manifests"][0]
    records = store.value["records"]
    cohort = store.value["active"]["cohort_hash"]
    for suffix in (".claim.json", ".json", ".worker.json"):
        records.pop("runs/" + document["run_id"] + suffix, None)
    records.pop("cohorts/" + cohort + ".json")
    store.value["active"] = None
    return document


def test_a_native_stage_that_never_claimed_reconciles_as_not_completed(reconciliation, monkeypatch):
    case = fixture(reconciliation, 6)
    service, store, _, _, _, record, *_ = case
    never_claimed(case)
    before = copy.deepcopy(store.value["records"])
    _, calls = install_native_evidence(reconciliation, case, monkeypatch)
    stage = reprepare(case)
    assert stage["reconciliation"]["completed_outcome"] is False
    assert stage["reconciliation"]["requires_reprepare"] is True
    result = acquire_and_execute(service, stage, record)
    assert result["verified"] is True and result["requires_reprepare"] is True
    assert not any("/44" in path for path in calls), "a worker that was never dispatched is never looked up"
    assert len(store.writes) == 1
    assert all(store.value["records"][key] == value for key, value in before.items() if key.startswith("runs/"))


@pytest.mark.parametrize("left", [".claim.json", ".json", ".worker.json", "active"])
def test_a_partial_absence_still_fails_closed(reconciliation, monkeypatch, left):
    case = fixture(reconciliation, 6)
    store = case[1]
    kept = copy.deepcopy(store.value)
    document = never_claimed(case)
    if left == "active":
        store.value["active"] = kept["active"]
    else:
        key = "runs/" + document["run_id"] + left
        store.value["records"][key] = kept["records"][key]
    install_native_evidence(reconciliation, case, monkeypatch)
    with pytest.raises(ValueError, match="reconciliation-"):
        reprepare(case)
    assert store.writes == []
