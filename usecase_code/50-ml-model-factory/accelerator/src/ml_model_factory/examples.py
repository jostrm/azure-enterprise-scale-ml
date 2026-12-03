"""Generate one thin notebook per use-case leaf and scenario from composable sections.

Notebooks only orchestrate shared engines (factory CLI, ESML pipeline factory,
Databricks jobs) through the ``UseCaseRunner`` facade (``ml_model_factory.facade``, also
``azure_esml.UseCaseRunner``): one call per step, no copy of training, scoring or deployment
logic. Every cloud action sits behind a switch that defaults to ``False``.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from .usecases import (PATTERN_SUMMARY, TASK_FOLDER_BY_TASK, UseCase, catalog, find, scenarios_by_task,
                       selected_scenarios)


GENERATED_START = "<!-- usecase-catalog:start -->"
GENERATED_END = "<!-- usecase-catalog:end -->"


def _cell(kind: str, source: str) -> dict:
    cell = {"cell_type": kind, "metadata": {}, "source": source.strip() + "\n"}
    if kind == "code":
        cell.update(execution_count=None, outputs=[])
    return cell


@dataclass
class Section:
    cells: list = field(default_factory=list)
    switches: tuple = ()
    settings: tuple = ()


def _bullets(values) -> str:
    return "\n".join(f"- {value}" for value in values)


def _source_line(dataset: dict) -> str:
    synthetic = dataset.get("synthetic")
    if synthetic:
        from .synthetic import GENERATORS

        unit = "images" if GENERATORS[synthetic["generator"]]["kind"] == "image_folder" else "rows"
        return (f"Synthetic source: generator `{synthetic['generator']}`, seed {synthetic['seed']}, "
                f"{synthetic['rows']} {unit}; no download, third-party data or license review.")
    return f"Kaggle-only source: `{dataset.get('slug') or 'NOT SELECTED'}`."


def _header(leaf: UseCase, scenario: dict) -> Section:
    dataset = scenario["dataset"]
    return Section([_cell("markdown", f"""# {scenario['name']}: {scenario['task']} ({leaf.pattern}, {leaf.technology.short})

**Use case:** `{leaf.folder.as_posix()}` — {PATTERN_SUMMARY[leaf.pattern]} with the {leaf.technology.title}.

**Training:** {leaf.training}

**Serving:** {leaf.serving}

**Status:** {leaf.status}

{_source_line(dataset)}
Dataset status: **{dataset.get("status", "configured")}**.
{dataset.get("notes", "")}

**Prerequisites**

{_bullets(leaf.prerequisites)}

**Limitations**

{_bullets(leaf.limitations)}

This notebook is an executable template, not evidence of a completed Kaggle or Azure run.
Install the factory's declared extras into this kernel separately. No packages,
credentials, cloud resources, or competition terms are installed/accepted by this notebook.
All execution switches default to false. Run **either** SDK v2 **or** CLI v2 submission, not both.

Every step is one call on `uc`, a `UseCaseRunner` facade (also importable as
`azure_esml.UseCaseRunner`) that knows this scenario, leaf, folders and factory commands.
`uc.commands` lists what ran; `UseCaseRunner(..., dry_run=True)` previews commands without running them.
""")])


def _setup(leaf: UseCase, scenario: dict, runtime_path: str, switches: list, settings: list) -> dict:
    lines = "\n".join(f"{name} = False" for name in switches)
    extra = "\n".join(f"{name} = {value}" for name, value in settings)
    return _cell("code", f"""
import json
import sys
from pathlib import Path

ROOT = next((p for p in [Path.cwd(), *Path.cwd().parents]
             if (p / "accelerator" / "src" / "ml_model_factory" / "facade.py").is_file()), None)
if ROOT is None:
    raise RuntimeError("Open this notebook from within the 50-ml-model-factory checkout")
sys.path.insert(0, str(ROOT / "accelerator" / "src"))
from ml_model_factory.facade import UseCaseRunner  # same class as azure_esml.UseCaseRunner

