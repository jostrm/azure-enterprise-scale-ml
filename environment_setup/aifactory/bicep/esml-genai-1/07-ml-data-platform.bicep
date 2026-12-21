targetScope = 'subscription'

// ================================================================
// ML PLATFORM DEPLOYMENT - Phase 7 Implementation
// This file deploys ML and AI platform services including:
// - Azure Machine Learning Workspace (v1,v2)
// - Azure Kubernetes Service (AKS), private cluster, for ML workloads
// - Default CPU AML Cluster, Attached AKS to AML
// - Databricks
// - Azure Data Factory 
// - RBAC and permissions for ML platform, Data Factory, Databricks
// ================================================================

// ============== AML SKUs (per-environment: Dev vs Stage/Prod; test=Stage). Resolved by env below. ==============
param skuAzureMLDev string = 'basic'
param skuAzureMLStageProd string = 'basic'
param skuTierAzureMLDev string = 'basic'
param skuTierAzureMLStageProd string = 'basic'
var mlWorkspaceSkuName = env == 'dev' ? skuAzureMLDev : skuAzureMLStageProd
var mlWorkspaceSkuTier = env == 'dev' ? skuTierAzureMLDev : skuTierAzureMLStageProd
// ============== AKS SKUs ==============
@description('Specifies the SKU name for the AKS cluster')
@allowed([
  'Base'
  'Standard'
])
param aksSkuName string = 'Base'

@description('Specifies the SKU tier for the AKS cluster')
@allowed([
  'Free'
  'Standard'
  'Premium'
])
param aksSkuTier string = 'Standard'
param aksLoadBalancerSku string = 'standard' // 'basic' or 'standard'
param addAzureMachineLearning bool = false
param aksEnablePrivateCluster bool = true
param aksManagedOutboundIPs int = 1
@description('Diagnostic setting level for monitoring and logging')
@allowed(['gold', 'silver', 'bronze'])
param diagnosticSettingLevel string = 'gold'
@description('Logging: true for one run rewrites ESAF\'s diagnostic settings, by the same names, on resources that already exist, for example after enableHubLoggingWorkspace changed. Default false: a setting is created with its resource.')
param updateDiagnosticSettings bool = false
@description('Log Analytics workspace of this environment, resolved by 01-foundation (modules/common/logging.bicep) and passed by the pipeline. Empty: the common workspace of this environment, as before.')
param logAnalyticsWorkspaceId string = ''
var laTargetSet = startsWith(logAnalyticsWorkspaceId, '/subscriptions/')
var laTargetParts = split('${logAnalyticsWorkspaceId}/////////', '/')
// ============== SKUs ==============
// ============== PARAMETERS ==============
@description('Environment: dev, test, prod')
@allowed(['dev', 'test', 'prod'])
param env string

@description('Project number (e.g., "005")')
param projectNumber string

@description('Location for all resources')
param location string

@description('Location suffix (e.g., "weu", "sdc")')
param locationSuffix string

@description('Common resource suffix (e.g., "-001")')
param commonResourceSuffix string

@description('Project-specific resource suffix')
param resourceSuffix string

@description('Random salt for unique naming')
param aifactorySalt10char string = ''
param randomValue string

@description('AI Factory suffix for resource groups')
param aifactorySuffixRG string

@description('Subscription ID for dev/test/prod')
param subscriptionIdDevTestProd string

@description('Enable Customer Managed Keys (CMK) encryption')
param cmk bool = false

@description('Name of the Customer Managed Key in Key Vault')
param cmkKeyName string = ''

// ============================================================================
// PS-Networking: Needs to be here, even if not used, since .JSON file
// ============================================================================
@description('Required subnet IDs from subnet calculator')
param genaiSubnetId string
param aksSubnetId string
param acaSubnetId string
@description('Optional subnets from subnet calculator')
param aca2SubnetId string = ''
param aks2SubnetId string = ''
@description('App Service / Function VNet integration subnet (delegated to Microsoft.Web/serverFarms)')
param webappSubnetId string = ''
param logicappSubnetId string = ''
@description('if projectype is not genai-1, but instead all')
param dbxPubSubnetName string = ''
param dbxPrivSubnetName string = ''

@description('Technical admins object ID')
param technicalAdminsObjectID string = ''

@description('Technical admins email')
param technicalAdminsEmail string = ''

@description('Enable deployments')
param enableDatafactory bool = false
param enableAzureMachineLearning bool = false
param enableAksForAzureML bool = true
@description('Defender for Cloud: encryption at host on the AKS node pools of a new cluster. Needs the subscription feature Microsoft.Compute/EncryptionAtHost.')
param enableEncryptionAtHost bool = true
param enableDatabricks bool = false

