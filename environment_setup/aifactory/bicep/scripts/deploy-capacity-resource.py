#!/usr/bin/env python3
"""Run primary capacity CI steps, then at most 15 regional fallback combinations (Search, PostgreSQL, Container Apps)."""

import argparse
from dataclasses import dataclass
import ipaddress
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Mapping


@dataclass(frozen=True)
class Service:
    sku: str
    array: str
    retry: str
    state: str
    default_dev: str
    default_stage_prod: str
    default_array: str


SERVICES = {
    "ai-search": Service(
        "skuAISearch", "skuArrayAISearch", "aisearchRetryCapcityArray",
        "AIF_AISEARCH_CAPACITY_NEXT", "basic", "standard", "basic,standard,standard2",
    ),
    "postgresql": Service(
        "skuPostgreSQL", "skuArrayPostgreSQL", "postgreSQLRetryCapacityArray",
        "AIF_POSTGRESQL_CAPACITY_NEXT", "Standard_B1ms", "Standard_B1ms",
        "Standard_B1ms,Standard_B2s,Standard_B2ms",
    ),
    "container-apps": Service(
        "skuContainerApps", "skuArrayContainerApps", "containerAppsRetryCapacityArray",
        "AIF_CONTAINERAPPS_CAPACITY_NEXT", "Consumption", "Consumption", "Consumption,D4,D8",
    ),
}
SEARCH_PENDING = "primary-capacity-exhausted"
SEARCH_CONTEXT = "AIF_AISEARCH_PRIMARY_CONTEXT"


@dataclass(frozen=True)
class Placement:
    """Where a capacity service may move when its region is out of capacity (Strategy, one per service)."""
    label: str
    location: str
    public_location: str
    fallback: str
    public_fallback: str
    gate: str
    context: str
    resource_type: str
    api_version: str
    identity_output: str
    downstream: re.Pattern
    lower_skus: bool


SEARCH_DOWNSTREAM_ERROR = re.compile(
    r"Microsoft\.Network/|private[\s_-]*endpoint|shared[\s_-]*private[\s_-]*link", re.IGNORECASE,
)
PLACEMENTS = {
    "ai-search": Placement(
        "Search", "aiSearchLocation", "AI_SEARCH_LOCATION", "aiSearchFallbackLocationArray",
        "AI_SEARCH_FALLBACK_LOCATION_ARRAY_", "AIF_AISEARCH_REGION_FALLBACK_ENABLED", SEARCH_CONTEXT,
        "Microsoft.Search/searchServices", "2025-05-01", "aiSearchResourceId", SEARCH_DOWNSTREAM_ERROR, True,
    ),
    "postgresql": Placement(
        "PostgreSQL", "postgreSQLLocation", "POSTGRESQL_LOCATION", "postgreSQLFallbackLocationArray",
        "POSTGRESQL_FALLBACK_LOCATION_ARRAY_", "AIF_POSTGRESQL_REGION_FALLBACK_ENABLED", "AIF_POSTGRESQL_PRIMARY_CONTEXT",
        "Microsoft.DBforPostgreSQL/flexibleServers", "2024-08-01", "postgreSQLResourceId",
        re.compile(r"Microsoft\.Network/|private[\s_-]*endpoint", re.IGNORECASE), False,
    ),
    "container-apps": Placement(
        "Container Apps", "containerAppsLocation", "CONTAINER_APPS_LOCATION", "containerAppsFallbackLocationArray",
        "CONTAINER_APPS_FALLBACK_LOCATION_ARRAY_", "AIF_CONTAINERAPPS_REGION_FALLBACK_ENABLED",
        "AIF_CONTAINERAPPS_PRIMARY_CONTEXT", "Microsoft.App/managedEnvironments", "2025-01-01",
        "containerAppsEnvResourceId",
        # The spoke VNet, its peerings and the endpoint are networking; an app on a Failed environment is a
        # consequence. Neither is a reason to move the environment.
        re.compile(r"Microsoft\.Network/|private[\s_-]*endpoint|Microsoft\.App/containerApps|"
                   r"ManagedEnvironmentNotReady", re.IGNORECASE), False,
    ),
}
ACA_SPOKE_PREFIX = "containerAppsFallbackVnetAddressPrefix"
ACA_SPOKE_DNS = "containerAppsFallbackDnsServers"

PARAMETER_ALIASES = {
    "env": ("dev_test_prod",),
    "projectNumber": ("project_number_000",),
    "location": ("admin_location",),
    "locationSuffix": ("admin_locationSuffix",),
    "commonResourceSuffix": ("admin_commonResourceSuffix",),
    "resourceSuffix": ("admin_prjResourceSuffix",),
    "randomValue": ("deployment_random_value",),
    "aifactorySuffixRG": ("admin_aifactorySuffixRG",),
    "commonRGNamePrefix": ("admin_aifactoryPrefixRG",),
    "vnetResourceGroup_param": ("vnetResourceGroup_resolved",),
    "vnetNameFull_param": ("vnetNameFull_resolved",),
    "commonResourceName": ("vnetResourceGroupBase",),
    "aifactorySalt10char": ("aifactory_salt_random",),
    "IPwhiteList": ("project_IP_whitelist",),
    "inputKeyvault": ("admin_bicep_kv_fw",),
    "inputKeyvaultResourcegroup": ("admin_bicep_kv_fw_rg",),
    "inputKeyvaultSubscription": ("admin_bicep_input_keyvault_subscription",),
    "projectServicePrincipleOID_SeedingKeyvaultName": ("project_service_principal_OID_seeding_kv_name",),
    "technicalAdminsObjectID": ("technical_admins_ad_object_id",),
    "technicalAdminsEmail": ("technical_admins_email",),
    "useCommonACR": ("useCommonACR_override",),
    "semanticSearchTier": ("admin_semanticSearchTier", "AISEARCH_SEMANTIC_TIER"),
    "useAdGroups": ("use_ad_groups", "use_groups"),
    "subscriptionIdDevTestProd": ("dev_test_prod_sub_id",),
    "enableBingSearch": ("enableBing",),
    "enableAISearch": ("enableAISearch", "ENABLE_AI_SEARCH"),
    "enableAIFoundry": ("enableAIFoundry", "ENABLE_AI_FOUNDRY"),
    "enablePublicGenAIAccess": ("enablePublicGenAIAccess", "ENABLE_PUBLIC_GENAI_ACCESS"),
}