uc = UseCaseRunner(ROOT, {json.dumps(scenario["name"])}, {json.dumps(leaf.folder.as_posix())},
                   runtime={json.dumps(str(runtime_path))})
scenario, PATTERN, MODE, WORK = uc.scenario, uc.pattern, uc.mode, uc.paths.work
MODEL_ID = ""  # immutable azureml:<name>:<version> after quality-gated registration
{lines}
{extra}
""")


def _data(scenario: dict | None = None) -> Section:
    if scenario is not None and scenario.get("dataset", {}).get("synthetic"):
        return Section([
            _cell("markdown", """## Synthetic data and reproducible preparation

`RUN_SYNTHESIZE` regenerates this scenario's deterministic synthetic file or image folder and its
provenance (generator, seed, rows and SHA-256) under `data/in`. Nothing is downloaded and no third-party
data or license review is involved. Existing different outputs are never silently replaced.
"""),
            _cell("code", """
if RUN_SYNTHESIZE:
    uc.synthesize()
if RUN_PREPARE:
    uc.prepare()
prepared = uc.show(uc.paths.prepared / "manifest.json")
"""),
        ], switches=("RUN_SYNTHESIZE", "RUN_PREPARE"))
    return Section([
        _cell("markdown", """## Kaggle ingestion and reproducible preparation

Review the source license and any competition rules first. Required-selection and
license-review gates block ingestion. Do not clear them without documented approval.
The download manifest records file hashes and pinned dataset version. Existing nonempty
outputs are never silently replaced. Titanic preparation additionally writes `titanic.parquet`.
Forecasting uses chronological holdouts, not random rows.
"""),
        _cell("code", """
if RUN_INGEST:
    uc.ingest()
if RUN_PREPARE:
    uc.prepare()
prepared = uc.show(uc.paths.prepared / "manifest.json")
"""),
    ], switches=("RUN_INGEST", "RUN_PREPARE"))


def _local_training() -> Section:
    return Section([
        _cell("markdown", """## Custom training, held-out evaluation, and Responsible AI

The custom route fits only the training split and exports an MLflow pyfunc model.
Tabular classification/regression provide held-out errors, cohorts and permutation
importance; forecasting preserves time order. Vision produces task-specific metrics
and image/class diagnostics, not an unsupported Azure tabular RAI dashboard.
Small CPU vision limits demonstrate optimization, not production model quality.
"""),
        _cell("code", """
if RUN_LOCAL_TRAIN:
    uc.train()  # train on the training split, then held-out evaluation
responsible_ai = uc.show(uc.paths.evaluation / "responsible-ai.json")
"""),
    ], switches=("RUN_LOCAL_TRAIN",))


def _vision_note(leaf: UseCase) -> Section:
    return Section([_cell("markdown", """## Image portability and AutoML boundaries

Custom manifests reference copied split-local images and remain valid after relocation.
For AutoML, set `vision.image_base_uri` to an **immutable remote prepared-directory root**,
prepare again, and upload the entire prepared tree there without changing the layout.
Remote URLs must use identity-based access, not embedded SAS/credentials. This notebook
does not silently upload image data or replace URIs with job-local mount paths.

With `runtime.lake` (with a datastore) and a pinned `automl_vision_environment`, AutoML image
rendering binds the prepared images to the lake and produces a quality-gated pipeline (prepare,
AutoML, evaluate) whose evaluator uses the documented AutoML image scoring schema. Without both,
only a standalone AutoML training job is rendered, which cannot be registered.
""")])


def _lake() -> Section:
    return Section([
        _cell("markdown", """## Versioned project/use-case lake (optional)

Set the project/environment, dataset version, snapshot ID and unique run ID in
`user-config/lake.local.json`. `lake-plan` is read-only. `lake-train` publishes source, gold snapshots,
models and evaluations locally with completion manifests; it does not upload data.
Keep unlabeled inference requests and observed feedback separate. Use `lake-infer` with
an immutable model version and unique request IDs, and `lake-feedback` for reviewed labels.
Streaming checkpoints are independent of execution run IDs and model versions.

