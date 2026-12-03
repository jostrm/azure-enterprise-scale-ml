"""Exact project artifact grants, based on existing storage and attached identities."""

from copy import deepcopy
import re
from urllib.parse import urlsplit

from .policy import arm_id, arm_scope_parts, guid, resource_type, rg_scope


CONTAINER = "microsoft.storage/storageaccounts/blobservices/containers"
WORKSPACE = "microsoft.machinelearningservices/workspaces"
IDENTITY = "microsoft.managedidentity/userassignedidentities"
COMPUTE = WORKSPACE + "/computes"
HUB = "microsoft.eventhub/namespaces/eventhubs"


def _scope(value, project, kind):
    value = arm_id(value)
    if rg_scope(value) != project or resource_type(value) != kind:
        raise ValueError(f"project_data requires an exact project-owned {kind} resource: {value}")
    if kind == CONTAINER and not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,61}[a-z0-9]", value.rsplit("/", 1)[1]):
        raise ValueError("Invalid project artifact container name")
    return value


def validate(value, manifest):
    if not isinstance(value, dict) or set(value) - {"container_resource_ids", "aml_workspace_resource_ids", "runtimes"}:
        raise ValueError("project_data accepts container_resource_ids, aml_workspace_resource_ids and runtimes")
    result = deepcopy(value)
    project = manifest["project_scope"]

    def scopes(values, kind):
        if not isinstance(values, list):
            raise ValueError("project_data resource IDs must be arrays")
        resolved = [_scope(item, project, kind) for item in values]
        if len(set(resolved)) != len(resolved):
            raise ValueError("Duplicate project_data resource IDs")
        return resolved

    result["container_resource_ids"] = scopes(result.get("container_resource_ids", []), CONTAINER)
    result["aml_workspace_resource_ids"] = scopes(result.get("aml_workspace_resource_ids", []), WORKSPACE)
    runtimes = result.setdefault("runtimes", [])
    if not isinstance(runtimes, list):
        raise ValueError("project_data.runtimes must be an array")
    seen = set()
    for runtime in runtimes:
        if not isinstance(runtime, dict) or set(runtime) - {
            "identity_resource_id", "compute_resource_ids", "container_resource_ids", "source_read", "eventhub_resource_ids"
        }:
            raise ValueError("Unknown project_data runtime field")
        runtime["identity_resource_id"] = _scope(runtime.get("identity_resource_id"), project, IDENTITY)
        if runtime["identity_resource_id"] in seen:
            raise ValueError("Duplicate runtime identity")
        seen.add(runtime["identity_resource_id"])
        runtime["compute_resource_ids"] = scopes(runtime.get("compute_resource_ids", []), COMPUTE)
        if not runtime["compute_resource_ids"]:
            raise ValueError("Runtime must identify existing AML computes with this managed identity attached")
        for compute in runtime["compute_resource_ids"]:
            if compute.rsplit("/computes/", 1)[0] not in result["aml_workspace_resource_ids"]:
                raise ValueError("Runtime compute must belong to a selected AML workspace")
        runtime["container_resource_ids"] = scopes(runtime.get("container_resource_ids", []), CONTAINER)
        if not runtime["container_resource_ids"] or set(runtime["container_resource_ids"]) - set(result["container_resource_ids"]):
            raise ValueError("Runtime output containers must be explicitly selected project_data containers")
        runtime["eventhub_resource_ids"] = scopes(runtime.get("eventhub_resource_ids", []), HUB)
        if type(runtime.setdefault("source_read", False)) is not bool:
            raise ValueError("source_read must be boolean and explicitly reviewed")
    lake = manifest.get("lake")
    if lake:
        protected = arm_id(f"/subscriptions/{lake['subscription_id']}/resourceGroups/{lake['resource_group']}"
                           f"/providers/Microsoft.Storage/storageAccounts/{lake['storage_account']}")
        if any(item.startswith(protected + "/") for item in result["container_resource_ids"]):
            raise ValueError("Project artifacts must use a different account from the protected source lake")
    return result


