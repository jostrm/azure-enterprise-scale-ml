"""Offline: a dead read-only Complete waiter does not disqualify a natively finalized ancestor run.

aif-199 run 2701 (2026-12-01): the project worker 2702 succeeded, then the post-worker ancestor proof stopped with
ancestor-provider-run-mismatch. Ancestor runs 2697 and 2698 had "completed failed" only because ADO abandoned their
hosted ObserveScenarioCompletion job after about 80 minutes ("We stopped hearing from agent Azure Pipelines 1"), and
2699's waiter failed once it saw the child fail. Every Prepare, Review, Execute and Finalize row of those runs
succeeded. The Complete waiter reads scenario completion without Azure credentials, so its fate proves nothing about
the ancestor's effect; the mutating jobs and the native finalization proof decide. A failed mutating job still blocks.
"""
import importlib

import pytest

from .test_pipeline_lifecycle_cloud import ancestor_cloud


def finish(provider, run, jobs, *, run_result, waiter_result, failed_job=None):
    run["status"] = "completed"
    run["conclusion" if provider == "gha" else "result"] = run_result
    for row in jobs:
        row["status" if provider == "gha" else "state"] = "completed"
        row["conclusion" if provider == "gha" else "result"] = "success" if provider == "gha" else "succeeded"
    if provider == "gha":
        jobs[-1]["conclusion"] = waiter_result
    else:
        # live 2697/2698 shape: the Complete stage failed and its job was abandoned
        jobs[-2]["result"], jobs[-1]["result"] = "failed", waiter_result
    if failed_job is not None:
        jobs[failed_job]["conclusion" if provider == "gha" else "result"] = "failure" if provider == "gha" else "failed"


@pytest.mark.parametrize("provider, run_result, waiter_result", [
    ("ado", "failed", "abandoned"), ("ado", "failed", "failed"), ("ado", "canceled", "canceled"),
    ("gha", "failure", "failure"), ("gha", "cancelled", "cancelled")])
def test_ancestor_whose_only_failure_is_the_readonly_waiter_is_finalized(provider, run_result, waiter_result):
    helper = importlib.import_module("pipeline_ancestor_runs")
    cloud, _, durable, state, parent, run, jobs, _ = ancestor_cloud(provider)
    finish(provider, run, jobs, run_result=run_result, waiter_result=waiter_result)
    durable.set_state(state)
    assert helper.assert_finalized_run(parent, state=state, request=cloud.state_request)["status"] == "completed"


@pytest.mark.parametrize("provider", ["gha", "ado"])
def test_a_failed_mutating_job_in_a_completed_failed_ancestor_still_blocks(provider):
    helper = importlib.import_module("pipeline_ancestor_runs")
    cloud, _, durable, state, parent, run, jobs, _ = ancestor_cloud(provider)
    finish(provider, run, jobs, run_result="failure" if provider == "gha" else "failed",
           waiter_result="failure" if provider == "gha" else "abandoned", failed_job=2 if provider == "gha" else 5)
    durable.set_state(state)
    with pytest.raises(ValueError, match="ancestor-mutating-job-not-succeeded"):
        helper.assert_finalized_run(parent, state=state, request=cloud.state_request)


@pytest.mark.parametrize("provider", ["gha", "ado"])
def test_a_completed_failed_ancestor_with_a_live_waiter_is_inconsistent_and_blocks(provider):
    helper = importlib.import_module("pipeline_ancestor_runs")
    cloud, _, durable, state, parent, run, jobs, _ = ancestor_cloud(provider)
    run["status"] = "completed"
    run["conclusion" if provider == "gha" else "result"] = "failure" if provider == "gha" else "failed"
    durable.set_state(state)
    with pytest.raises(ValueError, match="ancestor-readonly-completion-required"):
        helper.assert_finalized_run(parent, state=state, request=cloud.state_request)
