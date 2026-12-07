"""Bug #16 part 3: a recovery may run newer purple code than the stuck run (a descendant source_commit).

A product-bug stop is fixed on purple main; the recovery then runs that fix. Its request may differ from
the stuck request ONLY in source_commit (the consumer commit already may), the new purple commit must
descend from the stuck one (GitHub compare, like the consumer commit), the reconciliation stays bound to
the stuck operation's frozen snapshot, and the residual plans from the new commit. The descent proof is
part of the reviewed recovery plan and of the reconciliation audit.
"""

import copy
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from .test_pipeline_lifecycle_reconciliation import acquire_and_execute, fixture, reconciliation  # noqa: F401
from .test_factory_lifecycle import seal, workspace  # noqa: F401 (fixture)

NEW = "f00d" * 10
SOURCE_API = "https://api.github.com/repos/jostrm/azure-enterprise-scale-ml"


@pytest.fixture(autouse=True)
def forbid_network(monkeypatch):
    import socket
    monkeypatch.setattr(socket.socket, "connect", lambda *_: pytest.fail("Live call forbidden"))


class Compare:
    """GitHub compare answers for the purple source repository; anything else fails the test."""

    def __init__(self, outcome="ahead"):
        self.outcome, self.calls = outcome, []

    def request(self, method, url, body=None, raw=False):
        from pipeline_dispatch import DispatchError
        assert method == "GET" and body is None and url.startswith(SOURCE_API + "/compare/")
        self.calls.append(url)
        base, head = url.rsplit("/", 1)[1].split("...")
        if self.outcome == "error":
            raise DispatchError("provider-http-error-404")
        return 200, {}, {
            "ahead": {"status": "ahead", "ahead_by": 3, "behind_by": 0, "merge_base_commit": {"sha": base}},
            "diverged": {"status": "diverged", "ahead_by": 3, "behind_by": 2, "merge_base_commit": {"sha": "9" * 40}},
            "behind": {"status": "behind", "ahead_by": 0, "behind_by": 3, "merge_base_commit": {"sha": head}},
            "unknown": {"message": "Not Found"}}[self.outcome]


def newer(snapshot, commit=NEW):
    from pipeline_lifecycle_recovery import rebind_source
    return rebind_source(snapshot, commit)


def engine_case(module, monkeypatch, scenario, provider_kind, compare):
    """The shared-service recovery of test_pipeline_lifecycle_recovery, with the purple descent port installed."""
    import pipeline_provider
    from pipeline_lifecycle import LifecycleService
    from pipeline_lifecycle_adapters import RepositoryJournal
    from pipeline_lifecycle_admission import NativeAdmission
    from . import test_pipeline_lifecycle_reconciliation as fixtures
    original = fixtures.scoped_manifest

    def credential_free_manifest(*args, **kwargs):
        manifest, templates = original(*args, **kwargs)
        for section in ("dev", "stage_prod"):
            if section in manifest["config"]:
                manifest["config"][section]["servicePrincipalSecret"] = ""
        manifest["deployment"]["configuration_hash"] = fixtures.fl.digest(manifest["config"])
        seal(manifest)
        return manifest, templates
    monkeypatch.setattr(fixtures, "scoped_manifest", credential_free_manifest)
    helper, provider, data, prior, _, _, _, _, cloud, review, _ = fixture(module, scenario, provider_kind)
    review.get.return_value = {"id": 43, "run_attempt": 1, "head_sha": prior["plan"]["origin"]["commit"],
                              "sourceVersion": prior["plan"]["origin"]["commit"], "status": "in_progress"}
    planner = Mock()

    def prepare(value, previous, operation_id, **kwargs):
        stage = helper.prepare(value, previous, operation_id)
        return {"stages": [stage], "origin": review.origin(value), "continuation_required": True}
    planner.prepare_recovery.side_effect = prepare
    admission = NativeAdmission(provider, review, helper, reconciliation=helper)
    helper.admission = admission
    configuration = SimpleNamespace(
        prepare=lambda value: {"baseline": {"document": value["document"]}, "proposal": value["document"]},
        persist=admission.persist)
    engine = LifecycleService(
        store=RepositoryJournal(provider), planner=planner, executor=helper, admission=admission, review=review,
        configuration=configuration,
        source_descent=lambda old, new: pipeline_provider.source_descends_from(old, new, transport=compare))
    return engine, planner, provider, data, prior, cloud, review


