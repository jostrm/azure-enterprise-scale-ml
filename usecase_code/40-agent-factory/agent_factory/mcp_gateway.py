"""Opt-in AI Factory MCP hosting and new-tier AI Gateway integration for project001 Dev.

Flags (exact names) drive one late project-pipeline step:
- enableAIFactoryMCP hosts the governed, read-only AI Factory MCP as a private project Container App.
- enableAIGatewaySKU creates (or adopts an explicitly named) AI Gateway (SKU AIGateway) wired to the
  project Microsoft Foundry account through its managed identity.
- addAIFactoryMCP2AIGatewaySKU registers the MCP as an exact read-only gateway tool server.
- aifactoryMcpClassicApimResourceIds (optional) lets existing classic APIM gateways call the MCP with their
  system-assigned identities; those gateways are only read, never modified.
- addAIFactoryMCP2APIM adds the AI gateway pipeline's APIM (apimGateway* variables) to those callers, and
  apim_parameters() gives that pipeline the apim-mcp-server.bicep parameters that publish the MCP on it.
- aifactoryMcpContainerAppResourceId (optional) adopts an MCP app deployed outside this step (for example
  by usecase_code/mcp/deploy/rollout.py): only its caller lists grow; images, identity, secrets and ingress stay.

False never deletes or detaches anything. Resources are only created or updated when this integration
owns them (tags or a description marker); foreign resources with the derived names are refused. Every
write is a read-before-write PUT/PATCH; nothing here deletes. The MCP's Container Apps environment must
reach APIM and the AI Gateway through an approved private endpoint; the Bicep that creates the
environment owns that endpoint and its private DNS registration, so this step only verifies them.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
import secrets
import time
import uuid
from dataclasses import dataclass, field, replace
from typing import Callable, Mapping, Protocol

from .azure import ARM, AzureError

FLAGS = ("enableAIFactoryMCP", "enableAIGatewaySKU", "addAIFactoryMCP2AIGatewaySKU")
PROJECT_NUMBER = "001"
ENVIRONMENT = "dev"
SCOPE_KEY = "project001-dev"
OWNER_TAG = "aifactory-integration"
OWNER_VALUE = "mcp-ai-gateway"
OWNER_TAGS = {OWNER_TAG: OWNER_VALUE, "aifactory-scope": SCOPE_KEY}
MARKER = f"[managed-by: aifactory {OWNER_VALUE} {SCOPE_KEY}]"
READ_ONLY_TOOLS = ("factory_health", "factory_capabilities", "factory_skills")
NAMESPACE = "aifactory"
REQUIRED_ROLE = "AiFactory.Mcp.Read"
API_KEY_SECRET = "factory-api-key"
AZURE_AI_USER_ROLE = "53ca6127-db72-4b80-b1b0-d745d6d5456d"
ACR_PULL_ROLE = "7f951dda-4ed3-4680-a7ca-43fe172d538d"
COGNITIVE_SCOPE = "https://cognitiveservices.azure.com/"
RESOURCES_API = "2021-04-01"
COGNITIVE_API = "2025-06-01"
IDENTITY_API = "2023-01-31"
APP_API = "2024-03-01"
# 2025-01-01 is the first GA version that returns the environment's privateEndpointConnections.
ENVIRONMENT_API = "2025-01-01"
NETWORK_API = "2024-05-01"
REGISTRY_API = "2023-07-01"
ROLE_API = "2022-04-01"
GATEWAY_API = "2025-09-01-preview"
APIM_API = "2024-05-01"
APIM_MCP_SERVER = "enterprise-scale-ai-factory"
APIM_MCP_CLIENT_SUBSCRIPTION = "aifactory-mcp-client"
DISPLAY_NAME = "Enterprise Scale AI Factory"
# Admin-run Microsoft Graph Bicep that assigns REQUIRED_ROLE; no pipeline deploys it.
APP_ROLE_TEMPLATE = "environment_setup/aifactory/bicep/esml-common/ai-gateway/entra/aifactory-mcp-app-role.bicep"
READ_ONLY_DESCRIPTION = ("Read-only Enterprise Scale AI Factory MCP: API health, capabilities and skill discovery. "
                         "Factory provisioning and deletion are disabled.")
GUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
IMAGE = re.compile(r"^(?P<server>[a-z0-9][a-z0-9.-]*\.azurecr\.io)/[a-z0-9._/-]+@sha256:[a-f0-9]{64}$")
GATEWAY_ID = re.compile(
    r"^/subscriptions/[0-9a-fA-F-]{36}/resourceGroups/[^/]+/providers/Microsoft\.ApiManagement/service/[A-Za-z][A-Za-z0-9-]{0,49}$")
SUBNET_ID = re.compile(
    r"^/subscriptions/[0-9a-fA-F-]{36}/resourceGroups/[^/]+/providers/Microsoft\.Network/virtualNetworks/[^/]+/subnets/[^/]+$")
CONTAINER_APP_ID = re.compile(
    r"^/subscriptions/[0-9a-fA-F-]{36}/resourceGroups/[^/]+/providers/Microsoft\.App/containerApps/[a-z][a-z0-9-]{0,30}[a-z0-9]$")
KNOWLEDGE_INCLUDES = [
    "documentation/v2/**/*.md", "usecase_code/30-machine-learning/**/*.md",
    "usecase_code/20-agent-foundry/**/*.md", "usecase_code/20-agent-foundry/**/*.py",
    "usecase_code/40-agent-factory/readme.md", "usecase_code/40-agent-factory/agent_factory/readme.md",
    "environment_setup/azurefactory-cli/readme.md",
    "environment_setup/install_config_wizard/api-usage-examples/**/*.md",
    "bootstrap/python-sdk/*.py", "RELEASE_*.md", "documentation/releases/RELEASE_*.md",
]
KNOWLEDGE_EXCLUDES = [
    "**/.git/**", "**/.env*", "**/*secret*", "**/*credential*", "**/__pycache__/**", "**/node_modules/**",
    "**/.venv/**", "**/output/**", "**/dist/**", "**/build/**", "**/tests/**", "**/.local/**",
    "**/_legacy/**", "**/*eval*",
]


class ArmPort(Protocol):
    def request(self, method: str, url: str, body: dict | None = None, *, audience: str = ARM,
                headers: dict[str, str] | None = None) -> dict: ...

    def arm(self, method: str, resource_id: str, body: dict | None = None, api_version: str = ...) -> dict: ...

    def pages(self, url: str, *, audience: str = ARM, field: str = "value") -> list[dict]: ...


def flag(value, name: str) -> bool:
    """Accept only the canonical pipeline booleans; unset ADO macros count as false."""
    if value is True or value == "true":
        return True
    if value in (False, "false", None, "") or _unset_macro(value):
        return False
    raise ValueError(f"{name} must be true or false.")


def _unset_macro(value) -> bool:
    return isinstance(value, str) and value.startswith("$(") and value.endswith(")")


def _text(value) -> str:
    return "" if value is None or _unset_macro(value) else str(value).strip()


def _ids(value) -> tuple[str, ...]:
    """Comma-separated resource IDs: trimmed, empty entries dropped, first spelling of each ID kept."""
    unique: dict[str, str] = {}
    for item in _text(value).split(","):
        unique.setdefault(item.strip().lower(), item.strip())
    unique.pop("", None)
    return tuple(unique.values())


@dataclass(frozen=True)
class IntegrationRequest:
    enable_mcp: bool
    enable_gateway: bool
    add_mcp_to_gateway: bool
    subscription_id: str
    tenant_id: str
    resource_group: str
    environment: str
    project_number: str
    location: str
    factory_key: str = "aifactory"
    enable_container_apps: bool = False
    enable_ai_foundry: bool = False
    delete_requested: bool = False
    mcp_image: str = ""
    api_image: str = ""
    entra_app_id: str = ""
    container_apps_environment: str = ""
    gateway_resource_id: str = ""
    gateway_subnet_id: str = ""
    classic_apim_ids: tuple[str, ...] = ()
    mcp_app_resource_id: str = ""
    add_mcp_to_apim: bool = False
    apim_subscription_id: str = ""
    apim_resource_group: str = ""
    apim_service_name: str = ""
    deployment_mode: str = "full"
    registry_resource_ids: tuple[str, ...] = ()

    def __post_init__(self):
        if self.deployment_mode not in {"full", "bootstrap", "update"}:
            raise ValueError("aifactoryMcpDeploymentMode must be full, bootstrap or update.")

    @property
    def any_enabled(self) -> bool:
        return self.enable_mcp or self.enable_gateway or self.add_mcp_to_gateway

    @property
    def group_id(self) -> str:
        return f"/subscriptions/{self.subscription_id}/resourceGroups/{self.resource_group}"

    @property
    def apim_id(self) -> str:
        """The AI gateway pipeline's APIM (apimGateway* variables), or empty when they are not set."""
        if not (self.apim_resource_group and self.apim_service_name):
            return ""
        return (f"/subscriptions/{self.apim_subscription_id or self.subscription_id}/resourceGroups/"
                f"{self.apim_resource_group}/providers/Microsoft.ApiManagement/service/{self.apim_service_name}")

    @property
    def apim_caller_ids(self) -> tuple[str, ...]:
        """Classic APIM gateways whose identities call the MCP: the explicit list plus the AI gateway pipeline's APIM."""
        published = [self.apim_id] if self.add_mcp_to_apim and self.apim_id else []
        return _ids(",".join([*self.classic_apim_ids, *published]))

    @classmethod
    def from_values(cls, values: Mapping[str, object]) -> "IntegrationRequest":
        """Build from pipeline variables (variables.yaml / .env / variables.json names)."""
        get = values.get
        prefix = _text(get("admin_aifactoryPrefixRG"))
        number = _text(get("project_number_000")).zfill(3)
        environment = _text(get("dev_test_prod")).lower()
        group = _text(get("projectResourceGroup")) or (
            f"{prefix}{_text(get('projectPrefix'))}project{number}-{_text(get('admin_locationSuffix'))}"
            f"-{environment}{_text(get('admin_aifactorySuffixRG'))}{_text(get('projectSuffix'))}")
        return cls(
            enable_mcp=flag(get("enableAIFactoryMCP"), "enableAIFactoryMCP"),
            enable_gateway=flag(get("enableAIGatewaySKU"), "enableAIGatewaySKU"),
            add_mcp_to_gateway=flag(get("addAIFactoryMCP2AIGatewaySKU"), "addAIFactoryMCP2AIGatewaySKU"),
            subscription_id=_text(get("dev_test_prod_sub_id")).lower(),
            tenant_id=_text(get("tenantId")).lower(),
            resource_group=group, environment=environment, project_number=number,
            location=_text(get("admin_location")).lower(),
            factory_key=re.sub(r"[^A-Za-z0-9_-]", "", prefix).strip("-_")[:80] or "aifactory",
            enable_container_apps=flag(get("enableContainerApps"), "enableContainerApps"),
            enable_ai_foundry=flag(get("enableAIFoundry"), "enableAIFoundry"),
            delete_requested=any(flag(get(name), name) for name in ("deleteAllServicesForProject", "deleteAllForProject")),
            mcp_image=_text(get("aifactoryMcpImage")), api_image=_text(get("aifactoryMcpApiImage")),
            # An explicit value wins; otherwise the pipeline passes the secret read from the seeding Key Vault.
            entra_app_id=(_text(get("aifactoryMcpEntraAppId"))
                          or _text(get("aifactoryMcpEntraAppIdFromSeedingKeyvault"))).lower(),
            container_apps_environment=_text(get("aifactoryMcpContainerAppsEnvironment")),
            gateway_resource_id=_text(get("aiGatewaySkuResourceId")),
            gateway_subnet_id=_text(get("aiGatewaySkuOutboundSubnetId")),
            classic_apim_ids=_ids(get("aifactoryMcpClassicApimResourceIds")),
            mcp_app_resource_id=_text(get("aifactoryMcpContainerAppResourceId")),
            add_mcp_to_apim=flag(get("addAIFactoryMCP2APIM"), "addAIFactoryMCP2APIM"),
            apim_subscription_id=_text(get("apimGatewaySubscriptionId")).lower(),
            apim_resource_group=_text(get("apimGatewayResourceGroup")),
            apim_service_name=_text(get("apimGatewayServiceName")),
            deployment_mode=_text(get("aifactoryMcpDeploymentMode")) or "full",
            registry_resource_ids=_ids(get("aifactoryMcpRegistryResourceIds")),
        )


