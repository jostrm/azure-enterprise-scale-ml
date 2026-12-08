"""A recovery of a finalized retained-claim reconciliation re-observes it and plans the residual at the new commit.

aif-156 (2026-12-08, video 11 Scenario 6): reconciliation 192e4d39 (recovery of ed180e6f, run 2846) reached
continuation-required and its native finalizer succeeded, but its Execute job had failed on a one-off Azure DevOps 400
after the work was done. The continuation 2847 then observed it while 2846's read-only waiter still ran, refused with
ancestor-mutating-job-not-succeeded, and left it reconciliation-required. Its recovery (run 2851) refused with
reconciliation-exact-native-stage-required: a reconciliation has no native stage of its own to reconcile again, so the
operation could never move. A recovery of a reconciliation whose admission is released and whose finalization
succeeded now re-observes it (the same read-only observation every continuation does) and, only when that verifies
continuation-required, prepares the residual native plan as the recovery: at a proven newer purple commit if the
request carries one. No native write is replayed and nothing is prepared when the observation does not verify.
"""

import copy

import pytest

from .test_pipeline_lifecycle_reconciliation import reconciliation  # noqa: F401 (fixture)
from .test_factory_lifecycle import seal, workspace  # noqa: F401 (fixture)
from .test_recovery_newer_source_commit import (
    Compare, NEW, SOURCE_API, advanced_reconciliation, engine_case, newer, residual_planner,
)

LATER = "c0de" * 10


def finalized_reconciliation(module, monkeypatch, compare):
    """A recovery reconciliation that ran newer code (old -> NEW), was finalized, then left reconciliation-required."""
    engine, planner, provider, data, prior, cloud, review = engine_case(module, monkeypatch, 6, "ado", compare)
    request = newer(data)
    prepared = engine.prepare_recovery(prior["operation_id"], request, prior["plan_hash"])
    result = engine.execute(prepared["operation_id"], request, prepared["plan_hash"])
    review.verify_finalizer.return_value = {"operation_id": result["operation_id"], "plan_hash": result["plan_hash"]}
    finalized = engine.finalize(result["operation_id"], request, result["plan_hash"])
    assert finalized["status"] == "continuation-required" and finalized["finalization"]["status"] == "succeeded"
    revision, record = engine._load(finalized["operation_id"])
    record["status"] = "reconciliation-required"
    record["stages"][0]["status"] = "reconciliation-required"
    record["error_code"] = "ancestor-mutating-job-not-succeeded"
    engine._save(revision, record)
    calls = []

    def residual(snapshot, parent, operation_id, **kwargs):
        calls.append({"snapshot": copy.deepcopy(snapshot), "parent": parent["operation_id"], **kwargs})
        native = copy.deepcopy(parent["plan"]["stages"][0]["manifests"][0])
        native["run_id"] = "residual-" + operation_id
        return {"stages": [{"id": "lifecycle", "kind": "lifecycle", "manifests": [native]}],
                "origin": engine.review.origin(snapshot)}
    planner.prepare_residual.side_effect = residual
    import pipeline_lifecycle_recovery as recovery

    def finalized(value):
        """finalized_snapshot builds from real request bindings (tested on real inputs elsewhere); this fixture's
        snapshot has none, so the stand-in only checks it is reached after the re-observation verified."""
        assert value["status"] == "continuation-required" and value["finalization"]["status"] == "succeeded"
        return recovery.advanced_snapshot(value, copy.deepcopy(value["snapshot"]))
    monkeypatch.setattr(recovery, "finalized_snapshot", finalized)
    return engine, planner, provider, data, record, calls


