targetScope = 'subscription'

// ================================================================
// COGNITIVE SERVICES DEPLOYMENT - Phase 2 Implementation
// This file deploys all AI and Cognitive Services including:
// - Azure AI Services
// - Azure OpenAI
// - Content Safety  
// - Vision Services
// - Speech Services
// - Document Intelligence
// - AI Search
// ================================================================

// ============================================================================
// SKU for services
// ============================================================================
@allowed(['disabled', 'free', 'standard'])
param semanticSearchTier string = 'free'
param aiSearchReplicaCount int = 1
param aiSearchPartitionCount int = 1
param storageAccountSkuName string = 'Standard_LRS'

// ===== Per-environment SKUs (Dev vs Stage/Prod; test=Stage). Resolved by env below. =====
@allowed(['free', 'basic', 'standard', 'standard2', 'standard3', 'storage_optimized_l1', 'storage_optimized_l2'])
param skuAISearchDev string = 'standard'
@allowed(['free', 'basic', 'standard', 'standard2', 'standard3', 'storage_optimized_l1', 'storage_optimized_l2'])
param skuAISearchStageProd string = 'standard'
param skuAIServicesDev string = 'S0'
param skuAIServicesStageProd string = 'S0'
param skuOpenAIDev string = 'S0'
param skuOpenAIStageProd string = 'S0'
param skuContentSafetyDev string = 'S0'
param skuContentSafetyStageProd string = 'S0'
param skuVisionDev string = 'S1'
param skuVisionStageProd string = 'S1'
param skuSpeechDev string = 'S0'
param skuSpeechStageProd string = 'S0'
param skuDocIntelligenceDev string = 'S0'
param skuDocIntelligenceStageProd string = 'S0'

var aiSearchSKUName = env == 'dev' ? skuAISearchDev : skuAISearchStageProd
var csAIservicesSKU = env == 'dev' ? skuAIServicesDev : skuAIServicesStageProd
var csOpenAISKU = env == 'dev' ? skuOpenAIDev : skuOpenAIStageProd
var csContentSafetySKU = env == 'dev' ? skuContentSafetyDev : skuContentSafetyStageProd
var csVisionSKU = env == 'dev' ? skuVisionDev : skuVisionStageProd
var csSpeechSKU = env == 'dev' ? skuSpeechDev : skuSpeechStageProd
var csDocIntelligenceSKU = env == 'dev' ? skuDocIntelligenceDev : skuDocIntelligenceStageProd

// ============================================================================
// PARAMETERS - Core Configuration
// ============================================================================

@description('Enable the optional Foundry capability host; requires AI Search when Foundry is enabled.')
param enableAFoundryCaphost bool = false
@description('Enable AI Foundry V2.1')
param enableAIFoundry bool = false
param enableAISearchSharedPrivateLink bool = true
param addAISearch bool = false

@description('AI Factory version information')
param aifactoryVersionMajor int = 1
param aifactoryVersionMinor int = 22
var activeVersion = 122

@description('Diagnostic setting level for monitoring and logging')
@allowed(['gold', 'silver', 'bronze'])
param diagnosticSettingLevel string = 'silver'
@description('Logging: true for one run rewrites ESAF\'s diagnostic settings, by the same names, on resources that already exist, for example after enableHubLoggingWorkspace changed. Default false: a setting is created with its resource.')
param updateDiagnosticSettings bool = false
@description('Log Analytics workspace of this environment, resolved by 01-foundation (modules/common/logging.bicep) and passed by the pipeline. Empty: the common workspace of this environment, as before.')
param logAnalyticsWorkspaceId string = ''
var laTargetSet = startsWith(logAnalyticsWorkspaceId, '/subscriptions/')
var laTargetParts = split('${logAnalyticsWorkspaceId}/////////', '/')

// Skip diagnostic-setting modules per-resource. Set true (typically by the
// pipeline pre-detect step) when a diagnostic setting already exists on that
// resource routing to the SAME Log Analytics workspace (e.g. created by an
// Azure Policy "DeployIfNotExists / Deploy diagnostic settings for Cognitive
// Services to Log Analytics workspace" with the conventional name "default").
// Azure rejects two diagnostic settings on the same resource that share a
// category + sink, returning:
//   "Data sink '<workspaceId>' is already used in diagnostic setting 'default'
//    for category 'Audit'."
@description('Skip the diagnostic setting of an existing Azure OpenAI account. Default false: resource logs to Log Analytics. Set true when an Azure Policy deployIfNotExists already sends the same categories to the same workspace (409).')
param skipDiagAOAI bool = false
@description('Skip the AI Search diagnostic setting. Default false: resource logs to Log Analytics. Set true when an Azure Policy deployIfNotExists already sends the same categories to the same workspace (409).')
param skipDiagAISearch bool = false
@description('Skip the AI Services diagnostic setting. Default false: resource logs to Log Analytics. Set true when an Azure Policy deployIfNotExists already sends the same categories to the same workspace (409).')
param skipDiagAIServices bool = false
@description('Skip creating the Content Safety diagnostic setting (default true: Azure Policy deployIfNotExists typically manages one).')
param skipDiagContentSafety bool = true
@description('Skip creating the Vision diagnostic setting (default true: Azure Policy deployIfNotExists typically manages one).')
param skipDiagVision bool = true
@description('Skip creating the Speech diagnostic setting (default true: Azure Policy deployIfNotExists typically manages one).')
param skipDiagSpeech bool = true
@description('Skip creating the Document Intelligence diagnostic setting. Default false: resource logs to Log Analytics. Set true when an Azure Policy deployIfNotExists already sends the same categories to the same workspace (409).')
param skipDiagDocIntelligence bool = false

