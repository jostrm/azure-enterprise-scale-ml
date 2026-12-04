"""MLOps lifecycle facade: the leader comes from the registry, promotion is a package with lineage."""
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from azure_esml import ESMLProject, LakeSettings
from azure_esml.base_layer.contracts import IModelRegistry
from azure_esml.domain_layer.mlops import LEADING_TAG, ModelLifecycle
from azure_esml.domain_layer.rollout import AzureMLRollout
from ml_model_factory.azureml import ModelSelectionRejected
from ml_model_factory.config import load_json, write_json


ROOT = Path(__file__).resolve().parents[1]
NUMBER = 11
POLICY = {"schema": "aifactory.model-selection-policy/v1"}


def configuration(environment="dev"):
    config = load_json(ROOT / "examples" / "app_layer" / "lake_settings.json")
    config.pop("use_common_datalake_storage", None)
    config.pop("storage_targets", None)
    config["runtime"]["environment_name"] = environment
    return config


class FakeRegistry(IModelRegistry):
    """In-memory model registry: versions keyed by number, tags mutable, downloads copy a local model folder."""

    def __init__(self, source: Path | None = None):
        self.versions: dict[str, dict] = {}
        self.tag_writes: list[tuple[str, str]] = []
        self.source = source

    def add(self, name, version, **tags):
        self.versions[str(version)] = {"name": name, "version": str(version), "id": f"azureml:{name}:{version}",
                                       "type": "mlflow_model", "tags": dict(tags)}
        return self.versions[str(version)]

    def list_versions(self, name):
        return [dict(item, tags=dict(item["tags"])) for item in self.versions.values() if item["name"] == name]

    def set_tags(self, name, version, tags):
        self.versions[str(version)]["tags"] = dict(tags)
        self.tag_writes.append((str(version), tags.get(LEADING_TAG)))
        return dict(self.versions[str(version)])

    def download(self, name, version, destination):
        target = Path(destination) / name / "model"
        target.mkdir(parents=True)
        for path in self.source.iterdir():
            (target / path.name).write_bytes(path.read_bytes())


def lifecycle(tmp_path, environment="dev", registry=None):
    project = ESMLProject(LakeSettings.from_dict(configuration(environment)))
    backend = MagicMock()
    backend.target = project.target
    project = ESMLProject(project.settings, backend=backend)
    registry = registry or FakeRegistry()
    return ModelLifecycle(AzureMLRollout(project, tmp_path), registry, model_number=NUMBER), registry, backend


def scope_tags(life, **more):
    return {**life.scope, "quality_gate": "passed", "pipeline_job": "job-1", **more}


def trained(life, model_id):
    """A training that completes and registers model_id; the rollout's own steps are covered by its tests."""
    life.rollout.prepare = MagicMock()
    life.rollout.register_definitions = MagicMock()
    life.rollout.execute_training = MagicMock(return_value={"model_id": model_id, "job": "job-2"})


def retrain(life, run_id="run-2"):
    return life.retrain(run_id=run_id, mode="custom", data_date_utc="2026-12-03", component_version="1.0.2",
                        selection_policy=POLICY)


def test_the_leader_is_the_highest_version_tagged_leading(tmp_path):
    life, registry, _ = lifecycle(tmp_path)
    assert life.leader() is None
    registry.add(life.model_name, 1, **scope_tags(life, leading="false"))
    registry.add(life.model_name, 2, **scope_tags(life, leading="true"))
    registry.add(life.model_name, 3, **scope_tags(life))
    assert life.leader()["version"] == "2"
    registry.add(life.model_name, 4, **scope_tags(life, leading="true"))
    assert life.leader()["version"] == "4"  # an interrupted hand-over leaves two: the newest one leads


def test_first_training_has_no_champion_and_the_winner_becomes_the_leader(tmp_path):
    life, registry, _ = lifecycle(tmp_path)
    trained(life, f"azureml:{life.model_name}:1")
    registry.add(life.model_name, 1, **scope_tags(life))
    outcome = retrain(life, "run-1")
    call = life.rollout.execute_training.call_args.kwargs
    assert call["no_champion"] is True and call["champion_evaluation"] is None and call["selection_policy"] == POLICY
    assert outcome["decision"] == "candidate_wins" and outcome["previous_leader"] is None
    assert registry.versions["1"]["tags"][LEADING_TAG] == "true"
    assert load_json(tmp_path / "run-1" / "mlops-outcome.json") == outcome


