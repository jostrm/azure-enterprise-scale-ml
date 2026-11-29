"""A project deployment never stamps its project id on the common container registry.

aif84 run 2629 (2026-11-29): the GenAI project template's acrCommonUpdate module redeployed the common ACR (and its
private endpoint) with tagsProject, so project001 tagged both common resources aifactory.project_id=001. The
lifecycle worker then owns them by project 001, and project002's update of the same registry is refused
(existing-other-project-resource-write-forbidden); a project deletion could treat them as its own. The classic
ESML project template keeps the registry's existing tags. The GenAI template passes the project tags without the
project id: the factory and scale-set owner tags stay as COMMON set them.
"""
from pathlib import Path

from base.arm_expressions import arm_value, compile_bicep, resources


ROOT = Path(__file__).resolve().parents[4]
TEMPLATE = ROOT / "environment_setup/aifactory/bicep/esml-genai-1/02-core-infrastructure.bicep"
PROJECT_TAG = "aifactory.project_id"


def items(value):
    return [{"key": key, "value": item} for key, item in value.items()]


def to_object(values, key, value=None):
    return {key(item): value(item) if value else item for item in values}


def test_common_acr_update_keeps_owner_tags_without_the_project_id():
    template = compile_bicep(TEMPLATE)
    updates = [resource for resource in resources(template)
               if resource.get("type") == "Microsoft.Resources/deployments"
               and "02-AMLGenaIContReg4" in str(resource.get("name"))
               and "updateCommonACR" in str(resource.get("condition"))]
    assert len(updates) == 1, [resource.get("name") for resource in updates]
    tags = {"aifactory.factory_id": "f", "aifactory.scaleset_id": "s", PROJECT_TAG: "001", "Environment": "dev"}
    value = arm_value(updates[0]["properties"]["parameters"]["tags"]["value"], {"tagsProject": tags}, template,
                      {"items": items, "toObject": to_object})
    assert value == {key: item for key, item in tags.items() if key != PROJECT_TAG}
