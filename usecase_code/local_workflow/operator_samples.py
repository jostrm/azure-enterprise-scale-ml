"""Finite, allowlisted adapters for relocated Health Model and ESML examples."""
from __future__ import annotations

import json
from pathlib import Path

HEALTH = ("01_read_health.py", "02_alerts.py", "03_external_signals.py",
          "04_ai_triage.py", "05_mcp_tools.py", "06_multiple_models.py")
ESML = ("plan_azureml_scenarios.py", "azureml_rollout.py")


def selected(kind, entry_script):
    choices = HEALTH if kind == "healthmodel-samples" else ESML
    script = entry_script or (HEALTH[-1] if kind == "healthmodel-samples" else ESML[0])
    if script not in choices:
        raise ValueError("EntryScript must select one of this operator's documented source examples.")
    return script


def cloud_required(kind, entry_script):
    script = selected(kind, entry_script)
    return kind == "healthmodel-samples" and script not in (HEALTH[2], HEALTH[-1])


def _file(value, label):
    path = Path(value).expanduser().resolve() if value else None
    if path is None or not path.is_file():
        raise ValueError(f"{label} must name your reviewed existing local JSON file.")
    return path


def _values(value, label, allowed):
    values = json.loads(_file(value, label).read_text(encoding="utf-8-sig"))
    if not isinstance(values, dict):
        raise ValueError(f"{label} must contain a JSON object.")
    unknown = set(values) - set(allowed)
    if unknown:
        raise ValueError("Unsupported operator fields: " + ", ".join(sorted(unknown)))
    return values


def _text(value, label):
    if not isinstance(value, str) or not value.strip() or value.startswith("-"):
        raise ValueError(f"Supply explicit {label}; command options are not values.")
    return value


def _arguments(values):
    return [item for key, value in values.items()
            for item in ("--" + key.replace("_", "-"), _text(str(value), key))]


def command(kind, root, *, config=None, runtime=None, sources=None, output=None, entry_script=""):
    script = selected(kind, entry_script)
    args = [str(root / script)]
    if kind == "healthmodel-samples":
        if script == HEALTH[-1]:
            if config:
                raise ValueError("The offline demo uses its bundled anonymized inventory, not ConfigFile.")
            return args + ["--demo"], root
        allowed = {
            HEALTH[0]: ("hours",),
            HEALTH[1]: ("hours",),
            HEALTH[2]: ("annotate_release",),
            HEALTH[3]: ("foundry_endpoint", "deployment"),
            HEALTH[4]: ("tool",),
        }[script]
        values = _values(config, "ConfigFile", ("model_id", "auth", *allowed))
        _text(values.get("model_id"), "model_id")
        if values.get("auth", "cli") not in ("cli", "identity"):
            raise ValueError("auth must be cli or identity; sign in separately before approved reads.")
        if script == HEALTH[2]:
            _text(values.get("annotate_release"), "annotate_release")
        if script == HEALTH[3]:
            _text(values.get("foundry_endpoint"), "foundry_endpoint")
        return args + _arguments(values), root
    config_path = _file(config, "ConfigFile")
    destination = Path(output).expanduser().resolve() if output else None
    if destination is None or (destination.exists() and
                               (not destination.is_dir() or any(destination.iterdir()))):
        raise ValueError("Output must be an explicit new or empty local directory.")
    if script == ESML[0]:
        scenario_root = Path(sources).expanduser().resolve() if sources else None
        if scenario_root is None or not scenario_root.is_dir() or not any(scenario_root.glob("*.json")):
            raise ValueError("SourcesFile must select the reviewed model-scenarios directory containing JSON files.")
        return args + ["--config", str(config_path), "--scenarios", str(scenario_root),
                       "--output", str(destination)], root
    values = _values(runtime, "RuntimeFile (preparation selection)",
                     ("model_number", "mode", "date", "run_id", "data_version"))
    if type(values.get("model_number")) is not int or values["model_number"] < 1:
        raise ValueError("model_number must be an explicit positive integer.")
    if values.get("mode") not in ("custom", "automl"):
        raise ValueError("mode must be custom or automl.")
    for key in ("date", "run_id"):
        _text(values.get(key), key)
    return args + ["--settings", str(config_path), "--output", str(destination),
                   "prepare", *_arguments(values)], root
