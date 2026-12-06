param commonRGId string
@description('Name of the existing common registry; discovery and credential grants are scoped to this resource only.')
param acrName string
param userObjectIds array
param servicePrincipleAndMIArray array // Service Principle Object ID, User created MAnaged Identity
param useAdGroups bool = false // Use AD groups for role assignments

@description('All project users/groups, including principals whose existing AcrPush assignment was filtered out.')
param acrReaderUserObjectIds array = userObjectIds
@description('All project service principals and managed identities, including principals with existing AcrPush.')
param acrReaderServicePrincipalIds array = servicePrincipleAndMIArray

@description('Principals with an existing unconditional Reader assignment at the registry, regardless of assignment name.')
param existingAcrReaderPrincipalIds array = []

// Container Registry (EP, WebApp, Azure Function)
var acrPushRoleId = '8311e382-0749-4cb8-b61a-304f252e45ec' // SP, user -> RG
var readerRoleId = 'acdd72a7-3385-48ef-bd42-f606fba81ae7'
var acrReaderUserIds = union(acrReaderUserObjectIds, [])
var acrReaderIdentityIds = union(acrReaderServicePrincipalIds, [])

resource containerRegistry 'Microsoft.ContainerRegistry/registries@2025-04-01' existing = {
  name: acrName
}

// AcrPush already includes pull, but neither registry discovery nor listCredentials.
// Keep the existing RG-scoped assignment names so upgrades do not recreate them.
// --------------- COMMON RESOURCE GROUP ---------------- //
@description('Role Assignment for ResoureGroup: acrPushRoleId for users.')
resource acrPushCmn 'Microsoft.Authorization/roleAssignments@2022-04-01' = [for i in range(0, length(userObjectIds)):{
  name: guid(commonRGId, acrPushRoleId, userObjectIds[i])
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', acrPushRoleId)
    principalId: userObjectIds[i]
    principalType:useAdGroups? 'Group':'User'
    description:'030: acrPush role on RG to USER with OID  ${userObjectIds[i]} for RG: ${commonRGId}'
  }
  scope:resourceGroup()
}]

resource acrPushSPCmn 'Microsoft.Authorization/roleAssignments@2022-04-01' = [for i in range(0, length(servicePrincipleAndMIArray)):{
  name: guid(commonRGId, acrPushRoleId, servicePrincipleAndMIArray[i])
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', acrPushRoleId)
    principalId: servicePrincipleAndMIArray[i]
    principalType: 'ServicePrincipal'
    description:'acrPush role to project service principal OID:${servicePrincipleAndMIArray[i]} for RG: ${commonRGId}'
  }
  scope:resourceGroup()
}]

resource acrReaderUsers 'Microsoft.Authorization/roleAssignments@2022-04-01' = [for principalId in acrReaderUserIds: if (!contains(existingAcrReaderPrincipalIds, principalId)) {
  name: guid(containerRegistry.id, readerRoleId, principalId)
  scope: containerRegistry
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', readerRoleId)
    principalId: principalId
    principalType: useAdGroups ? 'Group' : 'User'
  }
}]

resource acrReaderIdentities 'Microsoft.Authorization/roleAssignments@2022-04-01' = [for principalId in acrReaderIdentityIds: if (!contains(existingAcrReaderPrincipalIds, principalId)) {
  name: guid(containerRegistry.id, readerRoleId, principalId)
  scope: containerRegistry
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', readerRoleId)
    principalId: principalId
    principalType: 'ServicePrincipal'
  }
}]

// Portal integrations may request admin credentials. Do not grant Contributor or
// enable the admin account; workload identities continue to authenticate with Entra.
resource acrCredentialReaderRole 'Microsoft.Authorization/roleDefinitions@2022-04-01' = if (!empty(acrReaderUserIds)) {
  name: guid(resourceGroup().id, 'aifactory-acr-credential-reader')
  properties: {
    roleName: 'AI Factory ACR Credential Reader ${uniqueString(resourceGroup().id)}'
    description: 'Read existing ACR admin credentials for registry integrations; cannot enable admin access or modify the registry.'
    type: 'CustomRole'
    assignableScopes: [resourceGroup().id]
    permissions: [
      {
        actions: [
          'Microsoft.ContainerRegistry/registries/listCredentials/action'
        ]
        notActions: []
        dataActions: []
        notDataActions: []
      }
    ]
  }
}

resource acrCredentialReaderUsers 'Microsoft.Authorization/roleAssignments@2022-04-01' = [for principalId in acrReaderUserIds: if (!empty(acrReaderUserIds)) {
  name: guid(containerRegistry.id, acrCredentialReaderRole.id, principalId)
  scope: containerRegistry
  properties: {
    roleDefinitionId: acrCredentialReaderRole.id
    principalId: principalId
    principalType: useAdGroups ? 'Group' : 'User'
  }
}]

output registryAccess object = {
  registryId: containerRegistry.id
  pushRoleId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', acrPushRoleId)
  readerRoleId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', readerRoleId)
  credentialRoleId: empty(acrReaderUserIds) ? '' : acrCredentialReaderRole!.id
}
