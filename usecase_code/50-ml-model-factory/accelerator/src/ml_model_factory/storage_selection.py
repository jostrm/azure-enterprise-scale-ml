"""Explicit common/project data storage selection; never provisions or migrates data."""

from copy import deepcopy
import re
from urllib.parse import urlsplit
from uuid import UUID


FLAG = "use_common_datalake_storage"
PROFILES = "storage_targets"


def _profile(value: dict, name: str) -> dict:
    if not isinstance(value, dict):
        raise ValueError(f"storage_targets.{name} must be an explicit storage profile")
    unknown = set(value) - {"account_name", "account_url", "resource_group", "container", "datastore"}
    if unknown:
        raise ValueError(f"Unsupported storage profile fields: {sorted(unknown)}")
    result = dict(value)
    account = result.get("account_name")
    if not isinstance(account, str) or not re.fullmatch(r"[a-z0-9]{3,24}", account):
        raise ValueError(f"storage_targets.{name}.account_name must name an existing account")
    url = result.get("account_url", f"https://{account}.blob.core.windows.net")
    parsed = urlsplit(url)
    if (not re.fullmatch(rf"https://{account}\.blob\.core\.(windows\.net|usgovcloudapi\.net|chinacloudapi\.cn)/?", url)
            or parsed.query or parsed.fragment):
        raise ValueError("Storage account URL must match account_name and contain no credentials")
    result["account_url"] = url.rstrip("/")
    for key in ("resource_group", "container", "datastore"):
        item = result.get(key)
        pattern = (r"[a-z0-9][a-z0-9-]{1,61}[a-z0-9]" if key == "container"
                   else r"[A-Za-z0-9][A-Za-z0-9_.()-]{0,127}")
        if not isinstance(item, str) or not re.fullmatch(pattern, item) or (key == "container" and "--" in item):
            raise ValueError(f"storage_targets.{name}.{key} must be explicitly configured")
    return result


def selection(value: dict) -> tuple[bool, dict[str, dict]] | None:
    contexts = [value]
    for name in ("runtime", "lake"):
        if name in value:
            if not isinstance(value[name], dict):
                raise ValueError(f"{name} must be a JSON object")
            contexts.append(value[name])
    flags = [context[FLAG] for context in contexts if FLAG in context]
    if not flags:
        return None
    if any(type(flag) is not bool for flag in flags):
        raise ValueError(f"{FLAG} must be a JSON boolean, not a string or number")
    if len(set(flags)) != 1:
        raise ValueError("Conflicting common/project storage choices in configuration")
    profiles = [context[PROFILES] for context in contexts if PROFILES in context]
    if not profiles:
        raise ValueError("Storage selection requires one consistent storage_targets object")
    normalized = []
    for profile in profiles:
        if not isinstance(profile, dict) or set(profile) - {"common", "project"}:
            raise ValueError("storage_targets accepts only common and project profiles")
        normalized.append({name: _profile(item, name) for name, item in profile.items()})
    if any(profile != normalized[0] for profile in normalized):
        raise ValueError("Storage selection requires one consistent storage_targets object")
    chosen = "common" if flags[0] else "project"
    if chosen not in profiles[0]:
        raise ValueError(f"No {chosen} storage target is configured; no fallback is permitted")
    resolved = normalized[0]
    if len(resolved) == 2:
        left, right = resolved["common"], resolved["project"]
        if left["account_name"] == right["account_name"] or left["datastore"] == right["datastore"]:
            raise ValueError("Common and project profiles need distinct accounts and datastore bindings")
    return flags[0], resolved


def selected_profile(value: dict) -> dict | None:
    result = selection(value)
    return result[1]["common" if result[0] else "project"] if result else None


def project_profile(value: dict, field: str) -> dict | None:
    profile = value.get(field)
    if profile is None:
        if value.get("persona_access_mode") == "groups-v1":
            raise ValueError(f"groups-v1 requires runtime.{field}: select existing project storage, never the protected source lake")
        return None
    result = _profile(profile, field)
    if not value.get("resource_group") or result["resource_group"].casefold() != value["resource_group"].casefold():
        raise ValueError(f"runtime.{field}.resource_group must match the project resource_group")
    common = value.get(PROFILES, {}).get("common", {})
    if common.get("account_name") == result["account_name"]:
        raise ValueError(f"runtime.{field} must not target the Common source lake")
    if common.get("datastore") == result["datastore"]:
        raise ValueError(f"runtime.{field} must use a separate project datastore binding")
    return result


