"""Offline tests of apply-logging-only.py: the logging settings on an existing factory, without a full redeploy."""
from __future__ import annotations

import importlib.util
import json
import re
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
BICEP = ROOT / "environment_setup" / "aifactory" / "bicep"
SPEC = importlib.util.spec_from_file_location("apply_logging_only", BICEP / "scripts" / "apply-logging-only.py")
engine = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = engine
SPEC.loader.exec_module(engine)
TEMPLATES = BICEP / "copy_to_local_settings"
ADO = TEMPLATES / "azure-devops/esml-yaml-pipelines/esml-infra-project/infra-project-logging.yaml"
GHA = TEMPLATES / "github-actions/infra-project-logging.yml"

SUB = "11111111-1111-4111-8111-111111111111"
TENANT = "44444444-4444-4444-8444-444444444444"
COMMON = f"/subscriptions/{SUB}/resourceGroups/fx-esml-common-sdc-dev-001"
PROJECT = f"/subscriptions/{SUB}/resourceGroups/fx-esml-project001-sdc-dev-001-rg"
HUB_RG = f"/subscriptions/{SUB}/resourceGroups/hub-rg"
OWN = COMMON + "/providers/Microsoft.OperationalInsights/workspaces/la-cmn-sdc-dev-abcde-001"
HUB = HUB_RG + "/providers/Microsoft.OperationalInsights/workspaces/la-esaf-hub-sdc"
POLICY = f"/subscriptions/{SUB}/resourceGroups/gov/providers/Microsoft.OperationalInsights/workspaces/gov-la"
VAULT = COMMON + "/providers/Microsoft.KeyVault/vaults/kv-cmndev-abcde-001"
ACR = COMMON + "/providers/Microsoft.ContainerRegistry/registries/acrcommonabcde"


def payload(**logging):
    dev = {"tenantId": TENANT, "dev_sub_id": SUB, "project_number_000": "001", "admin_location": "swedencentral",
           "admin_locationSuffix": "sdc", "admin_aifactoryPrefixRG": "fx-", "admin_aifactorySuffixRG": "-001",
           "dev_service_connection": "existing-dev", **logging}
    return {"dev": dev, "stage_prod": dict(dev)}


HUB_ON = {"enableHubLoggingWorkspace": "true", "centralDnsZoneByPolicyInHub": "true",
          "privDnsSubscription_param": SUB, "privDnsResourceGroup_param": "hub-rg", "logAnalyticsRetentionDays": "365"}


def setting(name, workspace, **extra):
    return {"name": name, "properties": {"workspaceId": workspace, "logs": [
        {"category": "AuditEvent", "categoryGroup": None, "enabled": True, "retentionPolicy": {"enabled": False, "days": 0}}],
        "metrics": [], "logAnalyticsDestinationType": None, **extra}}


class FakeAzure:
    """An in-memory subscription behind the engine's port: get, list, put, patch, deploy."""

    def __init__(self, resources=(), settings=None, retention=30, hub=None):
        self.items = {}
        self.settings = {k.lower(): list(v) for k, v in (settings or {}).items()}
        self.writes = []
        self.groups = {COMMON.split("/")[-1], PROJECT.split("/")[-1], "hub-rg"}
        self.add(OWN, properties={"retentionInDays": retention}, location="swedencentral")
        if hub is not None:
            self.add(HUB, properties={"retentionInDays": hub}, location="swedencentral")
        for item in resources:
            self.add(**item) if isinstance(item, dict) else self.add(item)

    def add(self, id, **fields):
        parts = id.split("/")
        self.items[id.lower()] = {"id": id, "name": parts[-1], "type": f"{parts[6]}/{parts[7]}", **fields}

    def group_names(self, subscription):
        return sorted(self.groups)

    def resources(self, subscription, group):
        return [v for k, v in self.items.items() if f"/resourcegroups/{group.lower()}/" in k]

    def get(self, resource_id, api):
        return self.items.get(resource_id.lower())

    def diagnostics(self, resource_id):
        return self.settings.get(resource_id.lower(), [])

    def put_setting(self, resource_id, name, properties):
        self.writes.append(("setting", resource_id, name, properties))
        rows = self.settings.setdefault(resource_id.lower(), [])
        rows[:] = [r for r in rows if r["name"] != name] + [{"name": name, "properties": properties}]

    def patch(self, resource_id, api, body):
        self.writes.append(("patch", resource_id, body))
        self.items[resource_id.lower()]["properties"].update(body["properties"])

    def put(self, resource_id, api, body):
        self.writes.append(("put", resource_id, body))
        self.items[resource_id.lower()].update(body)

    def deploy(self, group_id, template, parameters):
        self.writes.append(("deploy", group_id, template, parameters))
        if template == engine.HUB_TEMPLATE:
            self.add(HUB, properties={"retentionInDays": parameters["retentionInDays"]}, location="swedencentral")
        else:
            workspace = parameters.get("logAnalyticsWorkspaceId") or parameters["logAnalyticsWorkspaceResourceId"]
            name = next(v for k, v in parameters.items() if k.lower().endswith("name"))
            resource = next(v["id"] for v in self.items.values() if v["name"] == name)
            self.settings.setdefault(resource.lower(), []).append(setting("diag-" + name, workspace))


