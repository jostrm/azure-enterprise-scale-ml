"""SDK adapter of the model lifecycle's registry port."""
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from azure.core.exceptions import ResourceNotFoundError

from azure_esml.base_layer.azure_ml import AzureMLModelRegistry


def model(version, **tags):
    return SimpleNamespace(name="M05_air_passengers", id=f"/models/M05_air_passengers/versions/{version}",
                           version=str(version), path="azureml://jobs/j/outputs/model/paths/", type="mlflow_model",
                           tags=tags)


def test_versions_are_listed_as_plain_assets_and_a_missing_model_is_empty():
    client = MagicMock()
    client.models.list.return_value = [model(1, leading="false"), model(2, leading="true")]
    listed = AzureMLModelRegistry(client).list_versions("M05_air_passengers")
    assert [(item["version"], item["tags"]["leading"]) for item in listed] == [("1", "false"), ("2", "true")]
    client.models.list.side_effect = ResourceNotFoundError("no such model")
    assert AzureMLModelRegistry(client).list_versions("M05_air_passengers") == []


def test_tags_of_an_existing_version_are_replaced_without_touching_the_artifact():
    client = MagicMock()
    existing = model(2, leading="false")
    client.models.get.return_value = existing
    client.models.create_or_update.side_effect = lambda item: item
    updated = AzureMLModelRegistry(client).set_tags("M05_air_passengers", "2", {"leading": "true"})
    client.models.get.assert_called_once_with(name="M05_air_passengers", version="2")
    assert client.models.create_or_update.call_args.args[0] is existing
    assert updated["tags"] == {"leading": "true"} and updated["path"] == existing.path
    with pytest.raises(ValueError, match="strings"):
        AzureMLModelRegistry(client).set_tags("M05_air_passengers", "2", {"leading": True})
    with pytest.raises(ValueError, match="explicit"):
        AzureMLModelRegistry(client).set_tags("M05_air_passengers", "latest", {})


def test_the_pinned_environment_is_created_once_per_workspace():
    from pathlib import Path
    from azure_esml.base_layer.azure_ml import AzureMLSDKBackend
    from azure_esml.base_layer.contracts import WorkspaceTarget
    source = Path(__file__).resolve().parents[1] / "examples" / "app_layer" / "esml-v2-cpu.environment.yml"
    target = WorkspaceTarget("11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222",
                             "rg-project", "aml-dev")
    client = MagicMock()
    client.environments.get.side_effect = ResourceNotFoundError("missing")
    client.environments.create_or_update.side_effect = lambda entity: SimpleNamespace(
        name=entity.name, version=entity.version, id=f"/environments/{entity.name}/versions/{entity.version}")
    backend = AzureMLSDKBackend(target, client=client)
    created = backend.ensure_environment(source, "20260928")
    assert created == {"name": "esml-v2-cpu", "version": "20260928", "created": True,
                       "id": "/environments/esml-v2-cpu/versions/20260928",
                       "reference": "azureml:esml-v2-cpu:20260928"}
    entity = client.environments.create_or_update.call_args.args[0]
    assert "deltalake" in str(entity.conda_file) and entity.image.startswith("mcr.microsoft.com/azureml/")
    client.environments.get.side_effect = None
    client.environments.get.return_value = SimpleNamespace(name="esml-v2-cpu", version="20260928", id="existing-id")
    again = backend.ensure_environment(source, "20260928")
    assert again["created"] is False and again["id"] == "existing-id"
    client.environments.create_or_update.assert_called_once()
    with pytest.raises(ValueError, match="explicit"):
        backend.ensure_environment(source, "latest")


def test_the_sdk_backend_verifies_the_subscription_without_needing_the_cli_ml_extension(monkeypatch):
    """A CI runner has az for sign-in but not the ml extension; the SDK route never uses that extension."""
    from azure_esml.base_layer import azure_ml
    from azure_esml.base_layer.contracts import WorkspaceTarget
    target = WorkspaceTarget("11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222",
                             "rg-project", "aml-dev")
    calls = []

    def run(argv, tenant=target.tenant_id):
        calls.append(argv[1:3])
        if argv[1:3] == ["extension", "show"]:
            raise RuntimeError("the ml extension is not installed")
        return {"tenantId": tenant, "id": target.subscription_id}
    monkeypatch.setattr(azure_ml.AzureMLCLIBackend, "_run", staticmethod(run))
    monkeypatch.setattr("azure.identity.AzureCliCredential", MagicMock())
    monkeypatch.setattr("azure.ai.ml.MLClient", MagicMock())
    backend = azure_ml.AzureMLSDKBackend.from_cli(target, subscription_bound=True)
    assert backend.target == target and calls == [["account", "show"]]
    monkeypatch.setattr(azure_ml.AzureMLCLIBackend, "_run",
                        staticmethod(lambda argv: run(argv, tenant="33333333-3333-3333-3333-333333333333")))
    with pytest.raises(ValueError, match="tenant differs"):
        azure_ml.AzureMLSDKBackend.from_cli(target, subscription_bound=True)


