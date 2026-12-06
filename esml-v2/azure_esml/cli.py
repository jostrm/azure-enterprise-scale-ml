"""The same lake mapping and pipeline document for SDK v2 and CLI v2."""

import argparse
import json
from pathlib import Path
import sys

from ml_model_factory.config import load_json, write_json
from ml_model_factory.tags import assert_scope

from .domain_layer.contracts import PipelineRequest, PipelineType
from .domain_layer.project import ESMLProject


def parser():
    root = argparse.ArgumentParser(description=__doc__)
    commands = root.add_subparsers(dest="command", required=True)
    render = commands.add_parser("render", help="Generate a lake-connected pipeline without Azure writes")
    render.add_argument("--settings", required=True, type=Path)
    render.add_argument("--type", required=True, choices=[kind.value for kind in PipelineType])
    render.add_argument("--date", required=True, help="Explicit UTC data date, also supports historical partitions")
    render.add_argument("--run-id", required=True)
    render.add_argument("--data-version")
    render.add_argument("--snapshot-id")
    render.add_argument("--model-version")
    render.add_argument("--model-number", type=int)
    render.add_argument("--no-reuse", action="store_true")
    render.add_argument("--output", required=True, type=Path)
    for name in ("submit", "status", "connect-datastore"):
        command = commands.add_parser(name)
        command.add_argument("--settings", required=True, type=Path)
        command.add_argument("--backend", choices=("sdk", "cli"), default="sdk")
        command.add_argument("--credential", choices=("azure_cli", "managed_identity"), default="azure_cli")
        command.add_argument("--managed-identity-client-id")
        if name == "submit":
            command.add_argument("--pipeline", required=True, type=Path)
        if name == "status":
            command.add_argument("--job", required=True)
        if name == "connect-datastore":
            command.add_argument("--execute", action="store_true")
    compare = commands.add_parser("compare-models")
    compare.add_argument("--policy", type=Path, required=True)
    compare.add_argument("--candidate", type=Path, required=True)
    champion = compare.add_mutually_exclusive_group(required=True)
    champion.add_argument("--champion", type=Path)
    champion.add_argument("--no-champion", action="store_true")
    compare.add_argument("--output", type=Path, required=True)
    seed = commands.add_parser("lake-seed", help="Stage verified Kaggle master, shared silver, project IN and gold locally")
    for name in ("settings", "source-root", "scenario-root", "root"):
        seed.add_argument("--" + name, type=Path, required=True)
    seed.add_argument("--version", required=True)
    publish = commands.add_parser("lake-publish", help="Preview or explicitly publish the exact reviewed lake plan")
    publish.add_argument("--root", type=Path, required=True)
    publish.add_argument("--plan", type=Path, required=True)
    publish.add_argument("--tenant-id")
    publish.add_argument("--subscription-id", help="Bind CLI authentication to a verified subscription in the selected tenant")
    publish.add_argument("--execute", action="store_true")
    for name in ("shareback-silver", "resolve-silver"):
        command = commands.add_parser(name, help="Publish or resolve an exact producer/variation silver product in a local/mounted catalog")
        for field in ("settings", "request", "root", "output"):
            command.add_argument("--" + field, type=Path, required=True)
    # MLOps lifecycle of one reviewed scenario binding (domain_layer.mlops.ModelLifecycle); each call is one CI job.
    helps = {"mlops-setup": "Prepare this environment's workspace once: lake datastore binding and pinned Azure ML environment",
             "mlops-train": "Train, compare with the registry's leading version, register and tag a winner",
             "mlops-leader": "Show this environment's leading version",
             "mlops-export": "Write a registered version as a promotion package (artifact, hashes, origin)",
             "mlops-import": "Register a promotion package as this environment's new leading version",
             "mlops-score": "Plan GOLD_INFERENCE for a pinned version, then run it once as a pipeline job"}
    for name, text in helps.items():
        command = commands.add_parser(name, help=text)
        command.add_argument("--config", required=True, type=Path, help="Reviewed esml.azureml-rollout-config/v1 of this environment")
        command.add_argument("--scenarios", required=True, type=Path, help="Folder of scenario JSON files")
        command.add_argument("--scenario", required=True)
        command.add_argument("--output", required=True, type=Path, help="Receipts folder of this environment")
        command.add_argument("--credential", choices=("azure_cli", "managed_identity"), default="azure_cli")
        command.add_argument("--managed-identity-client-id")
        if name in ("mlops-train", "mlops-score"):
            command.add_argument("--mode", choices=("custom", "automl"), help="Default: the binding's mode")
            command.add_argument("--timeout-seconds", type=int, default=7200)
            command.add_argument("--poll-seconds", type=int, default=30)
        if name == "mlops-train":
            command.add_argument("--run-id", required=True)
            command.add_argument("--component-version", required=True)
            command.add_argument("--selection-policy", required=True, type=Path)
            command.add_argument("--data-date-utc", help="Default: the configuration's data_date_utc")
            command.add_argument("--data-version", help="Default: the binding's data_version")
        if name == "mlops-setup":
            command.add_argument("--environment-file", required=True, type=Path, help="Azure ML environment YAML")
        if name in ("mlops-export", "mlops-import"):
            command.add_argument("--package", required=True, type=Path)
        if name == "mlops-export":
            command.add_argument("--model-id", required=True)
        if name == "mlops-score":
            command.add_argument("--inference-run-id", required=True)
            command.add_argument("--model-id", help="With --inference-date: plan the scoring of this version first")
            command.add_argument("--inference-date")
            command.add_argument("--plan-only", action="store_true", help="Render and print the lake paths; submit nothing")
            rows = command.add_mutually_exclusive_group()
            rows.add_argument("--input", type=Path, help="Unlabeled rows with request_id (.csv or .parquet): upload "
                              "them once as gold input, score them and check one prediction per request")
            rows.add_argument("--sample-rows", type=int, help="Score this many held-out test rows sampled from the "
                              "binding's lake source version (prepare + sample-requests), instead of --input")
    return root