Azure preparation uses a per-run working area and records the snapshot reference;
it does not claim that binding an output URI alone publishes an immutable snapshot.
"""),
        _cell("code", """
if USE_LAKE:
    uc.use_lake(for_azure=RENDER_AZURE)  # Azure rendering then uses a per-run runtime with the lake bound
if RUN_LAKE_TRAIN:
    if not USE_LAKE:
        raise ValueError("Local lake training requires USE_LAKE")
    uc.lake_train()
"""),
    ], switches=("USE_LAKE", "RUN_LAKE_TRAIN"))


def _render() -> Section:
    return Section([
        _cell("markdown", """## Render portable Azure ML v2 jobs (offline)

`user-config/runtime.local.json` must name existing subscription, workspace and compute resources and a
resolvable input data path. Resource discovery is read-only. Rendering creates files,
not Azure resources. Submission incurs compute charges. Image AutoML additionally
requires a GPU-compatible compute target and the prepared remote image layout above.
"""),
        _cell("code", """
if RENDER_AZURE:
    uc.render()
print("Job to review:", uc.job_path)
"""),
    ], switches=("RENDER_AZURE",))


def _submit() -> Section:
    return Section([
        _cell("markdown", "## Azure ML SDK v2 submission — alternative A"),
        _cell("code", """
if SUBMIT_SDK and SUBMIT_CLI:
    raise ValueError("Choose one submission route to avoid duplicate charged jobs")
if SUBMIT_SDK:
    # Shared SDK v2 submission binds the configured tenant and rejects unresolved inputs.
    print(uc.submit("sdk"))
"""),
        _cell("markdown", "## Azure ML CLI v2 submission — alternative B"),
        _cell("code", """
if SUBMIT_CLI and not SUBMIT_SDK:
    uc.submit("cli")
"""),
    ], switches=("SUBMIT_SDK", "SUBMIT_CLI"))


def _register() -> Section:
    return Section([
        _cell("markdown", """## Quality-gated model registration

Only a completed factory pipeline whose `evaluate` step wrote a passing `quality-gate.json`
can register its named model output. Standalone training jobs are not a quality gate.
Set `PIPELINE_JOB_NAME` to the completed job, then copy the printed immutable model ID
into `MODEL_ID`. Registration is not production promotion.
"""),
        _cell("code", """
if REGISTER_MODEL:
    uc.register(PIPELINE_JOB_NAME)
print("MODEL_ID:", MODEL_ID or "not set")
"""),
    ], switches=("REGISTER_MODEL",), settings=(("PIPELINE_JOB_NAME", '""'),))


def _requests(leaf: UseCase) -> Section:
    use = {
        "batch": "`requests.parquet` is the unlabeled batch input",
        "online": "`online-request.json` is the endpoint payload",
        "streaming": "`events.jsonl` holds event-shaped requests (`event_id`, `event_time`, features)",
    }[leaf.pattern]
    return Section([
        _cell("markdown", f"""## Unlabeled requests from the held-out split

`sample-requests` writes demonstration requests without labels; {use}.
`labels.parquet` keeps held-out truth separately for monitoring demos, and forecasting
also writes `history.parquet` for AutoML scoring. Never send labels to a model.
"""),
        _cell("code", """
if SAMPLE_REQUESTS:
    uc.sample_requests(rows=10)
requests = uc.show(uc.paths.requests / "manifest.json")
"""),
    ], switches=("SAMPLE_REQUESTS",))


def _local_serving(leaf: UseCase) -> Section:
    if leaf.pattern == "batch":
        return Section([
            _cell("markdown", """## Local batch scoring

Scores the unlabeled requests with the locally trained model and writes
`predictions.parquet` plus `runinfo.json` lineage (input/model hashes and model tags).
"""),
            _cell("code", """
if RUN_LOCAL_SCORE:
    uc.score()
runinfo = uc.show(uc.paths.inference / "predictions" / "runinfo.json")
"""),
        ], switches=("RUN_LOCAL_SCORE",))
    if leaf.pattern == "online":
        return Section([
            _cell("markdown", """## Local online contract test

