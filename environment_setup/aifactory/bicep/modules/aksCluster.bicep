// ============================================================================
// AKS Cluster Module
// ============================================================================
// This module creates an Azure Kubernetes Service (AKS) cluster with support for:
// - Private cluster configuration (API server accessible via private endpoint only)
// - Flexible outbound connectivity options:
//   * loadBalancer (default): Uses public IP for outbound traffic
//   * userDefinedRouting: Fully private - requires Azure Firewall/NAT Gateway + UDR
//   * managedNATGateway: Uses Azure-managed NAT Gateway
//   * userAssignedNATGateway: Uses user-managed NAT Gateway
//
// For fully private AKS without any public IP using userDefinedRouting:
// 1. Create a Route Table (UDR) with default route 0.0.0.0/0 -> Azure Firewall/NAT Gateway
// 2. Associate the route table with the AKS subnet (via subnet resource or separate module)
// 3. Set outboundType = 'userDefinedRouting' when calling this module
// 4. Pass the subnet ID (with route table already associated) in agentPoolProfiles
//
// Note: Route table association happens at the subnet level, not within this AKS resource.
// ============================================================================

param loadBalancerSku string = 'standard' // 'basic' or 'standard'
@description('Specifies the SKU tier for the AKS cluster')
@allowed([
  'Free'
  'Standard'
  'Premium'
])
param skuTier string = 'Standard'

@description('Specifies the name of the AKS cluster')
param name string
// ============== SKUs ==============
@description('Specifies the SKU name for the AKS cluster')
@allowed([
  'Base'
  'Standard'
])
param skuName string = 'Base'


// ============== SKUs ==============
@description('Specifies the tags that should be applied to aks resources')
param tags object

@description('Specifies location were aks resources should be deployed')
param location string

@description('Specifies version of kubernetes on the AKS cluster')
param kubernetesVersion string // az aks get-versions --location westeurope --output table

@description('Specifies the DNS prefix for the AKS cluster')
param dnsPrefix string

@description('Specifies if RBAC permission model should be enabled or not')
param enableRbac bool = true
@description('Specifies if LOCAL accounts in kubernetes permission model should be enabled or not')
param disableLocalAccounts bool = false
@description('Specifies if AzureRbac accounts in kubernetes permission model should be enabled or not. 2022-11 needs to be false, since Azure ML')
param enableAzureRbac bool = false
param enablePrivateCluster bool = true
param managedOutboundIPs int = 1
@description('Specifies the outbound (egress) routing method for the AKS cluster')
@allowed([
  'loadBalancer'
  'userDefinedRouting'
  'managedNATGateway'
  'userAssignedNATGateway'
])
param outboundType string = 'loadBalancer' // 'userDefinedRouting' requires Azure Firewall/NAT Gateway + UDR for fully private AKS without public IP: https://learn.microsoft.com/en-us/azure/aks/egress-outboundtype

@description('Specifies agent pool profile settings in a array with hashmaps format')
param agentPoolProfiles array
param networkPlugin string = 'azure' //'kubenet'
@description('Specifies the name of the resource group that is used for node pool resources')
param nodeResourceGroup string
param aksServiceCidr string = '10.0.0.0/16'
param aksDnsServiceIP string = '10.0.0.10'
param aksExists bool = false
param privateDNSZone string = 'system' // 'none', 'system' or resource ID

@description('Enable Customer Managed Keys (CMK) encryption for AKS')
param cmk bool = false

@description('Resource ID of the Disk Encryption Set for CMK')
param diskEncryptionSetID string = ''

@description('User-assigned managed identities to assign to the AKS cluster')
param userAssignedIdentities object = {}

// ============== Defender for Cloud baseline ==============
// Contract: environment_setup/unit-tests/test-bicep/unit/test_defender_compute_baseline.py
@description('Encryption at host on every node pool (temp disks and caches). Needs the subscription feature Microsoft.Compute/EncryptionAtHost. Applies to new clusters only.')
param enableEncryptionAtHost bool = true

@description('Log Analytics workspace for the Defender profile and the control-plane diagnostic logs. Empty: neither is configured.')
param logAnalyticsWorkspaceResourceId string = ''

@description('Defender for Containers sensor (securityProfile.defender), reporting to logAnalyticsWorkspaceResourceId.')
param enableDefender bool = true

@description('Azure Policy add-on for Kubernetes (Gatekeeper), required by the Defender for Cloud Kubernetes recommendations.')
param enableAzurePolicy bool = true

@description('Control-plane log categories sent to Log Analytics. kube-apiserver and kube-audit are left out on purpose (volume and cost); kube-audit-admin keeps every write.')
param diagnosticLogCategories array = [
  'kube-audit-admin'
  'kube-controller-manager'
  'kube-scheduler'
  'cluster-autoscaler'
  'guard'
]

