// ============================================================================
// AI Factory - Dashboard Deployment (10-aifactory-dashboards.bicep)
// ============================================================================
// This deploys Azure dashboards for the AI Factory project
// Dependencies: 01-foundation.bicep (for resource groups and naming)
// Components: Project dashboard and optional native My Project Usage & Cost workbook

targetScope = 'subscription'

// ============================================================================
// PARAMETERS - Core Configuration
// ============================================================================

@description('AI Factory version information')
param aifactoryVersionMajor int = 1
param aifactoryVersionMinor int = 22
var activeVersion = 122

@description('Diagnostic setting level for monitoring and logging')
@allowed(['gold', 'silver', 'bronze'])
param diagnosticSettingLevel string = 'silver'
@description('Log Analytics workspace of this environment, resolved by 01-foundation (modules/common/logging.bicep) and passed by the pipeline. Empty: the common workspace of this environment, as before.')
param logAnalyticsWorkspaceId string = ''
var laTargetSet = startsWith(logAnalyticsWorkspaceId, '/subscriptions/')
var laTargetParts = split('${logAnalyticsWorkspaceId}/////////', '/')

// ============================================================================
// PARAMETERS - Environment & Location
// ============================================================================

@description('Environment: dev, test, or prod')
@allowed(['dev', 'test', 'prod'])
param env string

@description('Azure region location')
param location string

@description('Location suffix (e.g., "weu", "swc")')
param locationSuffix string

@description('Project number (e.g., "005")')
param projectNumber string

// ============================================================================
// PARAMETERS - Resource Groups & Naming
// ============================================================================

@description('Resource group naming')
param commonRGNamePrefix string
param aifactorySuffixRG string
param commonResourceSuffix string
param resourceSuffix string

@description('Common resource configuration')
param commonResourceGroup_param string = ''

@description('Common resource name identifier. Default is "esml-common"')
param commonResourceName string = 'esml-common'

@description('Project prefix for naming')
param projectPrefix string = 'esml-'

@description('Project suffix for naming')
param projectSuffix string = '-rg'

// ============================================================================
// PARAMETERS - RBAC & Security
// ============================================================================

@description('Technical contact information')
param technicalContactId string = ''
param technicalContactEmail string = ''
param technicalAdminsObjectID string = ''
param technicalAdminsEmail string = ''

// ============================================================================
// PARAMETERS - Networking (Required for naming convention)
// ============================================================================

@description('Required subnet IDs from subnet calculator')
param genaiSubnetId string
param aksSubnetId string
param acaSubnetId string = ''

@description('Create the Azure-native My Project Usage & Cost workbook from existing telemetry; no new workspace/roles/ingestion. Set false to omit it.')
param enableMyProjectDashboard bool = true
@description('Optional override for the existing project Application Insights ARM ID.')
param myProjectApplicationInsightsResourceId string = ''
@description('Optional override for the existing common Log Analytics workspace ARM ID.')
param myProjectLogAnalyticsResourceId string = ''
@description('Optional opaque canonical telemetry factory ID. Empty requires explicit workbook selection, never RG inference.')
param myProjectFactoryId string = ''
@description('Optional opaque canonical telemetry scale set ID. Empty requires explicit workbook selection.')
param myProjectScaleSetId string = ''
@description('Fixed telemetry environment; deployment test defaults to stage.')
param myProjectTelemetryEnvironment string = env == 'test' ? 'stage' : env
@description('Default IANA time zone for inclusive local dates; DST-aware.')
param myProjectTimeZone string = 'Europe/Berlin'
@description('Reviewed completeness keys: questions, devices, feedback, cart, bookings, cases, stateBaseline, metering, billing. Unspecified channels are false.')
param myProjectCoverage object = {}
@minValue(30)
@maxValue(90)
@description('Bounded state history; requires an explicitly reviewed full baseline for state totals.')
param myProjectStateHistoryDays int = 90

@description('Opt in to the existing agent evidence workbook in the common RG. Creates only a saved workbook; no collection, diagnostics, roles or ingestion.')
param enableAgentMonitoring bool = false
@description('Explicit existing, authorized Log Analytics workspace ARM ID. Required when enableAgentMonitoring is true.')
param agentMonitoringWorkspaceResourceId string = ''

@description('Whether AI Foundry was added (addAIFoundry=true) — affects AI Foundry V2 account naming')
param addAIFoundry bool = false

