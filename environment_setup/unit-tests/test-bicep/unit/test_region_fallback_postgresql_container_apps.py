"""Regional capacity fallback for PostgreSQL and Container Apps, the same contract AI Search has.

Primary SKU attempts run in the project region (or the service's location override). When every SKU there is out of
capacity and a fallback region list is configured, one regional step tries region x SKU, Germany last by default, and
publishes the effective location. Container Apps in a private factory need a delegated subnet in the fallback region,
so a regional spoke VNet (peered to the factory VNet, using its DNS servers) carries the environment there.
"""

import json
import re
import subprocess
from pathlib import Path

import pytest

from test_capacity_resource_deployment import (  # noqa: F401  (pytest fixtures)
    ADO, ADO_ATTEMPTS, BICEP, GHA, ROOT, SERVICES, environment, runner, runtime, workspace,
)

DEFAULT_REGIONS = ["francecentral", "denmarkeast", "italynorth", "norwayeast", "germanywestcentral"]
SUBSCRIPTION = "unit-subscription"
GROUP = f"/subscriptions/{SUBSCRIPTION}/resourceGroups/rg"
REGIONAL = {
    "postgresql": {
        "location": "postgreSQLLocation", "fallback": "postgreSQLFallbackLocationArray",
        "public_location": "POSTGRESQL_LOCATION", "public_fallback": "POSTGRESQL_FALLBACK_LOCATION_ARRAY_",
        "gate": "AIF_POSTGRESQL_REGION_FALLBACK_ENABLED", "output": "postgreSQLResourceId",
        "resource": f"{GROUP}/providers/Microsoft.DBforPostgreSQL/flexibleServers/pg",
    },
    "container-apps": {
        "location": "containerAppsLocation", "fallback": "containerAppsFallbackLocationArray",
        "public_location": "CONTAINER_APPS_LOCATION", "public_fallback": "CONTAINER_APPS_FALLBACK_LOCATION_ARRAY_",
        "gate": "AIF_CONTAINERAPPS_REGION_FALLBACK_ENABLED", "output": "containerAppsEnvResourceId",
        "resource": f"{GROUP}/providers/Microsoft.App/managedEnvironments/aca-env",
    },
}
ACA_CAPACITY = json.dumps({"status": "Failed", "error": {"code": "DeploymentFailed", "details": [{
    "code": "ManagedEnvironmentCapacityHeavyUsageError",
    "message": "The managed environment could not be created due to heavy usage in region swedencentral.",
}]}})
PG_CAPACITY = "(LocationIsOfferRestricted) Subscriptions are restricted from provisioning in location 'swedencentral'."
FALLBACK_PREFIX = "10.254.0.0/24"
COMMON_VNET = {"location": "swedencentral", "addressSpace": {"addressPrefixes": ["10.253.0.0/16"]},
               "dhcpOptions": {"dnsServers": ["10.253.255.212"]}}


class Azure:
    """Extends the offline Azure of test_capacity_resource_deployment with the new readbacks."""

    def __init__(self, runtime, runner, monkeypatch, service):
        self.runtime, self.service, self.spec = runtime, service, REGIONAL[service]
        self.resource = None           # GET body of the named resource, None = ResourceNotFound
        self.apps = []                 # container apps in the group
        self.vnet = dict(COMMON_VNET)
        self.deleted = []
        self.base = runtime.azure
        monkeypatch.setattr(runner.subprocess, "run", self)

    def __call__(self, command, **kwargs):
        if command[1:4] == ["rest", "--method", "get"]:
            url = command[command.index("--url") + 1]
            if "/providers/Microsoft.App/containerApps?" in url:
                return subprocess.CompletedProcess(command, 0, json.dumps({"value": self.apps}), "")
            if self.resource is None:
                return subprocess.CompletedProcess(command, 1, "", "(ResourceNotFound) Not found")
            return subprocess.CompletedProcess(command, 0, json.dumps(self.resource), "")
        if command[1:4] == ["rest", "--method", "delete"]:
            self.deleted.append(command[command.index("--url") + 1])
            self.resource = None
            return subprocess.CompletedProcess(command, 0, "", "")
        if command[1:4] == ["network", "vnet", "show"]:
            return subprocess.CompletedProcess(command, 0, json.dumps(self.vnet), "")
        if command[1:4] == ["deployment", "sub", "create"]:
            path = Path(command[command.index("--parameters") + 1][1:])
            parameters = json.loads(path.read_text(encoding="utf-8"))["parameters"]
            if parameters.get("capacityIdentityOnly", {}).get("value"):
                return subprocess.CompletedProcess(command, 0, json.dumps({"properties": {"outputs": {
                    self.spec["output"]: {"value": self.spec["resource"]},
                    "containerAppsVnetResourceId": {"value": f"{GROUP}/providers/Microsoft.Network/virtualNetworks/v"},
                }}}), "")
        return self.base(command, **kwargs)

    def body(self, location, state="Succeeded"):
        self.resource = {"id": self.spec["resource"], "location": location,
                         "properties": {"provisioningState": state}}


