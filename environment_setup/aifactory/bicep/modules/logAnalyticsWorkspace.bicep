@description('Specifies the name of the log analytics workspace')
param name string

@description('Specifies a key valuue pair object that represents the tags applied to log analytics workspace')
param tags object

@description('Specifies the location of the log analytics workspace')
param location string
@allowed([
  'Free'
  'Standalone'
  'PerNode'
  'PerGB2018'
])
@description('Service Tier: Free, Standalone, PerNode, or PerGB2018')
param sku string ='PerGB2018' //'Standalone'
param keyvaultName string

@minValue(7)
@maxValue(730)
@description('Number of days of retention. Free plans can only have 7 days, Standalone and Log Analytics plans include 30 days for free')
param logAnalyticsWkspRentationDays int = 30
param enableAMPLS bool = false
@description('Hub logging workspace (own hub, Dev): resource-context access only, so a team reads the logs of its own resources.')
param resourcePermissionsOnly bool = false
@description('Object IDs that get Log Analytics Reader on the whole workspace: the core team, when this is the hub logging workspace.')
param readerObjectIds array = []
var logAnalyticsReaderRoleId = '73c42c96-874c-492b-b04d-ab87d138a893'

@description('Expiry of every secret and key this template creates, in Unix epoch seconds. Default: one year after the deployment runs (keyVaultDefaults.json secretExpiresAfter).')
param keyVaultSecretExpiry int = dateTimeToEpoch(dateTimeAdd(utcNow(), 'P1Y'))

resource alyt 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: name
  tags: tags
  location: location
  // union keeps the emitted properties unchanged when this is not the hub logging workspace.
  properties: union({
    sku: {
      name: sku
    }
    retentionInDays: logAnalyticsWkspRentationDays
    workspaceCapping: {
      dailyQuotaGb: -1
    }
    publicNetworkAccessForIngestion: enableAMPLS ? 'Disabled' : 'Enabled'
    publicNetworkAccessForQuery: enableAMPLS ? 'Disabled' : 'Enabled'
  }, resourcePermissionsOnly ? { features: { enableLogAccessUsingOnlyResourcePermissions: true } } : {})
}

resource coreTeamReader 'Microsoft.Authorization/roleAssignments@2022-04-01' = [for objectId in readerObjectIds: {
  name: guid(alyt.id, logAnalyticsReaderRoleId, objectId)
  scope: alyt
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', logAnalyticsReaderRoleId)
    principalId: objectId
    description: 'Log Analytics Reader for the AI Factory core team on the hub logging workspace'
  }
}]


//var keyObj = listKeys(resourceId('Microsoft.OperationalInsights/workspaces', name), '2020-10-01')
//var keyObj = listKeys(alyt.id, '2023-09-01').keys[0].value
//listKeys(alyt.id, '2023-09-01').keys[0].value

resource keyVault 'Microsoft.KeyVault/vaults@2023-07-01' existing = {
  name: keyvaultName
  scope: resourceGroup()
}

@description('Key Vault Secret: Eventhubs ConnectionString')
resource keyLogAnalyticsWS 'Microsoft.KeyVault/vaults/secrets@2023-07-01' = {
  parent: keyVault
  name: 'aifactory-proj-loganalytics-workspace-key'
  properties: {
    value:alyt.listKeys().primarySharedKey
    contentType: 'text/plain'
    attributes: {
      enabled: true
      exp: keyVaultSecretExpiry
    }
  }
}

// output logAnalyticsWkspId string = wsSearch.id
output logAnalyticsWkspId string = alyt.id
