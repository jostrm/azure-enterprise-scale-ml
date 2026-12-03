"""Command line entry points shared by notebooks, CI, and Azure ML jobs."""

import argparse
import importlib
import json
import sys
from pathlib import Path

from .config import load_json, validate_runtime, validate_scenario, write_json


# Feature modules register their own subcommands (open for extension, closed for edits).
# Each exposes add_commands(subparsers) and sets a handler(args) default; keep their
# top-level imports light because the parser imports every plugin.
PLUGINS = (
    "inference", "online", "endpoints", "streaming", "stream_jobs", "databricks_jobs",
    "vision_automl", "usecases", "synthetic",
)


def _add_plugin_commands(commands) -> None:
    for name in PLUGINS:
        importlib.import_module(f"{__package__}.{name}").add_commands(commands)


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(description="Kaggle-backed Azure Machine Learning model factory (v2)")
    commands = root.add_subparsers(dest="command", required=True)
    validate = commands.add_parser("validate", help="Validate scenario and optional resolved runtime")
    validate.add_argument("--scenario", required=True, type=Path)
    validate.add_argument("--runtime", type=Path)
    ingest = commands.add_parser("ingest", help="Download the selected Kaggle dataset without accepting terms")
    ingest.add_argument("--scenario", required=True, type=Path)
    ingest.add_argument("--output", required=True, type=Path)
    prepare = commands.add_parser("prepare")
    prepare.add_argument("--scenario", required=True, type=Path)
    prepare.add_argument("--input", required=True, type=Path)
    prepare.add_argument("--output", required=True, type=Path)
    train = commands.add_parser("train")
    train.add_argument("--scenario", required=True, type=Path)
    train.add_argument("--prepared", required=True, type=Path)
    train.add_argument("--model-output", required=True, type=Path)
    train.add_argument("--model-tags", type=Path, help="Validated identity metadata for this custom training execution")
    evaluate = commands.add_parser("evaluate")
    evaluate.add_argument("--scenario", required=True, type=Path)
    evaluate.add_argument("--prepared", required=True, type=Path)
    evaluate.add_argument("--model", required=True, type=Path)
    evaluate.add_argument("--output", required=True, type=Path)
    render = commands.add_parser("render", help="Render SDK-loadable Azure ML v2 YAML")
    render.add_argument("--scenario", required=True, type=Path)
    render.add_argument("--runtime", required=True, type=Path)
    render.add_argument("--output", required=True, type=Path)
    render.add_argument("--source", type=Path, help="Template checkout root (auto-detected inside a checkout)")
    render.add_argument("--mode", choices=("automl", "custom"), default="automl")
    submit = commands.add_parser("submit", help="Submit an explicit Azure ML v2 job; incurs compute charges")
    submit.add_argument("--runtime", required=True, type=Path)
    submit.add_argument("--job", required=True, type=Path)
    notebooks = commands.add_parser("notebooks")
    notebooks.add_argument("--scenario", required=True, type=Path)
    notebooks.add_argument("--output", required=True, type=Path)
    notebooks.add_argument("--mode", choices=("automl", "custom"), default="custom")
    notebooks.add_argument("--runtime", default="user-config/runtime.local.json")
    discover = commands.add_parser("discover", help="Read-only factory resource discovery; creates no Azure resources")
    discover.add_argument("--project", required=True, type=Path)
    discover.add_argument("--output", required=True, type=Path)
    instantiate = commands.add_parser("instantiate", help="Copy templates without overwriting consumer edits")
    instantiate.add_argument("--source", type=Path, help="Template checkout root (auto-detected inside a checkout)")
    instantiate.add_argument("--destination", required=True, type=Path)
    lake_plan = commands.add_parser("lake-plan", help="Resolve a versioned lake layout without creating folders or Azure resources")
    lake_plan.add_argument("--scenario", required=True, type=Path)
    lake_plan.add_argument("--config", required=True, type=Path)
    lake_plan.add_argument("--output", type=Path)
    lake_train = commands.add_parser("lake-train", help="Publish immutable source/snapshot/training artifacts in a local lake")
    lake_train.add_argument("--scenario", required=True, type=Path)
    lake_train.add_argument("--config", required=True, type=Path)
    lake_train.add_argument("--root", required=True, type=Path)
    lake_train.add_argument("--input", required=True, type=Path)
    lake_infer = commands.add_parser("lake-infer", help="Score unlabeled requests into model-versioned lake outputs")
    lake_infer.add_argument("--scenario", required=True, type=Path)
    lake_infer.add_argument("--config", required=True, type=Path)
    lake_infer.add_argument("--root", required=True, type=Path)
    lake_infer.add_argument("--input", required=True, type=Path)
    lake_infer.add_argument("--model", required=True, type=Path)
    lake_publish = commands.add_parser("lake-publish", help="Preview or explicitly publish committed artifacts to an existing Blob container")
    lake_publish.add_argument("--scenario", required=True, type=Path)
    lake_publish.add_argument("--config", required=True, type=Path)
    lake_publish.add_argument("--root", required=True, type=Path)
    lake_publish.add_argument("--area", required=True, choices=("dataset_root", "training_snapshot", "training_run", "inference_root"))
    lake_publish.add_argument("--execute", action="store_true")
    lake_publish.add_argument("--tenant-id")
    feedback = commands.add_parser("lake-feedback", help="Store observed labels separately without retraining")
    feedback.add_argument("--scenario", required=True, type=Path)
    feedback.add_argument("--config", required=True, type=Path)
    feedback.add_argument("--root", required=True, type=Path)
    feedback.add_argument("--input", required=True, type=Path)
    tags = commands.add_parser("tags", help="Preview the shared model tags without registering or changing models")
    tags.add_argument("--scenario", required=True, type=Path)
    tags.add_argument("--context", required=True, type=Path, help="Runtime JSON or standalone lake configuration")
    tags.add_argument("--mode", choices=("custom", "automl"), default="custom")
    tags.add_argument("--engine", choices=("local", "azureml", "databricks"), default="azureml")
    tags.add_argument("--output", type=Path)
    monitoring = commands.add_parser("monitor", help="Compare observed reference/current data and optional labeled performance")
    for field in ("scenario", "context", "config", "reference", "current", "output"):
        monitoring.add_argument("--" + field, type=Path, required=True)
    monitoring.add_argument("--reference-outcomes", type=Path)
    monitoring.add_argument("--predictions", type=Path)
    monitoring.add_argument("--labels", type=Path)
    monitoring.add_argument("--evaluation-metrics", type=Path, help="Optional numeric metrics.json from model evaluation")
    publish_monitor = commands.add_parser("monitor-publish", help="Preview or explicitly publish a scoped model monitoring report")
    publish_monitor.add_argument("--report", type=Path, required=True)
    publish_monitor.add_argument("--runtime", type=Path)
    publish_monitor.add_argument("--execute", action="store_true")
    selection = commands.add_parser("compare-models", help="Select a winner using explicit JSON rules; never deploys")
    for field in ("policy", "candidate", "output"):
        selection.add_argument("--" + field, type=Path, required=True)
    champion = selection.add_mutually_exclusive_group(required=True)
    champion.add_argument("--champion", type=Path, help="Champion comparison.json from the same held-out benchmark")
    champion.add_argument("--no-champion", action="store_true", help="Explicit first-model comparison")
    storage = commands.add_parser("storage-target", help="Preview common/project storage selection without Azure calls")
    storage.add_argument("--config", type=Path, required=True)
    _add_plugin_commands(commands)
    return root


