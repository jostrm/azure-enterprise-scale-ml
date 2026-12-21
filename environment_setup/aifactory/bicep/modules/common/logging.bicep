// ================================================================
// LOG ANALYTICS TARGET
// The one place that decides which Log Analytics workspace receives ESAF's logs: diagnostic settings,
// Application Insights, Container Apps, AKS, VM data collection, dashboards, workbooks and AMPLS.
// See ../diagnostics/readme.md.
//
// Pure functions of deployment parameters: the result is known when the deployment starts, so it can
// name and scope an `existing` workspace. Import them; never compute the workspace in a phase.
//
//   import { resolveLogAnalyticsTarget, commonResourceGroupName } from '../modules/common/logging.bicep'
//
// enableHubLoggingWorkspace false  -> the common workspace of this environment, exactly as before.
// enableHubLoggingWorkspace true   -> hubLogAnalyticsWorkspaceId if set (bring your own, never modified),
//   else external hub (centralDnsZoneByPolicyInHub, wins) -> la-esaf-hub-<locationSuffix> in the hub DNS
//   subscription and resource group, created by the common pipeline,
//   else own hub (enableAIFactoryHub, or access_hub_mode integrated + setup_hub_access) -> the Dev common
//   workspace, where the own hub lives,
//   else standalone -> the common workspace of this environment, with a warning.
// ================================================================

@export()
@description('Inputs of resolveLogAnalyticsTarget: plain deployment parameters.')
type logAnalyticsTargetInput = {
  @description('enableHubLoggingWorkspace: send every environment to one workspace in the hub.')
  enableHubLoggingWorkspace: bool
  @description('hubLogAnalyticsWorkspaceId: full resource ID of an existing workspace. Wins over the hub mode when hub logging is on.')
  hubLogAnalyticsWorkspaceId: string
  @description('centralDnsZoneByPolicyInHub: an external hub.')
  centralDnsZoneByPolicyInHub: bool
  @description('enableAIFactoryHub: ESAF\'s own hub.')
  enableAIFactoryHub: bool
  @description('access_hub_mode: "integrated" with setup_hub_access is also the own hub.')
  accessHubMode: string
  @description('setup_hub_access')
  setupHubAccess: bool
  @description('privDnsSubscription_param: the external hub subscription.')
  privDnsSubscription: string
  @description('privDnsResourceGroup_param: the external hub resource group. <network_env> is replaced with networkEnv.')
  privDnsResourceGroup: string
  @description('network_env')
  networkEnv: string
  @description('Subscription of this environment.')
  subscriptionId: string
  @description('Common resource group of this environment.')
  commonResourceGroupName: string
  @description('dev_sub_id. Empty or a placeholder means the subscription of this environment.')
  devSubscriptionId: string
  @description('Common resource group of the Dev environment, see commonResourceGroupName().')
  devCommonResourceGroupName: string
  @description('dev, test or prod')
  env: string
  locationSuffix: string
  commonResourceSuffix: string
  @description('Short common name, "cmn".')
  cmnName: string
}

@export()
@description('The workspace that receives the logs of this environment.')
type logAnalyticsTarget = {
  @description('environment, externalHub, ownHub or byo')
  mode: string
  subscriptionId: string
  resourceGroup: string
  name: string
  id: string
  @description('False for a workspace given through hubLogAnalyticsWorkspaceId: ESAF never changes it.')
  createdByEsaf: bool
  @description('Empty, or why hub logging was asked for but not applied.')
  warning: string
}

@export()
@description('The common resource group of an environment, as every phase names it.')
func commonResourceGroupName(commonResourceGroupParam string, commonRGNamePrefix string, commonResourceName string,
    locationSuffix string, env string, aifactorySuffixRG string) string =>
  !empty(commonResourceGroupParam)
    ? commonResourceGroupParam
    : '${commonRGNamePrefix}${commonResourceName}-${locationSuffix}-${env}${aifactorySuffixRG}'

@export()
@description('The common workspace of an environment: la-<cmn>-<loc>-<env>-<unique>. <unique> hashes the common resource group ID, as CmnAIfactoryNaming does.')
func commonWorkspaceName(cmnName string, locationSuffix string, env string, subscriptionId string,
    resourceGroupName string, commonResourceSuffix string) string =>
  'la-${cmnName}-${locationSuffix}-${env}-${substring(uniqueString('/subscriptions/${subscriptionId}/resourceGroups/${resourceGroupName}'), 0, 5)}${commonResourceSuffix}'

