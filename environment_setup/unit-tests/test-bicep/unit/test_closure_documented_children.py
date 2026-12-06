"""Offline: the resource closure inventories documented ARM children that provider discovery leaves out.

aif89 worker 2660 (2026-11-30): the Foundry project phase created the model deployments gpt-5.4-mini and
text-embedding-3-large (Microsoft.CognitiveServices/accounts/deployments, both Succeeded), but the phase observation
stopped with native-foundry-phase-observation-incomplete: the closure never listed them. The live
Microsoft.CognitiveServices provider registration lists accounts/projects, connections, capabilityHosts and others,
but not accounts/deployments, and the walk only lists the children discovery names. AI Search's
sharedPrivateLinkResources had the same gap and is listed explicitly; model deployments now are too. A failed
deployments list follows the walk's tolerant rule (some account kinds may refuse it): it is recorded as unreadable,
never as an empty list, so a planned deployment still fails the phase's completeness check.
"""
import copy
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
spec = importlib.util.spec_from_file_location("factory_lifecycle_documented_children",
                                              ROOT / "bootstrap/lib/factory_lifecycle.py")
fl = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fl)

GROUP = "/subscriptions/bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb/resourceGroups/project-rg"
ACCOUNT = GROUP + "/providers/Microsoft.CognitiveServices/accounts/foundry"
DEPLOYMENT = ACCOUNT + "/deployments/gpt-5.4-mini"
PROJECT = ACCOUNT + "/projects/project"
# As the live registration on 2026-11-30: no accounts/deployments.
SCHEMA = {"accounts": "2025-06-01", "accounts/projects": "2025-06-01", "accounts/connections": "2025-06-01"}


class AccountCloud:
    def __init__(self, fail_list=False):
        self.fail_list, self.listed = fail_list, []
        self.bodies = {key.lower(): {"id": key, "name": key.rsplit("/", 1)[1], "etag": '"1"', "properties": {}}
                       for key in (GROUP, ACCOUNT, DEPLOYMENT, PROJECT)}
        self.bodies[ACCOUNT.lower()]["type"] = "Microsoft.CognitiveServices/accounts"

    def provider_schema(self, namespace):
        assert namespace.lower() == "microsoft.cognitiveservices", namespace
        return {"resourceTypes": [{"resourceType": kind, "apiVersions": [api]} for kind, api in SCHEMA.items()]}

    def provider_operations(self, namespace):
        return [f"microsoft.cognitiveservices/{kind.lower()}/{action}" for kind in (*SCHEMA, "accounts/deployments")
                for action in ("read", "write", "delete")]

    def list_resources(self, scope):
        return [copy.deepcopy(self.bodies[ACCOUNT.lower()])] if scope.lower() == GROUP.lower() else []

    def arm(self, method, path, api_version, allowed=(200,), headers=None):
        assert method == "GET"
        body = self.bodies.get(path.lower())
        if body is None:
            assert 404 in allowed, path
            return 404, {}, None
        return 200, {}, copy.deepcopy(body)

    def collection(self, path, api_version, extension=False):
        key = path.lower()
        if extension:
            return [], None
        self.listed.append(key)
        if key == (ACCOUNT + "/deployments").lower():
            fl.require(not self.fail_list, "unsupported-child-inventory-endpoint")
            return [copy.deepcopy(self.bodies[DEPLOYMENT.lower()])], None
        if key == (ACCOUNT + "/projects").lower():
            return [copy.deepcopy(self.bodies[PROJECT.lower()])], None
        return [], None


def test_closure_lists_model_deployments_the_provider_schema_leaves_out():
    cloud = AccountCloud()
    closure, _ = fl.collect_resource_closure(cloud, [GROUP])
    assert (ACCOUNT + "/deployments").lower() in cloud.listed
    assert DEPLOYMENT.lower() in closure["resources"]
    assert PROJECT.lower() in closure["resources"]


def test_a_failed_model_deployment_list_is_recorded_unreadable_never_empty():
    closure, _ = fl.collect_resource_closure(AccountCloud(fail_list=True), [GROUP])
    row = closure["collections"][(ACCOUNT + "/deployments").lower()]
    assert row["unsupported"] == "unreadable-unsupported-child-inventory-endpoint" and row["ids"] == []
    assert DEPLOYMENT.lower() not in closure["resources"]