def test_a_finalized_reconciliation_left_unverified_is_reobserved_and_recovered_as_its_residual_at_the_new_commit(
        reconciliation, monkeypatch):
    from pipeline_lifecycle import digest
    compare = Compare("ahead")
    engine, planner, provider, data, record, calls = finalized_reconciliation(reconciliation, monkeypatch, compare)
    old = data["source"]["commit"]
    request = newer(data, LATER)
    prepared = engine.prepare_recovery(record["operation_id"], request, record["plan_hash"])
    assert planner.prepare_recovery.call_count == 1, "no second reconciliation of the native stage"
    assert engine.status(record["operation_id"])["status"] == "continuation-required"
    [call] = calls
    assert call["parent"] == record["operation_id"] and call["snapshot"]["source"]["commit"] == LATER
    advance = call["source_advance"]
    assert advance["from"] == old and advance["to"] == LATER and advance["proof"]["head"] == LATER
    assert compare.calls[-1] == f"{SOURCE_API}/compare/{old}...{LATER}"
    plan = prepared["plan"]
    assert plan["recovery_of"] == {"operation_id": record["operation_id"], "plan_hash": record["plan_hash"]}
    assert plan["input_snapshot_hash"] == digest(request) and plan["residual_source_advance"] == advance
    assert "source_advance" not in plan, "the residual's own snapshot is already at the new commit"
    assert prepared["snapshot"]["source"]["commit"] == LATER and prepared["status"] == "prepared"
    again = engine.prepare_recovery(record["operation_id"], request, record["plan_hash"])
    assert again["operation_id"] == prepared["operation_id"] and len(calls) == 1


def test_the_bound_input_commit_needs_no_advance(reconciliation, monkeypatch):
    engine, planner, provider, data, record, calls = finalized_reconciliation(reconciliation, monkeypatch, Compare())
    prepared = engine.prepare_recovery(record["operation_id"], newer(data), record["plan_hash"])
    [call] = calls
    assert call["snapshot"]["source"]["commit"] == NEW and call.get("source_advance") is None
    assert "residual_source_advance" not in prepared["plan"]


def test_nothing_is_prepared_when_the_reobservation_does_not_verify(reconciliation, monkeypatch):
    from pipeline_lifecycle import PipelineError
    engine, planner, provider, data, record, calls = finalized_reconciliation(reconciliation, monkeypatch, Compare())

    def refused(stage, value):
        raise PipelineError("reconciliation-durable-result-changed")
    monkeypatch.setattr(engine.executor, "observe", refused)
    with pytest.raises(PipelineError, match="^recovery-reconciliation-outcome-unverified$"):
        engine.prepare_recovery(record["operation_id"], newer(data, LATER), record["plan_hash"])
    assert calls == [] and planner.prepare_recovery.call_count == 1
    assert engine.status(record["operation_id"])["status"] == "reconciliation-required"


def test_any_other_request_change_is_refused_before_the_reobservation(reconciliation, monkeypatch):
    from pipeline_lifecycle import PipelineError
    engine, planner, provider, data, record, calls = finalized_reconciliation(reconciliation, monkeypatch, Compare())
    changed = copy.deepcopy(data)
    changed["request"]["scenario"] = 5
    before = copy.deepcopy(provider.value)
    with pytest.raises(PipelineError, match="^snapshot-changed$"):
        engine.prepare_recovery(record["operation_id"], newer(changed, LATER), record["plan_hash"])
    assert calls == [] and provider.value == before


def test_the_residual_accepts_an_explicit_reviewed_advance_and_nothing_else(reconciliation):
    from uuid import uuid4
    service, snapshot, stage, record = advanced_reconciliation(reconciliation)
    old = snapshot["source"]["commit"]
    planner = residual_planner(stage)
    advance = {"from": old, "to": LATER, "proof": {"base": old, "head": LATER}}
    result = service.prepare_residual(newer(snapshot, LATER), record, str(uuid4()), planner=planner,
                                      source_advance=advance)
    assert planner.prepare.call_args.args[0]["source"]["commit"] == LATER
    assert all(doc["source"]["commit"] == LATER for child in result["stages"] for doc in child["manifests"])
    for candidate, given in ((newer(snapshot, "beef" * 10), advance),
                             (newer(snapshot, LATER), {**advance, "from": "d4" * 20}),
                             (newer(snapshot, LATER), {**advance, "to": "beef" * 10})):
        with pytest.raises(ValueError, match="reconciliation-residual-(finalization-required|source-advance-mismatch)"):
            service.prepare_residual(candidate, record, str(uuid4()), planner=residual_planner(stage),
                                     source_advance=given)
