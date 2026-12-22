"""Kong edge logging: metadata only, as on main (backported from main's 4963401d, logging part only).

Kong writes no access or error log. With opt-in ACI collection (kongGatewayLogAnalyticsEnabled), only the
aifactory-finops plugin's one JSON line per request reaches Log Analytics: no client address, path, header or
credential. Proxying, retries and the correlation-id plugin keep this release's behaviour.
"""
from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
import subprocess
import uuid

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[4]
KONG = REPO_ROOT / "environment_setup" / "aigateway" / "kong"
PLUGIN = KONG / "plugins" / "aifactory-finops"
ACI = KONG / "modules" / "kong-aci.bicep"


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


def test_declarative_config_has_no_request_log_and_loads_the_metadata_plugin():
    config = yaml.safe_load((KONG / "kong.yaml").read_text(encoding="utf-8"))
    plugins = {item["name"]: item.get("config", {}) for item in config["plugins"]}
    # file-log serialized every request (client address, path, headers) to stdout.
    assert "file-log" not in plugins
    assert set(plugins) == {"key-auth", "correlation-id", "aifactory-finops"}
    assert plugins["key-auth"]["hide_credentials"] is True


def environment(name):
    source = ACI.read_text(encoding="utf-8").replace("\r\n", "\n")
    match = re.search(rf"name: '{name}'\n\s*value: '([^']*)'", source)
    assert match, name
    return match.group(1)


def test_container_writes_no_kong_access_or_error_log_and_loads_the_plugin():
    assert environment("KONG_LOG_LEVEL") == "crit"
    for scope in ("PROXY", "ADMIN", "STATUS", "ADMIN_GUI"):
        assert environment(f"KONG_{scope}_ACCESS_LOG") == "off", scope
        assert environment(f"KONG_{scope}_ERROR_LOG") == "/dev/null", scope
    assert environment("KONG_PLUGINS") == "bundled,aifactory-finops"
    # The config share is mounted at /kong-config; the uploader places the plugin under kong/plugins/.
    assert environment("KONG_LUA_PACKAGE_PATH") == "/kong-config/?.lua;;"
    assert "mountPath: '/kong-config'" in ACI.read_text(encoding="utf-8")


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
