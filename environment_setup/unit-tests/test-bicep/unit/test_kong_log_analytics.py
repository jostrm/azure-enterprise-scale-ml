"""Kong ACI stdout to Log Analytics, opt in (backported from main's test_kong_edge.py, Log Analytics part only)."""
from __future__ import annotations

import json
import importlib.util
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import uuid

import pytest

from base.config import REPO_ROOT, env_defaults, yaml_defaults
from domain.pipeline_contracts import ADO_GATEWAY, GHA_GATEWAY, evaluate, load_pipeline, objects


KONG = REPO_ROOT / "environment_setup" / "aigateway" / "kong"
REGISTRATION = GHA_GATEWAY.with_name("03a-GH-create-or-update-github-variables.sh")
COLLECTION_SETTINGS = {
    "kongGatewayLogAnalyticsEnabled": ("KONG_GATEWAY_LOG_ANALYTICS_ENABLED", "false"),
    "kongGatewayLogAnalyticsWorkspaceId": ("KONG_GATEWAY_LOG_ANALYTICS_WORKSPACE_ID", ""),
}


@pytest.fixture
def local_area():
    area = REPO_ROOT / ".kong-unit" / uuid.uuid4().hex
    area.mkdir(parents=True)
    try:
        yield area
    finally:
        shutil.rmtree(area)
        try:
            area.parent.rmdir()
        except OSError:
            pass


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
    assert "KONG_GATEWAY_LOG_ANALYTICS_WORKSPACE_KEY" not in variables
    assert re.search(r'create_or_update_secret \$env "KONG_GATEWAY_LOG_ANALYTICS_WORKSPACE_KEY"', source)


