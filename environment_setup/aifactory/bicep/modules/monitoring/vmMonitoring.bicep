// ============================================================================
// Azure Monitor for one existing VM: the Azure Monitor Agent (AMA), a data collection rule (DCR) and the
// association between them. Guest performance counters and events go to the Log Analytics workspace that
// modules/common/logging.bicep resolved for the environment (see modules/diagnostics/readme.md).
// - The DCR is created in the region of the workspace (workspaceLocation), as Azure Monitor requires, and in the
//   VM's resource group.
// - The agent authenticates with the VM's system-assigned identity, which virtualMachinePrivate.bicep sets.
// - With Azure Monitor Private Link Scope (AMPLS) the agent also needs a data collection endpoint in the scope;
//   that is not created here.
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

@description('Region of that workspace: Azure Monitor requires the data collection rule in the same region.')
param workspaceLocation string

@description('Tags for the agent extension and the data collection rule.')
param tags object = {}

resource vm 'Microsoft.Compute/virtualMachines@2024-07-01' existing = {
  name: vmName
}

resource azureMonitorAgent 'Microsoft.Compute/virtualMachines/extensions@2024-07-01' = {
  parent: vm
  name: osType == 'Windows' ? 'AzureMonitorWindowsAgent' : 'AzureMonitorLinuxAgent'
  location: location
  tags: tags
  properties: {
    publisher: 'Microsoft.Azure.Monitor'
    type: osType == 'Windows' ? 'AzureMonitorWindowsAgent' : 'AzureMonitorLinuxAgent'
    typeHandlerVersion: '1.0'
    autoUpgradeMinorVersion: true
    enableAutomaticUpgrade: true
  }
}

var windowsDataSources = {
  performanceCounters: [
    {
      name: 'perfCounters'
      streams: [
        'Microsoft-Perf'
      ]
      samplingFrequencyInSeconds: 60
      counterSpecifiers: [
        '\\Processor Information(_Total)\\% Processor Time'
        '\\Memory\\Available Bytes'
        '\\Memory\\% Committed Bytes In Use'
        '\\LogicalDisk(_Total)\\% Free Space'
        '\\LogicalDisk(_Total)\\Disk Transfers/sec'
        '\\Network Interface(*)\\Bytes Total/sec'
      ]
    }
  ]
  windowsEventLogs: [
    {
      name: 'eventLogs'
      streams: [
        'Microsoft-Event'
      ]
      xPathQueries: [
        'System!*[System[(Level=1 or Level=2 or Level=3)]]'
        'Application!*[System[(Level=1 or Level=2 or Level=3)]]'
      ]
    }
  ]
}

var linuxDataSources = {
  performanceCounters: [
    {
      name: 'perfCounters'
      streams: [
        'Microsoft-Perf'
      ]
      samplingFrequencyInSeconds: 60
      counterSpecifiers: [
        'Processor(*)\\% Processor Time'
        'Memory(*)\\% Used Memory'
        'Logical Disk(*)\\% Free Space'
        'Logical Disk(*)\\Disk Transfers/sec'
        'Network(*)\\Total Bytes'
      ]
    }
  ]
  syslog: [
    {
      name: 'syslog'
      streams: [
        'Microsoft-Syslog'
      ]
      facilityNames: [
        'auth'
        'authpriv'
        'daemon'
        'kern'
        'syslog'
      ]
      logLevels: [
        'Warning'
        'Error'
        'Critical'
        'Alert'
        'Emergency'
      ]
    }
  ]
}

resource dataCollectionRule 'Microsoft.Insights/dataCollectionRules@2023-03-11' = {
  name: take('dcr-${vmName}', 64)
  location: workspaceLocation
  tags: tags
  kind: osType
  properties: {
    dataSources: osType == 'Windows' ? windowsDataSources : linuxDataSources
    destinations: {
      logAnalytics: [
        {
          name: 'logAnalytics'
          workspaceResourceId: logAnalyticsWorkspaceId
        }
      ]
    }
    dataFlows: [
      {
        streams: osType == 'Windows' ? [
          'Microsoft-Perf'
          'Microsoft-Event'
        ] : [
          'Microsoft-Perf'
          'Microsoft-Syslog'
        ]
        destinations: [
          'logAnalytics'
        ]
      }
    ]
  }
}

resource dataCollectionRuleAssociation 'Microsoft.Insights/dataCollectionRuleAssociations@2023-03-11' = {
  name: 'dcra-${vmName}'
  scope: vm
  properties: {
    description: 'ESAF guest monitoring of ${vmName}.'
    dataCollectionRuleId: dataCollectionRule.id
  }
  dependsOn: [
    azureMonitorAgent
  ]
}

output dataCollectionRuleId string = dataCollectionRule.id
