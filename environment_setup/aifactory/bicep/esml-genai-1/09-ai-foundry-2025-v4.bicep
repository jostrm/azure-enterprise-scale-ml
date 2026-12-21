targetScope = 'subscription'

// ================================================================
// AI FOUNDRY 2025 DEPLOYMENT - Phase 9 Implementation
// This file deploys the latest AI Foundry 2025 platform including:
// - Microsoft Foundry Hub with advanced capabilities: Agents. AI Gateway with private integration, Defender for AI, Capabilty host for private Agents.
// - Foundry Project: Default
// - Model deployments (GPT, embedding models)
// - Private endpoints and networking
// - RBAC and security configurations
// ================================================================

// ============== PARAMETERS ==============
@description('Environment: dev, test, prod')
@allowed(['dev', 'test', 'prod'])
param env string
param containerAppsEnvExists bool = false
@description('Project number (e.g., "005")')
param projectNumber string

@description('Internal only: validated exact names of existing project and Container Apps managed identities in the project resource group. Empty values retain computed naming.')
param resolvedManagedIdentityNames object = {}

@description('Location for all resources')
param location string

@description('Location suffix (e.g., "weu", "swc")')
param locationSuffix string

@description('Common resource suffix (e.g., "-001")')
param commonResourceSuffix string

@description('Project-specific resource suffix')
param resourceSuffix string

// FOUNDRY
@description('Enable AI Foundry 2 features')
param enableAIFoundry bool = false
param aiFoundryV2Exists bool = false
param enableAIFactoryCreatedDefaultProjectForAIFv2 bool = true
param aiFoundryV2ProjectExists bool = false
// 2 phase logic & flags
param foundryV22AccountOnly bool = false
param useAVMFoundry bool = false // https://github.com/Azure/bicep-registry-modules/tree/main/avm/ptn/ai-ml/ai-foundry#example-5-waf-aligned
param updateAIFoundry bool = false
param addAIFoundry bool = false

@description('Diagnostic setting level for monitoring and logging')
@allowed(['gold', 'silver', 'bronze'])
param diagnosticSettingLevel string = 'silver'
@description('Logging: true for one run rewrites ESAF\'s diagnostic settings, by the same names, on resources that already exist, for example after enableHubLoggingWorkspace changed. Default false: a setting is created with its resource.')
param updateDiagnosticSettings bool = false
@description('Log Analytics workspace of this environment, resolved by 01-foundation (modules/common/logging.bicep) and passed by the pipeline. Empty: the common workspace of this environment, as before.')
param logAnalyticsWorkspaceId string = ''
var laTargetSet = startsWith(logAnalyticsWorkspaceId, '/subscriptions/')
var laTargetParts = split('${logAnalyticsWorkspaceId}/////////', '/')

@description('Contributor role ID for RBAC assignments. Default is the built-in Contributor role.')
param contributorRoleId string = 'b24988ac-6180-42a0-ab88-20f7382dd24c'

@description('Do not assign Contributor or its custom replacement to project users/groups.')
param disableContributorAccessForUsers bool = false
@description('Do not assign RBAC Administrator at project RG scope to users/groups.')
param disableRBACAdminOnRGForUsers bool = true

@description('Enable Capability host for AI Foundry - BYO network and resources for thread, vector, storage')
param enableCaphost bool = true
@description('Enable AI Search integration')
param enableAISearch bool = true
@description('Enable shared private link connections from Azure AI Search')
param enableAISearchSharedPrivateLink bool = true

@description('Enable Customer Managed Keys (CMK) encryption')
param cmk bool = false

@description('Disable CMK for AI Foundry even when cmk is true. Foundry does not respect AI Search CMK contract at runtime.')
param cmkDisableForFoundry bool = false

@description('Name of the Customer Managed Key in Key Vault')
param cmkKeyName string = ''

@description('Version of the Customer Managed Key in Key Vault')
param cmkKeyVersion string = ''

@description('Enable Cosmos DB integration; also enabled as a dependency when the Foundry capability host is enabled.')
param enableCosmosDB bool = false

// AI Models deployment parameters
@description('Whether to deploy GPT-X model')
param deployModel_gpt_X bool = false
@description('GPT-X model name if deploying')
param modelGPTXName string = 'gpt-5.4-mini'
@description('GPT-X model version if deploying')
param modelGPTXVersion string = '2026-03-17'
@allowed(['Standard','DataZoneStandard','GlobalStandard'])
param modelGPTXSku string = 'DataZoneStandard'
@description('TPM:Tokens per Minute Rate Limit in K=1000) 30 meaning 30K')
param modelGPTXCapacity int = 30

@description('Whether to deploy text-embedding-ada-002 model')
param deployModel_text_embedding_ada_002 bool = false
@description('Whether to deploy text-embedding-3-large model')
param deployModel_text_embedding_3_large bool = false
@description('Whether to deploy text-embedding-3-small model')
param deployModel_text_embedding_3_small bool = true
@description('Default capacity for embedding models')
param default_embedding_capacity int = 45

@description('Default capacity for GPT models')
param default_gpt_capacity int = 80
@description('Whether to deploy GPT-4o model')
param deployModel_gpt_4o bool = false
param default_gpt_4o_version string = '2024-11-20'// '2024-11-20'
@description('Whether to deploy GPT-5.4-mini model')
param deployModel_gpt_54_mini bool = true
param default_gpt_54_mini_version string = '2026-03-17'

@description('Default SKU for models')
@allowed(['Standard','DataZoneStandard','GlobalStandard'])
param default_model_sku string = 'DataZoneStandard'

// Security and networking
param enablePublicAccessWithPerimeter bool = false
param centralDnsZoneByPolicyInHub bool = false
@description('Disable local (API key / "admin account") authentication on the AI Foundry/AI Services account, forcing Entra ID (AAD) only. Default true keeps key auth disabled. Set false to allow local API keys (some orgs require keys, others forbid them by policy).')
param disableLocalAuth bool = true

// ============================================================================
// PS-Networking: Needs to be here, even if not used, since .JSON file
// ============================================================================
@description('Required subnet IDs from subnet calculator: genai-1')
param genaiSubnetId string
param aksSubnetId string
param acaSubnetId string
@description('Optional subnets from subnet calculator: all')
param aca2SubnetId string = ''
param aks2SubnetId string = ''
@description('App Service / Function VNet integration subnet (delegated to Microsoft.Web/serverFarms)')
param webappSubnetId string = ''
param logicappSubnetId string = ''
@description('if projectype is not genai-1, but instead all')
param dbxPubSubnetName string = ''
param dbxPrivSubnetName string = ''

// Networking parameters for calculation
param vnetNameBase string
param vnetResourceGroup_param string = ''
param vnetNameFull_param string = ''
param network_env string = ''
param common_subnet_name string
param subnetCommon string = ''

// Private DNS configuration
param privDnsSubscription_param string = ''
param privDnsResourceGroup_param string = ''

// Resource group configuration
param commonResourceGroup_param string = ''

// Tags
param tagsProject object = {}

// Dependencies and naming
param aifactorySuffixRG string
param commonRGNamePrefix string
param aifactorySalt10char string = ''
param randomValue string
param technicalAdminsObjectID string = ''
param technicalAdminsEmail string = ''
param subscriptionIdDevTestProd string = subscription().subscriptionId
param projectPrefix string = 'esml-'
param projectSuffix string = '-rg'
param addAISearch bool = false

// Seeding Key Vault parameters
param inputKeyvault string
param inputKeyvaultResourcegroup string
param inputKeyvaultSubscription string
param projectServicePrincipleOID_SeedingKeyvaultName string
param useAdGroups bool = true

param IPwhiteList string = ''
param enablePublicGenAIAccess bool = false

var effectiveEnableCaphost = enableCaphost
var effectiveEnableAISearch = enableAISearch || (enableCaphost && enableAIFoundry)
var effectiveEnableCosmosDB = enableCosmosDB || (enableCaphost && enableAIFoundry)
param allowPublicAccessWhenBehindVnet bool = false
@description('Disable agent network injection even when agentSubnetResourceId is provided.')
param disableAgentNetworkInjection bool = false
@description('Common resource name identifier. Default is "esml-common"')
param commonResourceName string = 'esml-common'
@description('Optional existing API Management resource ID used for private endpoint wiring.')
param apiManagementResourceId string = ''
param enableDefenderforAISubLevel bool = false
param enableDefenderforAIResourceLevel bool = false

// ============== VARIABLES ==============

// Note: Ensure useAdGroups is set correctly based on your principal types
// If you're using Azure AD Groups, set useAdGroups = true
// If you're using individual users, set useAdGroups = false
// Mismatch will cause: UnmatchedPrincipalType error

// Calculated variables
var projectName = 'prj${projectNumber}'
var commonResourceGroup = !empty(commonResourceGroup_param) ? commonResourceGroup_param : '${commonRGNamePrefix}${commonResourceName}-${locationSuffix}-${env}${aifactorySuffixRG}'
var targetResourceGroup = '${commonRGNamePrefix}${projectPrefix}${replace(projectName, 'prj', 'project')}-${locationSuffix}-${env}${aifactorySuffixRG}${projectSuffix}'

// Networking calculations
var vnetNameFull = !empty(vnetNameFull_param) ? replace(vnetNameFull_param, '<network_env>', network_env) : '${vnetNameBase}-${locationSuffix}-${env}${commonResourceSuffix}'
var vnetResourceGroupName = !empty(vnetResourceGroup_param)? replace(vnetResourceGroup_param, '<network_env>', network_env) : commonResourceGroup