CAPACITY_ERROR = re.compile(
    # ManagedEnvironmentCapacityHeavyUsageError: Container Apps (aif-240, swedencentral, 2026-12-30).
    # LocationIsOfferRestricted: PostgreSQL flexible servers not accepted in the region for the subscription.
    r"\b(?:SkuNotAvailable(?:ForSubscription)?|InsufficientCapacity|CapacityUnavailable|"
    r"AllocationFailed|ZonalAllocationFailed|InsufficientResourcesAvailable|"
    r"ManagedEnvironmentCapacityHeavyUsageError|LocationIsOfferRestricted)\b|"
    r"\bcapacity\s+(?:is\s+)?not\s+available\b|\binsufficient\s+capacity\b",
    re.IGNORECASE,
)
TERMINAL_ERROR = re.compile(
    r"\b(?:AuthorizationFailed|AuthenticationFailed|InvalidAuthenticationToken|"
    r"Unauthorized|Forbidden|AccessDenied|PolicyViolation|RequestDisallowedByPolicy|InvalidTemplate|"
    r"InvalidParameterValue|ResourceNotFound|MissingSubscriptionRegistration|"
    r"QuotaExceeded|QuotaLimitExceeded|SubscriptionIsOverQuota)\b|\b(?:401|403)\b",
    re.IGNORECASE,
)
DEPLOYMENT_WRAPPERS = {
    "deploymentfailed", "resourcedeploymentfailure", "invalidtemplatedeployment",
    "badrequest", "conflict", "internalservererror", "managedenvironmentprovisioningfailed",
}


def unique_error_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Ambiguous error response.")
        result[key] = value
    return result


def invalid_error_constant(value):
    raise ValueError("Invalid JSON error response.")


def is_capacity_failure(output: str) -> bool:
    if TERMINAL_ERROR.search(output):
        return False

    def leaves(value: object) -> list[Mapping]:
        if isinstance(value, list):
            return [leaf for item in value for leaf in leaves(item)]
        if not isinstance(value, dict):
            return []
        children = [
            leaf for name in ("error", "details", "innererror", "innerError")
            for leaf in leaves(value.get(name))
        ]
        code = value.get("code")
        if children and isinstance(code, str) and code.lower() not in DEPLOYMENT_WRAPPERS and not CAPACITY_ERROR.fullmatch(code):
            return [value, *children]
        return children or ([value] if isinstance(value.get("code"), str) else [{"code": "UnclassifiedError"}])

    decoder = json.JSONDecoder(object_pairs_hook=unique_error_object, parse_constant=invalid_error_constant)
    errors = []
    consumed_until = 0
    plain = []
    for match in re.finditer(r"[\{\[]", output):
        if match.start() < consumed_until:
            continue
        plain.append(output[consumed_until:match.start()])
        try:
            value, length = decoder.raw_decode(output[match.start():])
        except ValueError:
            return False
        consumed_until = match.start() + length
        errors.extend(leaves(value))
    plain.append(output[consumed_until:])
    plain_output = "\n".join(plain)
    codes = re.findall(r'\bCode\s*[:=]\s*([A-Za-z][A-Za-z0-9]+)|\(([A-Za-z][A-Za-z0-9]+)\)',
                       plain_output, re.IGNORECASE)
    codes = [code for pair in codes for code in pair if code]
    codes.extend(line.strip() for line in plain_output.splitlines()
                 if re.fullmatch(r"[A-Za-z][A-Za-z0-9]+", line.strip()))
    if any(code.lower() not in DEPLOYMENT_WRAPPERS and not CAPACITY_ERROR.fullmatch(code) for code in codes):
        return False
    if errors:
        return all(
            bool(CAPACITY_ERROR.fullmatch(error["code"])) or (
                error["code"].lower() in DEPLOYMENT_WRAPPERS
                and bool(CAPACITY_ERROR.search(str(error.get("message", ""))))
            )
            for error in errors
        )
    return bool(CAPACITY_ERROR.search(output))


def env_value(environment: Mapping[str, str], *names: str) -> str | None:
    for name in names:
        value = environment.get(name.upper())
        if value is not None:
            if re.fullmatch(r"\$\([A-Za-z_][A-Za-z0-9_.]*\)", value):
                raise ValueError(f"Unresolved pipeline variable {name}.")
            return value
    return None


def env_location(environment: Mapping[str, str], *names: str) -> str | None:
    """The first non-empty location: the workflows always set aiSearchLocation, empty meaning the factory location."""
    for name in names:
        value = env_value(environment, name)
        if value is not None and value.strip():
            return value
    return None


def retry_enabled(value: str) -> bool:
    normalized = value.strip().lower()
    if normalized in ("true", "1", "yes"):
        return True
    if normalized in ("false", "0", "no"):
        return False
    raise ValueError("Capacity retry switch must be true or false.")


def normalize_capacity_array(configured: str) -> list[str]:
    if not isinstance(configured, str):
        raise ValueError("Capacity array must be a CSV or JSON array string.")
    try:
        parsed = json.loads(configured)
    except json.JSONDecodeError:
        if configured.lstrip().startswith(("[", "{", '"')):
            raise ValueError("Capacity array must be valid JSON containing only strings.") from None
        candidates = configured.split(",")
    else:
        if not isinstance(parsed, list) or any(not isinstance(value, str) for value in parsed):
            raise ValueError("Capacity array must be a JSON list of strings.")
        candidates = parsed
    candidates = [value.strip() for value in candidates]
    if not 1 <= len(candidates) <= 3 or any(
        not re.fullmatch(r"[A-Za-z0-9_]+", value) for value in candidates
    ):
        raise ValueError("Capacity array must contain one to three nonempty SKU names.")
    normalized = [value.lower() for value in candidates]
    if len(set(normalized)) != len(candidates):
        raise ValueError("Capacity array must not repeat a SKU.")
    return candidates


def resolve_search_array(primary: str | None = None, legacy: str | None = None) -> str:
    # Older pipeline bindings supply an empty alias when it is not configured.
    if legacy == "":
        legacy = None
    primary_values = None if primary is None else normalize_capacity_array(primary)
    legacy_values = None if legacy is None else normalize_capacity_array(legacy)
    defaults = normalize_capacity_array(SERVICES["ai-search"].default_array)
    if primary_values is None:
        chosen = defaults if legacy_values is None else legacy_values
    elif legacy_values is None:
        chosen = primary_values
    else:
        primary_normalized = [value.lower() for value in primary_values]
        legacy_normalized = [value.lower() for value in legacy_values]
        if primary_normalized == legacy_normalized or legacy_normalized == defaults:
            chosen = primary_values
        elif primary_normalized == defaults:
            chosen = legacy_values
        else:
            raise ValueError(
                "Conflicting AI Search capacity arrays: skuArrayAISearchDev/StageProd and "
                "skuAISearchDevArray/StageProdArray contain different nondefault ordered SKUs."
            )
    return ",".join(chosen)


def candidate_order(selected: str, configured: str, retry: str) -> list[str]:
    selected = selected.strip()
    if not re.fullmatch(r"[A-Za-z0-9_]+", selected):
        raise ValueError("Selected capacity SKU must be a nonempty SKU name.")
    if not retry_enabled(retry):
        return [selected]
    candidates = normalize_capacity_array(configured)
    normalized = [value.lower() for value in candidates]
    if selected.lower() not in normalized:
        raise ValueError(f"Selected SKU {selected} is not in its capacity array.")
    return [selected] + [
        value for value in candidates if value.lower() != selected.lower()
    ]


def normalize_location(value: str, label: str = "Search") -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9 ]{1,49}", value.strip()):
        raise ValueError(f"{label} location must be an Azure region name, without macros or punctuation.")
    return value.strip().replace(" ", "").lower()