Runs the same request parser and scoring service as the Azure ML scoring entry point
in-process (no Docker, no network) and checks one prediction per request row.
"""),
            _cell("code", """
if RUN_ONLINE_TEST:
    uc.online_test()
response = uc.show(uc.paths.inference / "online-response.json")
"""),
        ], switches=("RUN_ONLINE_TEST",))
    return Section([
        _cell("markdown", """## Local stream simulation and Event Hubs consumer

`stream-score` reads JSONL events in deterministic micro-batches, quarantines invalid,
duplicate or late events, scores the rest and commits a checkpoint only after the batch
output is written. Rerunning resumes from the checkpoint without duplicating output.
The Event Hubs consumer uses `runtime.streaming.eventhubs` and your Azure CLI identity
(Event Hubs Data Receiver role); connection strings and SAS tokens are not accepted.
"""),
        _cell("code", """
if RUN_LOCAL_STREAM:
    uc.stream_local(max_batches=3, max_events=4)
if RUN_EVENT_HUBS_CONSUMER:
    uc.stream_eventhubs(max_batches=1)
"""),
    ], switches=("RUN_LOCAL_STREAM", "RUN_EVENT_HUBS_CONSUMER"))


def _azure_serving(leaf: UseCase) -> Section:
    automl_forecast = leaf.mode == "automl" and leaf.task == "forecasting"
    if leaf.pattern == "online":
        return Section([
            _cell("markdown", """## Azure ML managed online endpoint

`serving-render` chooses no-code MLflow deployment where Azure supports it and a custom
scoring entry point (the same service as the local contract test) otherwise. Deployment
checks the registered model's quality-gate, pipeline, scenario, mode and scope tags and
moves traffic last. `serving-invoke` adapts the factory request to the bundle's documented
contract (AutoML image column, AutoML forecast history). Endpoints bill while deployed:
delete them when finished.
"""),
            _cell("code", """
if RENDER_ONLINE:
    uc.serving_render("online")
if DEPLOY_ONLINE:
    uc.serving_deploy(MODEL_ID)  # checks quality-gate/scope tags; moves traffic last
if INVOKE_ONLINE:
    uc.serving_invoke(endpoint=ONLINE_ENDPOINT)  # None: endpoint from the rendered manifest
if DELETE_ONLINE:
    uc.serving_delete(endpoint=ONLINE_ENDPOINT)
"""),
        ], switches=("RENDER_ONLINE", "DEPLOY_ONLINE", "INVOKE_ONLINE", "DELETE_ONLINE"),
            settings=(("ONLINE_ENDPOINT", "None"),))
    if leaf.pattern == "batch":
        history = ", history_uri=BATCH_HISTORY_URI" if automl_forecast else ""
        settings = (("BATCH_ENDPOINT", "None"), ("BATCH_INPUT_URI", '""  # credential-free URI of uploaded requests'))
        if automl_forecast:
            settings += (("BATCH_HISTORY_URI", '""  # credential-free URI of uploaded history.parquet'),)
        return Section([
            _cell("markdown", """## Azure ML batch serving

`serving-render --kind batch` renders a no-code MLflow batch endpoint for tabular
classification/regression and a factory scoring pipeline job otherwise (forecasting,
images, AutoML forecast with history). Upload the unlabeled requests to the selected
storage first and set `BATCH_INPUT_URI` to that credential-free URI (a folder input must
contain `data.parquet`). Scoring-job bundles have no persistent deployment: each
invocation resolves the registered model and inputs into a new job file and submits it.
"""),
            _cell("code", f"""
if RENDER_BATCH:
    uc.serving_render("batch")
if DEPLOY_BATCH:
    uc.serving_deploy(MODEL_ID)  # scoring-job bundles have no persistent deployment
if INVOKE_BATCH:
    uc.serving_invoke(endpoint=BATCH_ENDPOINT, model_id=MODEL_ID, input_uri=BATCH_INPUT_URI{history})
