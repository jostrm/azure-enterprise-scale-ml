"""Offline: a large provider state is stored compressed so its write fits the Azure DevOps push limit.

aif-162 run 2715 (2026-12-02): the project worker 2716 succeeded and left a 20.2 MB plain state.json (two copies of
its 5.8 MB worker receipt, two plans and snapshots). The Execute job's next state write was refused with HTTP 400:
Azure DevOps rejects any push request above 26,214,400 bytes ("The maximum request size of 26214400 bytes was
exceeded", probed on a scratch branch the same day: 25 MiB accepted, 26 MiB refused). A state above
COMPRESS_ABOVE_BYTES is now stored as a zlib+base64 envelope (that state shrinks to 2.2 MB); smaller states stay plain
JSON, and every reader accepts both forms, including the plain large states already stored.
"""
import base64
import copy
import json
import zlib

import pytest

from .test_single_writer_coordination import lifecycle_setup, ps, fl


def arm_like_records(megabytes):
    """ARM-shaped closure records, about `megabytes` of canonical JSON (distinct ids, repeated shape)."""
    records, index, size = {}, 0, 0
    while size < megabytes * 1024 * 1024:
        key = "runs/%05d.worker.json" % index
        records[key] = {"foundry_final_closure": [{
            "id": "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/aif62-esml-project001-rg"
                  "/providers/Microsoft.Network/privateEndpoints/pe-%05d-%03d" % (index, item),
            "properties": {"provisioningState": "Succeeded", "privateLinkServiceConnections": [{
                "name": "plsc-%05d-%03d" % (index, item), "groupIds": ["blob"],
                "privateLinkServiceConnectionState": {"status": "Approved", "actionsRequired": "None"}}],
                "customDnsConfigs": [{"fqdn": "sa%05d.blob.core.windows.net" % index,
                                      "ipAddresses": ["10.213.%d.%d" % (index % 250, item % 250)]}]},
            "tags": {"aifactory-run": "run-%05d" % index}} for item in range(40)]}
        size += len(ps.canonical({key: records[key]}))
        index += 1
    return records


def write(kind, records):
    document, provider, cloud = lifecycle_setup(kind)
    store = ps.ProviderState(cloud, document["route"], fl.Blocked)
    head, value = store.read()
    value = copy.deepcopy(value)
    value["records"] = records
    store.replace(head, value)
    return provider, store, value


def push_bytes(provider):
    return [len(ps.canonical(body)) for method, path, body in provider.calls if method == "POST" and "/pushes" in path]


@pytest.mark.parametrize("kind", ["gha", "ado"])
def test_a_state_above_the_azure_devops_push_limit_is_written_compressed_and_read_back_exactly(kind):
    records = arm_like_records(27)
    assert len(ps.canonical(records)) > ps.ADO_PUSH_MAX_BYTES
    provider, store, value = write(kind, records)
    stored = provider.state()
    assert set(stored) == {"schema", "encoding", "state"} and stored["encoding"] == "zlib+base64"
    assert len(ps.canonical(stored)) < ps.ADO_PUSH_MAX_BYTES // 4
    if kind == "ado":
        [size] = push_bytes(provider)
        assert size <= ps.ADO_PUSH_MAX_BYTES
    assert store.read()[1] == value


@pytest.mark.parametrize("kind", ["gha", "ado"])
def test_a_small_state_stays_plain_readable_json(kind):
    provider, store, value = write(kind, {"runs/small.json": {"status": "completed"}})
    assert provider.state() == value
    assert store.read()[1] == value


@pytest.mark.parametrize("kind", ["gha", "ado"])
def test_a_plain_large_state_already_stored_is_read_and_then_rewritten_compressed(kind):
    document, provider, cloud = lifecycle_setup(kind)
    _, legacy = ps.ProviderState(cloud, document["route"], fl.Blocked).read()
    legacy = copy.deepcopy(legacy)
    legacy["records"] = arm_like_records(ps.COMPRESS_ABOVE_BYTES // (1024 * 1024) + 2)
    provider.set_state(legacy)
    store = ps.ProviderState(cloud, document["route"], fl.Blocked)
    head, value = store.read()
    assert value == legacy
    value["active"] = {"kind": "run", "run_id": "next"}
    store.replace(head, value)
    assert provider.state()["encoding"] == "zlib+base64" and store.read()[1] == value


def envelope(raw, **overrides):
    return {"schema": 1, "encoding": "zlib+base64", "state": base64.b64encode(zlib.compress(raw)).decode()} | overrides


@pytest.mark.parametrize("kind", ["gha", "ado"])
@pytest.mark.parametrize("broken", [
    {"encoding": "gzip"}, {"schema": 2}, {"state": "not base64!"},
    {"state": base64.b64encode(b"not zlib").decode()},
    {"state": base64.b64encode(zlib.compress(b'{"schema":1}')[:-4]).decode()},
    {"state": base64.b64encode(zlib.compress(b"[1, 2]")).decode()},
    {"state": base64.b64encode(zlib.compress(b'{"a":1,"a":2}')).decode()}])
def test_a_broken_envelope_blocks_the_read(kind, broken):
    document, provider, cloud = lifecycle_setup(kind)
    _, value = ps.ProviderState(cloud, document["route"], fl.Blocked).read()
    provider.set_state(envelope(ps.canonical(value), **broken))
    with pytest.raises(fl.Blocked, match="^single-writer-state-(encoding|json|duplicate-key|invalid)"):
        ps.ProviderState(cloud, document["route"], fl.Blocked).read()


@pytest.mark.parametrize("kind", ["gha", "ado"])
def test_an_envelope_that_inflates_beyond_the_state_bound_blocks(kind, monkeypatch):
    document, provider, cloud = lifecycle_setup(kind)
    _, value = ps.ProviderState(cloud, document["route"], fl.Blocked).read()
    provider.set_state(envelope(ps.canonical(value)))
    monkeypatch.setattr(ps, "MAX_STATE_BYTES", len(ps.canonical(value)) - 1)
    with pytest.raises(fl.Blocked, match="^single-writer-state-too-large$"):
        ps.ProviderState(cloud, document["route"], fl.Blocked).read()


def test_an_azure_devops_push_above_the_limit_blocks_before_anything_is_sent(monkeypatch):
    document, provider, cloud = lifecycle_setup("ado")
    store = ps.ProviderState(cloud, document["route"], fl.Blocked)
    head, value = store.read()
    monkeypatch.setattr(ps, "ADO_PUSH_MAX_BYTES", len(ps.canonical(value)) // 2)
    before = len(provider.calls)
    with pytest.raises(fl.Blocked, match="^single-writer-state-too-large$"):
        store.replace(head, value | {"active": {"kind": "run", "run_id": "too-big"}})
    assert not [call for call in provider.calls[before:] if call[0] != "GET"]
    assert store.write_failed is False
