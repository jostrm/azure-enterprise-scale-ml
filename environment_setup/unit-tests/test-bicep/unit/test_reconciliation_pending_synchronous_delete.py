"""A pending delete that ARM performs synchronously, found still present after the run ended, never took effect.

aif-156 2026-12-09, video 11 Scenario 6, run 2857: the common stage persisted pending_resource for an ACR role
assignment, then one ADO answer stopped the run before its DELETE was sent (no delete in the activity log). Recovery
2860 refused with reconciliation-pending-delete-unverified, because a still-present resource cannot prove that an
asynchronous delete ended. A role assignment, lock, diagnostic setting or private DNS record set has no asynchronous
delete: once the run is terminal, presence proves the DELETE did not happen, so reconciliation records it as present
and the residual plan deletes it again. Groups and asynchronous types keep the refusal.
"""

from unittest.mock import Mock

import pytest

from .test_pipeline_lifecycle_reconciliation import reconciliation  # noqa: F401 (fixture)

SUB = "/subscriptions/f0fe8b33-73bf-41e4-9997-e3920d793c06"
COMMON = SUB + "/resourceGroups/aif56-esml-common-sdc-dev-001"
ROLE = (COMMON + "/providers/Microsoft.ContainerRegistry/registries/acr1/providers/Microsoft.Authorization"
        "/roleAssignments/327675ad-ea30-5211-9555-195957634d66")
LOCK = COMMON + "/providers/Microsoft.Authorization/locks/keep"
DIAG = COMMON + "/providers/Microsoft.KeyVault/vaults/kv1/providers/Microsoft.Insights/diagnosticSettings/diag-kv1"
RECORD = COMMON + "/providers/Microsoft.Network/privateDnsZones/privatelink.azurecr.io/A/acr1"
ZONE = COMMON + "/providers/Microsoft.Network/privateDnsZones/privatelink.azurecr.io"
VAULT = COMMON + "/providers/Microsoft.KeyVault/vaults/kv1"


@pytest.fixture
def module(reconciliation):  # noqa: F811
    return reconciliation


def document(*ids):
    return {"target": {"subscription_id": SUB.split("/")[2]},
            "deletion": {"resources": [{"id": value, "api_version": "2022-04-01"} for value in ids],
                         "resource_groups": []}}


def present(resource_id):
    cloud = Mock()
    cloud.arm.return_value = (200, {}, {"id": resource_id.lower(), "properties": {}})
    return cloud


@pytest.mark.parametrize("resource_id", [ROLE, LOCK, DIAG, RECORD])
def test_present_synchronous_pending_delete_is_observed_present_not_refused(module, resource_id):
    proofs = module.NativeReconciliationEvidence._pending(
        present(resource_id), document(resource_id), [{"pending_resource": resource_id}])
    assert proofs == [{"resource_id": resource_id.lower(), "present": True}]


@pytest.mark.parametrize("resource_id", [VAULT, ZONE])
def test_present_asynchronous_pending_delete_still_refuses(module, resource_id):
    with pytest.raises(ValueError, match="reconciliation-pending-delete-unverified"):
        module.NativeReconciliationEvidence._pending(
            present(resource_id), document(resource_id), [{"pending_resource": resource_id}])


def test_present_synchronous_pending_delete_must_answer_with_its_own_id(module):
    cloud = present(LOCK)
    with pytest.raises(ValueError, match="reconciliation-pending-delete-unverified"):
        module.NativeReconciliationEvidence._pending(cloud, document(ROLE), [{"pending_resource": ROLE}])