def request(data=None, scope="factory", **options):
    return engine.request_from(data or payload(), "dev", "001", scope=scope, **options)


def actions(plan, kind=None):
    return [a for a in plan.actions if kind is None or a.kind == kind]


def test_a_factory_without_the_settings_in_its_file_keeps_its_workspace_and_retention():
    azure = FakeAzure([VAULT], {VAULT: [setting("diag-to-law-cmn", OWN)]})
    plan = engine.build_plan(request(), azure)
    assert plan.target == OWN and not plan.changes
    assert [a.kind for a in actions(plan, "keep")] and azure.writes == []


def test_an_existing_setting_is_moved_by_its_destination_never_by_its_name():
    """Spider: diag-to-law-cmn, default and eventHubDiagnostics are older names of ESAF's own settings."""
    azure = FakeAzure([VAULT], {VAULT: [setting("diag-to-law-cmn", OWN)]}, hub=365)
    plan = engine.build_plan(request(payload(**HUB_ON)), azure)
    assert [(a.resource, a.setting) for a in actions(plan, "move")] == [(VAULT, "diag-to-law-cmn")]
    assert not actions(plan, "create")
    engine.apply_plan(plan, azure)
    assert [s["name"] for s in azure.diagnostics(VAULT)] == ["diag-to-law-cmn"]
    moved = azure.diagnostics(VAULT)[0]["properties"]
    assert moved["workspaceId"] == HUB
    assert moved["logs"] == [{"category": "AuditEvent", "enabled": True}]


def test_a_move_keeps_every_other_destination():
    storage = COMMON + "/providers/Microsoft.Storage/storageAccounts/archive"
    azure = FakeAzure([VAULT], {VAULT: [setting("default", OWN, storageAccountId=storage,
                                                logAnalyticsDestinationType="Dedicated")]}, hub=365)
    engine.apply_plan(engine.build_plan(request(payload(**HUB_ON)), azure), azure)
    moved = azure.diagnostics(VAULT)[0]["properties"]
    assert (moved["storageAccountId"], moved["logAnalyticsDestinationType"]) == (storage, "Dedicated")


def test_policy_settings_are_never_touched_and_do_not_count_as_esaf_logging():
    azure = FakeAzure([VAULT], {VAULT: [setting("setByPolicy-Governance", POLICY)]})
    plan = engine.build_plan(request(), azure)
    assert [a.resource for a in plan.changes] == [VAULT] and plan.changes[0].kind == "create"
    engine.apply_plan(plan, azure)
    assert azure.diagnostics(VAULT)[0] == setting("setByPolicy-Governance", POLICY)


def test_a_setting_that_already_sends_to_the_target_blocks_a_second_one():
    """Azure refuses two settings that send one category to one workspace (Data sink is already used)."""
    azure = FakeAzure([VAULT], {VAULT: [setting("setByPolicy-x", HUB), setting("diag-kv", OWN)]}, hub=365)
    plan = engine.build_plan(request(payload(**HUB_ON)), azure)
    assert not [a for a in plan.changes if a.resource == VAULT]
    assert "setByPolicy-x" in next(a for a in actions(plan, "manual") if a.resource == VAULT).reason


def test_a_missing_setting_is_created_with_the_accelerators_own_module():
    azure = FakeAzure([ACR])
    plan = engine.build_plan(request(), azure)
    engine.apply_plan(plan, azure)
    assert azure.writes == [("deploy", COMMON, "modules/diagnostics/containerRegistryDiagnostics.bicep",
                             {"containerRegistryName": "acrcommonabcde", "logAnalyticsWorkspaceId": OWN,
                              "diagnosticSettingLevel": "silver"})]


