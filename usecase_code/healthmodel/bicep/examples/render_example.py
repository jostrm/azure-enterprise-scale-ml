"""Regenerate project001-dev.parameters.json from the anonymized test-factory inventory.

    python bicep/examples/render_example.py
"""
from __future__ import annotations

import json
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from aifactory_healthmodel import naming  # noqa: E402
from aifactory_healthmodel.application.parameters import BicepParameterRenderer  # noqa: E402
from aifactory_healthmodel.domain.definitions import DefinitionRegistry  # noqa: E402
from aifactory_healthmodel.domain.resources import parse_resources  # noqa: E402

TARGET = Path(__file__).with_name("project001-dev.parameters.json")
INVENTORY = ROOT / "tests" / "fixtures" / "test-env-resources.json"


def render() -> dict:
    scope = naming.explicit(
        tenant_id="11111111-1111-1111-1111-111111111111", subscription_id="00000000-0000-0000-0000-0000000000aa",
        environment="dev", project_number="001", location="swedencentral", location_suffix="sdc",
        project_resource_group="spider-esml-project001-sdc-dev-001-rg",
        common_resource_group="spider-esml-common-sdc-dev-001", resource_group_prefix="spider-",
        resource_group_suffix="-001",
    )
    rows = json.loads(INVENTORY.read_text(encoding="utf-8"))
    plan = DefinitionRegistry.builtin().plan("project", scope, parse_resources(rows))
    return BicepParameterRenderer().render(plan, location="swedencentral")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="Create a new parameter file without rewriting the example.")
    args = parser.parse_args(argv)
    target = args.output or TARGET
    content = json.dumps(render(), indent=2) + "\n"
    with target.open("x" if args.output else "w", encoding="utf-8") as handle:
        handle.write(content)
    print(f"Wrote {target}")


if __name__ == "__main__":
    main()
