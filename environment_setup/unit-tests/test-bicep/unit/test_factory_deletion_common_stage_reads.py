"""A factory deletion's common stage verifies the complete inventory before its first DELETE and after its last; each
DELETE re-reads only its own row (aif-156 Scenario 6, 2026-12-08: under ARM throttling, worker run 2854 re-read about
1,700 ARM paths before every common-stage DELETE, 4-28 minutes each, and removed about 11 rows before the 300-minute
job limit cancelled it)."""

import copy
import json

import pytest

from .test_factory_lifecycle import fl, COMMON, OWNER, seal, workspace, no_real_services
from .test_selective_project_deletion import tagged
from .test_factory_deletion_pipeline import factory_prepared

NAMES = ("common-ip", "common-ip-2", "common-ip-3")


def common_ip(name):
    return COMMON + "/providers/Microsoft.Network/publicIPAddresses/" + name


IPS = {COMMON + "/providers/Microsoft.Network/publicIPAddresses/" + name for name in NAMES}


def common_stage(workspace, monkeypatch):
    document, cloud, projects = factory_prepared()
    for name in NAMES[1:]:
        cloud.bodies[common_ip(name).lower()] = tagged(
            common_ip(name), "Microsoft.Network/publicIPAddresses",
            {key: value for key, value in OWNER.items() if key != "project_id"})
    document["deletion"] = fl.freeze_factory_deletion_pipeline(cloud, document, {}, projects)
    seal(document)
    assert {row["id"] for row in document["deletion"]["resources"]
            if row["delete"] and row.get("project_number") is None} == {common_ip(name) for name in NAMES}
    source = workspace / "source"
    source.mkdir()
    monkeypatch.setattr(fl, "verify_source", lambda *args: source)
    monkeypatch.setattr(fl, "_verify_source", lambda *args, **kwargs: source)
    stage = {"common": False}

    def dispatch(actual_cloud, locks, actual, source_root, receipt, persist):
        result = fl.run_deployment_worker(json.loads(fl.protected_worker_envelope(actual, locks)), source_root,
                                          actual["run_id"], actual["manifest_hash"], cloud=actual_cloud,
                                          sleep=lambda _: None)
        assert result["status"] == "succeeded", result
        receipt.update(remote_run={"kind": "ado", "pipeline_id": 8, "run_id": 44}, remote_terminal=True)
        stage["common"] = True

    monkeypatch.setattr(fl, "ado_scoped", dispatch)
    walks = []
    complete = fl.verify_project_inventory

    def counted(cloud, document, removed=()):
        if stage["common"]:
            walks.append(sorted(removed))
        return complete(cloud, document, removed)

    monkeypatch.setattr(fl, "verify_project_inventory", counted)
    return document, cloud, source, walks


def test_common_stage_reads_the_complete_inventory_before_and_after_not_per_delete(workspace, monkeypatch):
    document, cloud, source, walks = common_stage(workspace, monkeypatch)
    run = workspace / "execution"
    result = fl.execute_factory_deletion_cohort([document], source, run, run / "receipt.json",
                                                cloud_factory=lambda _: cloud)
    assert result["status"] == "succeeded", result
    assert {common_ip(name) for name in NAMES} <= set(cloud.deleted)
    assert len(walks) == 2, walks


def test_a_common_row_changed_after_the_stage_began_blocks_before_its_own_delete(workspace, monkeypatch):
    document, cloud, source, _ = common_stage(workspace, monkeypatch)
    arm = cloud.arm

    def changing(method, resource_id, api_version, allowed=(200,), headers=None):
        answer = arm(method, resource_id, api_version, allowed, headers)
        if method == "DELETE" and resource_id in IPS:
            for name in NAMES:
                body = cloud.bodies.get(common_ip(name).lower())
                if body is not None:
                    body["tags"]["changed-by"] = "someone-else"
        return answer

    cloud.arm = changing
    run = workspace / "execution"
    result = fl.execute_factory_deletion_cohort([document], source, run, run / "receipt.json",
                                                cloud_factory=lambda _: cloud)
    assert result["status"] == "reconciliation-required", result
    assert result["error_code"] == "factory-delete-resource-changed"
    assert len([identifier for identifier in cloud.deleted if identifier in IPS]) == 1


@pytest.mark.parametrize("reviewed", [True, False])
def test_per_row_check_accepts_only_the_reviewed_managed_group_cascade(reviewed):
    document, cloud, _ = factory_prepared()
    module = fl.factory_deletion_module()
    row = copy.deepcopy(next(entry for entry in document["deletion"]["resources"]
                             if entry["id"].lower() == common_ip("common-ip").lower()))
    body = copy.deepcopy(document["deletion"]["bodies"][row["id"].lower()])
    managed = "/subscriptions/" + document["target"]["subscription_id"] + "/resourceGroups/managed-common"
    body.setdefault("properties", {})["managedResourceGroupId"] = managed
    row["depends_on"] = fl.project_resource_dependencies(body)  # as the freeze records the reviewed body
    row["managed_group_ids"] = [managed.lower()] if reviewed else []
    check = module.fresh_row_check(cloud, document, "factory-delete-resource-changed")
    if reviewed:
        check(row, body)
    else:
        with pytest.raises(fl.Blocked, match="factory-delete-resource-changed"):
            check(row, body)


def test_bootstrap_teardown_keeps_its_own_refusal_code():
    document, cloud, _ = factory_prepared()
    module = fl.factory_deletion_module()
    row = next(entry for entry in document["deletion"]["resources"]
               if entry["id"].lower() == common_ip("common-ip").lower())
    body = copy.deepcopy(document["deletion"]["bodies"][row["id"].lower()])
    body["tags"]["changed-by"] = "someone-else"
    with pytest.raises(fl.Blocked, match="bootstrap-teardown-resource-changed"):
        module._teardown_fresh(cloud, document)(row, body)