// CMK Parameters
param cmk bool = false
param cmkKeyName string = ''
@description('Disable CMK for AI Search even when cmk is true. Foundry runtime creates indexes without providing CMK info.')
param cmkDisableForAISearch bool = false
param admin_bicep_kv_fw string = ''
param admin_bicep_kv_fw_rg string = ''
param admin_bicep_input_keyvault_subscription string = ''

// ============== PARAMETERS ==============
@description('Environment: dev, test, prod')
@allowed(['dev', 'test', 'prod'])
param env string

param enableBing bool = false
param enableBingCustomSearch bool = false
param skuBingDev string = 'G2' // ['G2'] G2 is custom search with grounding
param skuBingStageProd string = 'G2'
var bingCustomSearchSku = env == 'dev' ? skuBingDev : skuBingStageProd

@description('Project number (e.g., "005")')
param projectNumber string

@description('Internal only: validated exact names of existing project and Container Apps managed identities in the project resource group. Empty values retain computed naming.')
param resolvedManagedIdentityNames object = {}

@description('Location for all resources')
param location string
@description('Effective Search service region, published by the isolated provisioning step; never used for PE/VNet/target resource placement.')
param aiSearchLocation string = ''
@description('Internal: isolated Search provisioning succeeded. Preserve original existence flags for DNS and CMK RBAC creation.')
param aiSearchProvisioned bool = false

@description('Location suffix (e.g., "weu", "swc")')
param locationSuffix string

@description('Common resource suffix (e.g., "-001")')
param commonResourceSuffix string

@description('Project-specific resource suffix')
param resourceSuffix string

@description('Random value for deployment uniqueness')
param randomValue string

// Resource exists flags from Azure DevOps
param aiServicesExists bool = false
param openaiExists bool = false
param aiSearchExists bool = false
param keyvaultExists bool = false
param storageAccount2001Exists bool = false
param storageAccount1001Exists bool = false
param miACAExists bool = false
param miPrjExists bool = false

// Users
param technicalAdminsObjectID string = ''
param technicalAdminsEmail string = ''

// Enable flags from parameter files
@description('Enable AI Services deployment')
param enableAIServices bool = true

@description('Enable AI Search deployment')
param enableAISearch bool = true

@description('Enable specific service deployments')
param enableAzureOpenAI bool = false
param enableContentSafety bool = false
param enableAzureAIVision bool = false
param enableAzureSpeech bool = false
param enableAIDocIntelligence bool = false

// GPT X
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

// Model deployment settings
param deployModel_text_embedding_3_large bool = false
param deployModel_text_embedding_3_small bool = false
param deployModel_text_embedding_ada_002 bool = false
param default_embedding_capacity int = 25

// 5.4-mini
param deployModel_gpt_54_mini bool = false
param default_gpt_54_mini_version string = '2026-03-17'
param default_gpt_capacity int = 40
param default_model_sku string = 'DataZoneStandard'

//param deployModel_gpt_4o bool = false
//param modelGPT4Name string = ''
//param modelGPT4Version string = ''

// Security and networking
param enablePublicGenAIAccess bool = false

param enablePublicAccessWithPerimeter bool = false
param enablePublicNetworkAccessForCognitive bool = true
param disableLocalAuth bool = true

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

// Networking parameters for calculation
param vnetNameBase string
param vnetResourceGroup_param string = ''
param vnetNameFull_param string = ''
param network_env string = ''

// Private DNS configuration
param centralDnsZoneByPolicyInHub bool = false
param privDnsSubscription_param string = ''
param privDnsResourceGroup_param string = ''

// Resource group configuration
param commonResourceGroup_param string = ''

param aifactorySalt10char string = ''

// Override regions
param serviceSettingOverrideRegionAzureAIVision string = ''
param serviceSettingOverrideRegionAzureAIVisionShort string = ''

// Tags
param tagsProject object = {}
param tags object = {}

// IP Rules
param IPwhiteList string = ''

// Dependencies and naming
param aifactorySuffixRG string
param commonRGNamePrefix string
param keyvaultSoftDeleteDays int = 90
param restore bool = false
param projectPrefix string = 'esml-'
param projectSuffix string = '-rg'
@description('Common resource name identifier. Default is "esml-common"')
param commonResourceName string = 'esml-common'

// ============================================================================
// CALCULATED VARIABLES
// ============================================================================
var projectName = 'prj${projectNumber}'
var commonResourceGroup = !empty(commonResourceGroup_param) ? commonResourceGroup_param : '${commonRGNamePrefix}${commonResourceName}-${locationSuffix}-${env}${aifactorySuffixRG}'
var targetResourceGroup = '${commonRGNamePrefix}${projectPrefix}${replace(projectName, 'prj', 'project')}-${locationSuffix}-${env}${aifactorySuffixRG}${projectSuffix}'

// Networking calculations
var vnetNameFull = !empty(vnetNameFull_param) ? replace(vnetNameFull_param, '<network_env>', network_env) : '${vnetNameBase}-${locationSuffix}-${env}${commonResourceSuffix}'
var vnetResourceGroupName = !empty(vnetResourceGroup_param)? replace(vnetResourceGroup_param, '<network_env>', network_env) : commonResourceGroup

// Private DNS calculations
var privDnsResourceGroupName = (!empty(privDnsResourceGroup_param) && centralDnsZoneByPolicyInHub) ? privDnsResourceGroup_param : vnetResourceGroupName
var privDnsSubscription = (!empty(privDnsSubscription_param) && centralDnsZoneByPolicyInHub) ? privDnsSubscription_param : subscription().subscriptionId

// ============================================================================
// FROM JSON files
// ============================================================================
// ============================================================================
// END - FROM JSON files
// ============================================================================