def test_retraining_compares_with_the_leaders_own_evaluation_and_hands_over_the_lead(tmp_path):
    life, registry, _ = lifecycle(tmp_path)
    registry.add(life.model_name, 1, **scope_tags(life, leading="true", pipeline_job="job-1"))
    registry.add(life.model_name, 2, **scope_tags(life, pipeline_job="job-2"))
    trained(life, f"azureml:{life.model_name}:2")
    evidence = {"model_id": "champion", "metrics": {"rmse": 30.0}}

    def download(job, output, destination):
        assert (job, output) == ("job-1", "report")
        write_json(Path(destination) / "named-outputs" / "report" / "comparison.json", evidence)
    life.project.download_output = download
    outcome = retrain(life)
    call = life.rollout.execute_training.call_args.kwargs
    assert call["no_champion"] is False and call["champion_evaluation"] == evidence
    assert outcome["decision"] == "candidate_wins" and outcome["previous_leader"] == f"azureml:{life.model_name}:1"
    assert registry.tag_writes == [("2", "true"), ("1", "false")]  # the new leader first: never a moment without one


def test_a_kept_champion_stays_the_leader_and_nothing_is_tagged(tmp_path):
    life, registry, _ = lifecycle(tmp_path)
    registry.add(life.model_name, 1, **scope_tags(life, leading="true"))
    trained(life, "unused")
    life.project.download_output = lambda job, output, destination: write_json(
        Path(destination) / "comparison.json", {"model_id": "champion"})
    life.rollout.execute_training.side_effect = ModelSelectionRejected(
        {"decision": "champion_kept", "promotion_allowed": False, "reasons": ["All selected metrics tie"]})
    outcome = retrain(life)
    assert outcome["decision"] == "champion_kept" and outcome["promotion_allowed"] is False
    assert outcome["model_id"] == f"azureml:{life.model_name}:1" and registry.tag_writes == []


def test_a_blocked_comparison_fails_the_training(tmp_path):
    life, registry, _ = lifecycle(tmp_path)
    registry.add(life.model_name, 1, **scope_tags(life, leading="true"))
    trained(life, "unused")
    life.project.download_output = lambda job, output, destination: write_json(
        Path(destination) / "comparison.json", {"model_id": "champion"})
    life.rollout.execute_training.side_effect = ModelSelectionRejected(
        {"decision": "blocked", "promotion_allowed": False, "reasons": ["Candidate and champion evaluation differ"]})
    with pytest.raises(ModelSelectionRejected):
        retrain(life)
    assert registry.tag_writes == [] and not (tmp_path / "run-2" / "mlops-outcome.json").exists()


def model_folder(tmp_path):
    folder = tmp_path / "trained-model"
    folder.mkdir()
    (folder / "MLmodel").write_text("flavors: {python_function: {}}\n", encoding="utf-8")
    (folder / "model.pkl").write_bytes(b"weights-v1")
    return folder


def exported(tmp_path):
    registry = FakeRegistry(model_folder(tmp_path))
    dev, _, backend = lifecycle(tmp_path / "dev", registry=registry)
    model = registry.add(dev.model_name, 3, **scope_tags(dev, selection_status="winner", leading="true"))
    backend.get_model.return_value = model
    package = tmp_path / "package"
    manifest = dev.export_model(f"azureml:{dev.model_name}:3", package)
    return dev, package, manifest


def test_export_writes_the_evaluated_artifact_with_its_hashes_and_origin(tmp_path):
    dev, package, manifest = exported(tmp_path)
    assert manifest == load_json(package / "promotion.json")
    assert manifest["source"]["scope"] == dev.scope and manifest["source"]["version"] == "3"
    assert set(manifest["files"]) == {"MLmodel", "model.pkl"} and len(manifest["package_sha256"]) == 64
    assert (package / manifest["model_path"] / "MLmodel").is_file()


@pytest.mark.parametrize("tags, message", [
    ({"quality_gate": "failed", "pipeline_job": "job-1"}, "quality gate"),
    ({"quality_gate": "passed", "pipeline_job": "job-1", "environment": "prod"}, "environment"),
])
def test_export_refuses_a_model_without_a_passed_gate_or_from_another_scope(tmp_path, tags, message):
    registry = FakeRegistry(model_folder(tmp_path))
    dev, _, backend = lifecycle(tmp_path / "dev", registry=registry)
    backend.get_model.return_value = registry.add(dev.model_name, 3, **{**dev.scope, **tags})
    with pytest.raises(ValueError, match=message):
        dev.export_model(f"azureml:{dev.model_name}:3", tmp_path / "package")