@description('Bootstrap Azure Data Factory linked services (Key Vault, Storage 2001, Cosmos DB, Function) authenticated via the project UAMI.')
param enableDatafactoryLinkedServices bool = true
@description('Cosmos DB database name for the Data Factory CosmosDb linked service. Empty = skip the Cosmos linked service.')
param datafactoryCosmosDbDatabase string = ''
@description('Create the Data Factory AzureFunction linked service when the project Function App is enabled.')
param enableFunction bool = false
@description('AAD resource/audience (App ID URI or client ID) of the Function App for ADF MSI auth. Required to create the Function linked service.')
param datafactoryFunctionResourceId string = ''
@description('Create the Data Factory managed VNet + AutoResolve managed Integration Runtime + managed private endpoints to KV/Storage/Cosmos/Function. Defaults to private (when public access with perimeter is off).')
param enableDatafactoryManagedVnet bool = !enablePublicAccessWithPerimeter

@description('Enable public access with perimeter')
param enablePublicAccessWithPerimeter bool = false

@description('Tags to apply to all resources')
param tags object

@description('Network environment (e.g., dev, test, prod)')
param network_env string = env

@description('VNet name with placeholder for network environment')
param vnetNameFull_param string = ''

@description('Base VNet name when no full name is provided')
param vnetNameBase string // = 'vnet-cmn'

@description('VNet resource group name with placeholder for network environment')
param vnetResourceGroup_param string = ''

@description('Common resource group name prefix')
param commonRGNamePrefix string = ''

@description('Project prefix for resource naming')
param projectPrefix string = ''

@description('Project suffix for resource group naming')
param projectSuffix string = resourceSuffix

// ================= ADDITIONAL AZURE ML PARAMETERS (migrated from 06) =================
// Resource exists flags
@description('Indicates if AML workspace already exists (set by pipeline)')
param amlExists bool = false
param aksExists bool = false
@description('True only after verifying this workspace has a Succeeded AKS compute attached to the expected cluster')
param aksComputeExists bool = false
param dataFactoryExists bool = false
@description('Indicates if Databricks workspace already exists (set by pipeline)')
param databricksExists bool = false

// ================= DATARBRICKS PARAMETERS =================
// NB! The 'standard' SKU is deprecated by Azure (DatabricksStandardSkuNotSupported). Use 'premium' (or 'trial').
@description('Databricks SKU (trial, premium) for Dev. The standard SKU is deprecated by Azure.')
@allowed(['trial','premium'])
param skuDatabricksDev string = 'premium'
@description('Databricks SKU (trial, premium) for Stage/Prod (test=Stage). The standard SKU is deprecated by Azure.')
@allowed(['trial','premium'])
param skuDatabricksStageProd string = 'premium'
var databricksSkuName = env == 'dev' ? skuDatabricksDev : skuDatabricksStageProd
@description('Use custom VNet (customer-managed) for Databricks instead of managed networking')
param useDatabricksCustomVNet bool = true
@description('Create the regional Databricks browser_authentication private endpoint (web UI SSO). Keep exactly one per region per private DNS zone; set false when another workspace already provides it.')
param enableDatabricksBrowserAuthPrivateEndpoint bool = true

// Networking / AKS settings needed for AML & attached AKS
param aksServiceCidr string = '10.0.0.0/16'
param aksDnsServiceIP string = '10.0.0.10'
@description('AKS (for Azure ML, GPU) node VM size for Dev. Empty = template default.')
param skuAksGpuDev string = ''
@description('AKS (for Azure ML, GPU) node VM size for Stage/Prod (test=Stage). Empty = template default.')
param skuAksGpuStageProd string = ''
param aks_version_override string = ''
param aks_dev_nodes_override int = -1
param aks_test_prod_nodes_override int = -1
@description('Specifies the outbound (egress) routing method for the AKS cluster')
@allowed([
  'loadBalancer'
  'userDefinedRouting'
  'managedNATGateway'
  'userAssignedNATGateway'
])
param aksOutboundType string = 'loadBalancer'
param aksPrivateDNSZone string = 'system' // 'none', 'system' or resource ID

// Compute Instance overrides
param aml_ci_dev_sku_override string = ''
param aml_ci_test_prod_sku_override string = ''

// AML Compute Cluster overrides
param aml_cluster_dev_sku_override string = ''
param aml_cluster_test_prod_sku_override string = ''
param aml_cluster_dev_nodes_override int = -1
param aml_cluster_test_prod_nodes_override int = -1

// Security / access
param AMLStudioUIPrivate bool = true
param centralDnsZoneByPolicyInHub bool = false
@description('Own access hub, added scale set: ARM id (/subscriptions/<sub>/resourceGroups/<rg>) of the resource group holding the bootstrap-managed private DNS zones. Empty for the bootstrap scale set and every other topology.')
param own_hub_private_dns_resource_group_id string = ''
// Own access hub, added scale set: zones live in the bootstrap's DNS resource group, not in this scale set's.
// A literal '$(own_hub_private_dns_resource_group_id)' (ADO, variable not defined) is not an id and is ignored.
var ownHubPrivateDns = !centralDnsZoneByPolicyInHub && startsWith(toLower(own_hub_private_dns_resource_group_id), '/subscriptions/')
var ownHubPrivateDnsParts = split('${own_hub_private_dns_resource_group_id}////', '/')
param useCommonACR bool = true
param useAdGroups bool = false
param commonResourceGroup_param string = ''