module CmnZones '../modules/common/CmnPrivateDnsZones.bicep' = {
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  name: take('03-getPrivDnsZ-${targetResourceGroup}', 64)
  params: {
    location: location
    privDnsResourceGroupName: privDnsResourceGroupName
    privDnsSubscription: privDnsSubscription
  }
}
var privateLinksDnsZones = CmnZones.outputs.privateLinksDnsZones

// Get managed identity principal IDs using helper modules
module getProjectMIPrincipalId '../modules/get-managed-identity-info.bicep' = if (!miPrjExists) {
  name: take('03-getPrMI-${deploymentProjSpecificUniqueSuffix}', 64)
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  params: {
    managedIdentityName: miPrjName
  }
}

module getACAMIPrincipalId '../modules/get-managed-identity-info.bicep' = if (!miACAExists) {
  name: take('03-getACAMI-${deploymentProjSpecificUniqueSuffix}', 64)
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  params: {
    managedIdentityName: miACAName
  }
}

// ============== VARIABLES ==============
var subscriptionIdDevTestProd = subscription().subscriptionId
var deploymentProjSpecificUniqueSuffix = '${projectNumber}${env}${targetResourceGroup}'

// ============================================================================
// AI Factory - naming convention (imported from shared module)
// ============================================================================
module namingConvention '../modules/common/CmnAIfactoryNaming.bicep' = {
  name: take('03-naming-${targetResourceGroup}', 64)
  scope: resourceGroup(subscriptionIdDevTestProd, commonResourceGroup)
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
    genaiSubnetId: genaiSubnetId
    aksSubnetId: aksSubnetId
    acaSubnetId: acaSubnetId
    aca2SubnetId: aca2SubnetId
    aks2SubnetId: aks2SubnetId
  }
}

var uniqueInAIFenv = namingConvention.outputs.uniqueInAIFenv
var defaultSubnet = namingConvention.outputs.defaultSubnet
var genaiSubnetName = namingConvention.outputs.genaiSubnetName
var genaiName = namingConvention.outputs.genaiName
var aoaiName = namingConvention.outputs.aoaiName
var needsAISearch = enableAISearch || (enableAFoundryCaphost && enableAIFoundry)
var safeNameAISearchOrg = needsAISearch ? namingConvention.outputs.safeNameAISearch : ''
var aiServicesName = namingConvention.outputs.aiServicesName
var storageAccount2001Name = namingConvention.outputs.storageAccount2001Name
var keyvaultName = namingConvention.outputs.keyvaultName
var laWorkspaceName = namingConvention.outputs.laWorkspaceName
var miACAName = namingConvention.outputs.miACAName
var miPrjName = namingConvention.outputs.miPrjName

//var randomSalt = empty(aifactorySalt10char) || length(aifactorySalt10char) <= 5 ? substring(randomValue, 0, 10): aifactorySalt10char
var cleanRandomValue = take(namingConvention.outputs.randomSalt,2)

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

var safeNameAISearch = (needsAISearch && !empty(safeNameAISearchOrg))
  ? take(
      addAISearch
        ? '${safeNameAISearchBase}${cleanRandomValue}${safeNameAISearchSuffix}'
        : safeNameAISearchOrg,
      60
    )
  : ''

// IP Rules processing
var ipWhitelist_array = !empty(IPwhiteList) ? split(IPwhiteList, ',') : []
var processedIpRulesAIServices = [for ip in ipWhitelist_array: {
  action: 'Allow'
  value: trim(ip)
}]
var processedIpRulesAISearch = [for ip in ipWhitelist_array: {
  action: 'Allow'
  value: trim(ip)
}]
var processedIpRulesSa = [for ip in ipWhitelist_array: {
  action: 'Allow'
  value: trim(ip)
}]

// Service kind configurations
var kindContentSafety = 'ContentSafety'
var kindAIServices = 'AIServices'
var kindAOpenAI = 'OpenAI'

resource projectResourceGroupExists 'Microsoft.Resources/resourceGroups@2025-04-01' existing = {
  name: targetResourceGroup
  scope: subscription(subscriptionIdDevTestProd)
}

// Keyvault existing reference
resource existingKeyvault 'Microsoft.KeyVault/vaults@2024-11-01' existing = if (keyvaultExists) {
  name: keyvaultName
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
}

// Log Analytics workspace reference for diagnostics
resource logAnalyticsWorkspace 'Microsoft.OperationalInsights/workspaces@2023-09-01' existing = {
  name: laTargetSet ? laTargetParts[8] : laWorkspaceName
  scope: resourceGroup(laTargetSet ? laTargetParts[2] : subscriptionIdDevTestProd, laTargetSet ? laTargetParts[4] : commonResourceGroup)
}

// ============== DNS CONFIGURATIONS ==============
// DNS configurations for private endpoints - using dynamic outputs from modules
#disable-next-line BCP318
var var_csContentSafety_dnsConfig = csContentSafety.outputs.dnsConfig

#disable-next-line BCP318
var var_csVision_dnsConfig = csVision.outputs.dnsConfig

#disable-next-line BCP318
var var_csSpeech_dnsConfig = csSpeech.outputs.dnsConfig

#disable-next-line BCP318
var var_csDocIntelligence_dnsConfig = csDocIntelligence.outputs.dnsConfig

#disable-next-line BCP318
var var_csAzureOpenAI_dnsConfig = csAzureOpenAI.outputs.dnsConfig

#disable-next-line BCP318
var var_aiSearchService_dnsConfig = needsAISearch ? (!empty(aiSearchService.outputs.dnsConfig[0].name) ? aiSearchService.outputs.dnsConfig : []) : []

#disable-next-line BCP318
var var_sa4AIsearch_dnsConfig = sa4AIsearch.outputs.dnsConfig

// ============== COGNITIVE SERVICES ==============