"""),
        ], switches=("RENDER_BATCH", "DEPLOY_BATCH", "INVOKE_BATCH"), settings=settings)
    return Section([
        _cell("markdown", """## Azure ML scheduled micro-batch streaming

`stream-job render` writes a pipeline job whose step runs `stream-score` against Event Hubs
with the job's managed identity, resuming from a stable lake checkpoint, plus a recurrence
schedule. Latency is the schedule interval. Submit one bounded run first, then create
the schedule; recurring jobs incur compute charges until the schedule is disabled.
"""),
        _cell("code", """
if RENDER_STREAM_JOB:
    uc.stream_job_render(MODEL_ID, interval_minutes=15)
if SUBMIT_STREAM_JOB:
    uc.stream_job_submit()  # one bounded run first
if CREATE_STREAM_SCHEDULE:
    uc.stream_schedule()
"""),
    ], switches=("RENDER_STREAM_JOB", "SUBMIT_STREAM_JOB", "CREATE_STREAM_SCHEDULE"))


def _esml_training(leaf: UseCase) -> Section:
    kind = "IN_2_GOLD_TRAINING_AUTOML" if leaf.mode == "automl" else "IN_2_GOLD_TRAINING_MANUAL"
    return Section([
        _cell("markdown", f"""## ESML pipeline factory: `{kind}`

The reusable ESML v2 pipeline factory compiles this scenario's reviewed source binding from
`user-config/esml-rollout.local.json` (schema `esml.azureml-rollout-config/v1`, see the
example file) into a medallion IN-to-BRONZE-to-SILVER-to-GOLD pipeline with a leakage-aware
split, `{kind}` and held-out evaluation. `AzureMLRollout` records every cloud write as a
receipt; it never resubmits after an uncertain outcome. Preparation is offline.
"""),
        _cell("code", """
if PREPARE_ESML:
    print(json.dumps(uc.esml.prepare(RUN_ID), indent=2))  # offline
if RUN_ESML_TRAINING:
    print(json.dumps(uc.esml.train(COMPONENT_VERSION, RUN_ID, selection_policy=SELECTION_POLICY,
                                   no_champion=NO_CHAMPION), indent=2))
MODEL_ID = MODEL_ID or uc.esml.model_id(RUN_ID)
print("MODEL_ID:", MODEL_ID or "not set")
"""),
    ], switches=("PREPARE_ESML", "RUN_ESML_TRAINING"),
        settings=(("RUN_ID", "None  # defaults to the reviewed binding's run_id; use a new id per attempt"),
                  ("COMPONENT_VERSION", '""  # new pinned pipeline component version, e.g. "1"'),
                  ("SELECTION_POLICY", 'None  # e.g. ROOT / "user-config" / "model" / "model-selection.json"'),
                  ("NO_CHAMPION", "False")))


def _esml_batch() -> Section:
    return Section([
        _cell("markdown", """## ESML batch inference (`GOLD_INFERENCE`)

`prepare_inference` renders an inference plan bound to the registered model version and a
new inference run ID; DataOps must place unlabeled gold features with `request_id` at the
printed input path. Publish and invoke a pipeline-component batch endpoint (alternative A)
or submit the same plan as a pipeline job (alternative B). Receipts prevent repeats.
"""),
        _cell("code", """
if PUBLISH_AND_INVOKE_ESML and SUBMIT_ESML_INFERENCE:
    raise ValueError("Choose one inference route to avoid duplicate charged jobs")
if PREPARE_ESML_INFERENCE:
    print(json.dumps(uc.esml.prepare_inference(INFERENCE_RUN_ID, RUN_ID), indent=2))
if PUBLISH_AND_INVOKE_ESML:
    print(json.dumps(uc.esml.deploy_and_invoke(COMPONENT_VERSION, RUN_ID), indent=2))
if SUBMIT_ESML_INFERENCE:
    print(json.dumps(uc.esml.submit_inference(RUN_ID), indent=2, default=str))
