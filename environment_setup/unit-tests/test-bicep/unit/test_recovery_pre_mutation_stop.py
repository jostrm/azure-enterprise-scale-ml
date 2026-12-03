"""Bug #13 / #16: a native run that stopped before any Azure write can be recovered in place.

When the worker refuses before mutating (what-if drift, provider 503, template mismatch), ``abort()``
frees the inner single-writer claim (``active: null``) but the outer admission claim stays retained.
Reconciliation used to read ``active is None`` as "the native run completed" and demand succeeded
receipts (``reconciliation-completed-native-success-required``), so the factory could never be used
again. A blocked, never-dispatched receipt is proof that nothing was written: the reviewed recovery
retires the stopped claim (no Azure write) and asks for a fresh native plan on the same factory.
"""

import copy

import pytest

from .test_factory_lifecycle import fl
from .test_pipeline_lifecycle_reconciliation import (  # noqa: F401 - pytest fixture
    acquire_and_execute, fixture, prepare_completed, reconciliation,
)


def stopped_before_mutation(module, scenario, provider="ado"):
    case = fixture(module, scenario, provider)
    _, store, _, _, stage, _, _, observed, *_ = case
    run_id = stage["manifests"][0]["run_id"]
    store.value["active"] = None
    receipt = store.value["records"]["runs/" + run_id + ".json"]
    receipt.update(status="blocked", mutation_started=False, error_code="native-foundry-preview-changed")
    receipt.pop("remote_run", None)
    store.value["records"].pop("runs/" + run_id + ".worker.json", None)
    observed["children"][0]["worker"] = None
    return case


@pytest.mark.parametrize("provider", ["ado", "gha"])
@pytest.mark.parametrize("scenario", [1, 2, 3])
def test_a_run_blocked_before_any_write_is_retired_and_replanned_in_place(reconciliation, scenario, provider):
    import lifecycle_admission as outer
    case = stopped_before_mutation(reconciliation, scenario, provider)
    service, store, _, prior, _, record, *_ = case
    before = copy.deepcopy(store.value)
    stage = prepare_completed(case)
    proposal = stage["reconciliation"]
    assert proposal["completed_outcome"] is False
    assert proposal["requires_reprepare"] is True and proposal["continuation_required"] is False
    result = acquire_and_execute(service, stage, record)
    assert result["verified"] is True and result["requires_reprepare"] is True
    assert result["completed_outcome"] is False and result["azure_writes"] is False
    assert len(store.writes) == 1 and store.value["active"] is None
    admission = store.value["records"][outer.RECORD]
    assert admission["claim"]["operation_id"] == record["operation_id"]
    retired = admission["history"][prior["admission_claim"]["id"]]
    assert retired["observation"]["status"] == "reconciled-not-completed"
    for key, value in before["records"].items():
        if key.startswith("runs/"):
            assert store.value["records"][key] == value


@pytest.mark.parametrize("defect", ["mutation-started", "remote-run", "worker", "pending"])
def test_a_stop_that_may_have_written_still_needs_exact_success(reconciliation, defect):
    case = stopped_before_mutation(reconciliation, 3)
    _, store, _, _, stage, *_ = case
    prefix = "runs/" + stage["manifests"][0]["run_id"]
    receipt = store.value["records"][prefix + ".json"]
    if defect == "mutation-started":
        receipt["mutation_started"] = True
    elif defect == "remote-run":
        receipt["remote_run"] = {"kind": "ado", "run_id": 44, "pipeline_id": 8}
    elif defect == "worker":
        store.value["records"][prefix + ".worker.json"] = {
            "schema": 1, "run_id": receipt["run_id"], "manifest_hash": receipt["manifest_hash"],
            "source_commit": receipt["source_commit"], "target": receipt["target"], "status": "blocked"}
    else:
        receipt["pending_dispatch"] = {"pipeline_id": 8}
    with pytest.raises((ValueError, fl.Blocked), match="reconciliation-"):
        prepare_completed(case)
    assert store.writes == []
