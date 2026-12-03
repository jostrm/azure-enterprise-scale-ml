"""A synthetic image folder ingests into the shared lake with per-image provenance hashes."""

import json
from pathlib import Path

import pytest

from azure_esml.domain_layer.lake_ingestion import SharedLakeIngestion
from azure_esml.domain_layer.shared_lake import SharedLake
from ml_model_factory.config import load_json, validate_scenario
from ml_model_factory.synthetic import generate


ROOT = Path(__file__).resolve().parents[1]
SCENARIO = ROOT.parent / "usecase_code" / "50-ml-model-factory" / "user-config" / "model" / "scenarios" / "image-multiclass-synthetic.json"


def source(tmp_path, rows=120):
    scenario = load_json(SCENARIO)
    scenario["dataset"]["synthetic"] = {**scenario["dataset"]["synthetic"], "rows": rows}
    generate(validate_scenario(scenario), tmp_path / "source")
    folder = tmp_path / "source" / scenario["dataset"]["file"]
    return folder, load_json(tmp_path / "source" / "provenance.json")


def test_synthetic_image_folder_ingests_with_verified_provenance(tmp_path):
    folder, provenance = source(tmp_path)
    loader = SharedLakeIngestion(tmp_path / "lake", SharedLake("factory-a", "dev", "mlops/v1"))
    loader.ingest("shapes-synthetic", "v1", folder, provenance=provenance)
    published = [path for path in (tmp_path / "lake").rglob("_SUCCESS.json")]
    assert published and any(len(json.loads(path.read_text())["source_files"]) == 120 for path in published
                             if "source_files" in json.loads(path.read_text()))


def test_tampered_synthetic_image_is_refused(tmp_path):
    folder, provenance = source(tmp_path)
    image = sorted(folder.rglob("*.png"))[0]
    image.write_bytes(image.read_bytes()[:-1] + b"0")
    loader = SharedLakeIngestion(tmp_path / "lake", SharedLake("factory-a", "dev", "mlops/v1"))
    with pytest.raises(ValueError, match="provenance hash"):
        loader.ingest("shapes-synthetic", "v1", folder, provenance=provenance)
