// Stand-alone incremental deployment in the existing Foundry account's RG.
// Review one target at a time, after phase 09 and outside all other account/tag writes.
// A: a dedicated account. B: a new or already-owned dedicated model on a shared account.
targetScope = 'resourceGroup'

param pattern 'None' | 'A' | 'B' = 'None'

@description('Reviewed existing Foundry account name in this resource group, not a project or endpoint.')
@minLength(2)
@maxLength(64)
param accountName string

@description('Exact gateway costCenterId slug. Never supply a caller identifier or a secret.')
@minLength(1)
@maxLength(64)
param costCenter string

@minLength(1)
@maxLength(64)
param billingTagKey string = 'costCenter'

@description('Pattern B: reviewed project code, not a user or service principal.')
@maxLength(64)
param projectId string = ''

@description('Pattern B: exact OpenAI model name. Review the full <modelName>--<projectId> against the route and existing deployments.')
@maxLength(64)
param modelName string = ''

param modelVersion string = ''
param skuName string = 'DataZoneStandard'

@minValue(1)
param capacity int = 1

func validName(text string, initial string, alphabet string) bool => empty(text) || length(text) > 64
  ? false
  : contains(initial, substring(text, 0, 1)) && empty(filter(range(0, length(text)), i => !contains(alphabet, substring(text, i, 1))))

var letters = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz'
var alphanumeric = '${letters}0123456789'
var safeChars = '${alphanumeric}_.-'
var reserved = ['deployment', 'project', 'agent.name', 'aifprojectid']
var canonicalKey = toLower(billingTagKey) != 'costcenter' || billingTagKey == 'costCenter'
var tagKey = validName(billingTagKey, letters, safeChars) && canonicalKey && !contains(reserved, toLower(billingTagKey))
  ? billingTagKey
  : fail('Invalid or reserved billingTagKey. Use canonical costCenter or [A-Za-z][A-Za-z0-9_.-]{0,63}, excluding deployment, project, agent.name and aifProjectId.')
var code = validName(costCenter, toLower(alphanumeric), toLower(safeChars)) ? costCenter : fail('Provide the reviewed lower-case costCenter slug.')

resource account 'Microsoft.CognitiveServices/accounts@2025-06-01' existing = {
  name: accountName
}

// Tags PUT replaces the set. Read the current account tags (not RG tags), retain
// original key casing and fail on reassignment. This is not a concurrent merge.
var currentTags = pattern == 'A' ? (account.?tags ?? {}) : {}
var matchingTags = filter(items(currentTags), tag => toLower(tag.key) == toLower(tagKey))

resource accountTags 'Microsoft.Resources/tags@2021-04-01' = if (pattern == 'A') {
  scope: account
  name: 'default'
  properties: {
    tags: empty(matchingTags)
      ? union(currentTags, { '${tagKey}': code })
      : (matchingTags[0].value == code ? currentTags : fail('Existing account billing tag conflict. Review ownership before reassigning costs.'))
  }
}

var fullName = '${modelName}--${projectId}'
var validParts = validName(modelName, alphanumeric, safeChars) && validName(projectId, toLower(alphanumeric), toLower(safeChars))
var deploymentName = pattern != 'B' ? 'disabled' : (validParts && length(fullName) <= 64
  ? fullName
  : fail('Review modelName--projectId: require a valid model name, lower-case project slug and at most 64 characters.'))

resource dedicatedModel 'Microsoft.CognitiveServices/accounts/deployments@2025-06-01' = if (pattern == 'B') {
  parent: account
  name: deploymentName
  tags: union({
    costCenter: code
    aifProjectId: projectId
  }, tagKey == 'costCenter' ? {} : { '${tagKey}': code })
  sku: {
    name: !empty(trim(skuName)) ? skuName : fail('Review skuName for the selected region.')
    capacity: capacity
  }
  properties: {
    model: {
      name: modelName
      format: 'OpenAI'
      version: !empty(trim(modelVersion)) ? modelVersion : fail('Review modelVersion for the selected model.')
    }
  }
}
