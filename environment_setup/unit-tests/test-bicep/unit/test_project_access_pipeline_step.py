"""Opt-in access repair in the existing project pipeline, without Azure calls."""
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess

import pytest
import yaml


ROOT = Path(__file__).resolve().parents[4]
INFRA = ROOT / "environment_setup/aifactory"
ADO = INFRA / "bicep/copy_to_local_settings/azure-devops/esml-yaml-pipelines"
JOBS = ADO / "esml-infra-project/jobs"
HELPER = "azure-enterprise-scale-ml/environment_setup/aifactory/bicep/scripts/patch-project-access.sh"


@pytest.fixture(scope="module")
def services():
    return yaml.safe_load((JOBS / "job-2-genai-services.yaml").read_text(encoding="utf-8"))["steps"]


@pytest.fixture
def repair(services):
    matches = [step for step in services if step.get("name") == "repairProjectAccess"]
    assert len(matches) == 1, "The existing project job must contain exactly one access-repair step"
    return matches[0]


def test_flag_is_opt_in_in_both_configuration_templates():
    values = json.loads((INFRA / "variables.json").read_text(encoding="utf-8"))["dev"]
    variables = yaml.safe_load((ADO / "variables/variables.yaml").read_text(encoding="utf-8"))["variables"]
    assert str(values["enablePushOnACR"]).lower() == "false"
    assert str(variables["enablePushOnACR"]).lower() == "false"


@pytest.mark.parametrize("environment", ["dev", "stage", "test", "prod"])
@pytest.mark.parametrize("flag", [True, False, "true", "false"])
def test_selected_full_json_exports_the_runtime_flag(environment, flag, capsys):
    exporter = runpy.run_path(str(INFRA / "bicep/scripts/apply-json-config-overrides.py"))
    other = "false" if str(flag).lower() == "true" else "true"
    selected = {"enablePushOnACR": flag}
    payload = {"dev": selected if environment == "dev" else {"enablePushOnACR": other},
               "stage_prod": selected}
    values, _ = exporter["selected_values"](payload, environment)
    exporter["apply"](values, "azure-devops", None)
    assert f"##vso[task.setvariable variable=enablePushOnACR]{str(flag).lower()}" in capsys.readouterr().out


@pytest.mark.parametrize("flag", ["yes", "TRUE", "", 1, [], {}])
def test_invalid_flag_fails_before_deployment(flag, capsys):
    exporter = runpy.run_path(str(INFRA / "bicep/scripts/apply-json-config-overrides.py"))
    with pytest.raises(SystemExit):
        exporter["selected_values"]({"dev": {"enablePushOnACR": flag}}, "dev")
    assert "enablePushOnACR" in capsys.readouterr().err


def test_step_runs_after_json_and_personas_before_firewall_cleanup(services, repair):
    index = services.index(repair)
    assert next(i for i, step in enumerate(services)
                if step.get("displayName") == "00_apply_json_config_override") < index
    assert next(i for i, step in enumerate(services)
                if step.get("displayName") == "101-rbac-common-rg") < index
    assert index < next(i for i, step in enumerate(services)
                        if step.get("displayName") == "07_az_remove_ip_from_seeding_keyvault_FW_whitelist")
    for i, step in enumerate(services):
        if "${{ if eq(parameters.phase, 'foundry') }}" in step:
            assert i < index
    assert repair["condition"] == (
        "and(succeeded(), eq('${{ parameters.phase }}', 'foundry'), "
        "eq(variables['enablePushOnACR'], 'true'), eq(variables['useCommonACR'], 'true'), "
        "eq(variables['useCommonACR_override'], 'true'), "
        "ne(variables['deleteAllForProject'], 'true'), "
        "ne(variables['deleteAllServicesForProject'], 'true'), "
        "ne(variables['deleteAllServicesForCommon'], 'true'))"
    )
    assert repair.get("continueOnError", False) is False
    assert repair["inputs"]["azureSubscription"] == "${{ parameters.serviceConnection }}"
    assert repair["inputs"]["scriptType"] == "bash"
    assert repair["inputs"]["addSpnToEnvironment"] is False
    assert repair["env"] == {
        "ACCESS_CONFIG_FILE": "$(configOverrideFile)",
        "ACCESS_ENVIRONMENT": "$(dev_test_prod)",
        "ACCESS_SERVICE_CONNECTION": "${{ parameters.serviceConnection }}",
    }


def test_same_job_is_used_for_all_environments():
    pipeline = (ADO / "esml-infra-project/infra-project-genai.yaml").read_text(encoding="utf-8")
    assert pipeline.count("template: ./jobs/job-2-genai-services.yaml") == 6
    for environment in ("dev", "test", "prod"):
        assert f"serviceConnection: ${{{{ variables.{environment}_service_connection }}}}" in pipeline


def run_step(repair, tmp_path, config="settings folder/variables.json", exit_code=0, helper=True):
    if config == "settings folder/variables.json":
        path = tmp_path / config
        path.parent.mkdir()
        path.write_text('{"dev":{"enablePushOnACR":true}}', encoding="utf-8")
    if helper:
        path = tmp_path / HELPER
        path.parent.mkdir(parents=True)
        path.write_text('printf "%s\\n" "$@"\nexit "${PATCH_EXIT_CODE:-0}"\n', encoding="utf-8")
    bash = r"C:\Program Files\Git\bin\bash.exe" if os.name == "nt" else shutil.which("bash")
    return subprocess.run(
        [bash, "--noprofile", "--norc", "-c", repair["inputs"]["inlineScript"]],
        cwd=tmp_path, capture_output=True, text=True, timeout=30,
        env={**os.environ, "ACCESS_CONFIG_FILE": config, "ACCESS_ENVIRONMENT": "test",
             "ACCESS_SERVICE_CONNECTION": "existing connection '$(touch injected)'",
             "PATCH_EXIT_CODE": str(exit_code)},
    )


def test_real_step_script_passes_full_config_and_connection_as_literal_data(repair, tmp_path):
    result = run_step(repair, tmp_path)
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == [
        "--variables-json", "settings folder/variables.json", "--environment", "test",
        "--consumer-root", ".", "--service-connection", "existing connection '$(touch injected)'",
        "--mode", "apply",
    ]
    assert not (tmp_path / "injected").exists()


@pytest.mark.parametrize("config", ["", "$(configOverrideFile)", "missing.json"])
def test_missing_full_json_is_an_explicit_failure(repair, tmp_path, config):
    result = run_step(repair, tmp_path, config=config)
    assert result.returncode != 0
    assert "enablePushOnACR" in result.stdout + result.stderr
    assert "--mode" not in result.stdout


def test_older_submodule_gives_an_actionable_failure(repair, tmp_path):
    result = run_step(repair, tmp_path, helper=False)
    assert result.returncode != 0
    assert "submodule" in result.stdout + result.stderr


def test_patch_failure_is_not_swallowed(repair, tmp_path):
    assert run_step(repair, tmp_path, exit_code=17).returncode == 17
