"""Writes to one Foundry (Cognitive Services) account never run in parallel.

aif88 worker 2653 (2026-11-30): step 09's module started the project write while the model deployments were still
being written to the same account. Cognitive Services accepts one write per account at a time, so the project
failed with RequestConflict ("Another operation is in progress on the resource"). The model deployments were
already serialized with @batchSize(1) for the same reason. Every write to the account in the module (the account
itself, its model deployments and the project) has to wait for the one before it.
"""
from pathlib import Path

from base.arm_expressions import compile_bicep


ROOT = Path(__file__).resolve().parents[4]
MODULE = ROOT / "environment_setup/aifactory/bicep/modules/csFoundry/aiFoundry2025AvmOffApim.bicep"
ACCOUNT_WRITERS = ("aiAccountCreate", "aiAccountUpdateWithCMK", "aiAccountDeployment",
                   "aiAccountDeploymentsAdditional", "projectModule")


def waits_for(resources, name):
    """Every symbolic name the resource waits for, directly or through what it waits for."""
    seen, pending = set(), list(resources[name].get("dependsOn", []))
    while pending:
        item = pending.pop()
        if item not in seen:
            seen.add(item)
            pending.extend(resources[item].get("dependsOn", []))
    return seen


def test_every_write_to_the_foundry_account_waits_for_the_previous_one():
    resources = compile_bicep(MODULE)["resources"]
    assert set(ACCOUNT_WRITERS) <= set(resources), sorted(set(ACCOUNT_WRITERS) - set(resources))
    parallel = [(first, second) for index, first in enumerate(ACCOUNT_WRITERS)
                for second in ACCOUNT_WRITERS[index + 1:]
                if first not in waits_for(resources, second) and second not in waits_for(resources, first)
                and {first, second} != {"aiAccountCreate", "aiAccountUpdateWithCMK"}]  # mutually exclusive conditions
    assert parallel == []
    assert resources["aiAccountDeploymentsAdditional"]["copy"]["mode"].lower() == "serial"