def _datastores(cli, workspace, subscription):
    collection = f"https://management.azure.com{workspace}/datastores"
    url = collection + "?api-version=2024-04-01"
    stores, seen = [], set()
    while url is not None:
        parsed = urlsplit(url) if isinstance(url, str) else None
        if (parsed is None or parsed.scheme != "https" or parsed.netloc != "management.azure.com"
                or parsed.path.lower() != workspace + "/datastores" or url in seen):
            raise ValueError("Invalid/repeating AML datastore continuation")
        seen.add(url)
        page = cli("rest", "--method", "get", "--url", url, "--subscription", subscription)
        if not isinstance(page, dict) or not isinstance(page.get("value"), list):
            raise ValueError("AML datastore inventory must contain an array")
        for item in page["value"]:
            if not isinstance(item, dict) or not isinstance(item.get("name"), str):
                raise ValueError("Invalid AML datastore metadata")
            name, properties = item["name"], item.get("properties")
            if (not name or "/" in name or arm_id(item.get("id")) != workspace + "/datastores/" + name.lower()
                    or not isinstance(properties, dict)):
                raise ValueError("AML datastore metadata does not match the selected workspace")
            stores.append({
                "name": name, "is_default": properties.get("isDefault"),
                "type": properties.get("datastoreType"), "account_name": properties.get("accountName"),
                "container_name": properties.get("containerName"),
            })
        url = page.get("nextLink")
    return stores


def discover(manifest, cli):
    """Read exact bindings. Never create containers, attach identities, or fetch secrets."""
    data = validate(manifest.get("project_data", {}), manifest)
    subscription, _ = arm_scope_parts(manifest["project_scope"])

    def resource(identity):
        item = cli("resource", "show", "--ids", identity, "--subscription", subscription)
        if not isinstance(item, dict) or arm_id(item.get("id")) != identity:
            raise ValueError(f"project_data resource lookup mismatch: {identity}")
        return item

    for container in data["container_resource_ids"]:
        resource(container)
    artifact_containers, upload_containers = {}, {}
    for workspace in data["aml_workspace_resource_ids"]:
        account = _scope(resource(workspace).get("properties", {}).get("storageAccount"),
                         manifest["project_scope"], "microsoft.storage/storageaccounts")
        # The ML CLI serialization drops isDefault; retain the ARM response metadata.
        stores = _datastores(cli, workspace, subscription)
        # Generic uploads use the default; SDK code LocalUpload also requires workspaceblobstore.
        defaults = [item for item in stores if item.get("is_default") is True]
        if len(defaults) != 1:
            raise ValueError("Select exactly one actual AML default Blob datastore; no name-based fallback")
        code_stores = [item for item in stores if item.get("name") == "workspaceblobstore"]
        if len(code_stores) != 1:
            raise ValueError("Actual AML workspaceblobstore for SDK code LocalUpload was not found")
        selected = {item["name"]: item for item in [*defaults, *code_stores]}
        upload_containers[workspace] = []
        for store in selected.values():
            if store.get("type") != "AzureBlob" or store.get("account_name") != account.rsplit("/", 1)[1]:
                raise ValueError("Actual AML default/code Blob datastore must bind the project workspace storage account")
            container = _scope(account + "/blobServices/default/containers/" + str(store.get("container_name", "")),
                               manifest["project_scope"], CONTAINER)
            resource(container)
            upload_containers[workspace].append(container)
            if store.get("is_default") is True:
                artifact_containers[workspace] = container
        lake = manifest.get("lake", {})
        if account.rsplit("/", 1)[1] == lake.get("storage_account"):
            raise ValueError("AML default artifacts cannot use the protected source lake")
    data["container_resource_ids"] = sorted(set(data["container_resource_ids"]) |
                                           {item for values in upload_containers.values() for item in values})
    for runtime in data["runtimes"]:
        identity = cli("identity", "show", "--ids", runtime["identity_resource_id"], "--subscription", subscription)
        if arm_id(identity.get("id")) != runtime["identity_resource_id"]:
            raise ValueError("Runtime identity lookup mismatch")
        runtime["principal_id"] = guid(identity.get("principalId"), "runtime principal")
        runtime["client_id"] = guid(identity.get("clientId"), "runtime client")
        if runtime["principal_id"] in manifest["adoption"]["trusted_lake_admin_principal_ids"]:
            raise ValueError("A trusted source-writer identity must never be attached to project-controlled compute")
        for compute in runtime["compute_resource_ids"]:
            attached = (resource(compute).get("identity") or {}).get("userAssignedIdentities") or {}
            if runtime["identity_resource_id"] not in {key.lower() for key in attached}:
                raise ValueError(f"Runtime managed identity is not attached to compute {compute}")
            runtime["container_resource_ids"].extend(upload_containers[compute.rsplit("/computes/", 1)[0]])
        runtime["container_resource_ids"] = sorted(set(runtime["container_resource_ids"]))
        for hub in runtime["eventhub_resource_ids"]:
            resource(hub)
    data["aml_default_containers"] = artifact_containers
    data["aml_upload_containers"] = upload_containers
    return data