// Tags specific to project (separate from generic tags already present)
param tagsProject object = {}

// IP Whitelist (comma separated) for AML studio / scoring endpoints
param IPwhiteList string = ''

// Key Vault seeding / SP linking (needed for spAndMiArray)
@description('Existing Key Vault name containing SP secret for seeding')
param inputKeyvault string
param inputKeyvaultResourcegroup string
param inputKeyvaultSubscription string
@description('Secret name in Key Vault that stores Service Principal ObjectId used for seeding')
param projectServicePrincipleOID_SeedingKeyvaultName string
@description('Common resource name identifier. Default is "esml-common"')
param commonResourceName string = 'esml-common'

var projectName = 'prj${projectNumber}'
var commonResourceGroup = !empty(commonResourceGroup_param) ? commonResourceGroup_param : '${commonRGNamePrefix}${commonResourceName}-${locationSuffix}-${env}${aifactorySuffixRG}'

// ============================================================================
// SPECIAL - Get PRINICPAL ID of existing MI. Needs static name in existing
// ============================================================================
resource commonResourceGroupRef 'Microsoft.Resources/resourceGroups@2024-07-01' existing = {
  name: commonResourceGroup
  scope: subscription(subscriptionIdDevTestProd)
}
#disable-next-line BCP318
var uniqueInAIFenv_Static = substring(uniqueString(commonResourceGroupRef.id), 0, 5)

// ============== VARS ==============
var targetResourceGroup = '${commonRGNamePrefix}${projectPrefix}${replace(projectName, 'prj', 'project')}-${locationSuffix}-${env}${aifactorySuffixRG}${projectSuffix}'
var vnetName = !empty(vnetNameFull_param) ? replace(vnetNameFull_param, '<network_env>', network_env) : '${vnetNameBase}-${locationSuffix}-${env}${commonResourceSuffix}'
var vnetResourceGroupName = !empty(vnetResourceGroup_param)? replace(vnetResourceGroup_param, '<network_env>', network_env) : commonResourceGroup
var dataFactoryName = 'adf-${projectNumber}-${locationSuffix}-${env}-${uniqueInAIFenv_Static}${resourceSuffix}'
var databricksName = 'dbx-${projectNumber}-${locationSuffix}-${env}-${uniqueInAIFenv_Static}${resourceSuffix}'
// Resource ID for the target virtual network derived from vnetName
var vnetResourceId = resourceId(subscriptionIdDevTestProd, vnetResourceGroupName, 'Microsoft.Network/virtualNetworks', vnetName)
//var databricksPublicSubnetResourceId = !empty(dbxPubSubnetName) ? resourceId(subscriptionIdDevTestProd, vnetResourceGroupName, 'Microsoft.Network/virtualNetworks/subnets', vnetName, dbxPubSubnetName) : ''

// ============== MODULES ==============

// Import naming convention module
module namingConvention '../modules/common/CmnAIfactoryNaming.bicep' = {
  name: take('01-naming-${targetResourceGroup}', 64)
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  params: {
    env: env
    projectNumber: projectNumber
    locationSuffix: locationSuffix
    commonResourceSuffix: commonResourceSuffix
    resourceSuffix: resourceSuffix
    aifactorySalt10char: aifactorySalt10char
    randomValue: randomValue
    aifactorySuffixRG: aifactorySuffixRG
    commonResourceGroupName: commonResourceGroup
    commonRGNamePrefix: commonRGNamePrefix
    subscriptionIdDevTestProd: subscriptionIdDevTestProd
    acaSubnetId: acaSubnetId
    aksSubnetId:aksSubnetId
    genaiSubnetId:genaiSubnetId
    aca2SubnetId: aca2SubnetId
    aks2SubnetId: aks2SubnetId
    technicalAdminsObjectID: (contains(tags, 'AIF-Persona-Access') && tags['AIF-Persona-Access'] == 'groups-v1') ? '' : technicalAdminsObjectID
    technicalAdminsEmail: (contains(tags, 'AIF-Persona-Access') && tags['AIF-Persona-Access'] == 'groups-v1') ? '' : technicalAdminsEmail
    addAzureMachineLearning: addAzureMachineLearning
  }
}

