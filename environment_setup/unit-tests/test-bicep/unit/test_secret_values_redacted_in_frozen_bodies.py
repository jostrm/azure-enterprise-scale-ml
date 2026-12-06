"""Offline: a frozen deletion keeps no secret-looking value from a live ARM body, and still compares that value.

aif-159 run 2750 (2026-12-02, Scenario 4, delete project002 with its Key Vault and resource group): Prepare stopped with
secret-material-in-durable-state. The selective project deletion freezes every body of the project group into the
reviewed document, and the project's Application Insights component returns properties.ConnectionString
(InstrumentationKey=...;IngestionEndpoint=...). A secret-named value in a live body is now kept as a digest
("redacted-sha256:<hex>"): the fingerprint of the raw and the redacted body is the same, so a changed value still
changes the fingerprint and execution still compares the live body with the reviewed one.
"""
import json

import pytest

from .test_factory_lifecycle import fl, no_real_services, workspace  # noqa: F401  (fixtures)
from .test_selective_project_deletion import GROUP, RESOURCE, VAULT, ProjectCloud, prepared, tagged, OWNER
from .test_factory_lifecycle import ROOT

import importlib
import sys

sys.path.insert(0, str(ROOT / "bootstrap" / "lib"))
adapters = importlib.import_module("pipeline_lifecycle_adapters")

CONNECTION = ("InstrumentationKey=7c8a049b-0000-4acc-ae00-000000000000;IngestionEndpoint=https://swedencentral-0"
              ".in.applicationinsights.azure.com/;ApplicationId=11111111-2222-3333-4444-555555555555")
INSIGHTS = GROUP + "/providers/Microsoft.Insights/components/ai-prj002"


def insights(connection=CONNECTION):
    return {"id": INSIGHTS, "name": "ai-prj002", "type": "microsoft.insights/components", "location": "swedencentral",
            "tags": {fl.TAG_KEYS[key]: value for key, value in OWNER.items()},
            "properties": {"ApplicationId": "ai-prj002", "ConnectionString": connection, "Flow_Type": "Bluefield"}}


def test_a_redacted_body_keeps_its_fingerprint_and_holds_no_secret():
    redacted = fl.redact_secret_values(insights())
    assert CONNECTION not in json.dumps(redacted)
    assert redacted["properties"]["ConnectionString"].startswith("redacted-sha256:")
    assert fl.resource_digest(redacted) == fl.resource_digest(insights())
    assert fl.redact_secret_values(redacted) == redacted
    adapters.no_secret_material(redacted)


def test_a_changed_secret_value_still_changes_the_fingerprint():
    assert fl.resource_digest(insights(CONNECTION.replace("7c8a", "9d9d"))) != fl.resource_digest(insights())


def test_a_body_without_secret_values_is_unchanged():
    body = tagged(VAULT, "Microsoft.KeyVault/vaults", OWNER, {"enableRbacAuthorization": True})
    assert fl.redact_secret_values(body) == body


def test_the_factory_deletion_manifest_bodies_are_redacted():
    bodies = fl.factory_deletion_module().manifest_bodies({INSIGHTS.lower(): insights()})
    assert CONNECTION not in json.dumps(bodies)
    assert fl.resource_digest(bodies[INSIGHTS.lower()]) == fl.resource_digest(insights())


class InsightsCloud(ProjectCloud):
    def __init__(self):
        super().__init__()
        self.bodies[RESOURCE.lower()]["properties"]["ConnectionString"] = CONNECTION
        self.bodies[VAULT.lower()]["properties"]["ConnectionString"] = CONNECTION


@pytest.mark.parametrize("group", (False, True))
def test_a_frozen_project_deletion_holds_no_secret_and_still_executes(workspace, monkeypatch, group):
    document, cloud = prepared(False, group, cloud_class=InsightsCloud)
    assert CONNECTION not in json.dumps(document)
    adapters.no_secret_material(document)
    source = workspace / "source"
    source.mkdir()
    monkeypatch.setattr(fl, "verify_source", lambda *args: source)
    run = workspace / "execution"
    result = fl.execute(document, source, run, run / "receipt.json", cloud=cloud)
    assert result["status"] == "succeeded", result
    assert CONNECTION not in (run / "receipt.json").read_text()


def test_a_changed_secret_value_on_a_retained_resource_still_blocks(workspace, monkeypatch):
    document, cloud = prepared(False, False, cloud_class=InsightsCloud)
    cloud.bodies[VAULT.lower()]["properties"]["ConnectionString"] = CONNECTION.replace("7c8a", "9d9d")
    source = workspace / "source"
    source.mkdir()
    monkeypatch.setattr(fl, "verify_source", lambda *args: source)
    run = workspace / "execution"
    result = fl.execute(document, source, run, run / "receipt.json", cloud=cloud)
    assert result["status"] != "succeeded" and not cloud.deleted, result


def test_a_refused_secret_names_its_path_and_never_its_value(capsys):
    # aif-159 run 2752 (2026-12-03): Prepare stopped with secret-material-in-durable-state after 521b8a59 and the live
    # closure read from the laptop held no secret-looking value. The refusal names where it found one, never the value.
    document = {"deletion": {"bodies": {INSIGHTS.lower(): {"properties": {"Settings": [{"SasUrl": "https://x/?sig=abc"}],
                                                                           "AdminPassword": "hunter2-value"}}}}}
    for value, last in ((document, "SasUrl"),
                        ({"a": [{"b": "x;AccountKey=abc-value"}]}, "b")):
        with pytest.raises(Exception, match="secret-material-in-durable-state"):
            adapters.no_secret_material(value)
        event = json.loads(capsys.readouterr().err.strip().splitlines()[-1])
        assert event["event"] == "secret-material-in-durable-state" and event["path"][-1] == last, event
        assert "value" not in json.dumps(event) and "abc" not in json.dumps(event), event
