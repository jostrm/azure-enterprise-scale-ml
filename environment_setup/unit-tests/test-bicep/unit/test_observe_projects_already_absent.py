"""A factory deletion whose projects were already gone dispatches no worker, and its final proof needs none.

aif-156 (2026-12-14, video 11 Scenario 6, continuation fc1477ce, run 2884): the common stage deleted the last 72 rows
and the common group, and the native receipt said succeeded. The observation that follows then required the remote run
of a project worker (verified-provider-run-required), but none was dispatched because project001's group was already
gone at review (skips_project_dispatch). Every reviewed row is still proven absent in Azure, and any trace of a dispatch
still requires the exact provider run and its worker receipt.
"""
import pytest

from .test_factory_deletion_resumed_project import refrozen
from .test_factory_lifecycle import fl, GROUP, workspace, no_real_services  # noqa: F401
from .test_pipeline_lifecycle_native import commands, complete_arm_response_shapes  # noqa: F401 (autouse fixture)
from .test_pipeline_lifecycle_reconciliation import (  # noqa: F401 (fixture)
    reconciliation, acquire_and_execute, completed_case, install_completed_evidence, prepare_completed,
)
from .test_reconciliation_projects_already_absent import projects_absent_case

RECORD = {"operation_id": "11111111-1111-1111-1111-111111111111"}


def executed(workspace, monkeypatch):
    import pipeline_lifecycle_adapters as adapters
    monkeypatch.setattr(adapters, "fl", fl)
    document, cloud, _ = refrozen()
    cloud.command = commands(document)
    request, worker = cloud.request, "runs/" + document["run_id"] + ".worker.json"

    def storage(method, url, *args, **kwargs):  # as the real transports: a missing receipt is a 404 where allowed
        if method == "GET" and url.endswith(worker) and worker not in cloud.runs and 404 in kwargs.get("allowed", ()):
            return 404, {}, None
        return request(method, url, *args, **kwargs)

    monkeypatch.setattr(cloud, "request", storage)
    source = workspace / "source"
    source.mkdir()
    monkeypatch.setattr(fl, "verify_source", lambda *args: source)
    monkeypatch.setattr(fl, "_verify_source", lambda *args, **kwargs: source)
    monkeypatch.setattr(fl, "ado_scoped", lambda *args: pytest.fail("dispatched"))
    monkeypatch.setattr(fl, "github_scoped", lambda *args: pytest.fail("dispatched"))
    executor = adapters.NativeExecutor(source, workspace / "state", cloud_factory=lambda _: cloud)
    return executor, {"id": "lifecycle", "kind": "lifecycle", "manifests": [document]}, document, cloud


def test_a_deletion_that_dispatched_no_worker_is_verified_from_live_absence(workspace, monkeypatch):
    executor, stage, _, cloud = executed(workspace, monkeypatch)
    result = executor.execute(stage, RECORD)
    assert result["status"] == "succeeded" and result["verified"] is True, result
    child, = result["children"]
    assert child["worker"] is None and "remote_run" not in child["native"]
    assert GROUP.lower() in {value.lower() for value in child["native"]["observed_absent"]}


@pytest.mark.parametrize("trace", ["remote_run", "pending_dispatch", "worker", "project-present"])
def test_any_dispatch_trace_still_requires_the_exact_provider_run(workspace, monkeypatch, trace):
    executor, stage, document, cloud = executed(workspace, monkeypatch)
    fl.execute_factory_deletion_cohort([document], executor.source_root, workspace / "run",
                                       workspace / "run" / "receipt.json", cloud_factory=lambda _: cloud)
    prefix = "runs/" + document["run_id"]
    if trace == "worker":
        cloud.runs[prefix + ".worker.json"] = {"run_id": document["run_id"], "status": "running"}
    elif trace == "project-present":
        for row in document["deletion"]["resource_groups"]:
            row.pop("already_absent", None)  # the review did not prove the project gone
    else:
        cloud.runs[prefix + ".json"][trace] = {"kind": document["route"]["kind"]}
    with pytest.raises(ValueError, match="verified-provider-run-required"):
        executor.observe(stage, RECORD)


def test_the_completed_deletion_is_recovered_without_another_continuation(reconciliation, monkeypatch):
    # What the recovery of fc1477ce meets: no active claim, succeeded receipts, no worker, everything gone.
    case = projects_absent_case(reconciliation)
    monkeypatch.setattr(completed_case.__module__ + ".fixture", lambda *args, **kwargs: case)
    case = completed_case(reconciliation, 6, "ado")
    install_completed_evidence(reconciliation, case, monkeypatch)
    stage = prepare_completed(case)
    result = acquire_and_execute(case[0], stage, case[5])
    assert result["verified"] is True and result["completed_outcome"] is True
    assert result["requires_reprepare"] is False and result["children"][0]["worker"] is None
    assert len(case[1].writes) == 1 and not case[8].deleted