def test_skip_switches_stop_new_settings():
    plan = engine.build_plan(request(payload(skipDiagACR="true")), FakeAzure([ACR]))
    assert not plan.changes
    assert "skipDiagACR" in next(a for a in actions(plan, "skip") if a.resource == ACR).reason


@pytest.mark.parametrize("kind,switch", [("OpenAI", "skipDiagAOAI"), ("AIServices", "skipDiagAIServices"),
                                         ("FormRecognizer", "skipDiagDocIntelligence"), ("SpeechServices", "skipDiagSpeech")])
def test_each_ai_service_follows_its_own_switch(kind, switch):
    account = PROJECT + "/providers/Microsoft.CognitiveServices/accounts/ai"
    azure = FakeAzure([{"id": account, "kind": kind}])
    assert engine.build_plan(request(payload(**{switch: "false"})), azure).changes[0].kind == "create"
    assert not engine.build_plan(request(payload(**{switch: "true"})), azure).changes


def test_the_hub_workspace_is_created_first_and_retention_reaches_both_workspaces():
    azure = FakeAzure([VAULT], {VAULT: [setting("diag-kv", OWN)]})
    plan = engine.build_plan(request(payload(**HUB_ON)), azure)
    assert [a.kind for a in plan.changes] == ["create-hub", "retention", "move"]
    engine.apply_plan(plan, azure)
    assert azure.writes[0][:3] == ("deploy", HUB_RG, engine.HUB_TEMPLATE)
    assert azure.items[OWN.lower()]["properties"]["retentionInDays"] == 365
    assert azure.items[HUB.lower()]["properties"]["retentionInDays"] == 365
    assert not engine.build_plan(request(payload(**HUB_ON)), azure).changes, "a second run changes nothing"


def test_a_new_hub_workspace_gets_the_tags_and_the_core_team_like_the_common_pipeline():
    team = "55555555-5555-4555-8555-555555555555"
    data = payload(**HUB_ON, technical_admins_ad_object_id=f"{team.upper()}, null", tags='{"CostCenter": "1"}')
    sent = engine.build_plan(request(data), FakeAzure()).changes[0].payload["parameters"]
    assert (sent["readerObjectIds"], sent["tags"]) == ([team], {"CostCenter": "1"})
    data["dev"]["tags"] = '{"AIF-Persona-Access": "groups-v1"}'
    assert engine.build_plan(request(data), FakeAzure()).changes[0].payload["parameters"]["readerObjectIds"] == []


def test_a_shorter_retention_deletes_logs_so_it_needs_an_explicit_yes():
    azure = FakeAzure(retention=365)
    plan = engine.build_plan(request(), azure)
    assert not plan.changes and "365" in actions(plan, "manual")[0].reason
    assert engine.build_plan(request(allow_shorter_retention=True), azure).changes[0].kind == "retention"


def test_a_workspace_the_customer_brought_is_used_but_never_changed():
    byo = f"/subscriptions/{SUB}/resourceGroups/central/providers/Microsoft.OperationalInsights/workspaces/company"
    azure = FakeAzure([VAULT], {VAULT: [setting("diag-kv", OWN)]})
    azure.add(byo, properties={"retentionInDays": 90}, location="swedencentral")
    data = payload(enableHubLoggingWorkspace="true", hubLogAnalyticsWorkspaceId=byo, logAnalyticsRetentionDays="365")
    plan = engine.build_plan(request(data), azure)
    assert plan.target == byo
    assert byo not in [a.resource for a in plan.changes]


def test_a_missing_byo_workspace_stops_before_any_write():
    byo = f"/subscriptions/{SUB}/resourceGroups/central/providers/Microsoft.OperationalInsights/workspaces/none"
    with pytest.raises(engine.LoggingError, match="does not exist"):
        engine.build_plan(request(payload(enableHubLoggingWorkspace="true", hubLogAnalyticsWorkspaceId=byo)), FakeAzure())


