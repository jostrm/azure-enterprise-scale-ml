"""Offline: a Foundry phase preview that differs before any mutation is previewed again, and names what differed.

aif-158 worker run 2764 (2026-12-03, Scenario 1): the project deployment was reviewed at 09:25 UTC, and the worker's
pre-mutation re-preview (09:29-09:56 UTC) stopped with native-foundry-preview-changed, with no mutation started. A
read-only replay of the same cumulative previews from 10:05 to 10:50 UTC equalled the review row for row in all three
phases (169, 171 and 191 rows), so the difference was transient. A differing preview before any mutation is now previewed
again after a backoff, a bounded number of times; a difference that stays still blocks, and every differing preview
logs the rows that differ (resource ids, change types and hash prefixes, never bodies).
"""
import json
from unittest.mock import Mock

from .test_factory_lifecycle import fl, ROOT, no_real_services  # noqa: F401  (fixtures)
from .test_native_foundry_lifecycle import native_worker


def drifting(monkeypatch, cloud, differing_previews):
    """The first `differing_previews` pre-mutation Foundry phase previews report one row with another before_hash."""
    calls = {"pre": 0}
    phases = {phase["id"] for phase in cloud.document["deployment"]["foundry_lifecycle"]["phases"]}

    def preview(*args, **kwargs):
        changes = cloud.preview(*args, **kwargs)
        step = args[2] if len(args) > 2 else kwargs.get("step")
        if not cloud.executed and changes and (step or {}).get("id") in phases:
            calls["pre"] += 1
            if calls["pre"] <= differing_previews:
                changes = [dict(row) for row in changes]
                changes[0]["before_hash"] = "e" * 64
        return changes

    monkeypatch.setattr(fl, "evaluate_what_if", preview)
    return calls


def drift_events(capsys):
    events = []
    for line in capsys.readouterr().err.splitlines():
        if line.startswith("{") and '"foundry-preview-changed"' in line:
            events.append(json.loads(line))
    return events


def test_a_transient_preview_difference_before_any_mutation_is_previewed_again(monkeypatch, capsys):
    document, cloud, locks = native_worker(monkeypatch, injected=False)
    calls = drifting(monkeypatch, cloud, 1)
    sleep = Mock()
    result = fl.run_deployment_worker({"manifest": document, "lease_context": locks.held},
        ROOT, document["run_id"], document["manifest_hash"], cloud, sleep)
    assert result.get("error_code") is None, result.get("error_code")
    assert result["status"] == "succeeded", result
    phases = document["deployment"]["foundry_lifecycle"]["phases"]
    assert cloud.executed == [tuple(phase["step_ids"]) for phase in phases]
    previewed = [phase for phase in phases if phase["changes"]]  # the fake previews no rows for an empty phase
    assert calls["pre"] == len(previewed) + 1
    sleep.assert_any_call(fl.FOUNDRY_PREVIEW_RETRY_SECONDS)
    events = drift_events(capsys)
    assert len(events) == 1 and events[0]["phase"] == previewed[0]["id"] and events[0]["attempt"] == 1, events
    assert events[0]["differing_rows"] == 1 and events[0]["order_only"] is False
    row = events[0]["rows"][0]
    assert row["resource_id"] == previewed[0]["changes"][0]["resource_id"]
    assert row["reviewed"]["before_hash"] != row["live"]["before_hash"] == "e" * 12
    assert all(len(value) <= 12 for side in ("reviewed", "live") for key, value in row[side].items()
               if key.endswith("_hash") and value), row


def test_a_preview_difference_that_stays_still_blocks_before_any_mutation(monkeypatch, capsys):
    document, cloud, locks = native_worker(monkeypatch, injected=False)
    calls = drifting(monkeypatch, cloud, 10 ** 6)
    result = fl.run_deployment_worker({"manifest": document, "lease_context": locks.held},
        ROOT, document["run_id"], document["manifest_hash"], cloud, Mock())
    assert result["status"] == "reconciliation-required", result
    assert result["error_code"] == "native-foundry-preview-changed", result
    assert result["mutation_started"] is False and cloud.executed == []
    assert calls["pre"] == fl.FOUNDRY_PREVIEW_ATTEMPTS
    assert [event["attempt"] for event in drift_events(capsys)] == list(range(1, fl.FOUNDRY_PREVIEW_ATTEMPTS + 1))
