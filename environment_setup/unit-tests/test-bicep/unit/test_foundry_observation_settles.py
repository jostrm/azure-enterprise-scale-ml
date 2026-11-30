"""Offline: a Foundry phase observation that finds the inventory unsettled reads it again before it blocks.

aif91 worker 2674 (2026-11-30): every step of the project phase succeeded by 12:40 UTC, but Azure was still finishing
asynchronous updates of the Foundry project and of an endpoint NIC at 12:42-12:43 while the phase took its inventory,
and the worker stopped with native-foundry-phase-observation-incomplete without naming a resource. The same check
passed on the live closure an hour later (1,352 resources, none missing, none unexplained). An incomplete inventory is
now read again (a failure backoff, never an idle wait), every gap is logged by id, and the last attempt still blocks.
"""
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
spec = importlib.util.spec_from_file_location("factory_lifecycle_observation_settles",
                                              ROOT / "bootstrap/lib/factory_lifecycle.py")
fl = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fl)

GROUP = "/subscriptions/bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb/resourcegroups/project-rg"
ACCOUNT = GROUP + "/providers/microsoft.cognitiveservices/accounts/foundry"
PROJECT = ACCOUNT + "/projects/project"
HOST = PROJECT + "/capabilityhosts/host"
STRAY = GROUP + "/providers/microsoft.storage/storageaccounts/stray"
PHASE = {"id": "foundry-project-phase", "step_ids": ["step-09"],
         "changes": [{"resource_id": key, "change_type": "Create"} for key in (PROJECT, HOST)]}
DOCUMENT = {"locks": {"scopes": [GROUP]}, "deployment": {}}


def closure_of(*keys):
    resources = {key: {"api_version": "2025-06-01"} for key in keys}
    collections = {(PROJECT + "/capabilityhosts"): {"ids": [HOST] if HOST in keys else [], "items": [],
                                                    "unsupported": None if HOST in keys
                                                    else "unreadable-remote-request-failed"}}
    return {"groups": [GROUP], "resources": resources, "references": {}, "collections": collections}


@pytest.fixture
def cloud(monkeypatch):
    reads = []

    def collect(_cloud, scopes, versions=None):
        closure = reads[len(collect.calls)] if len(collect.calls) < len(reads) else reads[-1]
        collect.calls.append(scopes)
        return closure, {key: {"id": key, "properties": {}} for key in closure["resources"]}
    collect.calls = []
    monkeypatch.setattr(fl, "collect_resource_closure", collect)
    monkeypatch.setattr(fl, "foundry_readiness_observations", lambda document, receipt: {})
    monkeypatch.setattr(fl, "foundry_closure_versions", lambda *args: {})
    monkeypatch.setattr(fl, "foundry_inventory_observations",
                        lambda document, closure, bodies: {key: {} for key in closure["resources"]})
    monkeypatch.setattr(fl, "foundry_side_resources", lambda *args: {})
    monkeypatch.setattr(fl, "verify_bootstrap_final_closure", lambda *args: None)
    return reads, collect.calls


def observe(sleep):
    return fl.observe_foundry_phase(object(), DOCUMENT, PHASE, PHASE["changes"], {}, {"deployments": []}, sleep)


def events(capsys):
    return [json.loads(line) for line in capsys.readouterr().err.splitlines()
            if '"foundry-phase-observation-unsettled"' in line]


def test_an_unsettled_inventory_is_read_again_and_then_observed(cloud, capsys):
    reads, calls = cloud
    reads.extend([closure_of(PROJECT), closure_of(PROJECT, HOST)])
    waits = []
    observation = observe(waits.append)
    assert len(calls) == 2 and waits == [fl.FOUNDRY_OBSERVATION_RETRY_SECONDS]
    assert HOST in observation["resources"] and PROJECT in observation["resources"]
    [event] = events(capsys)
    assert event["attempt"] == 1 and event["missing"] == [HOST] and event["unexplained"] == []
    assert event["unreadable_lists"] == [PROJECT + "/capabilityhosts"]


def test_a_settled_inventory_is_observed_at_once(cloud, capsys):
    reads, calls = cloud
    reads.append(closure_of(PROJECT, HOST))
    waits = []
    observe(waits.append)
    assert len(calls) == 1 and waits == [] and events(capsys) == []


def test_an_inventory_that_never_settles_still_blocks_and_names_the_ids(cloud, capsys):
    reads, calls = cloud
    reads.append(closure_of(PROJECT, HOST, STRAY))
    waits = []
    with pytest.raises(fl.Blocked, match="native-foundry-phase-observation-incomplete"):
        observe(waits.append)
    assert len(calls) == fl.FOUNDRY_OBSERVATION_ATTEMPTS
    assert len(waits) == fl.FOUNDRY_OBSERVATION_ATTEMPTS - 1
    logged = events(capsys)
    assert [event["attempt"] for event in logged] == list(range(1, fl.FOUNDRY_OBSERVATION_ATTEMPTS + 1))
    assert all(event["unexplained"] == [STRAY] and event["missing"] == [] for event in logged)


def test_the_phase_runner_passes_its_backoff_sleep_to_the_observation():
    source = (ROOT / "bootstrap/lib/factory_lifecycle.py").read_text(encoding="utf-8")
    assert "observe_foundry_phase(cloud, document, phase, current, observations, receipt, sleep)" in source