def test_overrides_win_over_the_file_and_are_checked():
    asked = request(overrides={"logAnalyticsRetentionDays": "365"})
    assert asked.settings["logAnalyticsRetentionDays"] == "365" and asked.differs_from_file == ["logAnalyticsRetentionDays"]
    with pytest.raises(engine.LoggingError, match="7 to 730"):
        request(overrides={"logAnalyticsRetentionDays": "5"})
    with pytest.raises(engine.LoggingError, match="cmk"):
        request(overrides={"cmk": "true"})


def test_scopes_common_project_and_every_project_of_the_factory():
    second = PROJECT.replace("project001", "project002")
    ids = [VAULT, *(g + "/providers/Microsoft.KeyVault/vaults/kv-" + n for g, n in ((PROJECT, "p1"), (second, "p2")))]
    azure = FakeAzure(ids)
    azure.groups |= {second.split("/")[-1], "fx-esml-project003-sdc-test-001-rg", "other-esml-project001-sdc-dev-001-rg"}
    found = lambda scope: [a.resource for a in engine.build_plan(request(scope=scope), azure).changes]
    assert found("common") == ids[:1] and found("project") == ids[1:2] and sorted(found("factory")) == sorted(ids)


def test_a_project_scope_never_changes_the_shared_workspace():
    plan = engine.build_plan(request(payload(logAnalyticsRetentionDays="365"), scope="project"), FakeAzure())
    assert not plan.changes and "common" in actions(plan, "manual")[0].reason


def test_the_vm_rule_follows_the_workspace_only_within_its_region():
    dcr = COMMON + "/providers/Microsoft.Insights/dataCollectionRules/dcr-dsvm"
    rule = {"id": dcr, "location": "swedencentral", "kind": "Windows", "tags": {"a": "b"}, "properties": {
        "immutableId": "dcr-1", "provisioningState": "Succeeded", "dataSources": {"x": 1}, "dataFlows": [],
        "destinations": {"logAnalytics": [{"name": "logAnalytics", "workspaceResourceId": OWN, "workspaceId": "g"}]}}}
    azure = FakeAzure([rule], hub=365)
    engine.apply_plan(engine.build_plan(request(payload(**HUB_ON)), azure), azure)
    body = next(w for w in azure.writes if w[0] == "put")[2]
    assert body["properties"]["destinations"]["logAnalytics"] == [{"name": "logAnalytics", "workspaceResourceId": HUB}]
    assert set(body["properties"]) == {"dataSources", "dataFlows", "destinations"} and body["tags"] == {"a": "b"}
    azure = FakeAzure([{**rule, "location": "westeurope"}], hub=365)
    plan = engine.build_plan(request(payload(**HUB_ON)), azure)
    assert "region" in next(a for a in actions(plan, "manual") if a.resource == dcr).reason


def test_storage_services_are_moved_one_by_one():
    account = PROJECT + "/providers/Microsoft.Storage/storageAccounts/sa"
    blob = account + "/blobServices/default"
    azure = FakeAzure([account], {account: [setting("diag-sa", OWN)], blob: [setting("diag-sa-blob", OWN)]}, hub=365)
    plan = engine.build_plan(request(payload(**HUB_ON)), azure)
    assert {a.resource for a in actions(plan, "move")} == {account, blob} and not actions(plan, "create")


def test_what_cannot_move_is_reported_not_hidden():
    insight = PROJECT + "/providers/Microsoft.Insights/components/appi"
    azure = FakeAzure([{"id": insight}], hub=365)
    plan = engine.build_plan(request(payload(**HUB_ON)), azure)
    assert insight in [a.resource for a in actions(plan, "manual")]
    assert insight not in [a.resource for a in engine.build_plan(request(), azure).actions]


def test_apply_reports_one_failure_and_still_does_the_rest():
    azure = FakeAzure([VAULT, ACR], {VAULT: [setting("a", OWN)], ACR: [setting("b", OWN)]}, hub=365)
    original = azure.put_setting

    def put(resource, name, properties):
        if resource == VAULT:
            raise engine.LoggingError("AuthorizationFailed")
        original(resource, name, properties)
    azure.put_setting = put
    failures = engine.apply_plan(engine.build_plan(request(payload(**HUB_ON)), azure), azure)
    assert len(failures) == 1 and "AuthorizationFailed" in failures[0]
    assert azure.diagnostics(ACR)[0]["properties"]["workspaceId"] == HUB