def configure(runtime, service, target="dev", regions=None, private=True):
    runtime.configure(service, target)
    suffix = "Dev" if target == "dev" else "StageProd"
    spec = REGIONAL[service]
    runtime.env[(spec["fallback"] + suffix).upper()] = json.dumps(DEFAULT_REGIONS if regions is None else regions)
    runtime.env["ENABLEPUBLICACCESSWITHPERIMETER"] = "false" if private else "true"
    if service == "container-apps":
        runtime.env["CONTAINERAPPSFALLBACKVNETADDRESSPREFIX"] = FALLBACK_PREFIX
    return suffix


def exhaust_primary(runtime, service, provider="ado"):
    for attempt in (1, 2, 3):
        status, values, _ = runtime.attempt(service=service, provider=provider, attempt=attempt)
        assert status == 0, values
    return values


# --- classification -------------------------------------------------------------------------------------------------

def test_container_apps_heavy_usage_is_a_capacity_failure(runner):
    assert runner.is_capacity_failure(ACA_CAPACITY)


def test_postgresql_offer_restriction_is_a_capacity_failure(runner):
    assert runner.is_capacity_failure(PG_CAPACITY)


def test_environment_not_ready_for_apps_is_not_a_capacity_failure(runner):
    # Only the consequence of a Failed environment: never relocate for it, replace the Failed environment instead.
    assert not runner.is_capacity_failure(json.dumps({"error": {"code": "ManagedEnvironmentNotReadyForAppCreation",
                                                                "message": "Environment is not ready."}}))


# --- region gate ----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("service", ["postgresql", "container-apps"])
@pytest.mark.parametrize("regions,expected", [(None, "true"), ([], "false"), (["swedencentral"], "false")])
def test_region_gate_follows_the_fallback_list(runner, runtime, monkeypatch, capsys, service, regions, expected):
    configure(runtime, service, regions=regions)
    monkeypatch.setattr("sys.argv", ["deploy-capacity-resource.py", "--publish-region-gate", "--service", service,
                                     "--provider", "ado"])
    assert runner.main() == 0
    out = capsys.readouterr().out
    assert f"##vso[task.setvariable variable={REGIONAL[service]['gate']}]{expected}" in out


def test_private_container_apps_gate_needs_a_fallback_address_prefix(runner, runtime, monkeypatch, capsys):
    configure(runtime, "container-apps")
    runtime.env["CONTAINERAPPSFALLBACKVNETADDRESSPREFIX"] = ""
    monkeypatch.setattr("sys.argv", ["x", "--publish-region-gate", "--service", "container-apps", "--provider", "ado"])
    assert runner.main() == 0
    captured = capsys.readouterr()
    assert "AIF_CONTAINERAPPS_REGION_FALLBACK_ENABLED]false" in captured.out
    assert "containerAppsFallbackVnetAddressPrefix" in captured.out + captured.err


def test_public_container_apps_gate_needs_no_address_prefix(runner, runtime, monkeypatch, capsys):
    configure(runtime, "container-apps", private=False)
    runtime.env["CONTAINERAPPSFALLBACKVNETADDRESSPREFIX"] = ""
    monkeypatch.setattr("sys.argv", ["x", "--publish-region-gate", "--service", "container-apps", "--provider", "ado"])
    assert runner.main() == 0
    assert "AIF_CONTAINERAPPS_REGION_FALLBACK_ENABLED]true" in capsys.readouterr().out


