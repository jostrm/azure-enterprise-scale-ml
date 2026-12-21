"""Key-only consumer inventory and runtime wiring regressions; no customer values."""
import importlib.util
import json
from pathlib import Path
import re
import subprocess
import sys

import pytest
import yaml

import run_ci

ROOT = Path(__file__).resolve().parents[4]
INFRA = ROOT / "environment_setup/aifactory"
TEMPLATES = INFRA / "bicep/copy_to_local_settings"
ADO = TEMPLATES / "azure-devops/esml-yaml-pipelines"
GHA = TEMPLATES / "github-actions"
ALIASES = {"acrIpWhitelist": "acr_IP_whitelist", "admin_username": "adminUsername"}
DEFAULTS = {
    "enablePersonas": False,
    "aksSkuTier": "Standard",
    "enableProjectVM": False,
    "updateRbac": False,
    # Admin VM (bb828096) and private Azure MCP (394825ae) shipped in yaml/env only;
    # JSON mode (v1.25+) needs the same keys and defaults in variables.json.
    "adminVMSize": "Standard_D2s_v5",
    "enableAzureMcpServer": False,
    # AI Search and AI Services send resource logs by default (Defender for Cloud); the others stay opt-in.
    "skipDiagAISearch": False,
    "skipDiagAIServices": False,
    # Azure OpenAI, Document Intelligence, registries and APIM too (modules/diagnostics/readme.md).
    "skipDiagAOAI": False,
    "skipDiagDocIntelligence": False,
    "skipDiagACR": False,
    "skipDiagAPIM": False,
    # Defender for Cloud compute baseline: encryption at host is on by default, Azure Backup is opt-in.
    "enableEncryptionAtHost": True,
    "enableVmBackup": False,
    **{key: True for key in (
        "skipDiagContentSafety", "skipDiagSpeech", "skipDiagVision",
    )},
    # AI Search accepts only Entra ID unless an operator re-enables keys (Defender for Cloud).
    "aiSearchDisableLocalAuth": True,
    # Logging (modules/diagnostics/readme.md): 30 days unless an operator keeps logs longer.
    "logAnalyticsRetentionDays": "30",
    "enableHubLoggingWorkspace": "false",
    "hubLogAnalyticsWorkspaceId": "",
    "updateDiagnosticSettings": "false",
    "enableVmMonitoring": "true",
    "enableAksContainerInsights": "false",
}
ENV_NAMES = {
    "enablePersonas": "ENABLE_PERSONAS", "aksSkuTier": "AKS_SKU_TIER",
    "enableProjectVM": "ENABLE_PROJECT_VM", "updateRbac": "UPDATE_RBAC",
    "adminVMSize": "ADMIN_VM_SIZE", "enableAzureMcpServer": "ENABLE_AZURE_MCP_SERVER",
    "enableEncryptionAtHost": "ENABLE_ENCRYPTION_AT_HOST", "enableVmBackup": "ENABLE_VM_BACKUP",
    "skipDiagAISearch": "SKIP_DIAG_AI_SEARCH", "skipDiagAIServices": "SKIP_DIAG_AI_SERVICES",
    "skipDiagAOAI": "SKIP_DIAG_AOAI", "skipDiagContentSafety": "SKIP_DIAG_CONTENT_SAFETY",
    "skipDiagDocIntelligence": "SKIP_DIAG_DOC_INTELLIGENCE",
    "skipDiagSpeech": "SKIP_DIAG_SPEECH", "skipDiagVision": "SKIP_DIAG_VISION",
    "aiSearchDisableLocalAuth": "AI_SEARCH_DISABLE_LOCAL_AUTH",
    "logAnalyticsRetentionDays": "LOG_ANALYTICS_RETENTION_DAYS",
    "enableHubLoggingWorkspace": "ENABLE_HUB_LOGGING_WORKSPACE",
    "hubLogAnalyticsWorkspaceId": "HUB_LOG_ANALYTICS_WORKSPACE_ID",
    "updateDiagnosticSettings": "UPDATE_DIAGNOSTIC_SETTINGS",
    "enableVmMonitoring": "ENABLE_VM_MONITORING",
    "enableAksContainerInsights": "ENABLE_AKS_CONTAINER_INSIGHTS",
    "skipDiagACR": "SKIP_DIAG_ACR", "skipDiagAPIM": "SKIP_DIAG_APIM",
}
UPLOAD_SCRIPT = GHA / "03a-GH-create-or-update-github-variables.sh"
# Names 03a reads from .env although .env.template leaves them out on purpose: name -> reason.
UNTEMPLATED_UPLOADS = {
    "PROJECT_IP_WHITELIST": "no workflow reads vars.PROJECT_IP_WHITELIST; preflight only falls back to it after "
                            "project_IP_whitelist, which the workflows set from the PROJECT_MEMBERS_IP_ADDRESS "
                            "secret, and that secret must not become a plain variable",
}
# Workflow vars.* names 03a does not upload, each reviewed. These are read only together with a name 03a
# uploads, in the same expression (every read line must include it): name -> that uploaded name.
WORKFLOW_FALLBACKS = {
    "DISABLE_WHITELISTING_FOR_BUILT_AGENTS": "DISABLE_WHITELISTING_FOR_BUILD_AGENTS",
    "COMMON_SUBNET_NAME": "SUBNET_COMMON_BASE",
}
# Workflow vars.* names that registered repositories get from factory enrollment (bootstrap/lib/factory_enrollment.py)
# while the .env route keeps the same value in a secret 03a uploads. Each is read only after that secret, in the same
# expression (every read line must include it): name -> that secret.
SECRET_FIRST = {
    "AZURE_CLIENT_ID": "AZURE_CLIENT_ID",
    "AZURE_TENANT_ID": "TENANT_ID",
}
OPERATOR_SWITCH = ("operator switch with a safe workflow default; no config template (.env.template, "
                   "variables.yaml, variables.json) defines it, so an operator sets it by hand")