def _lake(life):
    """The selected lake container of the lifecycle's project, signed in like the workspace backend."""
    from azure.identity import AzureCliCredential
    from .base_layer.lake_folder import BlobLakeFolder
    storage = life.project.settings.storage
    if not storage.get("account_name") or not storage.get("container"):
        raise ValueError("The rollout configuration's selected storage target needs account_name and container")
    credential = AzureCliCredential(subscription=life.project.target.subscription_id, process_timeout=60)
    return BlobLakeFolder(f"https://{storage['account_name']}.blob.core.windows.net", storage["container"],
                          root_prefix=storage.get("prefix", "mlops/v1"), credential=credential)


def _rows(path: Path):
    import pandas as pd
    if path.suffix.lower() == ".csv":
        return pd.read_csv(path)
    if path.suffix.lower() == ".parquet":
        return pd.read_parquet(path)
    raise ValueError("--input must be a .csv or .parquet file")


def _lifecycle(args):
    """Composition root of the mlops-* commands: rollout configuration -> project -> backend -> ModelLifecycle."""
    from .base_layer.azure_ml import AzureMLModelRegistry, AzureMLSDKBackend
    from .domain_layer.mlops import ModelLifecycle
    from .domain_layer.rollout import AzureMLRollout, project_from_rollout_config, scenario_number
    config = load_json(args.config)
    project = project_from_rollout_config(config, args.scenarios, scenario=args.scenario,
                                          mode=getattr(args, "mode", None))
    if args.credential == "managed_identity":
        backend = AzureMLSDKBackend.from_managed_identity(project.target, client_id=args.managed_identity_client_id)
    else:
        if args.managed_identity_client_id:
            raise ValueError("--managed-identity-client-id requires --credential managed_identity")
        backend = AzureMLSDKBackend.from_cli(project.target, subscription_bound=True)
    project = ESMLProject(project.settings, backend=backend)
    life = ModelLifecycle(AzureMLRollout(project, args.output), AzureMLModelRegistry.for_backend(backend),
                          model_number=scenario_number(config, args.scenario))
    return life, config