@dataclass
class Decision:
    act: bool
    reason: str


def decide(request: IntegrationRequest) -> Decision:
    """Validate intent offline; invalid combinations raise instead of being ignored."""
    if not request.any_enabled:
        return Decision(False, "All MCP & AI Gateway flags are false: nothing to do; existing resources are untouched.")
    if request.project_number != PROJECT_NUMBER:
        raise ValueError(f"MCP & AI Gateway flags are supported only for project{PROJECT_NUMBER}; "
                         f"this pipeline is project{request.project_number}.")
    if request.environment != ENVIRONMENT:
        return Decision(False, f"MCP & AI Gateway integration runs only in Dev; skipped for '{request.environment}'.")
    problems = []
    if request.delete_requested:
        problems.append("deleteAllServicesForProject/deleteAllForProject conflict with enabled MCP & AI Gateway options")
    if request.add_mcp_to_gateway and not (request.enable_mcp and request.enable_gateway):
        problems.append("addAIFactoryMCP2AIGatewaySKU requires enableAIFactoryMCP=true and enableAIGatewaySKU=true")
    # Creating the app needs the project Container Apps; an adopted app already runs in its own environment.
    if request.enable_mcp and request.mcp_app_resource_id and not request.enable_ai_foundry:
        problems.append("enableAIFactoryMCP requires enableAIFoundry=true")
    elif request.enable_mcp and not request.mcp_app_resource_id and not (request.enable_container_apps and request.enable_ai_foundry):
        problems.append("enableAIFactoryMCP requires enableContainerApps=true and enableAIFoundry=true")
    if request.enable_gateway and not request.enable_ai_foundry:
        problems.append("enableAIGatewaySKU requires enableAIFoundry=true")
    if request.enable_mcp:
        # An adopted app keeps its own images; only a pipeline-managed app needs them.
        for name, value in (("aifactoryMcpImage", request.mcp_image), ("aifactoryMcpApiImage", request.api_image)):
            if not request.mcp_app_resource_id and not IMAGE.fullmatch(value):
                problems.append(f"{name} must be a digest-pinned Azure Container Registry image (<registry>.azurecr.io/<repo>@sha256:<digest>)")
        if not GUID.fullmatch(request.entra_app_id):
            problems.append("aifactoryMcpEntraAppId must be the MCP API app registration client ID (GUID); set it, or store it in "
                            "the seeding Key Vault under the secret named by aifactory_mcp_AppID_seeding_kv_name")
    problems.extend(_adoption_problems(request))
    problems.extend(_apim_problems(request))
    if request.gateway_resource_id and not GATEWAY_ID.fullmatch(request.gateway_resource_id):
        problems.append("aiGatewaySkuResourceId must be a Microsoft.ApiManagement/service resource ID")
    if request.gateway_subnet_id and not SUBNET_ID.fullmatch(request.gateway_subnet_id):
        problems.append("aiGatewaySkuOutboundSubnetId must be a subnet resource ID")
    if request.classic_apim_ids and not request.enable_mcp:
        problems.append("aifactoryMcpClassicApimResourceIds requires enableAIFactoryMCP=true")
    if not all(GATEWAY_ID.fullmatch(value) for value in request.classic_apim_ids):
        problems.append("aifactoryMcpClassicApimResourceIds must list Microsoft.ApiManagement/service resource IDs")
    for name, value in (("dev_test_prod_sub_id", request.subscription_id), ("tenantId", request.tenant_id)):
        if not GUID.fullmatch(value):
            problems.append(f"{name} must be a GUID")
    if not request.resource_group or not request.location:
        problems.append("the project resource group and admin_location are required")
    if problems:
        raise ValueError("Invalid MCP & AI Gateway configuration: " + "; ".join(problems) + ".")
    return Decision(True, "Validated project001 Dev MCP & AI Gateway request.")


