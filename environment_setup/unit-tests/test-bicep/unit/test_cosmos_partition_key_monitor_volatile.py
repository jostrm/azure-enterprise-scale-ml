"""Offline: Cosmos DB switches its own partition key monitor; that flag is not a changed reviewed account.

aif-156 (2026-12-08, video 11 Scenario 6, recovery continuation 2841, worker run 2842): the project deletion deleted
the Cosmos DB account's diagnostic setting, private endpoint connection and a role assignment. The account's next GET
showed properties.enablePartitionKeyMonitor false instead of the reviewed true, and the post-deletion check stopped
with project-retained-parent-changed. No AI Factory template sets the flag: the service manages it. Every other account
setting still counts, and the account's etag still conditions its delete.
"""

from .test_factory_lifecycle import fl

COSMOS = ("/subscriptions/f0fe8b33-73bf-41e4-9997-e3920d793c06/resourceGroups/aif56-esml-project001-sdc-dev-001-rg"
          "/providers/Microsoft.DocumentDB/databaseAccounts/cosmos-prj001-sdc-dev-4i3cl-001")
DIAGNOSTIC = COSMOS + "/providers/microsoft.insights/diagnosticSettings/diag-cosmos-prj001-sdc-dev-4i3cl-001"


def account(**properties):
    return {"id": COSMOS, "name": "cosmos-prj001-sdc-dev-4i3cl-001", "type": "Microsoft.DocumentDB/databaseAccounts",
            "kind": "GlobalDocumentDB", "location": "Sweden Central",
            "properties": {"publicNetworkAccess": "Disabled", "disableLocalAuth": True,
                           "enablePartitionKeyMonitor": True, **properties}}


def compare(live, frozen, removed=frozenset({DIAGNOSTIC.lower()})):
    return (fl.fingerprint_body(fl._without_deleted_children(fl._without_removed_backlinks(live, removed), removed))
            == fl.fingerprint_body(fl._without_deleted_children(fl._without_removed_backlinks(frozen, removed), removed)))


def test_the_partition_key_monitor_flag_switching_is_not_a_changed_account():
    assert compare(account(enablePartitionKeyMonitor=False), account())
    live = account()
    del live["properties"]["enablePartitionKeyMonitor"]
    assert compare(live, account())


def test_every_other_account_setting_still_counts():
    assert not compare(account(enablePartitionKeyMonitor=False, publicNetworkAccess="Enabled"), account())
    assert not compare(account(disableLocalAuth=False), account())


def test_the_account_etag_still_conditions_its_delete():
    module = fl.factory_deletion_module()
    body = {"id": COSMOS, "type": "Microsoft.DocumentDB/databaseAccounts", "etag": 'W/"7"'}
    assert module.delete_condition(body) == {"If-Match": 'W/"7"'}