// Content Safety
module csContentSafety '../modules/csContentSafety.bicep' = if(enableContentSafety == true) {
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  name: take('03-ContentSafety${deploymentProjSpecificUniqueSuffix}', 64)
  params: {
    csSKU: csContentSafetySKU
    location: location
    restore: restore
    vnetResourceGroupName: vnetResourceGroupName
    contentsafetyName: 'cs-${projectName}-${locationSuffix}-${env}-${uniqueInAIFenv}${commonResourceSuffix}'
    kind: kindContentSafety
    pendCogSerName: 'p-${projectName}-contentsafety-${genaiName}'
    subnetName: genaiSubnetName
    vnetName: vnetNameFull
    publicNetworkAccess: enablePublicGenAIAccess ? true : enablePublicNetworkAccessForCognitive
    vnetRules: [
      ...( !empty(genaiSubnetId) ? [genaiSubnetId] : [] )
    ]
    ipRules: [for ip in ipWhitelist_array: {
      action: 'Allow'
      value: ip
    }]
    enablePublicAccessWithPerimeter: enablePublicAccessWithPerimeter
  }
  dependsOn: [
    projectResourceGroupExists
  ]
}

module bing '../modules/bing.bicep' = if(enableBing || enableBingCustomSearch) {
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  name: take('03-Bing4${deploymentProjSpecificUniqueSuffix}', 64)
  params: {
    name: 'bing-${projectName}-${locationSuffix}-${env}-${uniqueInAIFenv}${commonResourceSuffix}'
    nameCustom: 'bing-custom-${projectName}-${locationSuffix}-${env}-${uniqueInAIFenv}${commonResourceSuffix}'
    location: 'global'
    sku: 'G1'
    skuCustom: bingCustomSearchSku
    tags: tagsProject
    enableBing: enableBing
    enableBingCustomSearch: enableBingCustomSearch
  }
  dependsOn: [
    projectResourceGroupExists
  ]
}
// Vision Services
module csVision '../modules/csVision.bicep' = if(enableAzureAIVision == true) {
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  name: take('03-Vision4${deploymentProjSpecificUniqueSuffix}', 64)
  params: {
    csSKU: csVisionSKU
    location: (!empty(serviceSettingOverrideRegionAzureAIVision)) ? serviceSettingOverrideRegionAzureAIVision : location
    restore: restore
    keyvaultName: keyvaultName
    vnetResourceGroupName: vnetResourceGroupName
    name: (!empty(serviceSettingOverrideRegionAzureAIVisionShort)) ? 'vision-${projectName}-${serviceSettingOverrideRegionAzureAIVisionShort}-${env}-${uniqueInAIFenv}${commonResourceSuffix}' : 'vision-${projectName}-${locationSuffix}-${env}-${uniqueInAIFenv}${commonResourceSuffix}'
    kind: 'ComputerVision'
    pendCogSerName: 'p-${projectName}-vision-${genaiName}'
    subnetName: defaultSubnet
    vnetName: vnetNameFull
    publicNetworkAccess: enablePublicGenAIAccess ? true : enablePublicNetworkAccessForCognitive
    vnetRules: [
      ...( !empty(genaiSubnetId) ? [genaiSubnetId] : [] )
    ]
    ipRules: [for ip in ipWhitelist_array: {
      action: 'Allow'
      value: ip
    }]
    enablePublicAccessWithPerimeter: enablePublicAccessWithPerimeter
    disableLocalAuth: disableLocalAuth
  }
  dependsOn: [
    projectResourceGroupExists
    ...(keyvaultExists ? [existingKeyvault] : [])
  ]
}

// Speech Services
module csSpeech '../modules/csSpeech.bicep' = if(enableAzureSpeech == true) {
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  name: take('03-AISpeech4${deploymentProjSpecificUniqueSuffix}', 64)
  params: {
    csSKU: csSpeechSKU
    location: location
    restore: restore
    keyvaultName: keyvaultName
    vnetResourceGroupName: vnetResourceGroupName
    name: 'speech-${projectName}-${locationSuffix}-${env}-${uniqueInAIFenv}${commonResourceSuffix}'
    kind: 'SpeechServices'
    pendCogSerName: 'p-${projectName}-speech-${genaiName}'
    subnetName: defaultSubnet
    vnetName: vnetNameFull
    publicNetworkAccess: enablePublicGenAIAccess ? true : enablePublicNetworkAccessForCognitive
    vnetRules: [
      ...( !empty(genaiSubnetId) ? [genaiSubnetId] : [] )
    ]
    ipRules: [for ip in ipWhitelist_array: {
      action: 'Allow'
      value: ip
    }]
    enablePublicAccessWithPerimeter: enablePublicAccessWithPerimeter
    disableLocalAuth: disableLocalAuth
  }
  dependsOn: [
    projectResourceGroupExists
    ...(keyvaultExists ? [existingKeyvault] : [])
  ]
}

// Document Intelligence
module csDocIntelligence '../modules/csDocIntelligence.bicep' = if(enableAIDocIntelligence == true) {
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  name: take('03-AIDocInt4${deploymentProjSpecificUniqueSuffix}', 64)
  params: {
    csSKU: csDocIntelligenceSKU
    location: location
    restore: restore
    keyvaultName: keyvaultName
    vnetResourceGroupName: vnetResourceGroupName
    name: 'docs-${projectName}-${locationSuffix}-${env}-${uniqueInAIFenv}${commonResourceSuffix}'
    kind: 'FormRecognizer'
    pendCogSerName: 'p-${projectName}-docs-${genaiName}'
    subnetName: defaultSubnet
    vnetName: vnetNameFull
    publicNetworkAccess: enablePublicGenAIAccess ? true : enablePublicNetworkAccessForCognitive
    vnetRules: [
      ...( !empty(genaiSubnetId) ? [genaiSubnetId] : [] )
    ]
    ipRules: [for ip in ipWhitelist_array: {
      action: 'Allow'
      value: ip
    }]
    enablePublicAccessWithPerimeter: enablePublicAccessWithPerimeter
    disableLocalAuth: disableLocalAuth
  }
  dependsOn: [
    projectResourceGroupExists
    ...(keyvaultExists ? [existingKeyvault] : [])
  ]
}