def _adoption_problems(request: IntegrationRequest) -> list[str]:
    app_id = request.mcp_app_resource_id
    if not app_id:
        return []
    problems = [] if request.enable_mcp else ["aifactoryMcpContainerAppResourceId requires enableAIFactoryMCP=true"]
    if not CONTAINER_APP_ID.fullmatch(app_id):
        problems.append("aifactoryMcpContainerAppResourceId must be a Microsoft.App/containerApps resource ID")
    if not app_id.lower().startswith(request.group_id.lower() + "/providers/"):
        problems.append(f"aifactoryMcpContainerAppResourceId must be in the project resource group {request.resource_group}")
    return problems


def _apim_problems(request: IntegrationRequest) -> list[str]:
    if not request.add_mcp_to_apim:
        return []
    problems = [] if request.enable_mcp else ["addAIFactoryMCP2APIM requires enableAIFactoryMCP=true"]
    if not request.apim_id:
        problems.append("addAIFactoryMCP2APIM requires apimGatewayResourceGroup and apimGatewayServiceName")
    elif request.apim_subscription_id and not GUID.fullmatch(request.apim_subscription_id):
        problems.append("apimGatewaySubscriptionId must be a GUID")
    elif not GATEWAY_ID.fullmatch(request.apim_id):
        problems.append("apimGatewayServiceName must be an API Management service name")
    return problems


def decide_apim(request: IntegrationRequest) -> Decision:
    """Validate the AI gateway pipeline's addAIFactoryMCP2APIM step offline (the MCP is project001 Dev only)."""
    if not request.add_mcp_to_apim:
        return Decision(False, "addAIFactoryMCP2APIM is false: the APIM MCP API is not managed; existing APIs are untouched.")
    if request.environment != ENVIRONMENT:
        return Decision(False, f"The AI Factory MCP runs only in Dev; the APIM MCP API is skipped for '{request.environment}'.")
    problems = [*_apim_problems(request), *_adoption_problems(request)]
    # Empty is fine: the MCP app's own audience is used.
    if request.entra_app_id and not GUID.fullmatch(request.entra_app_id):
        problems.append("aifactoryMcpEntraAppId must be the MCP API app registration client ID (GUID)")
    for name, value in (("dev_test_prod_sub_id", request.subscription_id), ("tenantId", request.tenant_id)):
        if not GUID.fullmatch(value):
            problems.append(f"{name} must be a GUID")
    if problems:
        raise ValueError("Invalid APIM MCP configuration: " + "; ".join(problems) + ".")
    return Decision(True, "Validated the APIM MCP API request.")


def names(request: IntegrationRequest) -> dict[str, str]:
    group_id = request.group_id
    digest = uuid.uuid5(uuid.NAMESPACE_URL, group_id.lower()).hex[:8]
    gateway_id = request.gateway_resource_id or (
        f"{group_id}/providers/Microsoft.ApiManagement/service/aigw-p{request.project_number}-{request.environment}-{digest}")
    suffix = f"p{request.project_number}-{request.environment}"
    return {
        "group_id": group_id,
        "app_id": f"{group_id}/providers/Microsoft.App/containerApps/aifactory-mcp-{suffix}",
        "identity_id": f"{group_id}/providers/Microsoft.ManagedIdentity/userAssignedIdentities/mi-aifactory-mcp-{suffix}",
        "gateway_id": gateway_id,
        "tool_server": f"aifactory-mcp-{suffix}",
    }


@dataclass
class FoundryTarget:
    account_id: str
    account_name: str
    location: str


@dataclass
class ProjectTarget(FoundryTarget):
    project_name: str
    project_endpoint: str
    project_principal_id: str
    project_client_id: str
    chat: dict
    embedding: str
    search_name: str
    storage_name: str
    insights_name: str
    environment_id: str
    environment_domain: str
    private_endpoint_id: str = ""
    private_dns_zone: str = ""
    private_dns_registered: bool = False
    adopted_app: dict | None = None


@dataclass
class Report:
    mode: str
    actions: list[dict] = field(default_factory=list)
    outputs: dict = field(default_factory=dict)
    prerequisites: list[str] = field(default_factory=list)

    def add(self, resource: str, action: str, detail: str = "") -> None:
        self.actions.append({"resource": resource, "action": action, **({"detail": detail} if detail else {})})

    def to_dict(self) -> dict:
        return {"mode": self.mode, "actions": self.actions, "outputs": self.outputs,
                "prerequisites": self.prerequisites, "mutations": self.mode == "apply"}


def _optional(session: ArmPort, resource_id: str, api_version: str) -> dict | None:
    try:
        return session.arm("GET", resource_id, api_version=api_version)
    except AzureError as error:
        if error.status == 404:
            return None
        raise


def _one(items: list[dict], label: str, name: str = "") -> dict:
    candidates = [item for item in items if not name or item["name"].split("/")[-1].lower() == name.lower()]
    if len(candidates) != 1:
        found = ", ".join(sorted(item["name"] for item in candidates)) or "(none)"
        raise ValueError(f"Expected exactly one {label}; found {len(candidates)}: {found}.")
    return candidates[0]


def _system_client_id(session: ArmPort, resource_id: str) -> str:
    identity = session.arm("GET", f"{resource_id}/providers/Microsoft.ManagedIdentity/identities/default",
                           api_version=IDENTITY_API)
    return identity["properties"]["clientId"]


def discover(session: ArmPort, request: IntegrationRequest) -> FoundryTarget:
    """Resolve the project's actual Foundry, data and Container Apps resources (GET only)."""
    group_id = names(request)["group_id"]
    resources = session.pages(f"{ARM}{group_id}/resources?api-version={RESOURCES_API}")

    def of_type(kind: str) -> list[dict]:
        return sorted((item for item in resources if item["type"].lower() == kind.lower()), key=lambda item: item["name"])

    account = _one([item for item in of_type("Microsoft.CognitiveServices/accounts") if item.get("kind") == "AIServices"],
                   "project Foundry (AIServices) account")
    if not request.enable_mcp:
        return FoundryTarget(account["id"], account["name"], account["location"])
    project = _one(session.pages(f"{ARM}{account['id']}/projects?api-version={COGNITIVE_API}"), "Foundry project")
    project = session.arm("GET", project["id"], api_version=COGNITIVE_API)
    principal = (project.get("identity") or {}).get("principalId", "")
    if not GUID.fullmatch(principal or ""):
        raise ValueError("The Foundry project has no system-assigned managed identity.")
    deployments = [item for item in session.pages(f"{ARM}{account['id']}/deployments?api-version={COGNITIVE_API}")
                   if item.get("properties", {}).get("provisioningState") == "Succeeded"]
    chats = sorted((item for item in deployments if item["properties"]["model"].get("format") == "OpenAI"
                    and not item["properties"]["model"]["name"].startswith("text-embedding")),
                   key=lambda item: item["name"])
    if not chats:
        raise ValueError("enableAIFactoryMCP requires a succeeded chat model deployment in the project Foundry account.")
    embeddings = sorted(item["name"].split("/")[-1] for item in deployments
                        if item["properties"]["model"]["name"].startswith("text-embedding"))
    searches = of_type("Microsoft.Search/searchServices")
    if not searches:
        raise ValueError("enableAIFactoryMCP requires the project AI Search service (enableAISearch=true).")
    storages = of_type("Microsoft.Storage/storageAccounts")
    data = [item for item in storages if "2001" in item["name"]] or storages
    if not data:
        raise ValueError("enableAIFactoryMCP requires the project data storage account.")
    adopted = _adoptable(session, request) if request.mcp_app_resource_id else None
    selector = request.container_apps_environment
    if adopted is not None:
        own = adopted["properties"]["environmentId"].rsplit("/", 1)[1]
        if selector and selector.lower() != own.lower():
            raise ValueError(f"The adopted MCP app runs in environment {own}, not aifactoryMcpContainerAppsEnvironment {selector}.")
        selector = own
    environments = of_type("Microsoft.App/managedEnvironments")
    environment = _one(environments, "project Container Apps environment (set aifactoryMcpContainerAppsEnvironment)", selector)
    environment = session.arm("GET", environment["id"], api_version=ENVIRONMENT_API)
    if not (environment.get("properties", {}).get("vnetConfiguration") or {}).get("internal"):
        raise ValueError("The MCP stays private: the selected Container Apps environment must be internal (VNet-integrated).")
    zone = f"privatelink.{(environment.get('location') or account['location']).replace(' ', '').lower()}.azurecontainerapps.io"
    endpoint_id, registered = _private_endpoint(session, environment, zone)
    insights = of_type("Microsoft.Insights/components")
    chat = chats[0]
    return ProjectTarget(
        account_id=account["id"], account_name=account["name"], location=account["location"],
        project_name=project["name"].split("/")[-1],
        project_endpoint=project["properties"]["endpoints"]["AI Foundry API"].rstrip("/"),
        project_principal_id=principal.lower(), project_client_id=_system_client_id(session, project["id"]).lower(),
        chat={"name": chat["name"].split("/")[-1], "model": chat["properties"]["model"]["name"],
              "version": chat["properties"]["model"].get("version", ""),
              "sku": (chat.get("sku") or {}).get("name", "DataZoneStandard"),
              "capacity": int((chat.get("sku") or {}).get("capacity") or 10)},
        embedding=embeddings[0] if embeddings else "", search_name=searches[0]["name"],
        storage_name=data[0]["name"], insights_name=insights[0]["name"] if insights else "",
        environment_id=environment["id"], environment_domain=environment["properties"]["defaultDomain"],
        private_endpoint_id=endpoint_id, private_dns_zone=zone, private_dns_registered=registered, adopted_app=adopted,
    )


