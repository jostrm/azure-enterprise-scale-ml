from __future__ import annotations

import argparse
from copy import deepcopy
import gzip
import hashlib
import io
import json
import shutil
import subprocess
import tarfile
import time
from pathlib import Path
from urllib.parse import urlencode, urlsplit
from uuid import UUID

from azure.core.exceptions import ResourceNotFoundError
from azure.storage.blob import BlobServiceClient

from aifactory_agent.config import Settings, credential, load_settings, resolve_application_insights
from aifactory_agent.costs import DEFAULT_VARIABLES_RELATIVE_PATH, default_template_source
from aifactory_agent.knowledge import _excluded
from aifactory_agent.workloads import package_sources
from aifactory_agent.usage_producer import producer_source

BASE = Path(__file__).resolve().parent
USAGE_PRODUCER = producer_source(BASE.parents[2])
IMAGE = "mcr.microsoft.com/azure-cli@sha256:e3768dde8142efa45d8f356a317aaac77abd7da15ba3719b0a150e9453f251db"
OWNER = "enterprise-scale-ai-factory-agent"
ARM = "https://management.azure.com"
APP_API = "2025-01-01"


def az(*args):
    executable = shutil.which("az")
    if not executable:
        raise RuntimeError("Azure CLI is required.")
    response = subprocess.run([executable, *args, "--output", "json", "--only-show-errors"],
                              capture_output=True, text=True, check=True, timeout=900)
    return json.loads(response.stdout) if response.stdout.strip() else None


def resource_names(settings):
    return {
        "searchName": urlsplit(settings.azure.search_endpoint).hostname.split(".")[0],
        "storageName": urlsplit(settings.azure.storage_endpoint).hostname.split(".")[0],
        "storageContainer": settings.azure.storage_container,
        "foundryAccount": settings.azure.foundry_account,
        "foundryProject": settings.azure.foundry_project,
        "agentName": settings.agent_name,
        "agentInvocation": settings.agent_invocation,
    }


def identity_permissions(settings) -> list[str]:
    permissions = ["Search index data read", "Owned Blob container read/write", "OpenAI embeddings/inference",
                   ("Invocation of the configured agent endpoint only" if settings.agent_invocation == "agent_endpoint"
                    else "Foundry project Responses execution"),
                   "Resource-group inventory read"]
    if settings.voice.enabled:
        permissions.append("Azure Voice Live on the Foundry account: Cognitive Services User and Foundry User (Azure AI User); "
                           "live voice only, broader than the project-scoped runtime role, never removed by turning it off")
    if settings.teams_meetings.enabled:
        permissions.append("ACS identity issuance/deletion on the separately approved ACS resource; "
                           "prerequisite only, not granted by this application deployment")
    return permissions


def voice_role_arguments(identity_name: str, names: dict) -> list[str]:
    return [f"identityName={identity_name}", f"foundryAccount={names['foundryAccount']}"]


def application_scale_parameters(settings) -> dict:
    meetings = settings.teams_meetings.enabled
    return {"minReplicas": 1, "maxReplicas": 1 if meetings else 2, "attendedMeetingsEnabled": meetings}


def meeting_runtime_limitation(settings) -> dict | None:
    if not settings.teams_meetings.enabled:
        return None
    return {"replicas": 1, "asgi_workers": 1,
            "reason": "Meeting tickets and cleanup are per-process state. This attended pilot "
                      "requires one replica and one ASGI worker. Restart or deployment ends "
                      "active sessions; the pilot is not highly available."}


def _require_role(scope: str, principal: str, role: str) -> None:
    subscription = scope.split("/")[2]
    path = scope + "/providers/Microsoft.Authorization/roleAssignments"
    url = f"{ARM}{path}?" + urlencode({"api-version": "2022-04-01", "$filter": "atScope()"})
    seen = set()
    while url:
        parsed = urlsplit(url)
        if (parsed.scheme != "https" or parsed.netloc != "management.azure.com"
                or parsed.path.lower() != path.lower() or parsed.fragment or "\\" in url
                or url in seen or len(seen) >= 20):
            raise RuntimeError("Invalid bootstrap role-assignment continuation.")
        seen.add(url)
        page = az("rest", "--method", "get", "--url", url, "--subscription", subscription)
        for item in page.get("value", []):
            props = item.get("properties") or {}
            if (str(props.get("scope", "")).lower() == scope.lower()
                    and str(props.get("principalId", "")).lower() == principal.lower()
                    and str(props.get("roleDefinitionId", "")).lower() == (
                        f"/subscriptions/{subscription}/providers/Microsoft.Authorization/roleDefinitions/{role}".lower())
                    and not props.get("condition") and not props.get("conditionVersion")):
                return
        url = page.get("nextLink") or ""
    raise RuntimeError(f"Approved bootstrap role {role} for {principal} on {scope} is missing; "
                      "an authorized bootstrap identity must provision it. Update never creates roles.")