// ============== CMK CONFIGURATION ==============
var cmkForAISearch = cmk && !cmkDisableForAISearch
var cmkIdentityId = resourceId(subscriptionIdDevTestProd, targetResourceGroup, 'Microsoft.ManagedIdentity/userAssignedIdentities', miPrjName)

// Construct Key Vault URI properly (avoid reference() function which causes deployment issues)
var cmkKeyVaultUri = cmk ? 'https://${admin_bicep_kv_fw}${environment().suffixes.keyvaultDns}/' : ''

// Storage for AI Search
module sa4AIsearch '../modules/storageAccount.bicep' = if(!storageAccount2001Exists) {
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  name: take('03-GenAISAAcc4${deploymentProjSpecificUniqueSuffix}', 64)
  params: {
    storageAccountName: storageAccount2001Name
    skuName: storageAccountSkuName
    vnetName: vnetNameFull
    vnetResourceGroupName: vnetResourceGroupName
    subnetName: defaultSubnet
    location: location
    enablePublicGenAIAccess: enablePublicGenAIAccess
    enablePublicAccessWithPerimeter: enablePublicAccessWithPerimeter
    blobPrivateEndpointName: '${storageAccount2001Name}-blob-pend'
    filePrivateEndpointName: '${storageAccount2001Name}-file-pend'
    queuePrivateEndpointName: '${storageAccount2001Name}-queue-pend'
    tablePrivateEndpointName: '${storageAccount2001Name}-table-pend'
    tags: tagsProject
    ipRules: empty(processedIpRulesSa) ? [] : processedIpRulesSa
    cmk: cmk
    cmkIdentityId: cmkIdentityId
    cmkKeyName: cmk ? cmkKeyName : ''
    cmkKeyVaultUri: cmkKeyVaultUri
    containers: [
      {
        name: 'default'
      }
    ]
    files: [
      {
        name: 'default'
      }
    ]
    vnetRules: [
      ...( !empty(genaiSubnetId) ? [genaiSubnetId] : [] )
      
    ]
    corsRules: [
      {
        allowedOrigins: [
          'https://mlworkspace.azure.ai'
          'https://ml.azure.com'
          'https://*.ml.azure.com'
          'https://ai.azure.com'
          'https://*.ai.azure.com'
          'https://mlworkspacecanary.azure.ai'
          'https://mlworkspace.azureml-test.net'
          'https://42.${location}.instances.azureml.ms'
          'https://457c18fd-a6d7-4461-999a-be092e9d1ec0.workspace.${location}.api.azureml.ms'
          'https://*.instances.azureml.ms'
          'https://*.azureml.ms'
        ]
        allowedMethods: [
          'GET'
          'HEAD'
          'POST'
          'PUT'
          'DELETE'
          'OPTIONS'
          'PATCH'
        ]
        allowedHeaders: [
          '*'
        ]
        exposedHeaders: [
          '*'
        ]
        maxAgeInSeconds: 86400
      }
      {
        allowedOrigins: [
          '*'
        ]
        allowedMethods: [
          'GET'
          'OPTIONS'
          'POST'
          'PUT'
        ]
        maxAgeInSeconds: 200
        exposedHeaders: [
          '*'
        ]
        allowedHeaders: [
          '*'
        ]
      }
    ]
  }
  dependsOn: [
    projectResourceGroupExists
  ]
}

// Build shared private links array for AI Search
// Group IDs: blob, openai_account, cognitiveservices_account, foundry_account (via aiSearchSharedPrivateLinkFoundry.bicep)
// 'account' (AI Services) removed - AI Services is included in AI Foundry, and the quota is 4 distinct group IDs.
var sharedPrivateLinksForAISearch = enableAISearchSharedPrivateLink ? [
  {
    privateLinkResourceId: resourceId(subscriptionIdDevTestProd, targetResourceGroup, 'Microsoft.Storage/storageAccounts', storageAccount2001Name)
    groupId: 'blob'
    requestMessage: 'AI Search shared private link to blob storage'
    resourceRegion: location
  }
] : []

