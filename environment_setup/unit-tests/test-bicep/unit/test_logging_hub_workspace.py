"""Log Analytics retention, the hub logging workspace and diagnostic coverage; offline.

Target behavior: environment_setup/aifactory/bicep/modules/diagnostics/readme.md.
"""
from __future__ import annotations

import hashlib
import importlib.util
import re
import sys
from pathlib import Path

import pytest

from base.arm_expressions import arm_value, compile_bicep
from domain.pipeline_contracts import ADO_COMMON, ADO_SERVICES, GHA_COMMON, GHA_PHASE, deployments, load_pipeline


ROOT = Path(__file__).resolve().parents[4]
BICEP = ROOT / "environment_setup/aifactory/bicep"
RG_LEVEL = BICEP / "esml-common/main/13-rgLevel.bicep"
CLS = BICEP / "copy_to_local_settings"
LOGGING = BICEP / "modules/common/logging.bicep"
NAMING = BICEP / "modules/common/CmnAIfactoryNaming.bicep"
SETTINGS_SCRIPT = BICEP / "scripts/logging-settings.py"
ADO_LOGGING_STEPS = CLS / "azure-devops/esml-yaml-pipelines/variables/logging-settings-steps.yaml"


def logging_settings():
    spec = importlib.util.spec_from_file_location("_logging_settings", SETTINGS_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def module_body(source: str, symbol: str) -> tuple[str, str]:
    match = re.search(rf"^module {symbol} '[^']*'[^\n]*$", source, re.M)
    assert match, symbol
    return match[0], source[match.end():source.index("\n}", match.end())]


def gha_jobs_env(path: Path) -> dict[str, dict]:
    return {name: job.get("env", {}) for name, job in load_pipeline(path)["jobs"].items()}


# --- Phase 1: retention -----------------------------------------------------------------------------------

def test_common_retention_is_a_bounded_setting_with_a_30_day_default():
    source = RG_LEVEL.read_text(encoding="utf-8")
    assert re.search(r"@minValue\(7\)\s*\n@maxValue\(730\)\s*\n(?:@description\([^\n]*\)\s*\n)?"
                     r"param logAnalyticsRetentionDays int = 30\n", source)
    _, body = module_body(source, "logAnalyticsWorkspaceOpInsight")
    assert re.search(r"^\s+logAnalyticsWkspRentationDays: logAnalyticsRetentionDays$", body, re.M)


def test_retention_reaches_the_common_template_from_both_providers():
    ado = [item for item in deployments(load_pipeline(ADO_COMMON)) if item.module == "13-rgLevel.bicep"]
    gha = [item for item in deployments(load_pipeline(GHA_COMMON)) if item.module == "13-rgLevel.bicep"]
    assert len(ado) == 1 and len(gha) == 3
    assert ado[0].parameters["logAnalyticsRetentionDays"] == "$(logAnalyticsRetentionDays)"
    for item in gha:
        assert item.parameters["logAnalyticsRetentionDays"] == "${{ env.logAnalyticsRetentionDays }}", item.name
    for job, env in gha_jobs_env(GHA_COMMON).items():
        if job.startswith("common-"):
            assert env["logAnalyticsRetentionDays"] == "${{ vars.LOG_ANALYTICS_RETENTION_DAYS || '30' }}", job


def test_every_common_job_runs_the_logging_settings_step_before_deploying():
    ado = ADO_COMMON.read_text(encoding="utf-8")
    assert ado.index("- template: ../../variables/logging-settings-steps.yaml") < ado.index("13-rgLevel.bicep")
    assert ado.index("00_apply_json_config_override") < ado.index("logging-settings-steps.yaml")
    steps = load_pipeline(ADO_LOGGING_STEPS)["steps"]
    assert steps[0]["inputs"]["arguments"] == "--format azure-devops"
    assert all(steps[0]["env"][name] == f"$({name})" for name in logging_settings().SETTINGS)
    for job, body in load_pipeline(GHA_COMMON)["jobs"].items():
        names = [step.get("name") for step in body["steps"]]
        assert names.index("Logging settings") < names.index("03_az_bicep_deploy_resources"), job
        assert names.index("Resolve JSON OpenID Connect identity") < names.index("Logging settings"), job


def test_settings_script_keeps_defaults_for_an_older_variables_file():
    module = logging_settings()
    values, _, warnings, errors = module.normalize({"logAnalyticsRetentionDays": "$(logAnalyticsRetentionDays)",
                                                    "enableHubLoggingWorkspace": "$(enableHubLoggingWorkspace)"})
    assert errors == [] and warnings == []
    assert values == {name: default for name, (default, _) in module.SETTINGS.items()}
    assert values["logAnalyticsRetentionDays"] == "30"


@pytest.mark.parametrize("days,valid", [("7", True), ("365", True), ("730", True), ("6", False), ("731", False),
                                        ("one year", False)])
def test_settings_script_bounds_retention_like_azure(days, valid):
    _, _, _, errors = logging_settings().normalize({"logAnalyticsRetentionDays": days})
    assert (errors == []) is valid


def test_settings_script_writes_normalized_values_for_later_steps(capsys, monkeypatch):
    module = logging_settings()
    monkeypatch.setattr(module.os, "environ", {"logAnalyticsRetentionDays": "365", "skipDiagACR": "True"})
    assert module.main(["--format", "azure-devops"]) == 0
    output = capsys.readouterr().out
    assert "##vso[task.setvariable variable=logAnalyticsRetentionDays]365" in output
    assert "##vso[task.setvariable variable=skipDiagACR]true" in output
    monkeypatch.setattr(module.os, "environ", {"logAnalyticsRetentionDays": "5"})
    assert module.main(["--format", "azure-devops"]) == 1
    assert "##vso[task.logissue type=error]logAnalyticsRetentionDays" in capsys.readouterr().out


# --- Phase 2: one resolver --------------------------------------------------------------------------------

DEV, STAGE, HUB = "11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222", \
    "33333333-3333-3333-3333-333333333333"
BYO = f"/subscriptions/{HUB}/resourceGroups/rg-lz-logs/providers/Microsoft.OperationalInsights/workspaces/la-lz"
ARM = {
    # Stand-ins with ARM's shape: deterministic, 13 lowercase characters; equal input, equal output.
    "uniqueString": lambda *parts: hashlib.sha256("|".join(parts).encode()).hexdigest()[:13],
    "startsWith": lambda text, prefix: text.lower().startswith(prefix.lower()),
    "subscriptionResourceId": lambda sub, kind, name: f"/subscriptions/{sub}/resourceGroups/{name}",
}


def unique(subscription, group):
    return ARM["uniqueString"](f"/subscriptions/{subscription}/resourceGroups/{group}")[:5]


def call(name, *args):
    template = compile_bicep(LOGGING)
    member = next(group for group in template["functions"] if group["namespace"] == "__bicep")["members"][name]
    values = {item["name"]: value for item, value in zip(member["parameters"], args, strict=True)}
    return arm_value(member["output"]["value"], values, template, ARM)


def resolver_args(env="test", subscription=STAGE, hub="standalone", on=True, byo="", **overrides):
    group = f"mrvel-esml-common-weu-{env}-001"
    return {
        "enableHubLoggingWorkspace": on, "hubLogAnalyticsWorkspaceId": byo,
        "centralDnsZoneByPolicyInHub": hub in ("external", "both"),
        "enableAIFactoryHub": hub in ("own", "both"), "accessHubMode": "", "setupHubAccess": False,
        "privDnsSubscription": HUB, "privDnsResourceGroup": "rg-<network_env>connectivity",
        "networkEnv": "tst2-", "subscriptionId": subscription, "commonResourceGroupName": group,
        "devSubscriptionId": DEV, "devCommonResourceGroupName": "mrvel-esml-common-weu-dev-001",
        "env": env, "locationSuffix": "weu", "commonResourceSuffix": "-001", "cmnName": "cmn", **overrides}


def resolve(*args, **kwargs):
    return call("resolveLogAnalyticsTarget", resolver_args(*args, **kwargs))


def environment_workspace(env="test", subscription=STAGE):
    group = f"mrvel-esml-common-weu-{env}-001"
    name = f"la-cmn-weu-{env}-{unique(subscription, group)}-001"
    return {"mode": "environment", "subscriptionId": subscription, "resourceGroup": group, "name": name,
            "id": f"/subscriptions/{subscription}/resourceGroups/{group}/providers/"
                  f"Microsoft.OperationalInsights/workspaces/{name}", "createdByEsaf": True}


@pytest.mark.parametrize("hub", ["standalone", "external", "own", "both"])
@pytest.mark.parametrize("byo", ["", BYO])
def test_hub_logging_off_keeps_the_common_workspace_of_each_environment(hub, byo):
    assert resolve(hub=hub, on=False, byo=byo) == {**environment_workspace(), "warning": ""}


@pytest.mark.parametrize("hub", ["standalone", "external", "own", "both"])
def test_a_workspace_id_wins_and_is_never_marked_as_esaf_owned(hub):
    assert resolve(hub=hub, byo=BYO) == {
        "mode": "byo", "subscriptionId": HUB, "resourceGroup": "rg-lz-logs", "name": "la-lz", "id": BYO,
        "createdByEsaf": False, "warning": ""}


@pytest.mark.parametrize("hub", ["external", "both"])
def test_external_hub_wins_and_every_environment_shares_one_hub_workspace(hub):
    expected = {"mode": "externalHub", "subscriptionId": HUB, "resourceGroup": "rg-tst2-connectivity",
                "name": "la-esaf-hub-weu", "createdByEsaf": True, "warning": "",
                "id": f"/subscriptions/{HUB}/resourceGroups/rg-tst2-connectivity/providers/"
                      "Microsoft.OperationalInsights/workspaces/la-esaf-hub-weu"}
    assert resolve(hub=hub) == expected
    assert resolve(env="prod", subscription=DEV, hub=hub) == expected


def test_own_hub_sends_stage_and_prod_to_the_dev_common_workspace():
    dev = environment_workspace("dev", DEV)
    expected = {**dev, "mode": "ownHub", "warning": ""}
    assert resolve(env="dev", subscription=DEV, hub="own") == expected
    assert resolve(env="test", subscription=STAGE, hub="own") == expected
    assert resolve(env="prod", subscription=STAGE, hub="own") == expected
    # The wizard's integrated access hub is the own hub too.
    assert resolve(hub="standalone", accessHubMode="Integrated", setupHubAccess=True) == expected
    assert resolve(hub="standalone", accessHubMode="integrated", setupHubAccess=False)["mode"] == "environment"


@pytest.mark.parametrize("dev_subscription", ["", "<todo>_SubID", "$(dev_sub_id)"])
def test_own_hub_without_a_dev_subscription_uses_this_subscription(dev_subscription):
    target = resolve(env="test", subscription=STAGE, hub="own", devSubscriptionId=dev_subscription)
    assert target["subscriptionId"] == STAGE
    assert target["name"] == f"la-cmn-weu-dev-{unique(STAGE, 'mrvel-esml-common-weu-dev-001')}-001"


def test_standalone_keeps_the_environment_workspace_and_says_why():
    target = resolve(hub="standalone")
    assert {key: value for key, value in target.items() if key != "warning"} == environment_workspace()
    assert "no hub" in target["warning"]


def test_external_hub_without_hub_parameters_keeps_the_environment_workspace_and_says_why():
    target = resolve(hub="external", privDnsResourceGroup="<todo>_ResourceGroup_name")
    assert target["mode"] == "environment" and "privDnsSubscription_param" in target["warning"]


def test_environment_mode_names_the_workspace_exactly_as_the_naming_module():
    template = compile_bicep(NAMING)
    parameters = {"subscriptionIdDevTestProd": STAGE, "commonResourceGroupName": "mrvel-esml-common-weu-test-001",
                  "locationSuffix": "weu", "env": "test", "commonResourceSuffix": "-001"}
    naming = arm_value(template["variables"]["laWorkspaceName"], parameters, template, ARM)
    assert naming == environment_workspace()["name"] == resolve(on=False)["name"]


def test_common_resource_group_name_matches_the_phases():
    assert call("commonResourceGroupName", "", "mrvel-", "esml-common", "weu", "dev", "-001") == \
        "mrvel-esml-common-weu-dev-001"
    assert call("commonResourceGroupName", "my-common-rg", "mrvel-", "esml-common", "weu", "dev", "-001") == \
        "my-common-rg"


# --- Phase 2: the resolver in the pipelines ---------------------------------------------------------------

FOUNDATION = BICEP / "esml-genai-1/01-foundation.bicep"
PREFLIGHT_SCRIPT = BICEP / "scripts/logging-preflight.py"
HUB_PARAMETERS = {"enableHubLoggingWorkspace", "hubLogAnalyticsWorkspaceId", "enableAIFactoryHub"}


def resolver_input(source: str) -> dict[str, str]:
    """The object literal each template hands to the resolver: key -> expression."""
    match = re.search(r"\nvar logAnalyticsInput = \{\n(.*?)\n\}", source, re.S) or \
        re.search(r"\n    input: \{\n(.*?)\n    \}", source, re.S)
    assert match
    return dict(line.strip().split(": ", 1) for line in match[1].splitlines())


def compiled_resources(template):
    resources = template["resources"]
    return list(resources.values()) if isinstance(resources, dict) else resources


def test_common_and_project_templates_resolve_the_workspace_from_the_same_inputs():
    common = resolver_input(RG_LEVEL.read_text(encoding="utf-8"))
    project = resolver_input(FOUNDATION.read_text(encoding="utf-8"))
    fields = re.search(r"type logAnalyticsTargetInput = \{(.*?)\n\}", LOGGING.read_text(encoding="utf-8"), re.S)[1]
    assert set(common) == set(project) == set(re.findall(r"^\s+(\w+): \w+$", fields, re.M))
    # Only the local name of the same value differs; devCommonResourceGroupName is checked by evaluation below.
    renamed = {"commonResourceGroupName": ("commonResourceGroupName", "commonResourceGroup"),
               "cmnName": ("cmnName", "'cmn'")}
    for key in set(common) - {"devCommonResourceGroupName"}:
        assert (common[key], project[key]) == renamed.get(key, (common[key], common[key])), key
    assert project["devCommonResourceGroupName"].startswith("commonResourceGroupNameFor(commonResourceGroup_param, ")


@pytest.mark.parametrize("given", ["", "my-common-rg"])
def test_common_template_names_the_dev_common_group_like_the_resolver(given):
    template = compile_bicep(RG_LEVEL)
    module = next(item for item in compiled_resources(template)
                  if "LogAnTarget4" in item.get("name", ""))
    expression = module["properties"]["parameters"]["input"]["value"]["devCommonResourceGroupName"]
    parameters = {"commonResourceGroup_param": given, "commonRGNamePrefix": "mrvel-",
                  "commonResourceName": "esml-common", "locationSuffix": "weu", "aifactorySuffixRG": "-001"}
    assert arm_value(expression, parameters, template, ARM) == \
        call("commonResourceGroupName", given, "mrvel-", "esml-common", "weu", "dev", "-001")


OWN_HUB_CASES = [
    dict(on=on, byo=byo, central=central, own=own, mode=mode, setup=setup, env=env)
    for on in (False, True) for byo in ("", " ", BYO) for central in (False, True) for own in (False, True)
    for mode, setup in (("", False), ("Integrated", True), ("integrated", False)) for env in ("dev", "test")
]


def test_common_template_own_hub_flag_agrees_with_the_resolver():
    template = compile_bicep(RG_LEVEL)
    expression = template["variables"]["ownHubLoggingWorkspace"]
    for case in OWN_HUB_CASES:
        parameters = {"enableHubLoggingWorkspace": case["on"], "hubLogAnalyticsWorkspaceId": case["byo"],
                      "centralDnsZoneByPolicyInHub": case["central"], "enableAIFactoryHub": case["own"],
                      "access_hub_mode": case["mode"], "setup_hub_access": case["setup"], "env": case["env"]}
        hub = {(False, False): "standalone", (True, False): "external", (False, True): "own",
               (True, True): "both"}[(case["central"], case["own"])]
        target = resolve(env=case["env"], hub=hub, on=case["on"], byo=case["byo"],
                         accessHubMode=case["mode"], setupHubAccess=case["setup"])
        expected = target["mode"] == "ownHub" and case["env"] == "dev"
        assert arm_value(expression, parameters, template, ARM) is expected, case


def test_foundation_hands_the_target_to_the_naming_module_and_to_the_pipeline():
    source = FOUNDATION.read_text(encoding="utf-8")
    _, body = module_body(source, "namingConvention")
    assert re.search(r"^\s+logAnalyticsInput: logAnalyticsInput$", body, re.M)
    assert "\nvar logAnalyticsTarget = resolveLogAnalyticsTarget(logAnalyticsInput)\n" in source
    assert "\noutput logAnalyticsTarget object = logAnalyticsTarget\n" in source


@pytest.mark.parametrize("path,module,expected", [
    (ADO_COMMON, "13-rgLevel.bicep", "$({})"), (GHA_COMMON, "13-rgLevel.bicep", "${{{{ env.{} }}}}"),
    (ADO_SERVICES, "01-foundation.bicep", "$({})"), (GHA_PHASE, "01-foundation.bicep", "${{{{ env.{} }}}}"),
])
def test_both_providers_pass_the_hub_settings_wherever_the_workspace_is_resolved(path, module, expected):
    found = [item for item in deployments(load_pipeline(path)) if item.module == module]
    assert found
    for item in found:
        for name in HUB_PARAMETERS:
            assert item.parameters[name] == expected.format(name), (item.name, name)
        assert item.parameters["devSubscriptionId"] == expected.format("dev_sub_id"), item.name


def test_github_jobs_default_the_hub_settings_from_repository_variables():
    expected = {
        "enableHubLoggingWorkspace": "${{ vars.ENABLE_HUB_LOGGING_WORKSPACE || 'false' }}",
        "hubLogAnalyticsWorkspaceId": "${{ vars.HUB_LOG_ANALYTICS_WORKSPACE_ID || '' }}",
        "enableAIFactoryHub": "${{ vars.ENABLE_AI_FACTORY_HUB || 'false' }}",
        "dev_sub_id": "${{ vars.DEV_SUBSCRIPTION_ID || '' }}",
    }
    jobs = {**{f"common/{job}": env for job, env in gha_jobs_env(GHA_COMMON).items() if job.startswith("common-")},
            **{f"phase/{job}": env for job, env in gha_jobs_env(GHA_PHASE).items()}}
    assert len(jobs) == 4
    for job, env in jobs.items():
        assert {name: env.get(name) for name in expected} == expected, job


def test_project_pipelines_normalize_settings_first_and_check_the_workspace_after_foundation():
    steps = load_pipeline(ADO_SERVICES)["steps"]
    labels = [step.get("displayName") or step.get("template") for step in steps]
    assert labels.index("00_apply_json_config_override") < labels.index("../../variables/logging-settings-steps.yaml")
    assert labels.index("../../variables/logging-settings-steps.yaml") < labels.index("61-foundation")
    assert labels.index("61-foundation-logging-preflight") == labels.index("61-foundation") + 1
    gha = load_pipeline(GHA_PHASE)["jobs"]["deploy-project"]["steps"]
    names = [step.get("name") for step in gha]
    assert names.index("00_Apply_JSON_Config_Override") < names.index("00_Logging_Settings") \
        < names.index("00_Initialize_Derived_Variables")
    assert names.index("61-foundation-logging-preflight") == names.index("61-foundation") + 1
    for found, provider in ((steps, "azure-devops"), (gha, "github")):
        foundation = next(step for step in found if (step.get("displayName") or step.get("name")) == "61-foundation")
        preflight = next(step for step in found
                         if (step.get("displayName") or step.get("name")) == "61-foundation-logging-preflight")
        deploy = foundation.get("run") or foundation["inputs"]["inlineScript"]
        check = preflight.get("run") or preflight["inputs"]["inlineScript"]
        name = re.search(r'--name "([^"]+)"', deploy)[1]
        assert f'--deployment-name "{name}"' in check and f"--format {provider}" in check


def preflight():
    spec = importlib.util.spec_from_file_location("_logging_preflight", PREFLIGHT_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class FakeAz:
    def __init__(self, target=None, exists=True, show_fails=False):
        self.target, self.exists, self.show_fails, self.calls = target, exists, show_fails, []

    def __call__(self, command):
        import json
        import subprocess
        self.calls.append(list(command))
        if command[:3] == ["az", "deployment", "sub"]:
            if self.show_fails:
                return subprocess.CompletedProcess(command, 3, "", "DeploymentNotFound")
            return subprocess.CompletedProcess(command, 0, json.dumps(self.target), "")
        found = self.exists and command[command.index("--ids") + 1] == self.target["id"]
        return subprocess.CompletedProcess(command, 0 if found else 3, self.target["id"] if found else "",
                                           "" if found else "ResourceNotFound")


def test_preflight_does_nothing_without_hub_logging():
    az = FakeAz()
    for value in ("", "false", "$(enableHubLoggingWorkspace)"):
        assert preflight().check(DEV, "61-foundation", "github", {"enableHubLoggingWorkspace": value}, az) == 0
    assert az.calls == []


@pytest.mark.parametrize("fmt,error", [("github", "::error::"), ("azure-devops", "##vso[task.logissue type=error]")])
def test_preflight_stops_when_the_hub_workspace_is_missing(capsys, fmt, error):
    target = resolve(hub="external")
    module = preflight()
    assert module.check(STAGE, "61-foundation", fmt, {"enableHubLoggingWorkspace": "true"},
                        FakeAz(target)) == 0
    assert module.check(STAGE, "61-foundation", fmt, {"enableHubLoggingWorkspace": "true"},
                        FakeAz(target, exists=False)) == 1
    output = capsys.readouterr().out
    assert f"{error}Log Analytics workspace {target['id']} was not found" in output
    assert "Run the common pipeline (infra-common)" in output


def test_preflight_reports_the_standalone_warning_and_a_missing_foundation_output(capsys):
    module = preflight()
    target = resolve(hub="standalone")
    assert module.check(STAGE, "61-foundation", "github", {"enableHubLoggingWorkspace": "true"},
                        FakeAz(target)) == 0
    assert f"::warning::{target['warning']}" in capsys.readouterr().out
    assert module.check(STAGE, "61-foundation", "github", {"enableHubLoggingWorkspace": "true"},
                        FakeAz(target, show_fails=True)) == 1
    assert "Cannot read output logAnalyticsTarget" in capsys.readouterr().out


def test_hub_workspace_is_created_only_for_an_external_hub_and_only_esaf_workspaces_join_ampls():
    source = (BICEP / "modules/monitoring/logAnalyticsTarget.bicep").read_text(encoding="utf-8")
    assert "\nvar createHubWorkspace = deployHubWorkspace && target.mode == 'externalHub'\n" in source
    header, body = module_body(source, "hubWorkspace")
    assert header.endswith("= if (createHubWorkspace) {")
    assert "scope: resourceGroup(target.subscriptionId, target.resourceGroup)" in body
    header, _ = module_body(source, "hubQueries")
    assert "createHubWorkspace" in header and "input.env == 'dev'" in header
    assert "\noutput amplsWorkspaceIds array = createHubWorkspace ? [target.id] : []\n" in source
    common = RG_LEVEL.read_text(encoding="utf-8")
    assert "deployHubWorkspace: !deployOnlyAIGatewayNetworking" in module_body(common, "logAnalyticsTarget")[1]
    assert "[logAnalyticsWorkspaceOpInsight!.outputs.logAnalyticsWkspId], logAnalyticsTarget.outputs.amplsWorkspaceIds)" \
        in common


@pytest.mark.parametrize("hub,deploy,created", [
    ("external", True, True), ("external", False, False), ("own", True, False), ("standalone", True, False),
    ("both", True, True)])
@pytest.mark.parametrize("byo", ["", BYO])
def test_wrapper_creates_only_the_external_hub_workspace(hub, deploy, created, byo):
    template = compile_bicep(BICEP / "modules/monitoring/logAnalyticsTarget.bicep")
    parameters = {"deployHubWorkspace": deploy, "input": resolver_args(hub=hub, byo=byo)}
    assert arm_value("[variables('createHubWorkspace')]", parameters, template, ARM) is (created and not byo)


def test_workspace_properties_are_unchanged_unless_it_is_the_own_hub_workspace():
    template = compile_bicep(BICEP / "modules/logAnalyticsWorkspace.bicep")
    workspace = next(item for item in template["resources"].values()
                     if isinstance(item, dict) and item.get("type") == "Microsoft.OperationalInsights/workspaces") \
        if isinstance(template["resources"], dict) else \
        next(item for item in template["resources"] if item["type"] == "Microsoft.OperationalInsights/workspaces")
    expression = workspace["properties"]
    defaults = {"sku": "PerGB2018", "logAnalyticsWkspRentationDays": 30, "enableAMPLS": False}
    plain = arm_value(expression, {**defaults, "resourcePermissionsOnly": False}, template, ARM)
    assert "features" not in plain and plain["retentionInDays"] == 30
    hub = arm_value(expression, {**defaults, "resourcePermissionsOnly": True}, template, ARM)
    assert hub["features"] == {"enableLogAccessUsingOnlyResourcePermissions": True}
    assert {key: value for key, value in hub.items() if key != "features"} == plain


# --- Phase 3: every consumer follows the target -----------------------------------------------------------

GENAI = BICEP / "esml-genai-1"
TARGET_PHASES = ["02-core-infrastructure", "03-cognitive-services", "04-databases", "05-compute-services",
                 "06-ai-platform", "07-ml-data-platform", "09-ai-foundry-2025-v2", "09-ai-foundry-2025-v3",
                 "09-ai-foundry-2025-v4", "10-aifactory-dashboards", "11-integration"]
PIPELINE_PHASES = ["02-core-infrastructure", "03-cognitive-services", "04-databases", "05-compute-services",
                   "06-ai-platform", "07-ml-data-platform", "09-ai-foundry-2025-v4", "10-aifactory-dashboards",
                   "11-integration"]
UPDATE_PHASES = ["02-core-infrastructure", "03-cognitive-services", "04-databases", "05-compute-services",
                 "07-ml-data-platform", "09-ai-foundry-2025-v3", "09-ai-foundry-2025-v4", "11-integration"]
TARGET_VARS = ("param logAnalyticsWorkspaceId string = ''\n"
               "var laTargetSet = startsWith(logAnalyticsWorkspaceId, '/subscriptions/')\n"
               "var laTargetParts = split('${logAnalyticsWorkspaceId}/////////', '/')\n")
EXISTING_WORKSPACE = re.compile(
    r"resource \w+ 'Microsoft\.OperationalInsights/workspaces@[^']+' existing = \{\n\s*name: ([^\n]+)\n\s*scope: ?([^\n]+)")


def text(path: Path) -> str:
    return path.read_text(encoding="utf-8").replace("\r\n", "\n")


@pytest.mark.parametrize("name", TARGET_PHASES + ["../esml-project/22-main"])
def test_every_phase_looks_up_the_resolved_workspace_or_its_common_workspace(name):
    source = text(GENAI / f"{name}.bicep")
    assert TARGET_VARS in source
    for workspace, scope in EXISTING_WORKSPACE.findall(source):
        assert workspace.startswith("laTargetSet ? laTargetParts[8] : "), workspace
        assert scope.startswith("resourceGroup(laTargetSet ? laTargetParts[2] : "), scope
        assert ", laTargetSet ? laTargetParts[4] : " in scope, scope


@pytest.mark.parametrize("relative", ["applicationInsightsRGmode", "containerappsEnv", "csOpenAI",
                                      "machineLearningAIHub"])
def test_modules_prefer_the_workspace_id_over_name_and_group(relative):
    source = text(BICEP / f"modules/{relative}.bicep")
    assert "param logAnalyticsWorkspaceResourceId string = ''\n" in source
    lookups = EXISTING_WORKSPACE.findall(source)
    assert lookups
    for workspace, scope in lookups:
        assert workspace.startswith("laTargetSet ? laTargetParts[8] : ")
        assert scope.startswith("resourceGroup(laTargetSet ? laTargetParts[2] : subscription().subscriptionId, ")


@pytest.mark.parametrize("value,expected", [
    ("", None), ("$(logAnalyticsWorkspaceId)", None), (BYO, (HUB, "rg-lz-logs", "la-lz"))])
def test_a_phase_uses_only_a_real_workspace_id(value, expected):
    template = compile_bicep(GENAI / "09-ai-foundry-2025-v4.bicep")
    parameters = {"logAnalyticsWorkspaceId": value}
    assert arm_value("[variables('laTargetSet')]", parameters, template, ARM) is (expected is not None)
    if expected:
        parts = arm_value("[variables('laTargetParts')]", parameters, template, ARM)
        assert (parts[2], parts[4], parts[8]) == expected


def test_services_use_the_resolved_workspace_from_their_context():
    for name in ("aiSearchDeployment", "postgresqlDeployment", "containerAppsDeployment"):
        source = text(BICEP / f"modules/services/{name}.bicep")
        assert "var laTargetId = startsWith(context.names.logAnalyticsWorkspaceId, '/subscriptions/') ? " in source
        assert "logAnalyticsWorkspaceId: resourceId(" not in source, name
    context = text(BICEP / "modules/common/CmnServiceDeploymentContext.bicep")
    assert "    logAnalyticsWorkspaceId: logAnalyticsWorkspaceId\n" in context
    for name in ("03b-ai-search", "04b-postgresql", "05b-container-apps"):
        assert "    logAnalyticsWorkspaceId: logAnalyticsWorkspaceId\n" in text(GENAI / f"{name}.bicep"), name
    for name in ("03-cognitive-services", "04-databases", "05-compute-services"):
        source = text(GENAI / f"{name}.bicep")
        assert "        laWorkspaceName: laWorkspaceName\n        logAnalyticsWorkspaceId: logAnalyticsWorkspaceId\n" \
            in source, name


DIAGNOSTIC_MODULE = re.compile(r"^module \w+ '[^']*diagnostics/[^']*' = if ?\((.*)\) ?\{$", re.M)


@pytest.mark.parametrize("name", UPDATE_PHASES)
def test_update_diagnostic_settings_reaches_every_diagnostic_of_an_existing_resource(name):
    source = text(GENAI / f"{name}.bicep")
    assert "\nparam updateDiagnosticSettings bool = false\n" in source
    guards = DIAGNOSTIC_MODULE.findall(source)
    assert guards
    for condition in guards:
        for exists in re.findall(r"!(\w+Exists)\b", condition):
            assert f"(!{exists} || updateDiagnosticSettings)" in condition or \
                "|| updateDiagnosticSettings)" in condition, condition
        if "updateAIFoundry" in condition:
            assert "|| updateAIFoundry || updateDiagnosticSettings)" in condition


@pytest.mark.parametrize("path,expected", [(ADO_SERVICES, "$({})"), (GHA_PHASE, "${{{{ env.{} }}}}")])
def test_both_providers_hand_the_workspace_and_the_update_switch_to_every_phase(path, expected):
    found = {}
    for item in deployments(load_pipeline(path)):
        found.setdefault(item.module.removesuffix(".bicep"), []).append(item)
    for name in PIPELINE_PHASES:
        assert found.get(name), name
        for item in found[name]:
            assert item.parameters["logAnalyticsWorkspaceId"] == expected.format("logAnalyticsWorkspaceId"), item.name
            if name in UPDATE_PHASES:
                assert item.parameters["updateDiagnosticSettings"] == expected.format("updateDiagnosticSettings"), \
                    item.name


def test_workspace_step_runs_in_every_deploying_phase(tmp_path):
    steps = load_pipeline(ADO_SERVICES)["steps"]
    ado = next(step for step in steps if step.get("displayName") == "61-foundation-logging-preflight")
    assert ado["condition"] == "and(ne(variables['deleteAllServicesForProject'], 'true'), succeeded())"
    gha = next(step for step in load_pipeline(GHA_PHASE)["jobs"]["deploy-project"]["steps"]
               if step.get("name") == "61-foundation-logging-preflight")
    assert gha["if"] == "env.deleteAllServicesForProject != 'true'"
    assert load_pipeline(GHA_PHASE)["jobs"]["deploy-project"]["env"]["updateDiagnosticSettings"] == \
        "${{ vars.UPDATE_DIAGNOSTIC_SETTINGS || 'false' }}"


def test_preflight_publishes_the_workspace_for_the_phases_that_follow(tmp_path, capsys):
    module = preflight()
    target = resolve(hub="external")
    github_env = tmp_path / "github_env"
    environ = {"enableHubLoggingWorkspace": "true", "GITHUB_ENV": str(github_env)}
    assert module.check(STAGE, "61-foundation", "github", environ, FakeAz(target)) == 0
    assert github_env.read_text() == f"logAnalyticsWorkspaceId={target['id']}\n"
    assert module.check(STAGE, "61-foundation", "azure-devops", {"enableHubLoggingWorkspace": "false"}, FakeAz()) == 0
    assert "##vso[task.setvariable variable=logAnalyticsWorkspaceId]\n" in capsys.readouterr().out
    # A missing workspace publishes nothing: the run stops.
    github_env.write_text("")
    assert module.check(STAGE, "61-foundation", "github", environ, FakeAz(target, exists=False)) == 1
    assert github_env.read_text() == ""


def test_common_key_vault_settings_follow_the_target_only_with_hub_logging():
    source = text(RG_LEVEL)
    expected = ("    logAnalyticsWorkspaceId: enableHubLoggingWorkspace ? logAnalyticsTarget.outputs.target.id : "
                "logAnalyticsWorkspaceOpInsight!.outputs.logAnalyticsWkspId\n")
    # Both vaults, plus the shared registry and the admin VM (Phase 4).
    assert source.count(expected) == 4
    for symbol in ("kvCmnDiagnostics", "kvAdminDiagnostics"):
        assert expected in module_body(source, symbol)[1] + "\n", symbol


def test_dashboards_keep_an_explicit_workspace_override():
    source = text(GENAI / "10-aifactory-dashboards.bicep")
    assert ("myProjectLogAnalyticsResourceId: !empty(myProjectLogAnalyticsResourceId) ? myProjectLogAnalyticsResourceId"
            " : (laTargetSet ? logAnalyticsWorkspaceId : '')") in source
    # The agent monitoring workbook reads the workspace the operator names (test_agent_monitoring_workbook.py).
    assert "workspaceResourceId: agentMonitoringWorkspaceResourceId\n" in source


# --- Phase 4: coverage gaps -------------------------------------------------------------------------------

LA13 = ("enableHubLoggingWorkspace ? logAnalyticsTarget.outputs.target.id : "
        "logAnalyticsWorkspaceOpInsight!.outputs.logAnalyticsWkspId")
VM_MODULE = BICEP / "modules/virtualMachinePrivate.bicep"
VM_MONITORING = BICEP / "modules/monitoring/vmMonitoring.bicep"
AKS = BICEP / "modules/aksCluster.bicep"
TEMPLATE_DEFAULTS = {"skipDiagACR": "false", "skipDiagAPIM": "false", "enableVmMonitoring": "true",
                     "enableAksContainerInsights": "false", "skipDiagAOAI": "false", "skipDiagDocIntelligence": "false"}


def condition(source: str, symbol: str) -> str:
    header, _ = module_body(source, symbol)
    return re.sub(r"\s+", "", header.split("= if", 1)[1].rsplit("{", 1)[0])


def test_shared_registry_logs_to_the_common_target_unless_skipped():
    source = text(RG_LEVEL)
    assert "param skipDiagACR bool = false\n" in source
    header, body = module_body(source, "acrCmnDiagnostics")
    assert "containerRegistryDiagnostics.bicep" in header
    assert condition(source, "acrCmnDiagnostics") == "(!deployOnlyAIGatewayNetworking&&!skipDiagACR)"
    assert f"logAnalyticsWorkspaceId: {LA13}\n" in body
    assert "containerRegistryName: acrCommonName\n" in body and "acrCommon\n" in body


def test_project_registry_diagnostics_honor_the_skip_flag():
    source = text(GENAI / "02-core-infrastructure.bicep")
    assert "param skipDiagACR bool = false\n" in source
    assert condition(source, "containerRegistryDiagnostics") == (
        "((!acrProjectExists||updateDiagnosticSettings)&&!useCommonACR&&!skipDiagACR)")


def test_document_intelligence_and_existing_openai_send_logs_by_default():
    source = text(GENAI / "03-cognitive-services.bicep")
    assert "param skipDiagAOAI bool = false\n" in source
    assert "param skipDiagDocIntelligence bool = false\n" in source


def test_vm_monitoring_module_installs_the_agent_and_routes_guest_data_to_the_workspace():
    source = text(VM_MONITORING)
    assert "publisher: 'Microsoft.Azure.Monitor'" in source
    assert "osType == 'Windows' ? 'AzureMonitorWindowsAgent' : 'AzureMonitorLinuxAgent'" in source
    assert "enableAutomaticUpgrade: true" in source
    # Azure Monitor requires the rule in the region of its Log Analytics destination; ARM needs it at deploy start.
    assert "param workspaceLocation string\n" in source and "location: workspaceLocation\n" in source
    assert "workspaceResourceId: logAnalyticsWorkspaceId\n" in source
    assert "'Microsoft-Event'" in source and "'Microsoft-Syslog'" in source and "'Microsoft-Perf'" in source
    association = source[source.index("resource dataCollectionRuleAssociation"):]
    assert "scope: vm\n" in association and "dataCollectionRuleId: dataCollectionRule.id" in association
    assert "azureMonitorAgent\n" in association
    template = compile_bicep(VM_MONITORING)
    assert {"vmName", "location", "osType", "logAnalyticsWorkspaceId", "workspaceLocation"} <= template["parameters"].keys()


def test_vm_module_monitors_only_when_asked_and_given_a_workspace():
    source = text(VM_MODULE)
    assert "param enableVmMonitoring bool = false\n" in source
    assert "param logAnalyticsWorkspaceId string = ''\n" in source
    assert condition(source, "monitoring") == "(enableVmMonitoring&&!empty(logAnalyticsWorkspaceId))"
    _, body = module_body(source, "monitoring")
    assert "logAnalyticsWorkspaceId: logAnalyticsWorkspaceId\n" in body and "securityExtensions\n" in body
    assert "workspaceLocation: monitoringWorkspace!.location\n" in body


@pytest.mark.parametrize("path,symbol,workspace,guard", [
    (RG_LEVEL, "vmPrivate", LA13, "(enableAdminVM&&!deployOnlyAIGatewayNetworking)"),
    (GENAI / "02-core-infrastructure.bicep", "vmPrivate", "logAnalyticsWorkspace.id",
     "(enableProjectVM==true&&(!vmExists||enableVmBackup||enableVmMonitoring))"),
])
def test_admin_and_project_vms_are_monitored_by_default(path, symbol, workspace, guard):
    source = text(path)
    assert "param enableVmMonitoring bool = true\n" in source
    assert condition(source, symbol) == guard
    _, body = module_body(source, symbol)
    assert "enableVmMonitoring: enableVmMonitoring\n" in body
    assert f"logAnalyticsWorkspaceId: {workspace}\n" in body


def test_aks_container_insights_is_optional_and_uses_managed_identity_and_container_log_v2():
    source = text(AKS)
    assert "param enableContainerInsights bool = false\n" in source
    assert "var containerInsights = enableContainerInsights && sendToLogAnalytics\n" in source
    assert "useAADAuth: 'true'" in source
    assert condition(source, "containerInsightsRule") == "(!aksExists&&containerInsights)"
    _, body = module_body(source, "containerInsightsRule")
    assert "workspaceLocation: containerInsightsWorkspace!.location\n" in body
    rule = text(BICEP / "modules/monitoring/aksContainerInsights.bicep")
    assert "'Microsoft-ContainerInsights-Group-Default'" in rule and "enableContainerLogV2: true" in rule
    assert "location: workspaceLocation\n" in rule and "workspaceResourceId: logAnalyticsWorkspaceResourceId\n" in rule
    association = rule[rule.index("resource containerInsightsAssociation"):]
    assert "name: 'ContainerInsightsExtension'" in association and "scope: aksCluster\n" in association
    compute = text(GENAI / "05-compute-services.bicep")
    assert "param enableAksContainerInsights bool = false\n" in compute
    for symbol in ("aksDev", "aksTestProd"):
        _, body = module_body(compute, symbol)
        assert "enableContainerInsights: enableAksContainerInsights\n" in body, symbol


LOAD_BALANCER_DIAGNOSTICS = BICEP / "modules/diagnostics/loadBalancerDiagnostics.bicep"
AKS_DIAGNOSTICS = BICEP / "modules/diagnostics/aksDiagnostics.bicep"


def test_aks_managed_load_balancer_sends_health_events_and_metrics():
    rule = text(LOAD_BALANCER_DIAGNOSTICS)
    assert "resource loadBalancer 'Microsoft.Network/loadBalancers@" in rule and "existing = {" in rule
    # A Standard Load Balancer has exactly these two categories (Basic has none).
    assert "category: 'LoadBalancerHealthEvent'" in rule and "category: 'AllMetrics'" in rule
    assert "logAnalyticsDestinationType: 'Dedicated'" in rule and "scope: loadBalancer\n" in rule
    source = text(AKS)
    assert "param enableLoadBalancerDiagnostics bool = true\n" in source
    # AKS creates the 'kubernetes' Standard Load Balancer in the node resource group for outbound type loadBalancer.
    assert ("var loadBalancerLogs = sendToLogAnalytics && enableLoadBalancerDiagnostics && "
            "outboundType == 'loadBalancer' && toLower(loadBalancerSku) == 'standard'\n") in source
    assert condition(source, "loadBalancerDiagnostics") == "(!aksExists&&loadBalancerLogs)"
    header, body = module_body(source, "loadBalancerDiagnostics")
    assert "'diagnostics/loadBalancerDiagnostics.bicep'" in header
    assert "scope: resourceGroup(nodeResourceGroup)\n" in body and "loadBalancerName: 'kubernetes'\n" in body
    assert "aksCluster\n" in body.split("dependsOn", 1)[1]


def test_an_existing_aks_cluster_gets_its_settings_with_update_diagnostic_settings():
    wrapper = text(AKS_DIAGNOSTICS)
    assert "resource aksCluster 'Microsoft.ContainerService/managedClusters@" in wrapper and "existing = {" in wrapper
    # The same setting name as aksCluster.bicep, so a rerun updates it instead of adding a second one.
    assert "name: 'aks-control-plane-to-log-analytics'" in wrapper and "scope: aksCluster\n" in wrapper
    assert "'kube-audit-admin'" in wrapper and "'kube-apiserver'" not in wrapper
    assert condition(wrapper, "loadBalancerDiagnostics") == "(loadBalancerLogs)"
    assert "managedClusters@2025-05-01' = " not in wrapper  # the cluster itself is never deployed here
    compute = text(GENAI / "05-compute-services.bicep")
    assert condition(compute, "aksDiagnosticsExisting") == (
        "(aksExists&&updateDiagnosticSettings&&!empty(aksSubnetIdResolved)&&enableAKS)")
    header, body = module_body(compute, "aksDiagnosticsExisting")
    assert "'../modules/diagnostics/aksDiagnostics.bicep'" in header
    for line in ("name: aksClusterName", "nodeResourceGroup: aksNodeResourceGroupName", "outboundType: aksOutboundType",
                 "loadBalancerSku: aksLoadBalancerSku", "logAnalyticsWorkspaceResourceId: logAnalyticsWorkspace.id"):
        assert line + "\n" in body, line


def test_logic_apps_consumption_sends_logs_and_metrics_to_the_workspace():
    _, body = module_body(text(GENAI / "11-integration.bicep"), "logicAppConsumption")
    settings = body[body.index("diagnosticSettings: ["):]
    assert "workspaceResourceId: logAnalyticsWorkspace.id\n" in settings
    assert "categoryGroup: 'allLogs'" in settings and "category: 'AllMetrics'" in settings


def test_postgresql_capacity_deployment_receives_the_diagnostic_level_from_both_providers():
    spec = importlib.util.spec_from_file_location("_capacity", BICEP / "scripts/deploy-capacity-resource.py")
    capacity = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = capacity
    spec.loader.exec_module(capacity)
    template = {"parameters": {"diagnosticSettingLevel": {"type": "string", "defaultValue": "silver"}}}
    for name in ("diagnosticSettingLevel", "DIAGNOSTICSETTINGLEVEL"):  # GitHub job env, Azure DevOps variable
        environment = {key.upper(): value for key, value in {name: "gold"}.items()}
        result = capacity.deployment_parameters(template, {"parameters": {}}, environment, {})
        assert result["parameters"]["diagnosticSettingLevel"] == {"value": "gold"}
    assert "param diagnosticSettingLevel string" in text(GENAI / "04b-postgresql.bicep")
    phase_env = load_pipeline(GHA_PHASE)["jobs"]
    assert all(job.get("env", {}).get("diagnosticSettingLevel") for job in phase_env.values())
    variables = load_pipeline(CLS / "azure-devops/esml-yaml-pipelines/variables/variables.yaml")["variables"]
    assert variables["diagnosticSettingLevel"]


@pytest.mark.parametrize("path,module,names,expected", [
    (ADO_COMMON, "13-rgLevel.bicep", ("skipDiagACR", "enableVmMonitoring"), "$({})"),
    (GHA_COMMON, "13-rgLevel.bicep", ("skipDiagACR", "enableVmMonitoring"), "${{{{ env.{} }}}}"),
    (ADO_SERVICES, "02-core-infrastructure.bicep", ("skipDiagACR", "enableVmMonitoring"), "$({})"),
    (GHA_PHASE, "02-core-infrastructure.bicep", ("skipDiagACR", "enableVmMonitoring"), "${{{{ env.{} }}}}"),
    (ADO_SERVICES, "05-compute-services.bicep", ("enableAksContainerInsights",), "$({})"),
    (GHA_PHASE, "05-compute-services.bicep", ("enableAksContainerInsights",), "${{{{ env.{} }}}}"),
])
def test_both_providers_pass_the_coverage_settings(path, module, names, expected):
    found = [item for item in deployments(load_pipeline(path)) if item.module == module]
    assert found
    for item in found:
        for name in names:
            assert item.parameters[name] == expected.format(name), (item.name, name)


def test_github_jobs_default_the_coverage_settings_like_the_templates():
    variables = {"skipDiagACR": "SKIP_DIAG_ACR", "enableVmMonitoring": "ENABLE_VM_MONITORING",
                 "enableAksContainerInsights": "ENABLE_AKS_CONTAINER_INSIGHTS",
                 "skipDiagAOAI": "SKIP_DIAG_AOAI", "skipDiagDocIntelligence": "SKIP_DIAG_DOC_INTELLIGENCE"}
    common = {job: env for job, env in gha_jobs_env(GHA_COMMON).items() if job.startswith("common-")}
    for job, env in common.items():
        for name in ("skipDiagACR", "enableVmMonitoring"):
            assert env[name] == f"${{{{ vars.{variables[name]} || '{TEMPLATE_DEFAULTS[name]}' }}}}", (job, name)
    for job, env in gha_jobs_env(GHA_PHASE).items():
        for name, variable in variables.items():
            assert env[name] in (f"${{{{ vars.{variable} || '{TEMPLATE_DEFAULTS[name]}' }}}}",
                                 f"\"${{{{ vars.{variable} || '{TEMPLATE_DEFAULTS[name]}' }}}}\""), (job, name)


def test_the_settings_script_defaults_match_the_templates():
    settings = logging_settings().SETTINGS
    for name in ("skipDiagACR", "skipDiagAPIM", "enableVmMonitoring", "enableAksContainerInsights"):
        assert settings[name] == (TEMPLATE_DEFAULTS[name], "bool"), name


def test_registry_diagnostics_use_the_name_the_registry_gets_in_azure():
    """containerRegistry.bicep drops the dashes; 13-rgLevel passed acrcommon...-001dev and Azure answered ResourceNotFound."""
    bicep = Path(__file__).resolve().parents[3] / "aifactory" / "bicep"
    module = (bicep / "modules" / "containerRegistry.bicep").read_text(encoding="utf-8")
    assert "var containerRegistryNameCleaned = replace(containerRegistryName, '-', '')" in module
    common = (bicep / "esml-common" / "main" / "13-rgLevel.bicep").read_text(encoding="utf-8")
    name = re.search(r"^var acrCommonName = (.+?)\r?$", common, re.M)[1]
    assert re.fullmatch(r"replace\('acrcommon.+', ?'-', ?''\)", name)
    diagnostics = common[common.index("module acrCmnDiagnostics"):]
    assert "containerRegistryName: acrCommonName" in diagnostics[:diagnostics.index("dependsOn")]