def approved_update_resources(settings, args, environment: dict) -> dict:
    """Verify both existing workloads before uploading a bundle or changing either workload."""
    scope = next(iter(settings.scopes.values()))
    group = f"/subscriptions/{scope.subscription_id}/resourceGroups/{scope.resource_group}"
    if args.identity_name.lower() == args.refresh_identity_name.lower():
        raise ValueError("The runtime and refresh identities must be separate approved resources.")
    names = resource_names(settings)
    search = group + "/providers/Microsoft.Search/searchServices/" + names["searchName"]
    container = (group + "/providers/Microsoft.Storage/storageAccounts/" + names["storageName"]
                 + "/blobServices/default/containers/" + names["storageContainer"])
    foundry = group + "/providers/Microsoft.CognitiveServices/accounts/" + names["foundryAccount"]
    project = foundry + "/projects/" + names["foundryProject"]
    common_roles = [(container, "ba92f5b4-2d11-453d-a403-e96b0029c9fe"),
                    (foundry, "5e0bd9bd-7b93-4f28-af87-19fc36ad61bd")]
    runtime_roles = [
        *common_roles, (search, "1407120a-92aa-4202-b7e9-c0e197c71c8f"),
        (group, "acdd72a7-3385-48ef-bd42-f606fba81ae7"),
        ((project + "/agents/" + settings.agent_name, "eed3b665-ab3a-47b6-8f48-c9382fb1dad6")
         if settings.agent_invocation == "agent_endpoint" else (project, "142bfaed-a13f-4c2d-bed2-6db62c4a1009")),
    ]
    if settings.voice.enabled:
        runtime_roles.extend((foundry, role) for role in (
            "a97b65f3-24c7-4388-baec-2e87135dc908", "53ca6127-db72-4b80-b1b0-d745d6d5456d"))
    refresh_roles = [*common_roles, (search, "8ebe5a00-799e-43f5-93ac-243d3dce84a7"),
                     (search, "acdd72a7-3385-48ef-bd42-f606fba81ae7")]
    approved = {}
    for key, kind, name, identity_name, roles in (
        ("app", "containerApps", args.app_name, args.identity_name, runtime_roles),
        ("refresh", "jobs", args.refresh_job_name, args.refresh_identity_name, refresh_roles),
    ):
        identity_id = group + "/providers/Microsoft.ManagedIdentity/userAssignedIdentities/" + identity_name
        resource_id = group + f"/providers/Microsoft.App/{kind}/{name}"
        try:
            identity = az("resource", "show", "--ids", identity_id, "--api-version", "2023-01-31",
                          "--subscription", str(scope.subscription_id))
            resource = az("resource", "show", "--ids", resource_id, "--api-version", APP_API,
                          "--subscription", str(scope.subscription_id))
        except subprocess.CalledProcessError as exc:
            raise RuntimeError("Update requires readable, approved identities and already attached workloads; "
                              "ask the authorized bootstrap owner to provision or repair them.") from exc
        for value, expected_id in ((identity, identity_id), (resource, resource_id)):
            if (str(value.get("id", "")).lower() != expected_id.lower()
                    or (value.get("tags") or {}).get("managed-by") != OWNER):
                raise RuntimeError("Update refuses a missing or unowned bootstrap resource.")
        props = identity.get("properties") or {}
        for field in ("clientId", "principalId", "tenantId"):
            UUID(props.get(field, ""))
        if props["tenantId"].lower() != str(scope.tenant_id).lower():
            raise RuntimeError("Approved managed identity belongs to another tenant.")
        hosting = resource.get("identity") or {}
        attached = {key.lower(): value for key, value in (hosting.get("userAssignedIdentities") or {}).items()}
        if (hosting.get("type") != "UserAssigned" or set(attached) != {identity_id.lower()}
                or any(str(attached[identity_id.lower()].get(field, "")).lower() != props[field].lower()
                      for field in ("clientId", "principalId"))):
            raise RuntimeError("Existing identity attachment differs from the approved bootstrap; update cannot reattach it.")
        state = resource.get("properties") or {}
        references = [state[key] for key in ("environmentId", "managedEnvironmentId") if state.get(key)]
        if (not references or any(value.lower() != environment["id"].lower() for value in references)
                or state.get("provisioningState") != "Succeeded"):
            raise RuntimeError("Existing workload must be provisioned in the exact approved environment.")
        for role_scope, role in roles:
            _require_role(role_scope, props["principalId"], role)
        approved[key] = {"resource": resource, "identity": identity}
    return approved