def normalize_search_location(value: str) -> str:
    return normalize_location(value, "Search")


def normalize_regions(configured: object, label: str = "Search") -> list[str]:
    if isinstance(configured, str):
        if not configured.strip():
            return []
        try:
            configured = json.loads(configured)
        except json.JSONDecodeError:
            if configured.lstrip().startswith(("[", "{", '"')):
                raise ValueError(f"{label} fallback locations must be valid JSON or CSV.") from None
            configured = configured.split(",")
    if not isinstance(configured, list) or len(configured) > 5:
        raise ValueError(f"{label} fallback locations must be a list of at most five region names.")
    regions = [normalize_location(value, label) for value in configured]
    if len(set(regions)) != len(regions):
        raise ValueError(f"{label} fallback locations must not repeat a region.")
    return regions


def normalize_search_regions(configured: object) -> list[str]:
    return normalize_regions(configured, "Search")


def regions_from_environment(environment: Mapping, placement: Placement) -> list[str]:
    target = env_value(environment, "dev_test_prod", "env")
    if target not in ("dev", "test", "prod"):
        raise ValueError("Deployment environment must be dev, test, or prod.")
    return normalize_regions(env_value(
        environment, placement.fallback + ("Dev" if target == "dev" else "StageProd"),
        placement.public_fallback + ("DEV" if target == "dev" else "STAGEPROD"),
    ) or "", placement.label)


def search_regions_from_environment(environment: Mapping) -> list[str]:
    return regions_from_environment(environment, PLACEMENTS["ai-search"])


def region_candidate_order(primary: str, regions: object, selected: str, configured: str, retry: str,
                           placement: Placement = PLACEMENTS["ai-search"]) -> list[tuple[str, str]]:
    primary = normalize_location(primary, placement.label)
    locations = [region for region in normalize_regions(regions, placement.label) if region != primary]
    skus = candidate_order(selected, configured, retry)
    return [(location, sku.lower() if placement.lower_skus else sku) for location in locations for sku in skus]


def search_candidate_order(primary: str, regions: object, selected: str,
                           configured: str, retry: str) -> list[tuple[str, str]]:
    return region_candidate_order(primary, regions, selected, configured, retry, PLACEMENTS["ai-search"])


def is_search_capacity_failure(output: str, resource_id: str,
                               placement: Placement = PLACEMENTS["ai-search"]) -> bool:
    # A deployment also owns private networking. Never relocate a service for
    # an allocation failure on a downstream endpoint/shared link/other resource.
    if placement.downstream.search(output):
        return False
    own_type = placement.resource_type.lower() + "/"
    for target in re.findall(r'"target"\s*:\s*"([^"]+)"', output, re.IGNORECASE):
        target = target.lower()
        if "/providers/" in target or target.startswith("microsoft."):
            target_type = target.rsplit("/providers/", 1)[-1]
            expected_type = resource_id.lower().rsplit("/providers/", 1)[-1]
            search_target = (target in (resource_id.lower(), expected_type)) if resource_id else (
                target_type.startswith(own_type) and len(target_type.split("/")) == 3
            )
            deployment_target = target_type.startswith("microsoft.resources/deployments/")
            if deployment_target and resource_id:
                subscription_scope = resource_id.lower().split("/resourcegroups/", 1)[0]
                deployment_target = (
                    target.startswith(resource_id.lower().rsplit("/providers/", 1)[0]
                                      + "/providers/microsoft.resources/deployments/")
                    or bool(re.fullmatch(re.escape(subscription_scope)
                                         + r"/providers/microsoft\.resources/deployments/[a-z0-9_.()-]{1,64}", target))
                )
            if not deployment_target and not search_target:
                return False
    return is_capacity_failure(output)


def search_capacity_failure_with_readback(az: str, output: str, resource_id: str,
                                         placement: Placement = PLACEMENTS["ai-search"]) -> bool:
    if (not re.search(r"\bResourceDeploymentFailure\b", output, re.IGNORECASE)
            and is_search_capacity_failure(output, resource_id, placement)):
        return True
    if TERMINAL_ERROR.search(output) or placement.downstream.search(output):
        return False
    scope = re.fullmatch(
        r"/subscriptions/([^/]+)/resourceGroups/([^/]+)/providers/" + re.escape(placement.resource_type) + r"/[^/]+",
        resource_id, re.IGNORECASE,
    )
    if scope is None:
        return False
    deployment_prefix = resource_id[:resource_id.lower().rindex("/providers/")]
    deployment_pattern = re.compile(
        re.escape(deployment_prefix) + r"/providers/Microsoft.Resources/deployments/((?!\.{1,2}$)[A-Za-z0-9_.()-]{1,64})",
        re.IGNORECASE,
    )
    subscription_deployment_pattern = re.compile(
        re.escape(f"/subscriptions/{scope[1]}")
        + r"/providers/Microsoft.Resources/deployments/((?!\.{1,2}$)[A-Za-z0-9_.()-]{1,64})",
        re.IGNORECASE,
    )
    visited = set()

    def parse(text):
        return json.loads(re.sub(r"^ERROR:\s*", "", text.strip()),
                          object_pairs_hook=unique_error_object, parse_constant=invalid_error_constant)

    def pending_nodes(node):
        if isinstance(node, list):
            if not node:
                raise ValueError("Empty deployment error.")
            return [item for child in node for item in pending_nodes(child)]
        if not isinstance(node, dict) or not node:
            raise ValueError("Malformed deployment error.")
        code = node.get("code")
        if code is not None and (not isinstance(code, str) or (
                code.lower() not in DEPLOYMENT_WRAPPERS and not CAPACITY_ERROR.fullmatch(code))):
            raise ValueError("Noncapacity deployment error.")
        target = node.get("target")
        if target is not None:
            if not isinstance(target, str) or (
                    target.lower() not in (resource_id.lower(), resource_id.lower().rsplit("/providers/", 1)[-1])
                    and not deployment_pattern.fullmatch(target)
                    and not subscription_deployment_pattern.fullmatch(target)):
                raise ValueError("Deployment error target is outside the exact Search resource group.")
        children = []
        for key in ("error", "details", "innererror", "innerError"):
            if key in node:
                child = node[key]
                # Azure CLI serializes absent optional error children as null.
                if child is None:
                    continue
                if not isinstance(child, (dict, list)):
                    raise ValueError("Malformed nested deployment error.")
                if child:
                    children.extend(pending_nodes(child))
        if any(key in node and node[key] for key in ("error", "details", "innererror", "innerError")):
            return children
        if isinstance(code, str) and code.lower() == "resourcedeploymentfailure":
            # The last wrapper names a nested deployment, or the Search service itself: both are read back.
            if isinstance(target, str) and (deployment_pattern.fullmatch(target) or target.lower() == resource_id.lower()):
                return [node]
            raise ValueError("Deployment wrapper has no exact Search-RG target.")
        if code is None or not is_search_capacity_failure(json.dumps(node), resource_id, placement):
            raise ValueError("Unresolved deployment error.")
        return []

    try:
        document = parse(output)
        for depth in range(6):
            nodes = pending_nodes(document)
            if not nodes:
                return is_search_capacity_failure(json.dumps(document), resource_id, placement)
            if depth == 5:
                return False
            for node in nodes:
                target = node["target"]
                if target.lower() in visited or len(visited) >= 10:
                    return False
                visited.add(target.lower())
                if target.lower() == resource_id.lower():
                    # Azure can fail the Search service with no reason in the deployment error ("terminal
                    # provisioning state 'Failed'"); the reason is then only on the service (aif-223, 2026-12-07:
                    # "... insufficient capacity in region."). Only a Failed service with a capacity reason counts.
                    service = read_resource(az, resource_id, placement)
                    properties = service["properties"] if service else {}
                    reason = properties.get("statusDetails")
                    if (str(properties.get("provisioningState", "")).lower() != "failed" or not isinstance(reason, str)
                            or not CAPACITY_ERROR.search(reason) or TERMINAL_ERROR.search(reason)
                            or placement.downstream.search(reason)):
                        return False
                    node["details"] = [{"code": "InsufficientCapacity", "target": resource_id, "message": reason}]
                    continue
                name = deployment_pattern.fullmatch(target)[1]
                result = subprocess.run(
                    [az, "deployment", "group", "show", "--subscription", scope[1],
                     "--resource-group", scope[2], "--name", name,
                     "--query", "properties.error", "--output", "json", "--only-show-errors"],
                    capture_output=True, text=True, check=False,
                )
                if (result.returncode or result.stderr.strip() or TERMINAL_ERROR.search(result.stdout)
                        or placement.downstream.search(result.stdout)):
                    return False
                error = parse(result.stdout)
                pending_nodes(error)
                node["details"] = [error]
        return False
    except (OSError, ValueError, KeyError):
        return False