def test_postgresql_with_customer_managed_key_never_relocates(runner, runtime, monkeypatch, capsys):
    # The CMK Key Vault stays in the project region; the server's key must be in its own region.
    configure(runtime, "postgresql")
    runtime.env["CMK"] = "true"
    monkeypatch.setattr("sys.argv", ["x", "--publish-region-gate", "--service", "postgresql", "--provider", "ado"])
    assert runner.main() == 0
    assert "AIF_POSTGRESQL_REGION_FALLBACK_ENABLED]false" in capsys.readouterr().out


# --- primary exhaustion and the regional step -----------------------------------------------------------------------

@pytest.mark.parametrize("provider", ["ado", "github"])
@pytest.mark.parametrize("service", ["postgresql", "container-apps"])
def test_primary_exhaustion_arms_the_regional_step_then_publishes_the_region(
        runner, runtime, monkeypatch, provider, service):
    suffix = configure(runtime, service, regions=["norwayeast", "germanywestcentral"])
    azure = Azure(runtime, runner, monkeypatch, service)
    runtime.outcome = (1, "", ACA_CAPACITY if service == "container-apps" else PG_CAPACITY)
    values = exhaust_primary(runtime, service, provider)
    assert values[SERVICES[service]["state"]] == "primary-capacity-exhausted"
    assert len(runtime.parameters) == 3
    assert all(p[REGIONAL[service]["location"]]["value"] == "swedencentral" for p in runtime.parameters)
    assert azure.deleted == []
    runtime.outcome = (0, "{}", "")
    status, values, _ = runtime.attempt(service=service, provider=provider, regional=True)
    assert status == 0
    assert values[REGIONAL[service]["location"]] == "norwayeast"
    assert values[SERVICES[service]["state"]] == "0"
    assert values[SERVICES[service]["sku"] + suffix] == SERVICES[service]["selected"]
    assert runtime.parameters[-1][REGIONAL[service]["location"]]["value"] == "norwayeast"


@pytest.mark.parametrize("service", ["postgresql", "container-apps"])
def test_regional_step_walks_region_major_and_stops_after_the_last(runner, runtime, monkeypatch, service):
    configure(runtime, service, regions=["norwayeast", "germanywestcentral"])
    Azure(runtime, runner, monkeypatch, service)
    runtime.outcome = (1, "", ACA_CAPACITY if service == "container-apps" else PG_CAPACITY)
    exhaust_primary(runtime, service)
    status, values, captured = runtime.attempt(service=service, regional=True)
    assert status == 1 and values[SERVICES[service]["state"]] == "failed"
    tried = [(p[REGIONAL[service]["location"]]["value"], p[SERVICES[service]["sku"] + "Dev"]["value"])
             for p in runtime.parameters[3:]]
    assert tried == [(region, sku) for region in ("norwayeast", "germanywestcentral")
                     for sku in SERVICES[service]["order"]]
    assert "candidates exhausted" in captured.err


@pytest.mark.parametrize("service", ["postgresql", "container-apps"])
def test_no_fallback_list_keeps_the_old_failure(runner, runtime, monkeypatch, service):
    configure(runtime, service, regions=[])
    Azure(runtime, runner, monkeypatch, service)
    runtime.outcome = (1, "", ACA_CAPACITY if service == "container-apps" else PG_CAPACITY)
    for attempt in (1, 2):
        assert runtime.attempt(service=service, attempt=attempt)[0] == 0
    status, values, _ = runtime.attempt(service=service, attempt=3)
    assert status == 1 and values[SERVICES[service]["state"]] == "failed"


@pytest.mark.parametrize("service", ["postgresql", "container-apps"])
def test_location_override_is_the_primary_region(runner, runtime, monkeypatch, service):
    configure(runtime, service, regions=[])
    runtime.env[REGIONAL[service]["location"].upper()] = "francecentral"
    Azure(runtime, runner, monkeypatch, service)
    runtime.outcome = (0, "{}", "")
    status, values, _ = runtime.attempt(service=service)
    assert status == 0
    assert runtime.parameters[0][REGIONAL[service]["location"]]["value"] == "francecentral"
    assert values[REGIONAL[service]["location"]] == "francecentral"


