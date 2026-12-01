"""Offline: ARM provisioningState is compared in any casing; AI Search spells it "succeeded".

aif-170 run 2708 (2026-12-01): the project worker 2709 succeeded, then the completed-effect reconciliation stopped with
reconciliation-completed-resource-not-succeeded. A live survey of every aif70 resource found one body whose state was
neither "Succeeded" nor absent: Microsoft.Search/searchServices with properties.provisioningState "succeeded". The
worker already accepts it (resource_provisioned, aif89 rehearsal); the reconciliation checks and the full-delete
inventory compared case-sensitively. A failed or in-flight resource still blocks.
"""
import pytest

from .test_factory_lifecycle import fl, ClosureCloud, owned_group_manifest, NSG
from .test_pipeline_lifecycle_reconciliation import (  # noqa: F401  (reconciliation is a fixture)
    reconciliation, completed_case, install_completed_evidence, prepare_completed, acquire_and_execute,
    fixture, install_native_evidence, reprepare, GROUP)


@pytest.mark.parametrize("state, terminal", [
    (None, True), ("Succeeded", True), ("succeeded", True), ("SUCCEEDED", True), ("Failed", True),
    ("failed", True), ("Canceled", True), ("canceled", True), ("Updating", False), ("Accepted", False),
    ("Deleting", False), ("Unknown", False)])
def test_resource_terminal_ignores_casing(state, terminal):
    body = {"properties": {} if state is None else {"provisioningState": state}}
    assert fl.resource_terminal(body) is terminal


def test_completed_reconciliation_accepts_a_lowercase_succeeded_search_service(reconciliation, monkeypatch):
    case = completed_case(reconciliation, 1)
    install_completed_evidence(reconciliation, case, monkeypatch)
    _, store, _, _, stage, _, _, _, cloud, *_ = case
    worker = store.value["records"]["runs/" + stage["manifests"][0]["run_id"] + ".worker.json"]
    cloud.bodies[worker["ownership"][0]["resource_id"]]["properties"]["provisioningState"] = "succeeded"
    stage = prepare_completed(case)
    service, store, _, _, _, record, *_ = case
    result = acquire_and_execute(service, stage, record)
    assert result["completed_outcome"] and not result["requires_reprepare"]


def test_native_reconciliation_treats_lowercase_succeeded_as_terminal(reconciliation, monkeypatch):
    case = fixture(reconciliation, 5)
    install_native_evidence(reconciliation, case, monkeypatch)
    case[8].bodies[GROUP.lower()]["properties"]["provisioningState"] = "succeeded"
    try:
        reprepare(case)
    except (ValueError, fl.Blocked) as error:
        assert "reconciliation-resource-not-terminal" not in str(error)


def test_full_delete_inventory_accepts_lowercase_succeeded_and_still_blocks_updating():
    cloud = ClosureCloud()
    cloud.bodies[NSG.lower()]["properties"]["provisioningState"] = "succeeded"
    fl.verify_full_inventory(cloud, owned_group_manifest(cloud))
    cloud = ClosureCloud()
    cloud.bodies[NSG.lower()]["properties"]["provisioningState"] = "updating"
    with pytest.raises(fl.Blocked, match="active-or-unknown-resource-operation"):
        fl.verify_full_inventory(cloud, owned_group_manifest(cloud))
