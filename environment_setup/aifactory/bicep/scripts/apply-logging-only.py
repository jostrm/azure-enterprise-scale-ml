#!/usr/bin/env python3
"""Apply the logging settings to a factory or project that already exists, without redeploying it.

    plan  (default) reads Azure and prints what would change; writes nothing
    apply makes exactly those changes, then plans again: anything left over fails the run

One engine for every route: the infra-project-logging pipelines (GitHub Actions, Azure DevOps) and the Factory API.
What it does, for the resource groups in --scope:

- the workspace: creates the ESAF hub workspace when an external hub is configured, sets the retention
- existing diagnostic settings that send to a workspace of this factory: same setting, new workspace. They are found by
  their destination, never by name, because older releases used other names (diag-to-law-cmn, default)
- resources without an ESAF setting: created with the accelerator's own modules (modules/diagnostics)
- data collection rules of the VMs (dcr-*)

It never deletes a setting, never touches one that Azure Policy or a person sends elsewhere, never changes a workspace
given through hubLogAnalyticsWorkspaceId, and shortens a retention only with --allow-shorter-retention, because Azure
then deletes the older logs. What it cannot move is listed as "manual".

Permissions: Reader, Monitoring Contributor and Log Analytics Contributor on the groups in scope and on the workspace.
Requires Python 3.10+ and a signed-in Azure CLI with Bicep. See ../modules/diagnostics/readme.md.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
BICEP = SCRIPTS.parent


def _load(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / file)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


logging_settings = _load("aifactory_logging_settings", "logging-settings.py")
dashboards = _load("aifactory_dashboards_only", "deploy-dashboards-only.py")  # configuration, runner and CI output

HUB_TEMPLATE = "modules/monitoring/hubLogAnalyticsWorkspace.bicep"
WORKSPACE_API, SETTINGS_API, RULE_API = "2023-09-01", "2021-05-01-preview", "2023-03-11"
WORKSPACE_TYPE = "microsoft.operationalinsights/workspaces"
RULE_TYPE = "microsoft.insights/datacollectionrules"
SCOPES = ("project", "common", "factory")
CHANGES = ("create-hub", "retention", "move", "create")
STORAGE_SERVICES = ("blobServices", "fileServices", "queueServices", "tableServices")
AI_SWITCHES = {"openai": "skipDiagAOAI", "aiservices": "skipDiagAIServices", "formrecognizer": "skipDiagDocIntelligence",
               "contentsafety": "skipDiagContentSafety", "speechservices": "skipDiagSpeech",
               "computervision": "skipDiagVision", "customvision.training": "skipDiagVision"}
AI_SWITCH_DEFAULTS = {"skipDiagContentSafety": "true", "skipDiagSpeech": "true", "skipDiagVision": "true"}
# Not reached by a diagnostic setting: reported when the workspace changes, never silently left behind.
MANUAL = {
    "microsoft.insights/components": "Application Insights keeps its workspace; change it on the component or redeploy the project.",
    "microsoft.app/managedenvironments": "A Container Apps environment has its log workspace built in; redeploy it to move the app logs.",
}


class LoggingError(RuntimeError):
    """Expected, readable failure."""


@dataclass(frozen=True)
class Service:
    """How ESAF logs one resource type: its diagnostics module, or None when only an existing setting can be moved."""
    module: str | None
    name_parameter: str = ""
    workspace_parameter: str = "logAnalyticsWorkspaceId"
    level: bool = True
    switch: str = ""
    extra: tuple = ()
    computed: tuple = ()


def _module(name: str, parameter: str, **options) -> Service:
    options.setdefault("extra", ("diagnosticSettingLevel",))
    return Service(f"modules/diagnostics/{name}Diagnostics.bicep", parameter, **options)


SERVICES = {
    "microsoft.keyvault/vaults": _module("keyVault", "keyVaultName"),
    "microsoft.containerregistry/registries": _module("containerRegistry", "containerRegistryName", switch="skipDiagACR"),
    "microsoft.search/searchservices": _module("aiSearch", "searchServiceName", switch="skipDiagAISearch"),
    "microsoft.cognitiveservices/accounts": _module("cognitiveServices", "cognitiveServiceName"),
    "microsoft.machinelearningservices/workspaces": _module("azureMachineLearning", "machineLearningWorkspaceName"),
    "microsoft.documentdb/databaseaccounts": _module("cosmosDb", "cosmosDbAccountName"),
    "microsoft.datafactory/factories": _module("dataFactory", "dataFactoryName"),
    "microsoft.eventhub/namespaces": _module("eventHub", "eventHubNamespaceName"),
    "microsoft.dbforpostgresql/flexibleservers": _module("postgresql", "postgresqlServerName"),
    "microsoft.cache/redis": _module("redisCache", "redisCacheName"),
    "microsoft.storage/storageaccounts": _module("storageAccount", "storageAccountName"),
    "microsoft.app/containerapps": _module("containerApps", "containerAppName"),
    "microsoft.web/sites": _module("webApps", "webAppName"),
    "functionapp": _module("functionApps", "functionAppName"),
    "microsoft.containerservice/managedclusters": Service(
        "modules/diagnostics/aksDiagnostics.bicep", "name", "logAnalyticsWorkspaceResourceId", level=False,
        extra=("enableLoadBalancerDiagnostics",), computed=("nodeResourceGroup",)),
    "microsoft.network/loadbalancers": _module("loadBalancer", "loadBalancerName", level=False, extra=()),
    "microsoft.apimanagement/service": Service("esml-common/ai-gateway/apim/apim-diagnostics.bicep", "apimServiceName",
                                               level=False, switch="skipDiagAPIM"),
    # ESAF writes these settings only while it creates the resource, so an existing one can be moved, not added.
    "microsoft.databricks/workspaces": Service(None),
    "microsoft.botservice/botservices": Service(None),
    "microsoft.logic/workflows": Service(None),
}


@dataclass(frozen=True)
class Action:
    kind: str  # create-hub, retention, move, create | keep, skip, manual
    resource: str
    reason: str
    setting: str = ""
    payload: dict = field(default_factory=dict, compare=False, repr=False)


@dataclass(frozen=True)
class Request:
    config: object
    tenant: str
    values: dict
    settings: dict
    scope: str
    notices: list
    differs_from_file: list
    allow_shorter_retention: bool = False

    @property
    def subscription(self) -> str:
        return self.config.current_subscription

    @property
    def hub_logging(self) -> bool:
        return self.settings["enableHubLoggingWorkspace"] == "true"


@dataclass
class Plan:
    request: Request
    target: str
    groups: list
    actions: list

    @property
    def changes(self) -> list:
        return [a for a in self.actions if a.kind in CHANGES]

    def as_dict(self) -> dict:
        kinds = (*CHANGES, "keep", "skip", "manual")
        return {"contract_version": 1, "scope": self.request.scope, "environment": self.request.config.current_environment,
                "target_workspace_id": self.target, "resource_groups": self.groups, "settings": self.request.settings,
                "settings_that_differ_from_the_file": self.request.differs_from_file, "notices": self.request.notices,
                "counts": {k: sum(a.kind == k for a in self.actions) for k in kinds},
                "actions": [{k: v for k, v in asdict(a).items() if k != "payload"} for a in self.actions]}


# ---------------------------------------------------------------- request

def _text(value: object) -> str:
    return str(value).lower() if isinstance(value, bool) else "" if value is None else str(value)


def request_from(document: dict, environment: str, project: str, *, scope: str = "project", overrides: dict | None = None,
                 allow_shorter_retention: bool = False) -> Request:
    """The settings of variables.json, with explicit overrides, checked by the pipelines' own logging-settings.py."""
    if scope not in SCOPES:
        raise LoggingError(f"scope must be one of {', '.join(SCOPES)}.")
    overrides = {k: _text(v) for k, v in (overrides or {}).items() if _text(v) != ""}
    unknown = sorted(set(overrides) - set(logging_settings.SETTINGS))
    if unknown:
        raise LoggingError(f"Only logging settings can be given here, not {', '.join(unknown)}.")
    try:
        values, config, tenant = dashboards.configuration(document, environment, project)
    except ValueError as error:
        raise LoggingError(str(error)) from None
    from_file = {k: _text(v) for k, v in values.items()}
    saved, _, _, _ = logging_settings.normalize(from_file)
    settings, notices, warnings, errors = logging_settings.normalize({**from_file, **overrides})
    if errors:
        raise LoggingError(" ".join(errors))
    # This engine is the rewrite that updateDiagnosticSettings asks a full deployment for.
    notices = [n for n in notices if not n.startswith("updateDiagnosticSettings")] + warnings
    differs = sorted(k for k in overrides if settings[k] != saved[k])
    if differs:
        notices.append(f"Save {', '.join(differs)} in variables.json too: the next full deployment uses the file.")
    return Request(config, tenant, values, settings, scope, notices, differs, allow_shorter_retention)


