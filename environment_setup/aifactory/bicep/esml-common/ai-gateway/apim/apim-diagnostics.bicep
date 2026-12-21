targetScope = 'resourceGroup'

// Resource logs and metrics of the AI gateway APIM to Log Analytics, in resource-specific (Dedicated) tables
// such as ApiManagementGatewayLogs and ApiManagementGatewayLlmLog. The name is fixed: the governed runner
// (scripts/apim-gateway-deployment.py) allows exactly this diagnostic setting in the configuration phase.
// See modules/diagnostics/readme.md.

@minLength(1)
param apimServiceName string

@minLength(1)
@description('Resource ID of the Log Analytics workspace, as resolved for the environment (modules/common/logging.bicep).')
param logAnalyticsWorkspaceId string

resource apimService 'Microsoft.ApiManagement/service@2024-05-01' existing = {
  name: apimServiceName
}

resource apimDiagnostics 'Microsoft.Insights/diagnosticSettings@2021-05-01-preview' = {
  name: 'aifactory-apim-diagnostics'
  scope: apimService
  properties: {
    workspaceId: logAnalyticsWorkspaceId
    logAnalyticsDestinationType: 'Dedicated'
    logs: [
      {
        categoryGroup: 'allLogs'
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

output diagnosticSettingId string = apimDiagnostics.id
