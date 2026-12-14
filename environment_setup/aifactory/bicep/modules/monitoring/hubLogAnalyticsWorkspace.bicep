// ================================================================
// HUB LOGGING WORKSPACE (external hub)
// With enableHubLoggingWorkspace and an external hub, and no hubLogAnalyticsWorkspaceId, every environment of
// the Factory sends its logs to this one workspace in the hub subscription and resource group
// (privDnsSubscription_param / privDnsResourceGroup_param). The common pipeline of each environment deploys it
// with the same name and settings, so whichever runs first creates it and the others leave it as is.
// See ../diagnostics/readme.md. A workspace given through hubLogAnalyticsWorkspaceId never reaches this module.
// ================================================================

@description('Workspace name: la-esaf-hub-<locationSuffix>, from logging.bicep hubWorkspaceName().')
param name string
param location string
param tags object = {}

@minValue(7)
@maxValue(730)
@description('logAnalyticsRetentionDays: interactive retention in days.')
param retentionInDays int = 30

@description('enableAMPLS: ingestion and queries only through the Azure Monitor Private Link Scope.')
param enableAMPLS bool = false

@description('Core team object IDs (users or groups): Log Analytics Reader on the whole workspace. Project teams keep resource-context access only.')
param readerObjectIds array = []

var logAnalyticsReaderRoleId = '73c42c96-874c-492b-b04d-ab87d138a893'

resource workspace 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: name
  location: location
  tags: union(tags, { Purpose: 'AIFactoryLogging' })
  properties: {
    sku: {
      name: 'PerGB2018'
    }
    retentionInDays: retentionInDays
    features: {
      // Resource-context access: a team that can read a resource can query its logs, and nothing else.
      enableLogAccessUsingOnlyResourcePermissions: true
    }
    workspaceCapping: {
      dailyQuotaGb: -1
    }
    publicNetworkAccessForIngestion: enableAMPLS ? 'Disabled' : 'Enabled'
    publicNetworkAccessForQuery: enableAMPLS ? 'Disabled' : 'Enabled'
  }
}

resource coreTeamReader 'Microsoft.Authorization/roleAssignments@2022-04-01' = [for objectId in readerObjectIds: {
  name: guid(workspace.id, logAnalyticsReaderRoleId, objectId)
  scope: workspace
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', logAnalyticsReaderRoleId)
    principalId: objectId
    description: 'Log Analytics Reader for the AI Factory core team on the hub logging workspace'
  }
}]

output id string = workspace.id
output name string = workspace.name