// AI Search Service
// NOTE: This module intentionally runs even when the AI Search already exists
// (aiSearchExists=true). Gating on !aiSearchExists previously skipped the whole
// module on re-runs, so network/firewall properties (publicNetworkAccess) were
// never re-applied and a service first created as public ("All networks") kept
// that stale config forever. The deployment is idempotent for a stable name +
// SKU, so re-running safely re-enforces publicNetworkAccess='Disabled' (private)
// whenever enablePublicGenAIAccess and enablePublicAccessWithPerimeter are false.
module aiSearchService '../modules/aiSearch.bicep' = if (needsAISearch) {
  name: take('03-AzureAISearch4${deploymentProjSpecificUniqueSuffix}', 64)
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  params: {
    aiSearchName: safeNameAISearch
    location: empty(aiSearchLocation) ? location : aiSearchLocation
    privateEndpointLocation: location
    replicaCount: aiSearchReplicaCount
    partitionCount: aiSearchPartitionCount
    privateEndpointName: '${safeNameAISearch}-pend'
    vnetName: vnetNameFull
    vnetResourceGroupName: vnetResourceGroupName
    subnetName: defaultSubnet
    tags: tagsProject
    semanticSearchTier: semanticSearchTier
    publicNetworkAccess: enablePublicGenAIAccess
    skuName: aiSearchSKUName
    enableSharedPrivateLink: !empty(sharedPrivateLinksForAISearch)? true: false
    sharedPrivateLinks: sharedPrivateLinksForAISearch
    approveStorageSharedLinks: false //enableAISearchSharedPrivateLink
    storageAccountNameForSharedLinks: enableAISearchSharedPrivateLink ? storageAccount2001Name : ''
    approveAiServicesSharedLink: false // need to be done last in pipeline...(enableAISearchSharedPrivateLink && enableAIServices)
    aiServicesNameForSharedLink: (enableAISearchSharedPrivateLink && enableAIServices) ? aiServicesName : ''
    ipRules: empty(processedIpRulesAISearch) ? [] : processedIpRulesAISearch
    enablePublicAccessWithPerimeter: enablePublicAccessWithPerimeter
    managedIdentities: {
    systemAssigned: true
    userAssignedResourceIds: union(
      !empty(miPrjName) ? [resourceId(subscriptionIdDevTestProd, targetResourceGroup, 'Microsoft.ManagedIdentity/userAssignedIdentities', miPrjName)] : [],
      !empty(miACAName) ? [resourceId(subscriptionIdDevTestProd, targetResourceGroup, 'Microsoft.ManagedIdentity/userAssignedIdentities', miACAName)] : []
      )
    }
    // CMK encryption parameters
    cmk: cmkForAISearch
    cmkKeyName: cmkForAISearch ? cmkKeyName : ''
    cmkKeyVaultUri: cmkForAISearch ? cmkKeyVaultUri : ''
    cmkIdentityId: cmkForAISearch ? cmkIdentityId : ''
  }
  dependsOn: [
    projectResourceGroupExists
    ...(!storageAccount2001Exists ? [sa4AIsearch] : [])
    ...(!miPrjExists ? [getProjectMIPrincipalId] : [])
    ...(!miACAExists ? [getACAMIPrincipalId] : [])
    // AI Search shared private link to AI Services requires AI Services to exist first
    ...((enableAISearchSharedPrivateLink && enableAIServices && !aiServicesExists) ? [aiServices] : [])
  ]
}

// AI Services (Multi-service account)
module aiServices '../modules/csAIServices.bicep' = if(!aiServicesExists && enableAIServices) {
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  name: take('03-AIServices4${deploymentProjSpecificUniqueSuffix}', 64)
  params: {
    location: location
    managedIdentities: {
    systemAssigned: true
    userAssignedResourceIds: union(
      !empty(miPrjName) ? [resourceId(subscriptionIdDevTestProd, targetResourceGroup, 'Microsoft.ManagedIdentity/userAssignedIdentities', miPrjName)] : [],
      !empty(miACAName) ? [resourceId(subscriptionIdDevTestProd, targetResourceGroup, 'Microsoft.ManagedIdentity/userAssignedIdentities', miACAName)] : []
      )
    }
    sku: csAIservicesSKU
    tags: tagsProject
    vnetResourceGroupName: vnetResourceGroupName
    cognitiveName: aiServicesName
    pendCogSerName: 'aiservices${projectName}${env}${uniqueInAIFenv}${resourceSuffix}-pend'
    restore: restore
    subnetName: defaultSubnet
    vnetName: vnetNameFull
    keyvaultName: keyvaultName
    kind: kindAIServices
    publicNetworkAccess: enablePublicGenAIAccess
    vnetRules: [
      ...( !empty(genaiSubnetId) ? [genaiSubnetId] : [] )
    ]
    ipRules: empty(processedIpRulesAIServices) ? [] : processedIpRulesAIServices
    disableLocalAuth: disableLocalAuth
    privateLinksDnsZones: privateLinksDnsZones
    centralDnsZoneByPolicyInHub: centralDnsZoneByPolicyInHub
    enablePublicAccessWithPerimeter: enablePublicAccessWithPerimeter
    deployModel_gpt_X: deployModel_gpt_X
    modelGPTXName: modelGPTXName
    modelGPTXVersion: modelGPTXVersion
    modelGPTXSku:modelGPTXSku
    modelGPTXCapacity:modelGPTXCapacity
    deployModel_gpt_54_mini: deployModel_gpt_54_mini
    default_gpt_54_mini_version: default_gpt_54_mini_version
    deployModel_text_embedding_3_small: deployModel_text_embedding_3_small
    deployModel_text_embedding_3_large: deployModel_text_embedding_3_large
    deployModel_text_embedding_ada_002: deployModel_text_embedding_ada_002
    default_embedding_capacity: default_embedding_capacity
    default_gpt_capacity: default_gpt_capacity
    default_model_sku: default_model_sku
  }
  dependsOn: [
    projectResourceGroupExists
    ...(keyvaultExists ? [existingKeyvault] : [])
    ...(!storageAccount2001Exists ? [sa4AIsearch] : [])
  ]
}

// Get AI Search principal ID - always called but with conditional logic inside
module getAISearchInfo '../modules/get-aisearch-info.bicep' = {
  name: take('03-getAISearchI-${deploymentProjSpecificUniqueSuffix}', 64)
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  params: {
    aiSearchName: safeNameAISearch
    aiSearchExists: aiSearchExists || aiSearchProvisioned
    aiSearchEnabled: needsAISearch
  }
}

// CMK RBAC: Assign Key Vault Crypto Service Encryption User role to AI Search System-Assigned MI
// Only runs when AI Search is newly deployed (!aiSearchExists) and CMK is enabled for AI Search
#disable-next-line BCP073
module aiSearchCmkRbac '../modules/kvRbacSingleAssignment.bicep' = if (!aiSearchExists && needsAISearch && cmkForAISearch) {
  name: take('03-aiSearchCmkRbac-${deploymentProjSpecificUniqueSuffix}', 64)
  scope: resourceGroup(admin_bicep_input_keyvault_subscription, admin_bicep_kv_fw_rg)
  params: {
    keyVaultName: admin_bicep_kv_fw
    principalId: aiSearchService!.outputs.principalId
    keyVaultRoleId: 'e147488a-f6f5-4113-8e2d-b22465e65bf6' // Key Vault Crypto Service Encryption User
    assignmentName: 'cmk-rbac-aisearch-${safeNameAISearch}'
    principalType: 'ServicePrincipal'
  }
  dependsOn: [
    aiSearchService
  ]
}