def _private_endpoint(session: ArmPort, environment: dict, zone: str) -> tuple[str, bool]:
    """The environment's approved private endpoint and whether it is registered in the private ACA DNS zone.

    The Bicep that creates the environment owns both (containerappsEnv.bicep or azureMcpServer.bicep, with the
    bootstrap or hub-policy DNS zones); creating a second endpoint here would compete for the same DNS record.
    """
    endpoints = sorted(
        connection["properties"]["privateEndpoint"]["id"] for connection in
        (environment.get("properties", {}).get("privateEndpointConnections") or [])
        if ((connection.get("properties") or {}).get("privateLinkServiceConnectionState") or {}).get("status") == "Approved"
        and ((connection.get("properties") or {}).get("privateEndpoint") or {}).get("id"))
    if not endpoints:
        raise ValueError(
            f"The MCP stays private: Container Apps environment {environment['id'].rsplit('/', 1)[1]} has no approved private "
            "endpoint, so APIM and the AI Gateway cannot reach it. The pipelines create one with the environment "
            "(enableContainerApps or enableAzureMcpServer); add one to an environment made outside them.")
    for endpoint in endpoints:
        groups = session.pages(f"{ARM}{endpoint}/privateDnsZoneGroups?api-version={NETWORK_API}")
        zones = [config.get("properties", {}).get("privateDnsZoneId", "").rsplit("/", 1)[-1].lower()
                 for group in groups for config in group.get("properties", {}).get("privateDnsZoneConfigs") or []]
        if zone in zones:
            return endpoint, True
    return endpoints[0], False


def _mcp_runtime(app: dict, app_id: str) -> tuple[dict, dict, dict]:
    """A copy of the app's template, its 'mcp' container env by name, and the parsed application auth document."""
    template = copy.deepcopy((app.get("properties") or {}).get("template") or {})
    container = next((item for item in template.get("containers") or [] if item.get("name") == "mcp"), None)
    if container is None:
        raise ValueError(f"{app_id} has no 'mcp' container; it is not an AI Factory MCP app.")
    env = {item["name"]: item for item in container.get("env") or []}
    if "value" not in env.get("AIFACTORY_APPLICATION_AUTH_JSON", {}):
        raise ValueError(f"{app_id} has no AIFACTORY_APPLICATION_AUTH_JSON caller list; it is not an AI Factory MCP app.")
    return template, env, json.loads(env["AIFACTORY_APPLICATION_AUTH_JSON"]["value"])


def _adoptable(session: ArmPort, request: IntegrationRequest) -> dict:
    """GET and check the app named by aifactoryMcpContainerAppResourceId before anything is written."""
    app_id = request.mcp_app_resource_id
    app = _optional(session, app_id, APP_API)
    if app is None:
        raise ValueError(f"aifactoryMcpContainerAppResourceId: {app_id} does not exist.")
    if _owned(app):
        raise ValueError(f"{app_id} is pipeline-managed by this integration; clear aifactoryMcpContainerAppResourceId.")
    _, _, auth = _mcp_runtime(app, app_id)
    if str(auth.get("audience", "")).lower() != request.entra_app_id:
        raise ValueError(f"{app_id} accepts tokens for audience {auth.get('audience')!r}, not aifactoryMcpEntraAppId; "
                         "refusing to adopt another MCP.")
    return app


def _owned(resource: dict | None) -> bool:
    return bool(resource) and (resource.get("tags") or {}).get(OWNER_TAG) == OWNER_VALUE


def _wait(session: ArmPort, resource_id: str, api_version: str, sleep: Callable[[float], None],
          timeout_seconds: float = 3600, interval: float = 20, *, matches=None) -> dict:
    deadline = time.monotonic() + timeout_seconds
    while True:
        current = session.arm("GET", resource_id, api_version=api_version)
        state = current.get("properties", {}).get("provisioningState", "Succeeded")
        if state == "Succeeded" and (matches is None or matches(current)):
            return current
        if state in {"Failed", "Canceled"} or time.monotonic() >= deadline:
            raise RuntimeError(f"{resource_id} did not provision (state {state}); nothing was deleted.")
        sleep(interval)


def _ensure_role(session: ArmPort, scope: str, principal_id: str, role: str, report: Report, apply: bool,
                 *, require_existing: bool = False) -> None:
    existing = session.pages(f"{ARM}{scope}/providers/Microsoft.Authorization/roleAssignments"
                             f"?api-version={ROLE_API}&$filter=principalId%20eq%20'{principal_id}'")
    def matches(item):
        properties = item["properties"]
        return (properties["roleDefinitionId"].lower().endswith("/" + role)
                and (not require_existing or (
                    str(properties.get("scope", "")).lower() == scope.lower()
                    and str(properties.get("principalId", "")).lower() == principal_id.lower()
                    and not properties.get("condition") and not properties.get("conditionVersion"))))
    if any(matches(item) for item in existing):
        report.add(f"role {role} for {principal_id} on {scope}", "unchanged")
        return
    if require_existing:
        raise ValueError(f"Approved bootstrap role {role} for {principal_id} on {scope} is missing; "
                         "update mode never creates role assignments.")
    if not apply:
        report.add(f"role {role} for {principal_id} on {scope}", "create")
        return
    subscription = scope.split("/")[2]
    name = uuid.uuid5(uuid.NAMESPACE_URL, f"{scope}|{principal_id}|{role}".lower())
    session.arm("PUT", f"{scope}/providers/Microsoft.Authorization/roleAssignments/{name}", {
        "properties": {
            "roleDefinitionId": f"/subscriptions/{subscription}/providers/Microsoft.Authorization/roleDefinitions/{role}",
            "principalId": principal_id, "principalType": "ServicePrincipal",
        }}, api_version=ROLE_API)
    report.add(f"role {role} for {principal_id} on {scope}", "created")


