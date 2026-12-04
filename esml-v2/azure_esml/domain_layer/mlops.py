"""MLOps lifecycle of one model in one environment (Facade over AzureMLRollout and the model registry).

The rollout trains, evaluates and registers behind its gates. This facade adds the three things CI/CD needs on top:

* the champion is the registry's leading version (tag ``leading=true``), compared through its own evaluation report;
* a winning candidate takes over the lead (the new leader is tagged first, so there is never a moment without one);
* a model moves to another environment as a package: the exact evaluated artifact, its file hashes and its origin.
  The target registers it as a new version with its own environment and ``origin_*`` tags. A version is never
  relabeled in place, and one package registers once.
"""

import hashlib
from pathlib import Path

from ml_model_factory.config import load_json, write_json
from ml_model_factory.lake import identifier
from ml_model_factory.selection import canonical_hash
from ml_model_factory.serving import _model_name_version
from ml_model_factory.tags import assert_scope

from azure_esml.base_layer.contracts import ILakeFolder, IModelRegistry

from .contracts import PipelineRequest, PipelineType
from .project import ESMLProject
from .rollout import AzureMLRollout


LEADING_TAG = "leading"
OUTCOME_SCHEMA = "esml.mlops-training-outcome/v1"
PACKAGE_SCHEMA = "esml.model-promotion-package/v1"
PACKAGE_FILE = "promotion.json"


def _order(version: dict) -> tuple[int, str]:
    text = str(version["version"])
    return (int(text) if text.isdigit() else -1, text)


def _file_hashes(root: Path) -> dict[str, str]:
    return {path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(root.rglob("*")) if path.is_file()}


def _package_hash(manifest: dict) -> str:
    return canonical_hash({key: manifest[key] for key in ("model_name", "model_type", "source", "files")})