@pytest.mark.parametrize("provider_kind", ["gha", "ado"])
@pytest.mark.parametrize("scenario", [3, 5, 6])
def test_recovery_accepts_only_a_newer_descendant_source_commit_and_records_the_proof(
        reconciliation, monkeypatch, provider_kind, scenario):
    from pipeline_lifecycle import digest
    compare = Compare("ahead")
    engine, planner, provider, data, prior, cloud, review = engine_case(
        reconciliation, monkeypatch, scenario, provider_kind, compare)
    old = data["source"]["commit"]
    assert old != NEW
    request = newer(data)
    prepared = engine.prepare_recovery(prior["operation_id"], request, prior["plan_hash"])
    advance = prepared["plan"]["source_advance"]
    assert advance["from"] == old and advance["to"] == NEW
    assert advance["proof"] == {"kind": "github-compare", "repository": "https://github.com/jostrm/azure-enterprise-scale-ml",
                                "base": old, "head": NEW, "status": "ahead", "ahead_by": 3, "behind_by": 0,
                                "merge_base": old}
    assert prepared["plan"]["review"]["source_advance"] == advance
    assert compare.calls == [f"{SOURCE_API}/compare/{old}...{NEW}"]
    # The reconciliation stays bound to the stuck operation's frozen snapshot (old commit) ...
    assert prepared["snapshot"] == data and prepared["snapshot_hash"] == prior["snapshot_hash"]
    # ... while the recovery's own request binding is the new request (the provider context digest).
    assert prepared["plan"]["input_snapshot_hash"] == digest(request)
    assert planner.prepare_recovery.call_args.kwargs["input_snapshot_hash"] == digest(request)
    from pipeline_lifecycle import PipelineError
    with pytest.raises(PipelineError, match="snapshot-changed"):
        engine.execute(prepared["operation_id"], data, prepared["plan_hash"])
    result = engine.execute(prepared["operation_id"], request, prepared["plan_hash"])
    assert result["status"] == "continuation-required"
    assert provider.value["active"] is None
    audit = provider.value["records"][prepared["plan"]["stages"][0]["reconciliation"]["audit_record"]]
    assert audit["plan_hash"] == prepared["plan_hash"] and audit["source_advance"] == advance
    review.verify_finalizer.return_value = {"operation_id": result["operation_id"], "plan_hash": result["plan_hash"]}
    finalized = engine.finalize(result["operation_id"], request, result["plan_hash"])
    assert finalized["admission"]["status"] == "released"
    assert engine.status(prior["operation_id"])["recovery_child"] == result["operation_id"]
    durable = provider.value["records"]["pipeline-lifecycle/" + result["operation_id"] + ".json"]
    assert durable["plan"]["source_advance"] == advance
    assert not cloud.deleted


@pytest.mark.parametrize("outcome", ["diverged", "behind", "unknown", "error", "no-port"])
def test_recovery_refuses_a_source_commit_that_is_not_a_proven_descendant(reconciliation, monkeypatch, outcome):
    from pipeline_lifecycle import PipelineError
    engine, planner, provider, data, prior, *_ = engine_case(reconciliation, monkeypatch, 6, "ado", Compare(outcome))
    if outcome == "no-port":
        engine.source_descent = None
    before = copy.deepcopy(provider.value)
    with pytest.raises(PipelineError, match="snapshot-changed"):
        engine.prepare_recovery(prior["operation_id"], newer(data), prior["plan_hash"])
    planner.prepare_recovery.assert_not_called()
    assert provider.value == before and not provider.writes


def _change(snapshot, what):
    changed = copy.deepcopy(snapshot)
    if what == "scenario":
        changed["request"]["scenario"] = 5 if changed["request"]["scenario"] != 5 else 6
    elif what == "provider":
        changed["request"]["provider"] = "gha" if changed["request"]["provider"] == "ado" else "ado"
    elif what == "target":
        changed["factory"]["id"] = changed["factory"]["id"] + "-other"
    elif what == "projects":
        changed["projects"] = [*changed["projects"], {"id": "p-extra", "number": "099"}]
    elif what == "flags":
        changed["request"]["include_project_subnets"] = True
    elif what == "source-ref":
        changed["source"]["ref"] = "refs/heads/other"
    elif what == "document":
        changed["document"]["schema_version"] = 3
    return newer(changed)