class McpGatewayIntegration:
    """Dependency-injected orchestration: plan (GET only) or apply (owned writes only)."""

    def __init__(self, session: ArmPort, *, sleep: Callable[[float], None] = time.sleep,
                 token: Callable[[], str] = lambda: secrets.token_urlsafe(48)):
        self.session = session
        self.sleep = sleep
        self.token = token

    def run(self, request: IntegrationRequest, *, apply: bool) -> dict:
        decision = decide(request)
        report = Report("apply" if apply else "plan")
        if not decision.act:
            report.add("mcp-ai-gateway", "skipped", decision.reason)
            report.mode = "skipped"
            return report.to_dict()
        if apply and request.deployment_mode == "update":
            # Validate every bootstrap prerequisite before any model-provider, tool-server or app write.
            self.run(request, apply=False)
        resource_names = names(request)
        target = discover(self.session, request)
        if isinstance(target, ProjectTarget):
            report.prerequisites.append(_app_role_prerequisite(
                request, target.project_principal_id,
                f"the Foundry project managed identity {target.project_principal_id} ({target.project_name})"))
            report.outputs["mcp_private_endpoint_id"] = target.private_endpoint_id
            if not target.private_dns_registered:
                report.prerequisites.append(
                    f"The MCP environment's private endpoint {target.private_endpoint_id} has no private DNS zone group "
                    f"for {target.private_dns_zone} yet: with centralDnsZoneByPolicyInHub the hub DNS policy adds it; "
                    "otherwise register it, or APIM and the AI Gateway cannot resolve the MCP.")
        classic = self._classic_apim_callers(request, resource_names, report) if request.enable_mcp else []
        gateway = self._gateway(request, target, resource_names, report, apply) if request.enable_gateway else None
        if request.enable_mcp:
            self._mcp(request, target, resource_names, gateway, classic, report, apply)
        if request.add_mcp_to_gateway:
            self._register(request, target, resource_names, gateway, report, apply)
        return report.to_dict()

    def _gateway(self, request, target, resource_names, report, apply) -> dict | None:
        gateway_id = resource_names["gateway_id"]
        # The deterministic name may already exist even without an explicit adoption ID.
        gateway = _optional(self.session, gateway_id, GATEWAY_API)
        adopted = bool(request.gateway_resource_id)
        if gateway is None:
            if request.deployment_mode == "update":
                raise ValueError("AI Gateway is missing; an authorized identity must run bootstrap before update.")
            if adopted:
                raise ValueError("aiGatewaySkuResourceId does not exist; create it or clear the variable to let the pipeline create one.")
            if request.add_mcp_to_gateway and not request.gateway_subnet_id:
                raise ValueError("Registering the private MCP requires AI Gateway outbound VNet integration; "
                                 "set aiGatewaySkuOutboundSubnetId before creating the gateway.")
            body = {"location": request.location, "sku": {"name": "AIGateway", "capacity": 1},
                    "identity": {"type": "SystemAssigned"}, "tags": dict(OWNER_TAGS), "properties": {}}
            if request.gateway_subnet_id:
                body["properties"] = {"virtualNetworkType": "External",
                                      "virtualNetworkConfiguration": {"subnetResourceId": request.gateway_subnet_id}}
            if not apply:
                report.add(gateway_id, "create", "SKU AIGateway, system-assigned identity")
                report.outputs["gateway_id"] = gateway_id
                return None
            self.session.request("PUT", f"{ARM}{gateway_id}?api-version={GATEWAY_API}", body,
                                 headers={"If-None-Match": "*"})
            gateway = _wait(self.session, gateway_id, GATEWAY_API, self.sleep)
            report.add(gateway_id, "created")
        else:
            if (gateway.get("sku") or {}).get("name") != "AIGateway":
                raise ValueError(f"{gateway_id} is not an AI Gateway SKU service; refusing to use it.")
            if not adopted and not _owned(gateway):
                raise ValueError(f"{gateway_id} exists but is not owned by this integration; refusing to modify it.")
            report.add(gateway_id, "adopted" if adopted else "unchanged")
            configured = (gateway.get("properties", {}).get("virtualNetworkConfiguration") or {}).get("subnetResourceId")
            if configured and request.gateway_subnet_id and configured.lower() != request.gateway_subnet_id.lower():
                raise ValueError("The AI Gateway uses a different outbound subnet than aiGatewaySkuOutboundSubnetId; "
                                 "refusing to change or ignore the requested network binding.")
            if request.add_mcp_to_gateway and not (configured or request.gateway_subnet_id):
                raise ValueError("Registering the private MCP requires AI Gateway outbound VNet integration; "
                                 "configure the existing gateway or set aiGatewaySkuOutboundSubnetId.")
            if request.gateway_subnet_id and not configured:
                if request.deployment_mode == "update":
                    raise ValueError("AI Gateway network binding is missing; repair the approved bootstrap first.")
                if adopted:
                    raise ValueError("The adopted AI Gateway has no outbound VNet integration; configure it on that gateway.")
                patch = {"properties": {"virtualNetworkType": "External",
                                        "virtualNetworkConfiguration": {"subnetResourceId": request.gateway_subnet_id}}}
                if apply:
                    self.session.arm("PATCH", gateway_id, patch, api_version=GATEWAY_API)
                    gateway = _wait(self.session, gateway_id, GATEWAY_API, self.sleep)
                else:
                    gateway = {**gateway, "properties": {**gateway.get("properties", {}), **patch["properties"]}}
                report.add(f"{gateway_id} outbound subnet", "updated" if apply else "update")
        principal = (gateway.get("identity") or {}).get("principalId", "")
        if not GUID.fullmatch(principal or ""):
            raise ValueError("The AI Gateway has no system-assigned managed identity.")
        if request.deployment_mode == "update":
            hosting = gateway.get("identity") or {}
            if (hosting.get("type") != "SystemAssigned" or hosting.get("userAssignedIdentities")
                    or str(hosting.get("tenantId", "")).lower() != request.tenant_id.lower()):
                raise ValueError("AI Gateway identity differs from the approved bootstrap tenant/type.")
        _ensure_role(self.session, target.account_id, principal.lower(), AZURE_AI_USER_ROLE, report, apply,
                     require_existing=request.deployment_mode == "update")
        self._model_provider(target, gateway_id, report, apply)
        report.outputs.update(gateway_id=gateway_id, gateway_url=gateway.get("properties", {}).get("gatewayUrl", ""))
        return gateway

    def _model_provider(self, target, gateway_id, report, apply) -> None:
        provider_id = f"{gateway_id}/workspaces/default/modelProviders/{target.account_name}"
        desired = {"properties": {
            "displayName": f"{target.account_name} ({target.location})", "kind": "Foundry",
            "foundry": {"authentication": {"kind": "ManagedIdentity", "managedIdentity": {"resource": COGNITIVE_SCOPE}},
                        "endpoint": f"https://{target.account_name}.cognitiveservices.azure.com/",
                        "resourceIds": [target.account_id]}}}
        current = _optional(self.session, provider_id, GATEWAY_API)
        if current is not None:
            resource_ids = [value.lower() for value in current.get("properties", {}).get("foundry", {}).get("resourceIds", [])]
            if resource_ids != [target.account_id.lower()]:
                raise ValueError(f"{provider_id} points at another Foundry resource; refusing to overwrite it.")
            if current["properties"].get("foundry", {}).get("authentication") == desired["properties"]["foundry"]["authentication"]:
                report.add(provider_id, "unchanged")
                return
        if apply:
            self.session.arm("PUT", provider_id, desired, api_version=GATEWAY_API)
        report.add(provider_id, ("updated" if current else "created") if apply else ("update" if current else "create"))

    def _gateway_identity(self, gateway: dict | None) -> tuple[str, str] | None:
        if not gateway:
            return None
        principal = gateway["identity"]["principalId"].lower()
        return principal, _system_client_id(self.session, gateway["id"]).lower()

    def _classic_apim_callers(self, request, resource_names, report) -> list[tuple[str, str]]:
        """Resolve the configured classic APIM gateways to MCP callers (GET only; the APIMs stay untouched)."""
        callers = []
        for apim_id in request.apim_caller_ids:
            if request.add_mcp_to_gateway and apim_id.lower() == resource_names["gateway_id"].lower():
                continue  # the registered AI Gateway is already a caller
            apim = _optional(self.session, apim_id, APIM_API)
            if apim is None:
                source = ("aifactoryMcpClassicApimResourceIds" if apim_id in request.classic_apim_ids
                          else "addAIFactoryMCP2APIM (apimGatewayServiceName)")
                raise ValueError(f"{source}: {apim_id} does not exist.")
            principal = (apim.get("identity") or {}).get("principalId", "")
            if not GUID.fullmatch(principal or ""):
                raise ValueError(f"{apim_id} has no system-assigned managed identity to call the MCP with.")
            principal = principal.lower()
            callers.append((principal, _system_client_id(self.session, apim_id).lower()))
            report.add(apim_id, "mcp-caller", f"classic APIM managed identity {principal}")
            report.prerequisites.append(_app_role_prerequisite(
                request, principal, f"the classic APIM managed identity {principal} ({apim_id})"))
        return callers

    def _mcp(self, request, target, resource_names, gateway, classic, report, apply) -> None:
        if target.adopted_app is not None:
            self._adopt(request, target, gateway, classic, report, apply)
            return
        identity_id, app_id = resource_names["identity_id"], resource_names["app_id"]
        identity = _optional(self.session, identity_id, IDENTITY_API)
        app = _optional(self.session, app_id, APP_API)
        for resource_id, resource in ((identity_id, identity), (app_id, app)):
            if resource is not None and not _owned(resource):
                raise ValueError(f"{resource_id} exists but is not owned by this integration; refusing to modify it.")
        if request.deployment_mode == "update":
            self._update_mcp(request, target, resource_names, identity, app, gateway, classic, report, apply)
            return
        if not apply:
            report.add(identity_id, "unchanged" if identity else "create")
            report.add(app_id, "update" if app else "create", "private MCP + Factory API containers")
            report.outputs["mcp_url"] = f"https://{app_id.rsplit('/', 1)[1]}.{target.environment_domain}/mcp"
            return
        if identity is None:
            identity = self.session.arm("PUT", identity_id, {"location": target.location, "tags": dict(OWNER_TAGS)},
                                        api_version=IDENTITY_API)
            report.add(identity_id, "created")
        else:
            report.add(identity_id, "unchanged")
        principal, client = identity["properties"]["principalId"].lower(), identity["properties"]["clientId"].lower()
        registries = self._registries(request)
        for registry_id in registries.values():
            _ensure_role(self.session, registry_id, principal, ACR_PULL_ROLE, report, True)
        key = self._api_key(app_id) if app else self.token()
        native = self._gateway_identity(gateway) if request.add_mcp_to_gateway else None
        body = mcp_app_body(request, target, resource_names, identity_id, client, registries,
                            [*([native] if native else []), *classic], key)
        self.session.arm("PUT", app_id, body, api_version=APP_API)
        current = _wait(self.session, app_id, APP_API, self.sleep)
        fqdn = current["properties"]["configuration"]["ingress"]["fqdn"]
        report.add(app_id, "updated" if app else "created")
        report.outputs.update(mcp_app_id=app_id, mcp_url=f"https://{fqdn}/mcp", mcp_identity_client_id=client)

    def _update_mcp(self, request, target, resource_names, identity, app, gateway, classic, report, apply):
        if identity is None or app is None:
            raise ValueError("MCP app and identity must already exist; an authorized identity must run bootstrap first.")
        props = identity.get("properties") or {}
        principal, client = props.get("principalId", ""), props.get("clientId", "")
        if (not GUID.fullmatch(principal) or not GUID.fullmatch(client)
                or str(props.get("tenantId", "")).lower() != request.tenant_id.lower()):
            raise ValueError("MCP managed identity has missing identifiers or another tenant.")
        identity_id, app_id = resource_names["identity_id"], resource_names["app_id"]
        hosting = app.get("identity") or {}
        attached = {key.lower(): value for key, value in (hosting.get("userAssignedIdentities") or {}).items()}
        if (hosting.get("type") != "UserAssigned" or set(attached) != {identity_id.lower()}
                or str(attached[identity_id.lower()].get("clientId", "")).lower() != client.lower()
                or str(attached[identity_id.lower()].get("principalId", "")).lower() != principal.lower()):
            raise ValueError("MCP app has a different identity attachment; update cannot repair it.")
        state = app.get("properties") or {}
        environments = [state[key] for key in ("environmentId", "managedEnvironmentId") if state.get(key)]
        if (not environments or any(value.lower() != target.environment_id.lower() for value in environments)
                or state.get("provisioningState") != "Succeeded"):
            raise ValueError("MCP app must be provisioned in the approved environment.")
        registries = self._registries(request)
        configuration = state.get("configuration") or {}
        expected = {server: identity_id.lower() for server in registries}
        actual = {item.get("server"): str(item.get("identity", "")).lower()
                  for item in configuration.get("registries") or []}
        if (actual != expected
                or API_KEY_SECRET not in {item.get("name") for item in configuration.get("secrets") or []}):
            raise ValueError("MCP registry/secret configuration differs; an authorized bootstrap is required.")
        for registry_id in registries.values():
            _ensure_role(self.session, registry_id, principal, ACR_PULL_ROLE, report, False, require_existing=True)
        native = self._gateway_identity(gateway) if request.add_mcp_to_gateway else None
        desired = mcp_app_body(request, target, resource_names, identity_id, client, registries,
                               [*([native] if native else []), *classic], "")["properties"]["template"]
        if apply:
            hosting = copy.deepcopy(app["identity"])
            self.session.arm("PATCH", app_id, {"properties": {"template": desired}}, api_version=APP_API)
            app = _wait(self.session, app_id, APP_API, self.sleep, matches=lambda value:
                        _contains_expected(value["properties"].get("template"), desired))
            if app.get("identity") != hosting:
                raise RuntimeError("The approved MCP identity changed during update.")
        report.add(app_id, "updated" if apply else "update", "existing identity, RBAC, registries and secrets unchanged")
        report.outputs.update(mcp_app_id=app_id,
                              mcp_url=f"https://{app['properties']['configuration']['ingress']['fqdn']}/mcp",
                              mcp_identity_client_id=client)

    def _adopt(self, request, target, gateway, classic, report, apply) -> None:
        """Add the missing callers to an adopted app; every other setting (and every existing caller) stays."""
        app_id, app = request.mcp_app_resource_id, target.adopted_app
        template, env, auth = _mcp_runtime(app, app_id)
        native = self._gateway_identity(gateway) if request.add_mcp_to_gateway else None
        callers = unique_callers([(target.project_principal_id, target.project_client_id),
                                  *([native] if native else []), *classic])
        identities = auth.setdefault("identities", [])
        objects = {str(item.get("object_id", "")).lower() for item in identities}
        clients = {str(item.get("client_id", "")).lower() for item in identities}
        missing = [(object_id, client_id) for object_id, client_id in callers
                   if object_id not in objects and client_id not in clients]
        identities.extend({"object_id": object_id, "client_id": client_id, "scope_keys": [SCOPE_KEY],
                           "allowed_tools": list(READ_ONLY_TOOLS)} for object_id, client_id in missing)
        grants_added = False
        if "value" in env.get("AIFACTORY_PILOT_CONFIG_JSON", {}):
            settings = json.loads(env["AIFACTORY_PILOT_CONFIG_JSON"]["value"])
            grants = settings.setdefault("auth", {}).setdefault("grants", [])
            granted = {str(item.get("object_id", "")).lower() for item in grants}
            for object_id, _ in callers:
                if object_id not in granted:
                    grants.append({"object_id": object_id, "scopes": [SCOPE_KEY], "permissions": ["factory.read"]})
                    grants_added = True
            env["AIFACTORY_PILOT_CONFIG_JSON"]["value"] = json.dumps(settings, separators=(",", ":"))
        fqdn = app["properties"]["configuration"]["ingress"]["fqdn"]
        report.outputs.update(mcp_app_id=app_id, mcp_url=f"https://{fqdn}/mcp")
        if not (missing or grants_added):
            report.add(app_id, "unchanged", "adopted; every caller is present")
            return
        detail = "adopted; add callers " + ", ".join(object_id for object_id, _ in missing) if missing else "adopted; add factory.read grants"
        if not apply:
            report.add(app_id, "update", detail)
            return
        env["AIFACTORY_APPLICATION_AUTH_JSON"]["value"] = json.dumps(auth, separators=(",", ":"))
        # A new revision needs a new suffix; reusing the current one is rejected.
        seed = f"{app['properties'].get('latestRevisionName', '')}|{json.dumps(callers)}"
        template["revisionSuffix"] = "callers-" + hashlib.sha256(seed.encode("utf-8")).hexdigest()[:8]
        self.session.arm("PATCH", app_id, {"properties": {"template": template}}, api_version=APP_API)
        current = _wait(self.session, app_id, APP_API, self.sleep)
        report.add(app_id, "updated", detail)
        report.outputs["mcp_url"] = f"https://{current['properties']['configuration']['ingress']['fqdn']}/mcp"

    def apim_parameters(self, request: IntegrationRequest) -> dict:
        """apim-mcp-server.bicep parameters for the AI gateway pipeline's APIM (GET only; the pipeline deploys)."""
        decision = decide_apim(request)
        if not decision.act:
            return {"mode": "skipped", "reason": decision.reason, "mutations": False}
        apim = _optional(self.session, request.apim_id, APIM_API)
        if apim is None:
            raise ValueError(f"addAIFactoryMCP2APIM: {request.apim_id} does not exist.")
        principal = str((apim.get("identity") or {}).get("principalId") or "").lower()
        if not GUID.fullmatch(principal):
            raise ValueError(f"{request.apim_id} has no system-assigned managed identity to call the MCP with.")
        app_id = request.mcp_app_resource_id or names(request)["app_id"]
        app = _optional(self.session, app_id, APP_API)
        if app is None:
            raise ValueError(f"The AI Factory MCP {app_id} does not exist yet: run the project001 Dev pipeline "
                             "with enableAIFactoryMCP=true first.")
        _, _, auth = _mcp_runtime(app, app_id)
        audience = str(auth.get("audience", "")).lower()
        if request.entra_app_id and audience != request.entra_app_id:
            raise ValueError(f"{app_id} accepts tokens for another audience than aifactoryMcpEntraAppId.")
        if not GUID.fullmatch(audience):
            raise ValueError(f"{app_id} has no MCP app registration audience.")
        if principal not in {str(item.get("object_id", "")).lower() for item in auth.get("identities") or []}:
            raise ValueError(f"The AI Factory MCP does not accept the APIM managed identity {principal} yet: run the "
                             "project001 Dev pipeline with addAIFactoryMCP2APIM=true first.")
        fqdn = (((app.get("properties") or {}).get("configuration") or {}).get("ingress") or {}).get("fqdn")
        if not fqdn:
            raise ValueError(f"{app_id} has no ingress FQDN.")
        # Keep an operator's suspension of the client key across redeploys; a new subscription starts active.
        subscription = _optional(self.session, f"{request.apim_id}/subscriptions/{APIM_MCP_CLIENT_SUBSCRIPTION}", APIM_API)
        values = {"apimServiceName": request.apim_service_name, "mcpServerName": APIM_MCP_SERVER,
                  "displayName": DISPLAY_NAME, "mcpDescription": READ_ONLY_DESCRIPTION,
                  "mcpServerBaseUrl": f"https://{fqdn}", "mcpEntraAppId": audience,
                  "clientSubscriptionName": APIM_MCP_CLIENT_SUBSCRIPTION,
                  "clientSubscriptionState": ((subscription or {}).get("properties") or {}).get("state") or "active"}
        segments = request.apim_id.split("/")  # /subscriptions/<sub>/resourceGroups/<rg>/providers/...
        return {
            "mode": "parameters", "apim_id": request.apim_id, "mcp_app_id": app_id, "mutations": False,
            "apim_subscription_id": segments[2], "apim_resource_group": segments[4],
            "prerequisites": [_app_role_prerequisite(replace(request, entra_app_id=audience), principal,
                                                     f"the APIM managed identity {principal} ({request.apim_id})")],
            "parameters": {
                "$schema": "https://schema.management.azure.com/schemas/2019-04-01/deploymentParameters.json#",
                "contentVersion": "1.0.0.0", "parameters": {key: {"value": value} for key, value in values.items()}},
        }

    def _registries(self, request) -> dict[str, str]:
        servers = {IMAGE.fullmatch(image)["server"] for image in (request.mcp_image, request.api_image)}
        if request.registry_resource_ids:
            registries = []
            pattern = (rf"/subscriptions/{re.escape(request.subscription_id)}/resourceGroups/[^/?#\\]+"
                       r"/providers/Microsoft.ContainerRegistry/registries/[A-Za-z0-9]+")
            for resource_id in request.registry_resource_ids:
                if not re.fullmatch(pattern, resource_id, re.IGNORECASE):
                    raise ValueError("Approved registry IDs must identify registries in the project subscription.")
                registry = self.session.arm("GET", resource_id, api_version=REGISTRY_API)
                if str(registry.get("id", "")).lower() != resource_id.lower():
                    raise ValueError("Registry metadata differs from the approved resource ID.")
                registries.append(registry)
        elif request.deployment_mode == "update":
            raise ValueError("Update requires approved registry resource IDs (--registry-resource-id); "
                             "subscription-wide registry discovery is reserved for full/bootstrap.")
        else:
            registries = self.session.pages(f"{ARM}/subscriptions/{request.subscription_id}/providers/"
                                            f"Microsoft.ContainerRegistry/registries?api-version={REGISTRY_API}")
        found = {item["properties"]["loginServer"].lower(): item["id"] for item in registries}
        if request.registry_resource_ids and (len(found) != len(registries) or set(found) != servers):
            raise ValueError("Approved registry resource IDs must match exactly the configured image servers.")
        missing = sorted(server for server in servers if server not in found)
        if missing:
            raise ValueError("MCP images must come from a registry in the project subscription; not found: " + ", ".join(missing))
        return {server: found[server] for server in sorted(servers)}

    def _api_key(self, app_id: str) -> str:
        values = self.session.arm("POST", f"{app_id}/listSecrets", api_version=APP_API).get("value", [])
        existing = next((item.get("value") for item in values if item.get("name") == API_KEY_SECRET), "")
        return existing or self.token()

    def _register(self, request, target, resource_names, gateway, report, apply) -> None:
        gateway_id = resource_names["gateway_id"]
        server_id = f"{gateway_id}/workspaces/default/toolServers/{resource_names['tool_server']}"
        if not apply and gateway is None:
            report.add(server_id, "create", "after the gateway and MCP exist")
            return
        if not (gateway.get("properties", {}).get("virtualNetworkConfiguration") or {}).get("subnetResourceId"):
            raise ValueError("Registering the private MCP requires AI Gateway outbound VNet integration; "
                             "set aiGatewaySkuOutboundSubnetId (delegated to Microsoft.Web/serverFarms, /27 or larger).")
        url = report.outputs.get("mcp_url") or ""
        desired = tool_server_body(request.entra_app_id, url)
        current = _optional(self.session, server_id, GATEWAY_API)
        if current is not None and MARKER not in current.get("properties", {}).get("description", ""):
            raise ValueError(f"{server_id} exists but is not owned by this integration; refusing to modify it.")
        principal = gateway["identity"]["principalId"].lower()
        report.prerequisites.append(
            _app_role_prerequisite(request, principal, f"the AI Gateway managed identity {principal}")
            + " Then grant callers the 'AI Gateway Tools User' role on the tool server.")
        if current is not None and _same_server(current, desired):
            report.add(server_id, "unchanged")
        else:
            if apply:
                self.session.arm("PUT", server_id, desired, api_version=GATEWAY_API)
            report.add(server_id, ("updated" if current else "created") if apply else ("update" if current else "create"))
        report.outputs["tool_server_url"] = (
            f"{gateway.get('properties', {}).get('gatewayUrl', '').rstrip('/')}/default/toolservers/{resource_names['tool_server']}/mcp")


