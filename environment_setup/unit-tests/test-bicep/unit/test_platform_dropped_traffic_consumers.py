"""Offline: a retained VNet's tagged traffic consumers that the platform drops with a removed private endpoint may be gone.

aif-156 (2026-12-04, video 11 Scenario 4, run 2798): deleting project002 removed its private endpoints and the whole
project resource group. Azure then shrank the shared VNet's platform-maintained `taggedTrafficConsumers` list from
cosmosdb, keyvault and a storage slice to keyvault only. No plan row can delete those entries (they are not resources),
and the worker stopped with project-child-inventory-changed after a complete, successful deletion. An entry that left
while the run removed a private endpoint counts as gone; an added entry, a shrink without a removed private endpoint,
and every other child collection still compare exactly.
"""

from .test_factory_lifecycle import fl

RG = "/subscriptions/f0fe8b33-73bf-41e4-9997-e3920d793c06/resourcegroups/aif56-esml-common-sdc-dev-002"
VNET = RG + "/providers/microsoft.network/virtualnetworks/vnt-esmlcmn-sdc-dev-001"
CONSUMERS = VNET + "/taggedtrafficconsumers"
ROLES = VNET + "/providers/microsoft.authorization/roleassignments"
COSMOS, KEYVAULT, STORAGE = (CONSUMERS + "/" + name for name in (
    "microsoft.cosmosdb.swedencentral", "microsoft.keyvault.swedencentral",
    "microsoft.storage.swedencentral.slice4.instance7"))
PROJECT = ("/subscriptions/f0fe8b33-73bf-41e4-9997-e3920d793c06/resourcegroups/aif56-esml-project002-sdc-dev-002-rg"
           "/providers/microsoft.network/privateendpoints/")
REMOVED = {PROJECT + "cosmos-prj002-sdc-dev-if6br-001-pend", PROJECT + "saprj002sdcif6br1001dev-blob-pend",
           PROJECT.rsplit("/providers/", 1)[0]}


def collections(consumers, roles=("51ffa91f", "54ca9c0e")):
    return {CONSUMERS: {"api_version": "2026-07-01", "unsupported": None, "not_applicable": None,
                        "ids": list(consumers)},
            ROLES: {"api_version": "2022-04-01", "unsupported": None, "not_applicable": None,
                    "ids": [ROLES + "/" + role for role in roles]}}


FROZEN = collections([COSMOS, KEYVAULT, STORAGE])


def test_consumers_that_left_with_a_removed_private_endpoint_may_be_gone():
    live = collections([KEYVAULT])
    assert fl.platform_dropped_traffic_consumers(FROZEN, live, REMOVED) == {COSMOS, STORAGE}


def test_a_shrink_without_a_removed_private_endpoint_still_blocks():
    live = collections([KEYVAULT])
    assert fl.platform_dropped_traffic_consumers(FROZEN, live, {PROJECT.rsplit("/providers/", 1)[0]}) == set()


def test_an_added_consumer_still_blocks():
    live = collections([KEYVAULT, CONSUMERS + "/microsoft.sql.swedencentral"])
    assert fl.platform_dropped_traffic_consumers(FROZEN, live, REMOVED) == set()


def test_other_child_collections_still_compare_exactly():
    live = collections([COSMOS, KEYVAULT, STORAGE], roles=("51ffa91f",))
    assert fl.platform_dropped_traffic_consumers(FROZEN, live, REMOVED) == set()


def test_the_collection_check_passes_only_with_the_dropped_consumers():
    live = collections([KEYVAULT])
    removed = set(REMOVED)
    expected = [item for item in FROZEN[CONSUMERS]["ids"] if item not in removed]
    assert live[CONSUMERS]["ids"] != expected
    removed |= fl.platform_dropped_traffic_consumers(FROZEN, live, removed)
    assert live[CONSUMERS]["ids"] == [item for item in FROZEN[CONSUMERS]["ids"] if item not in removed]
    assert live[ROLES]["ids"] == [item for item in FROZEN[ROLES]["ids"] if item not in removed]


def test_verify_project_inventory_applies_the_rule_before_the_child_collection_check():
    import inspect
    source = inspect.getsource(fl.verify_project_inventory)
    assert source.index("platform_dropped_traffic_consumers(") < source.index('"project-child-inventory-changed"')