def _mlops(args):
    from ml_model_factory.azureml import ModelSelectionRejected
    life, config = _lifecycle(args)
    binding = config["scenarios"][args.scenario]
    mode = getattr(args, "mode", None) or binding["mode"]
    if args.command == "mlops-setup":
        pinned = str(config["runtime"]["environment"])
        if not pinned.startswith("azureml:") or pinned.count(":") != 2:
            raise ValueError("runtime.environment must be a pinned workspace environment, azureml:<name>:<version>")
        environment = life.project.backend.ensure_environment(args.environment_file, pinned.rsplit(":", 1)[1])
        if environment["reference"] != pinned:
            raise ValueError(f"{args.environment_file} defines {environment['reference']}, but the rollout "
                             f"configuration pins {pinned}")
        return {"datastore": life.project.connect_datastore(), "environment": environment,
                "compute": config["runtime"]["compute"], "workspace": life.project.target.workspace_name}
    if args.command == "mlops-leader":
        leader = life.leader()
        return {"model_id": f"azureml:{life.model_name}:{leader['version']}" if leader else None,
                "tags": leader["tags"] if leader else {}}
    if args.command == "mlops-export":
        return life.export_model(args.model_id, args.package)
    if args.command == "mlops-import":
        return life.import_model(args.package)
    if args.command == "mlops-score":
        if bool(args.model_id) != bool(args.inference_date):
            raise ValueError("Planning a scoring run needs both --model-id and --inference-date")
        if args.input or args.sample_rows is not None:
            if not args.model_id or args.plan_only:
                raise ValueError("--input and --sample-rows score rows now: they need --model-id and --inference-date, "
                                 "without --plan-only")
            lake = _lake(life)
            frame = _rows(args.input) if args.input else life.sample_requests(
                load_json(args.scenarios / f"{args.scenario}.json"), input_path=binding["input_path"],
                rows=args.sample_rows, work=args.output / args.inference_run_id / "requests-work", lake=lake)
            return life.score(frame, lake=lake, model_id=args.model_id, mode=mode,
                              inference_date_utc=args.inference_date, inference_run_id=args.inference_run_id,
                              timeout_seconds=args.timeout_seconds, poll_seconds=args.poll_seconds)
        planned = None
        if args.model_id:
            planned = life.plan_batch_scoring(model_id=args.model_id, mode=mode, inference_date_utc=args.inference_date,
                                              inference_run_id=args.inference_run_id)
        if args.plan_only:
            if planned is None:
                raise ValueError("--plan-only needs --model-id and --inference-date")
            return planned
        return life.run_batch_scoring(args.inference_run_id, timeout_seconds=args.timeout_seconds,
                                      poll_seconds=args.poll_seconds)
    try:
        return life.retrain(
            run_id=args.run_id, mode=mode, data_date_utc=args.data_date_utc or config["data_date_utc"],
            data_version=args.data_version or binding.get("data_version"), component_version=args.component_version,
            selection_policy=load_json(args.selection_policy), timeout_seconds=args.timeout_seconds,
            poll_seconds=args.poll_seconds)
    except ModelSelectionRejected as rejected:
        # A kept champion is an outcome the facade returns; only a blocked comparison reaches here.
        raise ValueError(str(rejected)) from rejected


def _project(args):
    from .base_layer.azure_ml import AzureMLCLIBackend, AzureMLSDKBackend
    project = ESMLProject.from_json(args.settings)
    if args.backend == "cli":
        if args.credential != "azure_cli" or args.managed_identity_client_id:
            raise ValueError("CLI backend uses the explicitly signed-in Azure CLI identity; use SDK for managed identity")
        backend = AzureMLCLIBackend(project.target)
    elif args.credential == "managed_identity":
        backend = AzureMLSDKBackend.from_managed_identity(project.target, client_id=args.managed_identity_client_id)
    else:
        if args.managed_identity_client_id:
            raise ValueError("--managed-identity-client-id requires --credential managed_identity")
        backend = AzureMLSDKBackend.from_cli(project.target)
    return ESMLProject(project.settings, backend=backend)


