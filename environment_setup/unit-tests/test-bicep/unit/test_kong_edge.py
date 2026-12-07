"""Offline Kong contracts; the optional Docker proof never pulls images or calls Azure."""
from __future__ import annotations

import json
import importlib.util
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid

import pytest
import yaml

from base.config import REPO_ROOT, env_defaults, yaml_defaults
from domain.pipeline_contracts import ADO_GATEWAY, GHA_GATEWAY, evaluate, load_pipeline, objects


KONG = REPO_ROOT / "environment_setup" / "aigateway" / "kong"
PLUGIN = KONG / "plugins" / "aifactory-finops"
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


def test_declarative_proxy_preserves_apim_contract_without_default_logging():
    config = yaml.safe_load((KONG / "kong.yaml").read_text(encoding="utf-8"))
    service, = config["services"]
    assert service["host"] == "${APIM_GATEWAY_HOST}"
    assert service["protocol"] == "https"
    assert service["tls_verify"] is True
    assert service["retries"] == 0
    route, = service["routes"]
    assert route["strip_path"] is False
    assert route["response_buffering"] is False
    plugins = {item["name"]: item.get("config", {}) for item in config["plugins"]}
    assert set(plugins) == {"key-auth", "aifactory-finops"}
    assert plugins["key-auth"] == {
        "key_names": ["x-api-key"], "key_in_query": False, "key_in_header": True,
        "key_in_body": False, "hide_credentials": True,
    }


def test_metadata_plugin_is_whole_record_allowlist_and_never_mutates_headers():
    source = (PLUGIN / "handler.lua").read_text(encoding="utf-8")
    assert "function Handler:log" in source
    assert 'schema = "aifactory.ai-gateway.kong-edge/v1"' in source
    assert "edge_request_id = ngx.var.kong_request_id" in source
    assert 'kong.service.response.get_headers()' in source
    assert 'headers["x-aifactory-request-id"]' in source
    assert 'headers["x-aifactory-project-id"]' in source
    assert "kong.response.get_status()" in source
    assert "ngx.var.request_time" in source
    assert 'cjson.encode({ finops = metadata })' in source
    for unsafe in ("kong.log", "serialize", "kong.request.", "get_body", "get_raw_body",
                   "set_header", "ngx.log", "request_uri", "remote_addr", "consumer",
                   "authorization", "cookie", "cost_center", "tokens", "cost_usd"):
        assert unsafe not in source.lower()
    assert not re.search(r"function Handler:(?:response|body_filter|access)", source)


def test_project_slug_validation_matches_apim_authorization_contract():
    source = (PLUGIN / "handler.lua").read_text(encoding="utf-8")
    assert '#value <= 64' in source
    assert 'value:match("^[a-z0-9][a-z0-9._%-]*$")' in source
    assert 'value:match("%-$")' not in source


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


@pytest.fixture
def pwsh():
    executable = shutil.which("pwsh")
    if not executable:
        pytest.skip("PowerShell unavailable; tests never install tools")
    return executable


def render(pwsh, local_area, host="gateway.azure-api.net", key='quote"back\\slash:#key', config=None):
    harness = local_area / "render.ps1"
    harness.write_text(
        "$ErrorActionPreference = 'Stop'\n. $env:RENDER_SCRIPT\n"
        "$result = Get-KongRenderedConfig -ConfigPath $env:KONG_CONFIG "
        "-ApimGatewayHost $env:TEST_HOST -KongConsumerApiKey $env:TEST_KEY\n"
        "[Console]::Write($result)\n", encoding="utf-8",
    )
    env = dict(os.environ, RENDER_SCRIPT=str(KONG / "scripts" / "render-kong-config.ps1"),
               KONG_CONFIG=str(config or KONG / "kong.yaml"), TEST_HOST=host, TEST_KEY=key)
    return subprocess.run([pwsh, "-NoProfile", "-File", str(harness)], env=env,
                          capture_output=True, text=True, timeout=30)


def test_render_handles_yaml_sensitive_key_without_disclosing_it(pwsh, local_area):
    key = 'quote"back\\slash:#key'
    result = render(pwsh, local_area, key=key)
    assert result.returncode == 0, result.stderr
    config = yaml.safe_load(result.stdout)
    assert config["services"][0]["host"] == "gateway.azure-api.net"
    assert config["consumers"][0]["keyauth_credentials"][0]["key"] == key
    assert "${APIM_GATEWAY_HOST}" not in result.stdout
    assert "${KONG_CONSUMER_API_KEY}" not in result.stdout


