# Implementation plan: logging coverage, retention and the hub logging workspace

Branch: `feature/logging-hub-workspace-retention`, from `main` at `ca61b12`.
Target behavior: [readme.md](readme.md). Prompt for the implementing agent: [IMPLEMENTATION_PROMPT.md](IMPLEMENTATION_PROMPT.md).

## Implementation status (14 December 2026)

Implemented on branch `claude/wizardly-carson-f2ha2z` (from `main` at `ca61b12`), one commit per phase; the
[readme](readme.md) describes the result. Not yet verified in Azure: Phase 6 steps 2-4 (what-if per hub mode,
the Spider deployment, the no-change rerun) are open. Where the source differs from this plan:

| Plan | As built | Why |
|---|---|---|
| D1: every consumer uses the ID from `CmnAIfactoryNaming.bicep` | The naming module outputs `logAnalyticsWorkspaceId` and `logAnalyticsTarget`, and `01-foundation.bicep` outputs the target. The step `61-foundation-logging-preflight` hands the ID to phases 02-11 as the parameter `logAnalyticsWorkspaceId`; empty keeps each phase's own lookup of the common workspace. `13-rgLevel.bicep` calls the resolver through `modules/monitoring/logAnalyticsTarget.bicep`. | Importing the function compiles a template to languageVersion 2.0, and `13-rgLevel.bicep` must stay classic ARM (`test_classic_templates_stay_classic_arm`). A workspace name taken from a module output can't give `customerId` or keys to the Container Apps environment (BCP307); a parameter can. |
| Phase 3 test: no phase references `commonResourceGroup` for the workspace | Each phase still names the common workspace as the fallback for an empty `logAnalyticsWorkspaceId` | Backward compatibility: with hub logging off nothing changes. |
| Phase 3: workbooks and health model follow the target | The project dashboard follows it; the agent monitoring workbook keeps `agentMonitoringWorkspaceResourceId` (`test_agent_monitoring_workbook.py`); the health model is unchanged | Existing contracts |
| Evidence: PostgreSQL always `silver` | It already followed `diagnosticSettingLevel`: `deploy-capacity-resource.py` maps environment variables to template parameters by name, and both providers expose the level. Now covered by a test. | Source check |
| Phase 4: APIM diagnostics in `apim-service.bicep` | `apim-diagnostics.bicep` from the configuration phase (`main.bicep`), only when the gateway JSON has `logAnalyticsWorkspaceId`; the runner allows exactly the setting `aifactory-apim-diagnostics`. `skipDiagAPIM` reaches the runner as `SKIP_DIAG_APIM`. | The service phases don't run again for an existing or already configured APIM, and the runner only changes what its reviewed configuration names. |
| Phase 4: the VM and AKS data collection rules read the workspace region | The region is passed in as a parameter (`workspaceLocation`), and the AKS rule is its own module (`modules/monitoring/aksContainerInsights.bicep`) | ARM must know a resource's `location` at the start of the deployment (BCP120). |
| Goal 4 / prompt: no what-if change when no setting changes | Holds for everything behind a new switch. The new defaults (D8, `skipDiagACR: false`, `enableVmMonitoring: true`) add settings and the VM agent to existing resources on the next run, as the decisions intend. | Decided in D8 and Phase 4 |
| `updateDiagnosticSettings` covers every diagnostic module | It covers the standalone diagnostic modules of phases 02-11. Settings inside a resource's create module (AI Search, PostgreSQL, Container Apps, AKS, new Azure OpenAI, Logic Apps Consumption) are written only on create. | Those modules are skipped for an existing resource |

## Goal

1. Every service in the customer list sends resource logs to Log Analytics by default.
2. Retention is a setting, `logAnalyticsRetentionDays`, default 30, documented up to 365.
3. A new setting, `enableHubLoggingWorkspace`, sends all logs to one workspace in the hub:
   - `false`: the common workspace of each environment, as today.
   - `true` and external hub: one workspace in the external hub subscription.
   - `true` and own hub: the one workspace in ESAF's own hub, which is the Dev common workspace.
4. Nothing breaks for an existing Factory that changes no setting.

## Evidence (source at `ca61b12`)

The dual graph snapshot (`meta/graphify`) was absent in the clone, so this plan rests on direct source and
git-history inspection. Re-run `graph_status` / `dual_graph_context` before editing, as `AGENTS.md` asks.

