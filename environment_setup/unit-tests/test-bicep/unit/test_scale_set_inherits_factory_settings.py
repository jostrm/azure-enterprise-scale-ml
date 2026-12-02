"""Offline: a new scale set or project takes the factory's own settings, with its own identity and network.

aif-161 run 2726 (2026-12-02, Scenario 2, add scale set 002 without a project): Prepare stopped with
resolved-arm-parameter-required:inputKeyvault. The register keeps variables per project only, so the common plan of a
scale set without projects got the factory's six top-level settings and nothing else: no seed Key Vault, build agent
pool or admin secret ids. A new project drafted with upsert_project got the product template defaults, where those
same settings are empty. Both now start from an existing project of the factory (same environment first, then the
lowest number) and take the new scale set's or project's identity and network.
"""
import copy
import importlib
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "bootstrap" / "lib"))
configuration = importlib.import_module("pipeline_configuration")
inputs = importlib.import_module("pipeline_inputs")
TENANT = "44444444-4444-4444-8444-444444444444"
SUB = "55555555-5555-4555-8555-555555555555"
SEED = {"dev_admin_bicep_kv_fw": "kvseedacme01", "dev_admin_bicep_kv_fw_rg": "esaf-seed-acme-rg",
        "dev_admin_bicep_input_keyvault_subscription": SUB, "adminVMBuildAgentPool": "esaf-lifecycle-external",
        "useSelfHostedBuildAgent": "true",
        "adminPasswordSecretId": "https://kvseedacme01.vault.azure.net/secrets/acme-vm-admin-password"}


def spec():
    return {"factory": "acme-ai", "prefix": "acme-", "region": "swedencentral", "region_short": "sdc",
            "tenant": TENANT, "subscription": SUB, "provider": "ado", "environment": "dev",
            "scale_set": "001", "project": "001", "cidr": "10.140.0.0/18", "max_projects": 7,
            "version": "main", "network_mode": "public"}


def seeded_factory_with_scale_002():
    """Scenario 1's factory (project001 carries the seed settings), plus scale set 002 as Scenario 2 drafts it."""
    document = configuration.initial_document(ROOT, spec())
    factory = document["factories"][0]
    variables = copy.deepcopy(document["configurations"][factory["id"]]["variables"][factory["projects"][0]["id"]])
    for section in variables.values():
        section.update(SEED)
    document = configuration.initial_document(ROOT, spec(), variables=variables)
    return configuration.add_scale(document, "acme-ai", {
        "environment": "dev", "scale_set": "002", "tenant": TENANT, "subscription": SUB, "provider": "ado",
        "cidr": "10.141.0.0/18", "max_projects": 7})


def test_a_new_project_takes_the_factory_seed_key_vault_and_its_own_identity_and_network():
    drafted = configuration.upsert_project(ROOT, seeded_factory_with_scale_002(), "acme-ai", "dev", "002", "002")
    inputs.validate_register(drafted)
    factory = drafted["factories"][0]
    project = next(p for p in factory["projects"] if p["storage_suffix"] == "002")
    values = drafted["configurations"][factory["id"]]["variables"][project["id"]]
    for section in ("dev", "stage_prod"):
        assert {key: values[section][key] for key in SEED} == SEED
        assert values[section]["admin_aifactorySuffixRG"] == "-002"
        assert values[section]["project_number_000"] == "002"
        assert values[section]["common_vnet_cidr"] == "10.141.0.0/18"
        assert values[section]["common_subnet_cidr"].startswith("10.141.")


def test_the_first_project_of_a_factory_keeps_the_product_template_defaults():
    document = configuration.initial_document(ROOT, spec())
    factory = document["factories"][0]
    values = document["configurations"][factory["id"]]["variables"][factory["projects"][0]["id"]]
    assert values["dev"]["dev_admin_bicep_kv_fw"] == ""


