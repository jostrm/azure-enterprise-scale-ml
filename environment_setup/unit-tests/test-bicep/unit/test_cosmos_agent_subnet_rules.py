"""The Foundry agent service must reach the project's Cosmos DB in every network mode.

aif-220, 2026-12-04 (standalone public topology, enablePublicAccessWithPerimeter=true): cosmosdb.bicep switched the
virtual network filter on (vNetRules != []) but emptied the rules in perimeter mode, and no private endpoint is
created in that mode. Cosmos then refused every caller, and the Foundry agents API answered "invalid_configuration:
a customer-managed downstream dependency returned an error" (later "timed out reading the agent index; the
bring-your-own Cosmos DB endpoint is unreachable"). Adding the agent subnet (snt-<project>-aca-002, the account's
networkInjections subnet) to the rules made the API answer 200. So: the filter always carries the rules it enforces,
and the agent subnets are among them.
"""
import json
import shutil
import subprocess
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[4]
BICEP = ROOT / "environment_setup/aifactory/bicep"
COSMOS = BICEP / "modules/databases/cosmosdb/cosmosdb.bicep"
DATABASES = BICEP / "esml-genai-1/04-databases.bicep"


def compile_bicep(path):
    # release/v1.24 has no shared base.arm_expressions helper (main has); same call as test_aks_outbound_type.py.
    compiler = shutil.which("bicep")
    assert compiler, "Bicep CLI required"
    result = subprocess.run([compiler, "build", str(path), "--stdout", "--no-restore"],
                            capture_output=True, text=True, encoding="utf-8", timeout=300)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def resources(template):
    items = template["resources"]
    return list(items.values()) if isinstance(items, dict) else items


@pytest.fixture(scope="module")
def cosmos_account():
    template = compile_bicep(COSMOS)
    return next(item for item in resources(template) if item["type"] == "Microsoft.DocumentDB/databaseAccounts")


def test_the_network_filter_never_runs_without_its_rules(cosmos_account):
    properties = cosmos_account["properties"]
    rules = json.dumps(properties["virtualNetworkRules"])
    assert "enablePublicAccessWithPerimeter" not in rules, "perimeter mode must not empty the rules of an enabled filter"
    assert "variables('rules')" in rules
    assert "vNetRules" in json.dumps(properties["isVirtualNetworkFilterEnabled"])


def test_the_agent_subnets_are_allowed_to_reach_cosmos():
    template = compile_bicep(DATABASES)
    modules = [item for item in resources(template) if item["type"] == "Microsoft.Resources/deployments"
               and "vNetRules" in item["properties"].get("parameters", {})
               and "Microsoft.DocumentDB/databaseAccounts" in json.dumps(item["properties"]["template"])[:200000]]
    assert len(modules) == 1, f"expected the one Cosmos DB module, found {len(modules)}"
    rules = json.dumps(modules[0]["properties"]["parameters"]["vNetRules"]["value"])
    for subnet in ("genaiSubnetId", "aksSubnetId", "acaSubnetId", "aca2SubnetId"):
        assert f"parameters('{subnet}')" in rules, subnet
