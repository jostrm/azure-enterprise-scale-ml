"""A per-row fresh-check refusal names the resource and every reviewed fact that changed.

aif-156 (2026-12-12, video 11 Scenario 6, continuation 4894d99a, run 2878): after 4 h 40 min of common-stage deletes
(339 rows) the check before private endpoint pend-acr-... refused with factory-delete-resource-changed. Nothing said
which row or fact had changed, and a replay minutes later found every fact equal to the review, so the cause could not
be proven. The refusal now logs one diagnostic event before failing closed; it never relaxes the check.
"""
import copy
import json

import pytest

from .test_factory_lifecycle import fl, COMMON, no_real_services  # noqa: F401
from .test_factory_deletion_pipeline import factory_prepared

IP = COMMON + "/providers/Microsoft.Network/publicIPAddresses/common-ip"
CHANGES = {
    "tags": lambda body: body["tags"].update({"changed-by": "someone-else"}),
    "location": lambda body: body.update(location="westeurope"),
    "dependencies": lambda body: body.setdefault("properties", {}).update(
        subnet={"id": COMMON + "/providers/Microsoft.Network/virtualNetworks/other/subnets/other"}),
}


def row_and_body(document):
    row = next(entry for entry in document["deletion"]["resources"] if entry["id"].lower() == IP.lower())
    return row, copy.deepcopy(document["deletion"]["bodies"][row["id"].lower()])


@pytest.mark.parametrize("fact", sorted(CHANGES))
def test_the_refusal_names_the_row_and_the_changed_fact(capsys, fact):
    document, cloud, _ = factory_prepared()
    row, body = row_and_body(document)
    CHANGES[fact](body)
    with pytest.raises(fl.Blocked, match="factory-delete-resource-changed"):
        fl.factory_deletion_module().fresh_row_check(cloud, document, "factory-delete-resource-changed")(row, body)
    events = [json.loads(line) for line in capsys.readouterr().err.splitlines() if line.startswith("{")]
    refused = [event for event in events if event.get("event") == "fresh-row-check-refused"]
    assert len(refused) == 1, events
    assert refused[0]["resource_id"] == IP.lower()
    assert refused[0]["error_code"] == "factory-delete-resource-changed"
    assert fact in refused[0]["changed"], refused[0]


def test_an_unchanged_row_passes_silently(capsys):
    document, cloud, _ = factory_prepared()
    row, body = row_and_body(document)
    fl.factory_deletion_module().fresh_row_check(cloud, document, "factory-delete-resource-changed")(row, body)
    assert "fresh-row-check-refused" not in capsys.readouterr().err


def test_a_reviewed_reference_the_plan_order_dropped_is_no_new_dependency(capsys):
    """aif-156 (2026-12-12, run 2881): ordered_resources keeps in depends_on only rows the plan deletes and drops an
    outliving private endpoint's link to its earlier-phase target. The endpoint's live body still named the deleted
    container registry exactly as reviewed, yet the check compared it against the trimmed depends_on and refused."""
    document, cloud, _ = factory_prepared()
    row, _ = row_and_body(document)
    target = COMMON + "/providers/Microsoft.ContainerRegistry/registries/already-deleted"
    reviewed = document["deletion"]["bodies"][row["id"].lower()]
    reviewed.setdefault("properties", {})["privateLinkServiceConnections"] = [
        {"properties": {"privateLinkServiceId": target}}]
    row["depends_on"] = [value for value in row["depends_on"] if value.lower() != target.lower()]
    fl.factory_deletion_module().fresh_row_check(cloud, document, "factory-delete-resource-changed")(
        row, copy.deepcopy(reviewed))
    assert "fresh-row-check-refused" not in capsys.readouterr().err