def test_inherited_variables_prefer_a_project_in_the_same_environment():
    document = seeded_factory_with_scale_002()
    scale = next(s for s in document["factories"][0]["scale_sets"] if s["suffix"] == "002")
    stage = configuration.add_scale(document, "acme-ai", {
        "environment": "stage", "scale_set": "001", "tenant": TENANT, "subscription": SUB, "provider": "ado",
        "cidr": "10.142.0.0/18", "max_projects": 7})
    stage_project = configuration.upsert_project(ROOT, stage, "acme-ai", "stage", "001", "009")
    factory = stage_project["factories"][0]
    settings = stage_project["configurations"][factory["id"]]
    staged = next(p for p in factory["projects"] if p["number"] == "009")
    settings["variables"][staged["id"]]["dev"]["dev_admin_bicep_kv_fw"] = "kvstageonly"
    values = configuration.inherited_variables(ROOT, factory, settings, scale, None)
    assert values["dev"]["dev_admin_bicep_kv_fw"] == "kvseedacme01"


def test_the_common_plan_of_a_scale_set_without_projects_resolves_the_seed_key_vault(monkeypatch):
    import factory_lifecycle as fl
    import pipeline_lifecycle_adapters as adapters
    document = seeded_factory_with_scale_002()
    factory = document["factories"][0]
    settings = document["configurations"][factory["id"]]
    scale = next(s for s in factory["scale_sets"] if s["suffix"] == "002")
    template = {"$schema": "deploymentTemplate.json", "parameters": {
        "inputKeyvault": {"type": "string"}, "inputKeyvaultResourcegroup": {"type": "string"},
        "inputKeyvaultSubscription": {"type": "string"}, "common_vnet_cidr": {"type": "string"},
        "aifactorySuffixRG": {"type": "string"}}}

    class Planned:
        def compile_template(self, root, path):
            return template

    common = "environment_setup/aifactory/bicep/esml-common/main/12-networkCommon.bicep"
    monkeypatch.setattr(fl, "freeze_deployment_plan", lambda cloud, document, root: document["deployment"])
    monkeypatch.setattr(fl, "COMMON_TEMPLATES", {"12-networkCommon": common})
    group = f"/subscriptions/{SUB}/resourceGroups/acme-esml-common-sdc-dev-002"
    run = {"operation": "create-factory", "run_id": "r" * 32, "prepared_at": "2026-12-02T08:40:00+00:00",
           "target": {"environment": "dev", "region": "swedencentral", "prefix": "acme-", "suffix": "002",
                      "tenant_id": TENANT, "subscription_id": SUB, "factory_id": factory["id"],
                      "scaleset_id": scale["id"], "project_ids": []},
           "locks": {"scopes": [group]}}
    snapshot = {"factory": factory, "configuration": settings, "variables": {}}
    plan = adapters.NativePlanner(ROOT, ROOT, review=None).deployment(snapshot, scale, [], run, Planned())
    [step] = plan["steps"]
    assert step["parameters"]["inputKeyvault"] == "kvseedacme01"
    assert step["parameters"]["inputKeyvaultResourcegroup"] == "esaf-seed-acme-rg"
    assert step["parameters"]["inputKeyvaultSubscription"] == SUB
    assert step["parameters"]["common_vnet_cidr"] == "10.141.0.0/18"
    assert step["parameters"]["aifactorySuffixRG"] == "-002"
    assert run["config"]["adminVMBuildAgentPool"] == "esaf-lifecycle-external"


def test_a_factory_without_project_variables_falls_back_to_the_product_defaults():
    document = seeded_factory_with_scale_002()
    factory = document["factories"][0]
    settings = copy.deepcopy(document["configurations"][factory["id"]])
    settings["variables"] = {}
    scale = next(s for s in factory["scale_sets"] if s["suffix"] == "002")
    values = configuration.inherited_variables(ROOT, factory, settings, scale, None)
    assert values["dev"]["dev_admin_bicep_kv_fw"] == ""
    assert values["dev"]["common_vnet_cidr"] == "10.141.0.0/18"