@pytest.mark.parametrize("enabled", ["true", "false"])
def test_collection_parameters_are_opt_in_and_secret_file_only(local_area, enabled):
    output = local_area / "parameters.json"
    env = dict(os.environ, KONG_GATEWAY_LOG_ANALYTICS_ENABLED=enabled,
               KONG_GATEWAY_LOG_ANALYTICS_WORKSPACE_ID="11111111-2222-3333-4444-555555555555",
               KONG_GATEWAY_LOG_ANALYTICS_WORKSPACE_KEY="synthetic-workspace-secret")
    result = subprocess.run(
        [sys.executable, str(KONG / "scripts" / "write-collection-parameters.py"), str(output)],
        env=env, capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert not result.stdout
    assert "synthetic-workspace-secret" not in result.stderr
    params = json.loads(output.read_text())["parameters"]
    assert params["logAnalyticsEnabled"]["value"] is (enabled == "true")
    assert params["logAnalyticsWorkspaceKey"]["value"] == (
        "synthetic-workspace-secret" if enabled == "true" else "")


@pytest.mark.parametrize("enabled,workspace,key", [
    ("maybe", "", ""), ("true", "", "secret"), ("true", "invalid", "secret"),
    ("true", "11111111-2222-3333-4444-555555555555", ""),
])
def test_collection_parameters_fail_closed_without_writing(local_area, enabled, workspace, key):
    output = local_area / "parameters.json"
    result = subprocess.run(
        [sys.executable, str(KONG / "scripts" / "write-collection-parameters.py"), str(output)],
        env=dict(os.environ, KONG_GATEWAY_LOG_ANALYTICS_ENABLED=enabled,
                 KONG_GATEWAY_LOG_ANALYTICS_WORKSPACE_ID=workspace,
                 KONG_GATEWAY_LOG_ANALYTICS_WORKSPACE_KEY=key),
        capture_output=True, text=True, timeout=30,
    )
    assert result.returncode != 0
    assert not output.exists()
    assert "secret" not in result.stderr


@pytest.fixture(scope="module")
def compiled_kong():
    executable = shutil.which("bicep")
    if not executable:
        pytest.skip("Bicep unavailable; tests never install tools")
    result = subprocess.run([executable, "build", str(KONG / "main.bicep"),
                             "--stdout", "--no-restore"],
                            capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_bicep_compiles_opt_in_log_analytics_for_the_private_aci(compiled_kong):
    main = compiled_kong
    assert main["parameters"]["logAnalyticsEnabled"]["defaultValue"] is False
    assert main["parameters"]["logAnalyticsWorkspaceKey"]["type"].lower() == "securestring"
    aci_module = next(r for r in main["resources"] if r["name"] == "[format('kong-aci-{0}', parameters('env'))]")
    template = aci_module["properties"]["template"]
    group = next(r for r in template["resources"] if r["type"] == "Microsoft.ContainerInstance/containerGroups")
    props = group["properties"]
    assert props["ipAddress"]["type"] == "Private"
    assert "logAnalyticsEnabled" in props["diagnostics"]
    assert "ContainerInstanceLogs" in props["diagnostics"]


def register_github_collection(local_area, enabled):
    executable = Path(r"C:\Program Files\Git\bin\bash.exe") if os.name == "nt" else shutil.which("bash")
    if not executable or not Path(executable).is_file():
        pytest.skip("Bash unavailable; no tooling installation allowed")
    source = REGISTRATION.read_text(encoding="utf-8")
    functions = "\n".join(re.search(rf"(?ms)^{name}\(\) \{{.*?^\}}", source).group()
                          for name in ("create_or_update_repo_variable", "create_or_update_secret"))
    declarations = re.search(r"(?ms)^repo_level_vars=\(.*?^\)", source).group()
    secret_call = re.search(r'^\s*create_or_update_secret \$env "KONG_GATEWAY_LOG_ANALYTICS_WORKSPACE_KEY".*$',
                            source, re.MULTILINE).group()
    source_lines = [line for line in GHA_GATEWAY.with_name(".env.template").read_text().splitlines()
                    if line.startswith("KONG_GATEWAY_LOG_ANALYTICS_")]
    (local_area / ".env").write_text("\n".join(source_lines) + "\n", encoding="utf-8")
    trace = local_area / "bootstrap-arguments.bin"
    script = functions + "\n" + declarations + r"""
set -e
source .env
KONG_GATEWAY_LOG_ANALYTICS_ENABLED="$FIXTURE_ENABLED"
if [[ "$FIXTURE_ENABLED" == "true" ]]; then
  KONG_GATEWAY_LOG_ANALYTICS_WORKSPACE_ID="11111111-2222-3333-4444-555555555555"
  KONG_GATEWAY_LOG_ANALYTICS_WORKSPACE_KEY="synthetic-workspace-key"
fi
single_param_name=; YELLOW=; NC=; GITHUB_NEW_REPO=offline/repo
increment_counter() { run_current_op=true; }
github_environment_name() { printf 'Dev'; }
check_secret_exists() { return 1; }
gh() { printf '%s\0' "$@" >> "$TRACE"; printf '\0' >> "$TRACE"; }
for var_name in "${repo_level_vars[@]}"; do
  if [[ "$var_name" == KONG_GATEWAY_LOG_ANALYTICS_* ]]; then
    create_or_update_repo_variable "$var_name" "${!var_name}"
  fi
done
env=dev
""" + secret_call + "\n"
    harness = local_area / "bootstrap.sh"
    harness.write_text(script, encoding="utf-8", newline="\n")
    result = subprocess.run([str(executable), "--noprofile", "--norc", str(harness)],
                            cwd=local_area,
                            env=dict(os.environ, TRACE=trace.as_posix(), FIXTURE_ENABLED=enabled),
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert "synthetic-workspace-key" not in result.stdout + result.stderr
    calls = [record.decode().split("\0") for record in trace.read_bytes().split(b"\0\0") if record]
    context = {}
    for call in calls:
        assert call[1] == "set"
        category, name = call[0], call[2]
        assert category in {"variable", "secret"}
        context[("vars." if category == "variable" else "secrets.") + name] = call[call.index("--body") + 1]
    assert context["vars.KONG_GATEWAY_LOG_ANALYTICS_ENABLED"] == enabled
    assert "vars.KONG_GATEWAY_LOG_ANALYTICS_WORKSPACE_KEY" not in context
    if enabled == "true":
        assert context["secrets.KONG_GATEWAY_LOG_ANALYTICS_WORKSPACE_KEY"] == "synthetic-workspace-key"
    return context


@pytest.mark.parametrize("platform", ["ado", "gha"])
@pytest.mark.parametrize("enabled", ["false", "true"])
def test_bootstrap_settings_reach_secure_bicep_collection_parameters(platform, enabled, local_area, compiled_kong):
    if platform == "gha":
        context = register_github_collection(local_area, enabled)
        context.setdefault("vars.KONG_GATEWAY_LOG_ANALYTICS_WORKSPACE_ID", "")
        context.setdefault("secrets.KONG_GATEWAY_LOG_ANALYTICS_WORKSPACE_KEY", "")
        bindings = load_pipeline(GHA_GATEWAY)["jobs"]["deploy"]["env"]
        environment = {key: evaluate(value, context) for key, value in bindings.items()
                       if key.startswith("KONG_GATEWAY_LOG_ANALYTICS_")}
    else:
        configured = dict(yaml_defaults(), kongGatewayLogAnalyticsEnabled=enabled)
        if enabled == "true":
            configured.update(kongGatewayLogAnalyticsWorkspaceId="11111111-2222-3333-4444-555555555555",
                              kongGatewayLogAnalyticsWorkspaceKey="synthetic-workspace-key")
        step = next(s for s in objects(load_pipeline(ADO_GATEWAY))
                    if s.get("displayName") == "Deploy Kong edge gateway")
        environment = {
            public: configured.get(re.fullmatch(r"\$\((\w+)\)", binding).group(1), "")
            for public, binding in step["env"].items() if public.startswith("KONG_GATEWAY_LOG_ANALYTICS_")
        }
    output = local_area / "collection.json"
    result = subprocess.run(
        [sys.executable, str(KONG / "scripts" / "write-collection-parameters.py"), str(output)],
        env=dict(os.environ, **environment), capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 0, result.stderr
    values = json.loads(output.read_text())["parameters"]
    assert values["logAnalyticsEnabled"]["value"] is (enabled == "true")
    assert values["logAnalyticsWorkspaceId"]["value"] == (
        "11111111-2222-3333-4444-555555555555" if enabled == "true" else "")
    assert values["logAnalyticsWorkspaceKey"]["value"] == (
        "synthetic-workspace-key" if enabled == "true" else "")
    module = next(r for r in compiled_kong["resources"]
                  if r["name"] == "[format('kong-aci-{0}', parameters('env'))]")
    for name in ("logAnalyticsEnabled", "logAnalyticsWorkspaceId", "logAnalyticsWorkspaceKey"):
        assert module["properties"]["parameters"][name] == {"value": f"[parameters('{name}')]"}
    template = module["properties"]["template"]
    assert template["parameters"]["logAnalyticsWorkspaceKey"]["type"].lower() == "securestring"
    group = next(r for r in template["resources"] if r["type"] == "Microsoft.ContainerInstance/containerGroups")
    diagnostics = group["properties"]["diagnostics"]
    assert diagnostics.startswith("[if(parameters('logAnalyticsEnabled'), ")
    assert "'workspaceId', parameters('logAnalyticsWorkspaceId')" in diagnostics
    assert "'workspaceKey', parameters('logAnalyticsWorkspaceKey')" in diagnostics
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
