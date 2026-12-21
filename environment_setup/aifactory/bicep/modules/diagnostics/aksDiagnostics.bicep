// ============================================================================
// AKS DIAGNOSTIC SETTINGS FOR AN EXISTING CLUSTER
// ============================================================================
// The control-plane setting and the managed load balancer's setting for a cluster that already exists, used by
// 05-compute-services.bicep with updateDiagnosticSettings. The cluster itself is not deployed again. A new
// cluster gets the same settings from aksCluster.bicep; the setting names match, so a rerun updates them.
// Contract: environment_setup/unit-tests/test-bicep/unit/test_logging_hub_workspace.py

@description('Name of the existing AKS cluster in this resource group.')
param name string

@description('Node resource group of the cluster, where AKS keeps its load balancer.')
param nodeResourceGroup string

@description('Outbound type of the cluster. Only loadBalancer has the managed kubernetes load balancer.')
param outboundType string = 'loadBalancer'

@description('Load balancer SKU of the cluster. Only standard has diagnostic categories.')
param loadBalancerSku string = 'standard'

@description('Resource ID of the Log Analytics workspace.')
param logAnalyticsWorkspaceResourceId string

@description('Control-plane log categories, as in aksCluster.bicep. kube-apiserver and kube-audit are left out on purpose (volume and cost).')
param diagnosticLogCategories array = [
  'kube-audit-admin'
  'kube-controller-manager'
  'kube-scheduler'
  'cluster-autoscaler'
  'guard'
]

@description('Health events and metrics of the managed load balancer.')
param enableLoadBalancerDiagnostics bool = true

var loadBalancerLogs = enableLoadBalancerDiagnostics && outboundType == 'loadBalancer' && toLower(loadBalancerSku) == 'standard'

resource aksCluster 'Microsoft.ContainerService/managedClusters@2025-05-01' existing = {
  name: name
}

resource aksDiagnostics 'Microsoft.Insights/diagnosticSettings@2021-05-01-preview' = {
  name: 'aks-control-plane-to-log-analytics'
  scope: aksCluster
  properties: {
    workspaceId: logAnalyticsWorkspaceResourceId
    logAnalyticsDestinationType: 'Dedicated'
    logs: map(diagnosticLogCategories, category => {
      category: category
      enabled: true
    })
  }
}

module loadBalancerDiagnostics 'loadBalancerDiagnostics.bicep' = if (loadBalancerLogs) {
  name: take('aksLbDiag-${name}', 64)
  scope: resourceGroup(nodeResourceGroup)
  params: {
    loadBalancerName: 'kubernetes'
    logAnalyticsWorkspaceId: logAnalyticsWorkspaceResourceId
  }
}
