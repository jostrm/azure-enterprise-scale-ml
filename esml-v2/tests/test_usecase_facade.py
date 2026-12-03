"""The SDK exposes the shared use-case facade as its top-level entry point."""

from pathlib import Path

import azure_esml
from ml_model_factory import facade

FACTORY = Path(__file__).resolve().parents[1].parent / "usecase_code" / "50-ml-model-factory"


def test_top_level_facade_is_the_shared_engine_facade():
    assert azure_esml.UseCaseRunner is facade.UseCaseRunner
    assert azure_esml.ESMLSteps is facade.ESMLSteps
    assert {"UseCaseRunner", "ESMLSteps"} <= set(azure_esml.__all__)


def test_facade_binds_a_scenario_to_a_leaf_without_cloud_calls():
    uc = azure_esml.UseCaseRunner(FACTORY, "diabetes", "batch/classification/azureml-pipeline",
                                  dry_run=True, echo=False)
    assert (uc.pattern, uc.mode) == ("batch", "custom")
    assert uc.paths.prepared == FACTORY / "data" / "out" / "diabetes" / "custom-pipeline" / "prepared"
    command = uc.prepare()
    assert command[3:4] == ["prepare"] and uc.commands == [command]