// Azure OpenAI - with conditional AI Search principal ID
module csAzureOpenAI '../modules/csOpenAI.bicep' = if(!openaiExists && enableAzureOpenAI) {
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  name: take('03-AzureOpenAI4${deploymentProjSpecificUniqueSuffix}', 64)
  params: {
    cognitiveName: aoaiName
    tags: tagsProject
    laWorkspaceName: laWorkspaceName
    logAnalyticsWorkspaceResourceId: logAnalyticsWorkspaceId
    restore: restore
    location: location
    vnetResourceGroupName: vnetResourceGroupName
    commonResourceGroupName: commonResourceGroup
    sku: csOpenAISKU
    vnetName: vnetNameFull
    subnetName: genaiSubnetName
    keyvaultName: keyvaultName    
    aiSearchPrincipalId: getAISearchInfo.outputs.principalId // will return empty if AI Search does not exist''
    kind: kindAOpenAI
    pendCogSerName: 'p-${projectName}-openai-${genaiName}'
    publicNetworkAccess: enablePublicGenAIAccess
    disableLocalAuth: disableLocalAuth
    vnetRules: [
      ...( !empty(genaiSubnetId) ? [genaiSubnetId] : [] )
      ...( !empty(aksSubnetId) ? [aksSubnetId] : [] )
    ]
    ipRules: [for ip in ipWhitelist_array: {
      action: 'Allow'
      value: ip
    }]
    enablePublicAccessWithPerimeter: enablePublicAccessWithPerimeter
  }
  dependsOn: [
    projectResourceGroupExists
    ...(!storageAccount2001Exists ? [sa4AIsearch] : [])
    ...(keyvaultExists ? [existingKeyvault] : [])
  ]
}

// ============== PRIVATE DNS MODULES ==============

// Content Safety Private DNS
module privateDnsContentSafety '../modules/privateDns.bicep' = if(centralDnsZoneByPolicyInHub == false && enableContentSafety == true) {
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  name: take('03-privDnsCS${deploymentProjSpecificUniqueSuffix}', 64)
  params: {
    dnsConfig: var_csContentSafety_dnsConfig
    privateLinksDnsZones: privateLinksDnsZones
  }
  dependsOn: [
    CmnZones
    projectResourceGroupExists
  ]
}

// Vision Services Private DNS
module privateDnsVision '../modules/privateDns.bicep' = if(centralDnsZoneByPolicyInHub == false && enableAzureAIVision == true) {
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  name: take('03-privDnsVision${deploymentProjSpecificUniqueSuffix}', 64)
  params: {
    dnsConfig: var_csVision_dnsConfig
    privateLinksDnsZones: privateLinksDnsZones
  }
  dependsOn: [
    CmnZones
    projectResourceGroupExists
  ]
}

// Speech Services Private DNS
module privateDnsSpeech '../modules/privateDns.bicep' = if(centralDnsZoneByPolicyInHub == false && enableAzureSpeech == true) {
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  name: take('03-privDnsSpeech${deploymentProjSpecificUniqueSuffix}', 64)
  params: {
    dnsConfig: var_csSpeech_dnsConfig
    privateLinksDnsZones: privateLinksDnsZones
  }
  dependsOn: [
    CmnZones
    projectResourceGroupExists
  ]
}

// Document Intelligence Private DNS
module privateDnsDocInt '../modules/privateDns.bicep' = if(centralDnsZoneByPolicyInHub == false && enableAIDocIntelligence == true) {
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  name: take('03-privDnsDocInt${deploymentProjSpecificUniqueSuffix}', 64)
  params: {
    dnsConfig: var_csDocIntelligence_dnsConfig
    privateLinksDnsZones: privateLinksDnsZones
  }
  dependsOn: [
    CmnZones
    projectResourceGroupExists
  ]
}

// Azure OpenAI Private DNS
module privateDnsAzureOpenAI '../modules/privateDns.bicep' = if(!openaiExists && enableAzureOpenAI && !centralDnsZoneByPolicyInHub) {
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  name: take('03-privDnsLAOAI${deploymentProjSpecificUniqueSuffix}', 64)
  params: {
    dnsConfig: var_csAzureOpenAI_dnsConfig
    privateLinksDnsZones: privateLinksDnsZones
  }
  dependsOn: [
    CmnZones
    projectResourceGroupExists
  ]
}

// AI Search Service Private DNS
module privateDnsAiSearchService '../modules/privateDns.bicep' = if(!aiSearchExists && !centralDnsZoneByPolicyInHub && needsAISearch) {
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  name: take('03-privDnsAISearch${deploymentProjSpecificUniqueSuffix}', 64)
  params: {
    dnsConfig: var_aiSearchService_dnsConfig
    privateLinksDnsZones: privateLinksDnsZones
  }
  dependsOn: [
    CmnZones
    projectResourceGroupExists
  ]
}

// Storage for AI Search Private DNS
module privateDnsStorageGenAI '../modules/privateDns.bicep' = if(!storageAccount2001Exists && centralDnsZoneByPolicyInHub == false) {
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  name: take('03-privDnsSAGenAI${deploymentProjSpecificUniqueSuffix}', 64)
  params: {
    dnsConfig: var_sa4AIsearch_dnsConfig
    privateLinksDnsZones: privateLinksDnsZones
  }
  dependsOn: [
    CmnZones
    projectResourceGroupExists
  ]
}

