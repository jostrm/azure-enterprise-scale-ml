"""Use-case catalog, generated leaf notebooks/READMEs and their CLI contracts."""

import ast
import json
import re
import subprocess
from pathlib import Path

import pytest

from ml_model_factory import cli
from ml_model_factory.examples import render_all
from ml_model_factory.facade import ESMLSteps, UseCaseRunner
from ml_model_factory.usecases import PATTERNS, TASK_FOLDERS, TECHNOLOGIES, catalog, find, scenarios_by_task, selected_scenarios


ROOT = Path(__file__).resolve().parents[2]
SCENARIOS = scenarios_by_task(ROOT / "user-config" / "model" / "scenarios")
LEAVES = [leaf for leaf in catalog() if leaf.supported]
NOTEBOOKS = [(leaf, scenario) for leaf in LEAVES for scenario in selected_scenarios(leaf, SCENARIOS[leaf.task])]


def test_catalog_covers_every_leaf_folder_and_states_unsupported_reasons():
    leaves = catalog()
    assert len(leaves) == len(PATTERNS) * len(TASK_FOLDERS) * len(TECHNOLOGIES) == 126
    for leaf in leaves:
        folder = ROOT / Path(*leaf.folder.parts)
        assert (folder / "readme.md").is_file(), folder
    unsupported = [leaf for leaf in leaves if not leaf.supported]
    assert {(leaf.pattern, leaf.task, leaf.mode) for leaf in unsupported} == {("streaming", "forecasting", "automl")}
    assert all("seasonal-naive" in leaf.reason for leaf in unsupported)
    assert find("batch", "classification", "notebook").run_key == "custom"
    assert find("online", "classification", "notebook").run_key == "online-custom"
    assert find("batch", "regression", "azureml-pipeline").esml
    assert not find("batch", "computer-vision/multi-class", "azureml-pipeline").esml


def test_generated_notebooks_and_readmes_match_the_catalog():
    result = render_all(ROOT)
    assert result["stale"] == [], "Run: python -m ml_model_factory usecase-examples --write"
    assert result["unexpected_notebooks"] == []
    assert result["notebooks"] == len(NOTEBOOKS) == 192


def test_root_readme_explains_implementation_dimensions_and_counts():
    text = (ROOT / "readme.md").read_text(encoding="utf-8")
    for count in ("12 use cases", "60 combinations", "105 implementations", "126 catalog leaves", "192 notebooks"):
        assert count in text
    for path in (
        r"usecase-type\batch\classification\azure-automl",
        r"usecase-type\batch\classification\databricks-azureml-pipeline-step",
        r"usecase-type\online\classification\azureml-pipeline",
        r"usecase-type\streaming\regression\databricks-notebook",
    ):
        assert path in text
    assert "both variants" in text


def test_root_readme_cloud_status_covers_all_implementations_without_private_scope():
    text = (ROOT / "readme.md").read_text(encoding="utf-8")
    section = text.split("## Azure test status\n", 1)[1].split("\n## Start here", 1)[0]
    rows = [line for line in section.splitlines() if re.match(r"^\| (batch|online|streaming) \|", line)]
    assert len(rows) == 21
    expected = {(leaf.pattern, leaf.task_folder) for leaf in catalog()}
    actual, passed = set(), 0
    for line in rows:
        fields = [field.strip() for field in line.strip("|").split("|")]
        assert len(fields) == 7
        actual.add(tuple(fields[:2]))
        for value in fields[2:]:
            # Passing cells render green on GitHub; a bare "Tested and works" is not accepted.
            assert re.fullmatch(r"(\$\\color\{green\}\{\\textsf\{Tested and works\}\}\$|Impl TBA)(\[\^[a-z0-9-]+\])*",
                                value), value
            passed += value == r"$\color{green}{\textsf{Tested and works}}$"
            if value.startswith("Impl TBA"):
                assert "[^" in value
    assert actual == expected
    assert f"{passed}/105" in text.split("**Status:**", 1)[1].splitlines()[0]
    references = set(re.findall(r"\[\^([a-z0-9-]+)\](?!:)", section))
    definitions = set(re.findall(r"^\[\^([a-z0-9-]+)\]:", section, re.M))
    assert references == definitions
    assert not re.search(r"spider|/subscriptions/|[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", section, re.I)


