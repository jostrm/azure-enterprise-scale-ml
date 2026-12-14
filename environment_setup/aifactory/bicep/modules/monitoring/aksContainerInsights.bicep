// ============================================================================
// Container Insights for one AKS cluster: a data collection rule (ContainerLogV2, Kube events and inventory,
// performance) to the Log Analytics workspace of the environment, and its association with the cluster.
// The monitoring add-on (omsagent, managed identity authentication) is set on the cluster by aksCluster.bicep.
// Contract: environment_setup/unit-tests/test-bicep/unit/test_logging_hub_workspace.py
// ============================================================================

@description('Name of an existing AKS cluster in this resource group.')
param name string

@description('Resource ID of the Log Analytics workspace that receives the data.')
param logAnalyticsWorkspaceResourceId string

@description('Region of that workspace: Azure Monitor requires the data collection rule in the same region.')
param workspaceLocation string

param tags object = {}

resource aksCluster 'Microsoft.ContainerService/managedClusters@2025-05-01' existing = {
  name: name
}

resource containerInsightsRule 'Microsoft.Insights/dataCollectionRules@2023-03-11' = {
  name: take('MSCI-${name}', 64)
  location: workspaceLocation
  tags: tags
  kind: 'Linux'
  properties: {
    dataSources: {
      extensions: [
        {
          name: 'ContainerInsightsExtension'
          extensionName: 'ContainerInsights'
          streams: [
            'Microsoft-ContainerInsights-Group-Default'
          ]
          extensionSettings: {
            dataCollectionSettings: {
              interval: '1m'
              namespaceFilteringMode: 'Off'
              enableContainerLogV2: true
            }
          }
        }
      ]
    }
    destinations: {
      logAnalytics: [
        {
          name: 'ciworkspace'
          workspaceResourceId: logAnalyticsWorkspaceResourceId
        }
      ]
    }
    dataFlows: [
      {
        streams: [
          'Microsoft-ContainerInsights-Group-Default'
        ]
        destinations: [
          'ciworkspace'
        ]
      }
    ]
  }
}

resource containerInsightsAssociation 'Microsoft.Insights/dataCollectionRuleAssociations@2023-03-11' = {
  name: 'ContainerInsightsExtension'
  scope: aksCluster
  properties: {
    description: 'Container Insights data collection for ${name}.'
    dataCollectionRuleId: containerInsightsRule.id
  }
}

