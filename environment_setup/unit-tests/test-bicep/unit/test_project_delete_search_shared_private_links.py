"""Offline: a project deletion removes a Search service's shared private links before the service or its group.

aif-159 run 2757 (2026-12-03, Scenario 4, delete project002 with its Key Vault and resource group): the project group's
one DELETE failed after 30 minutes. ARM refused the AI Search service (ConflictError LockedSPLResourceFound: delete the
SPL resource '.../sharedPrivateLinkResources/...-shared-pe-0' first), rolled the group delete back, and the review's
four shared private links were never sent a DELETE of their own. The factory deletion already deletes them first
(factory_deletion_pipeline.phase 1); a project deletion now does too.
"""
import copy

from .test_factory_lifecycle import fl, no_real_services, workspace  # noqa: F401  (fixtures)
from .test_selective_project_deletion import GROUP, OWNER, ProjectCloud, prepared, tagged

SEARCH = GROUP + "/providers/Microsoft.Search/searchServices/project-search"
STORAGE = GROUP + "/providers/Microsoft.Storage/storageAccounts/projectstorage"
LINKS = [SEARCH + "/sharedPrivateLinkResources/" + name for name in ("project-search-shared-pe-0", "shared-pe-foundry")]


class SearchLinksCloud(ProjectCloud):
    """A project Search service with shared private links: ARM refuses the service's or its group's DELETE (and so rolls
    the group back) while one of them remains."""

    def __init__(self):
        super().__init__()
        self.bodies[STORAGE.lower()] = tagged(STORAGE, "Microsoft.Storage/storageAccounts", OWNER)
        for link in LINKS:
            self.bodies[link.lower()] = {
                "id": link, "name": link.rsplit("/", 1)[-1], "type": "Microsoft.Search/searchServices/sharedPrivateLinkResources",
                "properties": {"privateLinkResourceId": STORAGE, "groupId": "blob", "status": "Approved",
                               "provisioningState": "Succeeded"}}
        self.bodies[SEARCH.lower()] = tagged(SEARCH, "Microsoft.Search/searchServices", OWNER, {
            "sharedPrivateLinkResources": [copy.deepcopy(self.bodies[link.lower()]) for link in LINKS]})

    def provider_schema(self, namespace):
        if namespace.lower() in ("microsoft.search", "microsoft.storage"):
            kinds = ["searchServices"] if namespace.lower() == "microsoft.search" else ["storageAccounts"]
            return {"resourceTypes": [{"resourceType": kind, "apiVersions": ["2025-05-01"]} for kind in kinds]}
        return super().provider_schema(namespace)

    def collection(self, path, api_version, extension=False):
        if path.lower().endswith("/sharedprivatelinkresources"):
            return [copy.deepcopy(body) for key, body in sorted(self.bodies.items())
                    if key.startswith(path.lower() + "/")], None
        return super().collection(path, api_version, extension)

    def arm(self, method, resource_id, api_version, allowed=(200,), headers=None):
        key = resource_id.lower()
        if method == "DELETE":
            fl.require(not any(link.lower() in self.bodies and link.lower().startswith(key + "/") for link in LINKS),
                       "LockedSPLResourceFound")
        result = super().arm(method, resource_id, api_version, allowed, headers)
        if method == "DELETE" and SEARCH.lower() in self.bodies:
            search = self.bodies[SEARCH.lower()]
            search["properties"]["sharedPrivateLinkResources"] = [
                row for row in search["properties"]["sharedPrivateLinkResources"] if row["id"].lower() in self.bodies]
            search["etag"] = '"after-shared-private-link-removal"'
        return result


def test_shared_private_links_are_deleted_before_their_search_service_and_group(workspace, monkeypatch):
    # Untagged links are proven by the deleted project group (managed-parent), so this is the group deletion.
    document, cloud = prepared(False, True, cloud_class=SearchLinksCloud)
    roots = [row["id"].lower() for row in fl.project_delete_roots(document["deletion"])]
    container = GROUP.lower()
    assert {link.lower() for link in LINKS} <= set(roots), roots
    assert all(roots.index(link.lower()) < roots.index(container) for link in LINKS), roots
    source = workspace / "source"
    source.mkdir()
    monkeypatch.setattr(fl, "verify_source", lambda *args: source)
    run = workspace / "execution"
    result = fl.execute(document, source, run, run / "receipt.json", cloud=cloud)
    assert result["status"] == "succeeded", result
    assert SEARCH.lower() not in cloud.bodies and all(link.lower() not in cloud.bodies for link in LINKS)
    deleted = [value.lower() for value in result["deleted_resources"]]
    assert len(deleted) == len(set(deleted)), deleted
    assert GROUP.lower() not in cloud.bodies