"""),
    ], switches=("PREPARE_ESML_INFERENCE", "PUBLISH_AND_INVOKE_ESML", "SUBMIT_ESML_INFERENCE"),
        settings=(("INFERENCE_RUN_ID", '""'),))


def _databricks_job(leaf: UseCase, orchestration: str = "databricks") -> Section:
    task = {"batch": "batch-score", "online": "register-serve", "streaming": "stream-score"}[leaf.pattern]
    if orchestration == "databricks":
        intro = f"""## Databricks job: `train-evaluate` then `{task}`

`databricks-job render` combines the customer job template (existing cluster, wheel and
notebook locations) with `inference-settings` for this pattern and the shared accelerator
notebooks; the model URI flows between tasks as a task value. Rendering reports unresolved
placeholders; creating or running the job refuses them. Authentication uses your Azure CLI
sign-in (or managed identity in automation), never personal access tokens."""
        if leaf.pattern == "streaming":
            intro += "\nThe stream task keeps running after `RUN_DATABRICKS_JOB` returns; cancel the run to stop it."
        run = """
if RUN_DATABRICKS_JOB:
    # The receipt reuses the idempotency token on retry and refuses a second run while one is unresolved.
    uc.databricks_job_run(DATABRICKS_JOB_ID, DATABRICKS_HOST)"""
        switches = ("RENDER_DATABRICKS_JOB", "CREATE_DATABRICKS_JOB", "RUN_DATABRICKS_JOB")
    else:
        intro = f"""## Databricks job for Azure ML orchestration

The Azure ML steps run single tasks of an existing Databricks job (`only` task runs), so the
job is rendered with `--orchestration azureml`: `{task}` reads the model URI from a job
parameter that the second Azure ML step supplies. Create it once, then record its job ID in
`user-config/databricks/azureml-step.local.json`."""
        run = ""
        switches = ("RENDER_DATABRICKS_JOB", "CREATE_DATABRICKS_JOB")
    return Section([
        _cell("markdown", intro),
        _cell("code", f"""
if RENDER_DATABRICKS_JOB:
    uc.databricks_job_render("{orchestration}", scenario_path=DATABRICKS_SCENARIO_PATH)
if CREATE_DATABRICKS_JOB:
    uc.databricks_job_create(DATABRICKS_HOST){run}
"""),
    ], switches=switches,
        settings=(("DATABRICKS_HOST", '""  # https://adb-<workspace-id>.<n>.azuredatabricks.net'),
                  ("DATABRICKS_SCENARIO_PATH", json.dumps("/Workspace/Shared/ml-model-factory/user-config/model/scenarios/")
                   + ' + scenario["name"] + ".json"'),
                  ("DATABRICKS_JOB_ID", '""')) if orchestration == "databricks" else
        (("DATABRICKS_HOST", '""  # https://adb-<workspace-id>.<n>.azuredatabricks.net'),
         ("DATABRICKS_SCENARIO_PATH", json.dumps("/Workspace/Shared/ml-model-factory/user-config/model/scenarios/")
          + ' + scenario["name"] + ".json"')))


def _databricks_pipeline(leaf: UseCase) -> Section:
    task = {"batch": "batch-score", "online": "register-serve", "streaming": "stream-score"}[leaf.pattern]
    return Section([
        _cell("markdown", f"""## Azure ML pipeline with Databricks steps

`databricks-pipeline render` writes an Azure ML v2 pipeline whose first command step runs only the
existing Databricks job's `train-evaluate` task and whose second step, bound to the first step's
output, runs only `{task}` with the returned model URI. Steps authenticate with the compute's
managed identity and have explicit timeouts. Configure the job ID, task keys and workspace in
`user-config/databricks/azureml-step.local.json` (see the example file).
"""),
        _cell("code", """
if RENDER_DATABRICKS_PIPELINE:
    uc.databricks_pipeline_render()  # writes the pipeline that SUBMIT_SDK/SUBMIT_CLI submit
