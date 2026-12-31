// Regional spoke for a private Container Apps environment outside the factory VNet's region (regional capacity
// fallback, scripts/deploy-capacity-resource.py). An environment's infrastructure subnet must be in its own region,
// so the environment gets a small VNet there:
//   - one subnet delegated to Microsoft.App/environments (a workload profiles environment needs /27 or larger), NSG;
//   - DNS servers copied from the factory VNet (its resolver, which the capacity runner checks is inside that VNet);
//   - peering both ways with the factory VNet, so apps reach the factory's private endpoints;
//   - the region's Container Apps private DNS zone, linked to the factory VNet, for the environment's private
//     endpoint, which stays in the factory VNet's region.
// Deployed in the project resource group, so deleting the project removes the spoke.

targetScope = 'resourceGroup'

@description('Spoke VNet name.')
param name string
@description('Region of the Container Apps environment (the fallback region).')
param location string
@description('Free IPv4 range for the spoke, /27 or larger, not overlapping the factory VNet or its peers.')
param addressPrefix string
@description('DNS servers of the factory VNet.')
param dnsServers array
param factoryVnetName string
param factoryVnetResourceGroupName string
param factoryVnetSubscriptionId string = subscription().subscriptionId
@description('Subscription and resource group of the factory private DNS zones.')
param privateDnsZoneSubscriptionId string
param privateDnsZoneResourceGroupName string
@description('false when Azure Policy in a central hub manages the private DNS zones.')
param manageDnsZone bool = true
param tags object = {}

var subnetName = 'snt-aca'
var privateDnsZoneName = 'privatelink.${location}.azurecontainerapps.io'

resource factoryVnet 'Microsoft.Network/virtualNetworks@2024-05-01' existing = {
  name: factoryVnetName
  scope: resourceGroup(factoryVnetSubscriptionId, factoryVnetResourceGroupName)
}

resource nsg 'Microsoft.Network/networkSecurityGroups@2024-05-01' = {
  name: '${name}-nsg'
  location: location
  tags: tags
  properties: {
    securityRules: []
  }
}

resource vnet 'Microsoft.Network/virtualNetworks@2024-05-01' = {
  name: name
  location: location
  tags: tags
  properties: {
    addressSpace: {
      addressPrefixes: [
        addressPrefix
      ]
    }
    dhcpOptions: {
      dnsServers: dnsServers
    }
    subnets: [
      {
        name: subnetName
        properties: {
          addressPrefix: addressPrefix
          networkSecurityGroup: {
            id: nsg.id
          }
          delegations: [
            {
              name: 'aca-delegation'
              properties: {
                serviceName: 'Microsoft.App/environments'
              }
            }
          ]
        }
      }
    ]
  }
}

module spokeToFactory 'vnetPeering.bicep' = {
  name: take('aca-spoke-peer-out-${uniqueString(vnet.id)}', 64)
  params: {
    vnetName: vnet.name
    peeringName: take('peer-${name}-to-${factoryVnetName}', 80)
    remoteVnetId: factoryVnet.id
  }
}

module factoryToSpoke 'vnetPeering.bicep' = {
  name: take('aca-spoke-peer-in-${uniqueString(vnet.id)}', 64)
  scope: resourceGroup(factoryVnetSubscriptionId, factoryVnetResourceGroupName)
  params: {
    vnetName: factoryVnetName
    peeringName: take('peer-${factoryVnetName}-to-${name}', 80)
    remoteVnetId: vnet.id
  }
}

module zone '../privateDnsZone.bicep' = if (manageDnsZone) {
  name: take('aca-spoke-zone-${uniqueString(vnet.id)}', 64)
  scope: resourceGroup(privateDnsZoneSubscriptionId, privateDnsZoneResourceGroupName)
  params: {
    typeArray: [
      {
        type: 'azurecontainerapps'
        id: factoryVnet.id
      }
    ]
    privateLinksDnsZones: {
      azurecontainerapps: {
        name: privateDnsZoneName
        id: resourceId(privateDnsZoneSubscriptionId, privateDnsZoneResourceGroupName, 'Microsoft.Network/privateDnsZones', privateDnsZoneName)
      }
    }
    virtualNetworkId: factoryVnet.id
    tags: tags
  }
}

output subnetId string = resourceId('Microsoft.Network/virtualNetworks/subnets', vnet.name, subnetName)
output privateDnsZoneName string = privateDnsZoneName
output privateDnsZoneId string = resourceId(privateDnsZoneSubscriptionId, privateDnsZoneResourceGroupName, 'Microsoft.Network/privateDnsZones', privateDnsZoneName)