def test_a_bound_postgresql_server_keeps_its_region_on_a_rerun(runner, runtime, monkeypatch):
    configure(runtime, "postgresql")
    azure = Azure(runtime, runner, monkeypatch, "postgresql")
    azure.body("norwayeast")
    runtime.outcome = (0, "{}", "")
    status, values, _ = runtime.attempt(service="postgresql")
    assert status == 0
    assert runtime.parameters[0]["postgreSQLLocation"]["value"] == "norwayeast"
    assert values["postgreSQLLocation"] == "norwayeast"


def test_regional_postgresql_never_deletes_an_existing_server(runner, runtime, monkeypatch):
    configure(runtime, "postgresql", regions=["norwayeast"])
    azure = Azure(runtime, runner, monkeypatch, "postgresql")
    runtime.outcome = (1, "", PG_CAPACITY)
    exhaust_primary(runtime, "postgresql")
    azure.body("swedencentral", "Failed")
    with pytest.raises(ValueError, match="bound"):
        runtime.attempt(service="postgresql", regional=True)
    assert azure.deleted == []


# --- Container Apps: a Failed, empty environment is replaced ---------------------------------------------------------

def test_failed_empty_environment_is_deleted_before_the_next_attempt(runner, runtime, monkeypatch):
    configure(runtime, "container-apps", regions=["norwayeast"])
    azure = Azure(runtime, runner, monkeypatch, "container-apps")
    runtime.outcome = (1, "", ACA_CAPACITY)
    assert runtime.attempt(service="container-apps", attempt=1)[0] == 0
    azure.body("swedencentral", "Failed")
    status, _, captured = runtime.attempt(service="container-apps", attempt=2)
    assert status == 0
    assert azure.deleted == [f"https://management.azure.com{REGIONAL['container-apps']['resource']}"
                             "?api-version=2025-01-01"]
    assert "Failed" in captured.out


def test_failed_environment_that_holds_apps_is_never_deleted(runner, runtime, monkeypatch):
    configure(runtime, "container-apps", regions=["norwayeast"])
    azure = Azure(runtime, runner, monkeypatch, "container-apps")
    azure.body("swedencentral", "Failed")
    azure.apps = [{"id": f"{GROUP}/providers/Microsoft.App/containerApps/api",
                   "properties": {"managedEnvironmentId": REGIONAL["container-apps"]["resource"]}}]
    with pytest.raises(ValueError, match="holds container apps"):
        runtime.attempt(service="container-apps", attempt=1)
    assert azure.deleted == []


def test_regional_container_apps_replace_the_failed_primary_environment(runner, runtime, monkeypatch):
    configure(runtime, "container-apps", regions=["norwayeast"])
    azure = Azure(runtime, runner, monkeypatch, "container-apps")
    runtime.outcome = (1, "", ACA_CAPACITY)
    exhaust_primary(runtime, "container-apps")
    azure.body("swedencentral", "Failed")
    runtime.outcome = (0, "{}", "")
    status, values, _ = runtime.attempt(service="container-apps", regional=True)
    assert status == 0 and values["containerAppsLocation"] == "norwayeast"
    assert len(azure.deleted) == 1


@pytest.mark.parametrize("change,message", [
    ({"CONTAINERAPPSFALLBACKVNETADDRESSPREFIX": "10.253.8.0/24"}, "overlaps"),
    ({"CONTAINERAPPSFALLBACKVNETADDRESSPREFIX": "10.254.0.0/28"}, "/27"),
    ({"CONTAINERAPPSFALLBACKVNETADDRESSPREFIX": "not-a-range"}, "CIDR"),
])
def test_private_regional_container_apps_validate_the_spoke_range(runner, runtime, monkeypatch, change, message):
    configure(runtime, "container-apps", regions=["norwayeast"])
    Azure(runtime, runner, monkeypatch, "container-apps")
    runtime.outcome = (1, "", ACA_CAPACITY)
    exhaust_primary(runtime, "container-apps")
    runtime.env.update(change)
    count = len(runtime.parameters)
    with pytest.raises(ValueError, match=message):
        runtime.attempt(service="container-apps", regional=True)
    assert len(runtime.parameters) == count


