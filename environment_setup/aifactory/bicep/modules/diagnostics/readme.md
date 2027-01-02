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
[Hub and network modes](../../../../../documentation/v2/concepts/hub-and-network-modes.md) and the
[architecture diagrams](https://jostrm.github.io/azure-enterprise-scale-ml/architectures/).

| External hub | Standalone, own hub | Standalone, no hub |
|---|---|---|
| <a href="../../../../../documentation/gh-io/docs/assets/architecture/esaf-architecture-external-hub.svg"><img src="../../../../../documentation/gh-io/docs/assets/architecture/esaf-architecture-external-hub.png" width="300" alt="Diagram that shows the AI Factory connected to an external hub."></a> | <a href="../../../../../documentation/gh-io/docs/assets/architecture/esaf-architecture-own-hub.svg"><img src="../../../../../documentation/gh-io/docs/assets/architecture/esaf-architecture-own-hub.png" width="300" alt="Diagram that shows the AI Factory with its own hub in the Dev network."></a> | <a href="../../../../../documentation/gh-io/docs/assets/architecture/esaf-architecture-standalone.svg"><img src="../../../../../documentation/gh-io/docs/assets/architecture/esaf-architecture-standalone.png" width="300" alt="Diagram that shows a standalone AI Factory without a hub."></a> |
| The Factory connects to a hub that you already own, in its own subscription and resource group. Several Factories can share it. | The Factory creates its own hub in the **Dev** common resource group: VPN gateway, DNS Private Resolver and Bastion. | The Factory keeps its network and private DNS zones in its common resource group, one per environment. |
| `centralDnsZoneByPolicyInHub: "true"`, with `privDnsSubscription_param` and `privDnsResourceGroup_param` | `enableAIFactoryHub: "true"` (the wizard sets `access_hub_mode: integrated` and `setup_hub_access: true`) | Both `centralDnsZoneByPolicyInHub` and `enableAIFactoryHub` are `"false"` |

The same three modes as animations:

| External hub | Own hub | Standalone |
|---|---|---|
| <a href="../../../../../documentation/gh-io/docs/assets/animations/factory-topology-external-hub.svg"><img src="../../../../../documentation/gh-io/docs/assets/animations/factory-topology-external-hub.png" width="260" alt="Animation still: an AI Factory connected to a separately owned external hub."></a> | <a href="../../../../../documentation/gh-io/docs/assets/animations/factory-topology-own-hub.svg"><img src="../../../../../documentation/gh-io/docs/assets/animations/factory-topology-own-hub.png" width="260" alt="Animation still: a standalone AI Factory with its own hub and project networks."></a> | <a href="../../../../../documentation/gh-io/docs/assets/animations/factory-topology-standalone.svg"><img src="../../../../../documentation/gh-io/docs/assets/animations/factory-topology-standalone.png" width="260" alt="Animation still: a standalone AI Factory without a hub connection."></a> |

Select an image to open the full-size diagram or the animation.

## Where the logs go

`enableHubLoggingWorkspace` chooses between a workspace per environment and one workspace in the hub.

| Hub mode | `enableHubLoggingWorkspace: "false"` (default) | `enableHubLoggingWorkspace: "true"` |
|---|---|---|
| External hub | The common workspace of each environment: `la-<cmn>-<loc>-<env>-<unique>` in the common resource group of Dev, Stage and Prod. | **One workspace in the external hub**: `hubLogAnalyticsWorkspaceId` if set, otherwise ESAF creates or reuses `la-esaf-hub-<loc>` in `privDnsSubscription_param` / `privDnsResourceGroup_param`. Dev, Stage and Prod all send there. |
| Own hub | The common workspace of each environment, as today. | **One workspace in ESAF's own hub**: the Dev common workspace, in the Dev common resource group where the own hub lives. Stage and Prod send there too. |
| Standalone, no hub | The common workspace of each environment, as today. | No hub exists, so ESAF keeps the common workspace of each environment and the pipeline prints a warning. |

```mermaid
flowchart TD
  A{enableHubLoggingWorkspace} -- false --> C(Common workspace of each environment):::pink
  A -- true --> B{Hub mode}
  B -- external hub --> E(One workspace in the external hub subscription):::blue
  B -- own hub --> O(The Dev common workspace, where the own hub lives):::purple
  B -- standalone --> W(Common workspace of each environment, plus a warning):::pink
  classDef blue fill:#191919,stroke:#5AA9FF,stroke-width:2px,color:#ECF6FF
  classDef purple fill:#191919,stroke:#B07CFF,stroke-width:2px,color:#ECF6FF
  classDef pink fill:#191919,stroke:#FF6FD8,stroke-width:2px,color:#ECF6FF
```

Everything that writes to Log Analytics follows the same choice: diagnostic settings, workspace-based
Application Insights, the Container Apps environment, the AKS control-plane logs, Defender profile and Container
Insights, the VM data collection rules and the project dashboard. Two things keep their own setting: the agent
monitoring workbook reads the workspace in `agentMonitoringWorkspaceResourceId`, and a workspace you bring
keeps its own saved queries and AMPLS membership.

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
  In own-hub mode, run the Dev common pipeline before Stage and Prod. In external-hub mode, ESAF creates the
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
| Azure Kubernetes Service | `modules/aksCluster.bicep`, `modules/diagnostics/aksDiagnostics.bicep`, `modules/monitoring/aksContainerInsights.bicep` | Control-plane logs (kube-audit-admin, controller-manager, scheduler, autoscaler, guard) and the Defender profile. **New:** an existing cluster gets the control-plane setting with `updateDiagnosticSettings`, without being deployed again. **New:** Container Insights on a new cluster when switched on: the monitoring add-on with managed identity authentication and a data collection rule for ContainerLogV2, Kube events and inventory. | `enableAksContainerInsights`, default `false` |
| Virtual machines (admin and project VM) | `modules/monitoring/vmMonitoring.bicep` | **New:** Azure Monitor Agent with a data collection rule: performance counters plus System and Application events (Warning and above). The module also supports Linux (Syslog); ESAF's VMs are Windows. Also applied to a VM that already exists. | `enableVmMonitoring`, default `true` |
| App Service | `webAppsDiagnostics.bicep` | On | |
| Azure Functions | `functionAppsDiagnostics.bicep` | On | |
| Azure Container Apps | `containerAppsDiagnostics.bicep`, `containerappsEnv.bicep` | Environment app logs, AllMetrics per app | |
| Azure Container Instances | Kong gateway (`environment_setup/aigateway/kong`) | Opt-in: Kong's stdout to an existing workspace, metadata only (one JSON line per request from the `aifactory-finops` plugin; Kong's access and error logs are off), table `ContainerInstanceLog_CL`. ACI authenticates with the workspace's customer ID and shared key, so the workspace must accept shared-key ingestion; keep the key a secret variable (`kongGatewayLogAnalyticsWorkspaceKey`, GitHub secret `KONG_GATEWAY_LOG_ANALYTICS_WORKSPACE_KEY`). | `kongGatewayLogAnalyticsEnabled`, default `false`; `kongGatewayLogAnalyticsWorkspaceId` |
| Azure Container Registry | `containerRegistryDiagnostics.bicep` | Project registry. **New:** the shared registry `acrcommon…`, set on every common pipeline run. | `skipDiagACR`, default `false` |
| Azure Load Balancer | `modules/diagnostics/loadBalancerDiagnostics.bicep` | **New:** health events (`LoadBalancerHealthEvent`) and `AllMetrics` of the `kubernetes` Standard Load Balancer that AKS creates in its node resource group, for outbound type `loadBalancer` (the default). A new cluster gets it on creation; an existing one with `updateDiagnosticSettings`. With `userDefinedRouting` AKS creates no such load balancer. | `enableLoadBalancerDiagnostics` (Bicep only), default `true` |
| Storage accounts | `storageAccountDiagnostics.bicep` | On: account plus blob, file, queue and table | |
| Key Vault | `keyVaultDiagnostics.bicep` | On: project, common and admin vaults | |
| Azure Database for PostgreSQL | `postgresqlDiagnostics.bicep` | On, at `diagnosticSettingLevel` (both pipelines hand the level to `04b-postgresql.bicep`) | |
| Azure Cosmos DB | `cosmosDbDiagnostics.bicep` | On | |
| Microsoft Foundry | `cognitiveServicesDiagnostics.bicep` | On | |
| Azure OpenAI | `csOpenAI.bicep`, `cognitiveServicesDiagnostics.bicep` | New accounts: on. **New:** an account that already existed is on by default too. | `skipDiagAOAI`, default `false` (was `true`) |
| Logic Apps Standard | `functionAppsDiagnostics.bicep` | On | |
| Logic Apps Consumption | AVM `logic/workflow` in `11-integration.bicep` | **New:** `allLogs` and `AllMetrics` for a new workflow | |
| Azure AI Search | `aiSearchDiagnostics.bicep` | On | `skipDiagAISearch`, default `false` |
| API Management (AI gateway) | `esml-common/ai-gateway/apim/apim-diagnostics.bicep` | Token metrics to Application Insights. **New:** `allLogs` and `AllMetrics` in resource-specific tables, in both APIM paths (see below). | `skipDiagAPIM`, default `false` |
| Document Intelligence | `cognitiveServicesDiagnostics.bicep` | **New:** on by default | `skipDiagDocIntelligence`, default `false` (was `true`) |
| AI Services, Content Safety, Speech, Vision | `cognitiveServicesDiagnostics.bicep` | AI Services on; the others opt-in | `skipDiagAIServices` (`false`), `skipDiagContentSafety`, `skipDiagSpeech`, `skipDiagVision` (`true`) |