def test_render_handles_legacy_quoted_placeholder(pwsh, local_area):
    template = local_area / "quoted.yaml"
    template.write_text((KONG / "kong.yaml").read_text().replace(
        "key: ${KONG_CONSUMER_API_KEY}", 'key: "${KONG_CONSUMER_API_KEY}"'))
    result = render(pwsh, local_area, config=template)
    assert result.returncode == 0, result.stderr
    config = yaml.safe_load(result.stdout)
    assert config["consumers"][0]["keyauth_credentials"][0]["key"] == 'quote"back\\slash:#key'


@pytest.mark.parametrize("placeholder", ["${UNKNOWN}", "${KONG_CONSUMER_API_KEY}"])
def test_render_rejects_unknown_or_duplicate_placeholders(pwsh, local_area, placeholder):
    template = local_area / "invalid.yaml"
    template.write_text((KONG / "kong.yaml").read_text() + "\nextra: " + placeholder)
    result = render(pwsh, local_area, config=template)
    assert result.returncode != 0
    assert not result.stdout


@pytest.mark.parametrize("host,key", [
    ("https://gateway.azure-api.net", "valid-key"),
    ("gateway.azure-api.net/path", "valid-key"),
    ("gateway.azure-api.net\nplugins: []", "valid-key"),
    ("gateway.azure-api.net", "line1\nline2"),
    ("gateway.azure-api.net", ""),
    ("gateway.azure-api.net", "$(kongConsumerApiKey)"),
])
def test_render_rejects_bad_inputs_before_any_upload(pwsh, local_area, host, key):
    result = render(pwsh, local_area, host=host, key=key)
    assert result.returncode != 0
    assert not result.stdout
    if key:
        assert key not in result.stderr


def test_uploader_uses_renderer_uploads_plugin_and_cleans_secret_file():
    source = (KONG / "scripts" / "upload-kong-config.ps1").read_text(encoding="utf-8")
    assert "Get-KongRenderedConfig" in source
    assert "render-kong-config.ps1" in source
    assert "handler.lua" in source and "schema.lua" in source
    assert "AZURE_STORAGE_KEY" in source
    assert "--account-key" not in source
    assert "finally" in source
    assert "GetTempFileName" not in source
    assert '$(kongConsumerApiKey)' not in source