def execute(args):
    if args.command.startswith("mlops-"):
        return _mlops(args)
    if args.command in ("shareback-silver", "resolve-silver"):
        from .domain_layer.shareback import SilverShareback
        from .domain_layer.shared_lake import SharedLake
        settings = load_json(args.settings)
        catalog = SilverShareback(args.root, SharedLake(settings["aifactory"], settings["environment"],
                                                        settings.get("prefix", "mlops/v1")))
        request = load_json(args.request)
        allowed = ({"dataset", "producer_project", "variation", "version", "source_key", "table_relative",
                    "owner", "allowed_projects", "mode"} if args.command == "shareback-silver"
                   else {"dataset", "producer_project", "variation", "version", "consumer_project"})
        if set(request) - allowed:
            raise ValueError("Unsupported silver request fields")
        required = ({"dataset", "producer_project", "variation", "version", "source_key", "owner", "allowed_projects"}
                    if args.command == "shareback-silver" else allowed)
        if required - set(request):
            raise ValueError("Missing silver request fields: " + ", ".join(sorted(required - set(request))))
        result = catalog.publish(**request) if args.command == "shareback-silver" else catalog.resolve(**request)
        write_json(args.output, result)
        return result
    if args.command == "lake-seed":
        from .domain_layer.lake_seed import stage_kaggle_examples
        result = stage_kaggle_examples(load_json(args.settings), source_root=args.source_root,
                                      scenario_root=args.scenario_root, root=args.root, version=args.version)
        return {key: result[key] for key in ("state", "version", "samples", "azure_written")} | {
            "files": result["plan"]["files"], "bytes": result["plan"]["bytes"],
            "plan": str(args.root / "publication-plan.json"), "target": result["plan"]["target"],
        }
    if args.command == "lake-publish":
        from .domain_layer.lake_publication import publish
        plan = load_json(args.plan)
        if not args.execute:
            return plan
        if not args.tenant_id:
            raise ValueError("Explicit --tenant-id is required for lake publication")
        from uuid import UUID
        from azure.identity import AzureCliCredential
        tenant = str(UUID(args.tenant_id))
        if args.subscription_id:
            from ml_model_factory.project import azure_cli
            subscription = str(UUID(args.subscription_id))
            account = azure_cli("account", "show", "--subscription", subscription)
            if (str(account.get("id", "")).lower() != subscription
                    or str(account.get("tenantId", "")).lower() != tenant):
                raise ValueError("Selected subscription does not belong to the requested tenant")
            # Azure CLI rejects --tenant together with --subscription when acquiring a token.
            credential = AzureCliCredential(subscription=subscription, process_timeout=60)
        else:
            credential = AzureCliCredential(tenant_id=tenant, process_timeout=60)
        return publish(args.root, plan, credential=credential)
    if args.command == "render":
        project = ESMLProject.from_json(args.settings)
        request = PipelineRequest(args.date, args.run_id, args.data_version, args.snapshot_id,
                                  args.model_version, not args.no_reuse)
        plan = project.create_pipeline(PipelineType(args.type), request, output=args.output, model_number=args.model_number)
        return {"pipeline": str(plan.yaml_path), "experiment_name": plan.document["experiment_name"],
                "steps": len(plan.document["jobs"]), "cloud_submitted": False}
    if args.command == "compare-models":
        from ml_model_factory.selection import compare
        decision = compare(load_json(args.policy), load_json(args.candidate),
                           load_json(args.champion) if args.champion else None)
        write_json(args.output, decision)
        return decision
    if args.command == "connect-datastore" and not args.execute:
        project = ESMLProject.from_json(args.settings)
        return {"preview": True, "workspace": project.target.workspace_name,
                "storage": project.settings.storage, "credentials": "identity only",
                "changes": "Create missing AML datastore binding only; no storage/RBAC/network provisioning"}
    project = _project(args)
    if args.command == "connect-datastore":
        return project.connect_datastore()
    if args.command == "submit":
        import yaml
        document = yaml.safe_load(args.pipeline.read_text(encoding="utf-8"))
        return project.submit_document(document, args.pipeline.resolve().parent)
    if args.command == "status":
        job = project.backend.get_job(args.job)
        assert_scope(job.get("tags", {}), project.settings.scope)
        return job
    raise ValueError(f"Unknown command {args.command}")


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        result = execute(args)
    except ImportError as exc:
        # A missing module is a broken installation, not a user error: show where the import came from.
        import traceback
        traceback.print_exc()
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    except (ValueError, OSError, RuntimeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, allow_nan=False))
    return 2 if result.get("decision") == "blocked" else 0
