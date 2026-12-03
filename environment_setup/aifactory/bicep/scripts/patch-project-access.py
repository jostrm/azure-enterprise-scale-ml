#!/usr/bin/env python3
"""Access-only patch for an existing project. Plan reads Azure; apply writes RBAC."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import sys
import tempfile


BICEP = Path(__file__).resolve().parent.parent
GUID = re.compile(r"[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}")
ACR_PUSH = "8311e382-0749-4cb8-b61a-304f252e45ec"
READER = "acdd72a7-3385-48ef-bd42-f606fba81ae7"


def text(value, name, empty=False):
    if not isinstance(value, str) or (not value and not empty):
        raise ValueError(f"{name} must be a string")
    if any(ord(c) < 32 for c in value) or "$(" in value or "<" in value or ">" in value:
        raise ValueError(f"{name} contains a placeholder, unresolved variable or control character")
    return value


def guid(value, name):
    if not isinstance(value, str) or not GUID.fullmatch(value):
        raise ValueError(f"{name} must be an Entra/Azure GUID")
    return value.lower()


def boolean(value, name):
    if isinstance(value, bool):
        return value
    if value in ("true", "false"):
        return value == "true"
    raise ValueError(f"{name} must be true or false")


def load_values(path, environment):
    payload = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if not isinstance(payload, dict) or not isinstance(payload.get("dev"), dict):
        raise ValueError("Use the full variables.json with its dev baseline")
    shared = runpy.run_path(str(BICEP / "scripts/apply-json-config-overrides.py"))
    values, _ = shared["selected_values"](payload, environment)
    return values


def scopes(values, environment):
    """Same RG naming contract as CmnAIfactoryNaming and persona deployment_scopes."""
    sub = guid(values.get(f"{environment}_sub_id"), f"{environment}_sub_id")
    number = values.get("project_number_000")
    if not isinstance(number, str) or not re.fullmatch(r"\d{3}", number) or number == "000":
        raise ValueError("project_number_000 must be a nonzero three-digit project number")
    prefix = text(values.get("admin_aifactoryPrefixRG", ""), "admin_aifactoryPrefixRG", True)
    suffix = text(values.get("admin_aifactorySuffixRG"), "admin_aifactorySuffixRG")
    location = text(values.get("admin_locationSuffix"), "admin_locationSuffix")
    project_prefix = text(values.get("projectPrefix", "esml-"), "projectPrefix", True)
    project_suffix = text(values.get("projectSuffix", "-rg"), "projectSuffix", True)
    common = values.get("commonResourceGroup_param") or (
        f"{prefix}{values.get('vnetResourceGroupBase', 'esml-common')}-{location}-{environment}{suffix}")
    project = f"{prefix}{project_prefix}project{number}-{location}-{environment}{suffix}{project_suffix}"
    for name in (common, project):
        if not isinstance(name, str) or not re.fullmatch(r"[\w().-]{1,90}", name) or name.endswith("."):
            raise ValueError("Configuration resolves to an invalid resource group name")
    return {key: f"/subscriptions/{sub}/resourceGroups/{name}"
            for key, name in (("common", common), ("project", project))}


def azure_cli(*args):
    executable = shutil.which("az")
    if not executable:
        raise FileNotFoundError("Install and authenticate Azure CLI before running this patch")
    command = [executable]
    if Path(executable).suffix.lower() in (".cmd", ".bat"):
        runtime = Path(executable).parent.parent / "python.exe"
        if not runtime.is_file():
            raise FileNotFoundError("Azure CLI Python runtime is missing")
        command = [str(runtime), "-X", "utf8", "-IBm", "azure.cli"]
    result = subprocess.run(
        [*command, *args, "--output", "json", "--only-show-errors"], capture_output=True,
        text=True, encoding="utf-8", timeout=1800,
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
    )
    if result.returncode:
        # A failed secret read can echo its response; never replay arbitrary CLI bodies.
        code = re.search(r"\(([A-Za-z][A-Za-z0-9]+)\)", result.stderr)
        raise RuntimeError(f"Azure {' '.join(args[:3])} failed ({code[1] if code else 'AzureCommandFailed'}). "
                           "Check this identity's read, role-definition/assignment and deployment permissions, "
                           "and private endpoint reachability. No failures are ignored.")
    return json.loads(result.stdout) if result.stdout.strip() else None


def one_resource(items, scope, kind, pattern):
    if not isinstance(items, list):
        raise ValueError(f"{kind} discovery must return an array")
    matches = []
    for item in items:
        if not isinstance(item, dict):
            raise ValueError(f"Invalid {kind} discovery response")
        name = item.get("name", "")
        if not isinstance(name, str) or not re.fullmatch(pattern, name, re.I):
            continue
        expected = f"{scope}/providers/{kind}/{name}"
        if str(item.get("id", "")).lower() != expected.lower():
            raise ValueError(f"{kind} discovery returned an unexpected resource ID")
        matches.append(item)
    if len(matches) != 1:
        raise ValueError(f"Expected exactly one existing {kind} matching project configuration; "
                         "verify the environment, resource suffixes and existing resources")
    return matches[0]


def persona_mode(values):
    if "enablePersonas" in values:
        return "groups-v1" if boolean(values["enablePersonas"], "enablePersonas") else "legacy"
    mode = values.get("persona_access_mode", "legacy")
    if mode not in ("legacy", "groups-v1"):
        raise ValueError("persona_access_mode must be legacy or groups-v1")
    return mode


def persona_preview(values, environment, root, cli):
    if not (BICEP / "personas/pipeline.py").is_file():
        raise ValueError("This release has no groups-v1 engine; use its supported legacy configuration")
    sys.path.insert(0, str(BICEP))
    from personas import pipeline
    _, manifest = pipeline.configuration(values, environment, root)
    if manifest["adoption"]["execute_migration"]:
        raise ValueError("An access patch cannot migrate/remove legacy access; run the explicit adoption workflow")
    report = pipeline.access.provision(manifest, scope="project", execute=False,
                                       cli=None if cli is azure_cli else cli)
    if report.get("blockers") or report.get("state") == "blocked":
        raise ValueError("Persona access preview blocked: " + "; ".join(report.get("blockers", [])))
    return pipeline, manifest, report


def verify_registry_access(cli, sub, common_scope, registry, humans, workloads, deployment):
    contract = deployment.get("properties", {}).get("outputs", {}).get("registryAccess", {}).get("value", {})
    if str(contract.get("registryId", "")).lower() != registry.lower():
        raise RuntimeError("ACR deployment is missing the expected access contract")
    assignments = cli("role", "assignment", "list", "--scope", registry,
                      "--include-inherited", "--subscription", sub)
    if not isinstance(assignments, list):
        raise ValueError("Role discovery must return an array")
    def role_identity(value):
        # ARM can canonicalize RG-defined custom roles to subscription-level IDs.
        match = re.fullmatch(
            r"/subscriptions/([^/]+)(?:/resourceGroups/[^/]+)?/"
            r"providers/Microsoft.Authorization/roleDefinitions/([^/]+)", str(value), re.I)
        if not match:
            raise ValueError("Invalid role definition ID in access verification")
        return guid(match[1], "Role subscription"), guid(match[2], "Role definition")

    for principal in humans + workloads:
        roles = ["pushRoleId", "readerRoleId"] + (["credentialRoleId"] if principal in humans else [])
        for key in roles:
            allowed = {common_scope.lower()} if key == "pushRoleId" else {registry.lower()}
            if not contract.get(key) or not any(
                str(a.get("principalId", "")).lower() == principal
                and role_identity(a.get("roleDefinitionId", "")) == role_identity(contract[key])
                and str(a.get("scope", "")).lower() in allowed and not a.get("condition")
                for a in assignments
            ):
                raise RuntimeError(f"Expected {key} assignment is missing after deployment. "
                                   "Allow role propagation, then rerun the patch; access is not yet confirmed.")


def run(args, cli=None):
    cli = cli or azure_cli
    environment = "test" if args.environment == "stage" else args.environment
    values = load_values(args.variables_json, environment)
    targets = scopes(values, environment)
    sub = targets["common"].split("/")[2]
    tenant = guid(values.get("tenantId"), "tenantId")
    mode = persona_mode(values)
    if args.service_connection and args.service_connection != values.get(f"{environment}_service_connection"):
        raise ValueError("Selected service connection does not match variables.json for this environment")
    for flag in ("deleteAllForProject", "deleteAllServicesForProject", "deleteAllServicesForCommon"):
        if boolean(values.get(flag, "false"), flag):
            raise ValueError("Deletion configuration cannot be used for an access patch")
    account = cli("account", "show")
    if (str(account.get("id", "")).lower(), str(account.get("tenantId", "")).lower()) != (sub, tenant):
        raise ValueError("Selected Azure account tenant/subscription does not match variables.json; "
                         "select the intended account before running")
    for key, scope in targets.items():
        group = cli("group", "show", "--subscription", sub, "--name", scope.split("/")[4])
        if str(group.get("id", "")).lower() != scope.lower():
            raise ValueError("Existing resource group ID differs from configuration")
        previous = (group.get("tags") or {}).get("AIF-Persona-Access")
        if previous and previous != mode:
            raise ValueError(f"Resource group is marked {previous}; refusing an implicit access-mode migration")
        targets[key] = group["id"]
    persona = persona_preview(values, environment, Path(args.consumer_root).resolve(), cli) if mode == "groups-v1" else None
    result = {
        "mode": args.mode, "status": "planned", "environment": environment,
        "scopes": targets, "persona_access_mode": mode, "acr": None,
        "remaining_prerequisites": [
            "Runtime output/staging configuration, compute identity attachment, network and quota are not changed.",
            "Shared data publication, application bootstrap and subscription auditor setup remain separate operations.",
            "Role propagation and client credential refresh are required before testing user access.",
        ],
    }
    if persona:
        result["personas"] = persona[2]
    if boolean(values.get("useCommonACR", "true"), "useCommonACR"):
        common_name, project_name = (targets[key].split("/")[4] for key in ("common", "project"))
        location = re.escape(text(values["admin_locationSuffix"], "admin_locationSuffix"))
        common_suffix = text(values.get("admin_commonResourceSuffix", "-001"), "admin_commonResourceSuffix")
        suffix = text(values.get("admin_prjResourceSuffix", "-001"), "admin_prjResourceSuffix")
        if not all(re.fullmatch(r"-\d{3}", s) for s in (suffix, common_suffix)):
            raise ValueError("Resource suffixes must use -NNN format")
        registry = one_resource(cli("acr", "list", "--subscription", sub, "--resource-group", common_name),
                                targets["common"], "Microsoft.ContainerRegistry/registries",
                                rf"acrcommon[a-z0-9]{{5}}{location}{common_suffix[1:]}{environment}")
        details = cli("acr", "show", "--ids", registry["id"], "--subscription", sub)
        if str(details.get("id", "")).lower() != registry["id"].lower():
            raise ValueError("Registry lookup returned a different resource")
        if details.get("roleAssignmentMode") == "AbacRepositoryPermissions":
            raise ValueError("This registry uses ABAC repository permissions; AcrPush is not effective. "
                             "Use a separately reviewed repository-role policy, not this legacy ACR patch.")
        identity = one_resource(cli("identity", "list", "--subscription", sub, "--resource-group", project_name),
                                targets["project"], "Microsoft.ManagedIdentity/userAssignedIdentities",
                                rf"mi-prj{values['project_number_000']}-{location}-{environment}-[a-z0-9]{{15}}{suffix}")
        if str(identity.get("tenantId", "")).lower() != tenant:
            raise ValueError("Project managed identity belongs to a different tenant")
        workloads = [guid(identity.get("principalId"), "Project managed identity principalId")]
        secret = values.get("project_service_principal_OID_seeding_kv_name", "")
        if secret and "<optional>" not in secret.lower() and "<todo>" not in secret.lower():
            vault = text(values.get(f"{environment}_admin_bicep_kv_fw"), "Seeding Key Vault name")
            seed_sub = guid(values.get(f"{environment}_admin_bicep_input_keyvault_subscription"), "Seeding subscription")
            response = cli("keyvault", "secret", "show", "--vault-name", vault, "--name",
                           text(secret, "Project SP object-ID secret name"), "--subscription", seed_sub)
            workloads.append(guid(response.get("value", "").strip(), "Project SP object ID"))
        workloads = list(dict.fromkeys(workloads))
        # groups-v1 deliberately suppresses legacy human channels, exactly as phase 08b.
        humans = [] if persona else list(dict.fromkeys(
            guid(entry.strip(), "technical_admins_ad_object_id")
            for entry in values.get("technical_admins_ad_object_id", "").split(",")
            if entry.strip() and entry.strip().lower() != "null"))
        existing = cli("role", "assignment", "list", "--scope", targets["common"], "--subscription", sub)
        if not isinstance(existing, list):
            raise ValueError("Role discovery must return an array")
        push = {str(a.get("principalId", "")).lower() for a in existing
                if str(a.get("scope", "")).lower() == targets["common"].lower()
                and str(a.get("roleDefinitionId", "")).lower().endswith("/" + ACR_PUSH)
                and not a.get("condition")}
        registry_roles = cli("role", "assignment", "list", "--scope", registry["id"], "--subscription", sub)
        if not isinstance(registry_roles, list):
            raise ValueError("Registry role discovery must return an array")
        readers = sorted({str(a.get("principalId", "")).lower() for a in registry_roles
                          if str(a.get("scope", "")).lower() == registry["id"].lower()
                          and str(a.get("roleDefinitionId", "")).lower().endswith("/" + READER)
                          and not a.get("condition")})
        parameters = {
            "commonRGId": targets["common"], "acrName": registry["name"],
            "userObjectIds": [p for p in humans if p not in push],
            "servicePrincipleAndMIArray": [p for p in workloads if p not in push],
            "acrReaderUserObjectIds": humans, "acrReaderServicePrincipalIds": workloads,
            "existingAcrReaderPrincipalIds": readers,
            "useAdGroups": boolean(values.get("use_ad_groups", "true"), "use_ad_groups"),
        }
        result["acr"] = {"registry": registry["id"], "humans": humans, "workloads": workloads,
                         "grants": "Existing Common RG AcrPush (includes pull); registry Reader; human-only listCredentials",
                         "admin_authentication": "unchanged"}
        if args.mode == "apply":
            with tempfile.TemporaryDirectory(prefix="aif-access-") as directory:
                parameter_file = Path(directory) / "parameters.json"
                parameter_file.write_text(json.dumps({
                    "$schema": "https://schema.management.azure.com/schemas/2019-04-01/deploymentParameters.json#",
                    "contentVersion": "1.0.0.0",
                    "parameters": {k: {"value": v} for k, v in parameters.items()},
                }), encoding="utf-8")
                deployment = cli("deployment", "group", "create", "--subscription", sub,
                                 "--resource-group", common_name,
                                 "--name", f"project{values['project_number_000']}-access",
                                 "--mode", "Incremental", "--template-file", str(BICEP / "modules/commonRGRbac.bicep"),
                                 "--parameters", "@" + str(parameter_file))
                if deployment.get("properties", {}).get("provisioningState") != "Succeeded":
                    raise RuntimeError("ACR access deployment did not succeed")
                verify_registry_access(cli, sub, targets["common"], registry["id"], humans, workloads, deployment)
    else:
        result["acr"] = {"status": "skipped", "reason": "useCommonACR=false"}
    if args.mode == "apply":
        if persona:
            result["personas"] = persona[0].access.provision(
                persona[1], scope="project", execute=True, cli=None if cli is azure_cli else cli)
        result["status"] = "applied"
    return result


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--variables-json", required=True, help="Full existing variables.json; never modified")
    parser.add_argument("--environment", required=True, choices=("dev", "stage", "test", "prod"))
    parser.add_argument("--consumer-root", default=".", help="Consumer repository root for persona manifest resolution")
    parser.add_argument("--service-connection", default="", help="ADO connection assertion, supplied by the pipeline")
    parser.add_argument("--mode", choices=("plan", "apply"), default="plan")
    return parser.parse_args(argv)


def main(argv=None):
    try:
        print(json.dumps(run(parse_args(argv)), indent=2))
    except (ValueError, RuntimeError, OSError, subprocess.TimeoutExpired) as error:
        print(f"Access patch failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