// Private DNS zones (mirrors phase 06, needed for AML private endpoints)
module CmnZones '../modules/common/CmnPrivateDnsZones.bicep' = {
  name: take('07-getPrivDnsZ-${targetResourceGroup}', 64)
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  params: {
    location: location
    // Using same RG/subscription as target (adjust if central DNS zone used); own access hub: the bootstrap's zones
    privDnsResourceGroupName: ownHubPrivateDns ? ownHubPrivateDnsParts[4] : vnetResourceGroupName
    privDnsSubscription: ownHubPrivateDns ? ownHubPrivateDnsParts[2] : subscriptionIdDevTestProd
  }
}
var privateLinksDnsZones = CmnZones.outputs.privateLinksDnsZones

// ================== AZURE ML RELATED VARIABLES (exact copy style from 06) ==================
// Random salt for unique naming - using uniqueString for deterministic salt
var randomSalt = substring(uniqueString(subscription().subscriptionId, targetResourceGroup), 0, 5)
var deploymentProjSpecificUniqueSuffix = '${projectName}${env}${randomSalt}'

// Outputs from namingConvention
var miPrjName = namingConvention.outputs.miPrjName
var miACAName = namingConvention.outputs.miACAName
var amlName = namingConvention.outputs.amlName
var laWorkspaceName = namingConvention.outputs.laWorkspaceName
var acrProjectName = namingConvention.outputs.acrProjectName
var acrCommonName = namingConvention.outputs.acrCommonName
var var_acr_cmn_or_prj = useCommonACR ? acrCommonName : acrProjectName
var genaiSubnetName = namingConvention.outputs.genaiSubnetName
var aks2SubnetName = namingConvention.outputs.aks2SubnetName
var genaiName = namingConvention.outputs.projectTypeGenAIName
var storageAccount1001Name = namingConvention.outputs.storageAccount1001Name
var storageAccount2001Name = namingConvention.outputs.storageAccount2001Name
var cosmosDBName = namingConvention.outputs.cosmosDBName
var functionAppName = namingConvention.outputs.functionAppName
var keyvaultName = namingConvention.outputs.keyvaultName
var applicationInsightName = namingConvention.outputs.applicationInsightName
var p011_genai_team_lead_array = namingConvention.outputs.p011_genai_team_lead_array

// Default subnet mapping
var defaultSubnet = genaiSubnetName

// Compute defaults
param aks_dev_defaults array = [
  'Standard_B4ms'
  'Standard_A4m_v2'
  'Standard_D3_v2'
]
param aks_testProd_defaults array = [
  'Standard_DS13-2_v2'
  'Standard_A8m_v2'
]
param aml_dev_defaults array = [
  'Standard_DS3_v2'
  'Standard_F8s_v2'
  'Standard_DS12_v2'
]
param aml_testProd_defaults array = [
  'Standard_D13_v2'
  'Standard_D4_v2'
  'Standard_F16s_v2'
]
param ci_dev_defaults array = [
  'Standard_DS11_v2'
]
param ci_devTest_defaults array = [
  'Standard_D11_v2'
]

// AKS default version from phase 06
var aksDefaultVersion = '1.33.2'

// Resolved compute parameters
var aks_dev_sku_param = !empty(skuAksGpuDev) ? skuAksGpuDev : aks_dev_defaults[0]
var aks_test_prod_sku_param = !empty(skuAksGpuStageProd) ? skuAksGpuStageProd : aks_testProd_defaults[0]
var aks_version_param = !empty(aks_version_override) ? aks_version_override : aksDefaultVersion
var aks_dev_nodes_param = aks_dev_nodes_override != -1 ? aks_dev_nodes_override : 1
var aks_test_prod_nodes_param = aks_test_prod_nodes_override != -1 ? aks_test_prod_nodes_override : 3
var aml_ci_dev_sku_param = !empty(aml_ci_dev_sku_override) ? aml_ci_dev_sku_override : ci_dev_defaults[0]
var aml_ci_test_prod_sku_param = !empty(aml_ci_test_prod_sku_override) ? aml_ci_test_prod_sku_override : ci_devTest_defaults[0]
var aml_cluster_dev_sku_param = !empty(aml_cluster_dev_sku_override) ? aml_cluster_dev_sku_override : aml_dev_defaults[0]
var aml_cluster_test_prod_sku_param = !empty(aml_cluster_test_prod_sku_override) ? aml_cluster_test_prod_sku_override : aml_testProd_defaults[1]
var aml_cluster_dev_nodes_param = aml_cluster_dev_nodes_override != -1 ? aml_cluster_dev_nodes_override : 3
var aml_cluster_test_prod_nodes_param = aml_cluster_test_prod_nodes_override != -1 ? aml_cluster_test_prod_nodes_override : 3

// IP whitelist processing (normalized)
// IP Rules processing (same as 06)
var ipWhitelist_array = !empty(IPwhiteList) ? split(IPwhiteList, ',') : []
var ipWhitelist_remove_ending_32 = [for ip in ipWhitelist_array: replace(ip, '/32', '')]
// Normalize IP addresses: add /32 to single IPs if not present
var ipWhitelist_normalized = [for ip in ipWhitelist_array: contains(trim(ip), '/') ? trim(ip) : '${trim(ip)}/32']
var processedIpRulesAzureML = [for ip in ipWhitelist_array: {
  action: 'Allow'
  value: contains(ip, '/') ? ip : '${ip}/32'
}]