# Names the .env route never sets: name -> reason.
NOT_FROM_ENV = {
    "AIFACTORY_GITHUB_ENVIRONMENTS": "written by bootstrap/lib/github_environments.py, which 03a runs with --ensure",
    "COMMON_LAKE_NAME_PREFIX_MAX8CHARS": "known gap: nothing sets it on the .env route, so the common lake gets no "
                                         "prefix, while the project phase reads LAKE_PREFIX on every route; a "
                                         "common-side fallback would deploy a second, empty lake under a new name",
    "DEPLOY_MODEL_GPT_4": "retired GPT-4 switch; no config template defines it and the workflow default is false",
    **{name: OPERATOR_SWITCH for name in (
        "DEPLOY_ONLY_AIGATEWAY_NETWORKING", "ENABLE_PROJECT_LAKE_ACCESS", "PROJECT_LAKE_ACCESS_LEGACY_LAYOUT",
        "PREFLIGHT_SKIP", "PREFLIGHT_STRICT", "PRIVATE_DNS_AND_VNET_LINK_ALL_GLOBAL_LOCATION",
        *(f"ZONE_{zone}_EXISTS" for zone in ("APIM", "AZURECONTAINERAPPS", "MONGO", "POSTGRES", "REDIS",
                                              "SERVICES_AI", "SQL")),
    )},
}


def workflow_var_reads():
    """Each vars.* name the GitHub workflows read -> the code part (comments dropped) of each line reading it."""
    reads = {}
    for workflow in sorted(GHA.glob("*.yml")):
        for line in workflow.read_text(encoding="utf-8").splitlines():
            code = "" if line.lstrip().startswith("#") else line.split(" #", 1)[0].strip()
            for name in re.findall(r"\bvars\.([A-Z][A-Z0-9_]*)\b", code):
                reads.setdefault(name, []).append(f"{workflow.name}: {code}")
    return reads


def variables_uploaded_by_03a():
    script = UPLOAD_SCRIPT.read_text(encoding="utf-8")
    repo_level = re.search(r"^repo_level_vars=\((.*?)^\)", script, re.M | re.S).group(1)
    names = set(re.findall(r'^\s*"([A-Z][A-Z0-9_]*)"', repo_level, re.M))
    return names | set(re.findall(r'create_or_update_variable \S+ "([A-Z][A-Z0-9_]*)"', script))