@description('Container Insights: the monitoring add-on with managed identity authentication and a data collection rule (ContainerLogV2, Kube events and inventory) to logAnalyticsWorkspaceResourceId. Off by default: it adds ingestion cost.')
param enableContainerInsights bool = false

@description('Health events and metrics of the kubernetes load balancer that AKS creates in the node resource group (outbound type loadBalancer, Standard SKU).')
param enableLoadBalancerDiagnostics bool = true

var sendToLogAnalytics = !empty(logAnalyticsWorkspaceResourceId)
var loadBalancerLogs = sendToLogAnalytics && enableLoadBalancerDiagnostics && outboundType == 'loadBalancer' && toLower(loadBalancerSku) == 'standard'
var containerInsights = enableContainerInsights && sendToLogAnalytics
var workspaceParts = split('${logAnalyticsWorkspaceResourceId}/////////', '/')

resource aksCluster 'Microsoft.ContainerService/managedClusters@2025-05-01' = if(!aksExists) {
  name: name
  tags: tags
  location: location
  sku: {
    name: skuName
    tier: skuTier
  }
  identity: !empty(userAssignedIdentities) ? {
    type: 'UserAssigned'
    userAssignedIdentities: userAssignedIdentities
  } : {
    type: 'SystemAssigned'
  }
  properties: {
    kubernetesVersion: kubernetesVersion
    dnsPrefix: dnsPrefix
    disableLocalAccounts:disableLocalAccounts
    enableRBAC: enableRbac
    agentPoolProfiles: map(agentPoolProfiles, pool => union(pool, { enableEncryptionAtHost: enableEncryptionAtHost }))
    nodeResourceGroup: nodeResourceGroup
    diskEncryptionSetID: cmk && !empty(diskEncryptionSetID) ? diskEncryptionSetID : null
    addonProfiles: union({
      azurepolicy: {
        enabled: enableAzurePolicy
      }
    }, containerInsights ? {
      omsagent: {
        enabled: true
        config: {
          logAnalyticsWorkspaceResourceID: logAnalyticsWorkspaceResourceId
          useAADAuth: 'true'
        }
      }
    } : {})
    securityProfile: enableDefender && sendToLogAnalytics ? {
      defender: {
        logAnalyticsWorkspaceResourceId: logAnalyticsWorkspaceResourceId
        securityMonitoring: {
          enabled: true
        }
      }
    } : null
    networkProfile: {
      networkPlugin: networkPlugin
      outboundType: outboundType // 'userDefinedRouting' for fully private AKS without public IP
      serviceCidr: aksServiceCidr      
      dnsServiceIP: aksDnsServiceIP
      loadBalancerSku: loadBalancerSku
      loadBalancerProfile: outboundType == 'loadBalancer' ? {
        // Only configure load balancer when using loadBalancer outbound type
        managedOutboundIPs: {
          count: managedOutboundIPs
        }
      } : null
    }
    apiServerAccessProfile: { // https://learn.microsoft.com/en-us/azure/aks/egress-outboundtype
      enablePrivateCluster: enablePrivateCluster // Private cluster - API server only accessible via private endpoint
      privateDNSZone: privateDNSZone
    }
  }
  
}

resource aksDiagnostics 'Microsoft.Insights/diagnosticSettings@2021-05-01-preview' = if (!aksExists && sendToLogAnalytics) {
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

// The managed load balancer exists once the cluster does; it lives in the node resource group.
module loadBalancerDiagnostics 'diagnostics/loadBalancerDiagnostics.bicep' = if (!aksExists && loadBalancerLogs) {
  name: take('aksLbDiag-${name}', 64)
  scope: resourceGroup(nodeResourceGroup)
  params: {
    loadBalancerName: 'kubernetes'
    logAnalyticsWorkspaceId: logAnalyticsWorkspaceResourceId
  }
  dependsOn: [
    aksCluster
  ]
}

// Container Insights: the data collection rule must be in the region of the workspace, which is read here.
resource containerInsightsWorkspace 'Microsoft.OperationalInsights/workspaces@2023-09-01' existing = if (!aksExists && containerInsights) {
  name: workspaceParts[8]
  scope: resourceGroup(workspaceParts[2], workspaceParts[4])
}

module containerInsightsRule 'monitoring/aksContainerInsights.bicep' = if (!aksExists && containerInsights) {
  name: take('aksCI-${name}', 64)
  params: {
    name: aksCluster.name
    logAnalyticsWorkspaceResourceId: logAnalyticsWorkspaceResourceId
    workspaceLocation: containerInsightsWorkspace!.location
    tags: tags
  }
}

output aksId string = aksCluster.id
// For a UserAssigned identity the cluster's `identity` object only exposes `type` and
// `userAssignedIdentities` (no top-level `principalId`), so only read `principalId` for SystemAssigned.
output clusterIdentity string = aksExists ? '' : (aksCluster!.identity.type == 'SystemAssigned' ? aksCluster!.identity.principalId : '')
