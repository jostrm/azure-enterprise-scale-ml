"""Offline: a large single-writer state is stored as an xz+base64 envelope; zlib envelopes already stored still read.

aif-156 (2026-12-07, video 11 Scenario 6, after run 2833): state.json was a 23.7 MB zlib+base64 envelope of 323 MB
canonical JSON, 2.5 MB below the Azure DevOps push limit, and the next recovery plus continuation adds about 3.5 MB.
Each lifecycle record holds its 5.8 MB worker receipt four times (observation and receipt, native and worker), megabytes
apart, beyond zlib's 32 KB window. LZMA2 (preset 1, 16 MiB dictionary) finds those copies: the same state stores as
2.95 MB in 8.5 s, against 9.5 s for zlib level 9, with about 120 MB of compressor memory on the 8 GB runner.
"""
import base64
import copy
import lzma
import zlib

import pytest

from .test_provider_state_compression import arm_like_records, write
from .test_single_writer_coordination import lifecycle_setup, ps, fl


def repeated_receipts(megabytes, copies):
    """Records that each repeat one worker receipt, as lifecycle records do (distinct ids, megabytes apart)."""
    receipt = arm_like_records(megabytes)
    return {"pipeline-lifecycle/%02d.json" % index: {"observation": {"worker": receipt}, "receipt": {"worker": receipt}}
            for index in range(copies)}


def zlib_envelope(raw):
    return {"schema": 1, "encoding": "zlib+base64", "state": base64.b64encode(zlib.compress(raw, 9)).decode()}


def xz_envelope(data, **overrides):
    return {"schema": 1, "encoding": "xz+base64", "state": base64.b64encode(data).decode()} | overrides


@pytest.mark.parametrize("kind", ["gha", "ado"])
def test_a_large_state_is_written_as_xz_and_read_back_exactly(kind):
    records = repeated_receipts(3, 2)
    provider, store, value = write(kind, records)
    stored = provider.state()
    assert set(stored) == {"schema", "encoding", "state"} and stored["encoding"] == "xz+base64"
    assert store.read()[1] == value
    # The repeated receipts cost about one copy, where zlib pays for every copy.
    assert len(ps.canonical(stored)) * 3 < len(ps.canonical(zlib_envelope(ps.canonical(value))))


@pytest.mark.parametrize("kind", ["gha", "ado"])
def test_a_zlib_envelope_already_stored_is_read_and_then_rewritten_as_xz(kind):
    document, provider, cloud = lifecycle_setup(kind)
    _, legacy = ps.ProviderState(cloud, document["route"], fl.Blocked).read()
    legacy = copy.deepcopy(legacy)
    legacy["records"] = arm_like_records(ps.COMPRESS_ABOVE_BYTES // (1024 * 1024) + 2)
    provider.set_state(zlib_envelope(ps.canonical(legacy)))
    store = ps.ProviderState(cloud, document["route"], fl.Blocked)
    head, value = store.read()
    assert value == legacy
    value["active"] = {"kind": "run", "run_id": "next"}
    store.replace(head, value)
    assert provider.state()["encoding"] == "xz+base64" and store.read()[1] == value


def stream(raw):
    return lzma.compress(raw, format=lzma.FORMAT_XZ, filters=list(ps.XZ_FILTERS))


@pytest.mark.parametrize("kind", ["gha", "ado"])
@pytest.mark.parametrize("broken", ["truncated", "trailing", "not-xz", "raw-lzma", "not-json", "duplicate-key", "array"])
def test_a_broken_xz_envelope_blocks_the_read(kind, broken):
    document, provider, cloud = lifecycle_setup(kind)
    _, value = ps.ProviderState(cloud, document["route"], fl.Blocked).read()
    raw = ps.canonical(value)
    data = {"truncated": stream(raw)[:-6], "trailing": stream(raw) + b"tail", "not-xz": zlib.compress(raw),
            "raw-lzma": lzma.compress(raw, format=lzma.FORMAT_ALONE), "not-json": stream(b"{not json"),
            "duplicate-key": stream(b'{"a":1,"a":2}'), "array": stream(b"[1, 2]")}[broken]
    provider.set_state(xz_envelope(data))
    with pytest.raises(fl.Blocked, match="^single-writer-state-(encoding|json|duplicate-key|invalid)"):
        ps.ProviderState(cloud, document["route"], fl.Blocked).read()


@pytest.mark.parametrize("kind", ["gha", "ado"])
def test_an_xz_envelope_that_inflates_beyond_the_state_bound_blocks(kind, monkeypatch):
    document, provider, cloud = lifecycle_setup(kind)
    _, value = ps.ProviderState(cloud, document["route"], fl.Blocked).read()
    provider.set_state(xz_envelope(stream(ps.canonical(value))))
    monkeypatch.setattr(ps, "MAX_STATE_BYTES", len(ps.canonical(value)) - 1)
    with pytest.raises(fl.Blocked, match="^single-writer-state-too-large$"):
        ps.ProviderState(cloud, document["route"], fl.Blocked).read()


def test_the_compressor_stays_small_enough_for_the_shared_runner():
    [lzma2] = ps.XZ_FILTERS
    assert lzma2["id"] == lzma.FILTER_LZMA2 and lzma2["dict_size"] <= 16 * 1024 * 1024
    assert ps.XZ_MEMLIMIT >= lzma2["dict_size"] * 2
