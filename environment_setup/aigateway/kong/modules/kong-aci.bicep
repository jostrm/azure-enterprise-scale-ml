// ============================================================================
// Kong ACI - Azure Container Instances running Kong Gateway (DB-less mode)
// ============================================================================

@description('Location')
param location string

@description('Tags')
param tags object

@description('Environment')
param env string

@description('Location suffix')
param locationSuffix string

@description('Kong container image')
param kongImage string

@description('Kong CPU cores')
param kongCpu int

@description('Kong memory in GB')
param kongMemoryGb int

@description('Subnet ID for VNet injection')
param kongSubnetId string

@description('Storage account name for config')
param storageAccountName string

@description('File share name')
param fileShareName string

@description('APIM gateway hostname, without protocol or path.')
param apimGatewayHost string

@description('Kong consumer API key')
@secure()
param kongConsumerApiKey string

@description('Collect stdout in an existing workspace. Requires existing public ingestion reachability and local workspace authentication.')
param logAnalyticsEnabled bool = false

@description('Existing Log Analytics workspace customer ID.')
param logAnalyticsWorkspaceId string = ''

@secure()
@description('Existing Log Analytics workspace shared key.')
param logAnalyticsWorkspaceKey string = ''

@description('User-assigned managed identity resource ID')
param userAssignedIdentityId string = ''

@description('Common resource suffix')
param commonResourceSuffix string = '-001'

// ============================================================================
// Variables
// ============================================================================
var containerGroupName = 'aci-kong-${locationSuffix}-${env}${commonResourceSuffix}'
var hasUserIdentity = !empty(userAssignedIdentityId)

// ============================================================================
// Reference existing storage account to get key securely
// ============================================================================
resource storageAccount 'Microsoft.Storage/storageAccounts@2023-05-01' existing = {
  name: storageAccountName
}

// ============================================================================
// Kong Container Group
// ============================================================================
resource kongContainerGroup 'Microsoft.ContainerInstance/containerGroups@2023-05-01' = {
  name: containerGroupName
  location: location
  tags: tags
  identity: hasUserIdentity ? {
    type: 'UserAssigned'
    userAssignedIdentities: {
      '${userAssignedIdentityId}': {}
    }
  } : null
  properties: {
    osType: 'Linux'
    restartPolicy: 'Always'
    sku: 'Standard'
    diagnostics: logAnalyticsEnabled ? {
      logAnalytics: {
        workspaceId: logAnalyticsWorkspaceId
        workspaceKey: logAnalyticsWorkspaceKey
        logType: 'ContainerInstanceLogs'
      }
    } : null
    subnetIds: [
      {
        id: kongSubnetId
        name: 'kong-subnet'
      }
    ]
    containers: [
      {
        name: 'kong-gateway'
        properties: {
          image: kongImage
          resources: {
            requests: {
              cpu: kongCpu
              memoryInGB: kongMemoryGb
            }
          }
          ports: [
            {
              port: 8000
              protocol: 'TCP'
            }
            {
              port: 8443
              protocol: 'TCP'
            }
            {
              port: 8001
              protocol: 'TCP'
            }
          ]
          environmentVariables: [
            {
              name: 'KONG_DATABASE'
              value: 'off'
            }
            {
              name: 'KONG_DECLARATIVE_CONFIG'
              value: '/kong-config/kong.yaml'
            }
            {
              name: 'KONG_PROXY_LISTEN'
              value: '0.0.0.0:8000, 0.0.0.0:8443 ssl'
            }
            {
              name: 'KONG_ADMIN_LISTEN'
              value: '127.0.0.1:8001'
            }
            {
              name: 'KONG_LOG_LEVEL'
              value: 'crit'
            }
            {
              name: 'KONG_PROXY_ACCESS_LOG'
              value: 'off'
            }
            {
              name: 'KONG_PROXY_ERROR_LOG'
              value: '/dev/null'
            }
            {
              name: 'KONG_ADMIN_ACCESS_LOG'
              value: 'off'
            }
            {
              name: 'KONG_ADMIN_ERROR_LOG'
              value: '/dev/null'
            }
            {
              name: 'KONG_STATUS_ACCESS_LOG'
              value: 'off'
            }
            {
              name: 'KONG_STATUS_ERROR_LOG'
              value: '/dev/null'
            }
            {
              name: 'KONG_ADMIN_GUI_ACCESS_LOG'
              value: 'off'
            }
            {
              name: 'KONG_ADMIN_GUI_ERROR_LOG'
              value: '/dev/null'
            }
            {
              name: 'KONG_PLUGINS'
              value: 'bundled,aifactory-finops'
            }
            {
              name: 'KONG_LUA_PACKAGE_PATH'
              value: '/kong-config/?.lua;;'
            }
            {
              name: 'KONG_LUA_SSL_TRUSTED_CERTIFICATE'
              value: 'system'
            }
            {
              name: 'APIM_GATEWAY_HOST'
              value: apimGatewayHost
            }
            {
              name: 'KONG_CONSUMER_API_KEY'
              secureValue: kongConsumerApiKey
            }
          ]
          volumeMounts: [
            {
              name: 'kong-config-volume'
              mountPath: '/kong-config'
              readOnly: true
            }
          ]
          livenessProbe: {
            httpGet: {
              port: 8001
              path: '/status'
              scheme: 'http'
            }
            initialDelaySeconds: 15
            periodSeconds: 10
            failureThreshold: 3
            timeoutSeconds: 5
          }
          readinessProbe: {
            httpGet: {
              port: 8001
              path: '/status'
              scheme: 'http'
            }
            initialDelaySeconds: 10
            periodSeconds: 5
            failureThreshold: 3
            timeoutSeconds: 5
          }
        }
      }
    ]
    volumes: [
      {
        name: 'kong-config-volume'
        azureFile: {
          shareName: fileShareName
          storageAccountName: storageAccountName
          storageAccountKey: storageAccount.listKeys().keys[0].value
          readOnly: true
        }
      }
    ]
    ipAddress: {
      type: 'Private'
      ports: [
        {
          port: 8000
          protocol: 'TCP'
        }
        {
          port: 8443
          protocol: 'TCP'
        }
      ]
    }
  }
}

// ============================================================================
// Outputs
// ============================================================================
output kongPrivateIp string = kongContainerGroup.properties.ipAddress.ip
output containerGroupName string = kongContainerGroup.name
output containerGroupId string = kongContainerGroup.id
