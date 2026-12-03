"""Optional source, output, artifact and workload bindings preserve legacy defaults."""

from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
import yaml

from ml_model_factory import azureml
from ml_model_factory.config import validate_runtime
from ml_model_factory.storage_selection import resolve_storage_selection, validate_job_storage
from test_storage_selection import configured, ROOT


CLIENT = "33333333-3333-3333-3333-333333333333"
IDENTITY = "/subscriptions/00000000-0000-0000-0000-000000000001/resourceGroups/example-project001-dev/providers/Microsoft.ManagedIdentity/userAssignedIdentities/jobs"
SCENARIO = {"name": "customers", "task": "classification", "target": "y", "features": ["x"],
            "dataset": {"provider": "kaggle", "kind": "dataset", "file": "data.csv"}}


def runtime():
    value = configured(True)
    value.update(output_storage=deepcopy(value["storage_targets"]["project"]),
                 artifact_storage={**deepcopy(value["storage_targets"]["project"]),
                                   "container": "azureml-blobstore-real", "datastore": "workspaceblobstore"},
                 job_identity={"type": "managed", "client_id": CLIENT},
                 managed_identity_resource_id=IDENTITY)
    return value


def test_training_reads_common_but_all_outputs_and_defaults_use_project(tmp_path):
    value = runtime()
    bundle = azureml.render(SCENARIO, value, tmp_path / "bundle", ROOT, "custom")
    pipeline = yaml.safe_load(Path(bundle["pipeline"]).read_text())
    assert "/datastores/esml_shared_lake/" in pipeline["inputs"]["raw"]["path"]
    assert pipeline["settings"]["default_datastore"] == "azureml:ml_model_factory"
    assert all("/datastores/ml_model_factory/" in port["path"] for port in pipeline["outputs"].values())
    assert all("/datastores/ml_model_factory/" in port["path"]
               for port in pipeline["jobs"]["prepare"]["outputs"].values())
    assert all(job["identity"] == value["job_identity"] for job in pipeline["jobs"].values())
    validate_job_storage(pipeline, value)
    pipeline["outputs"]["model"]["path"] = "azureml://datastores/esml_shared_lake/paths/protected/model/"
    with pytest.raises(ValueError, match="output|writ"):
        validate_job_storage(pipeline, value)


@pytest.mark.parametrize("change", ["common-output", "wrong-rg", "missing-job-identity", "user-identity", "foreign-identity", "invalid-client"])
def test_explicit_bindings_require_project_scope_and_matching_workload_identity(change):
    value = runtime()
    if change == "common-output":
        value["output_storage"] = value["storage_targets"]["common"]
    elif change == "wrong-rg":
        value["output_storage"]["resource_group"] = "other-project"
    elif change == "missing-job-identity":
        value.pop("job_identity")
    elif change == "foreign-identity":
        value["managed_identity_resource_id"] = IDENTITY.replace("example-project001-dev", "other-project")
    elif change == "invalid-client":
        value["job_identity"]["client_id"] = "not-a-uuid"
    else:
        value["job_identity"] = {"type": "user_identity"}
    with pytest.raises(ValueError, match="output_storage|artifact_storage|identity"):
        validate_runtime(value)


@pytest.mark.parametrize("field", ["output_storage", "artifact_storage", "managed_identity_resource_id"])
def test_new_bindings_are_independent_opt_ins(field):
    value = configured(True)
    value[field] = runtime()[field]
    if field == "managed_identity_resource_id":
        value["job_identity"] = runtime()["job_identity"]
    validate_runtime(value)


def test_runtime_preflight_verifies_actual_default_and_compute_identity():
    from ml_model_factory.storage_selection import verify_runtime_bindings
    value = runtime()
    client = MagicMock()
    source, output = value["storage_targets"]["common"], value["output_storage"]
    def store(profile):
        return SimpleNamespace(type="azure_blob", account_name=profile["account_name"],
                               container_name=profile["container"])
    client.datastores.get.side_effect = lambda name: store(source if name == source["datastore"] else
                                                         value["artifact_storage"] if name == "workspaceblobstore" else output)
    client.datastores.get_default.return_value = SimpleNamespace(name="workspaceblobstore", type="azure_blob", account_name="exampleprojectdata",
                                                               container_name="azureml-blobstore-real")
    client.compute.get.return_value = SimpleNamespace(identity=SimpleNamespace(
        user_assigned_identities=[SimpleNamespace(resource_id=IDENTITY, client_id=CLIENT)]))
    verify_runtime_bindings(value, client)
    client.compute.get.return_value.identity.user_assigned_identities = []
    with pytest.raises(ValueError, match="attached|compute"):
        verify_runtime_bindings(value, client)