@pytest.mark.parametrize("what", ["scenario", "provider", "target", "projects", "flags", "source-ref", "document"])
def test_any_other_request_change_with_a_newer_commit_is_still_refused(reconciliation, monkeypatch, what):
    from pipeline_lifecycle import PipelineError
    compare = Compare("ahead")
    engine, planner, provider, data, prior, *_ = engine_case(reconciliation, monkeypatch, 6, "ado", compare)
    before = copy.deepcopy(provider.value)
    with pytest.raises(PipelineError, match="snapshot-changed"):
        engine.prepare_recovery(prior["operation_id"], _change(data, what), prior["plan_hash"])
    assert compare.calls == [], "the request equality is decided before any network proof"
    planner.prepare_recovery.assert_not_called()
    assert provider.value == before


def test_same_commit_recovery_is_unchanged_and_asks_for_no_proof(reconciliation, monkeypatch):
    from pipeline_lifecycle import digest
    compare = Compare("error")
    engine, planner, provider, data, prior, *_ = engine_case(reconciliation, monkeypatch, 6, "ado", compare)
    prepared = engine.prepare_recovery(prior["operation_id"], data, prior["plan_hash"])
    assert "source_advance" not in prepared["plan"] and "source_advance" not in prepared["plan"].get("review", {})
    assert prepared["plan"]["input_snapshot_hash"] == digest(data) == prior["snapshot_hash"]
    assert compare.calls == []
    result = engine.execute(prepared["operation_id"], data, prepared["plan_hash"])
    audit = provider.value["records"][prepared["plan"]["stages"][0]["reconciliation"]["audit_record"]]
    assert result["status"] == "continuation-required" and "source_advance" not in audit


def test_a_second_prepare_from_another_commit_cannot_reuse_the_saved_recovery(reconciliation, monkeypatch):
    from pipeline_lifecycle import PipelineError
    engine, _, _, data, prior, *_ = engine_case(reconciliation, monkeypatch, 6, "ado", Compare("ahead"))
    engine.prepare_recovery(prior["operation_id"], newer(data), prior["plan_hash"])
    with pytest.raises(PipelineError, match="recovery-operation-already-started"):
        engine.prepare_recovery(prior["operation_id"], data, prior["plan_hash"])
    with pytest.raises(PipelineError, match="recovery-operation-already-started"):
        engine.prepare_recovery(prior["operation_id"], newer(data, "beef" * 10), prior["plan_hash"])


def advanced_reconciliation(module, scenario=5):
    """A finalized reconciliation record whose reviewed plan carries a source advance."""
    import lifecycle_admission as outer
    from pipeline_lifecycle import bound_plan, digest
    service, store, snapshot, _, stage, record, *_ = fixture(module, scenario)
    record["plan"]["source_advance"] = {"from": snapshot["source"]["commit"], "to": NEW, "proof": {"kind": "github-compare"}}
    record["plan"]["input_snapshot_hash"] = digest(newer(snapshot))
    record["plan_hash"] = digest(bound_plan(record))
    acquire_and_execute(service, stage, record)
    record.update(status="continuation-required", admission={"status": "released"}, finalization={"status": "succeeded"})
    claim = store.value["records"][outer.RECORD]["claim"]
    store.value["records"][outer.RECORD]["history"][claim["id"]] = {"claim": copy.deepcopy(claim)}
    store.value["records"][outer.RECORD]["claim"] = None
    store.value["records"]["pipeline-lifecycle/" + record["operation_id"] + ".json"] = copy.deepcopy(record)
    return service, snapshot, stage, record


def residual_planner(stage):
    from uuid import uuid4
    planner = Mock()

    def prepare(value, operation_id):
        native = copy.deepcopy(stage["manifests"][0])
        native["run_id"] = str(uuid4())
        native["source"] = {**native["source"], "commit": value["source"]["commit"]}
        seal(native)
        return {"stages": [{"id": "lifecycle", "kind": "lifecycle", "manifests": [native]}]}
    planner.prepare.side_effect = prepare
    return planner


def test_residual_plans_from_the_new_commit_and_its_manifests_carry_it(reconciliation):
    from uuid import uuid4
    service, snapshot, stage, record = advanced_reconciliation(reconciliation)
    planner = residual_planner(stage)
    result = service.prepare_residual(newer(snapshot), record, str(uuid4()), planner=planner)
    assert planner.prepare.call_args.args[0]["source"]["commit"] == NEW
    assert all(doc["source"]["commit"] == NEW for child in result["stages"] for doc in child["manifests"])
    assert result["residual_of"]["operation_id"] == record["operation_id"]