// Private DNS calculations
var privDnsResourceGroupName = (!empty(privDnsResourceGroup_param) && centralDnsZoneByPolicyInHub) ? privDnsResourceGroup_param : vnetResourceGroupName
var privDnsSubscription = (!empty(privDnsSubscription_param) && centralDnsZoneByPolicyInHub) ? privDnsSubscription_param : subscriptionIdDevTestProd

// Random salt for unique naming
var randomSalt = substring(uniqueString(subscription().subscriptionId, targetResourceGroup), 0, 5)
var deploymentProjSpecificUniqueSuffix = '${projectName}${env}${randomSalt}'

// Cosmos DB is required for AI Foundry/Project when agent network injection is enabled
// OR when Capability Host is enabled (caphost needs Cosmos for thread storage).
// Reference: microsoft-foundry/foundry-samples/15-private-network-standard-agent-setup
var useCosmosForFoundry = effectiveEnableCosmosDB && (!disableAgentNetworkInjection || effectiveEnableCaphost)

// Subnet calculations
var commonSubnetPends = subnetCommon != '' ? replace(subnetCommon, '<network_env>', network_env) : common_subnet_name

var ipWhitelist_array = !empty(IPwhiteList) ? split(IPwhiteList, ',') : []
var filteredIpWhitelist_array = filter(ipWhitelist_array, ip => length(ip) > 5)
var processedIpRules_ensure_32 = [for ip in filteredIpWhitelist_array: {
  action: 'Allow'
  value: contains(ip, '/') ? ip : '${ip}/32'
}]

var processedIpRules_remove32 = [for ip in filteredIpWhitelist_array: {
  action: 'Allow'
  value: endsWith(ip, '/32') ? substring(ip, 0, length(ip) - 3) : ip
}]

// Get the subnet resource ID for the common subnet used for private endpoints
#disable-next-line no-unused-existing-resources
resource commonSubnet 'Microsoft.Network/virtualNetworks/subnets@2023-04-01' existing = {
  name: '${vnetNameFull}/${commonSubnetPends}'
  scope: resourceGroup(subscriptionIdDevTestProd, vnetResourceGroupName)
}

// ============================================================================
// AI Factory - naming convention (imported from shared module)
// ============================================================================
module namingConvention '../modules/common/CmnAIfactoryNaming.bicep' = {
  name: take('09-naming-${targetResourceGroup}', 64)
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  params: {
    resolvedManagedIdentityNames: resolvedManagedIdentityNames
    env: env
    projectNumber: projectNumber
    locationSuffix: locationSuffix
    commonResourceSuffix: commonResourceSuffix
    resourceSuffix: resourceSuffix
    aifactorySalt10char: aifactorySalt10char
    randomValue: randomValue
    aifactorySuffixRG: aifactorySuffixRG
    commonRGNamePrefix: commonRGNamePrefix
    technicalAdminsObjectID: technicalAdminsObjectID
    technicalAdminsEmail: technicalAdminsEmail
    commonResourceGroupName: commonResourceGroup
    subscriptionIdDevTestProd: subscriptionIdDevTestProd
    acaSubnetId: acaSubnetId
    aksSubnetId:aksSubnetId
    genaiSubnetId:genaiSubnetId
    aca2SubnetId: aca2SubnetId
    aks2SubnetId: aks2SubnetId
  }
}

resource commonResourceGroupRef 'Microsoft.Resources/resourceGroups@2024-07-01' existing = {
  name: commonResourceGroup
  scope: subscription(subscriptionIdDevTestProd)
}

// ============================================================================
// LOG ANALYTICS WORKSPACE - Fetch existing for diagnostic settings
// ============================================================================
var cmnName_Static = 'cmn'
var uniqueInAIFenv_Static = substring(uniqueString(commonResourceGroupRef.id), 0, 5)
var laWorkspaceName_Static = 'la-${cmnName_Static}-${locationSuffix}-${env}-${uniqueInAIFenv_Static}${commonResourceSuffix}'
resource logAnalyticsWorkspace 'Microsoft.OperationalInsights/workspaces@2023-09-01' existing = {
  name: laTargetSet ? laTargetParts[8] : laWorkspaceName_Static
  scope: resourceGroup(laTargetSet ? laTargetParts[2] : subscriptionIdDevTestProd, laTargetSet ? laTargetParts[4] : commonResourceGroup)
}

// ============================================================================
// SPECIAL - Get PRINICPAL ID from KV. Needs static name in existing
// ============================================================================

var miPrjName = namingConvention.outputs.miPrjName
module getProjectMIPrincipalId '../modules/get-managed-identity-info.bicep' = {
  name: take('09-getMI-${deploymentProjSpecificUniqueSuffix}', 64)
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  params: {
    managedIdentityName: miPrjName
  }
}

var var_miPrj_PrincipalId = getProjectMIPrincipalId.outputs.principalId

var miAcaName = namingConvention.outputs.miACAName
module getAcaMIPrincipalId '../modules/get-managed-identity-info.bicep' = {
  name: take('09-getAcaMI-${deploymentProjSpecificUniqueSuffix}', 64)
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  params: {
    managedIdentityName: miAcaName
  }
}

var var_miAca_PrincipalId = getAcaMIPrincipalId.outputs.principalId

resource externalKv 'Microsoft.KeyVault/vaults@2024-11-01' existing = {
  name: inputKeyvault
  scope: resourceGroup(inputKeyvaultSubscription, inputKeyvaultResourcegroup)
}


// Get the Key Vault secret as a string using reference function
module spAndMI2ArrayModule '../modules/spAndMiArray.bicep' = {
  name: take('09-spAndMI2Array-${targetResourceGroup}', 64)
  scope: resourceGroup(subscriptionIdDevTestProd,targetResourceGroup)
  params: {
    managedIdentityOID: var_miPrj_PrincipalId
    // SP removal support: ignore the SP OID seeding secret when its name is empty or a placeholder (<todo>/<optional>) -> spAndMiArray yields an MI-only array
    servicePrincipleOIDFromSecret: (!empty(projectServicePrincipleOID_SeedingKeyvaultName) && !contains(toLower(projectServicePrincipleOID_SeedingKeyvaultName), '<todo>') && !contains(toLower(projectServicePrincipleOID_SeedingKeyvaultName), '<optional>')) ? externalKv.getSecret(projectServicePrincipleOID_SeedingKeyvaultName) : ''
  }
  dependsOn: [
      getProjectMIPrincipalId
  ]
}
#disable-next-line BCP318
var spAndMiArray = spAndMI2ArrayModule.outputs.spAndMiArray

// Dont Add: aif2x46jfec0 where 'x46jfec0' is from take(replace(toLower('aif2${uniqueInAIFenv}${cleanRandomValue}'), '-', ''),12) 
// Add: aif21ec07673 where take('aif2-p${projectNumber}${lastSuffixChar}${cleanRandomValue}',12)
var aifV2Name = addAIFoundry? namingConvention.outputs.aifV2NameAdd: namingConvention.outputs.aifV2Name
var aifV2ProjectName = addAIFoundry? namingConvention.outputs.aifV2PrjNameAdd: namingConvention.outputs.aifV2PrjName 

var storageAccount1001Name = namingConvention.outputs.storageAccount1001Name
var storageAccount2001Name = namingConvention.outputs.storageAccount2001Name
var projectCapHostName  = '${replace(aifV2Name, '-', '')}caphost' // Caphost name must be globally unique, so we derive it from the Foundry name with no dashes
var defaultProjectName = enableAIFactoryCreatedDefaultProjectForAIFv2 ? aifV2ProjectName : '${aifV2ProjectName}def'
var defaultProjectDescription = 'Enterprise Scale AI Factory (v1.24) Foundry creation of project for with enterprise grade security and your corp networking.'

// Private DNS zones
module CmnZones '../modules/common/CmnPrivateDnsZones.bicep' = {
  name: take('09-getPrivDnsZ-${targetResourceGroup}', 64)
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  params: {
    location: location
    privDnsResourceGroupName: privDnsResourceGroupName
    privDnsSubscription: privDnsSubscription
  }
}
var privateLinksDnsZones = CmnZones.outputs.privateLinksDnsZones

resource existingTargetRG 'Microsoft.Resources/resourceGroups@2025-04-01' existing = {
  name: targetResourceGroup
  scope: subscription(subscriptionIdDevTestProd)
}

// ============== AI FOUNDRY V2 - 2025 ==============

// Dynamically build array of models to deploy based on parameters
var aiModels = concat(
  deployModel_gpt_X ? [{
    modelName: modelGPTXName
    version: modelGPTXVersion
    capacity: modelGPTXCapacity
    skuLocation: modelGPTXSku
  }] : [],
  deployModel_gpt_54_mini ? [{
    modelName: 'gpt-5.4-mini'
    version: default_gpt_54_mini_version
    capacity: default_gpt_capacity
    skuLocation: 'DataZoneStandard'
  }] : [],
  deployModel_gpt_4o ? [{
    modelName: 'gpt-4o'
    version: default_gpt_4o_version
    capacity: default_gpt_capacity
    skuLocation: default_model_sku
  }] : [],
  deployModel_text_embedding_ada_002 ? [{
    modelName: 'text-embedding-ada-002'
    version: '2'
    capacity: default_embedding_capacity
    skuLocation: default_model_sku
  }] : [],
  deployModel_text_embedding_3_large ? [{
    modelName: 'text-embedding-3-large'
    version: '1'
    capacity: default_embedding_capacity
    skuLocation: default_model_sku
  }] : [],
  deployModel_text_embedding_3_small ? [{
    modelName: 'text-embedding-3-small'
    version: '1'
    capacity: default_embedding_capacity
    skuLocation: default_model_sku
  }] : []
)