def test_legacy_storage_selection_unchanged():
    value = configured(True)
    result = resolve_storage_selection(value)
    assert result["storage"]["datastore"] == "esml_shared_lake"
    assert "output_storage" not in result


def test_stale_job_identity_and_source_upload_targets_are_rejected():
    value = runtime()
    job = {"type": "command", "identity": {"type": "managed", "client_id": "44444444-4444-4444-4444-444444444444"},
           "inputs": {"raw": {"type": "uri_file", "path": "local.csv", "datastore": "esml_shared_lake"}}}
    with pytest.raises(ValueError, match="identity|upload"):
        validate_job_storage(job, value)


def test_workload_binding_checks_job_identity_without_output_storage():
    value = runtime()
    value.pop("output_storage")
    value.pop("artifact_storage")
    with pytest.raises(ValueError, match="identity"):
        validate_job_storage({"type": "command", "identity": {"type": "managed"}}, value)


def test_key_backed_source_datastore_cannot_bypass_readonly_runtime_identity():
    from ml_model_factory.storage_selection import verify_runtime_bindings
    value, client = runtime(), MagicMock()
    profile = value["storage_targets"]["common"]
    client.datastores.get.return_value = SimpleNamespace(
        type="azure_blob", account_name=profile["account_name"], container_name=profile["container"],
        credentials=SimpleNamespace(type="account_key"))
    with pytest.raises(ValueError, match="credentialless"):
        verify_runtime_bindings(value, client)
    client.jobs.create_or_update.assert_not_called()


def test_project_output_batch_defaults_to_identity_bound_scoring_job(tmp_path):
    from ml_model_factory.endpoints import render_serving
    files = render_serving(SCENARIO, runtime(), tmp_path / "batch", kind="batch",
                           model_name="customers", mode="custom", source=ROOT)
    assert "batch_job" in files and "batch_deployment" not in files


def test_discovery_carries_reviewed_runtime_fields_without_persona_subsystem(tmp_path):
    from unittest.mock import patch
    from ml_model_factory.config import write_json
    from ml_model_factory.project import discover
    value = runtime()
    project = {key: item for key, item in value.items() if key not in (
        "tenant_id", "subscription_id", "project", "environment_name", "gpu_compute")}
    project.update(variables_file="variables.json", environment="dev")
    write_json(tmp_path / "project.json", project)
    write_json(tmp_path / "variables.json", {"dev": {
        "enableAzureMachineLearning": True, "tenantId": value["tenant_id"],
        "dev_sub_id": value["subscription_id"], "project_number_000": "001"}})
    replies = [
        {"id": value["subscription_id"], "tenantId": value["tenant_id"]},
        [{"name": "workspace", "type": "Microsoft.MachineLearningServices/workspaces"}],
        [{"name": "cpu", "type": "amlcompute", "size": "Standard_DS3_v2"}],
        [{"name": "examplecommonlake", "type": "Microsoft.Storage/storageAccounts"}],
        [{"name": "esml_shared_lake", "type": "azure_blob", "account_name": "examplecommonlake", "container_name": "lake3"}],
    ]
    with patch("ml_model_factory.project.azure_cli", side_effect=replies):
        discovered = discover(tmp_path / "project.json")
    assert "persona_access_mode" not in discovered
    assert discovered["output_storage"]["datastore"] == "ml_model_factory"
    assert discovered["job_identity"] == value["job_identity"]


def test_cli_publication_routes_full_runtime_to_project_output(tmp_path, monkeypatch, capsys):
    import json
    from ml_model_factory import cli, lake_storage
    from ml_model_factory.config import write_json
    write_json(tmp_path / "runtime.json", runtime())
    write_json(tmp_path / "scenario.json", SCENARIO)
    monkeypatch.setattr(lake_storage, "publication_plan", lambda layout, root, area: {"target": layout.blob_uri(area)})
    assert cli.main(["lake-publish", "--scenario", str(tmp_path / "scenario.json"), "--config",
                     str(tmp_path / "runtime.json"), "--root", str(tmp_path), "--area", "training_run"]) == 0
    assert json.loads(capsys.readouterr().out)["target"].startswith(
        "https://exampleprojectdata.blob.core.windows.net/ml-model-factory/")


