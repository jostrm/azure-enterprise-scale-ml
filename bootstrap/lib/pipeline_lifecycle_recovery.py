"""Receipt-bound continuation inputs; no retries, claim release, or cloud writes."""

import copy
import re

import pipeline_inputs
from pipeline_lifecycle import digest, require


def input_hash(record):
    return record["plan"].get("input_snapshot_hash", record["snapshot_hash"])


def rebind_source(snapshot, commit):
    """The same resolved request at another purple commit: only source.commit and request.source_commit differ."""
    result = copy.deepcopy(snapshot)
    result["source"]["commit"] = commit
    if "source_commit" in result.get("request", {}):
        result["request"]["source_commit"] = commit
    return result


def source_advance(record, resolved, prove):
    """None when resolved is record's own input, else the proven old -> new purple commit (Bug #16 part 3).

    A recovery after a product-bug stop runs the fix on purple main. Only source_commit may differ: resolved,
    rebound to the stuck commit, must hash to the stuck input exactly, decided before any network call. The new
    commit must then descend from the old one (prove returns its proof or raises). Anything else, or no proof,
    is snapshot-changed: fail-closed.
    """
    if digest(resolved) == input_hash(record):
        return None
    old = record["snapshot"]["source"]["commit"]
    # A recovery of a recovery that already ran newer code: its input is bound at its own advance's "to", not at
    # the frozen snapshot's commit (aif-156 2026-12-08, recovery run 2849 of 192e4d39). The advance recorded
    # still starts at the frozen commit, so advanced_snapshot keeps binding residuals the same way.
    bound = advanced_snapshot(record, record["snapshot"])["source"]["commit"]
    new = resolved.get("source", {}).get("commit") if isinstance(resolved.get("source"), dict) else None
    require(isinstance(new, str) and new not in (old, bound)
            and digest(rebind_source(resolved, bound)) == input_hash(record), "snapshot-changed")
    try:
        proof = prove(old, new) if callable(prove) else None
    except Exception:  # A refused, failed or unanswered proof is no proof.
        proof = None
    require(isinstance(proof, dict) and proof.get("base") == old and proof.get("head") == new, "snapshot-changed")
    return {"from": old, "to": new, "proof": copy.deepcopy(proof)}


def advanced_snapshot(record, snapshot):
    """The snapshot a residual of record plans from: rebound to its reviewed newer purple commit, if any."""
    advance = record["plan"].get("source_advance")
    if advance is None:
        return snapshot
    require(isinstance(advance, dict) and advance.get("from") == record["snapshot"]["source"]["commit"]
            and isinstance(advance.get("to"), str) and re.fullmatch(r"[a-f0-9]{40}", advance["to"]) is not None
            and advance["to"] != advance["from"], "source-advance-binding-mismatch")
    return rebind_source(snapshot, advance["to"])


def continuation_snapshot(record, resolved):
    require(digest(resolved) == input_hash(record), "continuation-input-changed")
    return finalized_snapshot(record)


def finalized_snapshot(record):
    """Resolve the persisted continuation; callers still reobserve native effects."""
    require(record["status"] == "continuation-required"
            and record.get("admission", {}).get("status") == "released"
            and record.get("finalization", {}).get("status") == "succeeded",
            "continuation-finalization-required")
    canonical = record.get("configuration")
    require(isinstance(canonical, dict) and isinstance(canonical.get("document"), dict)
            and canonical.get("revision") == digest(canonical["document"]),
            "continuation-canonical-configuration-required")
    snapshot = record["snapshot"]
    operational = {key: copy.deepcopy(snapshot["binding"][key]) for key in (
        "schema", "provider", "consumer_commit", "consumer_ref", "pipeline_id", "bootstrap", "admission", "repository")
        if key in snapshot["binding"]}
    stages = record["plan"].get("stages", [])
    reconciled = len(stages) == 1 and stages[0].get("kind") in (
        "retained-claim-reconciliation", "bootstrap-reconciliation")
    completed = reconciled and stages[0].get("kind") == "retained-claim-reconciliation" \
        and stages[0].get("reconciliation", {}).get("completed_outcome") is True
    if completed:
        from pipeline_lifecycle_configuration import completed_document
        require(stages[0]["reconciliation"].get("continuation_required") is True
                and stages[0]["reconciliation"].get("requires_reprepare") is True
                and canonical["document"] == completed_document(record),
                "continuation-completed-configuration-mismatch")
    intended = snapshot["document"] if reconciled and not completed else canonical["document"]
    result = pipeline_inputs.resolve_document(intended, snapshot["request"],
                                               operational=operational or None)
    if reconciled and not completed:
        result["warnings"] = copy.deepcopy(snapshot.get("warnings", []))
    require(result["factory"]["id"] == snapshot["factory"]["id"]
            and {row["id"] for row in result["scales"]} == {row["id"] for row in snapshot["scales"]}
            and {row["id"] for row in result["projects"]} == {row["id"] for row in snapshot["projects"]},
            "continuation-target-changed")
    binding = result["document"].get("bindings", {}).get(
        result["factory"]["id"], {}).get(result["request"]["provider"])
    require(isinstance(binding, dict)
            or stages and all(row.get("kind") in ("admission-installation", "retained-claim-reconciliation", "bootstrap-reconciliation")
                              for row in stages),
            "continuation-binding-not-persisted")
    return advanced_snapshot(record, result)