@pytest.mark.parametrize("dns", [[], ["172.16.7.4"]])
def test_private_regional_container_apps_need_dns_the_spoke_can_reach(runner, runtime, monkeypatch, dns):
    # The spoke peers with the factory VNet only (no transit), so its DNS servers must live inside that VNet.
    configure(runtime, "container-apps", regions=["norwayeast"])
    azure = Azure(runtime, runner, monkeypatch, "container-apps")
    azure.vnet = {**COMMON_VNET, "dhcpOptions": {"dnsServers": dns}}
    runtime.outcome = (1, "", ACA_CAPACITY)
    exhaust_primary(runtime, "container-apps")
    with pytest.raises(ValueError, match="DNS"):
        runtime.attempt(service="container-apps", regional=True)


def test_private_regional_container_apps_pass_the_spoke_inputs(runner, runtime, monkeypatch):
    configure(runtime, "container-apps", regions=["norwayeast"])
    Azure(runtime, runner, monkeypatch, "container-apps")
    runtime.outcome = (1, "", ACA_CAPACITY)
    exhaust_primary(runtime, "container-apps")
    runtime.outcome = (0, "{}", "")
    assert runtime.attempt(service="container-apps", regional=True)[0] == 0
    parameters = runtime.parameters[-1]
    assert parameters["containerAppsFallbackVnetAddressPrefix"]["value"] == FALLBACK_PREFIX
    assert parameters["containerAppsFallbackDnsServers"]["value"] == ["10.253.255.212"]


# --- Bicep, templates and pipelines ---------------------------------------------------------------------------------

def read(path):
    return Path(path).read_text(encoding="utf-8")


def test_bicep_entrypoints_take_the_location_and_resolve_identity():
    pg = read(BICEP / "esml-genai-1" / "04b-postgresql.bicep")
    aca = read(BICEP / "esml-genai-1" / "05b-container-apps.bicep")
    for text, location, output in ((pg, "postgreSQLLocation", "postgreSQLResourceId"),
                                   (aca, "containerAppsLocation", "containerAppsEnvResourceId")):
        assert re.search(rf"^param {location} string = ''", text, re.M)
        assert re.search(r"^param capacityIdentityOnly bool = false", text, re.M)
        assert re.search(rf"^output {output} string = resourceId\(", text, re.M)
        assert f"{location}: {location}" in text
    assert re.search(r"^param containerAppsFallbackVnetAddressPrefix string = ''", aca, re.M)
    assert re.search(r"^param containerAppsFallbackDnsServers array = \[\]", aca, re.M)


def test_postgresql_server_moves_but_its_private_endpoint_stays_in_the_vnet_region():
    server = read(BICEP / "modules" / "databases" / "postgreSQL" / "pgFlexibleServer.bicep")
    assert re.search(r"^param serverLocation string = ''", server, re.M)
    assert "location: empty(serverLocation) ? location : serverLocation" in server
    endpoint = server[server.index("resource pendPostgresServer"):]
    assert re.search(r"^\s+location: location$", endpoint, re.M)
    deployment = read(BICEP / "modules" / "services" / "postgresqlDeployment.bicep")
    assert "serverLocation: postgreSQLLocation" in deployment


def test_relocated_private_container_apps_use_a_regional_spoke_and_keep_the_endpoint_home():
    deployment = read(BICEP / "modules" / "services" / "containerAppsDeployment.bicep")
    assert "containerAppsRegionalSpoke.bicep" in deployment
    assert re.search(r"var relocated = ", deployment)
    env = read(BICEP / "modules" / "containerappsEnv.bicep")
    assert "infrastructureSubnetIdOverride" in env and "privateEndpointLocation" in env
    spoke = read(BICEP / "modules" / "networking" / "containerAppsRegionalSpoke.bicep")
    for needle in ("Microsoft.App/environments", "vnetPeering.bicep", "dnsServers", "networkSecurityGroup",
                   "azurecontainerapps.io"):
        assert needle in spoke, needle
    for app in ("containerappApi.bicep", "containerappWeb.bicep"):
        assert f"'../{app}'" in deployment
    assert deployment.count("location: environmentLocation") >= 3


