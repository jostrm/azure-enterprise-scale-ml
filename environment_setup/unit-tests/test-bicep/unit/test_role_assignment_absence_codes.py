"""A deleted role assignment proves its absence with the Authorization provider's own 404 code.

aif-156 (2026-12-04, video 11 Scenario 5, run 2808): the scale-set deletion removed resource group
aif56-esml-common-sdc-dev-002 and all 1,148 reviewed resources, but the post-delete absence check refused six role
assignments in that group. ARM answers every other deleted id with ResourceGroupNotFound, ResourceNotFound or
ParentResourceNotFound; Microsoft.Authorization answers a role assignment with 404 RoleAssignmentNotFound. Every
absence check takes its codes from fl.absence_codes, so only a role-assignment id gains that code.
"""

import pathlib
import re

import pytest

from .test_factory_lifecycle import fl

GROUP = "/subscriptions/f0fe8b33-73bf-41e4-9997-e3920d793c06/resourcegroups/aif56-esml-common-sdc-dev-002"
ROLE = GROUP + "/providers/Microsoft.Authorization/roleAssignments/3687e26c-665e-598b-afc3-3330963342f5"
NESTED_ROLE = GROUP + "/providers/microsoft.network/networksecuritygroups/n/providers/microsoft.authorization/roleassignments/x"
NSG = GROUP + "/providers/microsoft.network/networksecuritygroups/n"
BASE = ("ResourceNotFound", "ParentResourceNotFound")


@pytest.mark.parametrize("resource_id", [ROLE, NESTED_ROLE, ROLE.upper()])
def test_a_role_assignment_accepts_role_assignment_not_found(resource_id):
    assert fl.absence_codes(resource_id, BASE) == BASE + ("RoleAssignmentNotFound",)


@pytest.mark.parametrize("resource_id", [NSG, GROUP])
def test_any_other_id_keeps_exactly_its_codes(resource_id):
    assert fl.absence_codes(resource_id, BASE) == BASE


def test_every_absence_check_takes_its_codes_from_the_single_rule():
    lib = pathlib.Path(fl.__file__).resolve().parent
    if not (lib / "pipeline_lifecycle_adapters.py").exists():
        lib = pathlib.Path(__file__).resolve().parents[4] / "bootstrap" / "lib"
    sources = "".join((lib / name).read_text(encoding="utf-8")
                      for name in ("pipeline_lifecycle_adapters.py", "pipeline_lifecycle_reconciliation.py"))
    for code in ("deleted-resource-absence-unverified", "reconciliation-pending-delete-absence-unverified",
                 "reconciliation-completed-delete-absence-unverified"):
        calls = re.findall(r"(?<!def )_not_found\(body,((?:(?!_not_found\().)*?)\"" + code + "\"", sources, re.S)
        assert calls and all("absence_codes(" in call for call in calls), code
