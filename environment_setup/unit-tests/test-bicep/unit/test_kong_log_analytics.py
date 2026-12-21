"""Offline contracts for opt-in Kong ACI Log Analytics collection (backported from main's test_kong_edge.py)."""
from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import uuid

import pytest

from base.config import REPO_ROOT, env_defaults, yaml_defaults
from domain.pipeline_contracts import ADO_GATEWAY, GHA_GATEWAY, load_pipeline, objects


KONG = REPO_ROOT / "environment_setup" / "aigateway" / "kong"
WRITER = KONG / "scripts" / "write-collection-parameters.py"
REGISTRATION = GHA_GATEWAY.with_name("03a-GH-create-or-update-github-variables.sh")
COLLECTION_SETTINGS = {
    "kongGatewayLogAnalyticsEnabled": ("KONG_GATEWAY_LOG_ANALYTICS_ENABLED", "false"),
    "kongGatewayLogAnalyticsWorkspaceId": ("KONG_GATEWAY_LOG_ANALYTICS_WORKSPACE_ID", ""),
}
WORKSPACE = "11111111-2222-3333-4444-555555555555"


@pytest.fixture
def local_area():
    area = REPO_ROOT / ".kong-unit" / uuid.uuid4().hex
    area.mkdir(parents=True)
    try:
        yield area
    finally:
        shutil.rmtree(area)


def write(local_area: Path, **environment: str) -> tuple[subprocess.CompletedProcess, Path]:
    output = local_area / "parameters.json"
    result = subprocess.run([sys.executable, str(WRITER), str(output)], env=dict(os.environ, **environment),
                            capture_output=True, text=True, timeout=30)
    return result, output


def test_collection_defaults_are_discoverable_and_secrets_never_enter_json_or_yaml():
    canonical = json.loads((REPO_ROOT / "environment_setup" / "aifactory" / "variables.json").read_text())
    for key, (public, default) in COLLECTION_SETTINGS.items():
        assert canonical["dev"][key] == default
        assert yaml_defaults()[key] == default
        assert env_defaults()[public] == default
    for section in canonical.values():
        assert "kongGatewayLogAnalyticsWorkspaceKey" not in section
        assert "KONG_GATEWAY_LOG_ANALYTICS_WORKSPACE_KEY" not in section
    assert "kongGatewayLogAnalyticsWorkspaceKey" not in yaml_defaults()
    assert env_defaults()["KONG_GATEWAY_LOG_ANALYTICS_WORKSPACE_KEY"] == ""


def test_collection_has_reviewed_parameter_discovery_aliases():
    path = REPO_ROOT / "documentation" / "gh-io" / "tools" / "generate_parameters.py"
    spec = importlib.util.spec_from_file_location("kong_parameter_discovery", path)
    generator = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(generator)
    for key, (public, _) in COLLECTION_SETTINGS.items():
        assert generator.REVIEWED_ALIASES[key] == public
    assert generator.requirement("kongGatewayLogAnalyticsWorkspaceId", "")[0] == "C"
    assert generator.requirement("KONG_GATEWAY_LOG_ANALYTICS_WORKSPACE_KEY", "")[0] == "C"


def test_legacy_registration_uses_variables_for_settings_and_secret_for_key():
    source = REGISTRATION.read_text(encoding="utf-8")
    variables = re.search(r"(?ms)^repo_level_vars=\(.*?^\)", source).group()
    for public, _ in COLLECTION_SETTINGS.values():
        assert f'"{public}"' in variables
    assert '"KONG_GATEWAY_LOG_ANALYTICS_WORKSPACE_KEY"' not in variables
    assert ('create_or_update_secret $env "KONG_GATEWAY_LOG_ANALYTICS_WORKSPACE_KEY" '
            '"${KONG_GATEWAY_LOG_ANALYTICS_WORKSPACE_KEY:-}"') in source


@pytest.mark.parametrize("enabled", ["true", "false"])
def test_collection_parameters_are_opt_in_and_secret_file_only(local_area, enabled):
    result, output = write(local_area, KONG_GATEWAY_LOG_ANALYTICS_ENABLED=enabled,
                           KONG_GATEWAY_LOG_ANALYTICS_WORKSPACE_ID=WORKSPACE,
                           KONG_GATEWAY_LOG_ANALYTICS_WORKSPACE_KEY="synthetic-workspace-secret")
    assert result.returncode == 0, result.stderr
    assert not result.stdout
    assert "synthetic-workspace-secret" not in result.stderr
    params = json.loads(output.read_text())["parameters"]
    assert params["logAnalyticsEnabled"]["value"] is (enabled == "true")
    assert params["logAnalyticsWorkspaceId"]["value"] == (WORKSPACE if enabled == "true" else "")
    assert params["logAnalyticsWorkspaceKey"]["value"] == (
        "synthetic-workspace-secret" if enabled == "true" else "")
    if os.name != "nt":
        assert output.stat().st_mode & 0o777 == 0o600


