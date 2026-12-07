"""Offline: the single-writer state is never written larger than its readers accept.

aif-156 run 2826 (2026-12-07, Scenario 6 recovery): Prepare stored its reconciliation operation (a 19.5 MB plan) and
pushed state.json as a 20,170,968-byte zlib+base64 envelope, well inside the Azure DevOps push limit. The same job's
next read refused it with single-writer-state-too-large: the envelope inflates to 269,778,194 bytes, above the
256 MiB read bound. The writer bounded only the stored bytes, so it left a state that no run could read again.

Two rules follow. The writer refuses, before anything is sent, a state whose canonical JSON exceeds the read bound.
The read bound is set above anything an Azure DevOps push can carry at the compression ratio seen live, so the push
limit, not the read bound, is what stops a growing state.
"""
import copy

import pytest

from .test_single_writer_coordination import lifecycle_setup, ps, fl

# aif-156 run 2826, state commit 7180fdf9: stored envelope bytes and inflated canonical bytes.
LIVE_STORED_BYTES = 20170968
LIVE_INFLATED_BYTES = 269778194


def grown(value, size):
    value = copy.deepcopy(value)
    value["records"]["pipeline-lifecycle/grown.json"] = {"plan": "x" * size}
    return value


@pytest.mark.parametrize("kind", ["gha", "ado"])
@pytest.mark.parametrize("compress_above", [0, 1 << 30], ids=["envelope", "plain"])
def test_the_writer_refuses_a_state_its_readers_would_refuse(kind, compress_above, monkeypatch):
    document, provider, cloud = lifecycle_setup(kind)
    store = ps.ProviderState(cloud, document["route"], fl.Blocked)
    head, value = store.read()
    bigger = grown(value, 4096)
    monkeypatch.setattr(ps, "COMPRESS_ABOVE_BYTES", compress_above)
    monkeypatch.setattr(ps, "MAX_STATE_BYTES", len(ps.canonical(bigger)) - 1)
    before = len(provider.calls)
    with pytest.raises(fl.Blocked, match="^single-writer-state-too-large$"):
        store.replace(head, bigger)
    assert not [call for call in provider.calls[before:] if call[0] != "GET"]
    assert store.write_failed is False


@pytest.mark.parametrize("kind", ["gha", "ado"])
def test_a_state_at_the_read_bound_is_written_and_read_back(kind, monkeypatch):
    document, provider, cloud = lifecycle_setup(kind)
    store = ps.ProviderState(cloud, document["route"], fl.Blocked)
    head, value = store.read()
    bigger = grown(value, 4096)
    monkeypatch.setattr(ps, "COMPRESS_ABOVE_BYTES", 0)
    monkeypatch.setattr(ps, "MAX_STATE_BYTES", len(ps.canonical(bigger)))
    store.replace(head, bigger)
    _, again = ps.ProviderState(cloud, document["route"], fl.Blocked).read()
    assert again == bigger


def test_the_read_bound_holds_every_state_an_azure_devops_push_can_carry_at_the_live_ratio():
    ratio = LIVE_INFLATED_BYTES / LIVE_STORED_BYTES
    assert ps.MAX_STATE_BYTES > LIVE_INFLATED_BYTES
    assert ps.MAX_STATE_BYTES >= int(ps.ADO_PUSH_MAX_BYTES * ratio), (
        "a state the push limit still accepts would be refused by every reader")
