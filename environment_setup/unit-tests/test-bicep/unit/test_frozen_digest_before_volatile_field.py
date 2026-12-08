"""Offline: a plan frozen before a volatile field was added still binds its recorded body hashes.

aif-156 (2026-12-08, video 11 Scenario 6, recovery run 2844): d0ce98f9 added Cosmos DB's enablePartitionKeyMonitor to
VOLATILE_FIELDS. The reconciliation-required operation ed180e6f had frozen its Cosmos account's body_hash with the flag
in it, so the recovery's Prepare re-hashed the same frozen body under the new rule and refused with
factory-delete-resource-fingerprint-required. A recorded hash still binds when it equals the body's hash under the
current rules or under the rules without one of its kind's volatile paths; a body changed anywhere else still blocks.
"""

from .test_factory_lifecycle import fl

COSMOS = ("/subscriptions/f0fe8b33-73bf-41e4-9997-e3920d793c06/resourceGroups/aif56-esml-project001-sdc-dev-001-rg"
          "/providers/Microsoft.DocumentDB/databaseAccounts/cosmos-prj001-sdc-dev-4i3cl-001")
KIND = "microsoft.documentdb/databaseaccounts"


def account(**properties):
    return {"id": COSMOS, "name": "cosmos-prj001-sdc-dev-4i3cl-001", "type": "Microsoft.DocumentDB/databaseAccounts",
            "properties": {"publicNetworkAccess": "Disabled", "enablePartitionKeyMonitor": True, **properties}}


def hash_before_the_rule(body, monkeypatch):
    with monkeypatch.context() as patch:
        patch.delitem(fl.VOLATILE_FIELDS, KIND, raising=False)
        return fl.resource_digest(body, KIND)


def test_a_hash_recorded_before_the_volatile_field_was_added_still_binds(monkeypatch):
    body = account()
    recorded = hash_before_the_rule(body, monkeypatch)
    assert recorded != fl.resource_digest(body, KIND)
    assert fl.frozen_digest_matches(body, KIND, recorded)
    assert fl.frozen_digest_matches(body, None, recorded)


def test_a_hash_under_the_current_rules_binds():
    body = account()
    assert fl.frozen_digest_matches(body, KIND, fl.resource_digest(body, KIND))


def test_a_body_changed_elsewhere_still_blocks(monkeypatch):
    recorded = hash_before_the_rule(account(), monkeypatch)
    assert not fl.frozen_digest_matches(account(publicNetworkAccess="Enabled"), KIND, recorded)
    assert not fl.frozen_digest_matches(account(publicNetworkAccess="Enabled"), KIND,
                                        fl.resource_digest(account(), KIND))
    assert not fl.frozen_digest_matches(account(), KIND, None)


def test_a_kind_without_volatile_fields_binds_only_its_exact_hash():
    body = {"id": COSMOS + "x", "type": "Microsoft.Storage/storageAccounts", "properties": {"a": 1}}
    assert fl.frozen_digest_matches(body, None, fl.resource_digest(body))
    assert not fl.frozen_digest_matches(body, None, fl.digest({"other": 1}))


def test_the_factory_deletion_validation_uses_the_tolerant_binding():
    import inspect
    module = fl.factory_deletion_module()
    assert "frozen_digest_matches" in inspect.getsource(module.validate)