// Extract DNS zone IDs to ensure they are resolved as string literals
var openaiDnsZoneId = privateLinksDnsZones.openai.id
var cognitiveServicesDnsZoneId = privateLinksDnsZones.cognitiveservices.id

var aiFoundryZones = !enablePublicAccessWithPerimeter? [
  openaiDnsZoneId
  cognitiveServicesDnsZoneId
] : []

// Only create networkAcls when there are IP rules OR when public access is explicitly enabled
var shouldCreateNetworkAcls = !empty(processedIpRules_remove32) || enablePublicGenAIAccess || enablePublicAccessWithPerimeter || allowPublicAccessWhenBehindVnet

var networkAclVirtualNetworkRules = concat(
  [
    {
      id: genaiSubnetId
      ignoreMissingVnetServiceEndpoint: true // keep true so service endpoint isn’t required
    }
  ],
  !empty(aca2SubnetId) ? [
    {
      id: aca2SubnetId
      ignoreMissingVnetServiceEndpoint: true
    }
  ] : []
)

var networkAcls = shouldCreateNetworkAcls ? {
  defaultAction: enablePublicGenAIAccess && empty(processedIpRules_remove32) ? 'Allow' : 'Deny'
  virtualNetworkRules: networkAclVirtualNetworkRules
  ipRules: empty(processedIpRules_remove32) ? [] : processedIpRules_remove32
} : null

var networkAclsEmpty = {
  defaultAction: 'Deny'
  virtualNetworkRules: []
  ipRules: []
}

var networkAclsObject = networkAcls

// ============================================================================
// COGNITIVE SERVICES & OPENAI ROLE ASSIGNMENTS
// ============================================================================

var p011_genai_team_lead_array = namingConvention.outputs.p011_genai_team_lead_array

// Foundry-only and existing-project runs need the same RG access as task 100.
// Reuse its assignment IDs so running both phases is idempotent.
module rbacResourceGroupUsers '../modules/resourceGroupRbacUsers.bicep' = if (enableAIFoundry && !foundryV22AccountOnly) {
  name: take('09-rbacRGUsers-${deploymentProjSpecificUniqueSuffix}', 64)
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  params: {
    resourceGroupId: resourceId(subscriptionIdDevTestProd, 'Microsoft.Resources/resourceGroups', targetResourceGroup)
    userObjectIds: union(p011_genai_team_lead_array, p011_genai_team_lead_array)
    servicePrincipleAndMIArray: union(spAndMiArray, spAndMiArray)
    useAdGroups: useAdGroups
    disableContributorAccessForUsers: disableContributorAccessForUsers
    disableRBACAdminOnRGForUsers: disableRBACAdminOnRGForUsers
    contributorRoleId: contributorRoleId
  }
}

// Cognitive Services and OpenAI role definition IDs
var cognitiveServicesContributorRoleId = '25fbc0a9-bd7c-42a3-aa1a-3b75d497ee68' // Cognitive Services Contributor
var cognitiveServicesUserRoleId = 'a97b65f3-24c7-4388-baec-2e87135dc908' // Cognitive Services User  
var openAIContributorRoleId = 'a001fd3d-188f-4b5d-821b-7da978bf7442' // Cognitive Services OpenAI Contributor
var openAIUserRoleId = '5e0bd9bd-7b93-4f28-af87-19fc36ad61bd' // Cognitive Services OpenAI User
var azureAIDeveloperRoleId = '64702f94-c441-49e6-a78b-ef80e0188fee' // Azure AI Developer - CRITICAL for Chat with data
var cognitiveServicesDataContributorRoleId = '19c28022-e58e-450d-a464-0b2a53034789' // Cognitive Services Data Contributor (Preview)

// Additional roles for complete AI Foundry functionality
var keyVaultSecretsUserRoleId = '4633458b-17de-408a-b874-0445c86b69e6' // Key Vault Secrets User - for Agent secrets
var keyVaultContributorRoleId = 'f25e0fa2-a7c8-4377-a976-54943a77a395' // Key Vault Contributor - for managing secrets
var keyVaultSecretsOfficerRoleId = 'b86a8fe4-44ce-4948-aee5-eccb2c155cd7' // Key Vault Secrets Officer - for Agent operations
// contributorRoleId is now a parameter - see top of file
var readerRoleId = 'acdd72a7-3385-48ef-bd42-f606fba81ae7' // Reader - for resource access

@description('RBAC Security Phase 7 deployment completed successfully')
output rbacSecurityPhaseCompleted bool = true


var cleanRandomValue2 = take(namingConvention.outputs.randomSalt,2)
var needsAISearch = effectiveEnableAISearch
var safeNameAISearchOrg = needsAISearch ? namingConvention.outputs.safeNameAISearch: ''
var safeNameAISearchBase = (needsAISearch && !empty(safeNameAISearchOrg))
  ? take(safeNameAISearchOrg, max(length(safeNameAISearchOrg) - 3, 0))
  : ''

var safeNameAISearchSuffix = (needsAISearch && !empty(safeNameAISearchOrg))
  ? substring(
      safeNameAISearchOrg,
      max(length(safeNameAISearchOrg) - 3, 0),
      min(3, length(safeNameAISearchOrg))
    )
  : ''

var aiSearchName = (needsAISearch && !empty(safeNameAISearchOrg))
  ? take(
      addAISearch
        ? '${safeNameAISearchBase}${cleanRandomValue2}${safeNameAISearchSuffix}'
        : safeNameAISearchOrg,
      60
    )
  : ''

  
// Get AI Search principal ID conditionally
module getAISearchInfo '../modules/get-ai-search-info.bicep' = if (needsAISearch && !foundryV22AccountOnly) {
  name: take('09-getAISearch-${deploymentProjSpecificUniqueSuffix}', 64)
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  params: {
    aiSearchName: aiSearchName
  }
}

var aiSearchPrincipalId = needsAISearch ? getAISearchInfo!.outputs.principalId : ''

// Get AI Foundry principal ID when account exists and we're not updating it
// This avoids ARM template 'reference' function errors when accessing existing resource properties directly
module getAIFoundryInfo '../modules/get-ai-foundry-info.bicep' = if (aiFoundryV2Exists && !updateAIFoundry && !cmkForFoundry && enableAIFoundry && !foundryV22AccountOnly) {
  name: take('09-getAIFoundry-${deploymentProjSpecificUniqueSuffix}', 64)
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  params: {
    aiFoundryAccountName: aifV2Name
  }
}

// Create role assignments module to build the dynamic array
module roleAssignmentsBuilder '../modules/csFoundry/buildRoleAssignments.bicep' = if(enableAIFoundry && !foundryV22AccountOnly && (!aiFoundryV2Exists || updateAIFoundry)) {
  name: take('09-roleBuilder-${deploymentProjSpecificUniqueSuffix}', 64)
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  params: {
    userObjectIds: p011_genai_team_lead_array
    servicePrincipalIds: spAndMiArray
    cognitiveServicesUserRoleId: cognitiveServicesUserRoleId
    cognitiveServicesContributorRoleId: cognitiveServicesContributorRoleId
    openAIUserRoleId: openAIUserRoleId
    openAIContributorRoleId: openAIContributorRoleId
    azureAIDeveloperRoleId: azureAIDeveloperRoleId // Add Azure AI Developer role
    cognitiveServicesDataContributorRoleId: cognitiveServicesDataContributorRoleId // Cognitive Services Data Contributor (Preview)
    keyVaultSecretsUserRoleId: keyVaultSecretsUserRoleId // Add Key Vault roles
    keyVaultContributorRoleId: keyVaultContributorRoleId
    storageBlobDataReaderRoleId: '2a2b9908-6ea1-4ae2-8e65-a410df84e7d1' // Storage Blob Data Reader for AI Search
    useAdGroups: useAdGroups
    enableAISearch: needsAISearch
    aiSearchPrincipalId: aiSearchPrincipalId
  }
  dependsOn: [
    spAndMI2ArrayModule
    namingConvention
    ...(requiresAcaDelegation ? [subnetDelegationAca] : [])
  ]
}

#disable-next-line BCP318
var aiFoundryRoleAssignments = (enableAIFoundry && (!aiFoundryV2Exists || updateAIFoundry || !foundryV22AccountOnly)) ? roleAssignmentsBuilder.outputs.roleAssignments : []

var aiFoundryDeployments = [
  for model in aiModels: {
    name: model.modelName
    model: {
      name: model.modelName
      format: 'OpenAI'
      version: model.version
    }
    sku: {
      name: model.skuLocation
      capacity: model.capacity
    }
    raiPolicyName: 'Microsoft.DefaultV2'
    versionUpgradeOption: 'OnceNewDefaultVersionAvailable'
  }
]

// Customer Managed Key (CMK) configuration - applies to all AI Foundry deployments
var cmkForFoundry = cmk && !cmkDisableForFoundry
var customerManagedKey = cmkForFoundry ? {
  keyName: cmkKeyName
  keyVaultResourceId: resourceId(inputKeyvaultSubscription, inputKeyvaultResourcegroup, 'Microsoft.KeyVault/vaults', inputKeyvault)
  userAssignedIdentityResourceId: resourceId(subscriptionIdDevTestProd, targetResourceGroup, 'Microsoft.ManagedIdentity/userAssignedIdentities', miPrjName)
} : null