| Finding | Where |
|---|---|
| Retention is fixed at 30 days: `logAnalyticsWkspRentationDays` (7–730, default 30) is never passed | `modules/logAnalyticsWorkspace.bicep`, `esml-common/main/13-rgLevel.bicep` (`logAnalyticsWorkspaceOpInsight`) |
| Each phase resolves the workspace by itself: `existing` workspace `laWorkspaceName` in `resourceGroup(subscriptionIdDevTestProd, commonResourceGroup)` | `esml-genai-1/02`–`11`, `modules/services/*Deployment.bicep`, `csOpenAI.bicep`, `containerappsEnv.bicep`, `applicationInsightsRGmode.bicep`, `projectDash01.bicep`, `monitoring/agentMonitoringWorkbook.bicep`, `machineLearningAIHub.bicep`, `esml-project/22-main.bicep` |
| Workspace name: `la-${cmnName}-${locationSuffix}-${env}-${uniqueInAIFenv}${commonResourceSuffix}`, `uniqueInAIFenv = substring(uniqueString(commonRG.id), 0, 5)` | `modules/common/CmnAIfactoryNaming.bicep` |
| Hub mode in pipelines: external = `centralDnsZoneByPolicyInHub`, hub = `privDnsSubscription_param` / `privDnsResourceGroup_param` (may contain `<network_env>`); own hub = `enableAIFactoryHub`, or `access_hub_mode == 'integrated' && setup_hub_access` | `variables.yaml`, `bootstrap/lib/aifactory_scaleset_config.py`, `13-rgLevel.bicep`, `01-foundation.bicep` |
| The own hub lives in the **Dev** common resource group (`<prefix>esml-common-<loc>-dev-<suffix>`), Dev subscription | `bootstrap/lib/create-new-aifactory-scaleset.sh` (integrated branch) |
| Diagnostic modules run only on create (`!exists`) | all `esml-genai-1` phases |
| Gaps: shared ACR, APIM, VMs, Logic Apps Consumption, AKS load balancer have no setting; Document Intelligence and existing Azure OpenAI are opt-in; PostgreSQL always `silver` (64b capacity step does not pass `diagnosticSettingLevel`, `04b` defaults to `silver`); AKS has no Container Insights | `13-rgLevel.bicep`, `apim-service.bicep`, `vmSecurityExtensions.bicep`, `11-integration.bicep`, `aksCluster.bicep`, `04b-postgresql.bicep`, `job-2-genai-services.yaml`, `infra-project-phase.yml` |
| Three variable templates must stay in sync, with tests | `variables.yaml`, `variables.json`, `github-actions/.env.template` + `03a-GH-create-or-update-github-variables.sh`; `unit-tests/test-bicep/unit/test_template_flag_sync.py`, `fixtures/template-source-keysets.json`, `test_defender_service_defaults.py`, `test_diagnostics_telemetry.py`, `test_genai_parameter_parity.py` |

### Why the skip flags exist

| Commit | Change |
|---|---|
| `75c981c9` 2026-06-03 | `skipDiag*` added (default `false`) because tenants with a `DeployIfNotExists` policy already had a setting named `default` to the same workspace, and ARM returned *Data sink '…' is already used in diagnostic setting 'default' for category 'Audit'*. |
| `7d6dc659` 2026-06-03 | Pipeline variables set all to `true`. |
| `c0a4b853` 2026-06-22 | Variables removed, Bicep default `true` ("avoids 409 Data sinks can't be reused"). |
| `89af343d` 2026-10-01 | AI Search moved to `aiSearchDeployment.bicep`, default `true`. |
| `48283383` 2026-10-09 | Back in all three templates, all `true`. |
| `1c7941ad` 2026-10-23 | Defender defaults: AI Search and AI Services `false`. |

`csOpenAI.bicep` creates the setting for a new Azure OpenAI account; `openaiDiagnostics` in `03` runs only for an
existing one, to avoid a second conflicting setting. **Consequence for this feature:** a hub workspace makes
the conflict more likely, because the landing zone's policy and ESAF may now target the same workspace. Keep
every flag, and give every new diagnostic module its own flag.

## Decisions