@pytest.mark.parametrize("fail", [False, True])
def test_upload_runs_with_fake_azure_and_cleans_on_success_or_failure(pwsh, local_area, fail):
    harness = local_area / "upload-test.ps1"
    harness.write_text(r"""
$ErrorActionPreference = 'Stop'
$global:uploads = @()
function global:az {
    $global:LASTEXITCODE = 0
    if ($args[1] -eq 'account') { return 'synthetic-storage-credential' }
    if ($args[1] -eq 'file') {
        $source = $args[[Array]::IndexOf($args, '--source') + 1]
        $target = $args[[Array]::IndexOf($args, '--path') + 1]
        $global:uploads += $target
        if ($env:FAIL_UPLOAD -eq 'true') { $global:LASTEXITCODE = 7; return }
        if ($target -eq 'kong.yaml') {
            Copy-Item -LiteralPath $source -Destination (Join-Path $env:TEST_AREA 'captured.yaml')
        }
    }
}
$env:AZURE_STORAGE_KEY = 'previous-synthetic-value'
try {
    & $env:UPLOAD_SCRIPT -ResourceGroupName 'test-rg' -StorageAccountName 'teststore' -SubscriptionId 'test-sub' -ApimGatewayHost 'test.azure-api.net'
} catch {
    if ($env:FAIL_UPLOAD -ne 'true') { throw }
} finally {
    if ($env:AZURE_STORAGE_KEY -ne 'previous-synthetic-value') { throw 'Credential environment was not restored' }
    ConvertTo-Json -InputObject $global:uploads | Set-Content (Join-Path $env:TEST_AREA 'uploads.json')
}
""", encoding="utf-8")
    result = subprocess.run(
        [pwsh, "-NoProfile", "-File", str(harness)], cwd=local_area,
        env=dict(os.environ, TEST_AREA=str(local_area), FAIL_UPLOAD=str(fail).lower(),
                 UPLOAD_SCRIPT=str(KONG / "scripts" / "upload-kong-config.ps1"),
                 KONG_CONSUMER_API_KEY='synthetic"consumer\\credential'),
        capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert "synthetic-storage-credential" not in result.stdout + result.stderr
    assert "synthetic\"consumer" not in result.stdout + result.stderr
    assert not list(local_area.glob(".kong-upload-*"))
    uploads = json.loads((local_area / "uploads.json").read_text(encoding="utf-8-sig"))
    if fail:
        assert not (local_area / "captured.yaml").exists()
    else:
        assert uploads == ["kong/plugins/aifactory-finops/handler.lua",
                           "kong/plugins/aifactory-finops/schema.lua", "kong.yaml"]
        config = yaml.safe_load((local_area / "captured.yaml").read_text())
        assert config["consumers"][0]["keyauth_credentials"][0]["key"] == 'synthetic"consumer\\credential'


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


def test_bicep_compiles_private_aci_and_opt_in_legacy_log_analytics(compiled_kong):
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
    env = {e["name"]: e.get("value") for e in props["containers"][0]["properties"]["environmentVariables"]}
    for name in ("PROXY_ACCESS_LOG", "ADMIN_ACCESS_LOG", "STATUS_ACCESS_LOG", "ADMIN_GUI_ACCESS_LOG"):
        assert env["KONG_" + name] == "off"
    for name in ("PROXY_ERROR_LOG", "ADMIN_ERROR_LOG", "STATUS_ERROR_LOG", "ADMIN_GUI_ERROR_LOG"):
        assert env["KONG_" + name] == "/dev/null"
    assert env["KONG_PLUGINS"] == "bundled,aifactory-finops"
    assert env["KONG_LUA_PACKAGE_PATH"] == "/kong-config/?.lua;;"
    assert env["KONG_LUA_SSL_TRUSTED_CERTIFICATE"] == "system"
    assert env["KONG_ADMIN_LISTEN"] == "127.0.0.1:8001"
    assert "containerGroupResourceId" in main["outputs"]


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
    assert "-KongConsumerApiKey" not in script
    env_text = json.dumps(pipeline)
    for name in ("ENABLED", "WORKSPACE_ID", "WORKSPACE_KEY"):
        assert "KONG_GATEWAY_LOG_ANALYTICS_" + name in env_text


def test_pinned_kong_runtime_allowlist_and_header_propagation(local_area):
    """Local-only proof, when the pinned image and an existing Docker daemon are available."""
    docker = shutil.which("docker")
    if not docker:
        pytest.skip("Docker unavailable; no runtime installation allowed")
    available = subprocess.run([docker, "info", "--format", "{{.ServerVersion}}"],
                               capture_output=True, text=True, timeout=20)
    if available.returncode:
        pytest.skip("Docker daemon unavailable; no daemon is started by tests")
    image = "kong/kong-gateway:3.9"
    installed = subprocess.run([docker, "image", "inspect", image],
                               capture_output=True, text=True, timeout=20)
    if installed.returncode:
        pytest.skip("Pinned Kong image not cached; tests never pull images")
    config = yaml.safe_load((KONG / "kong.yaml").read_text())
    service = config["services"][0]
    service.update(host="127.0.0.1", port=18080, protocol="http")
    service.pop("tls_verify")
    config["consumers"][0]["keyauth_credentials"][0]["key"] = "synthetic-kong-key"
    (local_area / "kong.yaml").write_text(yaml.safe_dump(config), encoding="utf-8")
    target = local_area / "kong" / "plugins" / "aifactory-finops"
    target.mkdir(parents=True)
    for filename in ("handler.lua", "schema.lua"):
        shutil.copyfile(PLUGIN / filename, target / filename)
    (local_area / "upstream.conf").write_text(r"""
server {
  listen 127.0.0.1:18080;
  access_log off;
  error_log /dev/null;
  location / {
    content_by_lua_block {
      local h = ngx.req.get_headers()
      assert(h["authorization"] == "Bearer synthetic-entra-token")
      assert(h["ocp-apim-subscription-key"] == "synthetic-apim-key")
      local projects = { ["project-a"] = true, ["a.b"] = true, ["a_b"] = true, ["a-"] = true, ["a."] = true }
      assert(projects[h["x-aifactory-project-id"]])
      assert(h["x-api-key"] == nil)
      assert(h["x-aifactory-request-id"] == "caller-spoof")
      ngx.header["x-aifactory-request-id"] = "11111111-2222-3333-4444-555555555555"
      ngx.header["x-aifactory-project-id"] = h["x-aifactory-project-id"]
      if ngx.var.uri == "/openai/error" then ngx.status = 503 end
      ngx.print("synthetic-body-private")
    }
  }
}
""", encoding="utf-8")
    name = "aifactory-kong-unit-" + uuid.uuid4().hex[:12]
    environment = {
        "KONG_DATABASE": "off", "KONG_DECLARATIVE_CONFIG": "/fixture/kong.yaml",
        "KONG_PLUGINS": "bundled,aifactory-finops", "KONG_LUA_PACKAGE_PATH": "/fixture/?.lua;;",
        "KONG_PROXY_LISTEN": "0.0.0.0:8000", "KONG_ADMIN_LISTEN": "off",
        "KONG_NGINX_HTTP_INCLUDE": "/fixture/upstream.conf", "KONG_LOG_LEVEL": "crit",
        "KONG_PROXY_ACCESS_LOG": "off", "KONG_PROXY_ERROR_LOG": "/dev/null",
        "KONG_ADMIN_ACCESS_LOG": "off", "KONG_ADMIN_ERROR_LOG": "/dev/null",
        "KONG_STATUS_ACCESS_LOG": "off", "KONG_STATUS_ERROR_LOG": "/dev/null",
        "KONG_ADMIN_GUI_ACCESS_LOG": "off", "KONG_ADMIN_GUI_ERROR_LOG": "/dev/null",
    }
    command = [docker, "run", "--pull", "never", "--detach", "--name", name,
               "--publish", "127.0.0.1::8000", "--mount",
               f"type=bind,source={local_area},target=/fixture,readonly"]
    for key, value in environment.items():
        command.extend(["--env", f"{key}={value}"])
    command.append(image)
    started = False
    try:
        start = subprocess.run(command, capture_output=True, text=True, timeout=45)
        assert start.returncode == 0, start.stderr
        started = True
        port = subprocess.run([docker, "port", name, "8000/tcp"],
                              capture_output=True, text=True, timeout=20)
        assert port.returncode == 0, port.stderr
        base = "http://" + port.stdout.strip()
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        for _ in range(60):
            try:
                opener.open(base + "/ready", timeout=1)
            except urllib.error.HTTPError:
                break
            except (urllib.error.URLError, TimeoutError, ConnectionError):
                time.sleep(0.5)
        else:
            pytest.fail("Kong did not become ready; inspect this fixture container before rerunning")
        cases = [("/openai/chat", "synthetic-kong-key", 200, project)
                 for project in ("project-a", "a.b", "a_b", "a-", "a.")]
        cases += [("/openai/error", "synthetic-kong-key", 503, "project-a"),
                  ("/openai/chat", "invalid-key", 401, "project-a")]
        for path, key, status, project in cases:
            request = urllib.request.Request(
                base + path + "?private=synthetic-query-private",
                data=b'{"private":"synthetic-prompt-private"}',
                headers={"Authorization": "Bearer synthetic-entra-token",
                         "Ocp-Apim-Subscription-Key": "synthetic-apim-key",
                         "x-aifactory-project-id": project, "x-api-key": key,
                         "x-aifactory-request-id": "caller-spoof",
                         "Cookie": "synthetic-cookie-private"}, method="POST",
            )
            try:
                response = opener.open(request, timeout=10)
            except urllib.error.HTTPError as error:
                response = error
            with response:
                assert response.status == status
                response.read()
                if status != 401:
                    assert response.headers["x-aifactory-request-id"] == "11111111-2222-3333-4444-555555555555"
                    assert response.headers["x-aifactory-project-id"] == project
        time.sleep(0.5)
        logs = subprocess.run([docker, "logs", name], capture_output=True, text=True, timeout=20)
        combined = logs.stdout + logs.stderr
        records = [json.loads(line)["finops"] for line in combined.splitlines()
                   if line.startswith('{"finops":')]
        successes = [r for r in records if r["response_code"] in {200, 503}]
        assert {r["response_code"] for r in successes} == {200, 503}
        assert {r["project_id"] for r in successes} == {"project-a", "a.b", "a_b", "a-", "a."}
        failures = [r for r in records if r["response_code"] == 401]
        assert failures and all("gateway_correlation_id" not in r and "project_id" not in r for r in failures)
        assert len({r["edge_request_id"] for r in records}) == len(records)
        allowed = {"schema", "edge_request_id", "gateway_correlation_id",
                   "project_id", "response_code", "duration_ms"}
        assert all(set(r) <= allowed and isinstance(r["duration_ms"], (int, float)) for r in records)
        for secret in ("synthetic-kong-key", "synthetic-entra-token", "synthetic-apim-key",
                       "synthetic-cookie-private", "synthetic-prompt-private", "synthetic-body-private",
                       "synthetic-query-private", "caller-spoof"):
            assert secret not in combined
    finally:
        if started:
            subprocess.run([docker, "rm", "--force", name], capture_output=True, timeout=30)