def _contains_expected(current, expected) -> bool:
    if isinstance(expected, dict):
        return isinstance(current, dict) and all(_contains_expected(current.get(key), value)
                                                  for key, value in expected.items())
    if isinstance(expected, list):
        return (isinstance(current, list) and len(current) == len(expected)
                and all(_contains_expected(left, right) for left, right in zip(current, expected)))
    return current == expected


def update_applications(settings, args, approved: dict, blob: str, digest: str) -> dict:
    updates = []
    for key in ("app", "refresh"):
        resource = approved[key]["resource"]
        identity = approved[key]["identity"]["properties"]
        template = deepcopy(resource["properties"]["template"])
        template.pop("revisionSuffix", None)
        containers = template.get("containers") or []
        expected = "agent" if key == "app" else "refresh"
        if len(containers) != 1 or containers[0].get("name") != expected:
            raise RuntimeError("Update requires the exact bootstrapped application/refresh template.")
        container = containers[0]
        container.update(image=IMAGE, command=["/bin/sh", "-c"],
                        args=[(BASE / "infra" / "bootstrap.sh").read_text(encoding="utf-8")])
        values = {
            "AZURE_CLIENT_ID": identity["clientId"], "BUNDLE_ACCOUNT": resource_names(settings)["storageName"],
            "BUNDLE_CONTAINER": settings.azure.storage_container, "BUNDLE_BLOB": blob, "BUNDLE_SHA256": digest,
            "PYTHONUNBUFFERED": "1", "PIP_DISABLE_PIP_VERSION_CHECK": "1",
        }
        properties = {"template": template}
        if key == "app":
            template["scale"] = {name: value for name, value in application_scale_parameters(settings).items()
                                if name != "attendedMeetingsEnabled"}
            if settings.teams_meetings.enabled:
                values["WEB_CONCURRENCY"] = "1"
        else:
            values["AGENT_COMMAND"] = "ingest"
            if settings.usage_tracking.enabled:
                values["AIFACTORY_WORKLOAD_PRINCIPAL"] = json.dumps({
                    "tenant_id": identity["tenantId"], "object_id": identity["principalId"],
                    "client_id": identity["clientId"],
                })
            configuration = deepcopy(resource["properties"]["configuration"])
            if configuration.get("triggerType") != "Schedule":
                raise RuntimeError("The approved refresh job must use a scheduled trigger.")
            configuration["scheduleTriggerConfig"]["cronExpression"] = args.refresh_schedule
            properties["configuration"] = configuration
        container["env"] = [{"name": name, "value": value} for name, value in values.items()]
        updates.append((key, resource, {"tags": {**resource["tags"], "bundle-sha256": digest},
                                       "properties": properties}))
    result = {}
    for key, resource, body in updates:
        path = BASE / ".build" / f"{key}.update.json"
        path.write_text(json.dumps(body), encoding="utf-8")
        az("rest", "--method", "patch", "--url", f"{ARM}{resource['id']}?api-version={APP_API}",
           "--body", "@" + str(path), "--subscription", resource["id"].split("/")[2])
        for attempt in range(120):
            current = az("resource", "show", "--ids", resource["id"], "--api-version", APP_API,
                         "--subscription", resource["id"].split("/")[2])
            state = current["properties"].get("provisioningState")
            if current.get("identity") != resource.get("identity"):
                raise RuntimeError("The approved workload identity changed during update.")
            if state == "Succeeded" and _contains_expected(current["properties"], body["properties"]):
                result[key] = {"resource_id": resource["id"], "provisioning_state": state}
                if key == "app":
                    result[key]["fqdn"] = current["properties"]["configuration"]["ingress"]["fqdn"]
                break
            if state in {"Failed", "Canceled"} or attempt == 119:
                raise RuntimeError(f"Routine update did not succeed: {resource['id']} ({state}).")
            time.sleep(5)
    return result


