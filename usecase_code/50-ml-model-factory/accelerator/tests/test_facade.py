"""UseCaseRunner facade: every emitted command is a valid factory CLI call for every leaf."""

import argparse
import json
import subprocess
import sys
from pathlib import Path

import pytest

from ml_model_factory import cli
from ml_model_factory.config import load_json, write_json
from ml_model_factory.facade import UseCaseRunner, find_leaf, find_root
from ml_model_factory.usecases import catalog, scenarios_by_task, selected_scenarios


ROOT = Path(__file__).resolve().parents[2]
SCENARIOS = scenarios_by_task(ROOT / "user-config" / "model" / "scenarios")
PAIRS = [(leaf, selected_scenarios(leaf, SCENARIOS[leaf.task])[0]) for leaf in catalog()
         if leaf.supported and selected_scenarios(leaf, SCENARIOS[leaf.task])]
RUNTIME = {
    "subscription_id": "00000000-0000-0000-0000-000000000001",
    "tenant_id": "00000000-0000-0000-0000-000000000002",
    "resource_group": "rg-example", "workspace_name": "mlw-example", "compute": "cpu-cluster",
    "aifactory": "example-001", "project": "001", "environment_name": "dev",
    "streaming": {"eventhubs": {"namespace": "ehns-example", "eventhub": "requests", "consumer_group": "factory"}},
}


def _parsers():
    found = {}

    def walk(parser, prefix=()):
        found[prefix] = parser
        for action in parser._actions:
            if isinstance(action, argparse._SubParsersAction):
                for name, child in action.choices.items():
                    walk(child, prefix + (name,))

    walk(cli.parser())
    return found


PARSERS = _parsers()


def assert_cli(command):
    assert command[:3] == [sys.executable, "-m", "ml_model_factory"], command
    arguments, prefix = command[3:], ()
    while arguments and prefix + (arguments[0],) in PARSERS:
        prefix, arguments = prefix + (arguments[0],), arguments[1:]
    assert prefix, command
    PARSERS[prefix].parse_args(arguments)  # SystemExit on an unknown or missing option


def runner(leaf, scenario, tmp_path):
    runtime = tmp_path / "runtime.json"
    write_json(runtime, RUNTIME)
    return UseCaseRunner(ROOT, scenario["name"], leaf, runtime=runtime, dry_run=True, echo=False)


@pytest.mark.parametrize("leaf, scenario", PAIRS, ids=[leaf.folder.as_posix() for leaf, _ in PAIRS])
def test_every_facade_step_is_a_valid_cli_command(leaf, scenario, tmp_path, monkeypatch):
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(AssertionError(a)))
    uc = runner(leaf, scenario, tmp_path)
    assert (uc.pattern, uc.mode, uc.technology) == (leaf.pattern, leaf.mode, leaf.technology.key)
    assert uc.paths.work == ROOT / "ml-environment" / "outputs" / scenario["name"] / leaf.run_key
    uc.acquire(); uc.prepare(); uc.train(); uc.sample_requests()
    uc.score(); uc.online_test(); uc.stream_local(); uc.stream_eventhubs()
    uc.lake_train() if leaf.mode == "custom" else None
    uc.render()
    for kind in ("batch", "online"):
        uc.serving_render(kind)
        uc.serving_deploy("azureml:model:1", kind=kind)
        uc.serving_invoke(kind=kind, endpoint="ep", model_id="azureml:model:1",
                          input_uri="azureml://datastores/x/paths/in/",
                          history_uri="azureml://datastores/x/paths/history.parquet")
    uc.serving_delete(kind="online", endpoint="ep")
    with pytest.raises(ValueError, match="kind must be"):
        uc.bundle("streaming")
    uc.stream_job_render("azureml:model:1"); uc.stream_job_submit(); uc.stream_schedule()
    uc.databricks_job_render(); uc.databricks_job_create("https://adb-1.1.azuredatabricks.net")
    uc.databricks_job_run("123", "https://adb-1.1.azuredatabricks.net"); uc.databricks_pipeline_render()
    factory = [command for command in uc.commands if command[1:3] == ["-m", "ml_model_factory"]]
    assert len(factory) >= 18
    for command in factory:
        assert_cli(command)