**API Management.** The AI gateway APIM is deployed by the reviewed runner (`scripts/apim-gateway-deployment.py`),
which only changes what its JSON configuration names. Add the workspace ID that `61-foundation-logging-preflight`
prints to the gateway configuration as `logAnalyticsWorkspaceId`. The configuration phase then creates exactly
one more resource, the diagnostic setting `aifactory-apim-diagnostics`, and the what-if review shows it.
`skipDiagAPIM: "true"` leaves it out. The classic APIM step (`apimGatewayManagedProvisioning: "false"`) sets the
same diagnostic setting by itself: `scripts/common-logging-target.sh` reads the workspace that the common
pipeline resolved (the `logAnalyticsTarget` output of the `13-rgLevel` deployment of that environment). If the
common pipeline hasn't run for that environment yet, the step warns and deploys APIM without the setting. See the
[APIM readme](../../esml-common/ai-gateway/apim/README.md).

To cover anything Bicep doesn't create, such as resources teams add by hand, assign
the built-in Azure Policy initiative **Enable allLogs category group resource logging for supported resources to
Log Analytics** with the same workspace. Read the next section first.

## Why the skip flags exist

The `skipDiag*` flags avoid a conflict with Azure Policy, as the git history shows:

| Date | Commit | What changed |
|---|---|---|
| 2026-06-03 | `75c981c9` | Seven flags added to `03-cognitive-services.bicep`. In tenants where a policy (`DeployIfNotExists`, "Deploy diagnostic settings for Cognitive Services to Log Analytics workspace") already created a setting called `default`, ARM rejected the second one: *Data sink '&lt;workspaceId&gt;' is already used in diagnostic setting 'default' for category 'Audit'.* |
| 2026-06-03 | `7d6dc659` | All seven set to `true` in the pipeline variables. |
| 2026-06-22 | `c0a4b853` | Removed from the variables. Bicep defaults to `true`, to avoid the 409 "Data sinks can't be reused". |
| 2026-10-01 | `89af343d` | AI Search moved to `aiSearchDeployment.bicep`, still default `true`. |
| 2026-10-09 | `48283383` | Back in all three variable templates, all `true`: diagnostics stayed opt-in per service. |
| 2026-10-23 | `1c7941ad` | Defender for Cloud defaults: AI Search and AI Services set to `false`, so they log by default. |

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

