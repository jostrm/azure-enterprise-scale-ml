"""Offline pipeline parsing for committed configuration, not an ADO/GHA emulator (backported subset).

YAML is parsed structurally; only the expression subset used by these contracts
is interpreted. Unknown syntax fails closed. No shell, CLI, credentials or HTTP
are used. Azure template expansion and runtime service behaviour remain outside
this unit-test boundary.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator

import yaml

from base.config import CLS


GHA_PHASE = CLS / "github-actions" / "infra-project-phase.yml"
GHA_PROJECT = CLS / "github-actions" / "infra-project.yml"
GHA_COMMON = CLS / "github-actions" / "infra-common.yml"
GHA_GATEWAY = CLS / "github-actions" / "infra-ai-gateway.yml"
ADO_ROOT = CLS / "azure-devops" / "esml-yaml-pipelines"
ADO_PROJECT = ADO_ROOT / "esml-infra-project" / "infra-project-genai.yaml"
ADO_SERVICES = ADO_ROOT / "esml-infra-project" / "jobs" / "job-2-genai-services.yaml"
ADO_COMMON = ADO_ROOT / "esml-infra-common" / "jobs" / "job-1-aif-cmn.yaml"
ADO_GATEWAY = ADO_ROOT / "esml-infra-common" / "jobs" / "job-2-ai-gateway.yaml"


def load_pipeline(path: Path) -> dict:
    # BaseLoader preserves "on" and boolean-looking strings without YAML 1.1 coercion.
    class UniqueLoader(yaml.BaseLoader):
        pass

    def mapping(loader, node):
        result = {}
        for key_node, value_node in node.value:
            key = loader.construct_object(key_node)
            if key in result:
                raise AssertionError(f"{path.name}: duplicate YAML key {key}")
            result[key] = loader.construct_object(value_node)
        return result

    UniqueLoader.add_constructor("tag:yaml.org,2002:map", mapping)
    return yaml.load(path.read_text(encoding="utf-8"), Loader=UniqueLoader)



def objects(value: Any) -> Iterator[dict]:
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from objects(child)
    elif isinstance(value, list):
        for child in value:
            yield from objects(child)


@dataclass
class Deployment:
    name: str
    module: str
    parameters: dict[str, str]
    step: dict


def deployments(pipeline: dict) -> list[Deployment]:
    result = []
    for step in objects(pipeline):
        script = step.get("run", step.get("inputs", {}).get("inlineScript", ""))
        if not isinstance(script, str):
            continue
        script = "\n".join(line for line in script.splitlines() if not line.lstrip().startswith("#"))
        templates = re.findall(r'--template-file\s+"([^"]+\.bicep)"', script)
        if not templates or not re.search(r"\baz deployment (?:sub|group) create\b", script):
            continue
        if len(templates) != 1:
            raise AssertionError("Multiple deployment templates in one step require an explicit contract")
        parameters = {}
        for match in re.finditer(r"""--parameters\s+(\w+)=(?:"([^"]*)"|'([^']*)'|([^\s\\]+))""", script):
            name = match[1]
            value = next(value for value in match.groups()[1:] if value is not None)
            if name in parameters and parameters[name] != value:
                raise AssertionError(f"{step.get('name', step.get('displayName'))}: conflicting parameter {name}")
            parameters[name] = value
        result.append(Deployment(
            step.get("name", step.get("displayName", "")),
            templates[0].replace("\\", "/").rsplit("/", 1)[-1],
            parameters, step,
        ))
    return result
