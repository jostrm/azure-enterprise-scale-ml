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


def test_a_download_that_brings_no_files_is_an_error(tmp_path):
    client = MagicMock()
    with pytest.raises(RuntimeError, match="no files"):
        AzureMLModelRegistry(client).download("M05_air_passengers", "2", tmp_path / "empty")
    client.models.download.side_effect = lambda **kw: (tmp_path / "full" / "MLmodel").write_text("x")
    AzureMLModelRegistry(client).download("M05_air_passengers", "2", tmp_path / "full")
    assert client.models.download.call_args.kwargs["download_path"] == str((tmp_path / "full").absolute())