var hasModelDeploymentsV22 = length(aiFoundryDeployments) > 0
// Compatibility values only: an empty selection still passes deployDefaultModel=false.
var defaultModelDeploymentV22 = hasModelDeploymentsV22 ? aiFoundryDeployments[0] : {
  name: 'gpt-5.4-mini'
  model: {
    name: 'gpt-5.4-mini'
    format: 'OpenAI'
    version: '2026-03-17'
  }
  sku: {
    name: 'DataZoneStandard'
    capacity: default_gpt_capacity
  }
  raiPolicyName: 'Microsoft.DefaultV2'
  versionUpgradeOption: 'OnceNewDefaultVersionAvailable'
}
var extraModelDeploymentsV22 = (hasModelDeploymentsV22 && length(aiFoundryDeployments) > 1) ? skip(aiFoundryDeployments, 1) : []
var defaultModelNameV22 = string(defaultModelDeploymentV22.model.name)
var defaultModelFormatV22 = string(defaultModelDeploymentV22.model.format)
var defaultModelVersionV22 = string(defaultModelDeploymentV22.model.version)
var defaultModelSkuNameV22 = string(defaultModelDeploymentV22.sku.name)
var defaultModelCapacityV22 = int(defaultModelDeploymentV22.sku.capacity)

var aiFoundryNetworkingConfig = union({
  aiServicesPrivateDnsZoneResourceId: privateLinksDnsZones.servicesai.id
  cognitiveServicesPrivateDnsZoneResourceId: cognitiveServicesDnsZoneId
  openAiPrivateDnsZoneResourceId: openaiDnsZoneId
}, (!disableAgentNetworkInjection && !empty(aca2SubnetId)) ? {
  agentServiceSubnetResourceId: aca2SubnetId
} : {})

var aiFoundryDefinitionBase = {
  baseName: aifV2Name
  includeAssociatedResources: false
  location: location
  enableTelemetry: false
  tags: tagsProject
  privateEndpointSubnetResourceId: genaiSubnetId
  aiModelDeployments: aiFoundryDeployments
  aiFoundryConfiguration: {
    accountName: aifV2Name
    allowProjectManagement: true
    createCapabilityHosts: effectiveEnableCaphost
    location: location
    disableLocalAuth: disableLocalAuth
    networking: aiFoundryNetworkingConfig
    project: {
      name: defaultProjectName
      displayName: defaultProjectName
    }
    roleAssignments: aiFoundryRoleAssignments
    sku: 'S0'
  }
}

var aiFoundryDefinition = union(
  aiFoundryDefinitionBase,
  deployAvmFoundry && needsAISearch ? {
    aiSearchConfiguration: {
      existingResourceId: resourceId(subscriptionIdDevTestProd, targetResourceGroup, 'Microsoft.Search/searchServices', aiSearchName)
      // privateDnsZoneResourceId: privateLinksDnsZones.searchService.id // Disabled to prevent duplicate PE creation
      roleAssignments: []
    }
  } : {},
  deployAvmFoundry ? {
    keyVaultConfiguration: {
      existingResourceId: resourceId(subscriptionIdDevTestProd, targetResourceGroup, 'Microsoft.KeyVault/vaults', namingConvention.outputs.keyvaultName)
      // privateDnsZoneResourceId: privateLinksDnsZones.vault.id // Disabled to prevent duplicate PE creation
      roleAssignments: []
    }
    storageAccountConfiguration: {
      existingResourceId: resourceId(subscriptionIdDevTestProd, targetResourceGroup, 'Microsoft.Storage/storageAccounts', storageAccount1001Name)
      // blobPrivateDnsZoneResourceId: privateLinksDnsZones.blob.id // Disabled to prevent duplicate PE creation
      roleAssignments: []
    }
    storageAccountSecondaryConfiguration: {
      existingResourceId: resourceId(subscriptionIdDevTestProd, targetResourceGroup, 'Microsoft.Storage/storageAccounts', storageAccount2001Name)
      // blobPrivateDnsZoneResourceId: privateLinksDnsZones.blob.id // Disabled to prevent duplicate PE creation
      roleAssignments: []
    }
  } : {},
  deployAvmFoundry && useCosmosForFoundry ? {
    cosmosDbConfiguration: {
      existingResourceId: resourceId(subscriptionIdDevTestProd, targetResourceGroup, 'Microsoft.DocumentDB/databaseAccounts', namingConvention.outputs.cosmosDBName)
      // privateDnsZoneResourceId: privateLinksDnsZones.cosmosdbnosql.id // Disabled to prevent duplicate PE creation
      roleAssignments: []
    }
  } : {}
)