def test_agent_chat_app_and_refresh_job_follow_their_environment_region():
    infra = ROOT / "usecase_code" / "40-agent-factory" / "40-aifactory-agent" / "infra"
    # A location must be known when the deployment starts, so deploy.py reads the environment's region.
    for name, key in (("application.bicep", "appName"), ("refresh.bicep", "jobName")):
        text = read(infra / name)
        assert re.search(r"^param environmentLocation string = ''", text, re.M), name
        assert f"  name: {key}\n  location: empty(environmentLocation) ? location : environmentLocation" in text, name
    deploy = read(infra.parent / "deploy.py")
    assert deploy.count('"environmentLocation": env.get("location", "")') == 2


TEMPLATE_KEYS = ("postgreSQLLocation", "postgreSQLFallbackLocationArrayDev", "postgreSQLFallbackLocationArrayStageProd",
                 "containerAppsLocation", "containerAppsFallbackLocationArrayDev",
                 "containerAppsFallbackLocationArrayStageProd", "containerAppsFallbackVnetAddressPrefix")


def test_variables_json_carries_the_new_keys_with_search_defaults():
    document = json.loads(read(ROOT / "environment_setup" / "aifactory" / "variables.json"))
    text = json.dumps(document)
    for key in TEMPLATE_KEYS:
        assert f'"{key}"' in text, key
    flat = {}

    def walk(node):
        if isinstance(node, dict):
            for key, value in node.items():
                flat.setdefault(key, value)
                walk(value)
    walk(document)
    for key in TEMPLATE_KEYS:
        if "FallbackLocationArray" in key:
            assert flat[key] == DEFAULT_REGIONS, key
        else:
            assert flat[key] == "", key


def test_ado_and_gha_templates_carry_the_new_keys():
    yaml_text = read(ADO / "variables" / "variables.yaml")
    env_text = read(BICEP / "copy_to_local_settings" / "github-actions" / ".env.template")
    for key in TEMPLATE_KEYS:
        assert re.search(rf"^  {key}: ", yaml_text, re.M), key
        public = re.sub(r"(?<!^)(?=[A-Z])", "_", key).upper().replace("POSTGRE_S_Q_L", "POSTGRESQL")
        public = public.replace("STAGE_PROD", "STAGEPROD").replace("V_N_E_T", "VNET")
        assert re.search(rf"^{public}=", env_text, re.M), public


@pytest.mark.parametrize("service,prefix,template", [
    ("postgresql", "64b-postgresql", "04b-postgresql.bicep"),
    ("container-apps", "65b-container-apps", "05b-container-apps.bicep"),
])
def test_gha_runs_a_gate_and_a_regional_step(service, prefix, template):
    text = read(GHA)
    gate = REGIONAL[service]["gate"]
    assert f"- name: {prefix}-region-gate" in text
    assert f"--publish-region-gate --service {service} --provider github" in text
    regional = text[text.index(f"- name: {prefix}-region-fallback"):]
    regional = regional[:regional.index("\n      - name:")]
    assert f"env.{gate} == 'true'" in regional
    assert f"env.{SERVICES[service]['state']} == 'primary-capacity-exhausted'" in regional
    assert f"--service {service} --attempt 1 --provider github --region-fallback" in regional
    assert template in regional
    public = REGIONAL[service]["public_location"]
    assert f"{REGIONAL[service]['location']}: ${{{{ vars.{public} || '' }}}}" in text


def test_ado_capacity_template_runs_gate_and_regional_step_for_every_service():
    text = read(ADO_ATTEMPTS)
    assert "if eq(parameters.service, 'ai-search')" not in text
    assert "--publish-region-gate --service \"${{ parameters.service }}\" --provider ado" in text
    assert "--region-fallback" in text
    assert "parameters.regionGate" in text
    job = read(ADO / "esml-infra-project" / "jobs" / "job-2-genai-services.yaml")
    for gate in ("AIF_AISEARCH_REGION_FALLBACK_ENABLED", "AIF_POSTGRESQL_REGION_FALLBACK_ENABLED",
                 "AIF_CONTAINERAPPS_REGION_FALLBACK_ENABLED"):
        assert f"regionGate: {gate}" in job