`updateDiagnosticSettings` reaches every standalone diagnostic module of phases 02 to 11. It doesn't reach the
settings that are built into a resource's own module and so are only written when the resource is created: AI
Search, PostgreSQL, Container Apps, Container Insights on AKS, a new Azure OpenAI account and Logic Apps
Consumption. AKS control-plane and load balancer settings are reached through `aksDiagnostics.bicep`. For those, use
the Azure Policy initiative above, or recreate the resource.

### Apply the settings to an existing factory, without a full deployment

`infra-project-logging` is a pipeline of its own, like the dashboard pipeline: it changes only logging, on resources
that already exist, and takes minutes instead of a full deployment. It exists for GitHub Actions
(`infra-project-logging.yml`) and Azure DevOps (`infra-project-logging.yaml`). Both run
[`scripts/apply-logging-only.py`](../../scripts/apply-logging-only.py).

1. Copy the pipeline from `copy_to_local_settings` to your repository, next to `infra-project-dashboards`.
2. Run it with mode **plan** (the default). It writes nothing and lists every change.
3. Run it again with mode **apply**. It makes those changes, then plans again: anything left over fails the run.

| Input | Values |
|---|---|
| Scope | `project` (default), `common`, or `factory`: the common resource group and every project of this environment |
| Retention | `from-config` reads `variables.json`, or 7 to 730 days |
| Hub logging | `from-config`, `true`, `false`, or the full resource ID of an existing workspace |
| Allow a shorter retention | `false` by default, because Azure deletes the older logs |

A value given here wins for this run. Save it in `variables.json` too, because the next full deployment uses the file.