def test_unset_ado_macro_means_off(local_area):
    result, output = write(local_area, KONG_GATEWAY_LOG_ANALYTICS_ENABLED="$(kongGatewayLogAnalyticsEnabled)",
                           KONG_GATEWAY_LOG_ANALYTICS_WORKSPACE_ID="$(kongGatewayLogAnalyticsWorkspaceId)",
                           KONG_GATEWAY_LOG_ANALYTICS_WORKSPACE_KEY="$(kongGatewayLogAnalyticsWorkspaceKey)")
    assert result.returncode == 0, result.stderr
    params = json.loads(output.read_text())["parameters"]
    assert params["logAnalyticsEnabled"]["value"] is False
    assert params["logAnalyticsWorkspaceKey"]["value"] == ""


@pytest.mark.parametrize("enabled,workspace,key", [
    ("maybe", "", ""), ("true", "", "secret"), ("true", "invalid", "secret"),
    ("true", WORKSPACE, ""), ("true", WORKSPACE, "$(kongGatewayLogAnalyticsWorkspaceKey)"),
])
def test_collection_parameters_fail_closed_without_writing(local_area, enabled, workspace, key):
    result, output = write(local_area, KONG_GATEWAY_LOG_ANALYTICS_ENABLED=enabled,
                           KONG_GATEWAY_LOG_ANALYTICS_WORKSPACE_ID=workspace,
                           KONG_GATEWAY_LOG_ANALYTICS_WORKSPACE_KEY=key)
    assert result.returncode != 0
    assert not output.exists()
    assert "secret" not in result.stderr


@pytest.fixture(scope="module")
def compiled_kong():
    executable = shutil.which("bicep")
    if not executable:
        pytest.skip("Bicep unavailable; tests never install tools")
    result = subprocess.run([executable, "build", str(KONG / "main.bicep"), "--stdout", "--no-restore"],
                            capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_bicep_collection_is_opt_in_and_the_key_is_secure(compiled_kong):
    parameters = compiled_kong["parameters"]
    assert parameters["logAnalyticsEnabled"]["defaultValue"] is False
    assert parameters["logAnalyticsWorkspaceKey"]["type"].lower() == "securestring"
    module = next(r for r in compiled_kong["resources"]
                  if r["type"] == "Microsoft.Resources/deployments" and "kong-aci" in r["name"])
    for name in ("logAnalyticsEnabled", "logAnalyticsWorkspaceId", "logAnalyticsWorkspaceKey"):
        assert module["properties"]["parameters"][name] == {"value": f"[parameters('{name}')]"}
    template = module["properties"]["template"]
    assert template["parameters"]["logAnalyticsWorkspaceKey"]["type"].lower() == "securestring"
    group = next(r for r in template["resources"] if r["type"] == "Microsoft.ContainerInstance/containerGroups")
    diagnostics = group["properties"]["diagnostics"]
    assert diagnostics.startswith("[if(parameters('logAnalyticsEnabled'), ")
    assert "'workspaceId', parameters('logAnalyticsWorkspaceId')" in diagnostics
    assert "'workspaceKey', parameters('logAnalyticsWorkspaceKey')" in diagnostics
    assert "'logType', 'ContainerInstanceLogs'" in diagnostics
    assert diagnostics.endswith(", null())]")


@pytest.mark.parametrize("path", [ADO_GATEWAY, GHA_GATEWAY])
def test_workflows_wire_collection_without_printing_key(path):
    pipeline = load_pipeline(path)
    step = next(s for s in objects(pipeline)
                if s.get("name", s.get("displayName")) == "Deploy Kong edge gateway")
    script = step.get("run", step.get("inputs", {}).get("inlineScript", ""))
    assert "write-collection-parameters.py" in script
    assert '--parameters "@$collection_parameters"' in script
    assert "trap " in script and "collection_parameters" in script
    assert "logAnalyticsWorkspaceKey=" not in script
    env_text = json.dumps(pipeline)
    for name in ("ENABLED", "WORKSPACE_ID", "WORKSPACE_KEY"):
        assert "KONG_GATEWAY_LOG_ANALYTICS_" + name in env_text
    if path == GHA_GATEWAY:
        bindings = pipeline["jobs"]["deploy"]["env"]
        assert bindings["KONG_GATEWAY_LOG_ANALYTICS_WORKSPACE_KEY"] == "${{ secrets.KONG_GATEWAY_LOG_ANALYTICS_WORKSPACE_KEY }}"
        assert bindings["KONG_GATEWAY_LOG_ANALYTICS_ENABLED"] == "${{ vars.KONG_GATEWAY_LOG_ANALYTICS_ENABLED || 'false' }}"
    else:
        assert step["env"]["KONG_GATEWAY_LOG_ANALYTICS_WORKSPACE_KEY"] == "$(kongGatewayLogAnalyticsWorkspaceKey)"