"""),
    ], switches=("RENDER_DATABRICKS_PIPELINE",))


def _closing(leaf: UseCase) -> Section:
    cleanup = {
        "batch": "Batch compute scales back to zero; storage of inputs and predictions remains.",
        "online": "Delete online endpoints (or Databricks serving endpoints) when the test is over.",
        "streaming": "Stop schedules/streaming queries before deleting checkpoints; checkpoints define replay.",
    }[leaf.pattern]
    return Section([_cell("markdown", f"""## Monitoring and clean-up

Join predictions with observed labels by `request_id` only after outcomes are known, then use
`python -m ml_model_factory monitor` with explicit reference/current windows (see the
model-factory guide). Predictions are never labels. {cleanup}
""")])


def sections(leaf: UseCase, scenario: dict | None = None) -> list[Section]:
    engine, vision = leaf.technology.engine, leaf.family == "vision"
    result = []
    if engine == "local":
        result += [_data(scenario), _local_training()] + ([_vision_note(leaf)] if vision else [])
        result += [_requests(leaf), _local_serving(leaf), _lake(), _render(), _submit(), _register(),
                   _azure_serving(leaf)]
    elif engine == "azureml" or (engine == "pipeline" and not leaf.esml):
        result += [_data(scenario)] + ([_vision_note(leaf)] if vision else [])
        result += [_lake(), _render(), _submit(), _register(), _requests(leaf), _azure_serving(leaf)]
    elif engine == "pipeline":
        result += [_data(scenario), _esml_training(leaf), _requests(leaf)]
        result += [_esml_batch()] if leaf.pattern == "batch" else [_azure_serving(leaf)]
    elif engine == "databricks":
        result += [_data(scenario), _requests(leaf), _databricks_job(leaf)]
    else:
        result += [_databricks_job(leaf, "azureml"), _databricks_pipeline(leaf), _submit()]
    return result + [_closing(leaf)]


def render_example(leaf: UseCase, scenario: dict, output_dir: Path,
                   runtime_path: str = "user-config/runtime.local.json") -> Path:
    from .config import validate_scenario, write_json

    validate_scenario(scenario)
    if not leaf.supported:
        raise ValueError(f"{leaf.folder.as_posix()} is not supported: {leaf.reason}")
    if scenario["task"] != leaf.task:
        raise ValueError("Scenario task does not match the use-case task folder")
    parts = sections(leaf, scenario)
    switches = list(dict.fromkeys(name for part in parts for name in part.switches))
    settings = list(dict.fromkeys(item for part in parts for item in part.settings))
    cells = _header(leaf, scenario).cells + [_setup(leaf, scenario, runtime_path, switches, settings)]
    for part in parts:
        cells += part.cells
    notebook = {
        "nbformat": 4, "nbformat_minor": 5,
        "metadata": {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
                     "language_info": {"name": "python"}},
        "cells": [cell | {"id": f"factory-{index:02d}"} for index, cell in enumerate(cells)],
    }
    output = Path(output_dir) / leaf.notebook_name(scenario["name"])
    write_json(output, notebook)
    return output


def batch_notebook_leaf(task: str, mode: str) -> UseCase:
    technology = "notebook" if mode == "custom" else "azure-automl/notebook"
    return find("batch", TASK_FOLDER_BY_TASK[task], technology)


def readme_block(leaf: UseCase, scenarios: list[dict]) -> str:
    lines = [GENERATED_START, "", "## Implementation", ""]
    if leaf.supported:
        examples = ", ".join(f"[{name}]({name})" for name in (leaf.notebook_name(item["name"]) for item in scenarios))
        lines += [f"**Examples:** {examples or 'no configured scenario for this task'}", "",
                  f"**Training:** {leaf.training}", "", f"**Serving:** {leaf.serving}", "",
                  "**Prerequisites**", "", _bullets(leaf.prerequisites), "", "**Limitations**", "",
                  _bullets(leaf.limitations), ""]
    else:
        lines += [f"**Not supported:** {leaf.reason}", ""]
    lines += ["Generated from the use-case catalog (`python -m ml_model_factory usecases`); edit the catalog, "
              "not this block.", "", GENERATED_END]
    return "\n".join(lines)


def _replace_status(text: str, status: str) -> str:
    lines = text.splitlines()
    for index, line in enumerate(lines):
        if line.startswith("**Status:**"):
            lines[index] = f"**Status:** {status}"
            return "\n".join(lines) + ("\n" if text.endswith("\n") else "")
    raise ValueError("README is missing its **Status:** introduction line")


def render_readme(text: str, leaf: UseCase, scenarios: list[dict]) -> str:
    text = _replace_status(text, leaf.status)
    block = readme_block(leaf, scenarios)
    if GENERATED_START in text:
        before, rest = text.split(GENERATED_START, 1)
        after = rest.split(GENERATED_END, 1)[1]
        return before + block + after
    lines = text.splitlines()
    anchor = next((index for index, line in enumerate(lines) if line.startswith("[Scenario configuration]")), None)
    if anchor is None:
        raise ValueError("README is missing its navigation line")
    return "\n".join(lines[:anchor + 1] + ["", block] + lines[anchor + 1:]) + "\n"


def _parent_status(prefix: tuple[str, ...]) -> str:
    leaves = [leaf for leaf in catalog() if (leaf.pattern, *leaf.task_folder.split("/"),
                                               *leaf.technology.key.split("/"))[:len(prefix)] == prefix]
    supported = sum(leaf.supported for leaf in leaves)
    text = (f"Executable notebook templates exist for {supported} of {len(leaves)} leaf combinations below; "
            "each leaf README lists its route, prerequisites and limitations.")
    if supported != len(leaves):
        text += " Unsupported leaves explain why and name the supported alternative."
    return text


def _keep_line_endings(path: Path, content: bytes) -> bytes:
    """Match an existing file's CRLF convention so regenerating on any OS changes no unchanged file."""
    if path.is_file() and b"\r\n" in path.read_bytes():
        return content.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    return content


