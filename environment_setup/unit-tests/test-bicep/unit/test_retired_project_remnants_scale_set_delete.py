"""A scale-set deletion deletes the remnants of a project that was already deleted.

aif-156 (2026-12-04, video 11 Scenario 5, runs 2804 and 2806): Scenario 4 deleted project 002 with
``include_project_subnets: false``, so its NSGs and their rules stayed in the scale set's common group, owned by
project 002 through tags (the NSGs) and through the project's deployment receipt (174 rules and other children).
The register no longer places project 002 in any scale set, so the scale-set deletion's target has no project ids and
Prepare stopped with ``project-ownership-mismatch``. The whole scale set is deleted, so a row whose owner names this
factory and this scale set, and a project the target does not list, is reviewed with ``retired_project_id``. Its
recorded owner stays unchanged, so Execute rechecks tags and receipts exactly. Another scale set or factory still stops
the plan.
"""

from uuid import uuid4

import pytest

from .test_factory_lifecycle import CORE_OWNER, ClosureCloud, NSG, RULE, fl, manifest

RETIRED = "016"
RETIRED_OWNER = {**CORE_OWNER, "project_id": RETIRED}


def tag(cloud, **owner):
    cloud.bodies[NSG.lower()]["tags"] = {fl.TAG_KEYS[key]: value for key, value in owner.items()}


def scale_set_delete():
    document = manifest()
    document["target"]["project_ids"] = []
    return document


def row_of(result, key):
    return next(row for row in result["resources"] if row["id"] == key.lower())


def test_a_deleted_projects_tagged_remnant_is_deleted_with_the_scale_set():
    cloud = ClosureCloud()
    tag(cloud, **RETIRED_OWNER)
    document = scale_set_delete()
    document["deletion"] = fl.freeze_deletion_inventory(cloud, document, {})
    row = row_of(document["deletion"], NSG)
    assert row["owner"] == RETIRED_OWNER and row["ownership_source"] == "tags"
    assert row["retired_project_id"] == RETIRED
    fl.validate_deletion(document)
    fl.verify_full_inventory(cloud, document)
    assert not cloud.deleted and not cloud.leases


def test_a_deleted_projects_receipt_owned_child_is_deleted_with_the_scale_set():
    cloud = ClosureCloud()
    tag(cloud, **RETIRED_OWNER)
    run = str(uuid4())
    receipt = {"schema": 1, "status": "succeeded", "run_id": run, "manifest_hash": "e" * 64, "target": RETIRED_OWNER,
               "ownership": [{"resource_id": RULE.lower(), "owner": RETIRED_OWNER,
                              "body_hash": fl.resource_digest(cloud.bodies[RULE.lower()])}]}
    cloud.runs["runs/" + run + ".worker.json"] = receipt
    records = {RULE.lower(): {"owner": RETIRED_OWNER, "ownership_source": "deployment-receipt",
                              "ownership_evidence": {"run_id": run, "receipt_hash": fl.digest(receipt)}}}
    document = scale_set_delete()
    document["deletion"] = fl.freeze_deletion_inventory(cloud, document, records)
    rule = row_of(document["deletion"], RULE)
    assert rule["ownership_source"] == "deployment-receipt" and rule["owner"] == RETIRED_OWNER
    assert rule["retired_project_id"] == RETIRED
    fl.validate_deletion(document)
    fl.verify_full_inventory(cloud, document)


def test_a_registered_project_keeps_its_project_owner_without_the_marker():
    cloud = ClosureCloud()
    tag(cloud, **CORE_OWNER, project_id="017")
    row = row_of(fl.freeze_deletion_inventory(cloud, manifest(), {}), NSG)
    assert row["owner"] == {**CORE_OWNER, "project_id": "017"} and "retired_project_id" not in row


@pytest.mark.parametrize("field", ["factory_id", "scaleset_id"])
def test_a_project_resource_of_another_scale_set_or_factory_still_stops_the_plan(field):
    cloud = ClosureCloud()
    tag(cloud, **{**CORE_OWNER, field: "other"}, project_id=RETIRED)
    with pytest.raises(fl.Blocked, match="^(live-resource-ownership-mismatch|unknown-resource-ownership)$"):
        fl.freeze_deletion_inventory(cloud, scale_set_delete(), {})


@pytest.mark.parametrize("marker", [None, "015"])
def test_an_unregistered_project_owner_without_the_exact_marker_still_fails_validation(marker):
    cloud = ClosureCloud()
    tag(cloud, **RETIRED_OWNER)
    document = scale_set_delete()
    document["deletion"] = fl.freeze_deletion_inventory(cloud, document, {})
    row = row_of(document["deletion"], NSG)
    if marker is None:
        row.pop("retired_project_id")
    else:
        row["retired_project_id"] = marker
    document["deletion"]["inventory_hash"] = fl.digest(document["deletion"]["resources"])
    with pytest.raises(fl.Blocked, match="^project-ownership-mismatch$"):
        fl.validate_deletion(document)
