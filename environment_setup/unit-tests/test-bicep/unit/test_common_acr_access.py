"""Common ACR discovery and credential access must not be skipped with AcrPush."""

from pathlib import Path
import re

import pytest


BICEP = Path(__file__).resolve().parents[3] / "aifactory" / "bicep"
MODULE = BICEP / "modules/commonRGRbac.bicep"
GENAI = BICEP / "esml-genai-1/08b-rbac-common-rg.bicep"
CLASSIC = BICEP / "esml-project/22-main.bicep"


def block(text, kind, name):
    match = re.search(
        rf"^{kind} {name} .+?(?=^(?:module|resource|var|param|output|@) |\Z)",
        text, re.MULTILINE | re.DOTALL,
    )
    assert match, f"Missing {kind} {name}"
    return match.group()


@pytest.mark.parametrize("name,principals,principal_type", [
    ("acrReaderUsers", "acrReaderUserIds", "useAdGroups ? 'Group' : 'User'"),
    ("acrReaderIdentities", "acrReaderIdentityIds", "'ServicePrincipal'"),
])
def test_registry_read_is_scoped_to_the_registry_for_all_project_principals(name, principals, principal_type):
    text = MODULE.read_text(encoding="utf-8")
    assert "var readerRoleId = 'acdd72a7-3385-48ef-bd42-f606fba81ae7'" in text
    registry = block(text, "resource", "containerRegistry")
    assert "existing =" in registry
    assert "name: acrName" in registry
    assignment = block(text, "resource", name)
    assert f"for principalId in {principals}" in assignment
    assert "scope: containerRegistry" in assignment
    assert "name: guid(containerRegistry.id, readerRoleId, principalId)" in assignment
    assert "roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', readerRoleId)" in assignment
    assert f"principalType: {principal_type}" in assignment


def test_read_arrays_are_deduplicated_and_default_to_existing_callers():
    text = MODULE.read_text(encoding="utf-8")
    assert "param acrReaderUserObjectIds array = userObjectIds" in text
    assert "param acrReaderServicePrincipalIds array = servicePrincipleAndMIArray" in text
    assert "var acrReaderUserIds = union(acrReaderUserObjectIds, [])" in text
    assert "var acrReaderIdentityIds = union(acrReaderServicePrincipalIds, [])" in text


def test_credential_role_grants_only_the_reported_action_not_registry_administration():
    text = MODULE.read_text(encoding="utf-8")
    role = block(text, "resource", "acrCredentialReaderRole")
    assert "= if (!empty(acrReaderUserIds))" in role
    assert "type: 'CustomRole'" in role
    assert "assignableScopes: [resourceGroup().id]" in role
    actions = re.search(r"actions:\s*\[([^\]]*)\]", role).group(1)
    assert re.findall(r"'([^']+)'", actions) == [
        "Microsoft.ContainerRegistry/registries/listCredentials/action"
    ]
    for field in ("notActions", "dataActions", "notDataActions"):
        assert f"{field}: []" in role
    assert "name: guid(resourceGroup().id, 'aifactory-acr-credential-reader')" in role


def test_credential_listing_is_registry_scoped_and_human_only():
    text = MODULE.read_text(encoding="utf-8")
    assignment = block(text, "resource", "acrCredentialReaderUsers")
    assert "for principalId in acrReaderUserIds" in assignment
    assert "scope: containerRegistry" in assignment
    assert "name: guid(containerRegistry.id, acrCredentialReaderRole.id, principalId)" in assignment
    assert "roleDefinitionId: acrCredentialReaderRole.id" in assignment
    assert "principalType: useAdGroups ? 'Group' : 'User'" in assignment
    assert "ServicePrincipal" not in assignment
    assert "adminUserEnabled" not in text


def test_existing_push_and_pull_grants_keep_their_ids_and_skip_contract():
    text = MODULE.read_text(encoding="utf-8")
    assert "var acrPushRoleId = '8311e382-0749-4cb8-b61a-304f252e45ec'" in text
    for name, principals in (
        ("acrPushCmn", "userObjectIds"),
        ("acrPushSPCmn", "servicePrincipleAndMIArray"),
    ):
        assignment = block(text, "resource", name)
        assert f"name: guid(commonRGId, acrPushRoleId, {principals}[i])" in assignment
        assert "scope:resourceGroup()" in assignment
    caller = block(GENAI.read_text(encoding="utf-8"), "module", "cmnRbacACR")
    assert "servicePrincipleAndMIArray: spAndMiFiltered" in caller
    assert "userObjectIds: userIdsFiltered" in caller


def test_genai_passes_unfiltered_principals_for_missing_read_and_credential_grants():
    text = GENAI.read_text(encoding="utf-8")
    caller = block(text, "module", "cmnRbacACR")
    assert "= if(useCommonACR)" in caller
    assert "acrName: namingConvention.outputs.acrCommonName" in caller
    assert "acrReaderUserObjectIds: userIdsUnique" in caller
    assert "acrReaderServicePrincipalIds: spAndMiUnique" in caller
    assert "updateCommonACR" not in caller
    assert "technicalAdminsObjectID: technicalAdminsObjectID" in text
    assert "param personaAccessMode" not in text


def test_classic_passes_the_actual_shared_registry_name():
    caller = block(CLASSIC.read_text(encoding="utf-8"), "module", "cmnRbacACR")
    assert "= if(useCommonACR)" in caller
    assert "acrName: acrCommonNameSafe" in caller
    assert "servicePrincipleAndMIArray:spAndMiArray" in caller
    assert "userObjectIds: p011_genai_team_lead_array" in caller
