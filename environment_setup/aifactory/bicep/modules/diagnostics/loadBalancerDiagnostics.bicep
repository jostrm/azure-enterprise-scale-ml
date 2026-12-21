// ============================================================================
// LOAD BALANCER DIAGNOSTIC SETTINGS MODULE
// ============================================================================
// Health event logs and metrics of an existing Standard Load Balancer, for example the 'kubernetes' load
// balancer that AKS creates in the cluster's node resource group (outbound type loadBalancer). A Standard Load
// Balancer has exactly two categories: LoadBalancerHealthEvent (logs, table ALBHealthEvent) and AllMetrics.
// A Basic Load Balancer has none, so callers only use this module for the Standard SKU.
// Contract: environment_setup/unit-tests/test-bicep/unit/test_logging_hub_workspace.py

@description('Name of an existing Standard Load Balancer in this resource group.')
param loadBalancerName string

@description('Resource ID of the Log Analytics workspace that receives the logs and metrics.')
param logAnalyticsWorkspaceId string

@description('Name of the diagnostic setting.')
param diagnosticSettingName string = 'aifactory-lb-diagnostics'

resource loadBalancer 'Microsoft.Network/loadBalancers@2024-05-01' existing = {
  name: loadBalancerName
}

resource diagnostics 'Microsoft.Insights/diagnosticSettings@2021-05-01-preview' = {
  name: diagnosticSettingName
  scope: loadBalancer
  properties: {
    workspaceId: logAnalyticsWorkspaceId
    logAnalyticsDestinationType: 'Dedicated'
    logs: [
      {
        category: 'LoadBalancerHealthEvent'
        enabled: true
      }
    ]
    metrics: [
      {
        category: 'AllMetrics'
        enabled: true
      }
    ]
  }
}