@pytest.mark.parametrize("variant", ["old-commit", "other-commit", "other-change"])
def test_residual_after_a_source_advance_refuses_any_other_snapshot(reconciliation, variant):
    from uuid import uuid4
    service, snapshot, stage, record = advanced_reconciliation(reconciliation)
    planner = residual_planner(stage)
    candidate = {"old-commit": snapshot, "other-commit": newer(snapshot, "beef" * 10),
                 "other-change": _change(snapshot, "document")}[variant]
    with pytest.raises(ValueError, match="reconciliation-residual-finalization-required"):
        service.prepare_residual(candidate, record, str(uuid4()), planner=planner)
    planner.prepare.assert_not_called()


def test_residual_continuation_snapshot_is_rebound_to_the_reviewed_new_commit():
    import pipeline_lifecycle_recovery as recovery
    from pipeline_lifecycle import PipelineError, digest
    from .test_pipeline_inputs import register, request, inputs
    document = register()
    old = inputs.resolve_document(document, request())
    current = inputs.resolve_document(document, dict(request(), source_commit=NEW))
    assert old["source"]["commit"] != NEW
    record = {"snapshot": old, "snapshot_hash": digest(old), "status": "continuation-required",
              "plan": {"stages": [{"kind": "retained-claim-reconciliation"}], "input_snapshot_hash": digest(current),
                       "source_advance": {"from": old["source"]["commit"], "to": NEW, "proof": {"kind": "github-compare"}}},
              "admission": {"status": "released"}, "finalization": {"status": "succeeded"},
              "configuration": {"document": document, "revision": digest(document)}}
    assert recovery.continuation_snapshot(record, current) == current
    with pytest.raises(PipelineError, match="continuation-input-changed"):
        recovery.continuation_snapshot(record, old)
    forged = copy.deepcopy(record)
    forged["plan"]["source_advance"]["from"] = "9" * 40
    with pytest.raises(PipelineError, match="source-advance-binding-mismatch"):
        recovery.continuation_snapshot(forged, current)


def test_rebinding_touches_only_the_two_source_commit_fields():
    from .test_pipeline_inputs import register, request, inputs
    old = inputs.resolve_document(register(), request())
    rebound = newer(old)
    assert rebound["source"] == {**old["source"], "commit": NEW}
    assert rebound["request"] == {**old["request"], "source_commit": NEW}
    assert {key: value for key, value in rebound.items() if key not in ("source", "request")} == {
        key: value for key, value in old.items() if key not in ("source", "request")}
    assert old["source"]["commit"] != NEW, "the input is not modified"


# --- the provider-side gate before the lifecycle runs (wait_for_predecessor) ---

def stuck(provider_name):
    from test_pipeline_providers_continuations import record
    prior = record(provider_name)
    prior.update(status="reconciliation-required", admission={"status": "held"})
    prior.pop("finalization")
    reader = Mock()
    reader._load.return_value = ("rev", prior)
    return prior, reader


def recovery_context(provider_name, **changes):
    from test_pipeline_providers_continuations import context
    return dict(context(provider_name, 8), correlation_id="f" * 32, **changes)


@pytest.mark.parametrize("provider_name", ["gha", "ado"])
def test_wait_for_predecessor_accepts_a_proven_newer_source_commit(provider_name):
    import pipeline_provider as provider
    from test_pipeline_providers_continuations import HASH, PARENT, PredecessorTraffic
    prior, reader = stuck(provider_name)
    old = prior["plan"]["provider_context"]["source_commit"]
    compare = Compare("ahead")
    ctx = recovery_context(provider_name, source_commit=NEW, request_digest="7" * 64)
    provider.wait_for_predecessor(PARENT, HASH, ctx, recovery=True, reader=reader,
                                  transport=PredecessorTraffic(prior, mutation="failed"), source_transport=compare)
    assert compare.calls == [f"{SOURCE_API}/compare/{old}...{NEW}"]


@pytest.mark.parametrize("outcome", ["diverged", "behind", "unknown", "error"])
def test_wait_for_predecessor_refuses_a_source_commit_without_descent(outcome):
    import pipeline_dispatch as dispatch
    import pipeline_provider as provider
    from test_pipeline_providers_continuations import HASH, PARENT, PredecessorTraffic
    prior, reader = stuck("ado")
    ctx = recovery_context("ado", source_commit=NEW, request_digest="7" * 64)
    with pytest.raises(dispatch.DispatchError, match="recovery-source-commit-not-descendant"):
        provider.wait_for_predecessor(PARENT, HASH, ctx, recovery=True, reader=reader,
                                      transport=PredecessorTraffic(prior, mutation="failed"),
                                      source_transport=Compare(outcome))