def secrets_uploaded_by_03a():
    script = UPLOAD_SCRIPT.read_text(encoding="utf-8")
    return set(re.findall(r'create_or_update_secret \S+ "([A-Z][A-Z0-9_]*)"', script))


def env_names_read_by_03a():
    """The .env names 03a uploads: each repo-level name, and the source of each explicit upload."""
    script = UPLOAD_SCRIPT.read_text(encoding="utf-8")
    repo_level = re.search(r"^repo_level_vars=\((.*?)^\)", script, re.M | re.S).group(1)
    names = set(re.findall(r'^\s*"([A-Z][A-Z0-9_]*)"', repo_level, re.M))
    return names | set(re.findall(
        r'create_or_update_(?:variable|secret) \S+ "[A-Z][A-Z0-9_]*" "\$\{?([A-Z][A-Z0-9_]*)', script))


def upload_spellings():
    """03a's env_spellings map: upload name -> the other .env spelling that fills it."""
    block = re.search(r"^declare -A env_spellings=\((.*?)^\)", UPLOAD_SCRIPT.read_text(encoding="utf-8"),
                      re.M | re.S)
    assert block, "03a lost its env_spellings map"
    return dict(re.findall(r"\[([A-Z][A-Z0-9_]*)\]=([A-Z][A-Z0-9_]*)", block.group(1)))