def app_role_command(request: IntegrationRequest, principal_id: str) -> str:
    """The admin-run Graph deployment that assigns REQUIRED_ROLE to one caller (run from the accelerator root)."""
    return (f"az deployment group create --subscription {request.subscription_id} --resource-group {request.resource_group} "
            f"--name aifactory-mcp-app-role-{principal_id[:8]} --template-file {APP_ROLE_TEMPLATE} "
            f"--parameters mcpEntraAppId={request.entra_app_id} callerPrincipalId={principal_id}")


def _app_role_prerequisite(request: IntegrationRequest, principal_id: str, holder: str) -> str:
    return (f"One-time Entra admin consent (the pipeline never writes Microsoft Graph): assign app role {REQUIRED_ROLE} "
            f"of the MCP app registration {request.entra_app_id} to {holder}. An Entra admin with "
            "AppRoleAssignment.ReadWrite.All and Application.Read.All runs, from the accelerator root, once per caller: "
            f"{app_role_command(request, principal_id)}")


def tool_server_body(entra_app_id: str, mcp_url: str) -> dict:
    return {"properties": {
        "type": "mcp", "accessState": "active", "blocked": [],
        "allowList": [f"{NAMESPACE}_{tool}" for tool in READ_ONLY_TOOLS],
        "displayName": f"{DISPLAY_NAME} (project001 Dev)",
        "description": f"{READ_ONLY_DESCRIPTION} {MARKER}",
        "endpoints": [{"kind": "mcp", "namespace": NAMESPACE, "required": True,
                       "credentials": {"type": "managedIdentity", "managedIdentity": {"resource": entra_app_id}},
                       "mcp": {"transport": "streamableHttp", "url": mcp_url}}],
    }}


