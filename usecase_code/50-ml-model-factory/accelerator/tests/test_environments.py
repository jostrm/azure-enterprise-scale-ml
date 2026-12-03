"""Maintained environment specifications keep the imports their models need at load time."""

import re
from pathlib import Path

import pytest
import yaml

ENVIRONMENTS = Path(__file__).resolve().parents[1] / "environments"
SPECS = sorted(ENVIRONMENTS.glob("*.yml"))


def _requirements(path: Path) -> list[str]:
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    values = []
    for item in document["dependencies"]:
        values += item["pip"] if isinstance(item, dict) else [item]
    return values


@pytest.mark.parametrize("path", SPECS, ids=[path.name for path in SPECS])
def test_setuptools_keeps_pkg_resources(path):
    """setuptools 82 removed pkg_resources, which azureml-core and MLflow loaders still import."""
    pins = [value for value in _requirements(path) if re.match(r"setuptools\b", value)]
    assert pins, path.name
    for pin in pins:
        assert re.fullmatch(r"setuptools>=\d+(\.\d+)*,<82", pin.replace(" ", "")), pin


@pytest.mark.parametrize("name", ["azureml-automl.yml", "azureml-serving-automl.yml"])
def test_automl_model_loading_environments_include_azureml_core(name):
    """AutoML tabular models import azureml._common, shipped only by azureml-core (no runtime dependency pulls it)."""
    requirements = _requirements(ENVIRONMENTS / name)
    assert any(re.fullmatch(r"azureml-core==1\.\d+\.\d+(\.post\d+)?", value) for value in requirements), requirements
    # azureml-dataset-runtime 1.62.0.post1 needs azureml-dataprep>=5.5, which conflicts with mltable 1.6.3
    # and (via mltable 1.7) with MLflow's pyarrow<20: pin the compatible 1.62.0 build explicitly.
    assert "azureml-dataset-runtime==1.62.0" in requirements and "mltable==1.6.3" in requirements
