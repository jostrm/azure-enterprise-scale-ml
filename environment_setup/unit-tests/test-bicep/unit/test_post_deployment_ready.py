"""Offline: the worker's post-deployment walk reads provisioningState case-insensitively.

aif89 rehearsal (2026-11-30): after the Foundry project phase every one of 1,350 resources was owned, but the AI
Search service answers provisioningState "succeeded" (lower case, as the Search API spells it), and the walk only
accepted None or "Succeeded", so it would stop a finished deployment with post-deployment-resource-not-ready.
"""
import importlib.util
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[4]
spec = importlib.util.spec_from_file_location("factory_lifecycle_post_deployment_ready",
                                              ROOT / "bootstrap/lib/factory_lifecycle.py")
fl = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fl)


@pytest.mark.parametrize("body", [{}, {"properties": None}, {"properties": {}},
                                  {"properties": {"provisioningState": "Succeeded"}},
                                  {"properties": {"provisioningState": "succeeded"}}])
def test_a_succeeded_or_stateless_resource_is_ready(body):
    assert fl.resource_provisioned(body)


@pytest.mark.parametrize("state", ["Updating", "provisioning", "failed", "Canceled", ""])
def test_any_other_provisioning_state_is_not_ready(state):
    assert not fl.resource_provisioned({"properties": {"provisioningState": state}})


def test_the_post_deployment_walk_uses_the_case_insensitive_check():
    source = (ROOT / "bootstrap/lib/factory_lifecycle.py").read_text(encoding="utf-8")
    walk = source[source.index('"post-deployment-resource-ownership-unverified"'):
                  source.index('"post-deployment-resource-not-ready"')]
    assert "require(resource_provisioned(body)," in walk