def graph_bundle(settings) -> dict | None:
    config = settings.dual_graph
    if config is None:
        return None
    if config.expected_snapshot_id is None:
        raise RuntimeError("Graph packaging requires an approved expected_snapshot_id pin.")
    from aifactory_agent.dual_graph import DualGraphStore, GraphError
    immutable = config.snapshot_root.name == config.expected_snapshot_id
    try:
        bundle = DualGraphStore(
            config.snapshot_root, expected_snapshot_id=config.expected_snapshot_id,
            repository_root=None if immutable else settings.knowledge.repository_root,
        ).export_snapshot()
    except (GraphError, OSError) as error:
        raise RuntimeError("Graph snapshot failed integrity validation; no bundle was created.") from error
    if not immutable and bundle["freshness"]["status"] != "fresh":
        raise RuntimeError("A moving graph root must be fresh; select a reviewed immutable snapshot explicitly.")
    return bundle


def package(settings, client_id: str, destination: Path) -> dict:
    wheels = BASE / ".build" / "wheels"
    if not wheels.exists() or not list(wheels.glob("*.whl")):
        raise RuntimeError("Download the locked Linux CPython 3.12 wheels before packaging.")
    root = settings.knowledge.repository_root
    graph = graph_bundle(settings)
    cloud = settings.model_dump(mode="json")
    cloud["azure"]["credential"] = "managed_identity"
    cloud["azure"]["managed_identity_client_id"] = client_id
    cloud["knowledge"]["repository_root"] = "/tmp/agent-app/repository"
    if graph is not None:
        cloud["dual_graph"].update(
            snapshot_root="/tmp/agent-app/dual_graph/snapshots/" + graph["snapshot_id"],
            expected_snapshot_id=graph["snapshot_id"], allow_source_access=False,
        )
    workload_sources = list(package_sources(settings))
    cloud["workloads"]["repository_root"] = "/tmp/agent-app/workload_sources"
    template, template_hash = default_template_source(root, settings.costs)
    if template.is_symlink() or template.stat().st_size > 2_000_000:
        raise RuntimeError("The approved cost template must be a bounded regular file.")
    with template.open("rb") as stream:
        actual = hashlib.file_digest(stream, "sha256").hexdigest()
    if template_hash is not None and actual != template_hash.lower():
        raise RuntimeError("The default cost template changed from its trusted SHA-256 pin.")
    # The bundle pins the bytes it ships, so the running application verifies exactly this template.
    cloud["costs"]["default_variables_path"] = DEFAULT_VARIABLES_RELATIVE_PATH.as_posix()
    cloud["costs"]["default_variables_sha256"] = actual
    if settings.azure.application_insights_name:
        resolved = resolve_application_insights(settings, resource_reader=az, refresh=True)
        cloud["azure"]["application_insights_connection_string"] = resolved.azure.application_insights_connection_string
    Settings.model_validate(cloud).require_runtime_usage_sink()
    build = BASE / ".build"
    build.mkdir(exist_ok=True)
    config = build / "config.json"
    config.write_text(json.dumps(cloud, indent=2), encoding="utf-8")
    members = []
    def normalize(info):
        if "__pycache__" in info.name or "node_modules" in info.name.split("/"):
            return None
        info.uid = info.gid = 0
        info.uname = info.gname = ""
        info.mtime = 0
        return info

    with destination.open("wb") as output, gzip.GzipFile(fileobj=output, mode="wb", mtime=0, filename="") as compressed, tarfile.open(fileobj=compressed, mode="w") as archive:
        for relative in ("aifactory_agent", "requirements.lock.txt"):
            archive.add(BASE / relative, arcname=relative, filter=normalize)
        archive.add(USAGE_PRODUCER, arcname="aifactory_agent/_finops_usage.py", filter=normalize)
        archive.add(config, arcname="config.json", filter=normalize)
        if graph is not None:
            for relative, content in sorted(graph["files"].items()):
                entry = tarfile.TarInfo("dual_graph/snapshots/" + graph["snapshot_id"] + "/" + relative)
                entry.size = len(content)
                entry.mode = 0o444
                archive.addfile(normalize(entry), io.BytesIO(content))
        archive.add(wheels, arcname="wheels", filter=normalize)
        archive.add(BASE.parent / "agent_factory", arcname="shared/agent_factory",
                    filter=normalize)
        archive.add(root / "environment_setup" / "azurefactory-cli" / "src",
                    arcname="repository/environment_setup/azurefactory-cli/src",
                    filter=normalize)
        archive.add(template, arcname="repository/" + DEFAULT_VARIABLES_RELATIVE_PATH.as_posix(), filter=normalize)
        workload_directory = tarfile.TarInfo("workload_sources")
        workload_directory.type = tarfile.DIRTYPE
        workload_directory.mode = 0o755
        archive.addfile(workload_directory)
        for source, relative in workload_sources:
            archive.add(source, arcname=relative, recursive=False, filter=normalize)
        # Only the configured text corpus is packaged; never copy the checkout or .git.
        for pattern in settings.knowledge.includes:
            for path in root.glob(pattern):
                if not path.is_file() or path.is_symlink():
                    continue
                relative = path.relative_to(root).as_posix()
                if relative in members or _excluded(relative, settings):
                    continue
                if path.suffix.lower() not in {".md", ".py"}:
                    continue
                archive.add(path, arcname="repository/" + relative, filter=normalize)
                members.append(relative)
    with destination.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    return {"sha256": digest, "source_files": len(members), "bytes": destination.stat().st_size}