// Subnet delegation for Container Apps (agent network injection)
// -----------------------------------------------------------------
// This module ensures the ACA-002 subnet is delegated to Microsoft.App/environments,
// which the auto-provisioned (invisible) ACA environment behind the AI Foundry agent
// service requires. It must run BOTH when:
//   (a) job-1 created the subnet via 31-network.bicep (delegation is baked in there) —
//       this acts as an idempotent re-assertion, AND
//   (b) BYO_subnets = true / sntAca002Exists = true, i.e. job-1 did NOT create the
//       subnet — here this module is the ONLY place that guarantees the delegation.
//
// To support BYO across different VNet/RG/subscription than the naming convention,
// we parse aca2SubnetId when provided and target that exact resource. The underlying
// subnetDelegation.bicep preserves existing NSG/routeTable/serviceEndpoints and is
// idempotent in ARM when the delegation already matches.
var aca2SubnetSegmentsRaw = split(aca2SubnetId, '/')
// Pad to guarantee Bicep can safely index positions 2/4/8/10 at compile time even
// when aca2SubnetId is empty (split('', '/') returns ['']).
var aca2SubnetSegments = concat(aca2SubnetSegmentsRaw, ['', '', '', '', '', '', '', '', '', '', ''])
var aca2SubnetIdParsed = length(aca2SubnetSegmentsRaw) >= 11
var aca2SubnetTargetSubId = aca2SubnetIdParsed ? aca2SubnetSegments[2] : subscriptionIdDevTestProd
var aca2SubnetTargetRg    = aca2SubnetIdParsed ? aca2SubnetSegments[4] : vnetResourceGroupName
var aca2SubnetTargetVnet  = aca2SubnetIdParsed ? aca2SubnetSegments[8] : vnetNameFull
var aca2SubnetName        = aca2SubnetIdParsed ? aca2SubnetSegments[10] : namingConvention.outputs.aca2SubnetName
var requiresAcaDelegation = enableAIFoundry && !aiFoundryV2Exists && !disableAgentNetworkInjection && !empty(aca2SubnetId)
module subnetDelegationAca '../modules/subnetDelegation.bicep' = if (requiresAcaDelegation) {
  name: take('09-snetDelegACA${deploymentProjSpecificUniqueSuffix}', 64)
  scope: resourceGroup(aca2SubnetTargetSubId, aca2SubnetTargetRg)
  params: {
    vnetName: aca2SubnetTargetVnet
    subnetName: aca2SubnetName
    location: location
    vnetResourceGroupName: aca2SubnetTargetRg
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

// Safe domain construction to avoid InvalidDomainName errors
var safeLocation = toLower(location)

// Create location-specific domains for all regions - Azure Container Apps and MCR are widely available
var acaLocationEndpoint = '${safeLocation}.ext.azurecontainerapps.dev'
var mcrLocationEndpoint = '${safeLocation}.data.mcr.microsoft.com'

// Raw FQDN array with potential empty strings
var fqdnRaw = [
  // Private link FQDNs for networking
  'privatelink.blob.${environment().suffixes.storage}'
  'privatelink.cognitiveservices.azure.com'
  'privatelink.documents.azure.com'
  'privatelink.file.${environment().suffixes.storage}'
  'privatelink.openai.azure.com'
  'privatelink.search.windows.net'
  'privatelink.services.ai.azure.com'
  
  // Public FQDNs for specific Azure services
  // Storage Account 1 - Blob, File, Queue endpoints
  '${namingConvention.outputs.storageAccount1001Name}.blob.${environment().suffixes.storage}'
  '${namingConvention.outputs.storageAccount1001Name}.file.${environment().suffixes.storage}'
  '${namingConvention.outputs.storageAccount1001Name}.queue.${environment().suffixes.storage}'
  
  // Storage Account 2 - Blob, File, Queue endpoints
  '${namingConvention.outputs.storageAccount2001Name}.blob.${environment().suffixes.storage}'
  '${namingConvention.outputs.storageAccount2001Name}.file.${environment().suffixes.storage}'
  '${namingConvention.outputs.storageAccount2001Name}.queue.${environment().suffixes.storage}'
  
  // AI Search endpoint (conditionally included)
  needsAISearch ? '${aiSearchName}.search.windows.net' : ''
  
  // Key Vault endpoint
  '${namingConvention.outputs.keyvaultName}${environment().suffixes.keyvaultDns}'
  
  // Cosmos DB endpoint (conditionally included)
  useCosmosForFoundry ? '${namingConvention.outputs.cosmosDBName}.documents.azure.com' : ''
  
  // AI Services endpoint
  '${aifV2Name}.cognitiveservices.azure.com'
  '${aifV2Name}.openai.azure.com'
  
  // #### Azure Container Apps (ACA) required FQDNs for AI agents ####
  
  // All scenarios - Microsoft Container Registry (MCR)
  'mcr.microsoft.com'
  // '*.data.mcr.microsoft.com' - replaced with regional endpoints
  mcrLocationEndpoint // Safe location-based endpoint
  // Aspire Dashboard 
  acaLocationEndpoint // Safe location-based ACA endpoint

  // Not inACA documented but required for various functionalities, Microsoft Graph API
  'graph.microsoft.com'

   // *.identity.azure.net
  'login.identity.azure.net'
  '${tenant().tenantId}.identity.azure.net'
  'sts.identity.azure.net'

  // '*.login.microsoft.com' - replaced with environment-specific endpoints
  
  'login.microsoft.com'
  'account.login.microsoft.com'
  'portal.login.microsoft.com'
  'oauth.login.microsoft.com'
  'secure.login.microsoft.com'
  'sso.login.microsoft.com'
  'device.login.microsoft.com'
  
  // Docker Hub Registry (if needed)
  'hub.docker.com'
  'registry-1.docker.io'
  'production.cloudflare.docker.com'
]

// Filter out empty strings and remove duplicates to ensure valid FQDN list for Azure validation
var fqdnFiltered = filter(fqdnRaw, fqdnEntry => !empty(fqdnEntry))
var fqdn = reduce(fqdnFiltered, [], (current, next) => contains(current, next) ? current : union(current, [next]))

var deployAvmFoundry = useAVMFoundry && enableAIFoundry && (!aiFoundryV2Exists || updateAIFoundry || !foundryV22AccountOnly)
var shouldDeployFoundryPrivateEndpoints = !foundryV22AccountOnly && enableAIFoundry // ensures PE creation for full V21/V22 builds

// Reference to existing AI Account when it already exists from a previous deployment.
// Simplified condition: only check if account exists and Foundry is enabled.
// This ensures the resource is accessible in all scenarios where aiFoundryV2Exists=true,
// regardless of foundryV22AccountOnly, useAVMFoundry, or updateAIFoundry flags.
#disable-next-line BCP081
resource aiAccountExistingFromFirstDeployment 'Microsoft.CognitiveServices/accounts@2025-04-01-preview' existing = if(aiFoundryV2Exists && enableAIFoundry) {
  name: aifV2Name
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
}

module aiFoundry2025NoAvmV22AccountOnly '../modules/csFoundry/aiFoundry2025AvmOffApimAccount.bicep' = if(foundryV22AccountOnly && enableAIFoundry && !useAVMFoundry && !aiFoundryV2Exists) {
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  name: take('09-AifV22-NoAvmAccountOnly_${deploymentProjSpecificUniqueSuffix}', 64)
  params: {
    allowedFqdnList: fqdn // Now properly filtered to exclude empty strings
    location: location
    foundryV22AccountOnly: foundryV22AccountOnly
    aiAccountName: aifV2Name
    firstProjectName: defaultProjectName
    projectDescription: defaultProjectDescription
    displayName: defaultProjectName
    privateEndpointSubnetResourceId: genaiSubnetId
    agentSubnetResourceId: (!disableAgentNetworkInjection && !empty(aca2SubnetId)) ? aca2SubnetId : ''
    disableAgentNetworkInjection: disableAgentNetworkInjection
    agentInjectionUserAssignedIdentityResourceId: getProjectMIPrincipalId.outputs.resourceId
    allowPublicAccessWhenBehindVnet: allowPublicAccessWhenBehindVnet
    enablePublicGenAIAccess: enablePublicGenAIAccess
    ipAllowList: filteredIpWhitelist_array
    enableCapabilityHost: false // Caphost is created directly by v4 (addProjectCapabilityHost) — account caphost is auto-provisioned via networkInjections
    projectCapHost: projectCapHostName
    userRoleObjectIds: p011_genai_team_lead_array
    servicePrincipalIds: spAndMiArray
    useAdGroups: useAdGroups
    extraModelDeployments: extraModelDeploymentsV22
    modelName: defaultModelNameV22
    modelFormat: defaultModelFormatV22
    modelVersion: defaultModelVersionV22
    modelSkuName: defaultModelSkuNameV22
    modelCapacity: defaultModelCapacityV22
    enableCosmosDb: useCosmosForFoundry
    enableAISearch: needsAISearch
    enableProject: enableAIFactoryCreatedDefaultProjectForAIFv2
    centralDnsZoneByPolicyInHub: centralDnsZoneByPolicyInHub
    restrictOutboundNetworkAccess: false
    tags: tagsProject
    privateLinksDnsZones: privateLinksDnsZones
    apiManagementResourceId: apiManagementResourceId
    azureStorageAccountResourceId: resourceId(subscriptionIdDevTestProd, targetResourceGroup, 'Microsoft.Storage/storageAccounts', namingConvention.outputs.storageAccount1001Name)
    azureStorageAccountResourceIdSecondary: resourceId(subscriptionIdDevTestProd, targetResourceGroup, 'Microsoft.Storage/storageAccounts', namingConvention.outputs.storageAccount2001Name)
    azureCosmosDBAccountResourceId: useCosmosForFoundry ? resourceId(subscriptionIdDevTestProd, targetResourceGroup, 'Microsoft.DocumentDB/databaseAccounts', namingConvention.outputs.cosmosDBName) : ''
    aiSearchResourceId: needsAISearch ? resourceId(subscriptionIdDevTestProd, targetResourceGroup, 'Microsoft.Search/searchServices', aiSearchName) : ''
    customerManagedKey: customerManagedKey
    disableLocalAuth: disableLocalAuth
  }
  dependsOn: [
    existingTargetRG
    namingConvention
    getProjectMIPrincipalId
    spAndMI2ArrayModule
    CmnZones
    subnetDelegationAca
  ]
}

module aiFoundry2025NoAvmV22 '../modules/csFoundry/aiFoundry2025AvmOffApim.bicep' = if(!foundryV22AccountOnly && enableAIFoundry && !useAVMFoundry && (!aiFoundryV2Exists || updateAIFoundry || cmkForFoundry)) {
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  name: take('09-AifV22-NoAvm_${deploymentProjSpecificUniqueSuffix}', 64)
  params: {
    allowedFqdnList: fqdn // Now properly filtered to exclude empty strings
    location: location
    foundryV22AccountOnly: foundryV22AccountOnly
    aiAccountName: aifV2Name
    firstProjectName: defaultProjectName
    projectDescription: defaultProjectDescription
    displayName: defaultProjectName
    privateEndpointSubnetResourceId: genaiSubnetId
    agentSubnetResourceId: (!disableAgentNetworkInjection && !empty(aca2SubnetId)) ? aca2SubnetId : ''
    disableAgentNetworkInjection: disableAgentNetworkInjection
    agentInjectionUserAssignedIdentityResourceId: getProjectMIPrincipalId.outputs.resourceId
    allowPublicAccessWhenBehindVnet: allowPublicAccessWhenBehindVnet
    enablePublicGenAIAccess: enablePublicGenAIAccess
    ipAllowList: filteredIpWhitelist_array
    enableCapabilityHost: false // Caphost is created directly by v4 (addProjectCapabilityHost) — account caphost is auto-provisioned via networkInjections
    projectCapHost: projectCapHostName
    userRoleObjectIds: p011_genai_team_lead_array
    servicePrincipalIds: spAndMiArray
    useAdGroups: useAdGroups
    extraModelDeployments: extraModelDeploymentsV22
    deployDefaultModel: hasModelDeploymentsV22
    modelName: defaultModelNameV22
    modelFormat: defaultModelFormatV22
    modelVersion: defaultModelVersionV22
    modelSkuName: defaultModelSkuNameV22
    modelCapacity: defaultModelCapacityV22
    enableCosmosDb: useCosmosForFoundry
    enableAISearch: needsAISearch
    enableProject: enableAIFactoryCreatedDefaultProjectForAIFv2
    centralDnsZoneByPolicyInHub: centralDnsZoneByPolicyInHub
    restrictOutboundNetworkAccess: false
    tags: tagsProject
    privateLinksDnsZones: privateLinksDnsZones
    privDnsSubscription: privDnsSubscription_param
    privDnsResourceGroupName: privDnsResourceGroupName
    apiManagementResourceId: apiManagementResourceId
    azureStorageAccountResourceId: resourceId(subscriptionIdDevTestProd, targetResourceGroup, 'Microsoft.Storage/storageAccounts', namingConvention.outputs.storageAccount1001Name)
    azureStorageAccountResourceIdSecondary: resourceId(subscriptionIdDevTestProd, targetResourceGroup, 'Microsoft.Storage/storageAccounts', namingConvention.outputs.storageAccount2001Name)
    azureCosmosDBAccountResourceId: useCosmosForFoundry ? resourceId(subscriptionIdDevTestProd, targetResourceGroup, 'Microsoft.DocumentDB/databaseAccounts', namingConvention.outputs.cosmosDBName) : ''
    aiSearchResourceId: needsAISearch ? resourceId(subscriptionIdDevTestProd, targetResourceGroup, 'Microsoft.Search/searchServices', aiSearchName) : ''
    cmk: cmkForFoundry
    cmkKeyName: cmkForFoundry ? cmkKeyName : ''
    cmkKeyVersion: cmkForFoundry ? cmkKeyVersion : ''
    cmkKeyVaultResourceId: cmkForFoundry ? resourceId(inputKeyvaultSubscription, inputKeyvaultResourcegroup, 'Microsoft.KeyVault/vaults', inputKeyvault) : ''
    disableLocalAuth: disableLocalAuth
  }
  dependsOn: [
    existingTargetRG
    namingConvention
    getProjectMIPrincipalId
    spAndMI2ArrayModule
    CmnZones
    subnetDelegationAca
  ]
}

// AVM Option
module aiFoundry2025Avm '../modules/csFoundry/aiFoundry2025AvmOn.bicep' = if(deployAvmFoundry && enableAIFoundry && (!aiFoundryV2Exists || updateAIFoundry || !foundryV22AccountOnly) && !foundryV22AccountOnly) {
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  name: take('09-AifV2-Avm_${deploymentProjSpecificUniqueSuffix}', 64)
  params: {
    aiFoundry: aiFoundryDefinition
    enableTelemetry: false
  }
  dependsOn: [
    existingTargetRG
    roleAssignmentsBuilder
    spAndMI2ArrayModule
    namingConvention
    subnetDelegationAca
  ]
}
#disable-next-line BCP081
resource aiFoundryAccountAvm 'Microsoft.CognitiveServices/accounts@2025-07-01-preview' existing = if(deployAvmFoundry && enableAIFoundry && (!aiFoundryV2Exists || updateAIFoundry || !foundryV22AccountOnly)) {
  name: aifV2Name
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
}

// Simplified: Get system-assigned managed identity principal ID based on deployment scenario
// This variable must align with actual module deployment conditions to avoid InvalidTemplate errors
// Uses helper module (getAIFoundryInfo) to avoid ARM template 'reference' function errors
#disable-next-line BCP318
var aiFoundrySystemAssignedPrincipalId = foundryV22AccountOnly
  ? aiFoundry2025NoAvmV22AccountOnly!.outputs.aiAccountPrincipalId
  : (deployAvmFoundry
      ? (aiFoundryAccountAvm!.identity!.principalId ?? '')
      // When account exists and we're not updating it, use helper module output
      : (aiFoundryV2Exists && !updateAIFoundry && !cmkForFoundry
          ? getAIFoundryInfo!.outputs.principalId
          // Otherwise use deployment module output (module will deploy in this case)
          : aiFoundry2025NoAvmV22!.outputs.aiAccountPrincipalId))

// Project module - now always enabled when projects are allowed
var projectModuleEnabled = enableAIFactoryCreatedDefaultProjectForAIFv2

module projectV21 '../modules/csFoundry/aiFoundry2025project.bicep' = if(projectModuleEnabled && enableAIFoundry && !foundryV22AccountOnly && !aiFoundryV2ProjectExists) {
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  name: take('09-AifV21_Prj_${deploymentProjSpecificUniqueSuffix}', 64)
  params: {
    name: aifV2ProjectName
    location: location
    storageName: namingConvention.outputs.storageAccount1001Name
    storageName2: namingConvention.outputs.storageAccount2001Name
    #disable-next-line BCP318
    aiFoundryV2Name: aiFoundryAccountNameOutput
    aiSearchName: needsAISearch ? aiSearchName : ''
    cosmosDBname: useCosmosForFoundry ? namingConvention.outputs.cosmosDBName : ''
    enablePublicAccessWithPerimeter: enablePublicAccessWithPerimeter
  }
  dependsOn: [
    existingTargetRG
    // Only depend on deployment modules if they're actually deploying
    ...(deployAvmFoundry ? [aiFoundry2025Avm] : [])
    ...(!foundryV22AccountOnly && enableAIFoundry && !useAVMFoundry && (!aiFoundryV2Exists || updateAIFoundry || cmkForFoundry) ? [aiFoundry2025NoAvmV22] : [])
    ...(requiresAcaDelegation ? [subnetDelegationAca] : [])
  ]
}

// AI Foundry Private Endpoints - deployed after main service
// Deploys when: not using public access, not using AVM, and in phase 2 (foundryV22AccountOnly=false)
// Executes last in both scenario 2a (APIM) and 2b (non-APIM)
module aiFoundryPrivateEndpoints '../modules/csFoundry/aiFoundry2025pend.bicep' = if(!enablePublicAccessWithPerimeter && !deployAvmFoundry && shouldDeployFoundryPrivateEndpoints && (updateAIFoundry || !foundryV22AccountOnly) && !aiFoundryV2ProjectExists) {
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  name: take('09-AifV21-PrivateEndpoints_${deploymentProjSpecificUniqueSuffix}', 64)
  params: {
    cognitiveServiceName: aiFoundryAccountNameOutput
    #disable-next-line BCP318
    cognitiveServiceId: aiFoundryV2Exists ? aiAccountExistingFromFirstDeployment!.id : aiFoundry2025NoAvmV22!.outputs.aiAccountId
    location: location
    tags: tagsProject
    privateEndpointSubnetRID: genaiSubnetId
    privateLinksDnsZones: privateLinksDnsZones
    createPrivateEndpointsAIFactoryWay: true
    centralDnsZoneByPolicyInHub: centralDnsZoneByPolicyInHub
    apiManagementResourceId: apiManagementResourceId
  }
  dependsOn: [
    ...( !foundryV22AccountOnly && enableAIFoundry && !useAVMFoundry && (!aiFoundryV2Exists || updateAIFoundry || cmkForFoundry) ? [aiFoundry2025NoAvmV22] : [])
    existingTargetRG
    ...(projectModuleEnabled ? [projectV21] : [])
    ...(projectModuleEnabled ? [assignCognitiveServicesRoles] : [])
    ...(needsAISearch ? [rbacAISearchForAIFv21] : [])
    rbacAIStorageAccountsForAIFv21
    rbacProjectKeyVaultForAIFoundry
    ...(requiresAcaDelegation ? [subnetDelegationAca] : [])
  ]
}

// ============================================================================
// AI FOUNDRY ACCOUNT DIAGNOSTIC SETTINGS
// ============================================================================
module aiFoundryAccountDiagnostics '../modules/diagnostics/cognitiveServicesDiagnostics.bicep' = if(enableAIFoundry && (!aiFoundryV2Exists || updateAIFoundry || updateDiagnosticSettings)) {
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  name: take('09-AifV2-Diagnostics_${deploymentProjSpecificUniqueSuffix}', 64)
  params: {
    cognitiveServiceName: aifV2Name
    logAnalyticsWorkspaceId: logAnalyticsWorkspace.id
    diagnosticSettingLevel: diagnosticSettingLevel
    includeAzureOpenAIUsageTelemetry: true
  }
  dependsOn: [
    ...(foundryV22AccountOnly && enableAIFoundry && !useAVMFoundry && !aiFoundryV2Exists ? [aiFoundry2025NoAvmV22AccountOnly] : [])
    ...(!foundryV22AccountOnly && enableAIFoundry && !useAVMFoundry && (!aiFoundryV2Exists || updateAIFoundry || cmkForFoundry) ? [aiFoundry2025NoAvmV22] : [])
    ...(deployAvmFoundry ? [aiFoundry2025Avm] : [])
  ]
}

#disable-next-line BCP318
var projectPrincipal = (projectModuleEnabled && enableAIFoundry && (!aiFoundryV2Exists || updateAIFoundry || !foundryV22AccountOnly) && !foundryV22AccountOnly) ? projectV21.outputs.projectPrincipalId : ''
#disable-next-line BCP318
var projectWorkspaceId = (projectModuleEnabled && enableAIFoundry && (!aiFoundryV2Exists || updateAIFoundry || !foundryV22AccountOnly) && !foundryV22AccountOnly) ? projectV21.outputs.projectWorkspaceId : ''

// Function to assign roles to users and service principals for a cognitive services account
@description('Function to assign roles to users and service principals for a cognitive services account')
module assignCognitiveServicesRoles '../modules/csFoundry/aiFoundry2025rbac.bicep' = if(projectModuleEnabled && enableAIFoundry && !foundryV22AccountOnly && !aiFoundryV2ProjectExists) {
  name: '07-AifV21_UserRBAC-${deploymentProjSpecificUniqueSuffix}'
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  params: {
    userObjectIds: p011_genai_team_lead_array
    servicePrincipalIds: spAndMiArray
    projectPrincipalId: projectPrincipal
    cognitiveServicesAccountName: aiFoundryAccountNameOutput
    cognitiveServicesContributorRoleId: cognitiveServicesContributorRoleId
    cognitiveServicesUserRoleId: cognitiveServicesUserRoleId
    openAIContributorRoleId: openAIContributorRoleId
    openAIUserRoleId: openAIUserRoleId
    cognitiveServicesDataContributorRoleId: cognitiveServicesDataContributorRoleId
    useAdGroups: useAdGroups
  }
  dependsOn: [
    spAndMI2ArrayModule
    namingConvention
    // Only depend on deployment modules if they're actually deploying
    ...(deployAvmFoundry ? [aiFoundry2025Avm] : [])
    ...(!foundryV22AccountOnly && enableAIFoundry && !useAVMFoundry && (!aiFoundryV2Exists || updateAIFoundry || cmkForFoundry) ? [aiFoundry2025NoAvmV22] : [])
    projectV21
    ...(requiresAcaDelegation ? [subnetDelegationAca] : [])
  ]
}

module rbacPreCaphost '../modules/csFoundry/aiFoundry2025caphostRbac1.bicep' = if(effectiveEnableCaphost && enableAIFactoryCreatedDefaultProjectForAIFv2 && needsAISearch && effectiveEnableCosmosDB && enableAIFoundry && !foundryV22AccountOnly && !aiFoundryV2ProjectExists) {
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  name: take('09-AifV21_RBACpreCH_${deploymentProjSpecificUniqueSuffix}', 64)
  params: {
    projectPrincipalId: projectPrincipal
    cosmosAccountName: namingConvention.outputs.cosmosDBName
  }
  dependsOn: [
    projectV21
    ...(requiresAcaDelegation ? [subnetDelegationAca] : [])
  ]
}

// Sets RBAC roles: Search Service Contributor, Search Index Data Reader, Search Index Data Contributor on AI Search for the AI Foundry system-assigned identity
var searchIndexDataReaderRoleId = '1407120a-92aa-4202-b7e9-c0e197c71c8f'
var searchIndexDataContributorRoleId = '8ebe5a00-799e-43f5-93ac-243d3dce84a7' // User, SP, AI Services, etc -> AI Search
var searchServiceContributorRoleId = '7ca78c08-252a-4471-8644-bb5ff32d4ba0' // SP, User, Search, AIHub, AIProject, App Service/FunctionApp -> AI Search
// Assign RBAC in Task 2 (when foundryV22AccountOnly=false)
// Only executes in scenario 2b (non-APIM)
module rbacAISearchForAIFv21 '../modules/csFoundry/rbacAISearchForAIFv2.bicep' = if(needsAISearch && enableAIFoundry && !foundryV22AccountOnly && !aiFoundryV2ProjectExists) {
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  name: take('09-rbacAISearch-${deploymentProjSpecificUniqueSuffix}', 64)
  params: {
    aiSearchName: aiSearchName
    aiFoundryAccountName: aifV2Name
    aiFoundryPrincipalId: aiFoundrySystemAssignedPrincipalId
    projectPrincipalId: projectModuleEnabled ? projectPrincipal : ''
    searchServiceContributorRoleId: searchServiceContributorRoleId
    searchIndexDataReaderRoleId: searchIndexDataReaderRoleId
    searchIndexDataContributorRoleId: searchIndexDataContributorRoleId
    azureAIDeveloperRoleId: azureAIDeveloperRoleId
  }
  dependsOn: [
    ...(deployAvmFoundry ? [aiFoundry2025Avm] : [])
    ...(!foundryV22AccountOnly && enableAIFoundry && !useAVMFoundry && (!aiFoundryV2Exists || updateAIFoundry) ? [aiFoundry2025NoAvmV22] : [])
    ...(aiFoundryV2Exists && !updateAIFoundry && !cmkForFoundry ? [getAIFoundryInfo] : [])
    namingConvention
    ...(projectModuleEnabled ? [projectV21] : [])
    ...(requiresAcaDelegation ? [subnetDelegationAca] : [])
  ]
}

// Grant AI Search identity Cognitive Services OpenAI User on the Foundry account
module rbacAISearchOpenAIUser '../modules/csFoundry/rbacAISearchOpenAIUserOnFoundry.bicep' = if(!foundryV22AccountOnly && needsAISearch && enableAIFoundry) {
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  name: take('09-rbacAISearchOAUser-${deploymentProjSpecificUniqueSuffix}', 64)
  params: {
    aiFoundryAccountName: aifV2Name
    aiSearchPrincipalId: aiSearchPrincipalId
    openAIUserRoleId: openAIUserRoleId
  }
  dependsOn: [
    // Ensure Foundry deployment is present before assigning RBAC
    ...(deployAvmFoundry ? [aiFoundry2025Avm] : [])
    ...(!foundryV22AccountOnly && enableAIFoundry && !useAVMFoundry && (!aiFoundryV2Exists || updateAIFoundry) ? [aiFoundry2025NoAvmV22] : [])
    getAISearchInfo
    namingConvention
    ...(requiresAcaDelegation ? [subnetDelegationAca] : [])
  ]
}

// Sets RBAC roles: Storage Blob Data Contributor, Storage File Data Privileged Contributor, Storage Queue Data Contributor on Azure Storage accounts for the AI Foundry system-assigned identity
var storageBlobDataContributorRoleId = 'ba92f5b4-2d11-453d-a403-e96b0029c9fe'
var storageFileDataPrivilegedContributorRoleId = '69566ab7-960f-475b-8e7c-b3118f30c6bd'
var storageFileDataSMBPrivilegedContributorRoleId = '0c867c2a-1d8c-454a-a3db-ab2ea1bdc8bb'
var storageQueueDataContributorRoleId = '974c5e8b-45b9-4653-ba55-5f855dd0fb88'
// Assign RBAC in Task 2 (when foundryV22AccountOnly=false)
// Only executes in scenario 2b (non-APIM)
module rbacAIStorageAccountsForAIFv21 '../modules/csFoundry/rbacAIStorageAccountsForAIFv2.bicep'= if(enableAIFoundry && !foundryV22AccountOnly && !aiFoundryV2ProjectExists) {
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  name: take('09-rbacStorage-${deploymentProjSpecificUniqueSuffix}', 64)
  params: {
    storageAccountName: storageAccount1001Name
    storageAccountName2: storageAccount2001Name
    aiFoundryAccountName: aifV2Name
    aiFoundryPrincipalId: aiFoundrySystemAssignedPrincipalId
    projectPrincipalId: projectModuleEnabled ? projectPrincipal : ''
    storageBlobDataContributorRoleId: storageBlobDataContributorRoleId
    storageFileDataPrivilegedContributorRoleId: storageFileDataPrivilegedContributorRoleId
    storageFileDataSMBPrivilegedContributorRoleId: storageFileDataSMBPrivilegedContributorRoleId
    storageQueueDataContributorRoleId: storageQueueDataContributorRoleId
  }
  dependsOn: [
    ...(deployAvmFoundry ? [aiFoundry2025Avm] : [])
    ...(!foundryV22AccountOnly && enableAIFoundry && !useAVMFoundry && (!aiFoundryV2Exists || updateAIFoundry) ? [aiFoundry2025NoAvmV22] : [])
    ...(aiFoundryV2Exists && !updateAIFoundry && !cmkForFoundry ? [getAIFoundryInfo] : [])
    namingConvention
    ...(projectModuleEnabled ? [projectV21] : [])
    ...(requiresAcaDelegation ? [subnetDelegationAca] : [])
  ]
}

// Account-level capability host — required BEFORE the project-level capability host.
// When disableAgentNetworkInjection=true the platform does NOT auto-provision this via networkInjections,
// so we create it explicitly. When networkInjection IS enabled the platform auto-provisions it;
// deploying it explicitly would conflict and cause a timeout. The YAML pipeline includes a
// wait task (69-wait-account-caphost) that polls until the auto-provisioned caphost reaches Succeeded.
module addAccountCapabilityHost '../modules/csFoundry/aiFoundry2025AccountCaphost.bicep' = if(effectiveEnableCaphost && disableAgentNetworkInjection && enableAIFoundry && !foundryV22AccountOnly) {
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  name: take('09-AifV21_AccCapHost_${deploymentProjSpecificUniqueSuffix}', 64)
  params: {
    accountName: aifV2Name
    capabilityHostName: '${replace(aifV2Name, '-', '')}caphost'
    customerSubnet: (!disableAgentNetworkInjection && !empty(aca2SubnetId)) ? aca2SubnetId : ''
  }
  dependsOn: [
    rbacPreCaphost
    ...(deployAvmFoundry ? [aiFoundry2025Avm] : [aiFoundry2025NoAvmV22])
    ...(requiresAcaDelegation ? [subnetDelegationAca] : [])
  ]
}

// This module creates the project-level capability host
// Only executes in scenario 2b (non-APIM)
// CRITICAL: When disableAgentNetworkInjection=false, Azure auto-provisions account caphost (takes 15-60min).
// Project caphost REQUIRES account caphost to exist first. Therefore:
// The ADO/GitHub orchestration waits for the account host before this phase.
// Always reconcile the project host, including when the project already exists.
module addProjectCapabilityHost '../modules/csFoundry/aiFoundry2025caphost.bicep' = if(effectiveEnableCaphost && enableAIFactoryCreatedDefaultProjectForAIFv2 && needsAISearch && effectiveEnableCosmosDB && enableAIFoundry && !foundryV22AccountOnly) {
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  name: take('09-AifV21_PrjCapHost_${deploymentProjSpecificUniqueSuffix}', 64)
  params: {
    accountName: aifV2Name
    projectName: aifV2ProjectName
    #disable-next-line BCP318
    cosmosDBConnection: namingConvention.outputs.cosmosDBName
    #disable-next-line BCP318
    azureStorageConnection: namingConvention.outputs.storageAccount1001Name
    #disable-next-line BCP318
    aiSearchConnection: aiSearchName
    projectCapHostName: projectCapHostName
  }
  dependsOn: [
    rbacPreCaphost
    projectV21  // CRITICAL: Must wait for project and all connections to be fully created
    rbacAISearchForAIFv21
    rbacAIStorageAccountsForAIFv21
    ...(disableAgentNetworkInjection ? [addAccountCapabilityHost] : [])
    ...(requiresAcaDelegation ? [subnetDelegationAca] : [])
  ]
}

module formatProjectWorkspaceId '../modules/formatWorkspaceId2Guid.bicep' = if(effectiveEnableCaphost && enableAIFactoryCreatedDefaultProjectForAIFv2 && needsAISearch && effectiveEnableCosmosDB && enableAIFoundry && !foundryV22AccountOnly && !aiFoundryV2ProjectExists && (disableAgentNetworkInjection || aiFoundryV2Exists)) {
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  name: take('09-AifV21_PrjWID_${deploymentProjSpecificUniqueSuffix}', 64)
  params: {
    projectWorkspaceId: projectWorkspaceId
  }
  dependsOn: [
    addProjectCapabilityHost
    ...(requiresAcaDelegation ? [subnetDelegationAca] : [])
  ]
}

// START CAPHOST RBAC: Explicit RBAC for COSMOS, STORAGE & AI SEARCH needed when caphost is DISABLED.
// When enableCaphost=true, Azure auto-provisions these same role assignments during capability host creation.
// Running this module WITH caphost enabled causes RoleAssignmentExists conflicts (different GUIDs, same principal+role+scope).
module rbacPostCaphost '../modules/csFoundry/aiFoundry2025caphostRbac2.bicep' = if(!effectiveEnableCaphost && enableAIFactoryCreatedDefaultProjectForAIFv2 && needsAISearch && effectiveEnableCosmosDB && enableAIFoundry && !foundryV22AccountOnly && !aiFoundryV2ProjectExists) {
  name: take('09-AifV21_RBACpostCH_${deploymentProjSpecificUniqueSuffix}', 64)
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  params: {
    projectPrincipalId: projectPrincipal
    storageName: storageAccount1001Name
    #disable-next-line BCP318
    projectWorkspaceId: formatProjectWorkspaceId.outputs.projectWorkspaceIdGuid
    cosmosAccountName: namingConvention.outputs.cosmosDBName
    aiSearchName: aiSearchName
  }
  dependsOn: [
    addProjectCapabilityHost
    formatProjectWorkspaceId
    rbacAISearchForAIFv21
    ...(requiresAcaDelegation ? [subnetDelegationAca] : [])
  ]
}
// END CAPHOST RBAC

// CRITICAL: Add Key Vault RBAC for Agent playground functionality
// Assign RBAC in Task 2 (when foundryV22AccountOnly=false)
// Only executes in scenario 2b (non-APIM)
module rbacKeyVaultForAgents '../modules/csFoundry/rbacKeyVaultForAgents.bicep' = if(enableAIFoundry && !foundryV22AccountOnly && !aiFoundryV2ProjectExists) {
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  name: take('09-rbacKeyVault-${deploymentProjSpecificUniqueSuffix}', 64)
  params: {
    keyVaultName: namingConvention.outputs.keyvaultName
    aiFoundryAccountName: aifV2Name
    aiFoundryPrincipalId: aiFoundrySystemAssignedPrincipalId
    projectPrincipalId: projectModuleEnabled ? projectPrincipal : ''
    keyVaultSecretsUserRoleId: keyVaultSecretsUserRoleId
    keyVaultContributorRoleId: keyVaultContributorRoleId
    keyVaultSecretsOfficerRoleId: keyVaultSecretsOfficerRoleId
  }
  dependsOn: [
    ...(deployAvmFoundry ? [aiFoundry2025Avm] : [])
    ...(!foundryV22AccountOnly && enableAIFoundry && !useAVMFoundry && (!aiFoundryV2Exists || updateAIFoundry) ? [aiFoundry2025NoAvmV22] : [])
    ...(aiFoundryV2Exists && !updateAIFoundry && !cmkForFoundry ? [getAIFoundryInfo] : [])
    namingConvention
    ...(projectModuleEnabled ? [projectV21] : [])
    ...(requiresAcaDelegation ? [subnetDelegationAca] : [])
  ]
}

// ADDITIONAL: Assign specific Key Vault roles to the AI Foundry managed identity for the project Key Vault 
// Assign RBAC in Task 2 (when foundryV22AccountOnly=false)
// Only executes in scenario 2b (non-APIM)
module rbacProjectKeyVaultForAIFoundry '../modules/kvRbacAIFoundryMI.bicep' = if(enableAIFoundry && !foundryV22AccountOnly && !aiFoundryV2ProjectExists) {
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  name: take('09-rbacPrjKV-${deploymentProjSpecificUniqueSuffix}', 64)
  params: {
    keyVaultName: namingConvention.outputs.keyvaultName
    aiFoundryAccountName: aifV2Name
    aiFoundryPrincipalId: aiFoundrySystemAssignedPrincipalId
    keyVaultSecretsOfficerRoleId: keyVaultSecretsOfficerRoleId
    keyVaultSecretsUserRoleId: keyVaultSecretsUserRoleId
  }
  dependsOn: [
    ...(deployAvmFoundry ? [aiFoundry2025Avm] : [])
    ...(!foundryV22AccountOnly && enableAIFoundry && !useAVMFoundry && (!aiFoundryV2Exists || updateAIFoundry) ? [aiFoundry2025NoAvmV22] : [])
    ...(aiFoundryV2Exists && !updateAIFoundry && !cmkForFoundry ? [getAIFoundryInfo] : [])
    namingConvention
    ...(requiresAcaDelegation ? [subnetDelegationAca] : [])
  ]
}

// Simplified: Determine which module was deployed based on scenario
// Scenario 1: foundryV22AccountOnly=true -> aiFoundry2025NoAvmV22AccountOnly
// Scenario 2: default APIM path -> aiFoundry2025NoAvmV22
// AVM is separate path (deployAvmFoundry)

#disable-next-line BCP318
var aiFoundryAccountNameOutput = foundryV22AccountOnly
  ? aiFoundry2025NoAvmV22AccountOnly!.outputs.aiAccountName
  : (deployAvmFoundry
      ? aiFoundry2025Avm!.outputs.aiServicesName
      : (aiFoundryV2Exists ? aiAccountExistingFromFirstDeployment!.name : aiFoundry2025NoAvmV22!.outputs.aiAccountName))

#disable-next-line BCP318
var aiFoundryResourceIdOutput = foundryV22AccountOnly
  ? aiFoundry2025NoAvmV22AccountOnly!.outputs.aiAccountId
  : (deployAvmFoundry
      ? resourceId(subscriptionIdDevTestProd, targetResourceGroup, 'Microsoft.CognitiveServices/accounts', aiFoundry2025Avm!.outputs.aiServicesName)
      : (aiFoundryV2Exists ? aiAccountExistingFromFirstDeployment!.id : aiFoundry2025NoAvmV22!.outputs.aiAccountId))

// ============== AI FOUNDRY HUB ==============

// ==== Shared private link Azure AI Search to foundry
// Runs in phase 2 (foundryV22AccountOnly=false). The Foundry account was created in phase 1.
//
// NOTE: aiFoundryV2ProjectExists is ALWAYS false in the ADO pipeline flow:
//   - Phase 1 (foundryV22AccountOnly=true):  account-only deploy, project doesn't exist yet.
//   - Phase 2 (foundryV22AccountOnly=false):  project is about to be created, so it still doesn't
//     exist before this bicep runs (ADO checks before the deployment, not after).
// Therefore all modules gated on !aiFoundryV2ProjectExists will always be deployed in phase 2,
// and their dependsOn references here are always safe.
var enableSharedLinkDeployment = enableAISearchSharedPrivateLink && needsAISearch && enableAIFoundry && !foundryV22AccountOnly

module aiSearchSharedPrivateLink '../modules/aiSearchSharedPrivateLinkFoundry.bicep' = if (enableSharedLinkDeployment) {
  name: take('09-aiSearchSPL-${deploymentProjSpecificUniqueSuffix}', 64)
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  params: {
    aiSearchName: aiSearchName
    aiFoundryResourceId: aiFoundryResourceIdOutput
    location: location
  }
  dependsOn: [
    // Wait for the Foundry account deployment to complete
    ...(deployAvmFoundry ? [aiFoundry2025Avm] : [])
    ...(!foundryV22AccountOnly && enableAIFoundry && !useAVMFoundry && (!aiFoundryV2Exists || updateAIFoundry) ? [aiFoundry2025NoAvmV22] : [])
    // Wait for AI Search RBAC to be in place before creating the shared private link
    ...(needsAISearch ? [rbacAISearchForAIFv21] : [])
    // Wait for private endpoints if they are being deployed
    ...(!enablePublicAccessWithPerimeter && shouldDeployFoundryPrivateEndpoints ? [aiFoundryPrivateEndpoints] : [])
  ]
}
// Approve the shared private link request on the Azure AI Foundry account after deployment.

	// Enables Defender for AI, if not enabled already on Subscription level
module defenderForAIAccount '../modules/security/defender-for-cs.bicep' = if(!enableDefenderforAISubLevel && enableDefenderforAIResourceLevel) {
	name: take('defender-for-ai-${deploymentProjSpecificUniqueSuffix}', 64)
	scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
	params: {
		aiAccountName: aifV2Name
		profileName: 'default'
	}
	dependsOn: [
		rbacKeyVaultForAgents
	]
}

// ============== OUTPUTS ==============

@description('AI Models configuration for debugging')
output aiModelsConfiguration array = aiModels

@description('AI Foundry V2 deployment status')
output aiFoundryV2Deployed bool = enableAIFoundry

@description('AI Foundry V2 name')
output aiFoundryV2Name string = enableAIFoundry ? aiFoundryAccountNameOutput : ''

@description('AI Foundry V2 resource ID')
output aiFoundryV2ResourceId string = enableAIFoundry ? aiFoundryResourceIdOutput : ''

@description('AI Foundry Project deployment status')
output aiFoundryProjectDeployed bool = foundryV22AccountOnly
  ? false
  : (deployAvmFoundry
  ? (enableAIFoundry && projectModuleEnabled)
      : ((!aiFoundryV2Exists || updateAIFoundry || cmkForFoundry) ? aiFoundry2025NoAvmV22!.outputs.aiFoundryProjectDeployed : (enableAIFoundry && projectModuleEnabled)))

@description('Debug: Shows module deployment conditions')
output debugModuleConditions object = {
  foundryV22AccountOnly: foundryV22AccountOnly
  enableAIFoundry: enableAIFoundry
  useAVMFoundry: useAVMFoundry
  aiFoundryV2Exists: aiFoundryV2Exists
  updateAIFoundry: updateAIFoundry
  cmk: cmk
  cmkForFoundry: cmkForFoundry
  cmkDisableForFoundry: cmkDisableForFoundry
  moduleWillDeploy: !foundryV22AccountOnly && enableAIFoundry && !useAVMFoundry && (!aiFoundryV2Exists || updateAIFoundry || cmkForFoundry)
}

@description('Debug: CMK update status from child module')
output debugCmkUpdate object = (!foundryV22AccountOnly && enableAIFoundry && !useAVMFoundry && (!aiFoundryV2Exists || updateAIFoundry || cmkForFoundry)) ? {
  cmkUpdateAttempted: aiFoundry2025NoAvmV22!.outputs.cmkUpdateAttempted
  cmkDebugInfo: aiFoundry2025NoAvmV22!.outputs.cmkDebugInfo
} : {
  cmkUpdateAttempted: false
  cmkDebugInfo: {}
}

@description('AI Models deployed count')
output aiModelsDeployed int = length(aiModels)
