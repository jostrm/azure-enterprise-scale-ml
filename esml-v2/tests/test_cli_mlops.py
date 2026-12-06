"""`esml mlops-*`: a thin client over ModelLifecycle (the CLI only maps arguments and prints the outcome)."""
import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from azure_esml import cli
from ml_model_factory.azureml import ModelSelectionRejected
from ml_model_factory.config import write_json


COMMON = ["--config", "rollout.json", "--scenarios", "scenarios", "--scenario", "air-passengers", "--output", "out"]
CONFIG = {"data_date_utc": "2026-12-03",
          "scenarios": {"air-passengers": {"mode": "custom", "data_version": "v3", "compute": "cpu", "input_path": "x"}}}


@pytest.fixture
def life(monkeypatch):
    fake = MagicMock()
    monkeypatch.setattr(cli, "_lifecycle", lambda args: (fake, CONFIG))
    return fake


def run(capsys, *argv):
    code = cli.main(list(argv))
    captured = capsys.readouterr()
    return code, (json.loads(captured.out) if captured.out.strip() else None), captured.err


def test_train_takes_date_version_and_mode_from_the_reviewed_binding(life, capsys, tmp_path):
    policy = tmp_path / "policy.json"
    write_json(policy, {"schema": "aifactory.model-selection-policy/v1"})
    life.retrain.return_value = {"decision": "candidate_wins", "model_id": "azureml:M05_air_passengers:2"}
    code, printed, _ = run(capsys, "mlops-train", *COMMON, "--run-id", "ci-41", "--component-version", "1.0.41",
                           "--selection-policy", str(policy))
    assert code == 0 and printed["decision"] == "candidate_wins"
    life.retrain.assert_called_once_with(
        run_id="ci-41", mode="custom", data_date_utc="2026-12-03", data_version="v3", component_version="1.0.41",
        selection_policy={"schema": "aifactory.model-selection-policy/v1"}, timeout_seconds=7200, poll_seconds=30)


def test_a_kept_champion_succeeds_and_a_blocked_comparison_fails(life, capsys, tmp_path):
    policy = tmp_path / "policy.json"
    write_json(policy, {})
    life.retrain.return_value = {"decision": "champion_kept", "model_id": "azureml:M05_air_passengers:1"}
    arguments = ("mlops-train", *COMMON, "--run-id", "ci-42", "--component-version", "1.0.42",
                 "--selection-policy", str(policy))
    assert run(capsys, *arguments)[0] == 0
    life.retrain.side_effect = ModelSelectionRejected({"decision": "blocked", "reasons": ["evaluation differs"]})
    code, printed, error = run(capsys, *arguments)
    assert code == 1 and printed is None and "evaluation differs" in error


def test_score_with_input_rows_uploads_and_scores_through_the_facade(life, capsys, tmp_path, monkeypatch):
    pytest.importorskip("pandas")
    rows = tmp_path / "requests.csv"
    rows.write_text("request_id,Month\nr1,1961-01-01\nr2,1961-02-01\n", encoding="utf-8")
    monkeypatch.setattr(cli, "_lake", lambda facade: "the-lake")
    life.score.return_value = {"job": "score-job", "status": "Completed", "rows": 2}
    arguments = ("mlops-score", *COMMON, "--model-id", "azureml:M05_air_passengers:1", "--inference-date",
                 "2026-12-03", "--inference-run-id", "smoke-7", "--input", str(rows))
    code, printed, _ = run(capsys, *arguments)
    assert code == 0 and printed["rows"] == 2
    call = life.score.call_args
    assert call.args[0]["request_id"].tolist() == ["r1", "r2"]
    assert call.kwargs == {"lake": "the-lake", "model_id": "azureml:M05_air_passengers:1", "mode": "custom",
                           "inference_date_utc": "2026-12-03", "inference_run_id": "smoke-7",
                           "timeout_seconds": 7200, "poll_seconds": 30}
    code, _, error = run(capsys, *arguments, "--plan-only")
    assert code == 1 and "score rows now" in error


def test_score_can_sample_its_rows_from_the_bindings_lake_source(life, capsys, tmp_path, monkeypatch):
    scenarios = tmp_path / "scenarios"
    scenarios.mkdir()
    write_json(scenarios / "air-passengers.json", {"name": "air-passengers"})
    monkeypatch.setattr(cli, "_lake", lambda facade: "the-lake")
    life.sample_requests.return_value = "sampled-frame"
    life.score.return_value = {"rows": 3}
    code, printed, _ = run(capsys, "mlops-score", "--config", "rollout.json", "--scenarios", str(scenarios),
                           "--scenario", "air-passengers", "--output", "out", "--model-id",
                           "azureml:M05_air_passengers:1", "--inference-date", "2026-12-03", "--inference-run-id",
                           "smoke-8", "--sample-rows", "3")
    assert code == 0 and printed == {"rows": 3}
    life.sample_requests.assert_called_once_with({"name": "air-passengers"}, input_path="x", rows=3,
                                                 work=Path("out") / "smoke-8" / "requests-work", lake="the-lake")
    assert life.score.call_args.args[0] == "sampled-frame"