// Existing target RG (for dependsOn, RBAC) (copied definition)
resource existingTargetRG 'Microsoft.Resources/resourceGroups@2025-04-01' existing = {
  name: targetResourceGroup
  scope: subscription(subscriptionIdDevTestProd)
}

// Log Analytics existing (needed for AML & RBAC modules)
var cmnName_Static = 'cmn'
var laWorkspaceName_Static = 'la-${cmnName_Static}-${locationSuffix}-${env}-${uniqueInAIFenv_Static}${commonResourceSuffix}'
resource logAnalyticsWorkspaceOpInsight 'Microsoft.OperationalInsights/workspaces@2023-09-01' existing = {
  name: laTargetSet ? laTargetParts[8] : laWorkspaceName_Static
  scope: resourceGroup(laTargetSet ? laTargetParts[2] : subscriptionIdDevTestProd, laTargetSet ? laTargetParts[4] : commonResourceGroup)
}

// ===== SPECIAL: Managed Identity principal & SP+MI array (copied from 06) =====
var randomSaltLogic = empty(aifactorySalt10char) || length(aifactorySalt10char) <= 5 ? (empty(randomValue) ? substring(uniqueString(subscription().subscriptionId), 0, 10) : substring(randomValue, 0, 10)) : aifactorySalt10char
var miPrjName_Static = 'mi-${projectName}-${locationSuffix}-${env}-${uniqueInAIFenv_Static}${randomSaltLogic}${resourceSuffix}'
resource miPrjREF 'Microsoft.ManagedIdentity/userAssignedIdentities@2024-11-30' existing = {
  name: miPrjName_Static
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
}
#disable-next-line BCP318
var var_miPrj_PrincipalId = miPrjREF.properties.principalId

resource externalKv 'Microsoft.KeyVault/vaults@2024-11-01' existing = {
  name: inputKeyvault
  scope: resourceGroup(inputKeyvaultSubscription, inputKeyvaultResourcegroup)
}

module spAndMI2ArrayModule '../modules/spAndMiArray.bicep' = {
  name: take('07-spAndMI2Array-${targetResourceGroup}', 64)
  scope: resourceGroup(subscriptionIdDevTestProd,targetResourceGroup)
  params: {
    managedIdentityOID: var_miPrj_PrincipalId
    // SP removal support: ignore the SP OID seeding secret when its name is empty or a placeholder (<todo>/<optional>) -> spAndMiArray yields an MI-only array
    servicePrincipleOIDFromSecret: (!empty(projectServicePrincipleOID_SeedingKeyvaultName) && !contains(toLower(projectServicePrincipleOID_SeedingKeyvaultName), '<todo>') && !contains(toLower(projectServicePrincipleOID_SeedingKeyvaultName), '<optional>')) ? externalKv.getSecret(projectServicePrincipleOID_SeedingKeyvaultName) : ''
  }
  dependsOn: [
    namingConvention
  ]
}
#disable-next-line BCP318
var spAndMiArray = spAndMI2ArrayModule.outputs.spAndMiArray

resource vnet 'Microsoft.Network/virtualNetworks@2024-05-01' existing = {
  name: vnetName
  scope: resourceGroup(vnetResourceGroupName)
}

// ============== CMK CONFIGURATION ==============

module dataFactory '../modules/dataFactory.bicep' = if (!dataFactoryExists && enableDatafactory) {
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  name: take('06-Datafactory-${deploymentProjSpecificUniqueSuffix}', 64)
  params: {
    name: dataFactoryName
    location: location
    tags: tags
    vnetId: vnet.id
    subnetName: namingConvention.outputs.genaiSubnetName
    portalPrivateEndpointName: '${dataFactoryName}-portal-pend'
    runtimePrivateEndpointName: '${dataFactoryName}-dataFactory-pend'
    enablePublicAccessWithPerimeter: enablePublicAccessWithPerimeter
    managedIdentities: {
      systemAssigned: true
    }
    cmk: cmk
    cmkKeyName: cmkKeyName
    keyVaultUri: externalKv.properties.vaultUri
    // Linked services bootstrap (authenticated via the project UAMI)
    projectUamiResourceId: miPrjREF.id
    deployLinkedServices: enableDatafactoryLinkedServices
    linkedServiceKeyVaultName: keyvaultName
    linkedServiceStorageAccountName: storageAccount2001Name
    linkedServiceCosmosDbName: cosmosDBName
    linkedServiceCosmosDbDatabase: datafactoryCosmosDbDatabase
    enableFunctionLinkedService: enableFunction
    linkedServiceFunctionAppName: functionAppName
    linkedServiceFunctionResourceId: datafactoryFunctionResourceId
    // Managed VNet + AutoResolve managed IR + managed private endpoints (egress over Private Link)
    enableManagedVnet: enableDatafactoryManagedVnet
    managedPeKeyVaultResourceId: resourceId(subscriptionIdDevTestProd, targetResourceGroup, 'Microsoft.KeyVault/vaults', keyvaultName)
    managedPeStorageResourceId: resourceId(subscriptionIdDevTestProd, targetResourceGroup, 'Microsoft.Storage/storageAccounts', storageAccount2001Name)
    managedPeCosmosResourceId: resourceId(subscriptionIdDevTestProd, targetResourceGroup, 'Microsoft.DocumentDB/databaseAccounts', cosmosDBName)
    managedPeFunctionResourceId: resourceId(subscriptionIdDevTestProd, targetResourceGroup, 'Microsoft.Web/sites', functionAppName)
  }
}