@pytest.mark.parametrize("changes", [
    {"request_digest": "7" * 64},                       # a request change without a new purple commit
    {"source_commit": NEW},                             # a new commit the request digest does not reflect
    {"source_commit": NEW, "request_digest": "7" * 64, "scenario": 6},
    {"source_commit": NEW, "request_digest": "7" * 64, "request_path": "requests/other.json"},
])
def test_wait_for_predecessor_keeps_every_other_binding(changes):
    import pipeline_dispatch as dispatch
    import pipeline_provider as provider
    from test_pipeline_providers_continuations import HASH, PARENT, PredecessorTraffic
    prior, reader = stuck("ado")
    compare = Compare("ahead")
    with pytest.raises(dispatch.DispatchError, match="continuation-predecessor-binding-mismatch"):
        provider.wait_for_predecessor(PARENT, HASH, recovery_context("ado", **changes), recovery=True, reader=reader,
                                      transport=PredecessorTraffic(prior, mutation="failed"), source_transport=compare)
    assert compare.calls == []


def test_continuation_never_accepts_a_new_source_commit():
    import pipeline_dispatch as dispatch
    import pipeline_provider as provider
    from test_pipeline_providers_continuations import HASH, PARENT, PredecessorTraffic, record
    parent = record("ado")
    reader = Mock()
    reader._load.return_value = ("rev", parent)
    compare = Compare("ahead")
    with pytest.raises(dispatch.DispatchError, match="continuation-predecessor-binding-mismatch"):
        provider.wait_for_predecessor(PARENT, HASH, recovery_context("ado", source_commit=NEW, request_digest="7" * 64),
                                      reader=reader, transport=PredecessorTraffic(parent), source_transport=compare,
                                      max_polls=1, sleep=lambda _: None)
    assert compare.calls == []


# --- the GitHub compare proof itself ---

def test_source_compare_reads_the_public_purple_repository_without_a_token(monkeypatch):
    import pipeline_dispatch as dispatch
    import pipeline_provider as provider
    for name in ("GH_TOKEN", "GITHUB_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    sent = []

    class Response:
        status, headers = 200, {}

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def read(self, _):
            import json
            return json.dumps({"status": "ahead", "ahead_by": 1, "behind_by": 0,
                               "merge_base_commit": {"sha": "c" * 40}}).encode()

    opener = SimpleNamespace(open=lambda request, timeout: sent.append(request) or Response())
    transport = dispatch.ProviderTransport("gha", SOURCE_API, opener=opener, public=True)
    proof = provider.source_descends_from("c" * 40, NEW, transport=transport)
    assert proof["base"] == "c" * 40 and proof["head"] == NEW
    assert sent[0].full_url == f"{SOURCE_API}/compare/{'c' * 40}...{NEW}"
    assert "Authorization" not in sent[0].headers
    with pytest.raises(dispatch.DispatchError, match="GH_TOKEN"):
        dispatch.ProviderTransport("gha", SOURCE_API, opener=opener).request("GET", SOURCE_API + "/compare/a...b")


@pytest.mark.parametrize("old, new", [("c" * 40, "c" * 40), ("c" * 40, "not-a-sha"), ("", NEW)])
def test_source_compare_refuses_invalid_or_identical_commits_without_a_request(old, new):
    import pipeline_dispatch as dispatch
    import pipeline_provider as provider
    compare = Compare("ahead")
    with pytest.raises(dispatch.DispatchError, match="recovery-source-commit-not-descendant"):
        provider.source_descends_from(old, new, transport=compare)
    assert compare.calls == []


@pytest.mark.parametrize("provider_kind", ["gha", "ado"])
def test_build_service_installs_the_purple_descent_proof(workspace, monkeypatch, provider_kind):
    import pipeline_lifecycle_adapters as adapters
    import pipeline_lifecycle_cloud as clouds_module
    import pipeline_provider
    from .test_pipeline_lifecycle_bootstrap import snapshot, ROOT
    monkeypatch.setattr(clouds_module, "PipelineEnrollmentCloud", lambda request: SimpleNamespace(read_only=True))
    service = adapters.build_service(snapshot(provider_kind), repo_root=workspace, source_root=ROOT,
                                     state_root=workspace / ".state")
    assert service.source_descent is pipeline_provider.purple_source_descent
