"""A recovery of a recovery that already ran newer purple code may advance the source commit again.

aif-156 (2026-12-08, video 11 Scenario 6, recovery run 2849): operation 192e4d39 was itself a recovery of ed180e6f.
Its frozen snapshot stayed at the stuck purple commit (f65a8663) while its own input was bound to the fix it ran
(source_advance f65a8663 -> 2e48fe3a). After the next fix (18a6c5ba) its recovery refused with snapshot-changed:
source_advance rebound the new request to the snapshot's commit, which can never hash to an input bound at
2e48fe3a. The new request must be compared at the commit the record's input was bound to (its advance's "to"),
while the advance it records still starts at the frozen snapshot's commit, so residuals keep their binding.
"""

import copy
import sys

import pytest

from .test_factory_lifecycle import ROOT

sys.path.insert(0, str(ROOT / "bootstrap" / "lib"))

from pipeline_lifecycle import PipelineError, digest  # noqa: E402
from pipeline_lifecycle_recovery import advanced_snapshot, rebind_source, source_advance  # noqa: E402

OLD, MID, NEW = "a1" * 20, "b2" * 20, "c3" * 20


def snapshot():
    return {"request": {"scenario": 6, "provider": "ado", "source_commit": OLD},
            "source": {"commit": OLD, "ref": "refs/heads/main"}, "factory": {"id": "aif-156"}}


def advanced_record():
    """A recovery record like 192e4d39: frozen snapshot at OLD, own input bound at MID."""
    frozen = snapshot()
    return {"snapshot": frozen, "snapshot_hash": digest(frozen),
            "plan": {"input_snapshot_hash": digest(rebind_source(frozen, MID)),
                     "source_advance": {"from": OLD, "to": MID, "proof": {"base": OLD, "head": MID}}}}


def proof(calls):
    def prove(old, new):
        calls.append((old, new))
        return {"base": old, "head": new}
    return prove


def test_a_second_advance_compares_at_the_bound_input_commit_and_starts_at_the_frozen_commit():
    record, calls = advanced_record(), []
    advance = source_advance(record, rebind_source(record["snapshot"], NEW), proof(calls))
    assert calls == [(OLD, NEW)]
    assert advance == {"from": OLD, "to": NEW, "proof": {"base": OLD, "head": NEW}}
    child = {"snapshot": record["snapshot"], "plan": {"source_advance": advance}}
    assert advanced_snapshot(child, record["snapshot"])["source"]["commit"] == NEW


def test_the_bound_input_itself_needs_no_advance():
    record, calls = advanced_record(), []
    assert source_advance(record, rebind_source(record["snapshot"], MID), proof(calls)) is None
    assert calls == []


@pytest.mark.parametrize("what", ["scenario", "factory", "source-ref"])
def test_any_other_change_with_a_second_newer_commit_is_still_refused_before_any_proof(what):
    record, calls = advanced_record(), []
    changed = rebind_source(record["snapshot"], NEW)
    if what == "scenario":
        changed["request"]["scenario"] = 5
    elif what == "factory":
        changed["factory"]["id"] = "aif-157"
    else:
        changed["source"]["ref"] = "refs/heads/other"
    with pytest.raises(PipelineError, match="^snapshot-changed$"):
        source_advance(record, changed, proof(calls))
    assert calls == []


def test_the_frozen_commit_is_no_longer_an_accepted_request_once_the_input_advanced():
    record, calls = advanced_record(), []
    with pytest.raises(PipelineError, match="^snapshot-changed$"):
        source_advance(record, copy.deepcopy(record["snapshot"]), proof(calls))
    assert calls == []


def test_a_record_whose_advance_does_not_start_at_its_frozen_commit_is_refused():
    record = advanced_record()
    record["plan"]["source_advance"]["from"] = "d4" * 20
    with pytest.raises(PipelineError, match="^source-advance-binding-mismatch$"):
        source_advance(record, rebind_source(record["snapshot"], NEW), proof([]))
