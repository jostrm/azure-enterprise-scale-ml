"""Deletion ownership: a managed child stays owned after this run deleted the parent the review bound it to.

aif-223 (2026-12-11, video 14, ESAF job e40136fa, worker 474be35c): the ordered common stage deleted the data science
VM dsvm-cmn-sdc-test-001 as its own row. Azure then cleared managedBy on the VM's two untagged disks, so the next
complete inventory could no longer derive their parent and stopped with known-child-ownership-record-required, 27 rows
into the stage. No later attempt could continue either: the disks were orphans this run had made itself. The review
bound each disk to that machine, and the receipt proves this run deleted it, so the reviewed binding still holds.
"""

import pytest

from .test_factory_lifecycle import fl, seal
from .test_vm_managed_disk_ownership import DATA_DISK, OS_DISK, VM, disk, with_machine


def reviewed():
    document, cloud, projects = with_machine()
    document["deletion"] = fl.freeze_factory_deletion_pipeline(cloud, document, {}, projects)
    seal(document)
    rows = {row["id"].lower(): row for row in document["deletion"]["resources"]}
    assert all(rows[key.lower()]["managed_parent_id"] == VM.lower() for key in (OS_DISK, DATA_DISK))
    return document, cloud


def machine_deleted(cloud):
    del cloud.bodies[VM.lower()]
    for identifier in (OS_DISK, DATA_DISK):
        cloud.bodies[identifier.lower()] = disk(identifier, None)


def test_the_disks_stay_owned_once_this_run_deleted_their_machine():
    document, cloud = reviewed()
    machine_deleted(cloud)
    bodies = fl.verify_project_inventory(cloud, document, [VM])
    assert {OS_DISK.lower(), DATA_DISK.lower()} <= set(bodies)


def test_a_disk_that_lost_its_machine_any_other_way_still_blocks():
    document, cloud = reviewed()
    cloud.bodies[DATA_DISK.lower()] = disk(DATA_DISK, None)
    cloud.bodies[VM.lower()]["properties"]["storageProfile"]["dataDisks"] = []
    with pytest.raises(fl.Blocked):
        fl.verify_project_inventory(cloud, document, [])