def execute_deployment(args: argparse.Namespace, az: str, parameters: dict,
                       *, identity_only: bool = False) -> subprocess.CompletedProcess:
    # Keep generated parameters inside the caller's worktree, not an OS temp
    # directory, and remove them even on errors. Never log parameter values.
    with tempfile.TemporaryDirectory(prefix=".aif-capacity-", dir=Path.cwd()) as directory:
        parameter_path = Path(directory) / "parameters.json"
        parameter_path.write_text(json.dumps(parameters), encoding="utf-8")
        return subprocess.run(
            [az, "deployment", "sub", "create",
             "--name", args.deployment_name[:55] + "-identity" if identity_only else args.deployment_name,
             "--subscription", args.subscription, "--location", args.location,
             "--template-file", args.template_file, "--parameters", "@" + str(parameter_path),
             "--only-show-errors"],
            capture_output=True, text=True, check=False,
        )


def resource_identity(args: argparse.Namespace, az: str, parameters: dict,
                      placement: Placement = PLACEMENTS["ai-search"]) -> tuple[str, dict]:
    """The named resource's ID (and the other outputs) from a deployment that creates nothing."""
    identity = {**parameters, "parameters": {**parameters["parameters"],
                                           "capacityIdentityOnly": {"value": True}}}
    result = execute_deployment(args, az, identity, identity_only=True)
    if result.returncode:
        raise ValueError(f"{placement.label} identity resolution failed; no capacity deployment attempted. "
                         + result.stderr)
    outputs = json.loads(result.stdout)["properties"]["outputs"]
    resource_id = outputs[placement.identity_output]["value"]
    if not isinstance(resource_id, str) or not re.fullmatch(
            r"/subscriptions/[^/]+/resourceGroups/[^/]+/providers/" + re.escape(placement.resource_type) + r"/[^/]+",
            resource_id, re.IGNORECASE):
        raise ValueError(f"{placement.label} identity resolution returned an invalid resource ID.")
    return resource_id, {name: value.get("value") for name, value in outputs.items() if isinstance(value, dict)}


def search_identity(args: argparse.Namespace, az: str, parameters: dict) -> str:
    return resource_identity(args, az, parameters, PLACEMENTS["ai-search"])[0]


def resource_not_found(message: str) -> bool:
    text = message.strip()

    body = re.sub(r"^ERROR:\s*", "", text)
    # az rest wraps the ARM error body in the HTTP reason: ERROR: Not Found({"error": {...}}).
    wrapped = re.fullmatch(r"[A-Z][A-Za-z ]{1,40}\((\{.*\})\)", body, flags=re.DOTALL)
    if wrapped:
        body = wrapped[1]
    try:
        payload = json.loads(body, object_pairs_hook=unique_error_object,
                             parse_constant=invalid_error_constant)
    except json.JSONDecodeError:
        # Never recover a code fragment from a truncated or mixed JSON response.
        if re.search(r"[\{\}\[\]]", text):
            return False
        if not re.fullmatch(
            r"(?:ERROR:\s*)?(?:\(ResourceNotFound\)[^\r\n]*|Code:\s*ResourceNotFound)"
            r"(?:\r?\n(?:Code:\s*ResourceNotFound|Message:[^\r\n]*|"
            r"HTTP(?:/\d(?:\.\d)?)?\s+\d{3}[^\r\n]*|"
            r"Status(?: Code|_code)?\s*[:=]\s*\d{3}[^\r\n]*))*",
            text,
        ):
            return False
        codes = [code for match in re.findall(
            r"\(([A-Za-z][A-Za-z0-9]+)\)|\bCode:\s*([A-Za-z][A-Za-z0-9]+)", text
        ) for code in match if code]
        statuses = re.findall(r"\b(?:HTTP(?:/\d(?:\.\d)?)?\s+|[Ss]tatus(?:\s+[Cc]ode|_code)?\s*[:=]\s*)(\d{3})\b", text)
    except ValueError:
        return False
    else:
        if not isinstance(payload, dict):
            return False
        error = payload.get("error", payload)
        if not isinstance(error, dict) or error.get("code") != "ResourceNotFound":
            return False
        if "message" in error and not isinstance(error["message"], str):
            return False
        if "details" in error and (not isinstance(error["details"], list) or any(
                not isinstance(detail, dict) or detail.get("code") != "ResourceNotFound"
                for detail in error["details"])):
            return False
        codes, statuses = [], []

        def visit(node):
            if isinstance(node, dict):
                if node.get("code") is not None:
                    codes.append(str(node["code"]))
                for key, value in node.items():
                    if key in {"status", "statusCode", "status_code", "httpStatusCode"}:
                        statuses.append(str(value))
                    elif isinstance(value, (dict, list)):
                        visit(value)
            elif isinstance(node, list):
                for child in node:
                    visit(child)

        visit(payload)
    return bool(codes) and set(codes) == {"ResourceNotFound"} and (not statuses or set(statuses) == {"404"})


def read_search(az: str, resource_id: str) -> dict | None:
    return read_resource(az, resource_id, PLACEMENTS["ai-search"])


