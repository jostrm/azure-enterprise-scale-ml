"""Log Analytics retention, the hub logging workspace and diagnostic coverage; offline.

Target behavior: environment_setup/aifactory/bicep/modules/diagnostics/readme.md.
"""
from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path

import pytest

from domain.pipeline_contracts import ADO_COMMON, GHA_COMMON, deployments, load_pipeline


ROOT = Path(__file__).resolve().parents[4]
BICEP = ROOT / "environment_setup/aifactory/bicep"
RG_LEVEL = BICEP / "esml-common/main/13-rgLevel.bicep"
CLS = BICEP / "copy_to_local_settings"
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