@description('Service configuration used to describe the deployed project on its dashboard.')
param enableAIFoundry bool = false
param enableAIFoundryHub bool = false
param addAIFoundryHub bool = false
param enableAFoundryCaphost bool = false
param enableAISearch bool = false
param addAISearch bool = false
param enableCosmosDB bool = false
param enableAzureOpenAI bool = false
param enableAIServices bool = false
param enableAzureAIVision bool = false
param enableAzureSpeech bool = false
param enableAIDocIntelligence bool = false
param enableContentSafety bool = false
param enableBing bool = false
param enableBingCustomSearch bool = false
param enableAzureMachineLearning bool = false
param addAzureMachineLearning bool = false
param enableAKS bool = false
param enableAksForAzureML bool = false
param enableDatafactory bool = false
param enableDatabricks bool = false
param enableContainerApps bool = false
param enableFunction bool = false
param enableWebApp bool = false
param enableLogicApps bool = false
param enableEventHubs bool = false
param enableBotService bool = false
param enablePostgreSQL bool = false
param enableRedisCache bool = false
param enableSQLDatabase bool = false
param enableElasticsearch bool = false
param allowPublicAccessWhenBehindVnet bool = false
param enablePublicGenAIAccess bool = false
param enablePublicAccessWithPerimeter bool = false
param cmk bool = false
param useCommonACR bool = true
param acrSku string = 'Premium'
param cosmosKind string = 'GlobalDocumentDB'
param aksSkuName string = 'Base'
param aksSkuTier string = 'Standard'
param skuAISearchDev string = 'standard'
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
param skuPostgreSQLDev string = 'Standard_B1ms'
param skuPostgreSQLStageProd string = 'Standard_B1ms'
param skuRedisDev string = 'Standard'
param skuRedisStageProd string = 'Standard'
param skuSQLDatabaseDev string = 'S0'
param skuSQLDatabaseStageProd string = 'S0'
param skuElasticDev string = 'ess-consumption-2024_Monthly'
param skuElasticStageProd string = 'ess-consumption-2024_Monthly'
param skuWebAppDev string = 'P1v3'
param skuWebAppStageProd string = 'P1v3'
param skuFunctionDev string = 'EP1'
param skuFunctionStageProd string = 'EP1'

// ============================================================================
// PARAMETERS - Random Values & Salts
// ============================================================================

@description('Random value for unique naming')
param randomValue string = ''

@description('Salt values for random naming')
param aifactorySalt10char string = ''

// ============================================================================
// PARAMETERS - Tags
// ============================================================================

@description('Resource tags')
param tags object = {}
param tagsProject object = {}

// ============================================================================
// COMPUTED VARIABLES
// ============================================================================

var subscriptionIdDevTestProd = subscription().subscriptionId
var projectName = 'prj${projectNumber}'
var commonResourceGroup = !empty(commonResourceGroup_param) ? commonResourceGroup_param : '${commonRGNamePrefix}${commonResourceName}-${locationSuffix}-${env}${aifactorySuffixRG}'
var targetResourceGroup = '${commonRGNamePrefix}${projectPrefix}${replace(projectName, 'prj', 'project')}-${locationSuffix}-${env}${aifactorySuffixRG}${projectSuffix}'

// Reference existing resource groups
resource commonResourceGroupRef 'Microsoft.Resources/resourceGroups@2024-07-01' existing = {
  name: commonResourceGroup
  scope: subscription(subscriptionIdDevTestProd)
}

resource projectResourceGroupRef 'Microsoft.Resources/resourceGroups@2024-07-01' existing = {
  name: targetResourceGroup
  scope: subscription(subscriptionIdDevTestProd)
}

// ============================================================================
// MODULE DEPLOYMENTS
// ============================================================================