def read_resource(az: str, resource_id: str, placement: Placement = PLACEMENTS["ai-search"]) -> dict | None:
    result = subprocess.run(
        [az, "rest", "--method", "get", "--url",
         f"https://management.azure.com{resource_id}?api-version={placement.api_version}", "--only-show-errors"],
        capture_output=True, text=True, check=False,
    )
    if result.returncode:
        error = result.stdout + "\n" + result.stderr
        # Only an explicit resource-not-found response proves absence. Denials,
        # timeouts, missing subscriptions and malformed responses are terminal.
        non_absence_error = re.sub("ResourceNotFound", "", error, flags=re.IGNORECASE)
        if resource_not_found(error) and not TERMINAL_ERROR.search(non_absence_error):
            return None
        raise ValueError(f"Cannot read the named {placement.label} service; refusing regional fallback. " + error)
    service = json.loads(result.stdout)
    if not isinstance(service, dict) or not isinstance(service.get("properties"), dict):
        raise ValueError(f"{placement.label} resource read returned an invalid service response.")
    normalize_location(service.get("location"), placement.label)
    actual_id = service.get("id", resource_id)
    if not isinstance(actual_id, str) or actual_id.lower() != resource_id.lower():
        raise ValueError(f"{placement.label} resource read returned a different resource identity.")
    return service


def replace_failed_environment(az: str, resource_id: str, current: dict | None, placement: Placement) -> dict | None:
    """Replace a Failed Container Apps environment that holds no app; return what is left (None when deleted).

    Azure never reprovisions a Failed environment: a rerun reports success for it and every app creation then fails
    with ManagedEnvironmentNotReadyForAppCreation (aif-240, 2026-12-30). An environment that holds an app, or any other
    service, is never deleted here.
    """
    if placement is not PLACEMENTS["container-apps"] or not current:
        return current
    if str(current["properties"].get("provisioningState", "")).lower() != "failed":
        return current
    group = resource_id[:resource_id.lower().index("/providers/")]
    listing = subprocess.run(
        [az, "rest", "--method", "get", "--url",
         f"https://management.azure.com{group}/providers/Microsoft.App/containerApps?api-version={placement.api_version}",
         "--only-show-errors"],
        capture_output=True, text=True, check=False,
    )
    if listing.returncode:
        raise ValueError("Cannot list the container apps of the Failed environment; it is left untouched. "
                         + listing.stderr)
    apps = [app for app in json.loads(listing.stdout).get("value", [])
            if resource_id.lower() in (str((app.get("properties") or {}).get(name, "")).lower()
                                       for name in ("managedEnvironmentId", "environmentId"))]
    if apps:
        raise ValueError("The Failed Container Apps environment holds container apps "
                         f"({', '.join(sorted(app.get('name', '?') for app in apps))}); it is never deleted here. "
                         "Inspect it, then rerun.")
    print(f"Container Apps environment {resource_id.rsplit('/', 1)[-1]} is Failed and holds no app; "
          "deleting it before the next attempt.", flush=True)
    deletion = subprocess.run(
        [az, "rest", "--method", "delete", "--url",
         f"https://management.azure.com{resource_id}?api-version={placement.api_version}", "--only-show-errors"],
        capture_output=True, text=True, check=False,
    )
    if deletion.returncode:
        raise ValueError("Deleting the Failed Container Apps environment failed. " + deletion.stderr)
    for _ in range(900):
        current = read_resource(az, resource_id, placement)
        if current is None:
            return None
        time.sleep(2)
    raise ValueError("The Failed Container Apps environment is still being deleted after 30 minutes.")


def container_apps_spoke(az: str, environment: Mapping, outputs: Mapping, location: str,
                         project_location: str) -> dict:
    """Inputs for a private environment outside the factory VNet's region: a regional spoke VNet with a delegated
    subnet (an environment's subnet must be in its own region), peered with the factory VNet and using its DNS."""
    if location == project_location or retry_enabled(
            env_value(environment, "enablePublicAccessWithPerimeter", "ENABLE_PUBLIC_ACCESS_WITH_PERIMETER") or "false"):
        return {}
    prefix = (env_value(environment, ACA_SPOKE_PREFIX, "CONTAINER_APPS_FALLBACK_VNET_ADDRESS_PREFIX") or "").strip()
    if not prefix:
        raise ValueError(f"A private Container Apps environment in {location} needs {ACA_SPOKE_PREFIX}: a free IPv4 "
                         "range (/27 or larger) for its regional spoke VNet.")
    try:
        network = ipaddress.ip_network(prefix, strict=True)
    except ValueError:
        raise ValueError(f"{ACA_SPOKE_PREFIX} must be a CIDR range such as 10.254.0.0/24.") from None
    if network.version != 4 or network.prefixlen > 27:
        raise ValueError(f"{ACA_SPOKE_PREFIX} must be an IPv4 range of /27 or larger (a workload profiles "
                         "environment needs a /27 subnet).")
    vnet_id = outputs.get("containerAppsVnetResourceId")
    if not isinstance(vnet_id, str) or not re.fullmatch(
            r"/subscriptions/[^/]+/resourceGroups/[^/]+/providers/Microsoft.Network/virtualNetworks/[^/]+",
            vnet_id, re.IGNORECASE):
        raise ValueError("Container Apps identity resolution returned no factory VNet ID.")
    shown = subprocess.run([az, "network", "vnet", "show", "--ids", vnet_id, "--output", "json", "--only-show-errors"],
                           capture_output=True, text=True, check=False)
    if shown.returncode:
        raise ValueError("Cannot read the factory VNet for the regional spoke. " + shown.stderr)
    vnet = json.loads(shown.stdout)
    spaces = [ipaddress.ip_network(space) for space in (vnet.get("addressSpace") or {}).get("addressPrefixes", [])]
    overlapping = [str(space) for space in spaces if network.overlaps(space)]
    if overlapping:
        raise ValueError(f"{ACA_SPOKE_PREFIX} {prefix} overlaps the factory VNet ({', '.join(overlapping)}); "
                         "peered VNets need distinct ranges.")
    dns = (vnet.get("dhcpOptions") or {}).get("dnsServers") or []
    if not dns:
        raise ValueError("The factory VNet uses Azure-provided DNS, so a regional spoke VNet cannot resolve the "
                         "factory's private endpoints. Use a DNS resolver in the factory VNet, or keep Container Apps "
                         "in the project region.")
    outside = [server for server in dns if not any(ipaddress.ip_address(server) in space for space in spaces)]
    if outside:
        raise ValueError(f"DNS servers {', '.join(outside)} are outside the factory VNet; the regional spoke peers with "
                         "the factory VNet only and cannot reach them.")
    return {ACA_SPOKE_PREFIX: prefix, ACA_SPOKE_DNS: json.dumps(dns)}