def test_import_registers_the_same_artifact_in_the_target_environment_with_its_origin(tmp_path):
    dev, package, manifest = exported(tmp_path)
    test, registry, backend = lifecycle(tmp_path / "test", environment="test")

    def register(definition):
        return registry.add(definition["name"], 1, **definition["tags"])
    backend.register_model.side_effect = register
    result = test.import_model(package)
    definition = backend.register_model.call_args.args[0]
    assert Path(definition["path"]) == (package / manifest["model_path"]).resolve()
    tags = registry.versions["1"]["tags"]
    assert tags["environment"] == "test" and tags["origin_environment"] == "dev" and tags["origin_model_version"] == "3"
    assert tags["promotion_package_sha256"] == manifest["package_sha256"] and tags[LEADING_TAG] == "true"
    assert tags["quality_gate"] == "passed" and tags["pipeline_job"] == "job-1"
    assert result["model_id"] == f"azureml:{test.model_name}:1" and result["origin"] == manifest["source"]["model_id"]
    assert test.import_model(package)["model_id"] == result["model_id"]  # the same package never registers twice
    backend.register_model.assert_called_once()


def test_import_refuses_changed_files_a_changed_manifest_and_the_same_environment(tmp_path):
    dev, package, manifest = exported(tmp_path)
    with pytest.raises(ValueError, match="another environment"):
        dev.import_model(package)
    test, _, backend = lifecycle(tmp_path / "test", environment="test")
    (package / manifest["model_path"] / "model.pkl").write_bytes(b"weights-v2")
    with pytest.raises(ValueError, match="differ from the exported package"):
        test.import_model(package)
    (package / manifest["model_path"] / "model.pkl").write_bytes(b"weights-v1")
    write_json(package / "promotion.json", {**manifest, "source": {**manifest["source"], "version": "9"}})
    with pytest.raises(ValueError, match="manifest was changed"):
        test.import_model(package)
    backend.register_model.assert_not_called()


class FakeLake:
    """ILakeFolder in memory: create-only uploads, predictions served for the output prefix."""

    def __init__(self, predictions=None):
        self.uploads, self.predictions = {}, predictions

    def upload_folder(self, folder, prefix):
        if prefix in self.uploads:
            raise ValueError("Lake path is not empty")
        self.uploads[prefix] = sorted(path.name for path in Path(folder).iterdir())
        return {name: "0" * 64 for name in self.uploads[prefix]}

    def read_parquet(self, prefix, name="predictions.parquet"):
        return self.predictions, prefix + "/" + name

    def download_one(self, prefix, destination, *, suffix):
        self.downloads = getattr(self, "downloads", []) + [prefix]
        target = Path(destination) / ("source" + suffix)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(self.source, encoding="utf-8")
        return target


def test_scoring_requests_come_from_the_held_out_months_of_the_lakes_source_without_labels(tmp_path):
    pd = pytest.importorskip("pandas")
    scenario = load_json(ROOT.parent / "usecase_code" / "50-ml-model-factory" / "user-config" / "model"
                         / "scenarios" / "air-passengers.json")
    config = configuration()
    model = next(item for item in config["models"] if item["model_number"] == NUMBER)
    model["use_case"] = "air-passengers"
    project = ESMLProject(LakeSettings.from_dict(config))
    life = ModelLifecycle(AzureMLRollout(project, tmp_path), FakeRegistry(), model_number=NUMBER)
    months = pd.period_range("1949-01", "1960-12", freq="M")
    lake = FakeLake()
    lake.source = "Month,#Passengers\n" + "".join(f"{month},{100 + index}\n" for index, month in enumerate(months))
    frame = life.sample_requests(scenario, input_path="mlops/v1/air/in", rows=3, work=tmp_path / "work", lake=lake)
    assert list(frame.columns) == ["request_id", "Month"] and len(frame) == 3 and frame["request_id"].is_unique
    assert str(frame["Month"].min())[:4] == "1960"  # the last twelve months are the held-out test window
    again = life.sample_requests(scenario, input_path="mlops/v1/air/in", rows=3, work=tmp_path / "work", lake=lake)
    assert again.equals(frame) and lake.downloads == ["mlops/v1/air/in"]
    with pytest.raises(ValueError, match="use case"):
        life.sample_requests({**scenario, "name": "delhi-weather"}, input_path="x", rows=3, work=tmp_path / "w2", lake=lake)


def scoring(life, lake, frame, run="score-9"):
    return life.score(frame, lake=lake, model_id=f"azureml:{life.model_name}:7", mode="custom",
                      inference_date_utc="2026-12-03", inference_run_id=run)