// ============== DIAGNOSTIC SETTINGS ==============

// AI Services Diagnostic Settings
module aiServicesDiagnostics '../modules/diagnostics/cognitiveServicesDiagnostics.bicep' = if ((!aiServicesExists || updateDiagnosticSettings) && enableAIServices && !skipDiagAIServices) {
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  name: take('03-diagAIServices-${deploymentProjSpecificUniqueSuffix}', 64)
  params: {
    cognitiveServiceName: aiServicesName
    logAnalyticsWorkspaceId: logAnalyticsWorkspace.id
    diagnosticSettingLevel: diagnosticSettingLevel
  }
  dependsOn: [
    aiServices
  ]
}

// Azure OpenAI diagnostics for an account that pre-dates this deployment. Newly created
// OpenAI accounts are configured by csOpenAI.bicep in the same deployment, avoiding a
// conflicting second diagnostic setting named "default".
module openaiDiagnostics '../modules/diagnostics/cognitiveServicesDiagnostics.bicep' = if (openaiExists && enableAzureOpenAI && !skipDiagAOAI) {
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  name: take('03-diagOpenAI-${deploymentProjSpecificUniqueSuffix}', 64)
  params: {
    cognitiveServiceName: aoaiName
    logAnalyticsWorkspaceId: logAnalyticsWorkspace.id
    diagnosticSettingLevel: diagnosticSettingLevel
    includeAzureOpenAIUsageTelemetry: true
  }
}
// Content Safety Diagnostic Settings
module contentSafetyDiagnostics '../modules/diagnostics/cognitiveServicesDiagnostics.bicep' = if (enableContentSafety && !skipDiagContentSafety) {
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  name: take('03-diagContentSafety-${deploymentProjSpecificUniqueSuffix}', 64)
  params: {
    cognitiveServiceName: 'cs-${projectName}-${locationSuffix}-${env}-${uniqueInAIFenv}${commonResourceSuffix}'
    logAnalyticsWorkspaceId: logAnalyticsWorkspace.id
    diagnosticSettingLevel: diagnosticSettingLevel
  }
  dependsOn: [
    csContentSafety
  ]
}

// Vision Services Diagnostic Settings
module visionDiagnostics '../modules/diagnostics/cognitiveServicesDiagnostics.bicep' = if (enableAzureAIVision && !skipDiagVision) {
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  name: take('03-diagVision-${deploymentProjSpecificUniqueSuffix}', 64)
  params: {
    cognitiveServiceName: (!empty(serviceSettingOverrideRegionAzureAIVisionShort)) ? 'vision-${projectName}-${serviceSettingOverrideRegionAzureAIVisionShort}-${env}-${uniqueInAIFenv}${commonResourceSuffix}' : 'vision-${projectName}-${locationSuffix}-${env}-${uniqueInAIFenv}${commonResourceSuffix}'
    logAnalyticsWorkspaceId: logAnalyticsWorkspace.id
    diagnosticSettingLevel: diagnosticSettingLevel
  }
  dependsOn: [
    csVision
  ]
}

// Speech Services Diagnostic Settings
module speechDiagnostics '../modules/diagnostics/cognitiveServicesDiagnostics.bicep' = if (enableAzureSpeech && !skipDiagSpeech) {
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  name: take('03-diagSpeech-${deploymentProjSpecificUniqueSuffix}', 64)
  params: {
    cognitiveServiceName: 'speech-${projectName}-${locationSuffix}-${env}-${uniqueInAIFenv}${commonResourceSuffix}'
    logAnalyticsWorkspaceId: logAnalyticsWorkspace.id
    diagnosticSettingLevel: diagnosticSettingLevel
  }
  dependsOn: [
    csSpeech
  ]
}

// Document Intelligence Diagnostic Settings
module docIntelligenceDiagnostics '../modules/diagnostics/cognitiveServicesDiagnostics.bicep' = if (enableAIDocIntelligence && !skipDiagDocIntelligence) {
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  name: take('03-diagDocInt-${deploymentProjSpecificUniqueSuffix}', 64)
  params: {
    cognitiveServiceName: 'docs-${projectName}-${locationSuffix}-${env}-${uniqueInAIFenv}${commonResourceSuffix}'
    logAnalyticsWorkspaceId: logAnalyticsWorkspace.id
    diagnosticSettingLevel: diagnosticSettingLevel
  }
  dependsOn: [
    csDocIntelligence
  ]
}

// AI Search Diagnostic Settings
module aiSearchDiagnostics '../modules/diagnostics/aiSearchDiagnostics.bicep' = if (needsAISearch && !skipDiagAISearch) {
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  name: take('03-diagAISearch-${deploymentProjSpecificUniqueSuffix}', 64)
  params: {
    searchServiceName: safeNameAISearch
    logAnalyticsWorkspaceId: logAnalyticsWorkspace.id
    diagnosticSettingLevel: diagnosticSettingLevel
  }
  dependsOn: [
    aiSearchService
  ]
}

// Storage Account Diagnostic Settings (for AI Search storage)
module storageAccountDiagnostics '../modules/diagnostics/storageAccountDiagnostics.bicep' = if ((!storageAccount2001Exists || updateDiagnosticSettings)) {
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  name: take('03-diagStorage-${deploymentProjSpecificUniqueSuffix}', 64)
  params: {
    storageAccountName: storageAccount2001Name
    logAnalyticsWorkspaceId: logAnalyticsWorkspace.id
    diagnosticSettingLevel: diagnosticSettingLevel
  }
  dependsOn: [
    sa4AIsearch
  ]
}

// ============== OUTPUTS - Simplified ==============
// Note: Outputs removed to avoid conditional module reference issues
// Resource outputs should be retrieved from foundation deployment or
// through separate queries after deployment completion