def region_fallback_refusal(service: str, environment: Mapping) -> str | None:
    """Why a configured fallback list must not be used, or None."""
    if service == "postgresql" and retry_enabled(env_value(environment, "cmk", "CMK") or "false"):
        return ("PostgreSQL with a customer-managed key stays in the project region: its Key Vault key must be in the "
                "server's region.")
    if service == "container-apps" and not retry_enabled(
            env_value(environment, "enablePublicAccessWithPerimeter", "ENABLE_PUBLIC_ACCESS_WITH_PERIMETER") or "false") \
            and not (env_value(environment, ACA_SPOKE_PREFIX, "CONTAINER_APPS_FALLBACK_VNET_ADDRESS_PREFIX") or "").strip():
        return (f"A private Container Apps environment needs {ACA_SPOKE_PREFIX} (a free /27 or larger range) to move "
                "to a fallback region.")
    return None


def run_regions(args: argparse.Namespace, az: str, template: dict, dynamic: dict,
                environment: Mapping, overrides: dict, regions: list[str],
                selected: str, configured: str, retry: str, suffix: str) -> int:
    service, placement = SERVICES[args.service], PLACEMENTS[args.service]
    primary = env_value(environment, placement.location, placement.public_location) or args.location
    candidates = region_candidate_order(primary, regions, selected, configured, retry, placement)
    refusal = region_fallback_refusal(args.service, environment)
    if refusal:
        raise ValueError(refusal)
    initial_parameters = deployment_parameters(template, dynamic, environment, overrides)
    resource_id, outputs = resource_identity(args, az, initial_parameters, placement)
    context = region_context(args, environment, resource_id, primary, selected, configured, retry, regions, placement)
    if json.loads(env_value(environment, placement.context) or "null") != {**context, "bound": None}:
        raise ValueError(f"{placement.label} regional fallback context changed or was not armed by this primary identity.")
    project_location = normalize_location(args.location, placement.label)
    networks = {}
    if args.service == "container-apps":
        for location in dict.fromkeys(location for location, _ in candidates):
            networks[location] = container_apps_spoke(az, environment, outputs, location, project_location)
    publish(args.provider, service.state, "failed")
    if replace_failed_environment(az, resource_id, read_resource(az, resource_id, placement), placement):
        raise ValueError(f"{placement.label} name is now bound; refusing regional fallback. Never delete an existing service.")
    for index, (location, sku) in enumerate(candidates):
        print("Previous capacity attempt failed; waiting 240 seconds before retry.", flush=True)
        time.sleep(240)
        if replace_failed_environment(az, resource_id, read_resource(az, resource_id, placement), placement):
            raise ValueError(f"{placement.label} name is now bound after retry delay; refusing regional fallback. "
                             "Never delete it.")
        print(f"{args.service}: attempt {index + 1}/{len(candidates)}, region {location}, SKU {sku}.", flush=True)
        attempt_overrides = {**overrides, placement.location: location, service.sku + suffix: sku,
                             **networks.get(location, {})}
        if args.service == "postgresql":
            attempt_overrides["skuTierPostgreSQL" + suffix] = postgresql_tier(sku)
        parameters = deployment_parameters(template, dynamic, environment, attempt_overrides)
        deployment = execute_deployment(args, az, parameters)
        if deployment.stdout:
            print(deployment.stdout, end="", flush=True)
        if deployment.stderr:
            print(deployment.stderr, file=sys.stderr, end="", flush=True)
        if deployment.returncode == 0:
            publish(args.provider, service.state, "0")
            publish(args.provider, service.sku + suffix, sku)
            publish(args.provider, placement.location, location)
            if args.service == "postgresql":
                publish(args.provider, "skuTierPostgreSQL" + suffix, attempt_overrides["skuTierPostgreSQL" + suffix])
            return 0
        publish(args.provider, service.state, "failed")
        if not search_capacity_failure_with_readback(az, deployment.stdout + "\n" + deployment.stderr, resource_id,
                                                     placement):
            return deployment.returncode
        bound = read_resource(az, resource_id, placement)
        if bound and not (args.service == "container-apps"
                          and str(bound["properties"].get("provisioningState", "")).lower() == "failed"):
            actual = normalize_location(bound["location"], placement.label)
            print(f"{placement.label} name is bound to {actual}; inspect the failed deployment and rerun in its actual "
                  "region; never delete an existing service to enable fallback.", file=sys.stderr)
            return deployment.returncode
        if index + 1 == len(candidates):
            print(f"{placement.label} capacity candidates exhausted; no downstream deployment is allowed.",
                  file=sys.stderr)
            return deployment.returncode
    raise ValueError(f"No {placement.label} capacity candidates were configured.")


def run_search_regions(args: argparse.Namespace, az: str, template: dict, dynamic: dict,
                       environment: Mapping, overrides: dict, regions: list[str],
                       selected: str, configured: str, retry: str, suffix: str) -> int:
    return run_regions(args, az, template, dynamic, environment, overrides, regions, selected, configured, retry,
                       suffix)


def region_context(args, environment, resource_id, primary, selected, configured, retry, regions,
                   placement: Placement = PLACEMENTS["ai-search"]):
    return {
        "resourceId": resource_id.lower(), "primary": normalize_location(primary, placement.label),
        "subscription": args.subscription.lower(), "deployment": args.deployment_name,
        "environment": env_value(environment, "dev_test_prod", "env"),
        "run": [env_value(environment, name) or "" for name in
                ("BUILD_BUILDID", "SYSTEM_JOBID", "GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT", "GITHUB_JOB")],
        "skus": [sku.lower() for sku in candidate_order(selected, configured, retry)],
        "regions": [region for region in regions if region != normalize_location(primary, placement.label)],
    }


def search_context(args, environment, resource_id, primary, selected, configured, retry, regions):
    return region_context(args, environment, resource_id, primary, selected, configured, retry, regions)


def postgresql_tier(sku: str) -> str:
    if re.fullmatch(r"Standard_B[0-9]+[A-Za-z0-9_]*", sku, re.IGNORECASE):
        return "Burstable"
    if re.fullmatch(r"Standard_D[0-9]+[A-Za-z0-9_]*", sku, re.IGNORECASE):
        return "GeneralPurpose"
    if re.fullmatch(r"Standard_E[0-9]+[A-Za-z0-9_]*", sku, re.IGNORECASE):
        return "MemoryOptimized"
    raise ValueError(f"Cannot determine PostgreSQL tier for SKU {sku}.")


def parameter_value(name: str, value: str, declaration: Mapping) -> object:
    kind = declaration["type"].lower()
    if kind == "bool":
        if value.lower() not in ("true", "false"):
            raise ValueError(f"Parameter {name} must be true or false.")
        return value.lower() == "true"
    if kind == "int":
        return int(value)
    if kind in ("object", "array"):
        parsed = json.loads(value)
        if not isinstance(parsed, dict if kind == "object" else list):
            raise ValueError(f"Parameter {name} must be a JSON {kind}.")
        return parsed
    if kind in ("string", "securestring"):
        return value
    raise ValueError(f"Unsupported parameter type {kind} for {name}.")


