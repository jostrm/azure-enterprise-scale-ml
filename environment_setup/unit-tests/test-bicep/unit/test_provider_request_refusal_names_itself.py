"""Offline: a refused provider request names itself on stderr before the run stops.

aif-156 (2026-12-08, video 11 Scenario 6, recovery run 2846): the Execute job of a retained-claim reconciliation
stopped with pipeline-provider-request-failed-400 and nothing else. The same step then succeeded in the finalizer
minutes later, but the log never said which Azure DevOps request was refused or why. A refused request now emits one
provider-request-refused event: method, host, path, status and the provider's own typeKey and message (bounded).
The token and the query string never appear.
"""

import importlib
import json
import sys
from types import SimpleNamespace

import pytest

from .test_factory_lifecycle import manifest, ROOT
from . import test_single_writer_coordination as native

sys.path.insert(0, str(ROOT / "bootstrap" / "lib"))

TOKEN = "seeded-provider-only-token"
REPOSITORY = "https://dev.azure.com/org/project/_git/repo"
PUSHES = "https://dev.azure.com/org/project/_apis/git/repositories/repo/pushes?api-version=7.1"


def ado_cloud(monkeypatch, status, body):
    module = importlib.import_module("pipeline_lifecycle_cloud")
    document = manifest()
    document["locks"]["coordination_mode"] = "single-writer"
    document["route"].update(kind="ado", repository=REPOSITORY)
    origin = {"provider": "ado", "repository": REPOSITORY, "run_id": "42", "attempt": 1, "commit": "b" * 40,
              "ref": "refs/heads/main"}
    monkeypatch.setenv("AIFACTORY_STATE_TOKEN", TOKEN)
    return module.PipelineCloud(document, origin, opener=SimpleNamespace(
        open=lambda request, **kwargs: native.te.Response(status, body)))


def events(err):
    return [json.loads(line) for line in err.splitlines() if line.startswith("{")]


def test_a_refused_push_names_the_request_and_the_provider_message(monkeypatch, capsys):
    cloud = ado_cloud(monkeypatch, 400, {"typeKey": "GitArgumentException", "message": "TF401000: refused push"})
    with pytest.raises(ValueError, match="^pipeline-provider-request-failed-400$"):
        cloud.state_request("ado", "POST", PUSHES, {"refUpdates": []}, (201,))
    captured = capsys.readouterr()
    assert events(captured.err) == [{
        "event": "provider-request-refused", "method": "POST", "host": "dev.azure.com",
        "path": "/org/project/_apis/git/repositories/repo/pushes", "status": 400,
        "type_key": "GitArgumentException", "message": "TF401000: refused push"}]
    assert TOKEN not in captured.err and "api-version" not in captured.err and not captured.out


def test_a_long_or_non_json_refusal_is_bounded(monkeypatch, capsys):
    cloud = ado_cloud(monkeypatch, 400, {"message": "x" * 5000})
    with pytest.raises(ValueError, match="^pipeline-provider-request-failed-400$"):
        cloud.state_request("ado", "POST", PUSHES, {"refUpdates": []}, (201,))
    [event] = events(capsys.readouterr().err)
    assert len(event["message"]) == 300 and event["type_key"] is None


def test_an_allowed_answer_emits_nothing(monkeypatch, capsys):
    cloud = ado_cloud(monkeypatch, 201, {"refUpdates": []})
    assert cloud.state_request("ado", "POST", PUSHES, {"refUpdates": []}, (201,))[0] == 201
    captured = capsys.readouterr()
    assert not captured.out and not captured.err