@export()
@description('The workspace ESAF creates in an external hub. One per location, shared by Dev, Stage and Prod.')
func hubWorkspaceName(locationSuffix string) string => 'la-esaf-hub-${locationSuffix}'

func workspaceResourceId(subscriptionId string, resourceGroupName string, name string) string =>
  '/subscriptions/${subscriptionId}/resourceGroups/${resourceGroupName}/providers/Microsoft.OperationalInsights/workspaces/${name}'

func target(mode string, subscriptionId string, resourceGroupName string, name string, createdByEsaf bool,
    warning string) logAnalyticsTarget => {
  mode: mode
  subscriptionId: subscriptionId
  resourceGroup: resourceGroupName
  name: name
  id: workspaceResourceId(subscriptionId, resourceGroupName, name)
  createdByEsaf: createdByEsaf
  warning: warning
}

// Padded split keeps the indexes valid for a short or malformed ID.
func idPart(resourceId string, index int) string => split('${resourceId}/////////', '/')[index]

// Empty, a template placeholder (<todo>...) or an Azure DevOps macro left unexpanded.
func unset(value string) bool => empty(trim(value)) || contains(toLower(value), '<todo') || startsWith(value, '$(')

func devSubscription(input logAnalyticsTargetInput) string =>
  unset(input.devSubscriptionId) ? input.subscriptionId : input.devSubscriptionId

func ownHub(input logAnalyticsTargetInput) bool =>
  input.enableAIFactoryHub || (toLower(input.accessHubMode) == 'integrated' && input.setupHubAccess)

func hubLoggingMode(input logAnalyticsTargetInput) string =>
  !input.enableHubLoggingWorkspace
    ? 'environment'
    : !empty(trim(input.hubLogAnalyticsWorkspaceId))
      ? 'byo'
      : input.centralDnsZoneByPolicyInHub
        ? (unset(input.privDnsSubscription) || unset(input.privDnsResourceGroup) ? 'externalHubIncomplete' : 'externalHub')
        : ownHub(input) ? 'ownHub' : 'standalone'

func environmentWarning(mode string) string =>
  mode == 'standalone'
    ? 'enableHubLoggingWorkspace is true, but this Factory has no hub (centralDnsZoneByPolicyInHub and enableAIFactoryHub are false): logs stay in the common workspace of each environment.'
    : mode == 'externalHubIncomplete'
      ? 'enableHubLoggingWorkspace with an external hub needs privDnsSubscription_param and privDnsResourceGroup_param, or hubLogAnalyticsWorkspaceId: logs stay in the common workspace of each environment.'
      : ''

@export()
@description('The Log Analytics workspace that receives the logs of this environment. See the header of this file.')
func resolveLogAnalyticsTarget(input logAnalyticsTargetInput) logAnalyticsTarget =>
  hubLoggingMode(input) == 'byo'
    ? target('byo', idPart(input.hubLogAnalyticsWorkspaceId, 2), idPart(input.hubLogAnalyticsWorkspaceId, 4),
        idPart(input.hubLogAnalyticsWorkspaceId, 8), false, '')
    : hubLoggingMode(input) == 'externalHub'
      ? target('externalHub', input.privDnsSubscription,
          replace(input.privDnsResourceGroup, '<network_env>', input.networkEnv),
          hubWorkspaceName(input.locationSuffix), true, '')
      : hubLoggingMode(input) == 'ownHub'
        ? target('ownHub', devSubscription(input), input.devCommonResourceGroupName,
            commonWorkspaceName(input.cmnName, input.locationSuffix, 'dev', devSubscription(input),
              input.devCommonResourceGroupName, input.commonResourceSuffix), true, '')
        : target('environment', input.subscriptionId, input.commonResourceGroupName,
            commonWorkspaceName(input.cmnName, input.locationSuffix, input.env, input.subscriptionId,
              input.commonResourceGroupName, input.commonResourceSuffix), true, environmentWarning(hubLoggingMode(input)))
