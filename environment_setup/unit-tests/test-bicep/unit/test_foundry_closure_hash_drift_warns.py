"""Offline: after the Foundry phases, closure-hash drift warns; the per-resource observations decide.

aif93 worker 2688 (2026-11-30): all three phase observations passed and all 13 steps succeeded, then the final check
stopped with native-foundry-final-instance-changed. A read-only replay right after matched every one of the 1,352
per-resource observations exactly (nothing added, removed or changed); only the closure hash, a digest over the whole
closure (lists, references, providers), differed from the project phase's. Standing rule (2026-10-30): hash comparisons
warn and a live check of the real resources decides. A changed or new resource still blocks.
"""
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
spec = importlib.util.spec_from_file_location("factory_lifecycle_closure_hash_drift",
                                              ROOT / "bootstrap/lib/factory_lifecycle.py")
fl = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fl)
SOURCE = (ROOT / "bootstrap/lib/factory_lifecycle.py").read_text(encoding="utf-8")

GROUP = "/subscriptions/bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb/resourcegroups/project-rg"
ACCOUNT = GROUP + "/providers/microsoft.cognitiveservices/accounts/foundry"
NEW = GROUP + "/providers/microsoft.storage/storageaccounts/new"
DOCUMENT = {"locks": {"scopes": [GROUP]}, "deployment": {}}
HASH = "a" * 64


def closure(resources, listing="unreadable-incomplete-child-inventory"):
    return {"groups": {}, "resources": {key: {"body_hash": value, "api_version": "2025-06-01"}
                                        for key, value in resources.items()},
            "references": {}, "providers": {}, "inline": {},
            "collections": {ACCOUNT + "/networksecurityperimeterassociationproxies":
                            {"ids": [], "items": [], "unsupported": listing}}}


class Cloud:
    def arm(self, method, path, api_version, allowed=(200,)):
        return 404, {}, None


@pytest.fixture
def live(monkeypatch):
    reads = []
    monkeypatch.setattr(fl, "collect_resource_closure", lambda cloud, scopes, versions=None: (reads[-1], None))
    monkeypatch.setattr(fl, "foundry_closure_versions", lambda *args: {})
    monkeypatch.setattr(fl, "verify_foundry_observation_rows", lambda document, observed: None)
    return reads


def recorded():
    return {ACCOUNT: {"body_hash": HASH, "api_version": "2025-06-01"}}


def drift_events(capsys):
    return [json.loads(line) for line in capsys.readouterr().err.splitlines()
            if '"foundry-closure-hash-drift"' in line]


def test_closure_hash_drift_with_every_observation_unchanged_warns_and_passes(live, capsys):
    earlier = closure({ACCOUNT: HASH})
    live.append(closure({ACCOUNT: HASH}, listing="unreadable-invalid-remote-json"))
    assert fl.foundry_closure_hash(earlier) != fl.foundry_closure_hash(live[-1])
    fl.verify_foundry_live_inventory(Cloud(), type("Locks", (), {"assert_held": lambda self: None})(), DOCUMENT,
                                     recorded(), closure_hash=fl.foundry_closure_hash(earlier))
    [event] = drift_events(capsys)
    assert event["where"] == "live-inventory" and event["recorded"] == fl.foundry_closure_hash(earlier)
    assert event["current"] == fl.foundry_closure_hash(live[-1]) and "collections" in event["sections"]


@pytest.mark.parametrize("change", ["changed", "added"])
def test_a_changed_or_new_resource_still_blocks(live, change):
    earlier = closure({ACCOUNT: HASH})
    live.append(closure({ACCOUNT: "b" * 64} if change == "changed" else {ACCOUNT: HASH, NEW: HASH}))
    with pytest.raises(fl.Blocked, match="native-foundry-phase-instance-changed"):
        fl.verify_foundry_live_inventory(Cloud(), type("Locks", (), {"assert_held": lambda self: None})(), DOCUMENT,
                                         recorded(), closure_hash=fl.foundry_closure_hash(earlier))


def test_the_final_check_and_the_receipt_check_block_on_observations_and_only_warn_on_the_closure_hash():
    assert ('require(foundry_observations_match(foundry_inventory_observations(document, closure, bodies), '
            'last["resources"]),\n                    "native-foundry-final-instance-changed")') in SOURCE.replace("\r\n", "\n")
    assert 'foundry_closure_drift(closure, last["closure_hash"], "final")' in SOURCE
    assert 'foundry_closure_drift(closure, last["closure_hash"], "receipt")' in SOURCE
    assert "foundry_closure_hash(closure) == last[\"closure_hash\"]" not in SOURCE