def _same_server(current: dict, desired: dict) -> bool:
    props, wanted = current.get("properties", {}), desired["properties"]
    endpoints = props.get("endpoints")
    if not isinstance(endpoints, list) or len(endpoints) != 1 or not isinstance(endpoints[0], dict):
        return False
    return (all(props.get(key) == wanted[key] for key in ("type", "allowList", "accessState", "blocked"))
            and all(endpoints[0].get(key) == value for key, value in wanted["endpoints"][0].items()))


def _contains_expected(current, expected) -> bool:
    if isinstance(expected, dict):
        return isinstance(current, dict) and all(_contains_expected(current.get(key), value)
                                                  for key, value in expected.items())
    if isinstance(expected, list):
        return (isinstance(current, list) and len(current) == len(expected)
                and all(_contains_expected(left, right) for left, right in zip(current, expected)))
    return current == expected


def runtime_settings(request: IntegrationRequest, target: ProjectTarget, identity_client_id: str,
                     callers: list[tuple[str, str]]) -> dict:
    """The MCP image's read-only agent Settings document (no secrets)."""
    return {
        "location": target.location,
        "scopes": {SCOPE_KEY: {"tenant_id": request.tenant_id, "subscription_id": request.subscription_id,
                               "resource_group": request.resource_group, "factory": request.factory_key,
                               "project": PROJECT_NUMBER, "environment": ENVIRONMENT}},
        "azure": {
            "foundry_account": target.account_name, "foundry_project": target.project_name,
            "project_endpoint": target.project_endpoint,
            "openai_endpoint": f"https://{target.account_name}.openai.azure.com/openai/v1",
            "model_deployment": target.chat["name"], "model_name": target.chat["model"],
            "model_version": target.chat["version"], "model_sku": target.chat["sku"],
            "model_capacity": target.chat["capacity"], "embedding_deployment": target.embedding,
            "search_endpoint": f"https://{target.search_name}.search.windows.net",
            "search_index": "enterprise-scale-ai-factory-v1",
            "storage_endpoint": f"https://{target.storage_name}.blob.core.windows.net",
            "storage_container": "aifactory-agent", "credential": "managed_identity",
            "managed_identity_client_id": identity_client_id,
            **({"application_insights_name": target.insights_name} if target.insights_name else {}),
        },
        "knowledge": {"top_k": 3, "repository_root": "/opt/repository",
                      "source_base_url": "https://github.com/jostrm/azure-enterprise-scale-ml/blob/main",
                      "includes": list(KNOWLEDGE_INCLUDES), "excludes": list(KNOWLEDGE_EXCLUDES)},
        "factory": {"api_url": "http://127.0.0.1:8765", "folder": "/state/azurefactory", "writes_enabled": False,
                    "allowed_write_environments": [ENVIRONMENT]},
        "actions": {"enabled_skills": []}, "costs": {}, "workloads": {},
        "auth": {"client_id": request.entra_app_id, "audience": request.entra_app_id,
                 "grants": [{"object_id": object_id, "scopes": [SCOPE_KEY], "permissions": ["factory.read"]}
                            for object_id, _ in callers]},
    }