def test_the_report_is_json_with_counts():
    azure = FakeAzure([VAULT], {VAULT: [setting("diag-kv", OWN)]}, hub=365)
    report = json.loads(json.dumps(engine.build_plan(request(payload(**HUB_ON)), azure).as_dict()))
    assert report["contract_version"] == 1 and report["target_workspace_id"] == HUB
    assert report["counts"]["move"] == 1 and report["scope"] == "factory"


def test_every_module_in_the_map_exists_and_takes_the_parameters_the_engine_sends():
    for service in engine.SERVICES.values():
        if not service.module:
            continue
        text = (BICEP / service.module).read_text(encoding="utf-8")
        declared = set(re.findall(r"^param (\w+)", text, re.M))
        required = {n for n, rest in re.findall(r"^param (\w+) ([^\n]*)", text, re.M) if "=" not in rest}
        sent = {service.name_parameter, service.workspace_parameter, *service.extra}
        assert sent <= declared, service.module
        assert required <= sent | set(service.computed), service.module


def test_the_factory_api_sends_the_configuration_as_a_run_specific_secret(monkeypatch, tmp_path, capsys):
    assert engine.protected_configuration({}) is None
    assert engine.protected_configuration({"AIFACTORY_CONFIG_JSON": "$(AIFACTORY_CONFIG_JSON)"}) is None
    assert engine.protected_configuration({"AIFACTORY_CONFIG_JSON": '{"dev": {}}'}) == {"dev": {}}
    with pytest.raises(engine.LoggingError, match="not a JSON object"):
        engine.protected_configuration({"AIFACTORY_CONFIG_JSON": "oops"})
    monkeypatch.setenv("AIFACTORY_CONFIG_JSON", json.dumps(payload()))  # and no file in the repository
    routing = tmp_path / "output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(routing))
    assert engine.main(["--consumer-root", str(tmp_path), "--environment", "dev", "--project", "001",
                        "--ci-output", "github"]) == 0, capsys.readouterr().err
    assert routing.read_text(encoding="utf-8").startswith("runs_on=")
    github = yaml.safe_load(GHA.read_text(encoding="utf-8"))
    assert "config_secret" in github["run-name"]
    for job in github["jobs"].values():
        assert "AIFACTORY_GITHUB_ENVIRONMENTS" in job["environment"]  # environment secrets need the environment
    assert GHA.read_text(encoding="utf-8").count("secrets[inputs.config_secret]") == 2
    assert ADO.read_text(encoding="utf-8").count("AIFACTORY_CONFIG_JSON: $(AIFACTORY_CONFIG_JSON)") == 2


@pytest.mark.parametrize("value, expected", [
    ("from-config", {}), ("true", {"enableHubLoggingWorkspace": "true"}), ("False", {"enableHubLoggingWorkspace": "false"}),
    ("/subscriptions/x", {"enableHubLoggingWorkspace": "true", "hubLogAnalyticsWorkspaceId": "/subscriptions/x"})])
def test_one_hub_input_covers_on_off_and_an_existing_workspace(value, expected):
    assert engine.hub_choice(value) == expected


def _scripts(node):
    """Every inline script, also inside Azure DevOps ${{ each }} blocks."""
    if isinstance(node, dict):
        for key, value in node.items():
            yield from [value] if key in ("pwsh", "inlineScript") else _scripts(value)
    elif isinstance(node, list):
        for value in node:
            yield from _scripts(value)


@pytest.mark.parametrize("path", [ADO, GHA])
def test_pipelines_plan_by_default_and_pass_inputs_only_through_the_environment(path):
    text = path.read_text(encoding="utf-8")
    document = yaml.safe_load(text)
    assert "apply-logging-only.py" in text
    if path == GHA:
        inputs = document[True]["workflow_dispatch"]["inputs"]
        assert (inputs["mode"]["default"], inputs["mode"]["options"]) == ("plan", ["plan", "apply"])
        assert set(document[True]) == {"workflow_dispatch"}
        scripts = [s["run"] for j in document["jobs"].values() for s in j["steps"] if "run" in s]
        assert len(inputs) <= 10
    else:
        by_name = {p["name"]: p for p in document["parameters"]}
        assert (by_name["mode"]["default"], by_name["mode"]["values"]) == ("plan", ["plan", "apply"])
        assert document["trigger"] == "none" and document["pr"] == "none"
        scripts = list(_scripts(document))
    assert len(scripts) == 2 and not any("${{" in s for s in scripts)
