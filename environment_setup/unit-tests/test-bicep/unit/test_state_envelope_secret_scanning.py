"""Offline: the xz+base64 state envelope never carries text that a push-protection secret rule matches.

aif-156 (2026-12-09, video 11 Scenario 6, recovery runs 2862 and 2864): Azure DevOps push protection refused the
single-writer state push with VS403654 "contains one or more secrets": state.json(1,797484-797523) SEC101/003
GoogleApiKey. The 4.3 MB envelope is base64 of compressed bytes, random text in which "AIza" plus 35 characters of
[0-9A-Za-z_-] appears about once in twelve pushes. The encoder now re-packs with another LZMA2 literal-context setting
(any xz reader decodes it) until the text matches no such rule. The reader and its git blob check are unchanged.
"""
import base64
import lzma

from .test_single_writer_coordination import ps

RAW = b'{"records":{"a":"' + b"x" * 4096 + b'"}}'
FAKE_KEY_TEXT = "AIza" + "b" * 36  # 40 base64 characters: decodes to 30 bytes and re-encodes to the same text


def envelope_bytes(stored):
    value = ps.json.loads(stored)
    assert set(value) == {"schema", "encoding", "state"} and value["encoding"] == "xz+base64"
    return value["state"]


def test_a_clean_envelope_is_packed_once_with_the_reviewed_filters(monkeypatch):
    monkeypatch.setattr(ps, "COMPRESS_ABOVE_BYTES", 0)
    calls = []
    real = lzma.compress

    def compress(data, **kwargs):
        calls.append(kwargs["filters"])
        return real(data, **kwargs)

    monkeypatch.setattr(ps.lzma, "compress", compress)
    text = envelope_bytes(ps.pack(RAW))
    assert calls == [[dict(item) for item in ps.XZ_FILTERS]]
    assert lzma.decompress(base64.b64decode(text)) == RAW


def test_an_envelope_matching_a_secret_rule_is_repacked_until_clean(monkeypatch):
    monkeypatch.setattr(ps, "COMPRESS_ABOVE_BYTES", 0)
    calls = []
    real = lzma.compress

    def compress(data, **kwargs):
        calls.append(kwargs["filters"])
        return base64.b64decode(FAKE_KEY_TEXT) if len(calls) == 1 else real(data, **kwargs)

    monkeypatch.setattr(ps.lzma, "compress", compress)
    assert ps.SECRET_SCANNER_RULES.search(FAKE_KEY_TEXT)
    text = envelope_bytes(ps.pack(RAW))
    assert not ps.SECRET_SCANNER_RULES.search(text)
    assert len(calls) == 2 and calls[1][0]["lc"] != calls[0][0].get("lc", 3)
    assert lzma.decompress(base64.b64decode(text)) == RAW


def test_the_rules_cover_the_refused_google_key_shape_and_aws_keys():
    assert ps.SECRET_SCANNER_RULES.search("xx" + "AIza" + "Ab0_-" * 7 + "yy")
    assert ps.SECRET_SCANNER_RULES.search("AKIA" + "ABCDEFGHIJ012345")
    assert not ps.SECRET_SCANNER_RULES.search("AIza" + "Ab0+/" * 7)