def deployment_parameters(
    template: Mapping, dynamic: Mapping, environment: Mapping[str, str],
    overrides: Mapping[str, str],
) -> dict:
    declarations = template["parameters"]
    values = {
        key: value for key, value in dynamic["parameters"].items() if key in declarations
    }
    for name, declaration in declarations.items():
        value = env_value(environment, *PARAMETER_ALIASES.get(name, ()), name)
        if value is not None:
            values[name] = {"value": parameter_value(name, value, declaration)}
        if name in overrides:
            values[name] = {"value": parameter_value(name, overrides[name], declaration)}
        if name not in values and "defaultValue" not in declaration:
            raise ValueError(f"Required deployment parameter {name} is missing.")
    return {
        "$schema": "https://schema.management.azure.com/schemas/2019-04-01/deploymentParameters.json#",
        "contentVersion": "1.0.0.0",
        "parameters": values,
    }


def publish(provider: str, name: str, value: str) -> None:
    if "\n" in value or "\r" in value:
        raise ValueError(f"CI state {name} must be a single line.")
    if provider == "ado":
        escaped = value.replace("%", "%AZP25").replace(";", "%3B").replace("]", "%5D")
        print(f"##vso[task.setvariable variable={name}]{escaped}", flush=True)
    else:
        with Path(os.environ["GITHUB_ENV"]).open("a", encoding="utf-8", newline="\n") as output:
            output.write(f"{name}={value}\n")


def run_attempt(args: argparse.Namespace) -> int:
    service = SERVICES[args.service]
    placement = PLACEMENTS[args.service]
    environment = {name.upper(): value for name, value in os.environ.items()}
    if args.service == "ai-search":
        enabled = env_value(environment, "enableAISearch", "ENABLE_AI_SEARCH")
        private_foundry = (
            retry_enabled(env_value(environment, "enableAIFoundry", "ENABLE_AI_FOUNDRY") or "false")
            and not retry_enabled(env_value(environment, "enablePublicGenAIAccess", "ENABLE_PUBLIC_GENAI_ACCESS") or "false")
        )
        if enabled is not None and not retry_enabled(enabled) and not private_foundry:
            print("ai-search is disabled; no capacity deployment is needed.", flush=True)
            return 0
    target_env = env_value(environment, "dev_test_prod", "env")
    if target_env not in ("dev", "test", "prod"):
        raise ValueError("Deployment environment must be dev, test, or prod.")
    suffix = "Dev" if target_env == "dev" else "StageProd"
    selected = env_value(environment, service.sku + suffix)
    if selected is None:
        selected = service.default_dev if target_env == "dev" else service.default_stage_prod
    retry = env_value(environment, service.retry)
    retry = "true" if retry is None else retry
    configured = None
    if args.service == "ai-search":
        if retry_enabled(retry):
            public_suffix = "DEV" if target_env == "dev" else "STAGE_PROD"
            configured = resolve_search_array(
                env_value(environment, service.array + suffix,
                          "SKU_ARRAY_AISEARCH_" + public_suffix.replace("_", "")),
                env_value(environment, service.sku + suffix + "Array",
                          "SKU_AI_SEARCH_" + public_suffix + "_ARRAY"),
            )
    else:
        configured = env_value(environment, service.array + suffix)
    candidates = candidate_order(
        selected, service.default_array if configured is None else configured,
        retry,
    )
    regional = getattr(args, "search_region_fallback", False)
    regions = regions_from_environment(environment, placement)
    primary = normalize_location(env_location(environment, placement.location, placement.public_location)
                                 or args.location, placement.label)
    regions = [region for region in regions if region != primary]
    if regions and args.service != "ai-search" and region_fallback_refusal(args.service, environment):
        regions = []
    if regional and (args.attempt != 1 or not regions or env_value(environment, service.state) != SEARCH_PENDING):
        raise ValueError(f"{placement.label} regional fallback is not armed by primary capacity exhaustion and a "
                         "nonempty fallback list.")
    if args.attempt > len(candidates):
        raise ValueError("Attempt exceeds the configured capacity candidates.")
    if args.attempt > 1 and env_value(environment, service.state) != str(args.attempt):
        raise ValueError("Capacity attempt is not armed by a previous capacity failure.")
    candidate = candidates[args.attempt - 1]
    if placement.lower_skus:
        candidate = candidate.lower()
    if args.service == "container-apps" and candidate not in ("Consumption", "D4", "D8"):
        raise ValueError("Container Apps SKU must be Consumption, D4, or D8.")
    overrides = {
        "env": target_env, "location": args.location, service.sku + suffix: candidate,
        "subscriptionIdDevTestProd": args.subscription, "capacityIdentityOnly": "false",
    }
    if args.service == "postgresql":
        tier_name = "skuTierPostgreSQL" + suffix
        tier = postgresql_tier(candidate)
        configured_tier = env_value(environment, tier_name)
        if args.attempt == 1 and configured_tier is not None and configured_tier != tier:
            raise ValueError(f"Selected PostgreSQL SKU {candidate} requires tier {tier}.")
        overrides[tier_name] = tier
    if args.provider == "github" and not os.environ.get("GITHUB_ENV"):
        raise ValueError("GITHUB_ENV is required for GitHub capacity attempt state.")
    az = shutil.which("az")
    if az is None:
        raise ValueError("Azure CLI is required for a capacity deployment.")

    build = subprocess.run(
        [az, "bicep", "build", "--file", args.template_file, "--stdout"],
        capture_output=True, text=True, check=False,
    )
    if build.stderr:
        print(build.stderr, file=sys.stderr, end="", flush=True)
    if build.returncode:
        return build.returncode
    template = json.loads(build.stdout)
    dynamic = json.loads(Path(args.parameters_file).read_text(encoding="utf-8-sig"))
    if regional:
        return run_regions(args, az, template, dynamic, environment, overrides, regions,
                           selected, service.default_array if configured is None else configured,
                           retry, suffix)
    parameters = deployment_parameters(template, dynamic, environment, overrides)
    resource_id, outputs = resource_identity(args, az, parameters, placement)
    existing = replace_failed_environment(az, resource_id, read_resource(az, resource_id, placement), placement)
    context = region_context(args, environment, resource_id, primary, selected,
                             service.default_array if configured is None else configured, retry, regions, placement)
    bound_location = None
    previous = json.loads(env_value(environment, placement.context) or "null") if args.attempt > 1 else None
    if previous is not None:
        if not isinstance(previous, dict) or {key: value for key, value in previous.items() if key != "bound"} != context:
            raise ValueError(f"{placement.label} primary retry context changed; refusing a different identity or "
                             "configuration.")
        bound_location = previous.get("bound")
    elif regions and args.attempt > 1:
        raise ValueError(f"{placement.label} primary retry context is not armed.")
    actual = normalize_location(existing["location"], placement.label) if existing else None
    if bound_location and actual != bound_location:
        raise ValueError(f"Previously bound {placement.label} name disappeared or changed region; never recreate or "
                         "relocate it.")
    bound_location = actual or bound_location
    overrides[placement.location] = bound_location or primary
    if args.service == "container-apps":
        overrides.update(container_apps_spoke(az, environment, outputs, overrides[placement.location],
                                              normalize_location(args.location, placement.label)))
    parameters = deployment_parameters(template, dynamic, environment, overrides)
    if args.attempt > 1:
        print("Previous capacity attempt failed; waiting 240 seconds before retry.", flush=True)
        time.sleep(240)
        current = replace_failed_environment(az, resource_id, read_resource(az, resource_id, placement), placement)
        actual = normalize_location(current["location"], placement.label) if current else None
        if actual != bound_location:
            raise ValueError(f"{placement.label} name binding changed after retry delay; refusing recreation or "
                             "relocation.")
    print(f"{args.service}: attempt {args.attempt}/{len(candidates)}, SKU {candidate}.", flush=True)
    deployment = execute_deployment(args, az, parameters)
    if deployment.stdout:
        print(deployment.stdout, end="", flush=True)
    if deployment.stderr:
        print(deployment.stderr, file=sys.stderr, end="", flush=True)
    if deployment.returncode == 0:
        publish(args.provider, service.state, "0")
        publish(args.provider, service.sku + suffix, candidate)
        publish(args.provider, placement.location, overrides[placement.location])
        if args.service == "postgresql":
            publish(args.provider, "skuTierPostgreSQL" + suffix, overrides["skuTierPostgreSQL" + suffix])
        return 0
    output = deployment.stdout + "\n" + deployment.stderr
    capacity_failure = search_capacity_failure_with_readback(az, output, resource_id, placement)
    if capacity_failure:
        current = read_resource(az, resource_id, placement)
        actual = normalize_location(current["location"], placement.label) if current else None
        state = str(current["properties"].get("provisioningState", "")).lower() if current else ""
        if args.service == "container-apps" and state == "failed" and not bound_location:
            # Replaced before the next attempt (replace_failed_environment); it never binds the name.
            current, actual = None, None
        if bound_location and actual != bound_location:
            publish(args.provider, service.state, "failed")
            print(f"{placement.label} name binding changed; never recreate or relocate an existing service.",
                  file=sys.stderr)
            return deployment.returncode
        if current and not bound_location:
            if (actual != overrides[placement.location] or state not in ("failed", "canceled")
                    or args.attempt == len(candidates)):
                publish(args.provider, service.state, "failed")
                print(f"{placement.label} name is now bound; inspect the partial deployment and never delete it for "
                      "fallback.", file=sys.stderr)
                return deployment.returncode
            bound_location = actual
    if capacity_failure and args.attempt < len(candidates):
        print(f"Capacity unavailable for {candidate}; next configured SKU will be attempted.", flush=True)
        if regions or bound_location:
            publish(args.provider, placement.context, json.dumps({**context, "bound": bound_location}, separators=(",", ":")))
        publish(args.provider, service.state, str(args.attempt + 1))
        return 0
    if capacity_failure and regions and not bound_location:
        publish(args.provider, placement.context, json.dumps({**context, "bound": None}, separators=(",", ":")))
        publish(args.provider, service.state, SEARCH_PENDING)
        print(f"Primary {placement.label} capacity exhausted; fallback pending, not provisioned or ready.", flush=True)
        return 0
    publish(args.provider, service.state, "failed")
    print(f"{args.service} deployment failed; no further capacity attempt is allowed.", file=sys.stderr)
    return deployment.returncode