class ModelLifecycle:
    def __init__(self, rollout: AzureMLRollout, registry: IModelRegistry, *, model_number: int):
        self.rollout = rollout
        self.registry = registry
        self.model_number = model_number

    @property
    def project(self) -> ESMLProject:
        return self.rollout.project

    @property
    def scope(self) -> dict:
        return dict(self.project.settings.scope)

    @property
    def model_name(self) -> str:
        model = self.project.settings.model(self.model_number)
        return model.options.get("model_name", model.folder)

    def _reference(self, version) -> str:
        return f"azureml:{self.model_name}:{version}"

    def _own_version(self, model_id: str) -> str:
        name, version = _model_name_version(model_id)
        if name != self.model_name:
            raise ValueError(f"Registered model name {name!r} differs from this lifecycle's model {self.model_name!r}")
        return version

    # Leader ----------------------------------------------------------------------------------------------------
    def leader(self) -> dict | None:
        """The leading version of this environment, or None before the first winner."""
        leaders = [item for item in self.registry.list_versions(self.model_name)
                   if item.get("tags", {}).get(LEADING_TAG) == "true"]
        for item in leaders:
            assert_scope(item["tags"], self.scope)
        # Two leaders exist only after an interrupted hand-over: the newer one was the winner.
        return max(leaders, key=_order, default=None)

    def champion_evidence(self, leader: dict, directory: Path) -> dict:
        """The leader's own evaluation: the comparison.json of the job that trained it in this environment."""
        tags = leader.get("tags", {})
        if tags.get("origin_environment"):
            raise ValueError("The leading model was promoted from another environment; candidates are compared "
                             "where the leader was trained")
        job = tags.get("pipeline_job")
        if not job:
            raise ValueError("The leading model has no pipeline_job tag; its evaluation cannot be read")
        destination = Path(directory) / "champion-report"
        if not destination.exists():
            self.project.download_output(job, "report", destination)
        reports = list(destination.rglob("comparison.json"))
        if len(reports) != 1:
            raise ValueError("The leader's report output must contain exactly one comparison.json")
        return load_json(reports[0])

    def mark_leader(self, version) -> dict:
        versions = self.registry.list_versions(self.model_name)
        chosen = next((item for item in versions if str(item["version"]) == str(version)), None)
        if chosen is None:
            raise ValueError(f"{self._reference(version)} is not registered in this workspace")
        assert_scope(chosen.get("tags", {}), self.scope)
        leader = self.registry.set_tags(self.model_name, str(version), {**chosen["tags"], LEADING_TAG: "true"})
        for item in sorted(versions, key=_order):
            if str(item["version"]) != str(version) and item.get("tags", {}).get(LEADING_TAG) == "true":
                self.registry.set_tags(self.model_name, str(item["version"]), {**item["tags"], LEADING_TAG: "false"})
        return leader

    # Train, compare, register --------------------------------------------------------------------------------------
    def retrain(self, *, run_id: str, mode: str, data_date_utc: str, component_version: str, selection_policy: dict,
                data_version: str | None = None, timeout_seconds=7200, poll_seconds=30) -> dict:
        """Train a candidate and register it only when it beats the registry's leader (or there is none yet).

        A kept champion is a successful outcome without a new version. A blocked comparison raises."""
        from ml_model_factory.azureml import ModelSelectionRejected

        directory = self.rollout.output / identifier(run_id, "run_id")
        self.rollout.prepare(model_number=self.model_number, mode=mode, data_date_utc=data_date_utc, run_id=run_id,
                             data_version=data_version)
        self.rollout.register_definitions(run_id, component_version=component_version)
        leader = self.leader()
        evidence = self.champion_evidence(leader, directory) if leader is not None else None
        previous = self._reference(leader["version"]) if leader is not None else None
        outcome = {"schema": OUTCOME_SCHEMA, "run_id": run_id, "model_name": self.model_name, "scope": self.scope,
                   "previous_leader": previous}
        try:
            completion = self.rollout.execute_training(
                run_id, timeout_seconds=timeout_seconds, poll_seconds=poll_seconds, selection_policy=selection_policy,
                no_champion=leader is None, champion_evaluation=evidence)
        except ModelSelectionRejected as rejected:
            if leader is None or rejected.decision.get("decision") != "champion_kept":
                raise
            outcome.update(decision="champion_kept", promotion_allowed=False, model_id=previous, leader=previous,
                           reasons=list(rejected.decision.get("reasons", [])))
        else:
            winner = self._reference(self._own_version(completion["model_id"]))
            self.mark_leader(self._own_version(completion["model_id"]))
            outcome.update(decision="candidate_wins", promotion_allowed=True, model_id=winner, leader=winner,
                           job=completion.get("job"))
        write_json(directory / "mlops-outcome.json", outcome)
        return outcome

    # Promotion between environments --------------------------------------------------------------------------------
    def export_model(self, model_id: str, package: Path) -> dict:
        """Write the evaluated artifact of one registered version, its hashes and its origin into a new folder."""
        version = self._own_version(model_id)
        model = self.project._backend().get_model(self.model_name, version)
        tags = dict(model.get("tags", {}))
        assert_scope(tags, self.scope)
        if tags.get("quality_gate") != "passed" or not tags.get("pipeline_job"):
            raise ValueError("Only a model registered from a pipeline with a passed quality gate is promoted")
        package = Path(package)
        if package.exists() and any(package.iterdir()):
            raise ValueError("The promotion package folder must be new or empty")
        self.registry.download(self.model_name, version, package / "model")
        roots = [path.parent for path in (package / "model").rglob("MLmodel")]
        if len(roots) != 1:
            raise ValueError("The downloaded model must contain exactly one MLmodel file")
        manifest = {
            "schema": PACKAGE_SCHEMA, "model_name": self.model_name, "model_type": model.get("type") or "mlflow_model",
            "source": {"model_id": model.get("id") or self._reference(version), "version": str(version),
                       "scope": self.scope, "workspace": self.project.target.workspace_name, "tags": tags},
            "model_path": roots[0].relative_to(package).as_posix(), "files": _file_hashes(roots[0]),
        }
        manifest["package_sha256"] = _package_hash(manifest)
        write_json(package / PACKAGE_FILE, manifest)
        return manifest

    def import_model(self, package: Path) -> dict:
        """Register an exported package as this environment's new leading version; the same package registers once."""
        package = Path(package).resolve()
        manifest = load_json(package / PACKAGE_FILE)
        if manifest.get("schema") != PACKAGE_SCHEMA or manifest.get("model_name") != self.model_name:
            raise ValueError(f"Expected a {PACKAGE_SCHEMA} package of model {self.model_name}")
        if _package_hash(manifest) != manifest.get("package_sha256"):
            raise ValueError("The promotion manifest was changed after export")
        root = (package / manifest["model_path"]).resolve()
        if not root.is_relative_to(package) or _file_hashes(root) != manifest["files"]:
            raise ValueError("Model files differ from the exported package")
        source = manifest["source"]
        if any(source["scope"].get(key) != self.scope[key] for key in self.scope if key != "environment"):
            raise ValueError("The package comes from another factory or project")
        if source["scope"].get("environment") == self.scope["environment"]:
            raise ValueError("Promotion goes to another environment; this package was exported from this one")
        existing = next((item for item in self.registry.list_versions(self.model_name)
                         if item.get("tags", {}).get("promotion_package_sha256") == manifest["package_sha256"]), None)
        if existing is None:
            tags = {**source["tags"], **self.scope, LEADING_TAG: "false",
                    "origin_environment": source["scope"]["environment"], "origin_workspace": source["workspace"],
                    "origin_model_version": source["version"], "promotion_package_sha256": manifest["package_sha256"]}
            existing = self.project._backend().register_model({
                "name": self.model_name, "type": manifest["model_type"], "path": str(root), "tags": tags})
            if not existing.get("version"):
                raise RuntimeError("Model registration did not return a version")
        self.mark_leader(existing["version"])
        result = {"model_id": self._reference(existing["version"]), "origin": source["model_id"],
                  "origin_environment": source["scope"]["environment"], "scope": self.scope,
                  "package_sha256": manifest["package_sha256"]}
        write_json(self.rollout.output / "promotions" / f"{manifest['package_sha256'][:16]}.json", result)
        return result

    # Batch scoring of any registered version -----------------------------------------------------------------------
    def plan_batch_scoring(self, *, model_id: str, mode: str, inference_date_utc: str, inference_run_id: str) -> dict:
        """Render GOLD_INFERENCE for a pinned version of this environment (no training run needed here)."""
        version = self._own_version(model_id)
        directory = self.rollout.output / identifier(inference_run_id, "inference_run_id")
        project = ESMLProject(self.project.settings, backend=self.project.backend,
                              folder_catalog=self.project.folder_catalog, step_map=self.project.step_map)
        project.settings.model(self.model_number).options["inference_mode"] = mode
        # A promoted version keeps the artifact of the environment that trained it; the request names that origin.
        tags = next((item.get("tags", {}) for item in self.registry.list_versions(self.model_name)
                     if str(item.get("version")) == str(version)), {})
        origin = ({"environment": tags["origin_environment"], "model_version": str(tags["origin_model_version"])}
                  if tags.get("origin_environment") else None)
        plan = project.create_pipeline(
            PipelineType.GOLD_INFERENCE,
            PipelineRequest(inference_date_utc, inference_run_id, model_version=version, model_origin=origin),
            output=directory / "inference", model_number=self.model_number)
        result = {"pipeline": str(plan.yaml_path), "model_id": self._reference(version),
                  "input": plan.document["inputs"]["gold"]["path"],
                  "output": plan.document["outputs"]["inference"]["path"], "published": False,
                  **({"model_origin": origin} if origin else {})}
        write_json(directory / "inference-request.json", result)
        return result

    def sample_requests(self, scenario: dict, *, input_path: str, rows: int, work: Path, lake: ILakeFolder):
        """Unlabeled scoring requests from the held-out test split of the lake's reviewed source version.

        The same engines as the notebooks: prepare, then sample-requests (labels stay in their own file)."""
        import pandas as pd
        from ml_model_factory.config import validate_scenario
        from ml_model_factory.data import prepare
        from ml_model_factory.inference import sample_requests

        scenario = validate_scenario(scenario)
        if scenario["name"] != self.project.settings.model(self.model_number).use_case:
            raise ValueError("The scenario differs from this lifecycle's use case")
        work = Path(work)
        requests = work / "requests" / "requests.parquet"
        if not requests.is_file():
            source = lake.download_one(input_path, work / "source", suffix=".csv")
            if not (work / "prepared").exists():
                prepare(scenario, source, work / "prepared")
            sample_requests(scenario, work / "prepared", work / "requests", rows=rows, split="test")
        return pd.read_parquet(requests)

    def _lake_prefix(self, uri: str) -> str:
        expected = f"azureml://datastores/{self.project.settings.storage['datastore']}/paths/"
        if not isinstance(uri, str) or not uri.startswith(expected):
            raise ValueError("Scoring paths must use the selected lake datastore")
        return uri[len(expected):].strip("/")

    def score(self, frame, *, lake: ILakeFolder, model_id: str, mode: str, inference_date_utc: str,
              inference_run_id: str, lineage: dict | None = None, timeout_seconds=7200, poll_seconds=30) -> dict:
        """Score unlabeled rows with a pinned version: upload them once as gold input, run GOLD_INFERENCE once and
        require one usable prediction per request_id. A repeat returns the recorded result."""
        from azure_esml.base_layer.tables import write_table

        directory = self.rollout.output / identifier(inference_run_id, "inference_run_id")
        result_path = directory / "scoring-result.json"
        if result_path.exists():
            return load_json(result_path)
        if "request_id" not in frame or frame.empty or frame["request_id"].duplicated().any():
            raise ValueError("Gold inference rows need a unique request_id")
        request_path = directory / "inference-request.json"
        planned = (load_json(request_path) if request_path.exists() else self.plan_batch_scoring(
            model_id=model_id, mode=mode, inference_date_utc=inference_date_utc, inference_run_id=inference_run_id))
        if planned["model_id"] != self._reference(self._own_version(model_id)):
            raise ValueError("This scoring run was planned for another model version; choose a new inference_run_id")
        receipt = directory / "gold-input.json"
        if not receipt.exists():
            gold = directory / "gold-input"
            if gold.exists() and any(gold.iterdir()):
                raise ValueError("A previous gold input is incomplete; reconcile the lake path before retrying")
            metadata = write_table(frame, gold, format="parquet")
            write_json(gold / "lineage.json", {
                **(lineage or {}), "scope": self.scope,
                "use_case": self.project.settings.model(self.model_number).use_case, "medallion_stage": "gold",
                "purpose": "inference", "labels_included": False, "output": metadata})
            write_json(receipt, {"status": "upload_requested", "path": planned["input"], "rows": len(frame)})
            files = lake.upload_folder(gold, self._lake_prefix(planned["input"]))
            write_json(receipt, {"status": "uploaded", "path": planned["input"], "rows": len(frame), "files": files})
        elif load_json(receipt).get("status") != "uploaded":
            raise ValueError("An earlier gold upload has an uncertain outcome; reconcile the lake path first")
        rows = load_json(receipt)["rows"]
        finished = self.run_batch_scoring(inference_run_id, timeout_seconds=timeout_seconds, poll_seconds=poll_seconds)
        predictions, blob = lake.read_parquet(self._lake_prefix(planned["output"]))
        if len(predictions) != rows or "prediction" not in predictions or predictions["prediction"].isna().any():
            raise ValueError("Scoring did not produce one usable prediction per request")
        result = {**finished, "rows": rows, "predictions": blob}
        write_json(result_path, result)
        return result

    def run_batch_scoring(self, inference_run_id: str, *, timeout_seconds=7200, poll_seconds=30) -> dict:
        """Submit the planned scoring once as a pipeline job and wait for it; a repeat returns the receipt."""
        directory = self.rollout.output / identifier(inference_run_id, "inference_run_id")
        completion = directory / "inference-completion.json"
        if completion.exists():
            return load_json(completion)
        request = load_json(directory / "inference-request.json")
        submitted = directory / "inference-pipeline-job.json"
        if submitted.exists():
            job = load_json(submitted)
        else:
            intent = directory / "inference-pipeline-intent.json"
            if intent.exists():
                raise ValueError("An earlier scoring submission has an uncertain outcome; reconcile its job before retrying")
            write_json(intent, {"pipeline": request["pipeline"], "status": "submission_requested"})
            job = self.project.execute_pipeline(self.rollout._plan(directory / "inference"))
            write_json(submitted, job)
        finished = self.project.wait_for_completion(job["name"], timeout_seconds=timeout_seconds,
                                                    poll_seconds=poll_seconds)
        result = {"job": finished["name"], "status": finished["status"], "model_id": request["model_id"],
                  "input": request["input"], "output": request["output"]}
        write_json(completion, result)
        return result