def test_a_job_output_download_survives_a_transient_service_timeout(tmp_path):
    """aif-220, 2026-12-03: run history answered a report download with a 300 s read timeout after a good training."""
    from azure.core.exceptions import HttpResponseError, ServiceResponseTimeoutError
    from azure_esml.base_layer.azure_ml import AzureMLSDKBackend
    from azure_esml.base_layer.contracts import WorkspaceTarget
    target = WorkspaceTarget("11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222",
                             "rg-project", "aml-dev")
    client, waits = MagicMock(), []

    def download(*, name, download_path, output_name):
        folder = tmp_path / "report"
        if client.jobs.download.call_count == 1:
            (folder / "partial.tmp").write_text("half a file")
            raise ServiceResponseTimeoutError("Read timed out.")
        assert not (folder / "partial.tmp").exists()  # the retry starts from an empty folder
        (folder / "comparison.json").write_text("{}")
    client.jobs.download.side_effect = download
    backend = AzureMLSDKBackend(target, client=client)
    backend.download_job("job-1", tmp_path / "report", "report", sleep=waits.append)
    assert client.jobs.download.call_count == 2 and waits == [5]
    assert (tmp_path / "report" / "comparison.json").is_file()
    client.jobs.download.side_effect = ServiceResponseTimeoutError("Read timed out.")
    with pytest.raises(ServiceResponseTimeoutError):
        backend.download_job("job-1", tmp_path / "again", "report", sleep=waits.append)
    assert client.jobs.download.call_count == 5  # three attempts, then the timeout is the caller's
    client.jobs.download.side_effect = HttpResponseError("403 denied")
    with pytest.raises(HttpResponseError):
        backend.download_job("job-1", tmp_path / "denied", "report", sleep=waits.append)
    assert client.jobs.download.call_count == 6  # a real refusal is never retried


def test_each_job_output_download_uses_a_fresh_client_when_the_backend_owns_its_credential(tmp_path, monkeypatch):
    """aif-220: a run-history connection left idle during a nine-minute training was reused dead (300 s read
    timeouts); the first download of a process always worked. A download therefore never reuses an old connection."""
    from azure_esml.base_layer.azure_ml import AzureMLSDKBackend
    from azure_esml.base_layer.contracts import WorkspaceTarget
    target = WorkspaceTarget("11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222",
                             "rg-project", "aml-dev")
    built = []

    def new_client(**kwargs):
        client = MagicMock()
        client.jobs.download.side_effect = lambda *, name, download_path, output_name: (
            __import__("pathlib").Path(download_path) / "comparison.json").write_text("{}")
        built.append((client, kwargs))
        return client
    monkeypatch.setattr("azure.ai.ml.MLClient", new_client)
    backend = AzureMLSDKBackend(target, credential="the-credential")
    backend.download_job("job-1", tmp_path / "champion", "report")
    backend.download_job("job-2", tmp_path / "candidate", "report")
    assert len(built) == 3  # the backend's own client, then one per download
    assert built[1][0] is not built[2][0] and backend.client is built[0][0]
    assert all(kwargs == {"credential": "the-credential", "subscription_id": target.subscription_id,
                          "resource_group_name": "rg-project", "workspace_name": "aml-dev"} for _, kwargs in built)
    built[0][0].jobs.download.assert_not_called()


def test_a_download_that_brings_no_files_is_an_error(tmp_path):
    client = MagicMock()
    with pytest.raises(RuntimeError, match="no files"):
        AzureMLModelRegistry(client).download("M05_air_passengers", "2", tmp_path / "empty")
    client.models.download.side_effect = lambda **kw: (tmp_path / "full" / "MLmodel").write_text("x")
    AzureMLModelRegistry(client).download("M05_air_passengers", "2", tmp_path / "full")
    assert client.models.download.call_args.kwargs["download_path"] == str((tmp_path / "full").absolute())
