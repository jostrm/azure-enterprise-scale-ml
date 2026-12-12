"""Offline: a factory deletion whose projects were already gone never dispatched a worker, and reconciles.

aif-156 (2026-12-11, video 11 Scenario 6, continuation 1a27084c, run 2873): the review proved project001's group
already absent, so the ordered-project deletion skipped the project pipeline (no worker dispatch, no remote_run, no
pending_dispatch, no worker receipt) and went straight to the common-stage deletes. A runner DNS outage then stopped
the read-back (native-receipt-not-verified). Its recovery (run 2875) refused with
reconciliation-exact-dispatched-run-required, because every ordered-project-pipelines-v1 member was assumed to have
dispatched a worker. A member whose reviewed project rows are all already absent never dispatches one, so it is
reconciled like a local stage. Any dispatch marker, worker receipt, or a project row not proven absent still requires
the exact dispatched run.
"""
import copy

import pytest

from .test_factory_deletion_pipeline import factory_prepared
from .test_factory_deletion_resumed_project import project_stage_done
from .test_factory_lifecycle import fl, seal
from .test_pipeline_lifecycle_reconciliation import (  # noqa: F401 (fixture)
    reconciliation, fixture, install_native_evidence, reprepare, acquire_and_execute,
)
from .test_single_writer_deletion import factory_single_writer, single_writer


def project_rows(document):
    return [row for row in document["deletion"]["resources"] + document["deletion"]["resource_groups"]
            if row["delete"] and row.get("project_number") in document["target"]["project_ids"]]


def projects_absent_case(module, absent=True):
    if absent:  # what run 2873 reviewed: project001's group was already gone
        manifest, cloud, projects = factory_prepared()
        project_stage_done(cloud)
        remote = single_writer(manifest, cloud, "ado")
        manifest["deletion"] = fl.freeze_factory_deletion_pipeline(cloud, manifest, {}, projects)
        seal(manifest)
    else:
        manifest, cloud, remote = factory_single_writer("ado")
    rows = project_rows(manifest)
    assert rows and all(row.get("already_absent") is True for row in rows) is absent
    case = fixture(module, 6, native_case=(manifest, cloud, remote))
    store, document = case[1], case[4]["manifests"][0]
    records = store.value["records"]
    prefix = "runs/" + document["run_id"]
    records.pop(prefix + ".worker.json")
    for receipt in [records[prefix + ".json"]] + records["cohorts/" + store.value["active"]["cohort_hash"]
                                                         + ".json"]["children"]:
        receipt.pop("remote_run")
        receipt.update(status="running", projects_succeeded=True)
    return case


def test_already_absent_projects_never_dispatched_and_reconcile(reconciliation, monkeypatch):
    case = projects_absent_case(reconciliation)
    service, store, *_ = case
    record = case[5]
    _, calls = install_native_evidence(reconciliation, case, monkeypatch)
    stage = reprepare(case)
    assert stage["reconciliation"]["completed_outcome"] is False
    result = acquire_and_execute(service, stage, record)
    assert result["verified"] is True
    assert not any("/_apis/build/builds/44" in path for path in calls), "no worker run is looked up"
    assert len(store.writes) == 1


@pytest.mark.parametrize("marker", ["remote_run", "pending_dispatch", "worker", "project-present"])
def test_any_dispatch_trace_still_requires_the_exact_run(reconciliation, monkeypatch, marker):
    case = projects_absent_case(reconciliation, absent=marker != "project-present")
    store, document = case[1], case[4]["manifests"][0]
    records = store.value["records"]
    run = records["runs/" + document["run_id"] + ".json"]
    if marker == "pending_dispatch":
        run["pending_dispatch"] = {"kind": "ado", "pipeline_id": 8}
    elif marker == "worker":
        records["runs/" + document["run_id"] + ".worker.json"] = {
            "schema": 1, "run_id": document["run_id"], "manifest_hash": document["manifest_hash"],
            "source_commit": document["source"]["commit"], "target": document["target"], "status": "running"}
    elif marker == "remote_run":
        run["remote_run"] = {"kind": "ado", "pipeline_id": 8}
    install_native_evidence(reconciliation, case, monkeypatch)
    with pytest.raises(ValueError, match="reconciliation-"):
        reprepare(case)
    assert store.writes == []