// ============== AZURE MACHINE LEARNING WORKSPACE ==============

module amlv2 '../modules/machineLearningv2.bicep' = if(!amlExists && enableAzureMachineLearning) {
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  name: take('06-AzureMLDepl${deploymentProjSpecificUniqueSuffix}', 64)
  params: {
    name: amlName
    managedIdentities: {
      systemAssigned: true
    }
    cmk: cmk
    cmkKeyName: cmkKeyName
    aksExists:aksExists
    aksOutboundType: aksOutboundType
    aksPrivateDNSZone: aksPrivateDNSZone
    enableAksForAzureML:enableAksForAzureML
    aksSkuName: aksSkuName
    aksSkuTier: aksSkuTier
    aksLoadBalancerSku: aksLoadBalancerSku
    aksEnablePrivateCluster: aksEnablePrivateCluster
    aksManagedOutboundIPs:aksManagedOutboundIPs
    uniqueDepl: deploymentProjSpecificUniqueSuffix
    uniqueSalt5char: namingConvention.outputs.uniqueInAIFenv
    projectName: projectName
    projectNumber: projectNumber
    location: location
    locationSuffix: locationSuffix
    aifactorySuffix: aifactorySuffixRG
    skuName: mlWorkspaceSkuName
    skuTier: mlWorkspaceSkuTier
    env: env
    aksSubnetId: aks2SubnetId
    aksSubnetName: aks2SubnetName
    aksDnsServiceIP: aksDnsServiceIP
    aksServiceCidr: aksServiceCidr
    tags: tagsProject
    vnetId: vnet.id
    subnetName: defaultSubnet
    privateEndpointName: '${amlName}-pend'
    amlPrivateDnsZoneID: privateLinksDnsZones.amlworkspace.id
    notebookPrivateDnsZoneID: privateLinksDnsZones.notebooks.id
    allowPublicAccessWhenBehindVnet: (AMLStudioUIPrivate == true && empty(ipWhitelist_remove_ending_32)) ? false : true
    enablePublicAccessWithPerimeter: enablePublicAccessWithPerimeter
    centralDnsZoneByPolicyInHub: centralDnsZoneByPolicyInHub
    aksVmSku_dev: aksExists ? '' : aks_dev_sku_param
    aksVmSku_testProd: aksExists ? '' : aks_test_prod_sku_param
    aksNodes_dev: aksExists ? 0 : aks_dev_nodes_param
    aksNodes_testProd: aksExists ? 0 : aks_test_prod_nodes_param
    kubernetesVersionAndOrchestrator: aksExists ? '' : aks_version_param
    amlComputeDefaultVmSize_dev: aml_cluster_dev_sku_param
    amlComputeDefaultVmSize_testProd: aml_cluster_test_prod_sku_param
    amlComputeMaxNodex_dev: aml_cluster_dev_nodes_param
    amlComputeMaxNodex_testProd: aml_cluster_test_prod_nodes_param
    ciVmSku_dev: aml_ci_dev_sku_param
    ciVmSku_testProd: aml_ci_test_prod_sku_param
    ipRules: empty(processedIpRulesAzureML) ? [] : processedIpRulesAzureML
    ipWhitelist_array: empty(ipWhitelist_normalized) ? [] : ipWhitelist_normalized
    saName: storageAccount1001Name
    kvName: keyvaultName
    acrName: var_acr_cmn_or_prj
    acrRGName: useCommonACR ? commonResourceGroup : targetResourceGroup
    appInsightsName: applicationInsightName
  }
  dependsOn: [
    existingTargetRG
    ...(!dataFactoryExists && enableDatafactory ? [dataFactory] : [])
  ]
}

