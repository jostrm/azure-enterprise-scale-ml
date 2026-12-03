"""Blob adapter of the lake folder port: create-only, scoped to the reviewed prefix."""
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from azure_esml.base_layer.lake_folder import BlobLakeFolder


def lake(existing=()):
    client = MagicMock()
    client.list_blobs.side_effect = lambda name_starts_with: [
        SimpleNamespace(name=name) for name in existing if name.startswith(name_starts_with)]
    return BlobLakeFolder("https://lake.blob.core.windows.net", "lake3", root_prefix="mlops/v1", container_client=client), client


def test_a_folder_is_uploaded_create_only_with_its_hashes(tmp_path):
    (tmp_path / "part").mkdir()
    (tmp_path / "part" / "data.parquet").write_bytes(b"rows")
    (tmp_path / "lineage.json").write_text("{}", encoding="utf-8")
    folder, client = lake()
    files = folder.upload_folder(tmp_path, "mlops/v1/projects/project001/gold/")
    assert set(files) == {"lineage.json", "part/data.parquet"} and all(len(digest) == 64 for digest in files.values())
    names = [call.args[0] for call in client.upload_blob.call_args_list]
    assert names == ["mlops/v1/projects/project001/gold/lineage.json", "mlops/v1/projects/project001/gold/part/data.parquet"]
    assert all(call.kwargs == {"overwrite": False} for call in client.upload_blob.call_args_list)


def test_an_occupied_path_an_outside_path_and_an_empty_folder_are_refused(tmp_path):
    (tmp_path / "data.parquet").write_bytes(b"rows")
    folder, client = lake(existing=["mlops/v1/projects/project001/gold/old.parquet"])
    with pytest.raises(ValueError, match="not empty"):
        folder.upload_folder(tmp_path, "mlops/v1/projects/project001/gold")
    for outside in ("other/gold", "mlops/v1/../secrets", "mlops/v10/gold"):
        with pytest.raises(ValueError, match="outside the reviewed prefix"):
            folder.upload_folder(tmp_path, outside)
    (tmp_path / "data.parquet").unlink()
    with pytest.raises(ValueError, match="no files"):
        folder.upload_folder(tmp_path, "mlops/v1/projects/project001/new")
    client.upload_blob.assert_not_called()
    with pytest.raises(ValueError, match="root prefix"):
        BlobLakeFolder("https://lake.blob.core.windows.net", "lake3", root_prefix="/", container_client=client)


def test_the_single_source_file_of_a_lake_version_is_downloaded(tmp_path):
    folder, client = lake(existing=["mlops/v1/datasets/air/v1/in/AirPassengers.csv", "mlops/v1/datasets/air/v1/in/provenance.json"])
    client.download_blob.return_value.readall.return_value = b"Month,#Passengers\n1949-01,112\n"
    target = folder.download_one("mlops/v1/datasets/air/v1/in", tmp_path / "source", suffix=".CSV")
    assert target == tmp_path / "source" / "AirPassengers.csv" and target.read_bytes().startswith(b"Month")
    client.download_blob.assert_called_once_with("mlops/v1/datasets/air/v1/in/AirPassengers.csv")
    with pytest.raises(ValueError, match="found 0"):
        folder.download_one("mlops/v1/datasets/air/v1/in", tmp_path / "source", suffix=".parquet")
    with pytest.raises(ValueError, match="outside the reviewed prefix"):
        folder.download_one("elsewhere/in", tmp_path / "source", suffix=".csv")


def test_exactly_one_predictions_file_is_read(tmp_path):
    pd = pytest.importorskip("pandas")
    import io
    buffer = io.BytesIO()
    pd.DataFrame({"request_id": ["r1"], "prediction": [1.5]}).to_parquet(buffer)
    folder, client = lake(existing=["mlops/v1/out/run/predictions.parquet", "mlops/v1/out/run/runinfo.json"])
    client.download_blob.return_value.readall.return_value = buffer.getvalue()
    frame, blob = folder.read_parquet("mlops/v1/out")
    assert blob == "mlops/v1/out/run/predictions.parquet" and frame["prediction"].tolist() == [1.5]
    empty, _ = lake()
    with pytest.raises(ValueError, match="found 0"):
        empty.read_parquet("mlops/v1/out")
