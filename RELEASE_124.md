# 🎉 Version 1.24 - Release Notes
**Release Tag:** [release_124](https://github.com/jostrm/azure-enterprise-scale-ml/releases/tag/release_124)  
**Release Date:** January 2026

## Docs: Microsoft Defender quarantines the Config Wizard

Backported from main. The Config Wizard readme
(`environment_setup/install_config_wizard/readme.md`, "Security warning on first run")
now says what to do when Defender flags the unsigned `aifactory-config.exe`, for example as
`Trojan:Win32/Bearfoos.B!ml`: exclude only that file with `Add-MpPreference -ExclusionPath`
in an elevated PowerShell, check it with `Get-MpPreference`, restore the file from
Protection history, and ask IT when the organization manages Defender.

## Logging: retention, hub logging workspace and more diagnostic coverage

Backported from main. The full guide is
`environment_setup/aifactory/bicep/modules/diagnostics/readme.md`.

- **Retention** is a setting: `logAnalyticsRetentionDays`, default 30 days (7–730).
  The next common run applies it to the existing common workspaces.
- **Hub logging workspace** (opt-in): `enableHubLoggingWorkspace: "true"` sends Dev,
  Stage and Prod to one workspace. With an external hub, ESAF creates
  `la-esaf-hub-<loc>` in the hub DNS subscription and resource group, or uses
  `hubLogAnalyticsWorkspaceId`, which it never changes. With `enableAIFactoryHub`,
  the workspace is the Dev common workspace. The new project step
  `61-foundation-logging-preflight` checks the workspace and hands its ID to the
  phases that follow.
- **`updateDiagnosticSettings: "true"`** for one run rewrites ESAF's diagnostic
  settings on existing resources, for example after the workspace changed.
- **More coverage:** the Azure Monitor Agent on the admin VM and on project VMs,
  existing ones included, without deploying the VM again (`enableVmMonitoring`,
  default `true`); the shared container registry
  (`skipDiagACR`, default `false`); Logic Apps Consumption and Standard; the
  common and admin Key Vaults; AKS control-plane logs and the health events and
  metrics of the AKS `kubernetes` load balancer (new clusters, existing ones with
  `updateDiagnosticSettings`); the AI gateway APIM (`skipDiagAPIM`, default
  `false`); opt-in Kong container logs on ACI (`kongGatewayLogAnalyticsEnabled`,
  workspace key as a pipeline secret), metadata only as on `main`: the
  `aifactory-finops` plugin replaces `file-log`, and Kong's own access and error
  logs are off, so `az container logs` no longer shows request lines; and Container Insights on a new AKS
  cluster (`enableAksContainerInsights`, default `false`).
- **Defaults changed, as on `main`:** `skipDiagAOAI`, `skipDiagDocIntelligence`,
  `skipDiagAISearch` and `skipDiagAIServices` are now `false`. With `skipDiagACR`,
  they are now pipeline settings.

The next run therefore adds diagnostic settings to the shared registry, the
common and admin Key Vaults, AI Search, Document Intelligence and an existing
Azure OpenAI account (AI Services: new accounts, or existing ones with
`updateDiagnosticSettings`), the next AI gateway run adds one to the APIM, and
the agent goes to the admin VM and an existing project VM.
If an Azure Policy already sends the same categories to the same workspace, set
the matching skip flag to `"true"` first (for the VM agent: `enableVmMonitoring:
"false"`). With hub logging off, every log stays in the common workspace of its
environment, as before.

## Cosmos DB reachable for Foundry agents in perimeter mode

With `enablePublicAccessWithPerimeter=true` the project Cosmos DB switched its
virtual network filter on but emptied its rules, and that mode creates no private
endpoint, so Cosmos refused every caller and the Foundry agents API failed with
`invalid_configuration`. The filter now always carries its rules, and the rules
include the project's two `aca` subnets, where the Foundry agent service runs.

Rerun the project pipeline (`04-databases`) to update an existing account.

## Use case 49: the champion is the model the receipts registered

`init-config` of the agent use case 49 takes the air-passengers champion model id
from `training-completion.json` in the champion receipts instead of a fixed version
2, so a later leading model no longer fails in `retrain`. No operator action.

## Common ACR discovery and credential access

The classic and GenAI project pipelines now grant registry-scoped Reader to the
configured project users/groups and project service principal/managed identity.
Existing Common RG AcrPush grants (which include pull) retain their assignment
names. The GenAI existing-AcrPush filter does not skip the new Reader grants.

Users/groups also receive a registry-scoped custom role containing only
`Microsoft.ContainerRegistry/registries/listCredentials/action`, addressing ACR
credential-list authorization failures without granting registry administration.
The deployment identity needs role-definition write as well as role-assignment
write permission. Managed identities do not receive shared-credential access.

`enablePushOnACR` is an opt-in ADO project pipeline access-repair switch, false
by default. Set it to true in the selected full `variables.json` section to run
the extra repair after resource setup, using the original service connection.
It skips deletion and requires both `useCommonACR` and `useCommonACR_override`.
False skips only the extra repair; it never revokes existing grants. The usual
project deployment still runs. This release retains its complete `stage_prod`
selection and legacy-only access model; no persona subsystem is introduced.
`useCommonACR=true` enables
the shared access path, even with `updateCommonACR=false`. The admin account is not
enabled by this fix; `acr_adminUserEnabled` remains false by default. Use Entra or
managed identity authentication when it is disabled. If enabled separately, the
credential role exposes registry-wide shared admin credentials.

Rerun the updated project pipeline (GenAI `101-rbac-common-rg`, or the classic
project deployment), allow RBAC propagation, and refresh credentials. Source
publication alone does not grant access to existing Azure resources.

## Use-case local workflows and permission boundaries

Source-backed `quickstart.ipynb` and `Start-Local.ps1` entries share the thin
`usecase_code/local_workflow` backend. Defaults only inspect offline; installation,
local writes, cloud execution and server startup require explicit switches.
Generation uses this release's actual templates, not absent SharePoint examples.
Managed Windows servers retain their virtual environment and use verified process
handles, including bypassing the virtualenv redirector so Stop owns the server PID.

ML runtimes can opt into separate project `output_storage`, workspace
`artifact_storage`, and an explicit project `managed_identity_resource_id` plus
matching `job_identity`. Submission verifies configured datastore bindings and
actual CPU/GPU identity attachments. Legacy defaults remain unchanged; v1.24 does
not acquire the newer personas subsystem or its deployment settings.

RAG Common sources require explicit private project staging. Split-table and
churn examples can verify prepublished project inputs read-only; shared
publication remains a separate approved administrator operation. Application and
MCP routine updates reuse approved identities and grants without provisioning
RBAC or identity attachments. Optional subscription permission auditing uses a
separate, restricted credential context, never the project deployment identity.
No live Azure access or permission grant is implied by installing this backport.

## Deleting a project removes its AI Foundry account

`delete-services-if-disabled.sh` (step 18 of the project pipeline, GitHub Actions and Azure
DevOps) deleted the Foundry V2 projects and then the Foundry account straight away. A
project DELETE is asynchronous: ARM can keep listing the project, and refuse the account
with `CannotDeleteResource` ("nested resources exist"), for several minutes (aif-157,
2026-11-10). On v1.24 that refusal was only a warning, so the account stayed behind. The
script now waits until the project list is empty (about 5 minutes at most), then retries
the account delete on `CannotDeleteResource`, 20 attempts 15 s apart. Other errors still
end with the warning as before. No configuration change is needed.

## GitHub Actions preflight uses the run's own settings

The "Preflight quota & policy checks" steps in `infra-common.yml` (Dev, Stage and Prod)
and `infra-project-phase.yml` set `enableCosmosDB`, `enableAIFoundry`, `enableAISearch`,
`enableElasticsearch` and `admin_aiSearchTier` from repository variables only
(`vars.ENABLE_COSMOS_DB || 'false'` and similar). A value the job already had, from `.env`
or a JSON configuration, was replaced, so preflight could check the wrong services. On a
private factory with AI Foundry this failed every run: "the private Foundry
capability-host bundle cannot be deselected" (aif-153, 2026-11-08). The steps now read the
job's value first and fall back to the repository variable, then the default. No
configuration change is needed.

## ESML project entrypoint compiles again (AKS outbound type)

`esml-project/22-main.bicep`, the ESML/AML project entrypoint, did not compile on Bicep
0.37.4 or later: error BCP036 at `modules/machineLearning.bicep`. Both files still
allowed `aksOutboundType: 'none'`, which `modules/aksCluster.bicep` no longer accepts.
Both now allow only `loadBalancer` (the default) and `userDefinedRouting`, the values
`variables.yaml`, `.env.template` and the config wizard offer. `none` is not mapped to
null, because AKS would then use `loadBalancer` and a public egress IP.
Factories that use the documented values need no change. A variables file that sets
`aksOutboundType: none` now fails parameter validation instead of the template build.

## Key Vault access policies now reach principalId

`modules/kvCmnAccessPolicys.bicep` built the union of `principalId` and
`additionalPrincipalIds` but looped only over `additionalPrincipalIds`. Every caller
that passes only `principalId` therefore got an empty access policy. On v1.24 that
affects the Databricks SP, the common SP and the common Data Factory identity on the
common and admin vaults (`13-rgLevel.bicep`), the project SP on the common vault
(`02-core-infrastructure.bicep`), and the project SP, project Data Factory and Databricks
SP policies in `esml-project/22-main.bicep`. They now get their configured permissions
on the next deployment; no configuration change is needed.

The loop uses the trimmed, lower-cased union and keeps only GUID-shaped object IDs.
Variables-file placeholders such as `databricksOID: '<optional>_ObjectID'`,
`DATABRICKS_OID="<todo>"`, `''` or `null` are skipped instead of failing Key Vault
validation, and `" b"` from a `technical_admins` list such as `"a, b"` is kept.
`policyName: 'replace'` is no longer allowed: a list emptied by skipped placeholders
would wipe every policy on the vault, and no caller uses it.

## Logic Apps Standard dedicated outbound subnet

Private Standard Logic Apps now use `snt-prj<projectNumber>-logicapp`, a dedicated `/26`
delegated to `Microsoft.Web/serverFarms` in the existing VNet/resource group. Run the
networking phase before services when enabling this feature on an existing project.
Allocation preserves every existing subnet, reuses a validated existing Logic Apps
subnet without overwriting it, and fails if there is insufficient safe append space.
AKS remains undelegated; inbound private endpoints remain on the nondelegated GenAI
subnet. The existing webapp `/27` is not resized or shared across hosting plans.

The gate is `enableLogicApps=true`, `logicAppType=Standard`, `byoASEv3=false`, and
`enablePublicAccessWithPerimeter=false` in dev/test/prod. Other modes allocate no
Logic Apps subnet. Normal upgrades require no new configuration. With
`BYO_subnets=true`, explicitly set `subnetProjLogicapp` (`SUBNET_PROJ_LOGICAPP` on
GitHub), supporting `<xxx>` and `<network_env>`. The existing subnet must be `/26`
or larger, Succeeded, and exclusively delegated to `Microsoft.Web/serverFarms`.
BYO resources are read/validated, never modified. Missing, stale, cross-project, or
shared-service IDs fail before deployment; all phase entrypoints accept the optional
`logicappSubnetId` dynamic parameter. Existing Logic Apps are not migrated or
recreated automatically. Task 65 ordering and task 68 bounded same-plan retries remain.
Allocation and existence detection require the exact selected VNet ID and a
complete subnet inventory; unreadable or malformed responses never authorize
replacing an existing subnet.

Outbound routing: VNet-integrated Logic Apps set `outboundVnetRouting.allTraffic`
(with application and content-share traffic) and `vnetRouteAllEnabled`. Default
routing sends only RFC1918 traffic into the VNet, so private endpoints in other
private ranges such as `100.64.0.0/10` would be unreachable. Internet-bound connector
traffic then uses the VNet's egress (NAT gateway, firewall or UDR). An empty
`logicappSubnetId` now fails the integration deployment instead of deploying a
private Logic App without outbound integration.

Sizing references: [App Service multi-plan subnet join requires /26](https://learn.microsoft.com/en-us/azure/app-service/overview-vnet-integration)
and [Logic Apps private networking (/26 recommended)](https://learn.microsoft.com/en-us/azure/logic-apps/secure-single-tenant-workflow-virtual-network-private-endpoint).

## 📌 Version Configuration

### main.bicep
```bicep
param aifactoryVersionMajor int = 1
param aifactoryVersionMinor int = 24
```

### Azure DevOps - variables.yaml
```yaml
aifactory_version_major: "1" 
aifactory_version_minor: "24" 
```

### GitHub Actions - .env
```bash
AIFACTORY_VERSION_MAJOR="1"
AIFACTORY_VERSION_MINOR="24"
```

---

# 🩹 Patch v1.24.1

**Release Date:** July 2026 &nbsp;•&nbsp; **Type:** Feature patch (backward compatible)

This patch focuses on **simpler configuration**, **per-environment cost control (SKUs)**,
**safer & more powerful delete modes**, **stronger pre-deployment validation**, and a
**built-in AI FinOps toolset**. Highlights below.

## 🔑 Configuration Simplification

### 🙅 No Service Principals Required
**Managed Identity is now the default path — SPs are fully optional**

- ✅ **Leave SP fields empty**: the project/common Service Principal seeding-Key-Vault secret-name
  variables can be left as **empty strings** and the pipeline runs on **Managed Identity** only.
- 🚫 **`<ignore>` sentinel**: any SP-related value containing `"<ignore>"` is **skipped/ignored**,
  so you don't have to delete lines to opt out.
- 🎯 **Affected variables** (all optional now):
  ```yaml
  # Common SP (seeding KV secret names) — leave "" or use "<ignore>"
  inputCommonSPIDKey: ""
  inputCommonSPSecretKey: ""
  commonServicePrincipleOIDKey: ""
  # Project SP (seeding KV secret names) — leave "" or use "<ignore>"
  project_service_principal_AppID_seeding_kv_name: ""
  project_service_principal_OID_seeding_kv_name: ""
  project_service_principal_Secret_seeding_kv_name: ""
  ```
- 💡 **Why it matters**: fewer secrets to rotate, no SP lifecycle to manage, and a cleaner
  least-privilege posture out of the box.

### 💲 Per-Environment SKUs for ALL Services
**Right-size Dev cheaply, scale Stage/Prod — from a single config**

- 🎛️ **New naming pattern**: `sku<Service>Dev` / `sku<Service>StageProd`
  (plus `skuTier<Service>Dev` / `skuTier<Service>StageProd` where a tier applies).
- 🔀 **Resolution logic**: `env == 'dev' ? <sku>Dev : <sku>StageProd`
  (**`test` = Stage**, so both `test` and `prod` use the `*StageProd` value).
- 🧩 **Empty = template default**: leave `""` to fall back to the bicep default for that service.
- 📦 **Covered services**: Storage Account, AI Search, AI Services, OpenAI, Content Safety, Vision,
  Speech, Document Intelligence, Bing, PostgreSQL (+tier), Redis, SQL Database (+tier), Elastic,
  Web App (+tier), Function (+tier), AKS (+tier), Azure ML (+tier), Databricks, Logic Apps,
  Event Hubs, Bot Service.
  ```yaml
  # Example: cheap Dev, robust Stage/Prod
  skuStorageAccountDev: "Standard_LRS"
  skuStorageAccountStageProd: "Standard_ZRS"
  skuTierPostgreSQLDev: "Burstable"
  skuTierPostgreSQLStageProd: "GeneralPurpose"
  skuFunctionDev: "EP1"
  skuFunctionStageProd: "EP2"
  ```

## AI Search provisioning-region recovery (focused v1.24 backport)

- `aiSearchLocation` (`AI_SEARCH_LOCATION`) optionally selects the primary Search
  region; empty retains the project region. `aiSearchFallbackLocationArrayDev` and
  `aiSearchFallbackLocationArrayStageProd` map to
  `AI_SEARCH_FALLBACK_LOCATION_ARRAY_DEV` / `_STAGEPROD`. Both new-config defaults
  are exactly `["francecentral","denmarkeast","italynorth","norwayeast","germanywestcentral"]`
  in that order (Germany last): native arrays in JSON, serialized JSON in YAML/dotenv.
  Missing runtime variables remain `[]` for existing configurations; explicit `[]`
  or blank disables fallback. CSV or JSON lists accept up to five unique normalized
  Azure region names.
  Test/stage and production use the StageProd list.
  Denmark East is deliberately retained in the defaults; configured regions are
  residency choices, not a guarantee of Search SKU availability or live capacity.
- A nonempty region list independently opts into provisioning elsewhere.
  `aisearchRetryCapcityArray` (historical spelling; default false) controls only
  SKU changes using `skuAISearchDevArray` / `skuAISearchStageProdArray`.
  The selected SKU is first, then configured remaining SKUs (three total),
  exhausting each approved region in order; six regions including the primary
  and eighteen creation attempts maximum.
- Local step `63a-search-mode` validates the selected environment's configuration.
  `63a-search-provisioning` always tries only the primary (or existing service's
  actual region) with approved SKU-only retries. Success skips regional fallback.
  Only verified capacity exhaustion with the named service still absent can
  publish a `fallback_pending` handoff; that is not provisioned or ready.
  `63a-search-regional-fallback` then tries **only** the configured fallback array
  in its exact order, excluding a repeated primary, never starting at the primary
  again. For `["denmarkeast","italynorth"]`, Denmark is first in that task.
  With `[]`, blank or a missing runtime list, the regional task is **skipped**.
  Primary exhaustion then fails; unrelated, mixed and read errors always fail.
  The regional task requires a matching resource/configuration fingerprint and
  rechecks absence after the delay; late-bound/existing services cannot relocate.
  On Windows, the ADO/GHA task scripts exclude only the handoff resource-ID
  environment variable from Git Bash path conversion, preserving any existing
  conversion exclusions. `/subscriptions/...` must reach native Python unchanged,
  not become a local Git installation path. Resource/configuration mismatches
  remain blocking and have distinct diagnostics; no IDs are repaired or ignored.
  If Search is disabled and not required by the release's Foundry capability-host
  dependency, both provisioning tasks skip without marking Search ready.
- Either task 63a provisions **only Search** through `03b-ai-search.bicep`; task 63
  retains Storage, inbound PE, shared links, DNS ownership, CMK/RBAC, diagnostics
  and identity dependencies. Its network failures are terminal, never regional
  capacity evidence. Step 63a publishes only internal provisioned location/SKU
  and `aiSearchProvisioned`; step 63 forwards those values without changing the
  other environment's SKU. Separate local step 63b publishes canonical/effective
  location/SKU and ready state only after actual successful step 63. Skipped or
  failed networking cannot finalize readiness; failures block downstream tasks.
- Search-only provisioning does not declare existing VNet/subnet resources with
  empty names. The subnet ID is constructed only in the gated private-endpoint
  resource, retaining the configured VNet resource group and project region
  during the later networking task.
- The subscription-scoped Search template supplies both subscription ID and
  resource-group name explicitly when constructing the Search and user-assigned
  identity resource IDs. A resource-group name alone is not a valid subscription
  argument; compiled ARM regressions protect both the context-only output and
  the service's identity bindings.
- Only exclusively nested `InsufficientResourcesAvailable` permits fallback.
  Persisted ARM wrapper errors missing the inner leaf are resolved read-only
  through nested deployment records in the exact Search resource group;
  missing, unreadable or noncapacity evidence cannot authorize fallback.
  Azure CLI's optional `details: null` and null inner-error fields are treated
  as absent children, not malformed failures. An explicit capacity leaf is still
  required; null alone, malformed non-null children and mixed errors do not
  enable fallback. A handled primary capacity failure publishes the pending
  handoff so the next regional task runs; arbitrary task failures are not ignored.
  Authorization, policy, quota, template, mixed and unknown failures stop.
  Existing healthy services keep their actual location while honoring configured
  SKU updates there. Only an explicit not-found result from the exact Search
  resource GET establishes absence; collection omissions never do. Read failures and
  failed/partial region-bound resources stop for explicit operator recovery;
  recovery never deletes or moves a Search service or its indexes. The exact
  resource is re-read after each five-second retry delay; delayed name binding,
  read denial, disappearance or a changed/unhealthy existing service stops
  before another attempt.
- Effective Search location/SKU are published in CI state, not written into user
  configuration. VNet/PE, ARM deployment, Storage/Foundry targets and shared-link
  `resourceRegion` remain in their original regions. Preflight checks each
  candidate's provider/SKU/quota and emits separate regional reports; quota
  headroom does not establish allocation capacity.
- Approve every fallback region for **index/content residency** beforehand.
  Cross-region Search can add latency, egress cost and compliance obligations.
  This is new-service provisioning recovery, not runtime failover, index
  migration or automatic target-side shared-link approval.

## Logic Apps hosting capacity retries in the same resource group

ADO/GHA task `68-integration` retries the unchanged integration deployment up to
three times, waiting 120 seconds between attempts, only when all failure evidence
identifies worker exhaustion on `appfarm-logicapp01` in the selected subscription
and one resource group. The supported failure is App Service's "No available
instances to satisfy this request" capacity response (extended code `03029`
when present). Mixed, policy, quota, authorization, other-resource and unknown
errors remain terminal.

The helper compiles the existing Bicep once and uses temporary typed parameter
files to preserve values across Windows `az.cmd` calls. It retains the deployment
name, resource group, region, SKU and instance request. It creates no alternative
resource group and does not change the plan type or enable public networking.
After exhaustion it fails, rather than allowing dependent Logic Apps to proceed.

Retries cannot guarantee Azure worker availability. Persistent exhaustion requires
waiting for capacity or Azure support assistance for the existing resource group.
[Asynchronous scaling](https://learn.microsoft.com/en-us/azure/app-service/app-service-plan-manage#scale-an-app-service-plan-asynchronously-preview)
is documented for Basic, Standard and Premium plans, not explicitly Workflow
Standard (`WS1`); this patch does not enable an unverified setting for that SKU.
Refresh copied task templates together with the new retry helper.

## Compute shared-VNet deployment ordering

Task `65-compute-services` now completes both optional subnet-delegation updates
before Web App or Function VNet integration. Web App integration precedes Function
integration when both are deployed, and Container Apps environment provisioning
waits for both. This prevents sibling-subnet PUTs and service-association changes
from overlapping inside the same compute deployment, including Function-only
deployments where the dedicated Web App subnet skips runtime delegation.

Existing/disabled services retain their conditions, and subnet IDs, delegations,
private endpoints, DNS, RBAC and access settings are unchanged. No sleeps,
automatic deletion or ignored deployment failures are introduced. Separate
pipelines targeting the same VNet must still be coordinated externally.

## 🗑️ Project Delete Modes

**Graduated, opt-in deletion — from a single service sweep to full teardown**

| Mode | Variable | Scope |
|------|----------|-------|
| ♻️ Incremental cleanup | `enableDeleteForDisabledResources: "true"` | Deletes only services turned **off** via `enable*` flags. |
| 🧹 Delete project services | `deleteAllServicesForProject: "true"` | Deletes all services in the **project RG** (step 04), then **stops** the pipeline. Key Vault **retained** by default. |
| 🔐 Also delete Key Vault | `deleteKeyvaultAlso: "true"` | Extends the above to also remove the project Key Vault (secrets, CMK keys, RBAC). |
| 💥 ULTRA delete | `deleteAllForProject: "true"` | **Full teardown**: ALL resources in the project RG **and** networking resources (**subnets, NSGs**) in the common RG. |

- 🛡️ **Safety-first defaults**: Key Vault is retained unless you explicitly opt in.
- ⚠️ **Use ULTRA delete with extreme caution** — it removes shared networking artifacts (subnets/NSGs).

## 🧙 AI Factory Configuration Wizard
**Updated for the new patch capabilities (Windows / macOS / Linux)**

- 💲 **Per-environment SKUs**: the wizard now prompts for `Dev` vs `Stage/Prod` SKUs per service.
- 🔒 **Disable Local Auth** is now **exposed** in the wizard (see below).
- 🧭 Cross-platform installers under `environment_setup/install_config_wizard/{windows,macos,linux}`.

## 🔐 Disable Local Auth — Now Default
**AAD/Entra-only access for Cognitive/AI Services & Foundry**

```yaml
disableLocalAuth: "true"   # NEW default — disables API-key ("admin account") auth
```

- ✅ **Secure by default**: key-based auth is **off**, aligning with orgs that forbid keys.
- 🧙 **Wizard-exposed**: toggle directly during configuration.
- 🔁 **Override**: set `"false"` to allow local API keys where required.

## ☸️ Standalone AKS + Dedicated Subnet
**Run AKS without Azure ML — on its own network segment**

```yaml
enableAKS: "true"                 # Standalone AKS in the project RG (no Azure ML required)
enableAksForAzureML: "false"      # Independent from the Azure ML inference cluster
skuTierAksDev: "Standard"
aksEnablePrivateCluster: "true"
```

- 🌐 **Own subnet**: AKS gets a **dedicated subnet** (isolated from GenAI/ACA/Web App), avoiding
  `SubnetIsDelegated` collisions and improving network isolation.
- 🔒 **Private cluster** support with configurable outbound type and private DNS zone.

## 🧪 Preflight Validation (Pipelines)
**Fail fast — validate configuration & environment before any resource is created**

- 🧾 **Config checks**: scans `variables.yaml` for unresolved `<todo>` placeholders and
  mandatory/optional gaps (severity from the inline `<mandatory>`/`<optional>` tags).
- 🌐 **Networking/CIDR sanity**: Python `ipaddress`-based checks — valid CIDRs, subnet-of-vNet,
  overlaps, minimum sizes, and AKS UDR requirements (non-system DNS + firewall IP).
- 🔎 **Live checks** (opt-out): quota, model availability, region, and provider registration.
- 🧱 **Runs early**: in the **networking job** (config-only, offline) *before* subnet creation, and
  again fully in the **services job** — true fail-fast in both Azure DevOps and GitHub Actions.

## 💰 Automation & AI FinOps
**Built-in tooling to see, control and account for AI/token spend**

- 📊 **Foundry Token Report runbook**: real per-model / per-project token usage from Log Analytics,
  with **PAYGO-vs-PTU recommendations**, scheduled and exported to **HTML / Markdown / PDF**.
- 🧾 **Showback / chargeback report**: cost attribution per subscription, project and environment.
- 🚦 **AI model consumption throttling (circuit breaker)**: a **real-time, consumption-based**
  Logic App that **blocks over-consumption** at a budget threshold by cutting model network access
  (public disabled and/or private endpoints rejected) — something **Azure Policy cannot do**.
  Reversible ON/OFF with exact-state restore; works **with or without** an AI Gateway, with **zero
  change** to project teams' solutions.
- 📈 **Per-project / per-environment dashboards**: token usage, cost and budget burn-down.
- 📁 Location: `automation/coreteam/finops` (runbooks, showback, logicapps).

## 🧰 Unit Tests
**A scalable, N-tier IaC test suite ships with this version**

- 🧱 **Layered design** (`base` → `domain` → `app` → `unit`/`integration`): offline **mocked**
  unit tests plus **opt-in live** integration tests (`LIVE_AZURE=1`) with guaranteed cleanup.
- 🔁 **Parity tests**: `test_env_parity.py` (ADO `variables.yaml` ↔ GitHub `.env.template` variable
  & default parity, incl. the new per-env SKUs) and `test_workflow_parity.py` (workflow parity).
- ▶️ Run: `cd environment_setup/unit-tests/test-bicep && python -m pytest unit -q`.

## 🏗️ Azure DevOps Pipeline: 2 → 3 Jobs
**AI Foundry deployment isolated into its own job**

- 🧩 **New topology**: `ESGenAI_Networking` → `ESGenAI_Services` → **`ESGenAI_Foundry`**.
- ⏱️ **Fresh agent budget**: AI Foundry (a long-running deployment) runs in its **own job** so it
  starts on a **fresh Microsoft-hosted agent** — avoiding timeouts on the shared services job.
- 🔁 The Foundry job re-derives its context (re-runs the `00_*`..`05c_*` preamble) via a `phase: 'foundry'` parameter.

## 🏷️ BYO Contributor Role
**Bring your own custom role for finer-grained access control**

```yaml
BYOContributorRoleID: "b24988ac-6180-42a0-ab88-20f7382dd24c"  # Azure built-in Contributor (default)
# → replace with a CUSTOM role definition ID for least-privilege
```

- 🎯 **Least privilege**: swap the built-in Contributor for a scoped custom role ID.

## ➕ Also Included (you may have missed these)

- 🌐 **Dedicated Web App subnet** (`snt-prj<xxx>-webapp`): robust fix for the `SubnetIsDelegated`
  collision when Web App/Function VNet-integration shared a subnet with AKS.
- 🔁 **ADO ↔ GitHub Actions parity**: per-environment SKUs, delete modes, SP-optional config and
  networking variables are mirrored across both platforms (verified by the parity unit tests).
- 🧾 **Self-documenting `variables.yaml`**: inline `<mandatory>`/`<optional>`/`<recommended>`/
  `<default>`/`<ensure>` tags drive both the wizard prompts and preflight severity.
- 🏭 **Data Factory hardening**: UAMI-based linked services + managed VNet egress with automated
  managed private-endpoint approval in the pipeline.
- 👥 **AD group-based personas**: `use_ad_groups: "true"` assigns project members via Entra ID
  security groups (team lead / data scientist / front-end) instead of individual ObjectIDs.

### 📝 Upgrade Notes (v1.24 → v1.24.1)

- **No breaking changes.** New SKU variables default to previous behavior when left `""`.
- If you previously configured Service Principals, they **still work** — the new empty/`<ignore>`
  behavior is purely additive.
- Review `disableLocalAuth` (now defaults to `"true"`); set `"false"` if you rely on API keys.

---

# 🚀 What's New in v1.24

## 🔒 Security Enhancements

### 🔐 Customer Managed Encryption Keys (CMEK)
**Enterprise-grade encryption at rest for all supported Azure services**

- ✅ **Full CMEK Support** across AI Factory services:
  - 🗄️ Storage Accounts (Blob, File, Queue)
  - 🔑 Key Vault encryption
  - 🤖 Azure AI Services & AI Foundry
  - 🌍 Cosmos DB encryption
  - 📊 SQL Database encryption
  - ⚙️ AKS Disk Encryption Set (DES) for compute nodes
  
- 🎛️ **Simple Configuration** in `variables.yaml`:
  ```yaml
  cmk: "true"                          # Enable CMEK globally
  cmkKeyName: "aifactory-cmk-key"     # Unified key name
  cmkKeyVersion: ""                    # Auto-rotate to latest
  ```

- 🔧 **Requirements Validation:**
  - ✅ Key Vault MUST have `enableSoftDelete=true` and `enablePurgeProtection=true` (e.g. in your seeding keyvault)
  - ✅ Managed identities automatically assigned "Key Vault Crypto Service Encryption User" role
  - ✅ Only RSA and RSA-HSM keys of size 2048 are supported
  - ✅ Trusted Microsoft services bypass automatically configured

### 🛡️ Defender for AI
**Protect your AI workloads with Microsoft Defender**

- 📡 **Two-Level Protection:**
  ```yaml
  enableDefenderforAISubLevel: "false"       # Subscription-level protection
  enableDefenderforAIResourceLevel: "false"  # Per-resource protection
  ```

- 🎯 **Granular Control**: Enable at subscription level for all resources, or per individual resource
- 🔍 **Threat Detection**: Real-time monitoring of AI Services and AI Foundry resources
- 📊 **Security Insights**: Integrated with Microsoft Defender for Cloud

---

## 🤖 AI Services & Platform Updates

### 🏗️ Bot Service Integration
**Native support for conversational AI and bot deployments**

- 💬 **Microsoft Bot Framework** integration
- 🔗 **Seamless AI Foundry connection** for intelligent bot scenarios
- 🌐 **Multi-channel support** (Teams, Web Chat, etc.)
- 📝 Configuration:
  ```yaml
  enableBotService: "true"  # Enable Bot Service
  ```

### 🏠 AI Foundry Capability Host (Private Agents)
**Keep agent execution, history, and data 100% in your subscription**

- 🔒 **Full Data Residency**: Agent threads, history, and metadata stay in YOUR network
- 💾 **Dedicated Infrastructure**: Uses your CosmosDB, Storage, and AI Search
- 🌐 **Network Injection**: Agents run in your vNet with private endpoints
- ⚙️ Configuration:
  ```yaml
  enableAFoundryCaphost: "true"              # Enable capability host
  disableAgentNetworkInjection: "false"     # Keep agents in your network
  ```

- ⚠️ **Network Requirements**:
  - ✅ Requires **Class B or C** networks (`172.16.0.0/12` or `192.168.0.0/16`)
  - ❌ Class A networks not supported (set `disableAgentNetworkInjection: "true"`)
  - 🔧 Container Apps subnet must be delegated to `Microsoft.App/environment`

### 🌉 AI Gateway - BYO API Management (APIM)
**Integrate your existing API Management for AI workload governance**

- 🔗 **Private Endpoint** to your existing APIM instance
- 📊 **Centralized Monitoring**: All AI traffic through your API Gateway
- 🎛️ **Policy Control**: Apply rate limiting, authentication, and custom policies
- 💰 **Cost Tracking**: Unified billing and chargeback through APIM
- 📝 Configuration:
  ```yaml
  foundryApiManagementResourceId: "/subscriptions/.../Microsoft.ApiManagement/service/your-apim"
  ```

---

## 🔍 AI Search Enhancements

### 🔗 Shared Private Link Support
**Secure, direct connections from AI Search to your data sources**

- 📦 **Storage Account Links** (Blob + File):
  - ✅ Private connectivity to blob storage for indexers
  - ✅ File share access for document processing
  - ✅ No public internet exposure required

- 🤖 **AI Foundry/OpenAI Links**:
  - ✅ Direct private connection to AI Services
  - ✅ Secure model inference during indexing
  - ✅ Embedding generation with private endpoints

- 🎛️ **Flexible Deployment**:
  ```yaml
  enableAISearchSharedPrivateLink: "true"   # Enable shared links
  ```

- 🏗️ **Supported Tiers**: Basic and higher (Standard S1+ for AI enrichment/skillsets)
- 🔧 **Auto-Approval**: Bicep automatically approves shared private link requests

---

## 🔄 Reliability & Operations

### ♻️ Automatic Retry Logic
**Intelligent retry mechanism for transient failures**

- 🔄 **Configurable Retry Strategy**:
  ```yaml
  enableRetries: "true"                  # Enable retry logic
  retryMinutes: "5"                     # Wait 5 min between 1st-2nd attempt
  retryMinutesExtended: "15"            # Wait 15 min between 2nd-3rd attempt
  maxRetryAttempts: "2"                 # Total attempts: 1 + 2 retries = 3
  ```

- 🎯 **Smart Backoff**: Exponential delays prevent overwhelming Azure APIs
- 🛠️ **Scenario Coverage**: AI Foundry, AI Services, and complex deployments
- 📊 **Improved Success Rate**: Handles rate limits and service throttling

### 🧹 Auto-Cleanup on Failures
**Automatically clean up failed deployments**

- 🗑️ **Automatic Resource Deletion**: Failed resources auto-delete
- 🧽 **Soft-Delete Purging**: AI Services and AI Foundry soft-deleted resources purged
- ⚙️ Configuration:
  ```yaml
  debugEnableCleaning: "true"   # Enable auto-cleanup
  ```

- 💡 **Use Case**: Great for dev/test environments and iterative deployments

---

## 🎛️ Pipeline & Debugging Improvements

### 📦 Modular Debug Controls
**Disable specific deployment sections for faster iterations**

New granular debug flags in `variables.yaml`:

```yaml
debug_disable_validation_tasks: "false"       # Skip validation tasks
debug_disable_05_build_acr_image: "false"     # Skip ACR image build
debug_disable_61_foundation: "false"          # Skip RG, MI, VM
debug_disable_62_core_infrastructure: "false" # Skip Storage, KV, ACR
debug_disable_63_cognitive_services: "false"  # Skip AI Services
debug_disable_64_databases: "false"           # Skip DB deployment
debug_disable_65_compute_services: "false"    # Skip compute (ACA, WebApp)
debug_disable_66_ai_platform: "false"         # Skip AI Foundry v1 Hub
debug_disable_67_data_ml_platform: "false"    # Skip AML, Databricks, ADF
debug_disable_68_integration: "false"         # Skip Logic Apps, Event Hubs
debug_disable_69_aifoundry_2025: "false"      # Skip AI Foundry v2
debug_disable_100_rbac_security: "false"      # Skip RBAC assignments
debug_disable_10_aifactory_dashboards: "true" # Skip dashboards
```

### ⚡ Deployment Strategies
**Choose your deployment approach**

```yaml
foundryDeploymentType: "1"   # 1=PG-based, 2=AVM-based, 3=Both (fallback)
```

- 🔬 **Type 1 (Default)**: Proven AI Factory Bicep templates
- 📚 **Type 2**: Azure Verified Modules (AVM) for standardization
- 🔄 **Type 3**: Try PG first, fallback to AVM on failure

---

## 🆕 New Azure Service Integrations

### 🔧 Previously Unavailable Services

#### ⚙️ Azure Services Now Supported:
- 🤖 **Bot Service** - Conversational AI integration
- 🔄 **Logic Apps** - Workflow automation and integration
- 📡 **Event Hubs** - Real-time event streaming
- 🐘 **PostgreSQL** - Flexible Server for relational data
- 🗄️ **SQL Database** - Enterprise-grade SQL workloads
- ⚡ **Redis Cache** - In-memory caching for performance

#### 🔍 Cognitive Services:
- 🎯 **Bing Custom Search** - Custom search with grounding (G2 SKU)
- 🔎 **Bing Search** - RETURNED after temporary removal

### 📝 Configuration Examples

```yaml
# Integration Services
enableLogicApps: "false"
enableEventHubs: "false"

# Databases
enablePostgreSQL: "false"
postGresAdminEmails: "admin@example.com"  # Entra ID admin
enableSQLDatabase: "false"
enableRedisCache: "false"

# Cognitive Services
enableBingCustomSearch: "false"
bingCustomSearchSku: "G2"    # Custom search with grounding
enableBing: "false"          # Standard Bing Search
```

---

## 🏗️ Customization: BYO (Bring Your Own)

### 🏷️ BYO Naming Convention
**Override default "esml" naming for brand alignment**

```yaml
projectPrefix: 'acme-'      # Default: 'esml-'
projectSuffix: '-prod'      # Default: '-rg'
```

- 📛 **Before**: `mrvel-1-esml-project001-eus2-dev-001-rg`
- 📛 **After**: `mrvel-1-acme-project001-eus2-dev-001-prod`

### 🏰 BYO App Service Environment (ASEv3)
**Use your centralized, enterprise-grade ASE**

```yaml
byoASEv3: "true"
byoAseFullResourceId: "/subscriptions/.../hostingEnvironments/yourASE"
byoAseAppServicePlanResourceId: "/subscriptions/.../serverfarms/yourPlan"
```

- 💰 **Cost Savings**: Share ASE across projects
- 🔒 **Enhanced Isolation**: Network-isolated compute
- 🎛️ **Centralized Management**: Single ASE for multiple apps

### 🌐 BYO Subnets (Enhanced)
**Specify exact subnets, not just vNets**

```yaml
BYO_subnets: "true"
subnetProjGenAI: "snt-dev-prj<xxx>-genai"       # AI workloads
subnetProjACA: "snt-prj<xxx>-aca"               # Container Apps
subnetProjACA2: "snt-prj<xxx>-aca2"             # Agents (capability host)
subnetProjAKS: "snt-prj<xxx>-aks"               # Kubernetes
subnetProjDatabricksPublic: "snt-prj001-dbxpub"
subnetProjDatabricksPrivate: "snt-prj<xxx>-dbxpriv"
```

- 🎯 **Precise Control**: Full subnet specification
- 🔧 **Flexible Naming**: Use `<xxx>` for project number replacement
- 🌍 **Environment-Specific**: Different subnets per env (dev/test/prod)

---

## 🐛 Bug Fixes

### ✅ Data Factory Private Access
- **Issue**: Data Factory private endpoints not fully configured
- **Fixed**: Complete private networking now working correctly
- **Impact**: Fully isolated data pipelines without public access

### ✅ Container Registry Networking
- **Enhanced**: Better IP whitelisting for ACR
- **New**: Admin user toggle for security compliance
- **Configuration**:
  ```yaml
  acr_adminUserEnabled: "false"  # Disable admin for security
  acr_IP_whitelist: "10.0.0.1,10.0.0.2/24"  # Selected networks
  ```

---

## 📦 Enhanced Service Properties

### 🐳 Azure Container Registry (ACR)
```yaml
acr_adminUserEnabled: "false"         # Security: disable admin user
acr_IP_whitelist: "1.2.3.4,5.6.7.0/24"  # Network: IP whitelist
acr_SKU: "Premium"                    # Required for private endpoints
acr_dedicated: "true"                 # Premium features
```

### 🤖 AI Foundry V2 Configuration
```yaml
enableAIFoundry: "true"
updateAIFoundry: "false"                                    # Update existing
addAIFoundry: "false"                                       # Create new instance
enableAFoundryCaphost: "true"                              # Private agents
enableAIFactoryCreatedDefaultProjectForAIFv2: "true"       # Auto-create project
disableAgentNetworkInjection: "false"                      # Keep in vNet
foundryDeploymentType: "1"                                  # Deployment strategy
```

### ⚙️ Azure Kubernetes Service (AKS)
```yaml
admin_aks_version_override: "1.33.2"   # Latest stable (2025-09)
```

- ✅ **Multi-Region Available**: EUS2, SDC, WEU
- 🔄 **Auto-Upgrade Support**: Patch version updates
- 🔒 **Enhanced Security**: Network policy support

---

## 🎯 Improved User Experience

### 🤖 "No Touch" Variables
**Variables that manage themselves**

1. **`aifactory_salt_random`**: Auto-generated unique suffix
   - ✅ No manual intervention needed
   - ✅ Deterministic from Managed Identity
   
2. **`runNetworkingVar`**: Smart subnet creation
   - ✅ Can stay `"true"` permanently
   - ✅ "Create if not exists" logic
   - ✅ Safe to re-run pipeline

### ♻️ Pipeline Idempotency
**Run your pipeline 1-N times without issues**

- ✅ **Create If Not Exists**: Resources not duplicated
- ✅ **Smart Detection**: Existing resources reused
- ✅ **Safe Updates**: Only change what needs changing
- 🔄 **Retry-Friendly**: Works with automatic retry logic

### 🏷️ Smart Tagging System
**Automatic metadata propagation**

```yaml
tag_costcenter: "1234"                  # Set once
tagsProject: '{"CostCenter":"$(tag_costcenter)",...}'  # Auto-populated
```

- 📊 **Cost Center Tracking**: Automatic chargeback
- 🏗️ **Architecture Metadata**: Network mode, services, etc.
- 🔄 **Version Tracking**: AI Factory version auto-tagged
- 👥 **Ownership**: Project owners and teams

---

## 📊 Governance & Monitoring

### 📈 New Dashboards
- 🐳 **Container Apps Performance**: Per-project monitoring
- 💰 **Cost Analysis Dashboard**: Automated with shortcuts
- 📊 **Cross-Charge Reporting**: Per project, per environment

### 💾 Cost Control Exports
- 📄 **CSV Reports**: Exported to common storage account
- 💰 **Project-Level**: Individual cost breakdown
- 🌍 **Environment-Level**: Dev/Test/Prod separation
- 📧 **Future**: Email delivery with Excel attachments (Logic Apps integration)

---

## ⚠️ Known Limitations

### 🌐 Network Restrictions for AI Agents
- 📍 **Class A Limitation**: 
  - ❌ Class A networks (`10.0.0.0/8`) do NOT support AI Foundry agent network injection
  - ✅ Class B (`172.16.0.0/12`) and Class C (`192.168.0.0/16`) SUPPORTED
  - 🔧 **Workaround**: Set `disableAgentNetworkInjection: "true"`

- 🚨 **Impact of Disabled Injection**:
  - ❌ "Agent evaluation" after prompts will fail
  - ❌ Azure Blob Storage with File Search tool not supported
  - ⚡ Agents run on Microsoft's network (can't reach private vNet)

### 📧 Pending Features
- 📧 **Email Reporting**: Cross-charge email not yet implemented
- 🔮 **Planned**: Logic Apps integration for automated email delivery

---

## 🗺️ Roadmap Preview

### 🔄 Upcoming in v1.25
- 🎯 **GitHub Actions Parity**: Sync with Azure DevOps features
- 📊 **Enhanced Dashboards**: Refined cost control and project views
- 👥 **Persona Re-enablement**: Advanced RBAC persona features
- 📧 **Email Integration**: Logic Apps-based reporting
- 🔐 **Enhanced Security**: Additional compliance features

---

## 🔄 Migration from v1.23

### ✅ Breaking Changes
**None** - v1.24 is fully backward compatible

### 📝 Recommended Actions

1. **Review CMK Requirements**:
   - If enabling CMEK, ensure Key Vault has purge protection
   - Verify RSA 2048-bit keys are available

2. **Update Variables**:
   ```yaml
   aifactory_version_minor: "24"
   ```

3. **Enable New Features** (optional):
   ```yaml
   enableBotService: "true"
   cmk: "true"
   enableAFoundryCaphost: "true"
   enableRetries: "true"
   ```

---

## 📚 Additional Resources

- 📖 [Full Documentation](https://github.com/jostrm/azure-enterprise-scale-ml)
- 🐛 [Report Issues](https://github.com/jostrm/azure-enterprise-scale-ml/issues)
- 💬 [Discussions](https://github.com/jostrm/azure-enterprise-scale-ml/discussions)
- 🔐 [Security Policy](SECURITY.md)

---

**🎉 Thank you for using AI Factory v1.24!**