module amlv2Aks '../modules/machineLearningAks.bicep' = if(enableAzureMachineLearning && enableAksForAzureML) {
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  name: take('06-AzureMLAKS${deploymentProjSpecificUniqueSuffix}', 64)
  params: {
    name: amlName
    cmk: cmk
    cmkKeyName: cmkKeyName
    aksExists: aksExists
    aksComputeExists: aksComputeExists
    aksOutboundType: aksOutboundType
    aksPrivateDNSZone: aksPrivateDNSZone
    aksSkuName: aksSkuName
    aksSkuTier: aksSkuTier
    aksLoadBalancerSku: aksLoadBalancerSku
    aksEnablePrivateCluster: aksEnablePrivateCluster
    aksManagedOutboundIPs: aksManagedOutboundIPs
    uniqueDepl: deploymentProjSpecificUniqueSuffix
    uniqueSalt5char: namingConvention.outputs.uniqueInAIFenv
    projectNumber: projectNumber
    location: location
    locationSuffix: locationSuffix
    env: env
    aksSubnetId: aks2SubnetId
    aksSubnetName: aks2SubnetName
    aksDnsServiceIP: aksDnsServiceIP
    aksServiceCidr: aksServiceCidr
    tags: tagsProject
    // First attachment still needs configured defaults when the cluster already exists.
    aksVmSku_dev: aks_dev_sku_param
    aksVmSku_testProd: aks_test_prod_sku_param
    aksNodes_dev: aks_dev_nodes_param
    aksNodes_testProd: aks_test_prod_nodes_param
    kubernetesVersionAndOrchestrator: aksExists ? '' : aks_version_param
    kvName: keyvaultName
    enableEncryptionAtHost: enableEncryptionAtHost
    logAnalyticsWorkspaceResourceId: logAnalyticsWorkspaceOpInsight.id
  }
  dependsOn: [
    ...(!amlExists && enableAzureMachineLearning ? [amlv2] : [])
  ]
}

// Added: Azure Databricks Workspace (AVM) deployment
module databricks 'br/public:avm/res/databricks/workspace:0.12.0' = if(!databricksExists && enableDatabricks) {
  name: take('07-Dbx-${deploymentProjSpecificUniqueSuffix}', 64)
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  params: {
    name: databricksName
    location: location
    skuName: databricksSkuName
    tags: tagsProject
    // Network integration (optional)
    customVirtualNetworkResourceId: useDatabricksCustomVNet ? vnetResourceId : ''
    customPrivateSubnetName: useDatabricksCustomVNet ? dbxPrivSubnetName : ''
    customPublicSubnetName: useDatabricksCustomVNet ? dbxPubSubnetName : ''
    disablePublicIp: !enablePublicAccessWithPerimeter
    publicNetworkAccess: enablePublicAccessWithPerimeter? 'Enabled':'Disabled'
    // Set correct NSG rules based on public network access
    requiredNsgRules: enablePublicAccessWithPerimeter ? 'AllRules' : 'NoAzureDatabricksRules' // NoAzureServiceRules for internal use only, NoAzureDatabricksRules for private, AllRules: public
    // Link to AML workspace if deployed in same run. Never for private factories: MLflow dual-tracking with a
    // Private Link AML workspace is unsupported and breaks every Databricks MLflow run (see Microsoft Learn,
    // how-to-use-mlflow-azure-databricks). Use exclusive tracking with azureml-mlflow instead.
    amlWorkspaceResourceId: (enablePublicAccessWithPerimeter && !amlExists && enableAzureMachineLearning) ? resourceId(subscriptionIdDevTestProd, targetResourceGroup, 'Microsoft.MachineLearningServices/workspaces', amlName) : ''
    // Resource logs to the common Log Analytics workspace (Defender for Cloud: resource logs in Databricks).
    diagnosticSettings: [
      {
        name: 'diag-${databricksName}'
        workspaceResourceId: logAnalyticsWorkspaceOpInsight.id
        logCategoriesAndGroups: [
          {
            categoryGroup: 'allLogs'
          }
        ]
      }
    ]
  }
  dependsOn: [
    ...(!amlExists && enableAzureMachineLearning ? [amlv2] : [])
    ...(!dataFactoryExists && enableDatafactory ? [dataFactory] : [])
  ]
}

// Private workspaces (publicNetworkAccess 'Disabled' + 'NoAzureDatabricksRules') need Private Link for
// UI/REST and for the cluster relay. Not gated on databricksExists so existing workspaces are repaired.
module databricksPrivateEndpoints '../modules/databricksPrivateEndpoints.bicep' = if(enableDatabricks && !enablePublicAccessWithPerimeter) {
  name: take('07-DbxPend-${deploymentProjSpecificUniqueSuffix}', 64)
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  params: {
    workspaceName: databricksName
    location: location
    tags: tagsProject
    subnetResourceId: resourceId(subscriptionIdDevTestProd, vnetResourceGroupName, 'Microsoft.Network/virtualNetworks/subnets', vnetName, genaiSubnetName)
    // Central hub DNS: the DeployIfNotExists policy owns the zone groups.
    privateDnsZoneResourceId: centralDnsZoneByPolicyInHub ? '' : privateLinksDnsZones.azuredatabricks.id
    enableBrowserAuthentication: enableDatabricksBrowserAuthPrivateEndpoint
  }
  dependsOn: [
    ...(!databricksExists && enableDatabricks ? [databricks] : [])
  ]
}