def test_lake_binding_writes_effective_runtime_only_when_bound_for_azure(tmp_path):
    from dataclasses import replace
    uc = runner(*PAIRS[0], tmp_path)
    write_json(tmp_path / "lake.json", {"project": "001"})
    uc.paths = replace(uc.paths, work=tmp_path / "work", lake_config=tmp_path / "lake.json")
    uc.use_lake()
    assert uc.effective_runtime == uc.paths.runtime
    uc.use_lake(for_azure=True)
    assert uc.effective_runtime == tmp_path / "work" / "runtime.local.json"
    assert load_json(uc.effective_runtime)["lake"] == {"project": "001"}


def test_guards_match_the_notebook_contracts(tmp_path):
    uc = runner(*PAIRS[0], tmp_path)
    with pytest.raises(ValueError, match="one submission route"):
        uc.submit("both")
    with pytest.raises(RuntimeError, match="Render and review"):
        uc.submit("sdk", job=tmp_path / "missing.yml")
    with pytest.raises(ValueError, match="MODEL_ID"):
        uc.serving_deploy("")
    with pytest.raises(ValueError, match="PIPELINE_JOB_NAME"):
        uc.register("")
    with pytest.raises(ValueError, match="DATABRICKS_JOB_ID"):
        uc.databricks_job_run("", "https://adb-1.1.azuredatabricks.net")
    with pytest.raises(ValueError, match="COMPONENT_VERSION"):
        uc.esml.train("")
    with pytest.raises(ValueError, match="INFERENCE_RUN_ID"):
        uc.esml.prepare_inference("")
    assert uc.esml.model_id() == ""


def test_submit_routes_and_registration_use_the_shared_scripts(tmp_path):
    uc = runner(*PAIRS[0], tmp_path)
    job = tmp_path / "pipeline.yml"
    job.write_text("type: pipeline\n", encoding="utf-8")
    cli_command = uc.submit("cli", job=job)
    assert cli_command[1].endswith("azureml_cli.py") and cli_command[-2:] == ["--job", str(job)]
    uc.submit("sdk", job=job)
    assert uc.commands[-1] == ["sdk-submit", str(job)]
    register = uc.register("pipeline-123")
    assert register[1].endswith("azureml_sdk.py") and register[-2:] == ["--model-name", uc.model_name]


def test_leaf_resolution_accepts_windows_paths_and_rejects_unsupported(tmp_path):
    assert find_leaf(r"usecase-type\batch\computer-vision\multi-label\notebook").task == "image_classification_multilabel"
    assert find_leaf("online/classification/azure-automl/notebook").mode == "automl"
    with pytest.raises(ValueError, match="not supported"):
        find_leaf("streaming/timeseries-forecasting/azure-automl/notebook")
    with pytest.raises(ValueError, match="Unknown use-case leaf"):
        find_leaf("batch/classification/unknown")
    with pytest.raises(ValueError, match="does not match"):
        UseCaseRunner(ROOT, "diabetes", "batch/regression/notebook")


def test_root_discovery_from_a_leaf_folder():
    assert find_root(ROOT / "usecase-type" / "batch" / "classification" / "notebook") == ROOT
    with pytest.raises(RuntimeError, match="50-ml-model-factory"):
        find_root(Path("/"))


def test_esml_steps_prepare_offline_from_the_rollout_example(tmp_path):
    pytest.importorskip("azure_esml", reason="esml-v2 checkout or azure-esml-sdk required")
    leaf = find_leaf("batch/classification/azureml-pipeline")
    uc = UseCaseRunner(ROOT, "diabetes", leaf, dry_run=True, echo=False)
    uc.esml.config_path = ROOT / "user-config" / "esml-rollout.example.json"
    uc.esml.output = tmp_path / "esml"
    request = uc.esml.prepare()
    assert json.dumps(request)
    assert (tmp_path / "esml" / uc.esml.run_id()).is_dir()