def env_after_03a_spellings(env_file):
    """Source env_file the way 03a does, apply its spelling block, print the resolved names."""
    script = UPLOAD_SCRIPT.read_text(encoding="utf-8")
    block = re.search(r"^declare -A env_spellings=\(.*?^done$", script, re.M | re.S).group(0)
    names = " ".join(upload_spellings())
    probe = (f"set -eo pipefail\nset -o allexport\nsource {env_file.name}\nset +o allexport\n{block}\n"
             f'for name in {names}; do printf "%s=%s\\n" "$name" "${{!name:-}}"; done\n')
    result = subprocess.run([run_ci.find_bash(), "--noprofile", "--norc", "-c", probe], cwd=env_file.parent,
                            capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stdout + result.stderr
    return dict(line.split("=", 1) for line in result.stdout.splitlines())


def load_override():
    spec = importlib.util.spec_from_file_location(
        "template_overrides", INFRA / "bicep/scripts/apply-json-config-overrides.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_both_consumer_keysets_have_canonical_json_and_ado_coverage():
    inventory = json.loads((Path(__file__).parent / "fixtures/template-source-keysets.json").read_text())
    baseline = json.loads((INFRA / "variables.json").read_text())["dev"]
    ado = yaml.safe_load((ADO / "variables/variables.yaml").read_text())["variables"]
    assert set(inventory) == {"project001", "project003"}
    for sections in inventory.values():
        assert set(sections) == {"dev", "stage_prod"}
        for keys in sections.values():
            assert isinstance(keys, list) and all(isinstance(key, str) for key in keys)
            canonical = {ALIASES.get(key, key) for key in keys}
            assert canonical <= baseline.keys()
            # GitHub repository setup/OIDC selectors are not Azure DevOps inputs.
            assert canonical - {key for key in canonical if key.startswith("GITHUB_")} - {"AZURE_CLIENT_ID"} <= ado.keys()


@pytest.mark.parametrize("key,default", DEFAULTS.items())
def test_defaults_match_all_three_templates_and_upload_allowlist(key, default):
    baseline = json.loads((INFRA / "variables.json").read_text())["dev"]
    ado = yaml.safe_load((ADO / "variables/variables.yaml").read_text())["variables"]
    env = dict(re.findall(r"^([A-Z][A-Z0-9_]*)=([^#\r\n]*)", (GHA / ".env.template").read_text(), re.M))
    expected = str(default).lower() if isinstance(default, bool) else default
    for actual in (baseline[key], ado[key], env[ENV_NAMES[key]].strip().strip("'\"")):
        assert str(actual).lower() == expected.lower()
    assert f'"{ENV_NAMES[key]}"' in (GHA / "03a-GH-create-or-update-github-variables.sh").read_text()


@pytest.mark.parametrize("key", [key for key in DEFAULTS if key.startswith("skipDiag")])
def test_diagnostic_flags_reach_bicep_in_both_providers(key):
    if key == "skipDiagAPIM":
        # APIM is deployed by the AI gateway job, not by a project phase: the two governed runner steps
        # (apim_gateway_config.load_config) and the classic pool step all read the flag.
        gateway = (ADO / "esml-infra-common/jobs/job-2-ai-gateway.yaml").read_text(encoding="utf-8")
        assert gateway.count("SKIP_DIAG_APIM: $(skipDiagAPIM)") == 3
        assert "SKIP_DIAG_APIM: ${{ vars.SKIP_DIAG_APIM || 'false' }}" in (GHA / "infra-ai-gateway.yml").read_text()
        return
    ado = (ADO / "esml-infra-project/jobs/job-2-genai-services.yaml").read_text(encoding="utf-8")
    gha = (GHA / "infra-project-phase.yml").read_text(encoding="utf-8")
    assert f'--parameters {key}="$({key})"' in ado
    assert f'--parameters {key}="${{{{ env.{key} }}}}"' in gha
    assert f"{key}: ${{{{ vars.{ENV_NAMES[key]}" in gha
    if key == "skipDiagAISearch":
        spec = importlib.util.spec_from_file_location(
            "_sync_capacity_runner", INFRA / "bicep/scripts/deploy-capacity-resource.py")
        capacity = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = capacity
        try:
            spec.loader.exec_module(capacity)
            result = capacity.deployment_parameters(
                {"parameters": {key: {"type": "bool", "defaultValue": True}}},
                {"parameters": {}}, {key.upper(): "false"}, {})
            assert result["parameters"][key]["value"] is False
        finally:
            sys.modules.pop(spec.name, None)


@pytest.mark.parametrize("alias,canonical", ALIASES.items())
def test_alias_normalized_per_environment_before_overlay(alias, canonical):
    override = load_override()
    values, _ = override.selected_values({"dev": {canonical: "base"}, "stage_prod": {alias: "override"}}, "prod")
    assert values[canonical] == "override"
    assert alias not in values
    values, _ = override.selected_values({"dev": {alias: "old", canonical: "current"}}, "dev")
    assert values[canonical] == "current"


def test_quoted_github_workflow_mapping_is_consumed():
    mappings = load_override().github_runtime_names(str(GHA / "infra-common.yml"))
    assert "adminUsername" in mappings["ADMIN_USERNAME"]


@pytest.mark.parametrize("alias", ["ENABLE_PERSONAS", "ENABLEPERSONAS"])
def test_persona_alias_overlay_is_authoritative(alias):
    values, _ = load_override().selected_values(
        {"dev": {"enablePersonas": False}, "stage_prod": {alias: True}}, "prod")
    assert values["enablePersonas"] == "true"


@pytest.mark.parametrize("template", ["05-compute-services", "07-ml-data-platform", "10-aifactory-dashboards"])
def test_aks_tier_reaches_each_aks_consumer(template):
    for path, expected in [
        (ADO / "esml-infra-project/jobs/job-2-genai-services.yaml", '--parameters aksSkuTier="$(aksSkuTier)"'),
        (GHA / "infra-project-phase.yml", '--parameters aksSkuTier="${{ env.aksSkuTier }}"'),
    ]:
        text = path.read_text(encoding="utf-8")
        command = text.split(f"/{template}.bicep", 1)[1].split("\n\n", 1)[0]
        assert expected in command


def test_github_project_type_is_not_cosmetic():
    assert 'ADMIN_PROJECT_TYPE="all"' in (GHA / ".env.template").read_text()
    assert '"ADMIN_PROJECT_TYPE"' in (GHA / "03a-GH-create-or-update-github-variables.sh").read_text()
    assert "admin_projectType: ${{ vars.ADMIN_PROJECT_TYPE || 'all' }}" in (GHA / "infra-project-phase.yml").read_text(encoding="utf-8")


def test_every_env_key_the_github_workflows_read_is_uploaded_by_03a():
    # A .env-driven GitHub setup only reaches vars.* through 03a; JSON mode does not use it.
    env = set(re.findall(r"^([A-Z][A-Z0-9_]*)=", (GHA / ".env.template").read_text(encoding="utf-8"), re.M))
    read = {name for workflow in GHA.glob("*.yml")
            for name in re.findall(r"\bvars\.([A-Z][A-Z0-9_]*)", workflow.read_text(encoding="utf-8"))}
    assert sorted((read & env) - variables_uploaded_by_03a() - SECRET_FIRST.keys()) == []


def test_every_name_03a_uploads_comes_from_the_env_template_or_a_spelling_alias():
    # 03a uploaded ALLOW_PUBLIC_ACCESS_WHEN_BEHIND_VNET while the template spells it ..._BEHINDVNET, so on the
    # .env route the workflows always fell back to 'false'.
    env = set(re.findall(r"^([A-Z][A-Z0-9_]*)=", (GHA / ".env.template").read_text(encoding="utf-8"), re.M))
    spellings = upload_spellings()
    assert sorted(spellings.keys() - env_names_read_by_03a()) == [], "map only names 03a uploads"
    assert sorted(spellings.keys() & set(spellings.values())) == [], "no chained spellings"
    assert sorted(spelling for spelling in spellings.values() if spelling not in env) == []
    assert all(reason.strip() for reason in UNTEMPLATED_UPLOADS.values())
    assert sorted(UNTEMPLATED_UPLOADS.keys() & env) == [], "remove exceptions the template now defines"
    assert sorted(env_names_read_by_03a() - env - spellings.keys() - UNTEMPLATED_UPLOADS.keys()) == []


def test_every_variable_the_github_workflows_read_is_uploaded_by_03a_or_reviewed():
    # The workflows read vars.DISABLE_*_FOR_USERS while .env.template and 03a used *_FORUSERS, so on the
    # .env route project users kept Contributor and RBAC Admin even when .env disabled them.
    reads, uploaded = workflow_var_reads(), variables_uploaded_by_03a()
    assert all(reason.strip() for reason in NOT_FROM_ENV.values())
    exceptions = WORKFLOW_FALLBACKS.keys() | NOT_FROM_ENV.keys() | SECRET_FIRST.keys()
    assert sorted(exceptions & uploaded) == [], "remove exceptions 03a now uploads"
    assert sorted(exceptions - reads.keys()) == [], "remove exceptions no workflow reads"
    assert sorted(set(WORKFLOW_FALLBACKS.values()) - uploaded) == [], "fallbacks must be uploaded names"
    assert sorted(set(SECRET_FIRST.values()) - secrets_uploaded_by_03a()) == [], "must be secrets 03a uploads"
    assert sorted(reads.keys() - uploaded - exceptions) == []
    unguarded = [line for name, fallback in WORKFLOW_FALLBACKS.items()
                 for line in reads.get(name, []) if not re.search(rf"\bvars\.{fallback}\b", line)]
    assert unguarded == [], "a fallback name must always be read together with the name 03a uploads"
    unguarded = [line for name, secret in SECRET_FIRST.items() for line in reads.get(name, [])
                 if not re.search(rf"\bsecrets\.{secret}\s*\|\|\s*vars\.{name}\b", line)]
    assert unguarded == [], "a registered-repository variable must always be read after the secret 03a uploads"


PUBLIC_ACCESS = "ALLOW_PUBLIC_ACCESS_WHEN_BEHIND_VNET"


@pytest.mark.parametrize("lines,name,expected", [
    (['DISABLE_CONTRIBUTOR_ACCESS_FORUSERS="true"'], "DISABLE_CONTRIBUTOR_ACCESS_FOR_USERS", "true"),
    (['DISABLE_RBAC_ADMIN_ON_RG_FORUSERS="true"'], "DISABLE_RBAC_ADMIN_ON_RG_FOR_USERS", "true"),
    (['DISABLE_RBAC_ADMIN_ON_RG_FORUSERS="true"', 'DISABLE_RBAC_ADMIN_ON_RG_FOR_USERS="false"'],
     "DISABLE_RBAC_ADMIN_ON_RG_FOR_USERS", "false"),
    # Least privilege: the template's "false" must not overwrite a "true" set on the repository by hand.
    (['DISABLE_CONTRIBUTOR_ACCESS_FORUSERS="false"'], "DISABLE_CONTRIBUTOR_ACCESS_FOR_USERS", ""),
    (['DISABLE_RBAC_ADMIN_ON_RG_FORUSERS="false"'], "DISABLE_RBAC_ADMIN_ON_RG_FOR_USERS", ""),
    (['DISABLE_RBAC_ADMIN_ON_RG_FORUSERS="TRUE"'], "DISABLE_RBAC_ADMIN_ON_RG_FOR_USERS", "TRUE"),
    (['ALLOW_PUBLIC_ACCESS_WHEN_BEHINDVNET="true"'], PUBLIC_ACCESS, "true"),
    (['ALLOW_PUBLIC_ACCESS_WHEN_BEHINDVNET="false"'], PUBLIC_ACCESS, "false"),
    (['ALLOW_PUBLIC_ACCESS_WHEN_BEHINDVNET="false"', 'ALLOW_PUBLIC_ACCESS_WHEN_BEHIND_VNET="true"'], PUBLIC_ACCESS, "true"),
    (['ALLOW_PUBLIC_ACCESS_WHEN_BEHINDVNET="true"', 'ALLOW_PUBLIC_ACCESS_WHEN_BEHIND_VNET=""'], PUBLIC_ACCESS, "true"),
    (['ALLOW_PUBLIC_ACCESS_WHEN_BEHIND_VNET="false"'], PUBLIC_ACCESS, "false"),
    ([], PUBLIC_ACCESS, ""),
    (['INPUT_COMMON_SP_SECRET_KEY="esml-common-sp-secret"'], "INPUT_COMMON_SPSECRET_KEY", "esml-common-sp-secret"),
])
def test_03a_fills_upload_names_from_either_spelling(tmp_path, lines, name, expected):
    env_file = tmp_path / ".env"
    env_file.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    assert env_after_03a_spellings(env_file)[name] == expected


def test_github_source_coverage_accounts_for_provider_aliases_and_exclusions():
    inventory = json.loads((Path(__file__).parent / "fixtures/template-source-keysets.json").read_text())
    env = set(re.findall(r"^([A-Z][A-Z0-9_]*)=", (GHA / ".env.template").read_text(), re.M))
    normalize = lambda name: re.sub("[^a-z0-9]", "", name.lower())
    normalized = {normalize(key) for key in env}
    mappings = {}
    for workflow in GHA.glob("*.yml"):
        for source, targets in load_override().github_runtime_names(str(workflow)).items():
            if source in env:
                for target in targets:
                    mappings[target] = source
    mappings.update({
        "aifactory-dash-01": "AIFACTORY_DASHBOARD_URL",
        "commonLakeNamePrefixMax8chars": "LAKE_PREFIX",
        "debug_disable_67_data_ml_platform": "DEBUG_DISABLE_67_ML_PLATFORM",
        "network_env_dev": "DEV_NETWORK_ENV", "network_env_stage": "STAGE_NETWORK_ENV",
        "network_env_prod": "PROD_NETWORK_ENV", "test_cidr_range": "STAGE_CIDR_RANGE",
        "dev_sub_id": "DEV_SUBSCRIPTION_ID", "test_sub_id": "STAGE_SUBSCRIPTION_ID",
        "prod_sub_id": "PROD_SUBSCRIPTION_ID", "project_IP_whitelist": "PROJECT_MEMBERS_IP_ADDRESS",
    })
    for prefix in ("dev", "test", "prod"):
        mappings.update({
            prefix + "_admin_bicep_input_keyvault_subscription": "AIFACTORY_SEEDING_KEYVAULT_SUBSCRIPTION_ID",
            prefix + "_admin_bicep_kv_fw": "AIFACTORY_SEEDING_KEYVAULT_NAME",
            prefix + "_admin_bicep_kv_fw_rg": "AIFACTORY_SEEDING_KEYVAULT_RG",
        })
    excluded = {
        "adminVMBuildAgentName", "adminVMBuildAgentPool", "azureDevOpsTenantId",
        "technical_admins_ad_object_id",
        *(prefix + suffix for prefix in ("dev", "test", "prod")
          for suffix in ("_service_connection", "_seeding_kv_service_connection")),
    }
    # ADO pool/connection identity has no GHA equivalent; human OIDs stay operator-owned,
    # rather than being published as guessed repository variables.
    for sections in inventory.values():
        for keys in sections.values():
            for key in keys:
                canonical = ALIASES.get(key, key)
                assert (normalize(canonical) in normalized or mappings.get(canonical) in env
                        or canonical in excluded), key


@pytest.mark.parametrize("alias,canonical", ALIASES.items())
def test_json_merge_preserves_existing_alias_values(tmp_path, alias, canonical):
    from .test_registered_personas import serializer
    template, active = tmp_path / "template.json", tmp_path / "active.json"
    template.write_text(json.dumps({"dev": {canonical: "default"}}))
    active.write_text(json.dumps({"dev": {alias: "configured"}, "stage_prod": {alias: "production"}}))
    serializer.merge_json_template(template, active)
    result = json.loads(active.read_text())
    assert result["dev"][canonical] == "configured"
    assert result["stage_prod"][canonical] == "production"
    assert result["dev"][alias] == "configured"


@pytest.mark.parametrize("provider,kind", [("GH", "json"), ("ADO", "json"), ("GH", "env"), ("ADO", "yaml")])
def test_actual_launcher_merge_keeps_mode_only_opt_in(tmp_path, monkeypatch, provider, kind):
    launcher = ROOT / "bootstrap" / f"{provider}-update-aifactory-and-run-project.sh"
    markers = {
        ("GH", "json"): '"${PYTHON[@]}" - "$CONFIG_FILE" "$CONFIG_TEMPLATE_FILE" "$RUNNER_LABEL" "$state_dir/current.env" <<\'PY\'\n',
        ("ADO", "json"): '"${PYTHON[@]}" - "$CONFIG_TEMPLATE_FILE" "$state_dir/variables.json" "$CONFIG_FILE" <<\'PY\'\n',
        ("GH", "env"): '"${PYTHON[@]}" - ".env" ".env.template" "$RUNNER_LABEL" <<\'PY\'\n',
        ("ADO", "yaml"): '"${PYTHON[@]}" - "$VARIABLES_TEMPLATE_FILE" "$state_dir/variables.yaml" "$VARIABLES_FILE" <<\'PY\'\n',
    }
    code = launcher.read_text(encoding="utf-8").split(markers[provider, kind], 1)[1].split("\nPY", 1)[0]
    active, template, output = (tmp_path / name for name in ("active", "template", "output"))
    if kind == "json":
        active.write_text(json.dumps({"dev": {"persona_access_mode": "groups-v1", "acrIpWhitelist": "configured"},
                                      "stage_prod": {"persona_access_mode": "legacy"}}))
        template.write_text(json.dumps({"dev": {"enablePersonas": False, "acr_IP_whitelist": ""}}))
        argv = ([str(active), str(template), "runner", str(tmp_path / "absent.env")] if provider == "GH"
                else [str(template), str(active), str(output)])
    elif kind == "env":
        active.write_text("PERSONA_ACCESS_MODE=groups-v1\n")
        template.write_text("ENABLE_PERSONAS=false\nPERSONA_ACCESS_MODE=legacy\n")
        argv = [str(active), str(template), "runner"]
    else:
        active.write_text('variables:\n  persona_access_mode: "groups-v1"\n')
        template.write_text('variables:\n  enablePersonas: false\n  persona_access_mode: legacy\n')
        argv = [str(template), str(active), str(output)]
    monkeypatch.chdir(ROOT)
    monkeypatch.setattr(sys, "argv", ["merge", *argv])
    exec(compile(code, str(launcher), "exec"), {"__name__": "__main__"})
    if kind == "json":
        result = json.loads((active if provider == "GH" else output).read_text())
        from .test_registered_personas import core
        assert core.mode(core.selected_config(result, "dev")) == "groups-v1"
        assert core.mode(core.selected_config(result, "prod")) == "legacy"
        assert result["dev"]["acr_IP_whitelist"] == "configured"
    elif kind == "env":
        assert "ENABLE_PERSONAS=true" in template.read_text()
    else:
        assert yaml.safe_load(output.read_text())["variables"]["enablePersonas"] is True
