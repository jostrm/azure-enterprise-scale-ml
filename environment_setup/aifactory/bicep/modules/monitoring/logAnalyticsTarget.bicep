// ================================================================
// LOG ANALYTICS TARGET (common pipeline)
// Resolves where this environment's logs go (../common/logging.bicep) and, for an external hub, creates or
// updates the one hub workspace every environment shares. See ../diagnostics/readme.md.
//
// A module, not an import in 13-rgLevel.bicep: importing a Bicep function compiles a template to
// languageVersion 2.0, and 13-rgLevel.bicep stays classic ARM (unit/test_admin_object_ids.py).
// Deploys nothing unless enableHubLoggingWorkspace is true with an external hub.
// Never changes a workspace given through hubLogAnalyticsWorkspaceId (mode byo).
// ================================================================

import { logAnalyticsTarget, logAnalyticsTargetInput, resolveLogAnalyticsTarget } from '../common/logging.bicep'

@description('Resolver inputs: plain deployment parameters.')
param input logAnalyticsTargetInput
@description('False with deployOnlyAIGatewayNetworking: resolve only.')
param deployHubWorkspace bool = true
param location string
param tags object
@minValue(7)
@maxValue(730)
param retentionInDays int = 30
param enableAMPLS bool = false
@description('Core team: Log Analytics Reader on the hub workspace.')
param readerObjectIds array = []
@description('Saved queries on the hub workspace: added once, from Dev.')
param enableLogAnalyticsQueries bool = true
@description('Keeps nested deployment names unique per environment.')
param deploymentSuffix string

var target = resolveLogAnalyticsTarget(input)
var createHubWorkspace = deployHubWorkspace && target.mode == 'externalHub'

module hubWorkspace 'hubLogAnalyticsWorkspace.bicep' = if (createHubWorkspace) {
  scope: resourceGroup(target.subscriptionId, target.resourceGroup)
  name: take('LogAnHub4${deploymentSuffix}', 64)
  params: {
    name: target.name
    location: location
    tags: tags
    retentionInDays: retentionInDays
    enableAMPLS: enableAMPLS
    readerObjectIds: readerObjectIds
  }
}

module hubQueries '../logAnalyticsQueries.bicep' = if (createHubWorkspace && enableLogAnalyticsQueries && input.env == 'dev') {
  scope: resourceGroup(target.subscriptionId, target.resourceGroup)
  name: take('logAnalyticsHubQs${deploymentSuffix}', 64)
  params: {
    logAnalyticsName: target.name
  }
  dependsOn: [
    hubWorkspace
  ]
}

@description('The workspace that receives the logs of this environment.')
output target logAnalyticsTarget = target

@description('Workspaces to add to this environment\'s AMPLS besides its common workspace: the ESAF hub workspace.')
output amplsWorkspaceIds array = createHubWorkspace ? [target.id] : []