def render_all(source: Path | None = None, *, write: bool = False) -> dict:
    """Regenerate (write=True) or verify every generated notebook and README status block."""
    from .config import load_json
    from .layout import source_root

    root = source_root(source)
    scenarios = scenarios_by_task(root / "user-config" / "model" / "scenarios")
    expected: dict[Path, bytes] = {}
    import tempfile

    with tempfile.TemporaryDirectory(prefix="usecase-examples-") as temporary:
        staging = Path(temporary)
        for leaf in catalog():
            folder = root / Path(*leaf.folder.parts)
            readme = folder / "readme.md"
            selected = selected_scenarios(leaf, scenarios[leaf.task])
            expected[readme] = _keep_line_endings(
                readme, render_readme(readme.read_text(encoding="utf-8"), leaf, selected).encode("utf-8"))
            if not leaf.supported:
                continue
            for scenario in selected:
                rendered = render_example(leaf, scenario, staging / leaf.folder.as_posix())
                expected[folder / rendered.name] = _keep_line_endings(folder / rendered.name, rendered.read_bytes())
    parents = set()
    for leaf in catalog():
        parts = leaf.folder.parts[1:]
        for depth in range(1, len(parts)):
            parents.add(parts[:depth])
    for prefix in sorted(parents):
        readme = root / "usecase-type" / Path(*prefix) / "readme.md"
        if readme.is_file():
            expected[readme] = _keep_line_endings(
                readme, _replace_status(readme.read_text(encoding="utf-8"), _parent_status(prefix)).encode("utf-8"))
    stale = sorted(str(path.relative_to(root).as_posix()) for path, content in expected.items()
                   if not path.is_file() or path.read_bytes() != content)
    unexpected = []
    for leaf in catalog():
        folder = root / Path(*leaf.folder.parts)
        for notebook in folder.glob("*.ipynb"):
            if notebook not in expected:
                unexpected.append(notebook.relative_to(root).as_posix())
    if write:
        for path in stale:
            target = root / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(expected[target])
    return {"checked": len(expected), "stale": [] if write else stale, "written": stale if write else [],
            "unexpected_notebooks": sorted(unexpected),
            "notebooks": sum(1 for path in expected if path.suffix == ".ipynb")}
