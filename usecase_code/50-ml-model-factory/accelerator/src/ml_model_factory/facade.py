"""One object per use-case template: the facade behind every generated notebook.

``UseCaseRunner`` hides the factory CLI arguments, folder conventions, ESML rollout wiring
and endpoint manifests behind one call per lifecycle step::

    from azure_esml import UseCaseRunner          # or: from ml_model_factory.facade import UseCaseRunner

    uc = UseCaseRunner.open("diabetes", "usecase-type/batch/classification/azureml-pipeline")
    uc.acquire(); uc.prepare()                    # Kaggle ingest or synthetic generation, then preparation
    uc.esml.prepare(); uc.esml.train(component_version="1")
    uc.sample_requests()

The facade only orchestrates the shared engines; it adds no training, scoring or deployment
logic. Cloud commands keep their explicit ``--execute`` and every guard of the generated
notebooks (one submission route, immutable model IDs, new component versions, receipts).
``dry_run=True`` records the factory commands instead of running them.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from .config import load_json, validate_runtime, validate_scenario, write_json
from .usecases import UseCase, catalog

DEFAULT_RUNTIME = "user-config/runtime.local.json"
DATABRICKS_WORKSPACE_SCENARIOS = "/Workspace/Shared/ml-model-factory/user-config/model/scenarios/"
SERVING_KINDS = ("batch", "online")


def find_root(start: Path | None = None) -> Path:
    """Return the 50-ml-model-factory root (template or consumer copy) containing ``start``."""
    start = Path(start or Path.cwd()).resolve()
    for candidate in (start, *start.parents):
        if ((candidate / "pyproject.toml").is_file()
                and (candidate / "accelerator" / "src" / "ml_model_factory" / "config.py").is_file()):
            return candidate
    raise RuntimeError("Open this notebook from within the 50-ml-model-factory checkout")


def find_leaf(leaf: str | UseCase) -> UseCase:
    """Resolve ``usecase-type/<pattern>/<task folder>/<technology>`` (or a catalog leaf)."""
    if isinstance(leaf, UseCase):
        return leaf
    key = Path(str(leaf).replace("\\", "/")).as_posix().strip("/")
    if not key.startswith("usecase-type/"):
        key = "usecase-type/" + key
    for item in catalog():
        if item.folder.as_posix() == key:
            if not item.supported:
                raise ValueError(f"{key} is not supported: {item.reason}")
            return item
    raise ValueError(f"Unknown use-case leaf {key!r}; list them with: python -m ml_model_factory usecases")


@dataclass(frozen=True)
class Paths:
    """Every local location one notebook reads or writes; nothing here is created eagerly."""

    root: Path
    scenario: Path
    runtime: Path
    work: Path
    raw: Path
    prepared: Path
    model: Path
    evaluation: Path
    rendered: Path
    inference: Path
    requests: Path
    lake_config: Path
    lake_root: Path

    @classmethod
    def build(cls, root: Path, scenario_name: str, leaf: UseCase, runtime: str | Path) -> "Paths":
        runtime = Path(runtime)
        work = root / "ml-environment" / "outputs" / scenario_name / leaf.run_key
        inference = work / leaf.pattern
        return cls(root=root, scenario=root / "user-config" / "model" / "scenarios" / f"{scenario_name}.json",
                   runtime=runtime if runtime.is_absolute() else root / runtime, work=work,
                   raw=root / "data" / "in" / scenario_name,
                   prepared=root / "data" / "out" / scenario_name / leaf.run_key / "prepared",
                   model=work / "model", evaluation=work / "evaluation", rendered=work / "azureml",
                   inference=inference, requests=inference / "requests",
                   lake_config=root / "user-config" / "lake.local.json", lake_root=root / "data" / "out" / "lake-data")


class UseCaseRunner:
    """Facade for one scenario on one use-case leaf (pattern x problem type x tech stack)."""

    def __init__(self, root: Path, scenario: str, leaf: str | UseCase, *, runtime: str | Path = DEFAULT_RUNTIME,
                 dry_run: bool = False, echo: bool = True):
        self.root = Path(root).resolve()
        self.leaf = find_leaf(leaf)
        self.paths = Paths.build(self.root, scenario, self.leaf, runtime)
        self.scenario = validate_scenario(load_json(self.paths.scenario))
        if self.scenario["name"] != scenario:
            raise ValueError(f"{self.paths.scenario.name} declares scenario {self.scenario['name']!r}")
        if self.scenario["task"] != self.leaf.task:
            raise ValueError(f"Scenario task {self.scenario['task']} does not match {self.leaf.folder.as_posix()}")
        self.effective_runtime = self.paths.runtime
        self.dry_run, self.echo = dry_run, echo
        self.commands: list[list[str]] = []
        self._esml = None
        self._model_name = None

    @classmethod
    def open(cls, scenario: str, leaf: str | UseCase, *, root: Path | None = None, **options) -> "UseCaseRunner":
        """Find the factory root from ``root`` or the current directory and bind ``scenario`` to ``leaf``."""
        return cls(find_root(root), scenario, leaf, **options)

    # ------------------------------------------------------------------ identity
    pattern = property(lambda self: self.leaf.pattern)
    mode = property(lambda self: self.leaf.mode)
    technology = property(lambda self: self.leaf.technology.key)
    name = property(lambda self: self.scenario["name"])
    @property
    def model_name(self) -> str:
        return self._model_name or self.scenario.get("model_name", self.scenario["name"])

    @model_name.setter
    def model_name(self, value: str) -> None:
        self._model_name = value

    synthetic = property(lambda self: bool(self.scenario.get("dataset", {}).get("synthetic")))
    input_file = property(lambda self: self.paths.raw / self.scenario["dataset"]["file"])

    def __repr__(self):
        return f"UseCaseRunner({self.name!r}, {self.leaf.folder.as_posix()!r}, mode={self.mode!r})"

    # ------------------------------------------------------------------ execution
    def environment(self) -> dict:
        env = os.environ.copy()
        source = str(self.root / "accelerator" / "src")
        env["PYTHONPATH"] = source + os.pathsep + env.get("PYTHONPATH", "")
        env.setdefault("MLFLOW_TRACKING_URI", (self.root / "ml-environment" / "mlruns").as_uri())
        return env

    def _run(self, command: list) -> list[str]:
        command = [str(value) for value in command]
        self.commands.append(command)
        if self.echo:
            print("$", " ".join(command[1:] if command[:1] == [sys.executable] else command))
        if not self.dry_run:
            subprocess.run(command, cwd=self.root, env=self.environment(), check=True)
        return command

    def factory(self, *arguments) -> list[str]:
        """Run ``python -m ml_model_factory <arguments>`` in the factory root (the shared CLI)."""
        return self._run([sys.executable, "-m", "ml_model_factory", *arguments])

    def show(self, path: Path) -> dict | None:
        """Pretty-print and return a JSON manifest/report if it exists."""
        path = Path(path)
        if not path.is_file():
            return None
        document = load_json(path)
        print(json.dumps(document, indent=2, default=str))
        return document

    def _runtime(self) -> dict:
        return validate_runtime(load_json(self.effective_runtime))

    # ------------------------------------------------------------------ data
    def ingest(self):
        return self.factory("ingest", "--scenario", self.paths.scenario, "--output", self.paths.raw)

    def synthesize(self):
        return self.factory("synthesize", "--scenario", self.paths.scenario, "--output", self.paths.raw)

    def acquire(self):
        """Synthetic scenarios regenerate their deterministic source; Kaggle scenarios ingest (gated)."""
        return self.synthesize() if self.synthetic else self.ingest()

    def prepare(self):
        return self.factory("prepare", "--scenario", self.paths.scenario, "--input", self.input_file,
                            "--output", self.paths.prepared)

    # ------------------------------------------------------------------ local training and serving
    def train(self):
        """Custom local training on the training split, then held-out evaluation and Responsible AI."""
        self.factory("train", "--scenario", self.paths.scenario, "--prepared", self.paths.prepared,
                     "--model-output", self.paths.model)
        return self.factory("evaluate", "--scenario", self.paths.scenario, "--prepared", self.paths.prepared,
                            "--model", self.paths.model, "--output", self.paths.evaluation)

    def sample_requests(self, rows: int = 10):
        return self.factory("sample-requests", "--scenario", self.paths.scenario, "--prepared", self.paths.prepared,
                            "--output", self.paths.requests, "--rows", rows)

    def score(self):
        return self.factory("score", "--scenario", self.paths.scenario, "--model", self.paths.model,
                            "--input", self.paths.requests / "requests.parquet",
                            "--output", self.paths.inference / "predictions")

    def online_test(self):
        return self.factory("online-test", "--scenario", self.paths.scenario, "--model", self.paths.model,
                            "--request", self.paths.requests / "online-request.json",
                            "--output", self.paths.inference / "online-response.json")

    def stream_local(self, max_batches: int = 3, max_events: int = 4):
        stream = self.paths.inference / "stream"
        return self.factory("stream-score", "--scenario", self.paths.scenario, "--model", self.paths.model,
                            "--mode", self.mode, "--source", "jsonl", "--events", self.paths.requests,
                            "--checkpoint", stream / "checkpoint.json", "--output", stream / "predictions",
                            "--max-batches", max_batches, "--max-events", max_events)

    def stream_eventhubs(self, max_batches: int = 1):
        """Consume ``runtime.streaming.eventhubs`` with the Azure CLI identity (no connection strings)."""
        runtime = validate_runtime(load_json(self.paths.runtime))
        hub, stream = runtime["streaming"]["eventhubs"], self.paths.inference / "stream"
        return self.factory("stream-score", "--scenario", self.paths.scenario, "--model", self.paths.model,
                            "--mode", self.mode, "--source", "eventhubs", "--namespace", hub["namespace"],
                            "--eventhub", hub["eventhub"], "--consumer-group", hub["consumer_group"],
                            "--credential", "azure_cli", "--tenant-id", runtime["tenant_id"],
                            "--checkpoint", stream / "eventhubs-checkpoint.json",
                            "--output", stream / "eventhubs-predictions", "--max-batches", max_batches)

    # ------------------------------------------------------------------ versioned lake
    def use_lake(self, *, for_azure: bool = False):
        """Plan the lake layout; with ``for_azure`` bind it into a per-run effective runtime copy."""
        command = self.factory("lake-plan", "--scenario", self.paths.scenario, "--config", self.paths.lake_config)
        if for_azure:
            runtime = validate_runtime(load_json(self.paths.runtime))
            runtime["lake"] = load_json(self.paths.lake_config)
            self.effective_runtime = self.paths.work / "runtime.local.json"
            write_json(self.effective_runtime, runtime)
        return command

    def lake_train(self):
        if self.mode != "custom":
            raise ValueError("Local lake training requires custom mode")
        return self.factory("lake-train", "--scenario", self.paths.scenario, "--config", self.paths.lake_config,
                            "--root", self.paths.lake_root, "--input", self.input_file)

    # ------------------------------------------------------------------ Azure ML jobs
    @property
    def job_path(self) -> Path:
        pipeline = self.paths.rendered / "pipeline.yml"
        return pipeline if pipeline.exists() else self.paths.rendered / "job.yml"

    def render(self):
        """Render portable Azure ML v2 YAML (files only; no Azure resources)."""
        self._runtime()
        return self.factory("render", "--scenario", self.paths.scenario, "--runtime", self.effective_runtime,
                            "--mode", self.mode, "--output", self.paths.rendered)

    def submit(self, route: str = "sdk", job: Path | None = None):
        """Submit the reviewed job once, through SDK v2 (``route="sdk"``) or CLI v2 (``route="cli"``)."""
        if route not in ("sdk", "cli"):
            raise ValueError("Choose one submission route: 'sdk' or 'cli'")
        job = Path(job or self.job_path)
        self._runtime()
        if not job.exists():
            raise RuntimeError("Render and review the job before submission")
        if route == "cli":
            return self._run([sys.executable, self.root / "accelerator" / "scripts" / "azureml_cli.py",
                              "--runtime", self.effective_runtime, "--job", job])
        if self.dry_run:
            self.commands.append(["sdk-submit", str(job)])
            return None
        from .azureml import submit
        return submit(job, self._runtime())

    def register(self, job_name: str):
        """Register the model of a completed, quality-gated factory pipeline (not production promotion)."""
        if not job_name:
            raise ValueError("Set PIPELINE_JOB_NAME to the completed, evaluated factory pipeline job")
        return self._run([sys.executable, self.root / "accelerator" / "scripts" / "azureml_sdk.py",
                          "--runtime", self.effective_runtime, "register", "--job-name", job_name,
                          "--model-name", self.model_name])

    # ------------------------------------------------------------------ Azure ML serving
    def bundle(self, kind: str) -> Path:
        if kind not in SERVING_KINDS:
            raise ValueError(f"kind must be one of {SERVING_KINDS}")
        return self.paths.inference / f"azureml-{kind}"

    def endpoint(self, kind: str) -> str | None:
        manifest = self.bundle(kind) / "manifest.json"
        return load_json(manifest).get("endpoint_name") if manifest.is_file() else None

    def serving_render(self, kind: str | None = None):
        kind = kind or self.pattern
        return self.factory("serving-render", "--scenario", self.paths.scenario, "--runtime", self.effective_runtime,
                            "--kind", kind, "--model-name", self.model_name, "--mode", self.mode,
                            "--output", self.bundle(kind))

    @staticmethod
    def _model(model_id: str) -> str:
        if not model_id:
            raise ValueError("Set MODEL_ID to the immutable registered model version")
        return model_id

    def serving_deploy(self, model_id: str, kind: str | None = None):
        """Deploy a registered model to the rendered endpoint; scoring-job bundles have nothing to deploy."""
        kind, model_id = kind or self.pattern, self._model(model_id)
        if kind == "batch" and not self.endpoint(kind):
            print("Scoring-job bundle: no persistent deployment; serving_invoke submits a resolved job")
            return None
        return self.factory("serving-deploy", "--runtime", self.effective_runtime, "--bundle", self.bundle(kind),
                            "--model-id", model_id, "--execute")

    def serving_invoke(self, *, kind: str | None = None, endpoint: str | None = None, model_id: str = "",
                       input_uri: str = "", history_uri: str = ""):
        kind = kind or self.pattern
        forecast = self.mode == "automl" and self.leaf.task == "forecasting"
        if kind == "online":
            endpoint = endpoint or self.endpoint(kind)
            history = ["--history", self.paths.requests / "history.parquet"] if forecast else []
            return self.factory("serving-invoke", "--runtime", self.effective_runtime, "--kind", "online",
                                "--endpoint", endpoint, "--request", self.paths.requests / "online-request.json",
                                "--bundle", self.bundle(kind), *history, "--execute")
        if not input_uri:
            raise ValueError("Upload unlabeled requests and set BATCH_INPUT_URI")
        endpoint = endpoint or self.endpoint(kind)
        if endpoint:
            return self.factory("serving-invoke", "--runtime", self.effective_runtime, "--kind", "batch",
                                "--endpoint", endpoint, "--input", input_uri, "--execute")
        history = ["--history", history_uri] if forecast else []
        return self.factory("serving-invoke", "--runtime", self.effective_runtime, "--kind", "batch",
                            "--bundle", self.bundle(kind), "--model-id", self._model(model_id),
                            "--input", input_uri, *history, "--execute")

    def serving_delete(self, *, kind: str | None = None, endpoint: str | None = None):
        kind = kind or self.pattern
        return self.factory("serving-delete", "--runtime", self.effective_runtime, "--kind", kind,
                            "--endpoint", endpoint or self.endpoint(kind), "--execute")

    # ------------------------------------------------------------------ Azure ML streaming
    @property
    def stream_bundle(self) -> Path:
        return self.paths.inference / "azureml-stream-job"

    def stream_job_render(self, model_id: str, interval_minutes: int = 15):
        return self.factory("stream-job", "render", "--scenario", self.paths.scenario,
                            "--runtime", self.effective_runtime, "--model-id", self._model(model_id),
                            "--mode", self.mode, "--output", self.stream_bundle,
                            "--interval-minutes", interval_minutes)

    def stream_job_submit(self):
        return self.factory("stream-job", "submit", "--runtime", self.effective_runtime,
                            "--job", self.stream_bundle / "job.yml", "--execute")

    def stream_schedule(self):
        return self.factory("stream-job", "schedule", "--runtime", self.effective_runtime,
                            "--schedule", self.stream_bundle / "schedule.yml", "--execute")

    # ------------------------------------------------------------------ Databricks
    @property
    def databricks_job_file(self) -> Path:
        return self.paths.inference / "databricks-job.json"

    def databricks_job_render(self, orchestration: str = "databricks", scenario_path: str | None = None):
        settings = self.root / "user-config" / "databricks"
        return self.factory("databricks-job", "render", "--scenario", self.paths.scenario, "--pattern", self.pattern,
                            "--template", settings / "job-template.json",
                            "--settings", settings / "inference-settings.local.json",
                            "--scenario-path", scenario_path or f"{DATABRICKS_WORKSPACE_SCENARIOS}{self.name}.json",
                            "--orchestration", orchestration, "--output", self.databricks_job_file)

    def databricks_job_create(self, host: str):
        return self.factory("databricks-job", "create", "--job", self.databricks_job_file, "--host", host,
                            "--auth", "azure-cli", "--execute")

    def databricks_job_run(self, job_id: str, host: str):
        """Run the job once; the receipt reuses the idempotency token and refuses a second unresolved run."""
        if not job_id:
            raise ValueError("Set DATABRICKS_JOB_ID to the created job")
        wait = "running" if self.pattern == "streaming" else "terminated"
        return self.factory("databricks-job", "run", "--job-id", job_id, "--host", host, "--auth", "azure-cli",
                            "--wait-for", wait, "--receipt", self.paths.inference / "databricks-run.json",
                            "--execute")

    def databricks_pipeline_render(self):
        return self.factory("databricks-pipeline", "render", "--scenario", self.paths.scenario,
                            "--runtime", self.effective_runtime, "--pattern", self.pattern,
                            "--databricks", self.root / "user-config" / "databricks" / "azureml-step.local.json",
                            "--output", self.paths.rendered)

    # ------------------------------------------------------------------ ESML pipeline factory
    @property
    def esml(self) -> "ESMLSteps":
        if self._esml is None:
            self._esml = ESMLSteps(self)
        return self._esml


def import_esml(root: Path):
    """Import ``azure_esml`` from the installed SDK or the purple/orange checkout next to the factory."""
    try:
        import azure_esml
        return azure_esml
    except ModuleNotFoundError:
        pass
    root = Path(root)
    for candidate in (root.parents[1] / "esml-v2", root.parents[1] / "azure-enterprise-scale-ml" / "esml-v2"):
        if (candidate / "azure_esml" / "__init__.py").is_file():
            sys.path.insert(0, str(candidate))
            import azure_esml
            return azure_esml
    raise RuntimeError("Install azure-esml-sdk or open this notebook inside the purple/orange checkout")


class ESMLSteps:
    """ESML v2 pipeline-factory steps for one scenario, bound to ``user-config/esml-rollout.local.json``.

    ``AzureMLRollout`` records every cloud write as a receipt and never resubmits after an
    uncertain outcome; preparation steps are offline.
    """

    def __init__(self, runner: UseCaseRunner, config: Path | None = None):
        self.runner = runner
        self.config_path = Path(config or runner.root / "user-config" / "esml-rollout.local.json")
        self.output = runner.paths.work / "esml"

    @property
    def config(self) -> dict:
        return load_json(self.config_path)

    def binding(self) -> dict:
        return self.config["scenarios"][self.runner.name]

    def run_id(self, run_id: str | None = None) -> str:
        return run_id or self.binding()["run_id"]

    def rollout(self, *, cloud: bool = False):
        import_esml(self.runner.root)
        from azure_esml import ESMLProject
        from azure_esml.domain_layer.rollout import AzureMLRollout, project_from_rollout_config
        project = project_from_rollout_config(self.config, self.runner.root / "user-config" / "model" / "scenarios",
                                              scenario=self.runner.name, mode=self.runner.mode,
                                              base_path=self.config_path.parent)
        if cloud:
            from azure_esml.base_layer import AzureMLSDKBackend
            project = ESMLProject(project.settings,
                                  backend=AzureMLSDKBackend.from_cli(project.target, subscription_bound=True))
        return AzureMLRollout(project, self.output)

    def prepare(self, run_id: str | None = None) -> dict:
        """Compile the IN-to-GOLD training request offline (no Azure calls)."""
        config, binding = self.config, self.binding()
        rollout = self.rollout()
        from azure_esml.domain_layer.rollout import scenario_number
        return rollout.prepare(model_number=scenario_number(config, self.runner.name), mode=self.runner.mode,
                               data_date_utc=config["data_date_utc"], run_id=self.run_id(run_id),
                               data_version=binding["data_version"])

    def train(self, component_version: str, run_id: str | None = None, *, selection_policy: Path | None = None,
              no_champion: bool = False) -> dict:
        """Register definitions once (pinned version), run training, gate and register the model."""
        if not component_version:
            raise ValueError("Set COMPONENT_VERSION to a new pinned pipeline component version")
        run_id, rollout = self.run_id(run_id), self.rollout(cloud=True)
        if not (self.output / run_id / "registered-definitions.json").exists():
            rollout.register_definitions(run_id, component_version=component_version)
        policy = load_json(selection_policy) if selection_policy else None
        return rollout.execute_training(run_id, selection_policy=policy, no_champion=no_champion)

    def model_id(self, run_id: str | None = None) -> str:
        """The registered ``azureml:<name>:<version>`` after completed training, else ``""``."""
        if not run_id and self.config_path.is_file():
            run_id = self.config.get("scenarios", {}).get(self.runner.name, {}).get("run_id")
        completion = self.output / run_id / "training-completion.json" if run_id else None
        if completion is None or not completion.is_file():
            return ""
        # ESML names the registered model itself; serving must use that name.
        self.runner.model_name = load_json(self.output / run_id / "request.json")["model_name"]
        return load_json(completion)["model_id"]

    def prepare_inference(self, inference_run_id: str, run_id: str | None = None) -> dict:
        if not inference_run_id:
            raise ValueError("Set INFERENCE_RUN_ID to a new inference run identifier")
        return self.rollout().prepare_inference(self.run_id(run_id), inference_date_utc=self.config["data_date_utc"],
                                                inference_run_id=inference_run_id)

    def deploy_and_invoke(self, component_version: str, run_id: str | None = None) -> dict:
        """Alternative A: publish a pipeline-component batch endpoint and invoke it once."""
        if not component_version:
            raise ValueError("Set COMPONENT_VERSION to a new pinned inference component version")
        return self.rollout(cloud=True).deploy_and_invoke(self.run_id(run_id), component_version=component_version)

    def submit_inference(self, run_id: str | None = None) -> dict:
        """Alternative B: submit the same inference plan as a pipeline job."""
        return self.rollout(cloud=True).submit_inference(self.run_id(run_id))


__all__ = ["UseCaseRunner", "ESMLSteps", "Paths", "find_root", "find_leaf", "import_esml"]
