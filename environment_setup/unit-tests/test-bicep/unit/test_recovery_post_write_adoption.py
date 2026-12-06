"""Rule R (Bug #16 part 2, option R1, approved 2026-12-04): in-place recovery after a stop that already wrote.

A worker that fails after its first write leaves untagged children (private endpoint NICs, secrets, rules) in its own
resource groups. No succeeded receipt owns them, so the residual re-plan stopped in the Execute ownership walk with
`child-ownership-evidence-required` and every such stop cost a fresh factory. The success path already owns a NEW
untagged resource through its tagged parent (`inherited_new_resource_owner`). Rule R applies the same rule to the
failed run, inside the reviewed retained-claim reconciliation:

* the worker records the ids it saw before its first write (`pre_write_inventory`);
* the reconciliation adopts an untagged resource of the run's own groups only when it is not in that list, its tagged
  parent gives exactly the target owner and ARM's `systemData.createdAt` lies inside the claim window (R1);
* the audited adoption is published to the journal and verified by the residual worker against the audit hash.
"""

import copy
from unittest.mock import Mock

import pytest

from .test_factory_lifecycle import (
    fl, GROUP, PlanCloud, ROOT, scoped_manifest, seal, simple_plan_closure,
)
from .test_pipeline_lifecycle_reconciliation import (  # noqa: F401 - pytest fixture
    acquire_and_execute, fixture, install_native_evidence, reconciliation, reprepare,
)

NIC = (GROUP + "/providers/Microsoft.Network/networkInterfaces/pe-nic").lower()
WINDOW_START, WINDOW_END = "2026-12-03T18:00:00+00:00", "2026-12-03T19:00:00+00:00"
INSIDE = "2026-12-03T18:30:00.1234567Z"
ADOPTED = "reconciled-new-during-claim"


def failed_after_write(module, monkeypatch, *, created=INSIDE, listed=False, inventory=True, tags=None):
    case = fixture(module, 3)
    install_native_evidence(module, case, monkeypatch)
    _, store, _, _, stage, _, _, _, cloud, *_ = case
    manifest = stage["manifests"][0]
    worker = store.value["records"]["runs/" + manifest["run_id"] + ".worker.json"]
    existing = sorted(key for key in cloud.bodies if key != GROUP.lower())
    if inventory:
        worker["pre_write_inventory"] = {"observed_at": WINDOW_START,
                                         "resource_ids": existing + ([NIC] if listed else [])}
    worker["updated_at"] = WINDOW_END
    body = {"id": NIC, "etag": "e1", "properties": {"provisioningState": "Succeeded"}}
    if created is not None:
        body["systemData"] = {"createdAt": created, "createdByType": "Application"}
    if tags is not None:
        body["tags"] = tags
    cloud.bodies[NIC] = body
    return case


def owner_of(stage):
    return {key: stage["manifests"][0]["target"][key] for key in ("factory_id", "scaleset_id")}


def rows(stage):
    return {row["id"]: row for child in stage["reconciliation"]["evidence"]["children"] for row in child["resources"]}


def test_a_new_untagged_child_created_inside_the_claim_window_is_adopted_and_audited(reconciliation, monkeypatch):
    case = failed_after_write(reconciliation, monkeypatch)
    service, store, _, _, _, record, *_ = case
    stage = reprepare(case)
    row = rows(stage)[NIC]
    assert row["ownership_source"] == ADOPTED and row["owner"] == owner_of(stage)
    assert [key for key, value in rows(stage).items() if value["ownership_source"] == ADOPTED] == [NIC]
    result = acquire_and_execute(service, stage, record)
    assert result["verified"] is True and result["azure_writes"] is False
    audit = store.value["records"][stage["reconciliation"]["audit_record"]]
    audited = [item for child in audit["observed"]["children"] for item in child["resources"] if item["id"] == NIC]
    assert audited and audited[0]["ownership_source"] == ADOPTED


@pytest.mark.parametrize("defect", ["listed-before-write", "created-before-window", "created-after-window",
                                    "no-system-data", "no-pre-write-inventory", "foreign-tag"])
def test_an_untagged_child_without_proof_of_creation_by_the_run_is_never_adopted(reconciliation, monkeypatch, defect):
    options = {"listed-before-write": {"listed": True},
               "created-before-window": {"created": "2026-12-03T17:40:00Z"},
               "created-after-window": {"created": "2026-12-03T19:20:00Z"},
               "no-system-data": {"created": None},
               "no-pre-write-inventory": {"inventory": False},
               "foreign-tag": {"tags": {fl.TAG_KEYS["factory_id"]: "other-factory",
                                        fl.TAG_KEYS["scaleset_id"]: "other-scale"}}}[defect]
    case = failed_after_write(reconciliation, monkeypatch, **options)
    stage = reprepare(case)
    assert rows(stage)[NIC]["ownership_source"] != ADOPTED


def finalized(case, stage):
    service, store, _, _, _, record, *_ = case
    result = acquire_and_execute(service, stage, record)
    record["status"] = "continuation-required"
    record["stages"][0].update(status="succeeded", receipt=result)
    store.value["records"]["pipeline-lifecycle/" + record["operation_id"] + ".json"] = copy.deepcopy(record)
    return store.value["records"][stage["reconciliation"]["audit_record"]]


