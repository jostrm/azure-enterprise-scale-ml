"""A project-tagged NSG on a common VNet's subnet leaves with the common teardown, after the subnet.

aif-156 (2026-12-04, video 11 Scenario 6, run 2812): the factory deletion stopped in Prepare with
``factory-delete-common-before-project-dependency``. Project 001's eight subnets in the common VNet are owned by the
scale set (the project receipt records no project for them), but their NSGs carry project 001's tags, so the NSGs were
put in the project stage and the subnets in the later common stage: ARM refuses to delete an NSG a subnet still uses.
aif-144 already sends an untagged NSG that only subnets of owned VNets use to the common teardown
(attached_subnet_owner); a project-tagged one in a group without a project owner now goes there too, its owner kept.
"""

import copy

import pytest

from .test_factory_deletion_pipeline import factory_prepared
from .test_factory_lifecycle import COMMON, OWNER, fl, seal
from .test_selective_project_deletion import SHARED_SUBNET, SUBNET, VNET, tagged

NSG = COMMON + "/providers/Microsoft.Network/networkSecurityGroups/aca-nsg-prj017"
RULE = NSG + "/securityRules/allow-https"
FOREIGN_VNET = COMMON.rsplit("/", 1)[0] + "/foreign/providers/Microsoft.Network/virtualNetworks/other"


def refreeze(attached_to=SUBNET):
    document, cloud, projects = factory_prepared()
    bodies = cloud.bodies
    bodies.pop(SHARED_SUBNET.lower())
    bodies[SUBNET.lower()].pop("tags")
    bodies[SUBNET.lower()]["properties"]["networkSecurityGroup"] = {"id": NSG}
    bodies[VNET.lower()]["properties"]["subnets"] = [copy.deepcopy(bodies[SUBNET.lower()])]
    bodies[NSG.lower()] = tagged(NSG, "Microsoft.Network/networkSecurityGroups", OWNER,
                                 {"subnets": [{"id": attached_to}]})
    # Its children follow it (the project receipt owns 125 rules and 42 defaultSecurityRules of project 001's NSGs).
    bodies[RULE.lower()] = tagged(RULE, "Microsoft.Network/networkSecurityGroups/securityRules", OWNER)
    # Registrations are scale-set wide (the scale set's owned_resource_ids), so the common group is registered too.
    projects[0]["registered_resource_ids"].append(COMMON)
    unsealed = copy.deepcopy(document)
    unsealed.pop("deletion")
    unsealed["deletion"] = fl.freeze_factory_deletion_pipeline(cloud, unsealed, {}, projects)
    return seal(unsealed)


def rows(document):
    return {row["id"].lower(): row for row in document["deletion"]["resources"] + document["deletion"]["resource_groups"]}


def test_a_project_nsg_on_a_common_subnet_is_deleted_in_the_common_stage():
    document = refreeze()
    fl.validate_manifest(document)
    nsg, subnet = rows(document)[NSG.lower()], rows(document)[SUBNET.lower()]
    assert nsg["owner"] == OWNER and nsg["delete"] is True and nsg["project_number"] is None
    assert nsg["common_stage_attached_virtual_network_ids"] == [VNET.lower()]
    assert subnet["delete"] is True and subnet["project_number"] is None
    rule = rows(document)[RULE.lower()]
    assert rule["owner"] == OWNER and rule["project_number"] is None
    assert rule["common_stage_attached_virtual_network_ids"] == [VNET.lower()]
    assert NSG.lower() in subnet["depends_on"]


def test_a_project_nsg_on_a_foreign_vnet_keeps_its_project_stage():
    with pytest.raises(fl.Blocked):
        refreeze(FOREIGN_VNET + "/subnets/s")


def test_the_common_stage_needs_the_reviewed_attachment():
    document = refreeze()
    rows(document)[NSG.lower()].pop("common_stage_attached_virtual_network_ids")
    document["deletion"]["inventory_hash"] = fl.digest(document["deletion"]["resources"])
    with pytest.raises(fl.Blocked, match="^factory-delete-project-stage-mismatch$"):
        fl.validate_manifest(seal(document))