| # | Decision | Alternative considered |
|---|---|---|
| D1 | Resolve the workspace in **one** exported Bicep function, `resolveLogAnalyticsTarget()`, in a new `modules/common/logging.bicep`, and output `logAnalyticsWorkspaceId` from `CmnAIfactoryNaming.bicep`. Every consumer uses that ID. | Resolve in each phase (today's pattern): eight copies to keep in sync. |
| D2 | Own hub → the Dev common workspace. Stage and Prod compute its name from `dev_sub_id` and the Dev common resource group name (`uniqueString` of `/subscriptions/{dev}/resourceGroups/{devCommonRg}`). `hubLogAnalyticsWorkspaceId` overrides. | A new workspace in the own hub: a second workspace in Dev for no gain. |
| D3 | External hub → `hubLogAnalyticsWorkspaceId` if set; else ESAF creates or reuses `la-esaf-hub-<locationSuffix>` in `privDnsSubscription_param` / `privDnsResourceGroup_param` (after `<network_env>` replacement), in the common pipeline. A BYO workspace is never modified. | Always require a BYO ID: blocks the simple path. |
| D4 | Standalone + `enableHubLoggingWorkspace: true` → per-environment workspace and a pipeline warning. | Fail the run: stricter, but breaks wizard defaults. Revisit if users ask. |
| D5 | Keep deploying the per-environment common workspace in every mode. With hub logging on it receives nothing. | Skip it: breaks saved queries, dashboards, Key Vault secrets and reruns. |
| D6 | `updateDiagnosticSettings` (default `false`) lets one run rewrite ESAF's own settings on existing resources, by the same name. | Remove the `!exists` guards: changes resource-reuse semantics from `622570e9`. |
| D7 | Hub workspace: `enableLogAccessUsingOnlyResourcePermissions: true`, core team gets Log Analytics Reader. Project readers keep resource-context access. | Workspace-level reader per project: leaks other projects' logs. |
| D8 | Flip `skipDiagDocIntelligence` and `skipDiagAOAI` to `false`, the same trade-off `1c7941ad` made for AI Search and AI Services. Content Safety, Speech and Vision stay `true`. | Keep opt-in: the customer list names both services. |
| D9 | Load balancer: document the built-in policy initiative; no Bicep. The AKS load balancer is in the AKS node resource group. | A post-AKS CLI step: fragile, needs node-RG rights. |

## Phases

Work test-first per `AGENTS.md`. Commit after each phase. Each phase must leave `main`-equivalent behavior when
no new setting is changed.

### Phase 1: Retention

1. Add `param logAnalyticsRetentionDays int = 30` to `13-rgLevel.bicep`, pass it to
   `logAnalyticsWorkspace.bicep` (`logAnalyticsWkspRentationDays`). Keep the module's `@minValue(7)` / `@maxValue(730)`.
2. Add the variable to the three templates with the comment
   `# Default 30. Up to 365 for one year (Azure allows 7-730). Days past the free period are billed per GB.`
3. Pass it from `job-1-aif-cmn.yaml` and `infra-common.yml` (and Terraform `iac` path if it creates the workspace).
4. Tests: default 30 in all templates; pipelines pass it; module receives it.

### Phase 2: Workspace target resolution

1. New `modules/common/logging.bicep` with `@export() func resolveLogAnalyticsTarget(...)` returning
   `{ mode: 'environment' | 'externalHub' | 'ownHub', subscriptionId, resourceGroup, name, id, createdByEsaf, warning }`.
   Inputs: `enableHubLoggingWorkspace`, `hubLogAnalyticsWorkspaceId`, `centralDnsZoneByPolicyInHub`,
   `enableAIFactoryHub`, `access_hub_mode`, `setup_hub_access`, `privDnsSubscription`, `privDnsResourceGroup`,
   `devSubscriptionId`, `devCommonResourceGroupName`, current env workspace name and resource group,
   `locationSuffix`, `commonResourceSuffix`, `cmnName`.
2. Precedence: hub logging off → environment. Explicit `hubLogAnalyticsWorkspaceId` → it. External hub (it wins
   over own hub, as in `variables.yaml`) → hub workspace (D3). Own hub → Dev common workspace (D2). Else →
   environment + warning (D4).
3. `CmnAIfactoryNaming.bicep`: add the inputs, output `logAnalyticsWorkspaceId` and `logAnalyticsTarget`.
   Keep `laWorkspaceName` as is.
4. New `modules/monitoring/hubLogAnalyticsWorkspace.bicep`, deployed from `13-rgLevel.bicep` at the hub scope
   only when `mode == 'externalHub' && createdByEsaf`: PerGB2018, `retentionInDays`, resource-context access
   (D7), AMPLS-aware network flags like `logAnalyticsWorkspace.bicep`, tags `Purpose=AIFactoryLogging`.
5. Pipelines: pass `enableHubLoggingWorkspace`, `hubLogAnalyticsWorkspaceId` and `dev_sub_id` to every
   phase that builds the naming module (`job-1-aif-cmn.yaml`, `job-2-genai-services.yaml`,
   `infra-common.yml`, `infra-project-phase.yml`, the 64b capacity parameters file). Add a preflight step that
   fails with a clear message if the resolved workspace is missing (own hub: Dev common not deployed yet).
6. Tests: a resolution matrix over the three hub modes × on/off × BYO ID, and external-over-own precedence.

### Phase 3: Point every consumer at the target

1. Replace each `existing` workspace reference (list in Evidence) with one built from
   `logAnalyticsTarget` (subscription, resource group, name), or pass `logAnalyticsWorkspaceId` where the
   module only needs the ID. Includes: diagnostic modules, `aksCluster.bicep` (Defender + control plane),
   `containerappsEnv.bicep` (customerId/sharedKey via the target), `applicationInsightsRGmode.bicep`,
   AMPLS `existingLogAnalyticsWorkspaceIds`, saved queries, dashboards, workbooks, health model.
2. Add `updateDiagnosticSettings` (D6): each diagnostic module condition becomes
   `(!resourceExists || updateDiagnosticSettings) && <existing condition>`. Keep setting names unchanged.
3. RBAC: core team Log Analytics Reader on the hub workspace (D7); the deployment identity needs rights on the
   hub resource group. Document it; do not widen any role on project scopes.
4. Tests: no phase references `commonResourceGroup` for the workspace any more; every diagnostic module
   honors `updateDiagnosticSettings`.

### Phase 4: Close the coverage gaps

| Service | Change | Flag |
|---|---|---|
| Shared ACR | `containerRegistryDiagnostics` for `acrCommon` in `13-rgLevel.bicep` | `skipDiagACR` (`false`) |
| API Management | Diagnostic setting on the APIM service, `allLogs` + `AllMetrics`, `logAnalyticsDestinationType: 'Dedicated'`, in `apim-service.bicep` / AI gateway pipeline | `skipDiagAPIM` (`false`) |
| Document Intelligence | Default `skipDiagDocIntelligence` → `false` (D8) | existing |
| Azure OpenAI (existing account) | Default `skipDiagAOAI` → `false` (D8) | existing |
| PostgreSQL | Pass `diagnosticSettingLevel` to `04b` from both pipelines (parameters file) | |
| Logic Apps Consumption | `diagnosticSettings` on the AVM `logic/workflow` module | |
| VMs (admin, project) | New `modules/monitoring/vmMonitoring.bicep`: Azure Monitor Agent extension, a DCR (perf counters; Windows: System/Application events; Linux: Syslog) and its association | `enableVmMonitoring` (`true`) |
| AKS | Optional Container Insights (`azureMonitorProfile` / monitoring addon with a DCR, ContainerLogV2) | `enableAksContainerInsights` (`false`) |
| Load balancer | Documentation only (D9) | |

Tests: each new module is wired in both providers (ADO and GitHub), honors its flag, and targets
`logAnalyticsWorkspaceId`. Update `test_defender_service_defaults.py` for the flipped defaults.

### Phase 5: Settings, docs and evidence

1. Add every new variable to `variables.yaml`, `variables.json`, `.env.template`, `03a-…sh`, the keyset fixture
   and `test_template_flag_sync.py` (`DEFAULTS`, `ENV_NAMES`).
2. Regenerate `documentation/gh-io/docs/parameters/variables.md` and `advanced.md` with
   `documentation/gh-io/tools/generate_parameters.py`.
3. Update `documentation/architecture/infrastructure/IaC-and-Private-Networking.md` (Defender section) with the
   new defaults and the hub logging mode. Do not rewrite accepted ADRs.
4. Keep `modules/diagnostics/readme.md` true to the code; remove the "Status" note when done.
5. Regenerate the dual graph snapshot (`environment_setup/graphify/generate.py`) if indexed inputs changed.
6. Add a release note entry for the next release file.

### Phase 6: Verify

1. `az bicep build` every changed `.bicep`; `pytest environment_setup/unit-tests/test-bicep -q`.
2. `what-if` for common and one project with each combination: hub logging off; external hub; own hub; standalone.
3. Deploy in the Spider demo Factory with `enableHubLoggingWorkspace: "true"` and `updateDiagnosticSettings: "true"`,
   then check: `az monitor diagnostic-settings list --resource <id>` points to the target for every service in the
   table; `AzureDiagnostics` / resource-specific tables receive rows within 90 minutes; retention reads 30 (then 365).
4. Rerun with no changes: no diagnostic setting changes in what-if.

## Risks

| Risk | Mitigation |
|---|---|
| 409 "Data sink already used" with a landing zone policy on the hub workspace | Per-service skip flags; readme troubleshooting |
| Stage/Prod deploy before Dev common in own-hub mode | Preflight check with a clear message |
| Dev, Stage and Prod logs in one workspace | Resource-context access; readme calls out the data boundary |
| Cross-region ingestion cost with an external hub in another region | Documented in readme |
| `<network_env>` in `privDnsResourceGroup_param` gives one hub workspace per network env | Resolve exactly like `01-foundation.bicep`; document |
| Container Apps environment uses the workspace shared key across subscriptions | Same `listKeys` on the target; identity needs the right; test in Spider |

## Out of scope

Sentinel, data collection transformations, table-level retention plans (Basic/Auxiliary), moving existing data
between workspaces, deleting per-environment workspaces.