def main():
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--config", required=True)
    parser.add_argument("--environment", required=True)
    parser.add_argument("--app-name", default="aifactory-agent-project001-dev")
    parser.add_argument("--identity-name", default="mi-aifactory-agent-dev")
    parser.add_argument("--refresh-job-name", default="aifactory-agent-refresh-dev")
    parser.add_argument("--refresh-identity-name", default="mi-aifactory-agent-refresh-dev")
    parser.add_argument("--refresh-schedule", default="0 3 * * *")
    parser.add_argument("--integration", default="", help="Tag value set by a pipeline integration that creates the app.")
    parser.add_argument("--mode", choices=("full", "bootstrap", "update"), default="full",
                        help="full/bootstrap require privileged identity and RBAC provisioning; update reuses approved attachments.")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    settings = load_settings(args.config)
    scopes = list(settings.scopes.values())
    scope = scopes[0]
    if any(item.subscription_id != scope.subscription_id or item.resource_group != scope.resource_group
           for item in scopes):
        raise ValueError("One approved resource group per deployment is required.")
    if scope.environment != "dev":
        raise ValueError("This first deployment command is restricted to an approved DEV scope.")
    names = resource_names(settings)
    env = az("resource", "show", "--subscription", str(scope.subscription_id),
             "--resource-group", scope.resource_group, "--resource-type", "Microsoft.App/managedEnvironments",
             "--name", args.environment, "--api-version", "2025-01-01")
    if not env["properties"].get("vnetConfiguration", {}).get("internal"):
        raise ValueError("The existing Container Apps environment must be internal; public networking is not enabled by this deployment.")
    approved = approved_update_resources(settings, args, env) if args.mode == "update" else None
    plan = {"resource_group": scope.resource_group, "subscription": str(scope.subscription_id), "mode": args.mode,
            "additions": [args.identity_name, args.app_name, args.refresh_identity_name, args.refresh_job_name],
            "reuse": {"environment": args.environment, **names},
            "image": IMAGE, "network_changes": False,
            "identity_permissions": identity_permissions(settings),
            "refresh_job": {"schedule_utc": args.refresh_schedule, "source": "approved immutable repository snapshot",
                            "bind_workload_identity": settings.usage_tracking.enabled,
                            "permissions": ["Search schema read/documents write", "Owned Blob state", "Embeddings"]},
            "entra_changes": False, "factory_api_host": False,
            "application_scale": application_scale_parameters(settings),
            "attended_meeting_pilot": meeting_runtime_limitation(settings)}
    if approved is not None:
        plan.update(additions=[], identity_permissions="verified existing grants; no identity/RBAC/attachment writes")
    if not args.apply:
        print(json.dumps(plan, indent=2))
        return
    common = ("--subscription", str(scope.subscription_id), "--resource-group", scope.resource_group)
    existing = az("resource", "list", *common) if approved is None else []
    for item in existing:
        if item["name"] in {args.app_name, args.identity_name, args.refresh_job_name, args.refresh_identity_name}:
            if (item.get("tags") or {}).get("managed-by") != "enterprise-scale-ai-factory-agent":
                raise RuntimeError(f"Refusing to modify an existing unowned resource: {item['name']}.")
    if approved is None:
        identity = az("deployment", "group", "create", *common, "--name", "aifactory-agent-identity",
                      "--template-file", str(BASE / "infra" / "identity.bicep"),
                      "--parameters", f"location={settings.location}", f"identityName={args.identity_name}",
                      *(f"{key}={value}" for key, value in names.items()))
        client_id = identity["properties"]["outputs"]["clientId"]["value"]
    else:
        client_id = approved["app"]["identity"]["properties"]["clientId"]
    if settings.voice.enabled and approved is None:
        az("deployment", "group", "create", *common, "--name", "aifactory-agent-voice-roles",
           "--template-file", str(BASE / "infra" / "voice-roles.bicep"),
           "--parameters", *voice_role_arguments(args.identity_name, names))
    bundle = BASE / ".build" / "agent-bundle.tar.gz"
    result = package(settings, client_id, bundle)
    blob_name = f"deployments/{result['sha256']}/agent-bundle.tar.gz"
    with BlobServiceClient(settings.azure.storage_endpoint, credential(settings)) as blobs:
        target = blobs.get_blob_client(settings.azure.storage_container, blob_name)
        try:
            existing_bundle = target.get_blob_properties()
        except ResourceNotFoundError:
            with bundle.open("rb") as stream:
                target.upload_blob(stream, overwrite=False,
                                   metadata={"sha256": result["sha256"], "owner": "aifactory-agent"})
        else:
            if (existing_bundle.metadata.get("sha256") != result["sha256"]
                    or existing_bundle.size != result["bytes"]):
                raise RuntimeError("An existing immutable deployment bundle has conflicting metadata.")
    if approved is not None:
        updates = update_applications(settings, args, approved, blob_name, result["sha256"])
        print(json.dumps({
            "plan": plan, "bundle": result, "updates": updates, "deployment_state": "Succeeded",
            "outputs": {"fqdn": {"type": "String", "value": updates["app"]["fqdn"]},
                        "appId": {"type": "String", "value": updates["app"]["resource_id"]}},
            "refresh_job_outputs": {
                "jobId": {"type": "String", "value": updates["refresh"]["resource_id"]},
                "identityClientId": {"type": "String", "value": approved["refresh"]["identity"]["properties"]["clientId"]},
            },
        }, indent=2))
        return
    parameters = {
        "location": settings.location, "environmentLocation": env.get("location", ""), "appName": args.app_name,
        "environmentName": args.environment, "identityName": args.identity_name,
        "image": IMAGE, "storageAccount": names["storageName"],
        "storageContainer": names["storageContainer"], "bundleBlob": blob_name,
        "bundleSha256": result["sha256"], "integration": args.integration,
        **application_scale_parameters(settings),
        "bootstrapCommand": (BASE / "infra" / "bootstrap.sh").read_text(encoding="utf-8"),
    }
    parameter_file = BASE / ".build" / "app.parameters.json"
    parameter_file.write_text(json.dumps({
        "$schema": "https://schema.management.azure.com/schemas/2019-04-01/deploymentParameters.json#",
        "contentVersion": "1.0.0.0", "parameters": {key: {"value": value} for key, value in parameters.items()},
    }), encoding="utf-8")
    deployed = az("deployment", "group", "create", *common, "--name", "aifactory-agent-app",
                  "--template-file", str(BASE / "infra" / "application.bicep"),
                  "--parameters", "@" + str(parameter_file))
    refresh_parameters = {
        "location": settings.location, "environmentLocation": env.get("location", ""), "jobName": args.refresh_job_name,
        "environmentName": args.environment, "identityName": args.refresh_identity_name,
        "image": IMAGE, "searchName": names["searchName"], "foundryAccount": names["foundryAccount"],
        "storageAccount": names["storageName"], "storageContainer": names["storageContainer"],
        "bundleBlob": blob_name, "bundleSha256": result["sha256"],
        "bootstrapCommand": parameters["bootstrapCommand"], "schedule": args.refresh_schedule,
        "bindWorkloadIdentity": settings.usage_tracking.enabled,
    }
    refresh_file = BASE / ".build" / "refresh.parameters.json"
    refresh_file.write_text(json.dumps({
        "$schema": "https://schema.management.azure.com/schemas/2019-04-01/deploymentParameters.json#",
        "contentVersion": "1.0.0.0", "parameters": {key: {"value": value} for key, value in refresh_parameters.items()},
    }), encoding="utf-8")
    refresh = az("deployment", "group", "create", *common, "--name", "aifactory-agent-refresh",
                 "--template-file", str(BASE / "infra" / "refresh.bicep"),
                 "--parameters", "@" + str(refresh_file))
    print(json.dumps({"plan": plan, "bundle": result, "deployment_state": deployed["properties"]["provisioningState"],
                      "outputs": deployed["properties"]["outputs"],
                      "refresh_job_outputs": refresh["properties"]["outputs"]}, indent=2))


if __name__ == "__main__":
    main()