def execute(args):
    scenario = validate_scenario(load_json(args.scenario)) if getattr(args, "scenario", None) is not None else None
    handler = getattr(args, "handler", None)
    if handler is not None:
        return handler(args)
    if args.command == "storage-target":
        from .storage_selection import resolve_storage_selection, selected_profile
        value = resolve_storage_selection(load_json(args.config))
        target = selected_profile(value)
        return {"selection": "legacy-explicit" if target is None else (
            "common" if value["use_common_datalake_storage"] else "project"),
            "storage": target or value.get("storage", value.get("lake", {}).get("storage", {})),
            "input_data": value.get("input_data"), "preview_only": True, "data_moved": False}
    if args.command == "validate":
        if args.runtime:
            validate_runtime(load_json(args.runtime))
        return {"valid": True, "scenario": scenario["name"],
                "dataset_status": scenario["dataset"].get("status", "configured")}
    if args.command == "ingest":
        from .data import ingest
        return {"input": str(ingest(scenario, args.output))}
    if args.command == "prepare":
        if scenario["task"].startswith("image_"):
            from .vision import prepare_vision
            return prepare_vision(scenario, args.input, args.output)
        from .data import prepare
        return prepare(scenario, args.input, args.output)
    if args.command == "train":
        metadata = None
        if args.model_tags:
            from .tags import validate_tags
            metadata = validate_tags(load_json(args.model_tags))
            if (metadata.get("use_case") != scenario["name"] or metadata.get("task_type") != scenario["task"]
                    or metadata.get("training_mode") != "custom"):
                raise ValueError("Custom training metadata must match the selected scenario and task")
        if scenario["task"].startswith("image_"):
            from .vision import train_vision
            result = train_vision(scenario, args.prepared, args.model_output)
        else:
            from .training import train
            train(scenario, args.prepared, args.model_output)
            result = {"model": str(args.model_output)}
        if metadata is not None:
            from .tags import stamp_model
            stamp_model(args.model_output, metadata)
        return result
    if args.command == "evaluate":
        if scenario["task"].startswith("image_"):
            from .vision import evaluate_vision
            return evaluate_vision(scenario, args.prepared, args.model, args.output)
        from .evaluation import evaluate
        return evaluate(scenario, args.prepared, args.model, args.output)
    if args.command == "render":
        from .azureml import render
        return render(scenario, validate_runtime(load_json(args.runtime)), args.output, args.source, args.mode)
    if args.command == "submit":
        from .azureml import submit
        return {"job": submit(args.job, validate_runtime(load_json(args.runtime)))}
    if args.command == "notebooks":
        from .notebooks import render_notebooks
        return render_notebooks(scenario, args.output, args.mode, args.runtime)
    if args.command == "discover":
        from .project import discover
        runtime = discover(args.project)
        write_json(args.output, runtime)
        return runtime
    if args.command == "instantiate":
        from .templates import instantiate
        return instantiate(args.source, args.destination)
    if args.command == "lake-plan":
        from .lake import LakeLayout, lake_manifest
        result = lake_manifest(LakeLayout.from_config(load_json(args.config), scenario), scenario)
        if args.output:
            write_json(args.output, result)
        return result
    if args.command == "lake-train":
        from .lake_flow import train_in_lake
        return train_in_lake(scenario, load_json(args.config), args.input, args.root)
    if args.command == "lake-infer":
        from .lake_flow import infer_in_lake
        return infer_in_lake(scenario, load_json(args.config), args.input, args.model, args.root)
    if args.command == "lake-publish":
        from .lake import LakeLayout
        from .lake_storage import publication_plan, publish
        from .storage_selection import output_runtime
        config = output_runtime(load_json(args.config))
        layout = LakeLayout.from_config(config.get("lake", config), scenario)
        if not args.execute:
            return publication_plan(layout, args.root, args.area)
        if not args.tenant_id:
            raise ValueError("--tenant-id is required for explicit Azure CLI authentication")
        from uuid import UUID
        from azure.identity import AzureCliCredential
        credential = AzureCliCredential(tenant_id=str(UUID(args.tenant_id)))
        return publish(layout, args.root, args.area, credential)
    if args.command == "lake-feedback":
        from .lake_flow import feedback_in_lake
        return feedback_in_lake(scenario, load_json(args.config), args.input, args.root)
    if args.command == "tags":
        from .tags import build_tags
        result = build_tags(scenario, load_json(args.context), args.mode, args.engine, require_scope=True)
        if args.output:
            write_json(args.output, result)
        return result
    if args.command == "monitor":
        from .data import read_frame, sha256
        from .monitoring import monitor
        from .monitoring_export import add_evaluation_metrics, summary_tags
        report = monitor(
            scenario, load_json(args.context), read_frame(args.reference), read_frame(args.current),
            load_json(args.config),
            reference_outcomes=read_frame(args.reference_outcomes) if args.reference_outcomes else None,
            predictions=read_frame(args.predictions) if args.predictions else None,
            labels=read_frame(args.labels) if args.labels else None,
        )
        report["input_hashes"] = {field: sha256(getattr(args, field)) for field in (
            "reference", "current", "reference_outcomes", "predictions", "labels", "evaluation_metrics",
        ) if getattr(args, field)}
        if args.evaluation_metrics:
            add_evaluation_metrics(report, load_json(args.evaluation_metrics))
        if args.output.exists() and any(args.output.iterdir()):
            raise ValueError("Monitoring output must be a new empty directory; preserve earlier windows")
        write_json(args.output / "report.json", report)
        write_json(args.output / "tags.json", summary_tags(report))
        return {"report": str(args.output / "report.json"), "summary": report["summary"]}
    if args.command == "monitor-publish":
        from .monitoring_export import publish_model_report, summary_tags
        if not args.execute:
            return {"preview_only": True, "model": load_json(args.report)["subject"],
                    "tags": summary_tags(load_json(args.report))}
        if not args.runtime:
            raise ValueError("--runtime is required for explicit monitoring publication")
        return publish_model_report(args.report, validate_runtime(load_json(args.runtime)))
    if args.command == "compare-models":
        from .selection import compare
        result = compare(load_json(args.policy), load_json(args.candidate),
                         load_json(args.champion) if args.champion else None)
        write_json(args.output, result)
        return result
    raise ValueError(f"Unhandled command: {args.command}")


def main(argv=None) -> int:
    args = parser().parse_args(argv)
    try:
        result = execute(args)
    except (ValueError, FileNotFoundError, ModuleNotFoundError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    if result is not None:
        print(json.dumps(result, indent=2, default=str, allow_nan=False))
        if args.command == "compare-models" and result["decision"] == "blocked":
            return 2
    return 0