def output_runtime(value: dict) -> dict:
    """Keep lineage and selected source inputs, but use project storage for writable lake paths."""
    result = resolve_storage_selection(value)
    profile = project_profile(result, "output_storage")
    if profile is None:
        return result
    result["storage"] = deepcopy(profile)
    result["datastore"] = profile["datastore"]
    if "lake" in result:
        result["lake"]["storage"] = deepcopy(profile)
        for key in (FLAG, PROFILES):
            result["lake"].pop(key, None)
    # Do not let a subsequent LakeLayout resolution retarget writes to the source selector.
    for key in (FLAG, PROFILES):
        result.pop(key, None)
    return result


def validate_workload_identity(value: dict) -> None:
    if value.get("persona_access_mode", "legacy") not in ("legacy", "groups-v1"):
        raise ValueError("persona_access_mode must be legacy or groups-v1")
    if value.get("persona_access_mode") != "groups-v1":
        return
    identity = value.get("job_identity", {})
    if not isinstance(identity, dict) or identity.get("type") != "managed" or set(identity) != {"type", "client_id"}:
        raise ValueError("groups-v1 requires job_identity {type: managed, client_id: UUID}, provisioned on the actual compute")
    try:
        UUID(identity["client_id"])
    except (ValueError, TypeError, AttributeError) as error:
        raise ValueError("job_identity.client_id must be a UUID") from error
    expected = (f"/subscriptions/{value.get('subscription_id')}/resourceGroups/{value.get('resource_group')}"
                "/providers/Microsoft.ManagedIdentity/userAssignedIdentities/")
    resource = value.get("managed_identity_resource_id")
    if (not isinstance(resource, str) or not resource.lower().startswith(expected.lower())
            or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", resource[len(expected):])):
        raise ValueError("managed_identity_resource_id must identify the reviewed project managed identity")


def verify_runtime_bindings(value: dict, client) -> None:
    """Verify datastores and actual compute attachment before any SDK upload/submission."""
    runtime = resolve_storage_selection(value)
    def credentialless(actual):
        credentials = getattr(actual, "credentials", None)
        kind = getattr(credentials, "type", None)
        if runtime.get("persona_access_mode") == "groups-v1" and credentials is not None and str(kind).lower() not in ("none", "aad"):
            raise ValueError("groups-v1 requires credentialless AML datastores; stored keys/SAS/service principals bypass the reviewed job identity")

    for profile in (selected_profile(runtime), project_profile(runtime, "output_storage")):
        if profile:
            actual = client.datastores.get(profile["datastore"])
            verify_datastore(profile, actual)
            credentialless(actual)
    artifacts = project_profile(runtime, "artifact_storage")
    if artifacts:
        actual = client.datastores.get_default()
        verify_datastore(artifacts, actual)
        credentialless(actual)
        if getattr(actual, "name", None) != artifacts["datastore"]:
            raise ValueError("Actual AML default datastore differs from artifact_storage; re-run project persona reconciliation")
        # SDK Code/Environment upload also explicitly selects workspaceblobstore.
        upload = client.datastores.get("workspaceblobstore")
        verify_datastore(artifacts, upload)
        credentialless(upload)
    validate_workload_identity(runtime)
    if runtime.get("persona_access_mode") == "groups-v1":
        expected = runtime["managed_identity_resource_id"].lower()
        client_id = runtime["job_identity"]["client_id"].lower()
        for name in sorted({runtime[key] for key in ("compute", "gpu_compute") if runtime.get(key)}):
            compute = client.compute.get(name.removeprefix("azureml:"))
            identity = getattr(compute, "identity", None)
            entries = getattr(identity, "user_assigned_identities", None) or []
            if not any(str(getattr(entry, "resource_id", "")).lower() == expected
                       and str(getattr(entry, "client_id", "")).lower() == client_id for entry in entries):
                raise ValueError(f"Configured job identity is not attached to compute {name}; have the operator provision it and its project grants")


def resolve_location(location: str, value: dict) -> str:
    """Retarget only a known storage profile, keeping its complete object key."""
    selected = selection(value)
    if selected is None or not isinstance(location, str):
        return location
    chosen = selected[1]["common" if selected[0] else "project"]
    if "?" in location or "#" in location:
        raise ValueError("Selected lake inputs must not contain SAS/query credentials or fragments")
    for profile in selected[1].values():
        host = urlsplit(profile["account_url"]).netloc
        prefixes = (
            (f"azureml://datastores/{profile['datastore']}/paths/", f"azureml://datastores/{chosen['datastore']}/paths/"),
            (profile["account_url"] + "/" + profile["container"] + "/", chosen["account_url"] + "/" + chosen["container"] + "/"),
            (f"wasbs://{profile['container']}@{host}/", f"wasbs://{chosen['container']}@{urlsplit(chosen['account_url']).netloc}/"),
            (f"abfss://{profile['container']}@{host.replace('.blob.', '.dfs.')}/",
             f"abfss://{chosen['container']}@{urlsplit(chosen['account_url']).netloc.replace('.blob.', '.dfs.')}/"),
        )
        for old, new in prefixes:
            if location.startswith(old):
                return new + location[len(old):]
    if location.startswith(("azureml:", "https://", "http://", "wasb:", "wasbs:", "abfs:", "abfss:")):
        raise ValueError("Storage-selected data URI does not match a configured profile; use a selected datastore path or input_path")
    return location


def resolve_storage_selection(value: dict) -> dict:
    if not isinstance(value, dict):
        raise ValueError("Storage configuration must be a JSON object")
    result = deepcopy(value)
    choice = selection(result)
    if choice is None:
        for field in ("output_storage", "artifact_storage"):
            profile = project_profile(result, field)
            if profile:
                result[field] = profile
        validate_workload_identity(result)
        return result
    common, profiles = choice
    profile = profiles["common" if common else "project"]
    runtime = result.get("runtime", result)
    expected_group = runtime.get("common_resource_group") if common else runtime.get("resource_group")
    expected_group = expected_group or (result.get("common_resource_group") if common else result.get("resource_group"))
    if expected_group and profile["resource_group"].casefold() != expected_group.casefold():
        raise ValueError("Selected storage resource group differs from the common/project scope")
    if common and runtime.get("resource_group") and profile["resource_group"].casefold() == runtime["resource_group"].casefold():
        raise ValueError("Common lake must be in the common resource group, not the project resource group")
    result[FLAG], result[PROFILES] = common, profiles
    storage = result.get("storage", {})
    if not isinstance(storage, dict):
        raise ValueError("storage must be an object")
    result["storage"] = {**storage, **profile}
    result["datastore"] = profile["datastore"]
    if "input_path" in result:
        from .lake import relative_key
        key = relative_key(result["input_path"].rstrip("/"))
        result["input_data"] = f"azureml://datastores/{profile['datastore']}/paths/{key}" + ("/" if result["input_path"].endswith("/") else "")
    for key in ("input_data", "input_uri"):
        if key in result:
            result[key] = resolve_location(result[key], result)
    if "lake" in result:
        lake = result["lake"]
        if not isinstance(lake.get("storage", {}), dict):
            raise ValueError("lake.storage must be an object")
        lake["storage"] = {**lake.get("storage", {}), **profile}
    if "runtime" in result:
        runtime = result["runtime"]
        runtime["datastore"] = profile["datastore"]
        runtime["storage"] = deepcopy(result["storage"])
        for key in (FLAG, PROFILES):
            runtime[key] = deepcopy(result[key])
        for key in ("input_data", "input_uri"):
            if key in runtime:
                runtime[key] = resolve_location(runtime[key], result)
    for field in ("output_storage", "artifact_storage"):
        profile = project_profile(result, field)
        if profile:
            result[field] = profile
    validate_workload_identity(result)
    return result


def _datastore_type(value) -> str:
    """Normalize CLI JSON ('azure_blob') and SDK enum ('AzureBlob') datastore types."""
    value = getattr(value, "value", value)
    compact = str(value or "").replace("_", "").replace("-", "").lower()
    return {"azureblob": "azure_blob", "azuredatalakegen2": "azure_data_lake_gen2"}.get(compact, compact)


def verify_datastore(storage: dict, actual) -> None:
    def field(key):
        return actual.get(key) if isinstance(actual, dict) else getattr(actual, key, None)
    if (field("account_name") != storage["account_name"]
            or (field("container_name") or field("filesystem")) != storage["container"]
            or _datastore_type(field("type")) not in ("azure_blob", "azure_data_lake_gen2")):
        raise ValueError("Existing AML datastore does not bind the selected storage account/container; provision the correct binding explicitly")


def validate_job_storage(document: dict, runtime: dict) -> None:
    resolved = resolve_storage_selection(runtime)
    output = project_profile(resolved, "output_storage")
    if output:
        _validate_split_job_storage(document, resolved, output)
        return
    if selection(resolved) is None:
        return
    selected = resolved["storage"]
    cloud = ("azureml:", "https://", "http://", "wasb://", "wasbs://", "abfs://", "abfss://")
    def visit(value, data_inputs=False):
        if isinstance(value, dict):
            if value.get("type") in ("string", "integer", "number", "boolean"):
                return
            for key, item in value.items():
                if key in ("path", "uri", "default_datastore", "training_data", "validation_data", "test_data") and isinstance(item, str):
                    if key == "default_datastore":
                        if item.removeprefix("azureml:") != selected["datastore"]:
                            raise ValueError("Rendered job uses a different default datastore; render again after switching storage")
                    elif item.startswith(cloud):
                        model_type = value.get("type", value.get("jobInputType"))
                        if model_type in ("mlflow_model", "custom_model", "triton_model") and (
                            re.fullmatch(r"azureml:[A-Za-z0-9_.-]+:[A-Za-z0-9_.-]+", item)
                            or (item.startswith("azureml://") and "/models/" in item and "/versions/" in item)
                        ):
                            continue
                        if resolve_location(item, resolved) != item:
                            raise ValueError("Rendered job still targets the other storage profile; render again")
                else:
                    visit(item, data_inputs or key == "inputs")
        elif isinstance(value, list):
            for item in value:
                visit(item, data_inputs)
        elif data_inputs and isinstance(value, str) and value.startswith(cloud):
            if resolve_location(value, resolved) != value:
                raise ValueError("Rendered job still targets the other storage profile; render again")
    visit(document)


def _validate_split_job_storage(document, runtime, output):
    source = selected_profile(runtime)
    profiles = [profile for profile in (source, output) if profile]

    def matches(uri, profile):
        host = urlsplit(profile["account_url"]).netloc
        return uri.startswith((
            f"azureml://datastores/{profile['datastore']}/paths/",
            profile["account_url"] + "/" + profile["container"] + "/",
            f"abfss://{profile['container']}@{host.replace('.blob.', '.dfs.')}/",
            f"wasbs://{profile['container']}@{host}/",
        ))

    def visit(value, writing=False):
        if isinstance(value, dict):
            if value.get("type") in ("string", "integer", "number", "boolean"):
                return
            if runtime.get("persona_access_mode") == "groups-v1" and value.get("type") in (
                "command", "automl", "sweep",
            ) and value.get("identity") != runtime["job_identity"]:
                raise ValueError("Rendered job identity does not match the reviewed compute identity; render again")
            for key, item in value.items():
                if key == "datastore" and "path" in value and isinstance(item, str):
                    if not str(value["path"]).startswith(("azureml:", "http:", "https:", "wasbs:", "abfss:")):
                        if item.removeprefix("azureml:") != output["datastore"]:
                            raise ValueError("Local input upload must use project output_storage, never Common source storage")
                if key == "default_datastore" and isinstance(item, str):
                    if item.removeprefix("azureml:") != output["datastore"]:
                        raise ValueError("Job default output datastore must be project output_storage")
                elif key in ("path", "uri") and isinstance(item, str):
                    if item.startswith("${{") or item.startswith("REPLACE_WITH_"):
                        continue
                    if value.get("type") in ("mlflow_model", "custom_model", "triton_model") and not writing:
                        if re.fullmatch(r"azureml:[A-Za-z0-9_.-]+:[A-Za-z0-9_.-]+", item):
                            continue
                        if re.fullmatch(r"(?:azureml:)?/subscriptions/[^/]+/resourceGroups/[^/]+/providers/"
                                        r"Microsoft.MachineLearningServices/workspaces/[^/]+/models/[^/]+/versions/[^/]+",
                                        item, re.I):
                            continue
                    if item.startswith(("azureml:", "http:", "https:", "wasb:", "wasbs:", "abfs:", "abfss:")):
                        if "?" in item or "#" in item:
                            raise ValueError("Job storage URI must not contain credentials or fragments")
                        if not any(matches(item, profile) for profile in ([output] if writing else profiles)):
                            raise ValueError("Job output must target writable project output_storage" if writing else
                                             "Job input is not bound to a reviewed source or project output datastore")
                else:
                    visit(item, writing or key == "outputs")
        elif isinstance(value, list):
            for item in value:
                visit(item, writing)
    visit(document)