// ============== MACHINE LEARNING RBAC + AML to access STORAGE ==============
module rbacAmlv2Storage '../modules/rbacStorageAml.bicep' = if(!amlExists && enableAzureMachineLearning) {
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  name: take('07-rbacAmlv2Storage${deploymentProjSpecificUniqueSuffix}', 64)
  params: {
    storageAccountName: storageAccount1001Name
    userObjectIds: p011_genai_team_lead_array
    azureMLworkspaceName: amlName
    servicePrincipleAndMIArray: spAndMiArray
    useAdGroups: useAdGroups
    user2Storage: true
  }
  dependsOn: [
    ...(!amlExists && enableAzureMachineLearning ? [amlv2] : [])
    ...(!dataFactoryExists && enableDatafactory ? [dataFactory] : [])
  ]
}

// ============== MACHINE LEARNING RBAC + ADF to access AML ==============

module rbacAmlv2SPsAndADF '../modules/machinelearningRBAC.bicep' = if(!amlExists && enableAzureMachineLearning) {
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  name: take('07-rbacAmlv2SPsAndADF${deploymentProjSpecificUniqueSuffix}', 64)
  params: {
    amlName: amlName
    servicePrincipleAndMIArray: spAndMiArray
    #disable-next-line BCP318
    adfSP: enableDatafactory? dataFactory.outputs.principalId: '' // ADF Service Principal - empty if not using ADF integration
    projectADuser: ''
    additionalUserIds: p011_genai_team_lead_array
    useAdGroups: useAdGroups
  }
  dependsOn: [
    ...(!amlExists && enableAzureMachineLearning ? [amlv2] : [])
    logAnalyticsWorkspaceOpInsight
    ...(!dataFactoryExists && enableDatafactory ? [dataFactory] : [])
  ]
}

// ============== DIAGNOSTIC SETTINGS ==============

// Azure Machine Learning Diagnostic Settings
module amlDiagnostics '../modules/diagnostics/azureMachineLearningDiagnostics.bicep' = if ((!amlExists || updateDiagnosticSettings) && enableAzureMachineLearning) {
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  name: take('07-diagAML-${deploymentProjSpecificUniqueSuffix}', 64)
  params: {
    machineLearningWorkspaceName: amlName
    logAnalyticsWorkspaceId: logAnalyticsWorkspaceOpInsight.id
    diagnosticSettingLevel: diagnosticSettingLevel
  }
  dependsOn: [
    amlv2
  ]
}

// Data Factory Diagnostic Settings
module dataFactoryDiagnostics '../modules/diagnostics/dataFactoryDiagnostics.bicep' = if ((!dataFactoryExists || updateDiagnosticSettings) && enableDatafactory) {
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  name: take('07-diagDataFactory-${deploymentProjSpecificUniqueSuffix}', 64)
  params: {
    dataFactoryName: dataFactoryName
    logAnalyticsWorkspaceId: logAnalyticsWorkspaceOpInsight.id
    diagnosticSettingLevel: diagnosticSettingLevel
  }
  dependsOn: [
    dataFactory
  ]
}

// ============== OUTPUTS ==============
output dataFactoryEnabled bool = enableDatafactory

// Conditional outputs for Data Factory - only when enabled
output dataFactoryId string = enableDatafactory ? dataFactory!.outputs.adfId : ''
output dataFactoryName string = enableDatafactory ? dataFactory!.outputs.adfName : ''
output dataFactoryPrincipalId string = enableDatafactory ? dataFactory!.outputs.principalId : ''

// Data Factory managed VNet / managed private endpoints (egress). The managed PEs land
// in 'Pending' and must be APPROVED on each target resource by a post-deploy pipeline step.
output dataFactoryManagedVnetEnabled bool = (enableDatafactory && enableDatafactoryManagedVnet)
output dataFactoryManagedPrivateEndpoints array = (enableDatafactory && enableDatafactoryManagedVnet) ? dataFactory!.outputs.managedPrivateEndpoints : []

output azureMLDeployed bool = (!amlExists && enableAzureMachineLearning)
output databricksDeployed bool = (!databricksExists && enableDatabricks)
output databricksId string = (!databricksExists && enableDatabricks) ? databricks!.outputs.resourceId : ''
output databricksNameOut string = (!databricksExists && enableDatabricks) ? databricks!.outputs.name : ''
output databricksWorkspaceUrl string = (!databricksExists && enableDatabricks) ? databricks!.outputs.workspaceUrl : ''
output databricksPrivateEndpointId string = (enableDatabricks && !enablePublicAccessWithPerimeter) ? databricksPrivateEndpoints!.outputs.uiApiPrivateEndpointId : ''