def application_auth(request: IntegrationRequest, callers: list[tuple[str, str]]) -> dict:
    return {"audience": request.entra_app_id, "required_role": REQUIRED_ROLE,
            "identities": [{"object_id": object_id, "client_id": client_id, "scope_keys": [SCOPE_KEY],
                            "allowed_tools": list(READ_ONLY_TOOLS)} for object_id, client_id in callers]}


def unique_callers(callers: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """The MCP refuses duplicate object or client IDs, so each identity is listed once (first wins)."""
    objects, clients, unique = set(), set(), []
    for object_id, client_id in callers:
        if object_id not in objects and client_id not in clients:
            objects.add(object_id)
            clients.add(client_id)
            unique.append((object_id, client_id))
    return unique


def mcp_app_body(request: IntegrationRequest, target: ProjectTarget, resource_names: dict, identity_id: str,
                 identity_client_id: str, registries: dict[str, str], gateway_identities: list[tuple[str, str]],
                 api_key: str) -> dict:
    callers = unique_callers([(target.project_principal_id, target.project_client_id), *gateway_identities])
    app_name = resource_names["app_id"].rsplit("/", 1)[1]
    secret = {"name": "AIFACTORY_API_KEY", "secretRef": API_KEY_SECRET}
    resources = {"cpu": 0.5, "memory": "1Gi"}
    probe = {"httpGet": {"path": "/health/live", "port": 8080, "scheme": "HTTP"}, "periodSeconds": 10, "timeoutSeconds": 3}
    return {
        "location": target.location, "tags": dict(OWNER_TAGS),
        "identity": {"type": "UserAssigned", "userAssignedIdentities": {identity_id: {}}},
        "properties": {
            "environmentId": target.environment_id,
            "configuration": {
                "activeRevisionsMode": "Single",
                "ingress": {"external": True, "targetPort": 8080, "transport": "auto", "allowInsecure": False},
                "registries": [{"server": server, "identity": identity_id} for server in registries],
                "secrets": [{"name": API_KEY_SECRET, "value": api_key}],
            },
            "template": {
                "containers": [
                    {"name": "mcp", "image": request.mcp_image, "resources": resources, "env": [
                        {"name": "AIFACTORY_PILOT_CONFIG_JSON",
                         "value": json.dumps(runtime_settings(request, target, identity_client_id, callers), separators=(",", ":"))},
                        {"name": "AIFACTORY_APPLICATION_AUTH_JSON",
                         "value": json.dumps(application_auth(request, callers), separators=(",", ":"))},
                        {"name": "AIFACTORY_MCP_SCOPE", "value": SCOPE_KEY},
                        {"name": "AIFACTORY_MCP_RESOURCE_URL", "value": f"https://{app_name}.{target.environment_domain}/mcp"},
                        {"name": "AZURE_CLIENT_ID", "value": identity_client_id},
                        secret, {"name": "PYTHONUNBUFFERED", "value": "1"},
                    ], "probes": [
                        {**probe, "type": "Liveness", "initialDelaySeconds": 10, "failureThreshold": 3},
                        {**probe, "type": "Readiness", "initialDelaySeconds": 5, "failureThreshold": 6,
                         "httpGet": {**probe["httpGet"], "path": "/health/ready"}},
                        {**probe, "type": "Startup", "initialDelaySeconds": 2, "failureThreshold": 30},
                    ]},
                    {"name": "factory-api", "image": request.api_image, "resources": resources,
                     "env": [secret, {"name": "PYTHONUNBUFFERED", "value": "1"}]},
                ],
                "scale": {"minReplicas": 1, "maxReplicas": 1},
            },
        },
    }