def test_cli_wrapper_checks_actual_bindings_before_submission(tmp_path, monkeypatch):
    import importlib.util
    import sys
    from ml_model_factory import storage_selection
    from ml_model_factory.config import write_json
    from ml_model_factory.tags import build_tags
    value = runtime()
    write_json(tmp_path / "runtime.json", value)
    job = {"type": "command", "identity": value["job_identity"], "command": "echo preview",
           "tags": build_tags(SCENARIO, value, mode="custom", engine="azureml")}
    (tmp_path / "job.yml").write_text(yaml.safe_dump(job))
    spec = importlib.util.spec_from_file_location("project_output_cli", ROOT / "accelerator" / "scripts" / "azureml_cli.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(sys, "argv", ["azureml_cli", "--runtime", str(tmp_path / "runtime.json"),
                                    "--job", str(tmp_path / "job.yml")])
    monkeypatch.setattr(azureml, "_client", lambda runtime: object())
    check = MagicMock(side_effect=ValueError("not attached to compute"))
    monkeypatch.setattr(storage_selection, "verify_runtime_bindings", check)
    run = MagicMock()
    monkeypatch.setattr(module.subprocess, "run", run)
    with pytest.raises(ValueError, match="attached"):
        module.main()
    check.assert_called_once()
    run.assert_not_called()


def test_stream_uses_same_granted_identity_for_mounts_and_eventhub(tmp_path):
    from ml_model_factory.stream_jobs import render_stream_job
    value = runtime()
    value["streaming"] = {"eventhubs": {"namespace": "exampleeh.servicebus.windows.net",
                                      "eventhub": "events", "consumer_group": "$Default"}}
    bundle = render_stream_job(SCENARIO, value, tmp_path / "stream", model_id="azureml:model:7",
                               mode="custom", source=ROOT)
    job = yaml.safe_load(Path(bundle["job"]).read_text())
    assert job["jobs"]["stream_score"]["identity"] == value["job_identity"]
    assert "--client-id " + CLIENT in job["jobs"]["stream_score"]["command"]
    assert all("/datastores/ml_model_factory/" in port["path"] for port in job["outputs"].values())
    assert job["settings"]["default_datastore"] == "azureml:ml_model_factory"


def test_online_endpoint_uses_endpoint_identity_schema_not_job_identity(tmp_path):
    from ml_model_factory.endpoints import render_serving
    value = runtime()
    files = render_serving(SCENARIO, value, tmp_path / "online", kind="online", model_name="customers",
                           mode="custom", source=ROOT)
    endpoint = yaml.safe_load(Path(files["online_endpoint"]).read_text())
    assert endpoint["identity"] == {"type": "user_assigned", "user_assigned_identities": [{"resource_id": IDENTITY}]}
    from azure.ai.ml import load_online_endpoint
    assert load_online_endpoint(files["online_endpoint"]).identity.type == "user_assigned"


def test_custom_batch_job_uses_project_output_and_granted_identity(tmp_path):
    from ml_model_factory.endpoints import render_serving
    value = runtime()
    files = render_serving(SCENARIO, value, tmp_path / "batch", kind="batch", model_name="customers",
                           mode="custom", scoring="custom", source=ROOT)
    job = yaml.safe_load(Path(files["batch_job"]).read_text())
    assert job["settings"]["default_datastore"] == "azureml:ml_model_factory"
    assert "/datastores/ml_model_factory/" in job["outputs"]["predictions"]["path"]
    assert job["jobs"]["score"]["identity"] == value["job_identity"]


def test_batch_without_optional_lake_keeps_project_output_datastore(tmp_path):
    from ml_model_factory.endpoints import render_serving
    value = runtime()
    value.pop("lake")
    validate_runtime(value)
    files = render_serving(SCENARIO, value, tmp_path / "batch", kind="batch",
                           model_name="customers", mode="custom", source=ROOT)
    job = yaml.safe_load(Path(files["batch_job"]).read_text())
    assert job["settings"]["default_datastore"] == "azureml:ml_model_factory"
    assert job["outputs"]["predictions"] == {"type": "uri_folder"}
    assert job["jobs"]["score"]["identity"] == value["job_identity"]