| In the plan | Meaning |
|---|---|
| `create-hub`, `retention` | The hub workspace is created, or the days change |
| `move` | A diagnostic setting or VM data collection rule that sends to a workspace of this factory goes to the new workspace. It is found by its destination, so factories from older releases with other setting names work too. |
| `create` | The resource has no ESAF setting yet, and gets the one from this folder. The `skipDiag*` switches apply. |
| `manual` | Not changed, with the reason: Application Insights, a Container Apps environment's app logs, a VM rule in another region, or a second setting that Azure would refuse |

It never deletes a setting and never touches one that Azure Policy sends elsewhere. Logs that are already stored stay in
the old workspace until its retention ends. The identity needs Reader, Monitoring Contributor and Log Analytics
Contributor on the groups in scope and on the workspace. For an external hub in another subscription it needs
Contributor on the hub resource group, as the common pipeline does.

### What a normal run applies

Some settings are applied on every run, so the first run after an upgrade adds them to existing resources
without any flag:

- the shared container registry (`skipDiagACR`),
- Document Intelligence and an existing Azure OpenAI account (`skipDiagDocIntelligence`, `skipDiagAOAI`),
- the Azure Monitor Agent and data collection rule on the admin and project VMs (`enableVmMonitoring`),
- the common and admin Key Vaults, which already did so.

Set the switch first if you don't want that, for example when a policy already owns the setting.

## Who can read the logs

The hub workspace uses **resource-context access** (`enableLogAccessUsingOnlyResourcePermissions: true`): the
ESAF hub workspace in external-hub mode, and the Dev common workspace in own-hub mode. A project team that can
read its own resources can query their logs, but not those of other projects or environments. The core team
(`technicalAdminsObjectID`) gets Log Analytics Reader on the whole workspace. Project members keep Log
Analytics Reader on the common workspace of their environment, which no longer receives new logs. A Dev, Stage
and Prod in one workspace is a data boundary decision: check that it is allowed for your Prod data before you
turn it on.

## Private monitoring (AMPLS)

With `enableAMPLS: "true"`, ESAF adds the hub workspace that it creates in external-hub mode to the Azure
Monitor Private Link Scope, next to the workspaces it already includes, so ingestion and queries stay private.
In own-hub mode the target is the Dev common workspace. A workspace given through `hubLogAnalyticsWorkspaceId`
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
| `skipDiagACR`, `skipDiagAPIM` | `SKIP_DIAG_ACR`, `SKIP_DIAG_APIM` | same as Azure DevOps | `false` |
| `skipDiagAOAI`, `skipDiagDocIntelligence` | `SKIP_DIAG_AOAI`, `SKIP_DIAG_DOC_INTELLIGENCE` | same as Azure DevOps | `false` (was `true`) |

The hub mode itself comes from `centralDnsZoneByPolicyInHub`, `enableAIFactoryHub`,
`privDnsSubscription_param` and `privDnsResourceGroup_param`. Logging adds no hub setting of its own.

## Troubleshooting

| You see | Do this |
|---|---|
| *Data sink '…' is already used in diagnostic setting '…' for category '…'* | A policy or a person already sends that category to the same workspace. Set the service's `skipDiag*` flag to `"true"`. |
| *Log Analytics workspace '…' was not found* | The target workspace doesn't exist yet. Run the Dev common pipeline first (own hub), or check `hubLogAnalyticsWorkspaceId` and the hub subscription and resource group (external hub). |
| *AuthorizationFailed* on the workspace | The deployment identity needs access to the hub workspace's subscription too, for example Log Analytics Contributor on the hub resource group. |
| `61-foundation-logging-preflight` fails | The message names the workspace and the mode. Run the common pipeline of that environment (external hub) or of Dev (own hub), or fix `hubLogAnalyticsWorkspaceId`. With hub logging off, the step does nothing. |
| *ARM preview attempts to modify a resource outside this phase's declared scope* in the APIM runner | The gateway configuration's what-if contains another diagnostic setting than `aifactory-apim-diagnostics`. Remove it from the template or the configuration and plan again. |
| Logs arrive late | Data can take up to 90 minutes to arrive after a setting is created, and a table appears with its first record. |

## Related

- [Hub and network modes](../../../../../documentation/v2/concepts/hub-and-network-modes.md)
- [Architecture diagrams, one tab per hub mode](https://jostrm.github.io/azure-enterprise-scale-ml/architectures/)
- [IaC and private networking](../../../../../documentation/architecture/infrastructure/IaC-and-Private-Networking.md)
- [How this was built: implementation plan](IMPLEMENTATION_PLAN.md)
- [Diagnostic settings in Azure Monitor](https://learn.microsoft.com/azure/azure-monitor/data-collection/diagnostic-settings)
- [Create diagnostic settings at scale with built-in policies](https://learn.microsoft.com/azure/azure-monitor/data-collection/diagnostic-settings-policy-built-in)