def test_scoring_uploads_unlabeled_gold_rows_once_and_checks_one_prediction_per_request(tmp_path):
    pd = pytest.importorskip("pandas")
    life, _, _ = lifecycle(tmp_path)
    life.project.execute_pipeline = MagicMock(return_value={"name": "score-job", "status": "Running"})
    life.project.wait_for_completion = MagicMock(return_value={"name": "score-job", "status": "Completed"})
    frame = pd.DataFrame({"request_id": ["r1", "r2"], "Month": ["1961-01-01", "1961-02-01"]})
    lake = FakeLake(pd.DataFrame({"request_id": ["r1", "r2"], "prediction": [450.0, 430.0]}))
    result = scoring(life, lake, frame)
    (prefix, files), = lake.uploads.items()
    assert prefix.endswith("/models/7/runs/score-9/gold") and "lineage.json" in files
    assert result["rows"] == 2 and result["status"] == "Completed" and result["job"] == "score-job"
    assert result["predictions"].endswith("/predictions.parquet")
    lineage = load_json(tmp_path / "score-9" / "gold-input" / "lineage.json")
    assert lineage["purpose"] == "inference" and lineage["labels_included"] is False and lineage["scope"] == life.scope
    assert scoring(life, lake, frame)["rows"] == 2  # a repeat reads the receipts: no second upload or job
    assert len(lake.uploads) == 1
    life.project.execute_pipeline.assert_called_once()


def test_scoring_refuses_rows_without_unique_request_ids_and_incomplete_predictions(tmp_path):
    pd = pytest.importorskip("pandas")
    life, _, _ = lifecycle(tmp_path)
    life.project.execute_pipeline = MagicMock(return_value={"name": "score-job", "status": "Running"})
    life.project.wait_for_completion = MagicMock(return_value={"name": "score-job", "status": "Completed"})
    lake = FakeLake(pd.DataFrame({"request_id": ["r1"], "prediction": [450.0]}))
    with pytest.raises(ValueError, match="unique request_id"):
        scoring(life, lake, pd.DataFrame({"request_id": ["r1", "r1"], "Month": ["1961-01-01", "1961-02-01"]}))
    assert lake.uploads == {}
    frame = pd.DataFrame({"request_id": ["r1", "r2"], "Month": ["1961-01-01", "1961-02-01"]})
    with pytest.raises(ValueError, match="one usable prediction per request"):
        scoring(life, lake, frame, run="score-10")


def test_scoring_a_promoted_version_carries_the_origin_the_registry_recorded(tmp_path):
    life, registry, _ = lifecycle(tmp_path, environment="test")
    registry.add(life.model_name, 1, **life.scope, origin_environment="dev", origin_model_version="2")
    registry.add(life.model_name, 2, **life.scope)
    planned = life.plan_batch_scoring(model_id=f"azureml:{life.model_name}:1", mode="custom",
                                      inference_date_utc="2026-12-03", inference_run_id="score-1")
    assert planned["model_origin"] == {"environment": "dev", "model_version": "2"}
    manifest = load_json(Path(planned["pipeline"]).parent / "manifest.json")
    assert manifest["request"]["model_origin"] == {"environment": "dev", "model_version": "2"}
    trained_here = life.plan_batch_scoring(model_id=f"azureml:{life.model_name}:2", mode="custom",
                                           inference_date_utc="2026-12-03", inference_run_id="score-2")
    assert "model_origin" not in trained_here
    assert "model_origin" not in load_json(Path(trained_here["pipeline"]).parent / "manifest.json")["request"]


def test_batch_scoring_is_planned_for_a_pinned_version_and_submitted_once(tmp_path):
    life, _, _ = lifecycle(tmp_path)
    planned = life.plan_batch_scoring(model_id=f"azureml:{life.model_name}:7", mode="custom",
                                      inference_date_utc="2026-12-03", inference_run_id="score-1")
    assert planned["model_id"] == f"azureml:{life.model_name}:7" and planned["published"] is False
    assert "/models/7/runs/score-1/gold/" in planned["input"] and "/models/7/runs/score-1/out/" in planned["output"]
    with pytest.raises(ValueError, match="model name"):
        life.plan_batch_scoring(model_id="azureml:other:7", mode="custom", inference_date_utc="2026-12-03",
                                inference_run_id="score-2")
    life.project.execute_pipeline = MagicMock(return_value={"name": "score-job", "status": "Running"})
    life.project.wait_for_completion = MagicMock(return_value={"name": "score-job", "status": "Completed"})
    first = life.run_batch_scoring("score-1")
    assert first["job"] == "score-job" and first["status"] == "Completed" and first["output"] == planned["output"]
    assert life.run_batch_scoring("score-1") == first
    life.project.execute_pipeline.assert_called_once()
