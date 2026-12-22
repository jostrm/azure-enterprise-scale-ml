# Logging in ESAF: diagnostic settings and Log Analytics

ESAF sends the resource logs and metrics of the services it deploys to a Log Analytics workspace through
Azure Monitor **diagnostic settings**. This page explains where the logs go in each hub mode, how long they
are kept, what each service sends, and why some services have a skip flag.

## In short

| Question | Answer |
|---|---|
| Where do logs go? | To one Log Analytics workspace per environment (Dev, Stage, Prod) in the common resource group. With `enableHubLoggingWorkspace: "true"` they go to one workspace in the hub instead. |
| How long are they kept? | `logAnalyticsRetentionDays`, default **30** days. Set **365** for one year (Azure allows 7–730). |
| How much is logged? | `diagnosticSettingLevel`: `gold` (default, `allLogs`), `silver` or `bronze`. |
| Can I turn one service off? | Yes, with its `skipDiag*` flag. Use it when an Azure Policy already sends that service's logs to the same workspace. |
| Are existing resources changed? | A diagnostic setting is normally created together with its resource. `updateDiagnosticSettings: "true"` rewrites ESAF's settings on existing resources for one run. See [Existing resources](#existing-resources) for the settings that a rerun adds anyway. |

## The hub modes

The **hub mode** is chosen when the Factory is created. It decides where the shared network lives, and with
`enableHubLoggingWorkspace` it also decides where the logging workspace lives. See
[Hub configuration intent](../../../../../documentation/gh-io/docs/parameters/advanced.md#hub-configuration-intent)
and the [architecture diagrams](https://jostrm.github.io/azure-enterprise-scale-ml/architectures/).

| External hub | Standalone, own hub (intent) | Standalone, no hub |
|---|---|---|
| <a href="https://github.com/jostrm/azure-enterprise-scale-ml/blob/main/documentation/gh-io/docs/assets/architecture/esaf-architecture-external-hub.svg"><img src="https://github.com/jostrm/azure-enterprise-scale-ml/blob/main/documentation/gh-io/docs/assets/architecture/esaf-architecture-external-hub.png?raw=true" width="300" alt="Diagram that shows the AI Factory connected to an external hub."></a> | Release 1.24 deploys no hub of its own: `enableAIFactoryHub` is configuration intent. For logging it means "send Stage and Prod to the Dev common workspace". | <a href="https://github.com/jostrm/azure-enterprise-scale-ml/blob/main/documentation/gh-io/docs/assets/architecture/esaf-architecture-standalone.svg"><img src="https://github.com/jostrm/azure-enterprise-scale-ml/blob/main/documentation/gh-io/docs/assets/architecture/esaf-architecture-standalone.png?raw=true" width="300" alt="Diagram that shows a standalone AI Factory without a hub."></a> |
| The Factory connects to a hub that you already own, in its own subscription and resource group. Several Factories can share it. | The network stays as in the standalone mode; only the logging target changes. | The Factory keeps its network and private DNS zones in its common resource group, one per environment. |
| `centralDnsZoneByPolicyInHub: "true"`, with `privDnsSubscription_param` and `privDnsResourceGroup_param` | `enableAIFactoryHub: "true"` | Both `centralDnsZoneByPolicyInHub` and `enableAIFactoryHub` are `"false"` |

Select a diagram to open it full size. The diagrams are the current ones from the main branch.

## Where the logs go

`enableHubLoggingWorkspace` chooses between a workspace per environment and one workspace in the hub.

| Hub mode | `enableHubLoggingWorkspace: "false"` (default) | `enableHubLoggingWorkspace: "true"` |
|---|---|---|
| External hub | The common workspace of each environment: `la-<cmn>-<loc>-<env>-<unique>` in the common resource group of Dev, Stage and Prod. | **One workspace in the external hub**: `hubLogAnalyticsWorkspaceId` if set, otherwise ESAF creates or reuses `la-esaf-hub-<loc>` in `privDnsSubscription_param` / `privDnsResourceGroup_param`. Dev, Stage and Prod all send there. |
| Own hub (`enableAIFactoryHub`) | The common workspace of each environment, as today. | **The Dev common workspace**, in the Dev common resource group. Stage and Prod send there too. |
| Standalone, no hub | The common workspace of each environment, as today. | No hub exists, so ESAF keeps the common workspace of each environment and the pipeline prints a warning. |

```mermaid
flowchart TD
  A{enableHubLoggingWorkspace} -- false --> C(Common workspace of each environment):::pink
  A -- true --> B{Hub mode}
  B -- external hub --> E(One workspace in the external hub subscription):::blue
  B -- own hub intent --> O(The Dev common workspace):::purple
  B -- standalone --> W(Common workspace of each environment, plus a warning):::pink
  classDef blue fill:#191919,stroke:#5AA9FF,stroke-width:2px,color:#ECF6FF
  classDef purple fill:#191919,stroke:#B07CFF,stroke-width:2px,color:#ECF6FF
  classDef pink fill:#191919,stroke:#FF6FD8,stroke-width:2px,color:#ECF6FF
```

Everything that writes to Log Analytics follows the same choice: diagnostic settings, workspace-based
Application Insights, the Container Apps environment, the AI Foundry hub, Container Insights and the VM data
collection rules. A workspace you bring keeps its own saved queries and AMPLS membership.

### How ESAF finds the workspace

One Bicep function decides, so every pipeline step agrees:

1. `resolveLogAnalyticsTarget` in [`modules/common/logging.bicep`](../common/logging.bicep) takes the hub
   settings and returns the target: mode, subscription, resource group, name, resource ID and any warning.
2. The common pipeline (`13-rgLevel.bicep`, through
   [`modules/monitoring/logAnalyticsTarget.bicep`](../monitoring/logAnalyticsTarget.bicep)) creates the
   external hub workspace `la-esaf-hub-<loc>` when ESAF owns it, in the Factory's region. It never creates or
   changes a workspace given through `hubLogAnalyticsWorkspaceId`.
3. The project pipeline's foundation phase (`01-foundation.bicep`) returns the same target as the output
   `logAnalyticsTarget`.
4. The step `61-foundation-logging-preflight` ([`scripts/logging-preflight.py`](../../scripts/logging-preflight.py))
   checks that the workspace exists, prints the warning if there is one, and hands its ID to the phases that
   follow as `logAnalyticsWorkspaceId`. With hub logging off the ID stays empty and every phase uses the
   common workspace of its environment, exactly as before.

Good to know:

- **The workspace must exist first.** A diagnostic setting can only point to a workspace that already exists.
  With `enableAIFactoryHub`, run the Dev common pipeline before Stage and Prod. In external-hub mode, ESAF creates the
  hub workspace in the common pipeline before any project phase uses it. The project pipeline stops at
  `61-foundation-logging-preflight` with a clear message if the workspace is missing.
- **Other subscriptions are fine, other tenants are not.** The workspace can be in another subscription when
  the deployment identity has access to both. A workspace in another Entra tenant needs Azure Lighthouse and
  is not supported here.
- **Bring your own workspace.** Set `hubLogAnalyticsWorkspaceId` to the full resource ID of an existing
  workspace, for example your landing zone's central workspace. ESAF then sends logs there and never changes
  that workspace: no retention, no access mode, no saved queries.
- **The per-environment workspaces stay.** With hub logging on, the common workspace of each environment is
  still deployed, so nothing that depends on it breaks, but it receives no new logs. Empty workspaces cost
  nothing.
- **An external hub's network environment counts.** If `privDnsResourceGroup_param` contains `<network_env>`,
  each network environment gets its own hub workspace, resolved exactly like the private DNS zones.

## Retention

`logAnalyticsRetentionDays` sets the interactive retention of every workspace that ESAF creates: the common
workspace of each environment and the hub workspace. The default is **30** days. Set **365** to keep a year.

```yaml
logAnalyticsRetentionDays: "30" # Default 30. Up to 365 for one year (Azure allows 7-730). Days past the free period are billed per GB.
```

A redeploy of the common pipeline updates the retention of existing workspaces. Tables that have their own
retention keep it. A workspace given through `hubLogAnalyticsWorkspaceId` is not changed.

## What each service sends

All settings go to the workspace chosen above, at `diagnosticSettingLevel`. `gold` sends the `allLogs`
category group and `AllMetrics`. **New** marks what this release added or turned on by default.

| Service | Bicep | What ESAF sends | Switch |
|---|---|---|---|
| Azure Kubernetes Service | `modules/aksCluster.bicep`, `modules/diagnostics/aksDiagnostics.bicep`, `modules/monitoring/aksContainerInsights.bicep` | **New:** control-plane logs (kube-audit-admin, controller-manager, scheduler, autoscaler, guard) on a new cluster, and on an existing one with `updateDiagnosticSettings` without deploying it again. **New:** Container Insights on a new cluster when switched on: the monitoring add-on with managed identity authentication and a data collection rule for ContainerLogV2, Kube events and inventory. | `enableAksContainerInsights`, default `false` |
| Virtual machines (admin and project VM) | `modules/monitoring/vmMonitoring.bicep` | **New:** Azure Monitor Agent with a data collection rule: performance counters plus System and Application events (Warning and above). The module also supports Linux (Syslog); ESAF's VMs are Windows. The admin VM gets it on the next common run. An existing project VM gets it on the next project run through `existingVmMonitoring.bicep`, which adds only the agent, the rule and the association: release 1.24 never deploys an existing project VM again. | `enableVmMonitoring`, default `true` |
| App Service | `webAppsDiagnostics.bicep` | On | |
| Azure Functions | `functionAppsDiagnostics.bicep` | On | |
| Azure Container Apps | `containerAppsDiagnostics.bicep`, `containerappsEnv.bicep` | Environment app logs, AllMetrics per app | |
| Azure Container Instances | Kong edge gateway (`environment_setup/aigateway/kong`) | **New:** opt-in container stdout (`ContainerInstanceLogs`) to an existing workspace: metadata only, one JSON line per request from the `aifactory-finops` plugin, no client address, path, header or credential. ACI only accepts the workspace customer ID and shared key, and ingestion must reach the workspace publicly; the key is a pipeline secret. | `kongGatewayLogAnalyticsEnabled`, default `false` |
| Azure Container Registry | `containerRegistryDiagnostics.bicep` | Project registry. **New:** the shared registry `acrcommon…`, set on every common pipeline run. | `skipDiagACR`, default `false` |
| Azure Load Balancer | `modules/diagnostics/loadBalancerDiagnostics.bicep` | **New:** health events (`LoadBalancerHealthEvent`) and `AllMetrics` of the `kubernetes` Standard Load Balancer that AKS creates in its node resource group, for outbound type `loadBalancer` (the default). A new cluster gets it on creation; an existing one with `updateDiagnosticSettings`. With `userDefinedRouting` AKS creates no such load balancer. | `enableLoadBalancerDiagnostics` (Bicep only), default `true` |
| Storage accounts | `storageAccountDiagnostics.bicep` | On: account plus blob, file, queue and table | |
| Key Vault | `keyVaultDiagnostics.bicep` | On: project vault. **New:** the common and admin vaults, set on every common pipeline run. | |
| Azure Database for PostgreSQL | `postgresqlDiagnostics.bicep` | On, at `diagnosticSettingLevel` | |
| Azure Cosmos DB | `cosmosDbDiagnostics.bicep` | On | |
| Microsoft Foundry | `cognitiveServicesDiagnostics.bicep` | On | |
| Azure OpenAI | `csOpenAI.bicep`, `cognitiveServicesDiagnostics.bicep` | New accounts: on. **New:** an account that already existed is on by default too. | `skipDiagAOAI`, default `false` (was `true`) |
| Event Hubs | AVM `event-hub/namespace` in `11-integration.bicep` | On, for a new namespace | |
| Logic Apps Consumption | AVM `logic/workflow` in `11-integration.bicep` | **New:** `allLogs` and `AllMetrics` for a new workflow | |
| Logic Apps Standard | `functionAppsDiagnostics.bicep` | **New:** app logs, `WorkflowRuntime` and `AllMetrics` for a new app; an existing one with `updateDiagnosticSettings` | |
| Azure AI Search | `aiSearchDiagnostics.bicep` | **New:** on by default, also for an existing search service | `skipDiagAISearch`, default `false` (was `true`) |
| API Management (AI gateway) | `esml-common/ai-gateway/apim/apim-diagnostics.bicep` | **New:** `allLogs` and `AllMetrics` in resource-specific tables, set by the AI gateway step on every run (see below) | `skipDiagAPIM`, default `false` |
| Document Intelligence | `cognitiveServicesDiagnostics.bicep` | **New:** on by default | `skipDiagDocIntelligence`, default `false` (was `true`) |
| AI Services | `cognitiveServicesDiagnostics.bicep` | **New:** on by default for a new account; an existing one with `updateDiagnosticSettings` | `skipDiagAIServices`, default `false` (was `true`) |
| Content Safety, Speech, Vision | `cognitiveServicesDiagnostics.bicep` | Opt-in | `skipDiagContentSafety`, `skipDiagSpeech`, `skipDiagVision`, default `true` (Bicep only) |

"Bicep only" means the flag is a parameter of `03-cognitive-services.bicep` that the pipelines don't pass; the
five flags whose default this release changed (`skipDiagACR`, `skipDiagAOAI`, `skipDiagDocIntelligence`,
`skipDiagAISearch`, `skipDiagAIServices`) are pipeline settings too.

**API Management.** The AI gateway step (`Deploy APIM Azure OpenAI pool`) adds the diagnostic setting
`aifactory-apim-diagnostics` to the APIM it configures. `scripts/common-logging-target.sh` reads the workspace that
the common pipeline resolved (the `logAnalyticsTarget` output of the `13-rgLevel` deployment of that environment).
If the common pipeline hasn't run for that environment yet, the step warns and deploys APIM without the setting.
`skipDiagAPIM: "true"` leaves it out.

**Container Instances.** The Kong edge gateway runs in ACI, which can only send container stdout to Log Analytics
with the workspace customer ID and shared key. Collection stays opt-in: set `kongGatewayLogAnalyticsEnabled:
"true"`, the workspace customer ID (a UUID, not the resource ID) and the key as a secret variable (Azure DevOps)
or environment secret (GitHub). The pipeline writes the three values to a private parameters file, never to the
command line. What reaches the workspace is metadata only, as on `main`: Kong's access and error logs are off
(`kong-aci.bicep`) and the `aifactory-finops` plugin writes one JSON line per request with the edge request ID,
status, duration and, when APIM returns them, the correlation ID and the project APIM authorized.

To cover anything Bicep doesn't create, such as resources teams add by hand, assign
the built-in Azure Policy initiative **Enable allLogs category group resource logging for supported resources to
Log Analytics** with the same workspace. Read the next section first.

## Why the skip flags exist

The `skipDiag*` flags avoid a conflict with Azure Policy. They were added to `03-cognitive-services.bicep` in
June 2026: in tenants where a policy (`DeployIfNotExists`, "Deploy diagnostic settings for Cognitive Services
to Log Analytics workspace") already created a setting called `default`, ARM rejected the second one: *Data
sink '&lt;workspaceId&gt;' is already used in diagnostic setting 'default' for category 'Audit'.* They have
defaulted to `true` since. This release sets `skipDiagAOAI`, `skipDiagDocIntelligence`, `skipDiagAISearch` and
`skipDiagAIServices` to `false`, as on `main`, and makes them, with the new `skipDiagACR`, pipeline settings so
that you can turn each one off again.

Separately, `csOpenAI.bicep` creates its own setting for a new Azure OpenAI account. That is why the module in
`03-cognitive-services.bicep` runs only for an account that already existed: a second setting would conflict.

Azure rejects two diagnostic settings on one resource that send the same category to the same workspace. So
the risk **grows with hub logging**: when your landing zone's policy and ESAF both send to the same hub
workspace, they collide. With the per-environment workspaces, they usually point to different workspaces and
don't. If you see that error, set the skip flag of that service to `"true"` and let the policy own the
setting.

## Existing resources

Most diagnostic modules run only when ESAF creates the resource, so a rerun doesn't touch a resource that ESAF
reused. After you switch `enableHubLoggingWorkspace` or change the level, set `updateDiagnosticSettings: "true"`
for one run. ESAF then rewrites its own settings, by the same names, on existing resources so they point to
the new workspace. Settings created by policy or by hand are left alone. Set the flag back to `"false"` after
the run.

`updateDiagnosticSettings` reaches every standalone diagnostic module of phases 02 to 11, PostgreSQL,
Container Apps, Logic Apps Standard and the AKS control plane and load balancer included. It doesn't reach the settings that are built into a resource's own module and so are
only written when the resource is created: Container Insights on AKS, a new Azure OpenAI account, Event Hubs
and Logic Apps Consumption. For those, use the Azure Policy initiative above, or recreate the resource.

Some settings are applied on every run, so the first run after an upgrade adds them to existing resources
without any flag:

- the shared container registry (`skipDiagACR`),
- Document Intelligence and an existing Azure OpenAI account (`skipDiagDocIntelligence`, `skipDiagAOAI`),
- the Azure Monitor Agent and data collection rule on the admin VM and an existing project VM
  (`enableVmMonitoring`),
- AI Search (`skipDiagAISearch`),
- the common and admin Key Vaults,
- API Management, on the next AI gateway run (`skipDiagAPIM`).

Set the switch first if you don't want that, for example when a policy already owns the setting.

## Who can read the logs

The hub workspace uses **resource-context access** (`enableLogAccessUsingOnlyResourcePermissions: true`): the
ESAF hub workspace in external-hub mode, and the Dev common workspace with `enableAIFactoryHub`. A project team that can
read its own resources can query their logs, but not those of other projects or environments. The core team
(`technicalAdminsObjectID`) gets Log Analytics Reader on the whole workspace. Project members keep Log
Analytics Reader on the common workspace of their environment, which no longer receives new logs. A Dev, Stage
and Prod in one workspace is a data boundary decision: check that it is allowed for your Prod data before you
turn it on.

## Private monitoring (AMPLS)

With `enableAMPLS: "true"`, ESAF adds the hub workspace that it creates in external-hub mode to the Azure
Monitor Private Link Scope, next to the workspaces it already includes, so ingestion and queries stay private.
With `enableAIFactoryHub` the target is the Dev common workspace, which is already in the scope. A workspace given through `hubLogAnalyticsWorkspaceId`
must be added to your own AMPLS by its owner. With AMPLS, the Azure Monitor Agent on a VM also needs a data
collection endpoint in the scope; ESAF doesn't create one.

## Cost

- Ingestion is billed per GB. `gold` sends the most; `silver` and `bronze` send less.
- Retention past the free period is billed per GB per month, so 365 days costs more than 30.
- A hub workspace in another region than the Factory adds data transfer between regions.
- Container Insights and VM data collection add the most volume. Both have their own switch.

## Settings

| Azure DevOps (`variables.yaml`) | GitHub Actions (`.env`) | `variables.json` | Default |
|---|---|---|---|
| `logAnalyticsRetentionDays` | `LOG_ANALYTICS_RETENTION_DAYS` | `logAnalyticsRetentionDays` | `30` |
| `enableHubLoggingWorkspace` | `ENABLE_HUB_LOGGING_WORKSPACE` | `enableHubLoggingWorkspace` | `false` |
| `hubLogAnalyticsWorkspaceId` | `HUB_LOG_ANALYTICS_WORKSPACE_ID` | `hubLogAnalyticsWorkspaceId` | empty |
| `updateDiagnosticSettings` | `UPDATE_DIAGNOSTIC_SETTINGS` | `updateDiagnosticSettings` | `false` |
| `diagnosticSettingLevel` | `DIAGNOSTIC_SETTING_LEVEL` | `diagnosticSettingLevel` | `gold` |
| `enableVmMonitoring` | `ENABLE_VM_MONITORING` | `enableVmMonitoring` | `true` |
| `enableAksContainerInsights` | `ENABLE_AKS_CONTAINER_INSIGHTS` | `enableAksContainerInsights` | `false` |
| `skipDiagACR` | `SKIP_DIAG_ACR` | `skipDiagACR` | `false` |
| `skipDiagAOAI`, `skipDiagDocIntelligence` | `SKIP_DIAG_AOAI`, `SKIP_DIAG_DOC_INTELLIGENCE` | same as Azure DevOps | `false` (was `true`) |
| `skipDiagAISearch`, `skipDiagAIServices` | `SKIP_DIAG_AI_SEARCH`, `SKIP_DIAG_AI_SERVICES` | same as Azure DevOps | `false` (was `true`) |
| `skipDiagAPIM` | `SKIP_DIAG_APIM` | `skipDiagAPIM` | `false` |
| `kongGatewayLogAnalyticsEnabled`, `kongGatewayLogAnalyticsWorkspaceId` | `KONG_GATEWAY_LOG_ANALYTICS_ENABLED`, `KONG_GATEWAY_LOG_ANALYTICS_WORKSPACE_ID` | same as Azure DevOps | `false`, empty |
| `kongGatewayLogAnalyticsWorkspaceKey` (secret variable) | `KONG_GATEWAY_LOG_ANALYTICS_WORKSPACE_KEY` (environment secret) | never | empty |

The hub mode itself comes from `centralDnsZoneByPolicyInHub`, `enableAIFactoryHub`,
`privDnsSubscription_param` and `privDnsResourceGroup_param`. Logging adds no hub setting of its own.

## Troubleshooting

| You see | Do this |
|---|---|
| *Data sink '…' is already used in diagnostic setting '…' for category '…'* | A policy or a person already sends that category to the same workspace. Set the service's `skipDiag*` flag to `"true"`. |
| *Log Analytics workspace '…' was not found* | The target workspace doesn't exist yet. Run the Dev common pipeline first (`enableAIFactoryHub`), or check `hubLogAnalyticsWorkspaceId` and the hub subscription and resource group (external hub). |
| *AuthorizationFailed* on the workspace | The deployment identity needs access to the hub workspace's subscription too, for example Log Analytics Contributor on the hub resource group. |
| `61-foundation-logging-preflight` fails | The message names the workspace and the mode. Run the common pipeline of that environment (external hub) or of Dev (`enableAIFactoryHub`), or fix `hubLogAnalyticsWorkspaceId`. With hub logging off, the step does nothing. |
| Logs arrive late | Data can take up to 90 minutes to arrive after a setting is created, and a table appears with its first record. |

## Related

- [Hub configuration intent](../../../../../documentation/gh-io/docs/parameters/advanced.md#hub-configuration-intent)
- [Architecture diagrams, one tab per hub mode](https://jostrm.github.io/azure-enterprise-scale-ml/architectures/)
- [Parameters, advanced mode](../../../../../documentation/gh-io/docs/parameters/advanced.md)
- [How this was built: implementation plan](IMPLEMENTATION_PLAN.md) (written for the main branch)
- [Diagnostic settings in Azure Monitor](https://learn.microsoft.com/azure/azure-monitor/data-collection/diagnostic-settings)
- [Create diagnostic settings at scale with built-in policies](https://learn.microsoft.com/azure/azure-monitor/data-collection/diagnostic-settings-policy-built-in)