// Project Dashboard
module projectDashboard '../modules/projectDash01.bicep' = {
  name: '10-dashboard-${projectName}-${uniqueString(projectResourceGroupRef.id)}'
  scope: resourceGroup(subscriptionIdDevTestProd, targetResourceGroup)
  params: {
    // Environment & Location
    env: env
    location: location
    locationSuffix: locationSuffix
    projectNumber: projectNumber
    
    // Naming & Resource Groups
    commonResourceSuffix: commonResourceSuffix
    resourceSuffix: resourceSuffix
    randomValue: randomValue
    aifactorySalt10char: aifactorySalt10char
    aifactorySuffixRG: aifactorySuffixRG
    commonRGNamePrefix: commonRGNamePrefix
    commonResourceGroupName: commonResourceGroup
    subscriptionIdDevTestProd: subscriptionIdDevTestProd
    projectPrefix: projectPrefix
    projectSuffix: projectSuffix
    
    // RBAC & Security
    technicalAdminsObjectID: (contains(tags, 'AIF-Persona-Access') && tags['AIF-Persona-Access'] == 'groups-v1') ? '' : technicalAdminsObjectID
    technicalAdminsEmail: (contains(tags, 'AIF-Persona-Access') && tags['AIF-Persona-Access'] == 'groups-v1') ? '' : technicalAdminsEmail
    
    // Networking (Required for naming convention)
    genaiSubnetId: genaiSubnetId
    aksSubnetId: aksSubnetId
    acaSubnetId: acaSubnetId

    enableMyProjectDashboard: enableMyProjectDashboard
    myProjectApplicationInsightsResourceId: myProjectApplicationInsightsResourceId
    myProjectLogAnalyticsResourceId: !empty(myProjectLogAnalyticsResourceId) ? myProjectLogAnalyticsResourceId : (laTargetSet ? logAnalyticsWorkspaceId : '')
    myProjectFactoryId: myProjectFactoryId
    myProjectScaleSetId: myProjectScaleSetId
    myProjectTelemetryEnvironment: myProjectTelemetryEnvironment
    myProjectTimeZone: myProjectTimeZone
    myProjectCoverage: myProjectCoverage
    myProjectStateHistoryDays: myProjectStateHistoryDays
    agentMonitoringWorkbookResourceId: enableAgentMonitoring ? agentMonitoringWorkbook!.outputs.workbookResourceId : ''

    // AI Foundry naming mode
    addAIFoundry: addAIFoundry

    // Dashboard service inventory
    enableAIFoundry: enableAIFoundry
    enableAIFoundryHub: enableAIFoundryHub
    addAIFoundryHub: addAIFoundryHub
    enableAFoundryCaphost: enableAFoundryCaphost
    enableAISearch: enableAISearch
    addAISearch: addAISearch
    enableCosmosDB: enableCosmosDB
    enableAzureOpenAI: enableAzureOpenAI
    enableAIServices: enableAIServices
    enableAzureAIVision: enableAzureAIVision
    enableAzureSpeech: enableAzureSpeech
    enableAIDocIntelligence: enableAIDocIntelligence
    enableContentSafety: enableContentSafety
    enableBing: enableBing
    enableBingCustomSearch: enableBingCustomSearch
    enableAzureMachineLearning: enableAzureMachineLearning
    addAzureMachineLearning: addAzureMachineLearning
    enableAKS: enableAKS
    enableAksForAzureML: enableAksForAzureML
    enableDatafactory: enableDatafactory
    enableDatabricks: enableDatabricks
    enableContainerApps: enableContainerApps
    enableFunction: enableFunction
    enableWebApp: enableWebApp
    enableLogicApps: enableLogicApps
    enableEventHubs: enableEventHubs
    enableBotService: enableBotService
    enablePostgreSQL: enablePostgreSQL
    enableRedisCache: enableRedisCache
    enableSQLDatabase: enableSQLDatabase
    enableElasticsearch: enableElasticsearch
    allowPublicAccessWhenBehindVnet: allowPublicAccessWhenBehindVnet
    enablePublicGenAIAccess: enablePublicGenAIAccess
    enablePublicAccessWithPerimeter: enablePublicAccessWithPerimeter
    cmk: cmk
    useCommonACR: useCommonACR
    acrSku: acrSku
    cosmosKind: cosmosKind
    aksSkuName: aksSkuName
    aksSkuTier: aksSkuTier
    skuAISearchDev: skuAISearchDev
    skuAISearchStageProd: skuAISearchStageProd
    skuAIServicesDev: skuAIServicesDev
    skuAIServicesStageProd: skuAIServicesStageProd
    skuOpenAIDev: skuOpenAIDev
    skuOpenAIStageProd: skuOpenAIStageProd
    skuContentSafetyDev: skuContentSafetyDev
    skuContentSafetyStageProd: skuContentSafetyStageProd
    skuVisionDev: skuVisionDev
    skuVisionStageProd: skuVisionStageProd
    skuSpeechDev: skuSpeechDev
    skuSpeechStageProd: skuSpeechStageProd
    skuDocIntelligenceDev: skuDocIntelligenceDev
    skuDocIntelligenceStageProd: skuDocIntelligenceStageProd
    skuPostgreSQLDev: skuPostgreSQLDev
    skuPostgreSQLStageProd: skuPostgreSQLStageProd
    skuRedisDev: skuRedisDev
    skuRedisStageProd: skuRedisStageProd
    skuSQLDatabaseDev: skuSQLDatabaseDev
    skuSQLDatabaseStageProd: skuSQLDatabaseStageProd
    skuElasticDev: skuElasticDev
    skuElasticStageProd: skuElasticStageProd
    skuWebAppDev: skuWebAppDev
    skuWebAppStageProd: skuWebAppStageProd
    skuFunctionDev: skuFunctionDev
    skuFunctionStageProd: skuFunctionStageProd
    
    // Tags
    tags: union(tags, tagsProject, {
      'AI-Factory-Phase': '10-dashboards'
      'AI-Factory-Version': '${aifactoryVersionMajor}.${aifactoryVersionMinor}'
      'Deployment-Type': 'dashboard'
    })
  }
  dependsOn: [
    projectResourceGroupRef
    commonResourceGroupRef
  ]
}