def test_the_journal_publishes_audited_adoptions_for_the_residual_plan(reconciliation, monkeypatch):
    from pipeline_lifecycle_adapters import RepositoryJournal
    case = failed_after_write(reconciliation, monkeypatch)
    stage = reprepare(case)
    audit = finalized(case, stage)
    known = RepositoryJournal(case[1]).ownership(stage["manifests"][0]["target"]["factory_id"])
    assert known[NIC] == {"owner": owner_of(stage), "ownership_source": "reconciliation-audit",
                          "ownership_evidence": {"audit_record": stage["reconciliation"]["audit_record"],
                                                 "audit_hash": fl.digest(audit)}}


def audit_case(reconciliation, monkeypatch):
    case = failed_after_write(reconciliation, monkeypatch)
    stage = reprepare(case)
    audit = finalized(case, stage)
    manifest, cloud = stage["manifests"][0], case[8]
    store = fl.coordination(cloud, manifest)
    # The worker reads the audit through the single-writer store: a GET of the audit path is allowed (here 404,
    # because the offline cloud keeps its own state copy), any write to it is not.
    assert store.request("GET", stage["reconciliation"]["audit_record"], allowed=(200, 404))[0] == 404
    with pytest.raises(fl.Blocked, match="single-writer-record-path-invalid"):
        store.request("PUT", stage["reconciliation"]["audit_record"], data={})
    locks = Mock()
    locks.request.side_effect = lambda method, name, **_: (
        (200, {}, copy.deepcopy(audit)) if method == "GET" and name == stage["reconciliation"]["audit_record"]
        else pytest.fail("unexpected store access " + method + " " + name))
    evidence = {"audit_record": stage["reconciliation"]["audit_record"], "audit_hash": fl.digest(audit)}
    resources = {NIC: {"body_hash": rows(stage)[NIC]["metadata"]["body_hash"]}}
    return stage, locks, evidence, resources


def test_the_residual_worker_owns_an_adopted_child_only_through_the_exact_audit(reconciliation, monkeypatch):
    stage, locks, evidence, resources = audit_case(reconciliation, monkeypatch)
    owner = fl.existing_receipt_owner(locks, {NIC: evidence}, NIC, resources, {})
    assert owner == owner_of(stage)
    drift = []
    changed = {NIC: {"body_hash": "f" * 64}}
    assert fl.existing_receipt_owner(locks, {NIC: evidence}, NIC, changed, {}, drift=drift) == owner_of(stage)
    assert drift == [NIC]
    with pytest.raises(fl.Blocked, match="child-ownership-receipt-unverified"):
        fl.existing_receipt_owner(locks, {NIC: {**evidence, "audit_hash": "a" * 64}}, NIC, resources, {})
    other = (GROUP + "/providers/Microsoft.Network/networkInterfaces/not-adopted").lower()
    with pytest.raises(fl.Blocked, match="child-instance-ownership-unverified"):
        fl.existing_receipt_owner(locks, {other: evidence}, other, {other: resources[NIC]}, {})


def test_a_manifest_accepts_audit_evidence_but_no_other_shape(reconciliation, monkeypatch):
    stage, _, evidence, _ = audit_case(reconciliation, monkeypatch)
    document = copy.deepcopy(stage["manifests"][0])
    document["deployment"]["known_ownership"] = {NIC: evidence}
    seal(document)
    fl._validate_manifest(document)
    document["deployment"]["known_ownership"] = {NIC: {**evidence, "audit_record": "runs/elsewhere.json"}}
    seal(document)
    with pytest.raises(fl.Blocked, match="invalid-known-ownership-evidence"):
        fl._validate_manifest(document)


def test_the_worker_records_its_pre_write_inventory_with_the_first_write(monkeypatch):
    document, templates = scoped_manifest(())
    cloud = PlanCloud(document, templates)
    document["locks"]["coordination_hash"] = fl.digest(cloud.enrollment)
    seal(document)
    locks = fl.BlobLocks(cloud, document)
    locks.acquire()
    locks.claim_run()
    before = sorted(key for key in cloud.bodies if key != GROUP.lower())
    persisted = []
    original = fl.BlobLocks.request

    def spy(self, method, name, data=None, *args, **kwargs):
        if method == "PUT" and name.endswith(".worker.json") and isinstance(data, dict):
            persisted.append(copy.deepcopy(data))
        return original(self, method, name, data, *args, **kwargs)

    monkeypatch.setattr(fl.BlobLocks, "request", spy)
    monkeypatch.setattr(fl, "_verify_source", lambda cloud, root, source, **kwargs: root)
    monkeypatch.setattr(fl, "collect_resource_closure", simple_plan_closure)
    result = fl.run_deployment_worker({"manifest": document, "lease_context": locks.held},
                                      ROOT, document["run_id"], document["manifest_hash"], cloud=cloud, sleep=Mock())
    assert result["status"] == "succeeded"
    inventory = result["pre_write_inventory"]
    assert inventory["resource_ids"] == before
    assert inventory["observed_at"] <= result["updated_at"]
    first_write = next(receipt for receipt in persisted if receipt.get("mutation_started"))
    assert first_write["pre_write_inventory"] == inventory