def test_setup_binds_the_lake_datastore_and_creates_the_pinned_environment(life, capsys, monkeypatch):
    config = {**CONFIG, "runtime": {"environment": "azureml:esml-v2-cpu:20260928", "compute": "cpu"}}
    monkeypatch.setattr(cli, "_lifecycle", lambda args: (life, config))
    life.project.connect_datastore.return_value = {"name": "esml_shared_lake"}
    life.project.target.workspace_name = "aml-dev"
    life.project.backend.ensure_environment.return_value = {"reference": "azureml:esml-v2-cpu:20260928", "created": True}
    code, printed, _ = run(capsys, "mlops-setup", *COMMON, "--environment-file", "env.yml")
    assert code == 0 and printed["datastore"] == {"name": "esml_shared_lake"} and printed["environment"]["created"]
    assert printed["workspace"] == "aml-dev" and printed["compute"] == "cpu"
    life.project.backend.ensure_environment.assert_called_once_with(Path("env.yml"), "20260928")
    life.project.backend.ensure_environment.return_value = {"reference": "azureml:other:20260928", "created": False}
    code, _, error = run(capsys, "mlops-setup", *COMMON, "--environment-file", "env.yml")
    assert code == 1 and "pins azureml:esml-v2-cpu:20260928" in error
    config["runtime"]["environment"] = "azureml://registries/azureml/environments/x/versions/1"
    code, _, error = run(capsys, "mlops-setup", *COMMON, "--environment-file", "env.yml")
    assert code == 1 and "pinned workspace environment" in error


def test_a_clean_install_brings_the_module_the_azure_ml_sdk_imports_without_declaring():
    import tomllib
    project = tomllib.loads((Path(__file__).resolve().parents[1] / "pyproject.toml").read_text(encoding="utf-8"))
    assert any(item.startswith("six") for item in project["project"]["dependencies"])


def test_a_missing_module_shows_where_the_import_came_from(life, capsys):
    life.leader.side_effect = ModuleNotFoundError("No module named 'six'")
    code, printed, error = run(capsys, "mlops-leader", *COMMON)
    assert code == 1 and printed is None
    assert "Traceback" in error and "ERROR: No module named 'six'" in error
    life.leader.side_effect = ValueError("a user error")
    assert "Traceback" not in run(capsys, "mlops-leader", *COMMON)[2]


def test_export_import_score_and_leader_map_to_the_facade(life, capsys):
    life.export_model.return_value = {"package_sha256": "a" * 64}
    life.import_model.return_value = {"model_id": "azureml:M05_air_passengers:1"}
    life.plan_batch_scoring.return_value = {"input": "in", "output": "out"}
    life.run_batch_scoring.return_value = {"job": "score-job", "status": "Completed"}
    life.leader.return_value = {"version": "4", "tags": {"leading": "true"}}
    life.model_name = "M05_air_passengers"
    assert run(capsys, "mlops-export", *COMMON, "--model-id", "azureml:M05_air_passengers:2", "--package", "pkg")[0] == 0
    life.export_model.assert_called_once_with("azureml:M05_air_passengers:2", Path("pkg"))
    assert run(capsys, "mlops-import", *COMMON, "--package", "pkg")[1]["model_id"] == "azureml:M05_air_passengers:1"
    life.import_model.assert_called_once_with(Path("pkg"))
    code, printed, _ = run(capsys, "mlops-score", *COMMON, "--model-id", "azureml:M05_air_passengers:1",
                           "--inference-date", "2026-12-03", "--inference-run-id", "score-7", "--plan-only")
    assert code == 0 and printed == {"input": "in", "output": "out"}
    life.plan_batch_scoring.assert_called_once_with(model_id="azureml:M05_air_passengers:1", mode="custom",
                                                    inference_date_utc="2026-12-03", inference_run_id="score-7")
    life.run_batch_scoring.assert_not_called()
    code, printed, _ = run(capsys, "mlops-score", *COMMON, "--inference-run-id", "score-7")
    assert code == 0 and printed["status"] == "Completed"
    life.run_batch_scoring.assert_called_once_with("score-7", timeout_seconds=7200, poll_seconds=30)
    code, printed, _ = run(capsys, "mlops-leader", *COMMON)
    assert printed == {"model_id": "azureml:M05_air_passengers:4", "tags": {"leading": "true"}}
    life.leader.return_value = None
    assert run(capsys, "mlops-leader", *COMMON)[1] == {"model_id": None, "tags": {}}
