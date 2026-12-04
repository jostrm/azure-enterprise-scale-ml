"""A scale-set deletion deletes the remnants of a project that was already deleted.

aif-156 (2026-12-04, video 11 Scenario 5, run 2804): Scenario 4 deleted project 002 with
``include_project_subnets: false``, so its NSGs stayed in the scale set's common group, still tagged with project 002.
The register no longer places project 002 in any scale set, so the scale-set deletion's target has no project ids and
Prepare stopped with ``project-ownership-mismatch``. The whole scale set is deleted, so a resource whose tags name this
factory and this scale set, and a project the target does not list, is owned by the scale set. The old project id is
kept as review evidence. Tags of another scale set or factory still stop the plan.
"""

import pytest

from .test_factory_lifecycle import CORE_OWNER, ClosureCloud, NSG, fl, manifest

RETIRED = "016"


def tag(cloud, **owner):
    cloud.bodies[NSG.lower()]["tags"] = {fl.TAG_KEYS[key]: value for key, value in owner.items()}


def scale_set_delete():
    document = manifest()
    document["target"]["project_ids"] = []
    return document


def nsg(result):
    return next(row for row in result["resources"] if row["id"] == NSG.lower())


def test_a_deleted_projects_remnant_is_owned_by_the_scale_set_it_is_deleted_with():
    cloud = ClosureCloud()
    tag(cloud, **CORE_OWNER, project_id=RETIRED)
    document = scale_set_delete()
    document["deletion"] = fl.freeze_deletion_inventory(cloud, document, {})
    row = nsg(document["deletion"])
    assert row["owner"] == CORE_OWNER and row["ownership_source"] == "tags"
    assert row["retired_project_id"] == RETIRED
    fl.validate_deletion(document)
    fl.verify_full_inventory(cloud, document)
    assert not cloud.deleted and not cloud.leases


def test_a_registered_project_keeps_its_project_owner():
    cloud = ClosureCloud()
    tag(cloud, **CORE_OWNER, project_id="017")
    document = manifest()
    row = nsg(fl.freeze_deletion_inventory(cloud, document, {}))
    assert row["owner"] == {**CORE_OWNER, "project_id": "017"} and "retired_project_id" not in row


@pytest.mark.parametrize("field", ["factory_id", "scaleset_id"])
def test_a_project_resource_of_another_scale_set_or_factory_still_stops_the_plan(field):
    cloud = ClosureCloud()
    tag(cloud, **{**CORE_OWNER, field: "other"}, project_id=RETIRED)
    with pytest.raises(fl.Blocked, match="^(live-resource-ownership-mismatch|unknown-resource-ownership)$"):
        fl.freeze_deletion_inventory(cloud, scale_set_delete(), {})


def test_an_unregistered_project_owner_without_the_retired_proof_still_fails_validation():
    cloud = ClosureCloud()
    tag(cloud, **CORE_OWNER, project_id=RETIRED)
    document = scale_set_delete()
    document["deletion"] = fl.freeze_deletion_inventory(cloud, document, {})
    row = nsg(document["deletion"])
    row["owner"] = {**CORE_OWNER, "project_id": RETIRED}
    document["deletion"]["inventory_hash"] = fl.digest(document["deletion"]["resources"])
    with pytest.raises(fl.Blocked, match="^project-ownership-mismatch$"):
        fl.validate_deletion(document)