module agentMonitoringWorkbook '../modules/monitoring/agentMonitoringWorkbook.bicep' = if (enableAgentMonitoring) {
  name: '10-agent-monitoring-${uniqueString(commonResourceGroupRef.id)}'
  scope: resourceGroup(subscriptionIdDevTestProd, commonResourceGroup)
  params: {
    enableAgentMonitoring: true
    location: location
    workspaceResourceId: agentMonitoringWorkspaceResourceId
    tags: tags
  }
}

// ============================================================================
// OUTPUTS
// ============================================================================

@description('Dashboard deployment outputs')
output dashboardOutputs object = {
  // Dashboard Information
  dashboardId: projectDashboard.outputs.dashboardId
  dashboardName: projectDashboard.outputs.dashboardName
  dashboardUrl: projectDashboard.outputs.dashboardUrl
  myProjectWorkbookId: projectDashboard.outputs.myProjectWorkbookId
  myProjectWorkbookName: projectDashboard.outputs.myProjectWorkbookName
  myProjectWorkbookUrl: projectDashboard.outputs.myProjectWorkbookUrl
  myProjectSourceIds: projectDashboard.outputs.myProjectSourceIds
  agentMonitoringWorkbookId: enableAgentMonitoring ? agentMonitoringWorkbook!.outputs.workbookResourceId : ''
  agentMonitoringWorkbookUrl: enableAgentMonitoring ? agentMonitoringWorkbook!.outputs.workbookUrl : ''
  
  // AI Foundry Information
  aiFoundryUrl: projectDashboard.outputs.aiFoundryUrl
  
  // Project Information
  projectName: projectDashboard.outputs.projectName
  projectResourceGroup: targetResourceGroup
  commonResourceGroup: commonResourceGroup
}

@description('Ready for next deployment layer')
output dashboardsComplete bool = true

@description('Azure-native My Project workbook outputs; empty when explicitly disabled.')
output myProjectWorkbookId string = projectDashboard.outputs.myProjectWorkbookId
output myProjectWorkbookName string = projectDashboard.outputs.myProjectWorkbookName
output myProjectWorkbookUrl string = projectDashboard.outputs.myProjectWorkbookUrl
output myProjectSourceIds object = projectDashboard.outputs.myProjectSourceIds

output agentMonitoringWorkbookId string = enableAgentMonitoring ? agentMonitoringWorkbook!.outputs.workbookResourceId : ''
output agentMonitoringWorkbookUrl string = enableAgentMonitoring ? agentMonitoringWorkbook!.outputs.workbookUrl : ''

@description('Dashboard access information')
output dashboardAccess object = {
  portalUrl: projectDashboard.outputs.dashboardUrl
  myProjectWorkbookUrl: projectDashboard.outputs.myProjectWorkbookUrl
  agentMonitoringWorkbookUrl: enableAgentMonitoring ? agentMonitoringWorkbook!.outputs.workbookUrl : ''
  directAccess: 'Navigate to Azure Portal > Dashboards > ${projectDashboard.outputs.dashboardName}'
  description: 'Project dashboard with quick access to AI Factory resources and services'
}