# ---------------------------------------------------------------- plan

def _same(left: str, right: str) -> bool:
    return (left or "").lower() == (right or "").lower()


def _hub_parameters(request: Request, target: str) -> dict:
    """What 13-rgLevel.bicep gives the hub workspace: retention, tags and the core team as readers (not with personas)."""
    values = request.values
    try:
        tags = values.get("tags") if isinstance(values.get("tags"), dict) else json.loads(_text(values.get("tags")) or "{}")
    except ValueError:
        tags = {}
    team = [] if tags.get("AIF-Persona-Access") == "groups-v1" else re.split(r"[,;\s]+", _text(values.get("technical_admins_ad_object_id")).lower())
    return {"name": target.split("/")[-1], "location": request.config.location, "tags": tags,
            "retentionInDays": int(request.settings["logAnalyticsRetentionDays"]),
            "readerObjectIds": sorted({i for i in team if re.fullmatch(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}", i)})}


def _group_of(resource_id: str) -> str:
    return "/".join(resource_id.split("/")[:5])


def _groups(request: Request, azure) -> list:
    config = request.config
    project = config.current_project_resource_group
    if request.scope == "project":
        return [project]
    common = config.common_resource_group(config.current_environment)
    if request.scope == "common":
        return [common]
    marker = f"project{config.current_project_number}"
    head, tail = project.split(marker, 1)
    pattern = re.compile(re.escape(head) + r"project\d{3}" + re.escape(tail), re.I)
    return [common, *sorted(n for n in azure.group_names(request.subscription) if pattern.fullmatch(n))]


def _common_workspace(request: Request, azure, subscription: str, environment: str) -> dict:
    group = request.config.common_resource_group(environment)
    found = [r for r in azure.resources(subscription, group)
             if r["type"].lower() == WORKSPACE_TYPE and r["name"].lower().startswith("la-cmn-")]
    if len(found) != 1:
        raise LoggingError(f"Expected one common Log Analytics workspace (la-cmn-*) in {group}, found {len(found)}. "
                           "Run the common pipeline of that environment first.")
    return found[0]


def _hub(request: Request, azure, own: dict) -> tuple[str, dict | None, bool]:
    """(target workspace ID, the workspace, ESAF may change it). Same order as modules/common/logging.bicep."""
    settings, values, config = request.settings, request.values, request.config
    if not request.hub_logging:
        return own["id"], own, True
    if settings["hubLogAnalyticsWorkspaceId"]:
        target = settings["hubLogAnalyticsWorkspaceId"]
        workspace = azure.get(target, WORKSPACE_API)
        if not workspace:
            raise LoggingError(f"hubLogAnalyticsWorkspaceId {target} does not exist, or this identity cannot read it.")
        return target, workspace, False
    mode = logging_settings.hub_mode({k: _text(v) for k, v in {**values, **settings}.items()})
    if mode == "externalHub":
        group = _text(values["privDnsResourceGroup_param"]).replace("<network_env>", _text(values.get("network_env")))
        target = (f"/subscriptions/{values['privDnsSubscription_param']}/resourceGroups/{group}/providers/"
                  f"Microsoft.OperationalInsights/workspaces/la-esaf-hub-{config.location_suffix}")
        return target, azure.get(target, WORKSPACE_API), True
    if mode == "ownHub" and config.current_environment != "dev":
        hub = _common_workspace(request, azure, config.subscriptions["dev"], "dev")
        return hub["id"], hub, True
    return own["id"], own, True


def _retention(request: Request, workspace_id: str, current: int) -> Action | None:
    wanted = int(request.settings["logAnalyticsRetentionDays"])
    if current == wanted:
        return Action("keep", workspace_id, f"Keeps logs {wanted} days.")
    text = f"Retention {current} -> {wanted} days."
    if request.scope == "project":
        return Action("manual", workspace_id, text + " The workspace is shared: use scope common or factory.")
    if wanted < current and not request.allow_shorter_retention:
        return Action("manual", workspace_id, text + " Azure deletes the older logs, so a shorter retention needs an explicit yes.")
    return Action("retention", workspace_id, text, payload={"properties": {"retentionInDays": wanted}})


def _clean(properties: dict, target: str) -> dict:
    """The setting as it is, with another workspace. Read-only and empty fields don't survive a PUT."""
    def rows(items):
        return [{k: v for k, v in row.items() if v is not None and k != "retentionPolicy"} for row in items or []]
    kept = {k: v for k, v in properties.items() if v not in (None, "", []) and k not in ("logs", "metrics")}
    return {**kept, "workspaceId": target, "logs": rows(properties.get("logs")), "metrics": rows(properties.get("metrics"))}


def _service(resource: dict) -> tuple[Service | None, str, dict]:
    kind, flavour = resource["type"].lower(), _text(resource.get("kind")).lower()
    service, switch, extra = SERVICES.get(kind), "", {}
    if kind == "microsoft.web/sites" and "functionapp" in flavour:
        service = SERVICES["functionapp"]
        extra = {"isLogicAppStandard": True} if "workflowapp" in flavour else {}
    elif kind == "microsoft.cognitiveservices/accounts":
        switch = AI_SWITCHES.get(flavour, "")
        extra = {"includeAzureOpenAIUsageTelemetry": True} if flavour == "openai" else {}
    elif kind == "microsoft.network/loadbalancers" and resource["name"].lower() != "kubernetes":
        service = None  # ESAF logs the outbound load balancer of AKS only
    return service, switch or (service.switch if service else ""), extra


def _diagnostics(request: Request, azure, resource: dict, target: str, ours) -> list:
    service, switch, extra = _service(resource)
    if service is None:
        return []
    places = [resource["id"]]
    if resource["type"].lower() == "microsoft.storage/storageaccounts":
        places += [f"{resource['id']}/{name}/default" for name in STORAGE_SERVICES]
    result, logged = [], False
    for place in places:
        existing = azure.diagnostics(place)
        at_target = [s["name"] for s in existing if _same(s["properties"].get("workspaceId"), target)]
        old = [s for s in existing if not _same(s["properties"].get("workspaceId"), target)
               and ours(s["properties"].get("workspaceId"))]
        logged = logged or bool(at_target or old)
        if at_target and old:
            result.append(Action("manual", place, f"{at_target[0]} already sends to the target workspace, so Azure refuses a second "
                                                  f"setting. Remove {', '.join(s['name'] for s in old)} if you no longer need it."))
        elif at_target:
            result.append(Action("keep", place, "Already sends to the target workspace.", at_target[0]))
        elif len(old) > 1:
            result.append(Action("manual", place, f"{len(old)} settings send to this factory ({', '.join(s['name'] for s in old)}): "
                                                  "Azure accepts only one of them on the target workspace."))
        elif old:
            result.append(Action("move", place, f"{old[0]['properties']['workspaceId'].split('/')[-1]} -> {target.split('/')[-1]}",
                                 old[0]["name"], _clean(old[0]["properties"], target)))
    if logged:
        return result
    skipped = request.settings.get(switch) or _text(request.values.get(switch)) or AI_SWITCH_DEFAULTS.get(switch, "false")
    if switch and skipped.lower() == "true":
        return [Action("skip", resource["id"], f"{switch} is true.")]
    if service.module is None:
        return [Action("manual", resource["id"], "Has no ESAF setting, and ESAF adds one only while it creates this resource.")]
    parameters = {service.name_parameter: resource["name"], service.workspace_parameter: target, **extra}
    if service.level:
        level = _text(request.values.get("diagnosticSettingLevel"))
        parameters["diagnosticSettingLevel"] = level if level in ("gold", "silver", "bronze") else "silver"
    if "nodeResourceGroup" in service.computed:
        parameters |= {"nodeResourceGroup": resource["nodeResourceGroup"], "enableLoadBalancerDiagnostics": False}
    return [Action("create", resource["id"], "Has no ESAF setting yet.", payload={"template": service.module, "parameters": parameters})]


def _rule(azure, resource: dict, target: str, location: str, ours) -> list:
    if not resource["name"].lower().startswith("dcr-"):
        return []
    rule = azure.get(resource["id"], RULE_API)
    properties = rule["properties"]
    destinations = (properties.get("destinations") or {}).get("logAnalytics") or []
    moving = [d for d in destinations if ours(d.get("workspaceResourceId")) and not _same(d["workspaceResourceId"], target)]
    if not moving:
        return []
    if not _same(rule["location"], location):
        return [Action("manual", resource["id"], "The rule is in another region than the target workspace; Azure requires the same region. "
                                                 "Run the full deployment, which creates it there.")]
    changed = [{"name": d["name"], "workspaceResourceId": target if d in moving else d["workspaceResourceId"]} for d in destinations]
    body = {k: rule[k] for k in ("location", "tags", "kind", "identity") if rule.get(k)}
    body["properties"] = {k: v for k, v in properties.items()
                          if k in ("description", "dataSources", "dataFlows", "streamDeclarations", "dataCollectionEndpointId")}
    body["properties"]["destinations"] = {**properties["destinations"], "logAnalytics": changed}
    return [Action("move", resource["id"], f"VM monitoring -> {target.split('/')[-1]}", payload=body)]


def build_plan(request: Request, azure) -> Plan:
    config, subscription = request.config, request.subscription
    own = _common_workspace(request, azure, subscription, config.current_environment)
    target, workspace, ours_to_change = _hub(request, azure, own)
    known = {own["id"].lower(), target.lower(), request.settings["hubLogAnalyticsWorkspaceId"].lower()} - {""}

    def ours(workspace_id) -> bool:
        value = (workspace_id or "").lower()
        return value in known or value.split("/")[-1].startswith(("la-esaf-hub-", "la-cmn-"))

    actions = []
    if workspace is None:
        if request.scope == "project":
            raise LoggingError(f"The hub workspace {target} does not exist yet. Run scope common or factory first.")
        actions.append(Action("create-hub", target, "The hub workspace of this factory does not exist yet.", payload={
            "template": HUB_TEMPLATE, "parameters": _hub_parameters(request, target)}))
    for item in {w["id"].lower(): w for w in (own, workspace if ours_to_change else None) if w}.values():
        current = azure.get(item["id"], WORKSPACE_API)["properties"].get("retentionInDays")
        actions.append(_retention(request, item["id"], current))
    location = (workspace or {}).get("location") or config.location

    groups = _groups(request, azure)
    with ThreadPoolExecutor(8) as pool:
        found = [r for rows in pool.map(lambda g: azure.resources(subscription, g), groups) for r in rows]
        clusters = [r for r in found if r["type"].lower() == "microsoft.containerservice/managedclusters"]
        for cluster, detail in zip(clusters, pool.map(lambda c: azure.get(c["id"], "2024-09-01"), clusters)):
            cluster["nodeResourceGroup"] = detail["properties"]["nodeResourceGroup"]
        for rows in pool.map(lambda c: azure.resources(subscription, c["nodeResourceGroup"]), clusters):
            found += [r for r in rows if r["type"].lower() == "microsoft.network/loadbalancers"]
        unique = sorted({r["id"].lower(): r for r in found}.values(), key=lambda r: r["id"].lower())

        def one(resource: dict) -> list:
            kind = resource["type"].lower()
            if kind == RULE_TYPE:
                return _rule(azure, resource, target, location, ours)
            if kind in MANUAL:
                return [] if _same(target, own["id"]) else [Action("manual", resource["id"], MANUAL[kind])]
            return _diagnostics(request, azure, resource, target, ours)
        actions += [a for rows in pool.map(one, unique) for a in rows]
    return Plan(request, target, groups, actions)


# ---------------------------------------------------------------- apply

def apply_plan(plan: Plan, azure) -> list:
    """Make the planned changes. Returns one line per failure; one failure never stops the others."""
    def run(action: Action) -> str | None:
        try:
            if action.kind == "retention":
                azure.patch(action.resource, WORKSPACE_API, action.payload)
            elif action.kind in ("create", "create-hub"):
                azure.deploy(_group_of(action.resource), action.payload["template"], action.payload["parameters"])
            elif action.setting:
                azure.put_setting(action.resource, action.setting, action.payload)
            else:
                azure.put(action.resource, RULE_API, action.payload)
        except LoggingError as error:
            return f"{action.kind} {action.resource}: {error}"
        return None
    first = [a for a in plan.changes if a.kind == "create-hub"]
    failures = [f for f in map(run, first) if f]
    if failures:
        return failures  # nothing can move to a workspace that does not exist
    with ThreadPoolExecutor(6) as pool:
        return [f for f in pool.map(run, [a for a in plan.changes if a not in first]) if f]


class AzureCli:
    """Azure behind the engine's port: ARM with the CLI's own token, and Bicep modules through the CLI."""

    def __init__(self, subscription: str, tenant: str):
        self._az = shutil.which("az")
        if not self._az:
            raise LoggingError("Azure CLI is required.")
        account = json.loads(self._cli("account", "show", "--subscription", subscription, "--output", "json"))
        if not _same(account["id"], subscription) or not _same(account["tenantId"], tenant):
            raise LoggingError("The signed-in Azure account does not match the tenant and subscription in variables.json.")
        self._subscription = subscription
        self._token = json.loads(self._cli("account", "get-access-token", "--subscription", subscription, "--output", "json"))["accessToken"]

    def _cli(self, *args: str) -> str:
        result = subprocess.run([self._az, *args, "--only-show-errors"], capture_output=True, text=True, encoding="utf-8", errors="replace")
        if result.returncode:
            raise LoggingError(self._short(result.stderr))
        return result.stdout

    @staticmethod
    def _short(text: str) -> str:
        codes = re.findall(r'"?(?:code|Code)"?:\s*"?([A-Za-z]+)', text)
        messages = re.findall(r'"message":\s*"([^"]{1,300})', text)
        return " ".join([*codes[-1:], *messages[-1:]]) or text.strip()[-300:] or "Azure command failed."

    def _arm(self, method: str, path: str, api: str, body: dict | None = None) -> dict | None:
        url = path if path.startswith("https://management.azure.com/") else f"https://management.azure.com{path}"
        url += ("&" if "?" in url else "?") + f"api-version={api}" if "api-version=" not in url else ""
        for attempt in range(5):
            call = urllib.request.Request(url.replace(" ", "%20"), method=method, data=json.dumps(body).encode() if body is not None else None,
                                          headers={"Authorization": f"Bearer {self._token}", "Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(call, timeout=60) as response:
                    return json.loads(response.read() or b"{}")
            except urllib.error.HTTPError as error:
                if error.code == 404 and method == "GET":
                    return None
                if error.code in (429, 500, 502, 503, 504) and attempt < 4:
                    time.sleep(min(int(error.headers.get("Retry-After") or 2 ** attempt), 30))
                    continue
                raise LoggingError(f"{error.code} {self._short(error.read().decode('utf-8', 'replace'))}") from None
            except (urllib.error.URLError, TimeoutError) as error:
                if attempt < 4:
                    time.sleep(2 ** attempt)
                    continue
                raise LoggingError(f"Azure could not be reached: {error}") from None
        raise LoggingError("Azure kept asking to retry.")

    def _list(self, path: str, api: str) -> list:
        rows, page = [], self._arm("GET", path, api)
        while page:
            rows += page.get("value", [])
            page = self._arm("GET", page["nextLink"], api) if page.get("nextLink") else None
        return rows

    def group_names(self, subscription):
        return [g["name"] for g in self._list(f"/subscriptions/{subscription}/resourcegroups", "2021-04-01")]

    def resources(self, subscription, group):
        return self._list(f"/subscriptions/{subscription}/resourceGroups/{group}/resources", "2021-04-01")

    def get(self, resource_id, api):
        return self._arm("GET", resource_id, api)

    def diagnostics(self, resource_id):
        return self._list(f"{resource_id}/providers/Microsoft.Insights/diagnosticSettings", SETTINGS_API)

    def put_setting(self, resource_id, name, properties):
        self._arm("PUT", f"{resource_id}/providers/Microsoft.Insights/diagnosticSettings/{name}", SETTINGS_API, {"properties": properties})

    def patch(self, resource_id, api, body):
        self._arm("PATCH", resource_id, api, body)

    def put(self, resource_id, api, body):
        self._arm("PUT", resource_id, api, body)

    def deploy(self, group_id, template, parameters):
        parts = group_id.split("/")
        name = "apply-logging-" + hashlib.sha256(json.dumps([group_id, template, parameters], sort_keys=True).encode()).hexdigest()[:16]
        # A file, not arguments: tags and lists survive every shell and the az.cmd wrapper of Windows.
        with tempfile.TemporaryDirectory() as folder:
            given = Path(folder, "parameters.json")
            given.write_text(json.dumps({"$schema": "https://schema.management.azure.com/schemas/2019-04-01/deploymentParameters.json#",
                                         "contentVersion": "1.0.0.0", "parameters": {k: {"value": v} for k, v in parameters.items()}}), encoding="utf-8")
            self._cli("deployment", "group", "create", "--subscription", parts[2], "--resource-group", parts[4], "--name", name,
                      "--template-file", str(BICEP / template), "--parameters", f"@{given}", "--output", "none")


# ---------------------------------------------------------------- command line

def show(plan: Plan) -> None:
    print(f"Target workspace: {plan.target}\nResource groups: {', '.join(plan.groups)}")
    for notice in plan.request.notices:
        print(f"NOTE: {notice}")
    for action in sorted(plan.actions, key=lambda a: (*CHANGES, "manual", "skip", "keep").index(a.kind)):
        if action.kind != "keep":
            print(f"  {action.kind:<10} {'/'.join(action.resource.split('/')[7:])} {action.setting} | {action.reason}")
    print("Summary: " + ", ".join(f"{v} {k}" for k, v in plan.as_dict()["counts"].items()))


def protected_configuration(environ) -> dict | None:
    """The run-specific secret the Factory API sends, like infra-project's AIFACTORY_CONFIG_JSON; None for a manual run."""
    value = environ.get("AIFACTORY_CONFIG_JSON", "").strip()
    if not value or value.startswith("$("):  # Azure DevOps leaves an undefined variable as its own name
        return None
    try:
        document = json.loads(value)
    except ValueError:
        document = None
    if not isinstance(document, dict):
        raise LoggingError("The protected run configuration is not a JSON object.")
    return document


def hub_choice(value: str) -> dict:
    """One input for the whole hub question, so the manual form stays within ten inputs."""
    if value == "from-config":
        return {}
    if value.lower() in ("true", "false"):
        return {"enableHubLoggingWorkspace": value.lower()}
    return {"enableHubLoggingWorkspace": "true", "hubLogAnalyticsWorkspaceId": value}


def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--consumer-root", required=True)
    parser.add_argument("--variables-json", default="aifactory/variables.json")
    parser.add_argument("--environment", required=True, choices=("dev", "stage", "test", "prod"))
    parser.add_argument("--project", required=True, help="project_number_000 of the selected configuration")
    parser.add_argument("--scope", choices=SCOPES, default="project")
    parser.add_argument("--mode", choices=("plan", "apply"), default="plan")
    parser.add_argument("--retention-days", default="", help="Empty: from variables.json")
    parser.add_argument("--hub-logging", default="from-config",
                        help="from-config, true, false, or the full resource ID of an existing workspace")
    parser.add_argument("--allow-shorter-retention", choices=("true", "false"), default="false")
    parser.add_argument("--report", default="", help="Write the plan as JSON to this file")
    parser.add_argument("--ci-output", choices=("ado", "github"), help="Only resolve the runner; no Azure access")
    parser.add_argument("--runner-selection", default="from-config")
    args = parser.parse_args(argv)
    try:
        root = Path(args.consumer_root).resolve()
        document = protected_configuration(os.environ) or dashboards.read_json(dashboards.bounded_path(root, args.variables_json))
        request = request_from(document, args.environment, args.project, scope=args.scope,
                               allow_shorter_retention=args.allow_shorter_retention == "true", overrides={
                                   "logAnalyticsRetentionDays": args.retention_days,
                                   **hub_choice(args.hub_logging)})
        if args.ci_output:
            dashboards.emit_ci_output(dashboards.runner_settings(request.values, args.ci_output, args.runner_selection), args.ci_output)
            return 0
        azure = AzureCli(request.subscription, request.tenant)
        plan = build_plan(request, azure)
        show(plan)
        failures = []
        if args.mode == "apply" and plan.changes:
            failures = apply_plan(plan, azure)
            print("\nAfter the changes:")
            plan = build_plan(request, azure)
            show(plan)
            failures += [f"Still to do: {a.kind} {a.resource}" for a in plan.changes if not any(a.resource in f for f in failures)]
        if args.report:
            Path(args.report).write_text(json.dumps({**plan.as_dict(), "mode": args.mode, "failures": failures}, indent=2), encoding="utf-8")
        for failure in failures:
            print(f"ERROR: {failure}", file=sys.stderr)
        return 1 if failures else 0
    except (LoggingError, ValueError, RuntimeError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