def _facade_calls(source: str):
    """Yield (owner, method) for every ``uc.<method>(...)`` and ``uc.esml.<method>(...)`` call."""
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            owner = node.func.value
            if isinstance(owner, ast.Name) and owner.id == "uc":
                yield UseCaseRunner, node.func.attr
            elif isinstance(owner, ast.Attribute) and owner.attr == "esml" and getattr(owner.value, "id", None) == "uc":
                yield ESMLSteps, node.func.attr


@pytest.mark.parametrize("leaf, scenario", NOTEBOOKS,
                         ids=[f"{leaf.folder.as_posix()}::{scenario['name']}" for leaf, scenario in NOTEBOOKS])
def test_leaf_notebooks_are_valid_cli_contracts_and_run_dry(leaf, scenario, monkeypatch):
    path = ROOT / Path(*leaf.folder.parts) / leaf.notebook_name(scenario["name"])
    notebook = json.loads(path.read_text(encoding="utf-8"))
    assert notebook["nbformat"] == 4 and len({cell["id"] for cell in notebook["cells"]}) == len(notebook["cells"])
    code = [cell["source"] for cell in notebook["cells"] if cell["cell_type"] == "code"]
    text = json.dumps(notebook)
    assert "C:\\\\" not in text and "SharedAccessKey" not in text and "?sig=" not in text
    calls = [call for source in code for call in _facade_calls(source)]
    assert calls, f"{path.name}: notebook steps must run through the UseCaseRunner facade"
    for owner, method in calls:
        assert callable(getattr(owner, method, None)), f"{path.name}: {owner.__name__} has no {method}()"
    assert "factory(" not in text and "subprocess" not in text, "notebooks call the facade, not the CLI"
    switches = re.findall(r"^([A-Z_]+) = (True|False)$", code[0], re.M)
    assert switches and all(value == "False" for _, value in switches)
    monkeypatch.chdir(ROOT / Path(*leaf.folder.parts))
    monkeypatch.delenv("MLFLOW_TRACKING_URI", raising=False)

    def forbidden(*args, **kwargs):
        raise AssertionError(f"Dry run must not start processes: {args}")

    monkeypatch.setattr(subprocess, "run", forbidden)
    namespace = {"__name__": "__main__"}
    for source in code:
        exec(compile(source, str(path), "exec"), namespace)
    assert namespace["PATTERN"] == leaf.pattern and namespace["MODE"] == leaf.mode
    assert namespace["WORK"] == ROOT / "ml-environment" / "outputs" / scenario["name"] / leaf.run_key


def test_usecases_cli_lists_routes_and_status(capsys):
    assert cli.main(["usecases", "--pattern", "streaming", "--task-folder", "timeseries-forecasting"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["total"] == 6 and result["supported"] == 4
    automl = next(item for item in result["leaves"] if item["technology"] == "azure-automl/notebook")
    assert automl["supported"] is False and automl["notebooks"] == []
    custom = next(item for item in result["leaves"] if item["technology"] == "notebook")
    assert custom["notebooks"] == ["air-passengers-custom.ipynb", "delhi-weather-custom.ipynb", "orangejuice-custom.ipynb"]


def test_every_supported_leaf_has_a_runnable_notebook():
    """Each implementation is runnable from Jupyter: at least one generated notebook per supported leaf."""
    missing = [leaf.folder.as_posix() for leaf in LEAVES
               if not list((ROOT / Path(*leaf.folder.parts)).glob("*.ipynb"))]
    assert missing == []
