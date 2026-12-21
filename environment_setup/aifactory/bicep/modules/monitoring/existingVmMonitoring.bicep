// ============================================================================
// Azure Monitor for a VM that already exists, without deploying the VM again: its image, local admin password
// and Key Vault secrets stay as they are. Resolves the region of the workspace (Azure Monitor requires the data
// collection rule there) and hands over to vmMonitoring.bicep. Used by 02-core-infrastructure.bicep on a rerun.
// The agent authenticates with the VM's system-assigned identity, which virtualMachinePrivate.bicep sets.
// Contract: environment_setup/unit-tests/test-bicep/unit/test_logging_hub_workspace.py
// ============================================================================

@description('Name of an existing VM in this resource group, with a system-assigned identity.')
param vmName string

@description('Location of the VM.')
param location string

@description('Operating system of the VM.')
@allowed([
  'Windows'
  'Linux'
])
param osType string

@description('Resource ID of the Log Analytics workspace that receives the data.')
param logAnalyticsWorkspaceId string

@description('Tags for the agent extension and the data collection rule.')
param tags object = {}

var workspaceParts = split('${logAnalyticsWorkspaceId}/////////', '/')

resource workspace 'Microsoft.OperationalInsights/workspaces@2023-09-01' existing = {
  name: workspaceParts[8]
  scope: resourceGroup(workspaceParts[2], workspaceParts[4])
}

module monitoring 'vmMonitoring.bicep' = {
  name: take('vmMonitoring-${vmName}', 64)
  params: {
    vmName: vmName
    location: location
    osType: osType
    logAnalyticsWorkspaceId: logAnalyticsWorkspaceId
    workspaceLocation: workspace.location
    tags: tags
  }
}