def publish_region_gate(service: str, provider: str) -> int:
    placement = PLACEMENTS[service]
    environment = {name.upper(): value for name, value in os.environ.items()}
    try:
        regions = regions_from_environment(environment, placement)
        primary = normalize_location(env_location(
            environment, placement.location, placement.public_location, "admin_location", "location") or "",
            placement.label)
        regions = [region for region in regions if region != primary]
        refusal = region_fallback_refusal(service, environment) if regions else None
        if refusal:
            print(f"{placement.label} regional fallback disabled: {refusal}", flush=True)
            regions = []
        publish(provider, placement.gate, str(bool(regions)).lower())
        publish(provider, SERVICES[service].state, "0")
        publish(provider, placement.context, "")
        return 0
    except (OSError, ValueError, KeyError) as error:
        print(f"{placement.label} region configuration error: {error}", file=sys.stderr)
        return 2


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    if "--publish-search-region-gate" in sys.argv[1:]:
        parser.add_argument("--publish-search-region-gate", action="store_true", required=True)
        parser.add_argument("--provider", choices=("ado", "github"), required=True)
        args = parser.parse_args()
        return publish_region_gate("ai-search", args.provider)
    if "--publish-region-gate" in sys.argv[1:]:
        parser.add_argument("--publish-region-gate", action="store_true", required=True)
        parser.add_argument("--service", choices=PLACEMENTS, required=True)
        parser.add_argument("--provider", choices=("ado", "github"), required=True)
        args = parser.parse_args()
        return publish_region_gate(args.service, args.provider)
    if "--classify-search-error" in sys.argv[1:]:
        parser.add_argument("--classify-search-error", type=Path, required=True)
        parser.add_argument("--resource-id", default="")
        args = parser.parse_args()
        try:
            return 0 if is_search_capacity_failure(
                args.classify_search_error.read_text(encoding="utf-8-sig"), args.resource_id,
            ) else 1
        except (OSError, ValueError) as error:
            print(f"AI Search error classification failed: {error}", file=sys.stderr)
            return 2
    if "--resolve-search-regions" in sys.argv[1:]:
        parser.add_argument("--resolve-search-regions", action="store_true", required=True)
        parser.add_argument("--primary", required=True)
        parser.add_argument("--regions", default="", help="Up to five fallback regions (JSON or CSV); empty disables fallback.")
        args = parser.parse_args()
        try:
            primary = normalize_search_location(args.primary)
            regions = normalize_search_regions(args.regions)
            print("\n".join([primary] + [region for region in regions if region != primary]))
            return 0
        except ValueError as error:
            print(f"AI Search region configuration error: {error}", file=sys.stderr)
            return 2
    if "--resolve-search-array" in sys.argv[1:]:
        parser.add_argument("--resolve-search-array", action="store_true", required=True)
        parser.add_argument("--primary")
        parser.add_argument("--legacy")
        args = parser.parse_args()
        try:
            print(resolve_search_array(args.primary, args.legacy))
            return 0
        except ValueError as error:
            print(f"AI Search capacity array configuration error: {error}", file=sys.stderr)
            return 2
    parser.add_argument("--service", choices=SERVICES, required=True)
    parser.add_argument("--attempt", type=int, choices=(1, 2, 3), required=True,
                        help="Primary CI SKU step (at most three).")
    parser.add_argument("--region-fallback", "--search-region-fallback", dest="search_region_fallback",
                        action="store_true",
                        help="Try only configured fallback regions after validated primary capacity exhaustion.")
    parser.add_argument("--provider", choices=("ado", "github"), required=True)
    parser.add_argument("--template-file", required=True)
    parser.add_argument("--parameters-file", required=True)
    parser.add_argument("--subscription", required=True)
    parser.add_argument("--location", required=True)
    parser.add_argument("--deployment-name", required=True)
    args = parser.parse_args()
    try:
        return run_attempt(args)
    except (OSError, ValueError, KeyError) as error:
        print(f"Capacity deployment configuration error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
