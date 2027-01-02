# AI Factory v1.25

### Build, govern and operate reusable AI workloads

![AI Factory v1.25: Configure and deploy, Agent and Model Factories, Monitor and govern. Source snapshot 23 September 2026.](documentation/images/releases/1.25/release-125-banner.png)

**Release notes** &nbsp; | &nbsp; **23 September 2026 source snapshot** &nbsp; | &nbsp; [Compare with main](ROADMAP_MAIN.md)

v1.25 brings the platform and the workload closer together. Configure your factory through JSON, desktop or API; start from reusable agent and ML code; and operate with clearer usage, cost and monitoring evidence.

This release builds on v1.24 and its v1.24.1 patch. It adds new application patterns and operating workflows while extending the private-networking, identity and FinOps foundation you already have.

| Reviewed source | Baseline | Publication status |
|---|---|---|
| [`release/v1.25` at `1bd9020e`](https://github.com/jostrm/azure-enterprise-scale-ml/tree/1bd9020e009036427763a0f66b2b2449ca38f288) | [v1.24 notes, including v1.24.1](RELEASE_124.md) | Branch snapshot; no release date or GA designation inferred |

> [!IMPORTANT]
> **Choose your target explicitly.** Some version defaults still point to v1.24. Source availability does not imply deployment in your tenant. Review the [upgrade checklist](#upgrade-checklist-and-compatibility-caveats) before adopting.

> **Persona support clarification (5 October 2026).** The snapshot's "Entra group
> personas" means group-principal RBAC support and legacy persona-labelled
> configuration, not a complete nine-persona permission policy. The new opt-in
> `groups-v1` implementation is a post-snapshot source change; it is not included
> in the reviewed `1bd9020e` snapshot or implicitly available in installed
> desktop/API packages. See the [evidence-backed persona specification](documentation/v2/20-29/25-personas-aifactory.md)
> for its permission matrix, privileged seeding prerequisite, compatibility
> changes, migration gates and live-authorization validation requirements.

> **Later source developments:** see the [8 October 2026 post-v1.25 addendum](#post-v125-addendum--8-october-2026) for Factory Agent Chat, Factory MCP, shared graph evidence, Azure Monitor health models and opt-in personas. It does not change the original release snapshot.

**Explore:** [At a glance](#at-a-glance) · [Documentation](#start-here-new-and-updated-documentation) · [Setup and lifecycle](#configure-and-deploy-with-more-control) · [Desktop and API](#operate-from-desktop-cli-or-api) · [Agents](#build-with-agent-factory) · [ML and data](#build-with-ml-model-factory) · [Monitoring](#see-usage-cost-and-model-health-in-context) · [Gateway and fixes](#strengthen-gateway-and-private-platform-operations) · [Upgrade](#upgrade-checklist-and-compatibility-caveats)

## At a glance

| For your team | What changes | Why it matters |
|---|---|---|
| **Platform engineering** | JSON-first setup, end-to-end bootstrap and registered factory layouts | Make configuration, identity and lifecycle decisions explicit |
| **Application developers** | Agent Factory, source-bound RAG and private read-only MCP | Start from reusable code with defined data and tool boundaries |
| **Data scientists and ML engineers** | Model Factory, versioned lake, Delta/ESML v2 and model-selection gates | Connect reproducible data inputs to evidence-based model decisions |
| **Platform operations** | Native token/workbook views, scoped monitoring and dashboard-only refresh | Understand the source and scope of each metric without redeploying the whole platform |
| **Automation owners** | MAUI preview, Python CLI/SDK and runnable API examples | Use a supported interaction model rather than hand-editing every workflow |

---

## Start here: new and updated documentation

**[Set up AI Factory][setup]** &nbsp; / &nbsp; **[Update AI Factory][update]** &nbsp; / &nbsp; **[Agent use-case code][agents]** &nbsp; / &nbsp; **[ML use-case code][models]**

Start with the task you want to complete. Every link is pinned to the reviewed commit, so the guidance stays attached to this release.

<details>
<summary><strong>Browse all new and updated guides</strong> - installation, APIs, use cases and operations</summary>

**New/updated** describes the documentation change since the baseline-note revision, not necessarily the age of the underlying concept.

| What you want to do | Documentation | Change |
|---|---|---|
| Set up AI Factory | [End-to-end setup][setup] | Updated: prerequisites, bootstrap, registered/legacy layouts and private-access hub |
| Update AI Factory | [Update an existing AI Factory][update] | Updated: feature refresh, project-only execution, version selection and environment promotion |
| Install the desktop application | [Windows 11 MAUI installer][maui] | New: installer, three companion `.bin` files, checksums and prerequisites |
| Automate operations | [CLI/API overview][cli-overview], [CLI/SDK reference][cli], [runnable API examples][api] | New: Python, PowerShell, HTTP and Node.js usage |
| Understand configuration and identity | [JSON pipeline configuration][json] | New: canonical configuration, runtime projection and provider identity boundaries |
| Start with agent use-case code | [Agent Factory code and quickstart][agents], [agents/tools reference][agent-reference] | New: prompt, hosted and multi-agent patterns |
| Build private RAG and tool access | [RAG example][rag], [private Azure MCP example][mcp] | New: pinned sources, retrieval provenance and scoped tools |
| Start with ML use-case code | [ML Model Factory code and quickstart][models] | New: Azure ML v2 and Databricks scenarios |
| Onboard data and operate ML | [Versioned lake][lake] -> [DataOps][dataops] -> [MLOps / ESML v2][mlops] | Updated: immutable inputs, Delta, shareback and selection gates |
| Monitor usage, cost and models | [Dashboards and monitoring][dashboards], [Foundry usage PDF report][usage] | Updated dashboards; new project usage-report guide |
| Configure AI Gateway policies | [APIM Azure OpenAI pool][apim], [optional Kong edge][kong] | New: backend pools, token controls and edge integration |
| Follow the UX walkthrough | [Tutorial manuscript][tutorial] | New: explicitly distinguishes implemented, proposed and blocked scenes |

The tutorial is a manuscript, not a completed training film. Some linked guides contain downloads targeting mutable `main`; use an approved matching commit/version for the actual installation.

</details>

---

## Configure and deploy with more control

**IMPROVED: configuration and pipelines** &nbsp; | &nbsp; **NEW: bootstrap and registered lifecycle**

Reduce the distance between the configuration you review and the environment you intend to deploy. v1.25 makes factory structure, provider identity and lifecycle scope more explicit.

### JSON-first configuration and pipeline alignment

`environment_setup/aifactory/variables.json` becomes the central configuration source for common/project settings and runtime projections. Azure DevOps and GitHub Actions gain synchronized project-pipeline behavior and safer configuration-update flows.

Identity routing is explicit: GitHub Actions resolves the relevant identity before OIDC login; the Azure DevOps service connection is selected before runtime and still needs separate authorization for each applicable scale set. Configuration review is not a substitute for provider permissions.

**Documentation:** [JSON configuration and identity isolation][json], [update workflow][update].  
**Representative commits:** `90b0e53c`, `6c704c32`, `8810505b`.

### End-to-end bootstrap and private access

Bootstrap workflows coordinate provider registration, federated identity, seeding Key Vault, team group, provider configuration, common infrastructure and a first project. Private-access hub support includes integrated/external hub options, private DNS, Entra-authenticated point-to-site VPN, DNS Private Resolver and peering.

Cross-tenant Azure DevOps bootstrap separates Azure and ADO tenant contexts. Graph-free reruns can reuse known identity IDs. Windows/Git Bash handling, Azure PowerShell compatibility, VPN-import idempotency and peerable network templates receive reliability fixes.

These are explicit deployment operations and can create billable Azure resources. Cross-tenant bootstrap support does not imply that every API deployment route supports cross-tenant ADO.

**Documentation:** [Set up AI Factory end-to-end][setup].  
**Representative commits:** `16bbface`, `e56f1564`, `e3a7b6ca`, `1ca3aa3f`.

### Registered factories and guarded lifecycle operations

Registered layout adds `azurefactory/register.json` and explicit factory/scale-set/project projections while retaining the legacy `aifactory` layout. Lifecycle workflows use reviewed provider targets, exact published commits, protected manifests and receipts.

Enrollment and configuration-editing flows add plan/ensure operations, approved role scopes, federation and coordination enrollment, plus separately reviewed binding publication. Enrollment does **not** itself create runners, networks or workloads, and does not automatically publish provider bindings.

An empty register is configuration, not a deployed factory. Changing a version does not migrate directories. Robot/web/app factory types are extension points, not implemented deployment engines.

**Documentation:** [Setup and layout migration][setup], [CLI operations and blockers][cli], [API examples][api].  
**Representative commits:** `c6bca510`, `7550981d`, `c32e7224`, `55a4ac92`.

---

## Operate from desktop, CLI or API

**NEW: Windows desktop distribution, CLI/SDK and integration examples**

Choose a guided desktop experience for interactive work or script the same operational concepts into your own tooling.

The Windows 11 x64 MAUI installer packages the desktop experience and Python API. This is an **unsigned preview**, distributed as an installer rather than a maintained MAUI source snapshot in the release tree. Obtain the installer and all three companion `.bin` files together.

The Python 3.10+ CLI/SDK is standard-library-only and exposes review/confirm/poll flows. API examples demonstrate configuration, catalog and lifecycle integration from HTTP, Python, PowerShell and Node.js. Use capability discovery/`doctor` because an installed desktop API can lag source documentation.

**Documentation:** [MAUI installation][maui], [CLI/API overview][cli-overview], [CLI reference][cli], [runnable examples][api].  
**Representative commits:** `95763595`, `1f64c384`, `cb5b9c4a`.

---

## Build with Agent Factory

**NEW: reusable agent code, source-bound RAG and private MCP**

Start with a concrete application pattern instead of an empty Foundry project. The examples define how agents run, where grounding data comes from and which tools they may call.

### Reusable prompt, hosted and multi-agent patterns

Agent Factory introduces persistent Foundry prompt agents, hosted runtime examples for Microsoft Agent Framework, LangGraph, OpenAI Agents SDK, Copilot SDK and custom runtimes, plus a knowledge/reviewer multi-agent pattern.

Private Foundry IQ grounding and the RAG example use explicit source/storage contracts, pinned source bytes/manifests, isolated retrieval copies and provenance checks. This is not arbitrary PDF/image/audio ingestion or automatic per-user document ACL enforcement. The Anthropic template requires an explicitly compatible model and is not part of the reference deployed inventory.

**Documentation and code:** [Agent Factory quickstart][agents], [agents and tools][agent-reference], [source-bound RAG][rag].  
**Representative commits:** `b19359aa`, `b00334a0`, `7550981d`.

### Private, read-only Azure MCP

Opt-in Azure MCP runs on private Container Apps infrastructure with a dedicated Reader-only hosting identity, project-managed-identity authentication and a narrow initial tool allowlist: **`group_resource_list`**.

The repository includes an MCP-only Azure DevOps rollout and integration with the regular ADO/GHA Foundry phase. DNS, connectivity, authentication and actual tool output still need environment-specific validation. The initial contract does not provide arbitrary shell execution, secret retrieval or resource mutation.

**Documentation and code:** [Private Azure MCP example][mcp], [agent tool profiles][agent-reference].  
**Representative commits:** `394825ae`, `db30ede8`, `49c3c187`.

---

## Build with ML Model Factory

**NEW: scenario catalog, ESML v2 and model-selection policies**

Make the path from data to model decisions reproducible: version the inputs, keep lineage visible and compare candidates using compatible evidence.

### Model Factory and versioned lake

The ML Model Factory adds Azure ML SDK/CLI v2 custom-training and AutoML workflows, Databricks examples, and a catalog of 11 scenarios/22 notebooks. The versioned lake separates source versions, training snapshots, inference runs, feedback, quarantine and checkpoints; model identity and lineage are carried across lake and MLOps artifacts.

Templates are starting points, not a claim that every scenario/engine combination has completed cloud training and deployment.

**Documentation and code:** [Model Factory quickstart][models], [versioned lake][lake], [DataOps][dataops], [MLOps][mlops].  
**Representative commits:** `28f57710`, `9e46a142`, `4cc7c99a`, `f9eef94c`.

### ESML v2, Delta medallion and silver shareback

`esml-v2` introduces distribution name `azure-esml-sdk` and import namespace `azure_esml`. It is a **new API**, not a drop-in compatibility layer for v1.

The new paths support original-byte bronze, real Delta silver/gold, pinned MLTable versions, gold-derived dataset splits and explicit Parquet compatibility. Producer/variation/version-bound silver shareback uses references or explicit copies rather than implicit cross-project mutation. Existing legacy paths remain available.

**Documentation:** [DataOps][dataops], [MLOps and ESML v2][mlops].  
**Representative commit:** `fc27fc28`.

### Evidence-based winning-model policies

JSON policies specify per-task metrics, optimization direction, absolute/relative comparisons and signed deltas. Shared Azure DevOps/GitHub Actions v2 selection gates compare compatible held-out evidence before allowing registry writes.

The gate is opt-in for compatibility. A winning candidate is not deployment approval and does not automatically promote a model into production. AutoML vision evaluation/promotion and packaged end-to-end Databricks vision training remain incomplete.

**Documentation:** [Model Factory][models], [MLOps policy and promotion boundaries][mlops].  
**Representative commit:** `251affb1`.

### Explicit common or project storage

Agent and Model Factory examples share `use_common_datalake_storage`:

| Value | Meaning |
|---|---|
| `true` | Use the configured common data-lake storage profile |
| `false` | Use the configured project resource group's data account |
| Omitted in an existing configuration | Preserve the legacy resolution behavior |

New examples use `false`. Project storage is not local disk or Azure ML artifact storage. Changing this setting does not move data, provision storage or grant access. Re-render jobs and reconfigure grounding after a switch; confirm hierarchical-namespace/checkpoint prerequisites for the selected workload.

**Documentation:** [Agent Factory storage selection][agents], [Model Factory storage selection][models], [lake layout][lake].  
**Representative commit:** `e3a36bb3`.

---

## See usage, cost and model health in context

**IMPROVED: FinOps and dashboards** &nbsp; | &nbsp; **NEW: scoped monitoring and dashboard-only refresh**

Read the metric and its evidence together. The new views distinguish token consumption, billed cost, modeled value and unavailable data rather than blending them into a single success signal.

![MAUI Foundry token-report demonstration with explicit fictional-sample warnings, scoped filters, input/output token totals and a daily usage chart.](documentation/images/releases/1.25/foundry-token-report-sample.png)

*Foundry tokens in the desktop reporting experience. Recorded demonstration with fictional sample data, not live usage or billing. The capture illustrates the workflow; it is not certification of the exact release binary.*

Scoped model monitoring adds data-distribution and missingness shifts, labeled performance degradation, freshness-aware results, shared report contracts and opt-in Azure ML v2 jobs/schedules. Missing labels or insufficient evidence remain **unknown**, not a successful health result. Agent monitoring reports recorded aggregates; it is not an agent "concept drift" detector.

Native My Project workbooks and token reporting add Usage/Cost views, Retail/Booking/Support templates, model/deployment breakdowns, cache-aware counters and separate platform-metric versus request-log evidence. Business-outcome reporting requires application instrumentation.

Manual ADO/GHA dashboard-only workflows are **plan-by-default** and can refresh dashboard/workbook resources independently of general infrastructure deployment. They do not create missing resource groups, identities, RBAC assignments or diagnostic pipelines.

This extends the token reports, showback, consumption throttling and dashboards already described in v1.24.1. It does not introduce FinOps for the first time.

**Documentation:** [Dashboards, monitoring and dashboard-only refresh][dashboards], [Foundry usage PDF report][usage], [ML monitoring][models].  
**Representative commits:** `506c0583`, `d2abd866`, `684fa74e`, `26496876`.

<details>
<summary><strong>See the agent-value reporting example</strong> - modeled value alongside cost, quality and security</summary>

![MAUI agent-value reporting demonstration using fictional samples, with cost, completed outcomes, modeled time-saving value, quality and unavailable-data indicators.](documentation/images/releases/1.25/agent-value-report-sample.png)

*Illustrative desktop capture. All displayed figures are fictional sample data, not measured customer outcomes, savings or revenue. Actual reporting requires approved outcome definitions, evidence sources and cost allocation.*

</details>

> [!NOTE]
> **Newer on main:** commit `76727432` fixes workbook defaults and restores native resource-group cost charts. It is not part of this release snapshot. [Read the precise main-only delta](ROADMAP_MAIN.md#2-what-is-genuinely-main-only).

---

## Strengthen gateway and private-platform operations

**NEW: APIM pool policies** &nbsp; | &nbsp; **IMPROVED / FIXED: private provisioning and runner reliability**

Apply explicit traffic-management policies and handle known deployment constraints without presenting retries or regional alternatives as a guarantee of capacity.

### APIM backend pools and optional Kong edge

Beyond baseline BYO APIM connectivity, the release contains weighted Azure OpenAI backend pools, 429/Retry-After circuit-breaker handling, aggregate/per-caller token limits, managed-identity backend authentication and buffered retry policies, with opt-in ADO/GHA deployment workflows.

Backend deployment names, network reachability, managed-identity roles and APIM SKU capabilities must match the selected design. APIM Consumption does not support the backend circuit-breaker capability described here. Optional private Kong acts as an authentication/proxy edge forwarding to APIM, not as a second independent OpenAI quota controller.

**Documentation:** [APIM Azure OpenAI pool][apim], [optional Kong edge][kong]. Prefer these specific guides over the older top-level gateway overview.  
**Representative commit:** `09696052`.

### Search capacity and capability-host reconciliation

Private Foundry setup gains more explicit effective capability-host dependencies on storage, Search and Cosmos DB. AI Search uses a Basic baseline and supports a Search-region override for capacity constraints while keeping the private endpoint in the project VNet region.

Existing-project capability-host reconciliation, effective Search shared-private-link approval and supported polling APIs improve repeatability. A regional override is a deployment option, not a reservation or guarantee of available regional capacity.

**Documentation:** [Setup and prerequisites][setup], [updating existing projects][update].  
**Representative commits:** `4458ce65`, `1c16782f`, `d277a596`, `fc0b487a`, `1010ba85`, `8b260c2d`.

### Reliability fixes

| Fixed or hardened | Practical impact | Commit |
|---|---|---|
| Workbook coverage JSON during ARM copy expansion | Corrects generated workbook configuration | `26496876` |
| Capability-host polling API | Uses the supported polling contract | `8b260c2d` |
| Effective Foundry shared private links | Reconciles the links used by the selected deployment | `1010ba85` |
| Cross-platform infrastructure tests and Linux runner behavior | Improves consistency of the validation paths | `78e5aa0c`, `661e877d` |
| Wrapped PowerShell CLIXML errors | Handles wrapped error output correctly | `1bd9020e` |

---

## What was already in v1.24 / v1.24.1?

<details>
<summary><strong>Baseline capabilities and the previous roadmap</strong> - what is new, extended or still incomplete</summary>

Do not treat the following as new v1.25 capabilities: MI-only/SP-optional configuration; per-environment SKUs; project delete modes; the original cross-platform wizard; disable-local-auth defaults; standalone AKS; preflight and test infrastructure; token/showback reports and consumption throttling; three-job ADO deployment; BYO Contributor role; Entra group personas; CMEK; private capability hosts; BYO APIM connectivity; Search shared private links; retries; existing service integrations; BYO subnets/ASE; and the original dashboards.

| Promise in the old v1.24 roadmap | Evidence at this v1.25 snapshot |
|---|---|
| GitHub Actions parity | Substantial pipeline/configuration alignment; not universal parity across registered-runtime operations |
| Enhanced dashboards | New monitoring/workbook/token assets and dashboard-only refresh; environment prerequisites still apply |
| Persona re-enablement | Personas/Entra groups were already in the v1.24.1 notes; no separate blanket re-enablement claim |
| Email integration | **Not completed:** showback documentation says email is out of scope and the notification script simulates sending |
| Enhanced security | Concrete scoped-identity, private-networking and read-only-tool improvements; no certification claim |

Report dispatch can start reporting runbooks, and throttle alerts can use Action Group email recipients. Neither is authenticated delivery of cross-charge report attachments. See the [showback runbook][showback] and [notification implementation][email-script].

</details>

> [!WARNING]
> **Report-email delivery is not complete.** Generating a report or sending a throttle alert does not mean cross-charge report attachments are emailed. The MAUI installer is an unsigned preview, and some registered-runtime operations remain unsupported.

---

## Upgrade checklist and compatibility caveats

1. **Choose an explicit approved version/commit.** The reviewed implementation maps `--aifactory-version 125` to `release/v1.25`, the only v1.25 release branch. It was recreated from `main` on 24 October 2026; the audited tip `1bd9020e` remains in `main` history.
2. **Do not assume the defaults became 1.25.** At this snapshot `bootstrap/lib/release_version.py` still has `DEFAULT_VERSION = "124"`; canonical JSON, ADO variables and the GHA environment template still contain minor version `24`. Some Bicep fallback minors are older. Review generated/effective configuration rather than copying an invented version-25 default block.
3. **Preserve version and layout intent.** Legacy create defaults to 124; an existing update normally inherits the saved version and blocks if it cannot resolve it. Registered operations freeze their reviewed branch/commit. Version selection and directory migration are separate operations.
4. **Update matching components together.** Keep launcher, helpers, provider templates, CLI/API and application contracts compatible. A marker-file update alone is insufficient. Replace removed `useAdminVMBuildAgent` with `useSelfHostedBuildAgent`.
5. **Review the plan before execution.** Enforce approved scopes and exclusive-writer governance. Enrollment and configuration receipts do not prove Azure deployment. Stage needs a matching real Dev project resource group; Prod needs Dev or Stage.
6. **Check documented runtime blockers.** Registered catalog documentation retains unsupported common-only deployment, missing GHA atomic dispatch and unsupported shared-remote deployment paths. Do not generalize working legacy paths to every registered/API path.
7. **Validate workload prerequisites.** Confirm private DNS, capacity, identity/RBAC, monitoring sources, storage selection and instrumentation for the selected environment. Package publication and universal live/cloud compatibility are not established merely by the source tree.

The [update guide][update] contains older "defaults to main" wording as well as later compatibility guidance; the version behavior above follows the audited implementation. The MAUI package is unsigned preview software, and ESML v2 requires an intentional API migration.

## Comparison method and audit coverage

<details>
<summary><strong>Source provenance, commit coverage and reproducible comparison</strong></summary>

All **2,662 reachable commit messages**, including their bodies, were reviewed for the exact requested release tip. The commit containing the baseline note revision, `05ebd82b2d08ac69afb63ffc29fb56e7401b3251`, has **2,526** reachable commits; the remaining ancestry delta contains **136 commits** and changes **771 files**.

The baseline-note commit was authored on 6 July but committed on 9 September 2026. Ancestry, not an author-date cutoff, defines the review. Generic `update` commits were inspected through changed paths and relevant diffs; feature claims were checked against committed documentation/code rather than inferred solely from subjects.

The current `release/v1.24` branch includes later backports, so subtracting that branch would misclassify changes. Novelty here is relative to the supplied document, including its patch section. Other branches, local-only `main` commits and uncommitted work are excluded.

Reproduce the history scope without changing branches:

```powershell
git log --format=fuller 1bd9020e009036427763a0f66b2b2449ca38f288
git log --format=fuller 05ebd82b2d08ac69afb63ffc29fb56e7401b3251..1bd9020e009036427763a0f66b2b2449ca38f288
git diff --stat 05ebd82b2d08ac69afb63ffc29fb56e7401b3251 1bd9020e009036427763a0f66b2b2449ca38f288
```

For cumulative main-branch changes versus v1.24 and the smaller post-v1.25 delta, see [ROADMAP_MAIN.md](ROADMAP_MAIN.md).

</details>

<details>
<summary><strong>About the screenshots</strong></summary>

The two desktop screenshots come from the supplied 17 September 2026 demonstration capture set. Its manifest identifies them as actual MAUI captures using fictional sample data. Empty side margins and window chrome were cropped; the remaining figures, labels and sample-data warnings were not altered. The source build is not independently tied to the release commit, so the images illustrate the experience rather than prove exact binary parity. Live-tenant, billing and customer screenshots were not included.

File hashes and transformation details are recorded in [visual provenance](documentation/images/releases/1.25/visual-provenance.json). The release banner is original editorial artwork.

</details>

---

## Post-v1.25 addendum — 8 October 2026

**Current-source update, not a new release or GA announcement.** The 23 September `1bd9020e` release assessment above and the 30 September roadmap snapshot are unchanged. This addendum reviews local accelerator HEAD `9386ccd208ceaf7f754b51f0efbdf7d4cd1d43ed` **plus existing uncommitted work**, and the canonical Factory API source at `732dc7b83d12e23e93b7197113c1f6c7abad0b7d` (Config Wizard v0.47.20). Neither identifies an installed application or deployed service. No remote fetch, deployment or live endpoint validation was performed for this update.

### New interaction and operating capabilities

| Capability | What teams can build on | Source and adoption status |
|---|---|---|
| **AI Factory Agent Chat** | A private, source-grounded assistant with citations, Platform/Project explanations, exact-scope authorization and governed Factory-operation adapters. Human approval remains separate from the model. | Initial source added after v1.25 in `0ccdc0db`; current browser/desktop-host integration and graph enhancements include working-tree changes. The [Agent Chat guide](usecase_code/40-agent-factory/40-aifactory-agent/readme.md) describes embedding the private web UX in ESAIF Agent Chat, not a second native provisioning engine. Current deployment and installed-host compatibility are not established by this review. |
| **Factory MCP** | Standard MCP access to Factory discovery, skills and reviewed operations through existing backend adapters; local stdio and authenticated Streamable HTTP, with caller/scope/tool controls. | Added after v1.25 in `944d4bbd`; current authentication, graph and deployment scaffolding include working-tree changes. The [Factory MCP package](mcp/readme.md) is distinct from the earlier narrow `44-azure-mcp` resource-read example. Its read-only pilot scaffold does not enable general action rollout; model-facing tools cannot grant approval. |
| **Factory CLI, Python SDK and Factory API** | Terminal, Python and language-neutral HTTP integration over the same supported backend operations: prepare, review, confirm and observe. | CLI/SDK/API were already present in the reviewed v1.25 source; later source adds capabilities such as saved-monitoring access. See the [current CLI/SDK guide](environment_setup/azurefactory-cli/readme.md) and [API examples](environment_setup/install_config_wizard/api-usage-examples/readme.md). Matching host capabilities, inputs and approval are required; not every API operation has a dedicated CLI/SDK convenience method. |
| **Shared Factory dual knowledge graph** | Code/dependency structure plus curated architecture notes, queried by both Agent Chat and Factory MCP through the same `DualGraphStore`, with snapshot-bound citations and freshness/coverage warnings. | Opt-in **working-tree implementation, not a released package claim**. Separate exact-scope `graph.read` and corpus authorization are required. Queries do not generate graphs, deploy resources or call embedding/model services. Chat inference is a separate operation. See the [graph contract](documentation/architecture/contracts/dual-graph-lifecycle.md), [Chat integration](usecase_code/40-agent-factory/40-aifactory-agent/readme.md#optional-dual-graph-grounding) and [MCP integration](mcp/readme.md#optional-dual-graph-evidence). |
| **Azure Monitor health models** | Workload health trees for project, common and agent views; infrastructure metrics, Resource Health and optional logs; state propagation, alerts, history and operator triage. Separate ADO/GHA workflows support explicit deployment. | Added after v1.25 in `944d4bbd`; the current multi-model/service redesign includes uncommitted changes. `Microsoft.CloudHealth` uses preview API `2026-09-01-preview`. The [health-model guide](healthmodel/readme.md) records a limited 3 October test deployment, not current universal availability or customer rollout. |
| **Opt-in human-access personas** | Nine explicit team/access roles with scoped permission policies, group bootstrap, reviewed seeding and reconciliation, rather than persona labels alone. | **Unreleased `groups-v1` working-tree feature; `legacy` remains the default.** Adoption needs a reviewed manifest, matching scripts/pipelines, privileged seeding, migration review and live authorization validation. See the existing clarification above and [persona specification](documentation/v2/20-29/25-personas-aifactory.md#opt-in-nine-persona-model-groups-v1). These are access roles, not LLM personalities. |

### Same outcomes do not mean every request starts a pipeline

- **Configure is not deploy.** `factory create` / `project add` prepare configuration; catalog confirmation can save it with `job:null`. Selecting `orchestrator="gha"` does not itself dispatch GitHub Actions. Full bootstrap and runtime execution have separate reviewed entry points and authorization.
- **Cloud execution depends on the supported route.** Deployment stages can dispatch GHA or ADO; bootstrap also has direct setup operations. Current selective project deletion runs through the governed lifecycle worker and direct ARM DELETE, while other deletion paths differ. It is incorrect to promise that all create/delete requests dispatch GHA. Trusted source pins, operation capabilities, scope, retention choices and exact approval still gate execution.
- **Observation is not deployment.** Canonical monitoring reports reduce supplied/sample evidence, saved-report commands read stored observations, and workflow polling observes existing runs. Explicit live usage/cost collection queries Azure directly and can save observations locally. Report/query endpoints may use HTTP POST without changing cloud resources. Dashboard-resource refresh and reporting-job execution are separate explicit operations, not side effects of opening a report.

See [CLI configuration versus runtime](environment_setup/azurefactory-cli/readme.md), [shared API/SDK boundaries](documentation/architecture/contracts/Factory-API-and-SDK.md), [lifecycle route selection](bootstrap/lib/factory_lifecycle.py) and [dashboard-only refresh](documentation/v2/30-39/32-dashboards.md). API credentials, host Azure/provider identity and user approval are separate prerequisites.

### Integration and evidence limits

**Health-model integration is not end-to-end yet.** The package has its own CLI/client and read-only MCP-ready tool definitions. Wiring it into the Factory API, `azurefactory healthmodel`, desktop settings, the Factory MCP registry and the main reviewed project pipelines remains documented follow-up work. MCP service-health probes are not Azure Monitor health models. Missing telemetry or unsupported resources must remain unknown/unmodelled, not inferred healthy. See [health-model limitations](healthmodel/readme.md#16-limitations-and-follow-ups).

**Graph evidence is local static evidence, not live state.** On 8 October, accelerator snapshot `40fc94e3b805461d24f9b7a98d81003f3d0783f4eda570652acbcab1b56b0bb8` passed integrity checks but was **stale** against the checkout: one indexed project-deletion test had changed. Its 7 October snapshot covers 1,648 files and 27 architecture notes, with 23 partial-syntax files, 13,166 unresolved references and 2,936 inferred edges. Current source/tests were inspected for decisive claims; no graph was regenerated. The canonical API graph reported **current** at fingerprint `ad0bfd31a74bd70af5eafe357abc4a1b123971fd6a8361db68f58f46aa084f24`, covering 566 files, with unresolved/dynamic boundaries. The dual-graph ADR remains **proposed**, even where implementation exists.

The component links in this addendum intentionally describe the current checkout, including unpublished work; the original release-reference links remain pinned. Presence of source, offline tests, documentation of a past demonstration or a graph snapshot does not prove that a customer's installed/deployed version contains these changes. No source pins, customer configuration, permissions or cloud resources were changed by this documentation update.

---

**Ready to explore?** [Set up a factory][setup] · [Plan an upgrade][update] · [Build an agent][agents] · [Build an ML workload][models] · [Review what is next](ROADMAP_MAIN.md)

[setup]: https://github.com/jostrm/azure-enterprise-scale-ml/blob/1bd9020e009036427763a0f66b2b2449ca38f288/documentation/v2/20-29/24-end-2-end-setup.md
[update]: https://github.com/jostrm/azure-enterprise-scale-ml/blob/1bd9020e009036427763a0f66b2b2449ca38f288/documentation/v2/20-29/26-update-AIFactory.md
[maui]: https://github.com/jostrm/azure-enterprise-scale-ml/blob/1bd9020e009036427763a0f66b2b2449ca38f288/environment_setup/install_config_wizard/maui/readme.md
[cli-overview]: https://github.com/jostrm/azure-enterprise-scale-ml/blob/1bd9020e009036427763a0f66b2b2449ca38f288/documentation/v2/10-19/17-cli-and-api-and-usage.md
[cli]: https://github.com/jostrm/azure-enterprise-scale-ml/blob/1bd9020e009036427763a0f66b2b2449ca38f288/environment_setup/azurefactory-cli/readme.md
[api]: https://github.com/jostrm/azure-enterprise-scale-ml/blob/1bd9020e009036427763a0f66b2b2449ca38f288/environment_setup/install_config_wizard/api-usage-examples/readme.md
[json]: https://github.com/jostrm/azure-enterprise-scale-ml/blob/1bd9020e009036427763a0f66b2b2449ca38f288/environment_setup/aifactory/bicep/copy_to_local_settings/pipeline-config/readme.md
[agents]: https://github.com/jostrm/azure-enterprise-scale-ml/blob/1bd9020e009036427763a0f66b2b2449ca38f288/usecase_code/40-agent-factory/readme.md
[agent-reference]: https://github.com/jostrm/azure-enterprise-scale-ml/blob/1bd9020e009036427763a0f66b2b2449ca38f288/documentation/v2/30-39/agent-factory.md
[rag]: https://github.com/jostrm/azure-enterprise-scale-ml/blob/1bd9020e009036427763a0f66b2b2449ca38f288/usecase_code/40-agent-factory/45-rag-agent/readme.md
[mcp]: https://github.com/jostrm/azure-enterprise-scale-ml/blob/1bd9020e009036427763a0f66b2b2449ca38f288/usecase_code/40-agent-factory/44-azure-mcp/readme.md
[models]: https://github.com/jostrm/azure-enterprise-scale-ml/blob/1bd9020e009036427763a0f66b2b2449ca38f288/usecase_code/50-ml-model-factory/readme.md
[lake]: https://github.com/jostrm/azure-enterprise-scale-ml/blob/1bd9020e009036427763a0f66b2b2449ca38f288/documentation/v2/30-39/34-datalake-onboard-data.md
[dataops]: https://github.com/jostrm/azure-enterprise-scale-ml/blob/1bd9020e009036427763a0f66b2b2449ca38f288/documentation/v2/30-39/36-dataops.md
[mlops]: https://github.com/jostrm/azure-enterprise-scale-ml/blob/1bd9020e009036427763a0f66b2b2449ca38f288/documentation/v2/30-39/37-mlops.md
[dashboards]: https://github.com/jostrm/azure-enterprise-scale-ml/blob/1bd9020e009036427763a0f66b2b2449ca38f288/documentation/v2/30-39/32-dashboards.md
[usage]: https://github.com/jostrm/azure-enterprise-scale-ml/blob/1bd9020e009036427763a0f66b2b2449ca38f288/environment_setup/aifactory/bicep/copy_to_local_settings/automation/projectteam/foundry-usage/readme.md
[apim]: https://github.com/jostrm/azure-enterprise-scale-ml/blob/1bd9020e009036427763a0f66b2b2449ca38f288/environment_setup/aifactory/bicep/esml-common/ai-gateway/apim/README.md
[kong]: https://github.com/jostrm/azure-enterprise-scale-ml/blob/1bd9020e009036427763a0f66b2b2449ca38f288/environment_setup/aigateway/kong/readme.md
[tutorial]: https://github.com/jostrm/azure-enterprise-scale-ml/blob/1bd9020e009036427763a0f66b2b2449ca38f288/documentation/v2/20-29/28-tutorial-walkthrough.md
[showback]: https://github.com/jostrm/azure-enterprise-scale-ml/blob/1bd9020e009036427763a0f66b2b2449ca38f288/environment_setup/aifactory/bicep/copy_to_local_settings/automation/coreteam/finops/runbooks/showback/RUNBOOK.md
[email-script]: https://github.com/jostrm/azure-enterprise-scale-ml/blob/1bd9020e009036427763a0f66b2b2449ca38f288/environment_setup/aifactory/bicep/scripts/ado/124_send_email_notifications.sh

## Post-v1.25 backport — 5 November 2026: networking mode for Scenario 1

Backported from `main` (`f115b66c`). The legacy create launcher accepts
`AIF_NETWORK_MODE=priv|h|pub` (private default, hybrid, public). Private networking needs a
hub (external, or the factory's own hub with `AIF_SETUP_HUB_ACCESS=true`), so a Standalone
AI Factory without a hub uses `h` or `pub`; the API host lifts the rule with
`AIFACTORY_PRIVATE_NETWORK_REQUIRES_HUB=false`. The registered launcher passes the
full-bootstrap choice to the Factory API as `config.network_mode`; Simple Mode stays private.
The Factory API (pink `31fd1189` or later) owns the rule and detects this source by its
`"priv" "priv h pub"` choice list (feature `public-hybrid-network`).

## Post-v1.25 backport — 5 November 2026: network read-back and COMMON pipeline contract

Backported from `main` (`2b51f962`, `080ab776`). Network-foundation finalization logs a property Azure sets by itself on
a created subnet, NSG or VNet as `read_back_warnings` evidence and continues; differences in written or core network
properties (address ranges, NSG and rules, route table, NAT gateway, service endpoints, network policies, delegations,
peerings, DNS, DDoS) still stop the stage. `infra-common.yml` carries the reviewed COMMON deployment contract
(`AIFACTORY_COMMON_DEPLOYMENT_CONTRACT=1`) that the Factory API's opt-in `common=API-2-Pipelines` route uses.

## Post-v1.25 backport — 6 November 2026: opt-in SecurityControl=Ignore tag for test factories

Backported from `main` (`547048a9`). The bootstrap key `security_control_ignore_tag` (off by default) gives the
common and project resource groups the prerequisites create the tag `SecurityControl=Ignore` at their first write,
the exemption the MCAPS Modify policies check. For test factories only; production factories keep governance.

## Post-v1.25 backport — 6 November 2026: JSON override reaches the workflow's own env names

Backported from `main` (`aca8d18d`). `apply-json-config-overrides.py` also writes a configuration key to every GitHub
Actions env name bound to the matching variable, whatever the case (`use_ad_groups` sets `useAdGroups`, bound to
`vars.USE_AD_GROUPS`), so infra-common.yml's resource-group RBAC assigns the team group as a Group.

## Post-v1.25 backport — 6 November 2026: a Graph read retries once after a 401

Backported from `main` (`3aced095`). The privileged prerequisites' Graph client drops its cached token after a 401 on a
read and sends the read once more, only when the CLI returns a different (renewed) token. A second 401, other failures
and every write still stop the stage (aif-150: the preflight stopped on `graph-request-failed-401`).

## Post-v1.25 backport — 6 November 2026: a Graph CAE challenge says "sign in again"

Backported from `main` (`906f25b8`). A Graph 401 that names a continuous access evaluation challenge
(InteractionRequired, or insufficient_claims in WWW-Authenticate) stops the privileged prerequisites with
`graph-cae-sign-in-required` instead of `graph-request-failed-401`: the Azure CLI keeps its revoked token, so only an
interactive `az login` helps.

## Post-v1.25 backport — 6 November 2026: the seeding Key Vault DNS check runs on Linux runners

Backported from `main` (`e2e72b48`). `prepareSeedingKeyVaultPrivateDns.ps1` waits for the vault's private DNS through
its cross-platform helper on both DNS paths; the zone-group path called the Windows-only `Clear-DnsClientCache` and
`Resolve-DnsName`, so infra-project stopped on a Linux self-hosted runner after creating the zone group (aif-151).

Also backported from `main` (`4f7c1b1d`): the Azure DevOps services job's inline seeding Key Vault DNS
wait (`job-2-genai-services.yaml`, step `02b_az_prepare_seeding_keyvault_private_dns`) resolves through
`System.Net.Dns` too, so it runs on Linux agents.

## Post-v1.25 backport — 21 December 2026: logging retention, hub workspace and diagnostic coverage

Backported from `main` (`ec6ba038`, logging phases 1-5). `logAnalyticsRetentionDays` (default 30, 7-730) sets the
retention of the common and hub workspaces. `enableHubLoggingWorkspace` sends every environment's diagnostics to one
workspace in the hub (external hub: `hubLogAnalyticsWorkspaceId` or ESAF's `la-esaf-hub-<loc>`; own hub: the Dev
common workspace; standalone keeps the per-environment workspace with a warning), checked by the
`61-foundation-logging-preflight` step. `updateDiagnosticSettings` re-points settings on resources that already exist.
New coverage: Azure Monitor Agent on the admin and project VMs (`enableVmMonitoring`, default `true`), AKS Container
Insights (`enableAksContainerInsights`, default `false`), the shared registry (`skipDiagACR`), Logic Apps Consumption and
APIM through the governed gateway configuration (`skipDiagAPIM`). `skipDiagAOAI` and `skipDiagDocIntelligence` now
default to `false`. Guide: `environment_setup/aifactory/bicep/modules/diagnostics/readme.md`.

Upgrade note: with the new defaults the next run adds diagnostic settings to the shared registry, Azure OpenAI and
Document Intelligence and installs the monitoring agent on existing VMs. Set `skipDiagACR`, `skipDiagAOAI`,
`skipDiagDocIntelligence` to `"true"` or `enableVmMonitoring` to `"false"` to keep today's state.

## Post-v1.25 backport — 21 December 2026: AKS load balancer, existing AKS clusters, classic APIM step, Kong ACI

Backported from `main` (`741654a6`, `10fc892f`, and the Kong Log Analytics part of `4963401d`). The `kubernetes`
Standard Load Balancer that AKS creates in its node resource group (outbound type `loadBalancer`) sends health events
and metrics (`enableLoadBalancerDiagnostics`, Bicep, default `true`). With `updateDiagnosticSettings`, an existing AKS
cluster gets its control-plane and load balancer settings without being deployed again. The classic APIM step
(`apimGatewayManagedProvisioning: "false"`) adds `aifactory-apim-diagnostics` with the workspace the common pipeline
resolved, unless `skipDiagAPIM` is `"true"`. Kong on ACI can send its stdout to an existing workspace
(`kongGatewayLogAnalyticsEnabled`, default `false`; the workspace key is a secret variable).

Kong's logs are metadata only, as on `main` (backported from the Kong logging part of `4963401d`): the
`aifactory-finops` plugin replaces `file-log` and writes one JSON line per request (edge request ID, status,
duration, and the correlation ID and project when APIM returns them), and Kong's own access and error logs
are off. With collection on, no client address, path, header or credential reaches the workspace;
`az container logs` no longer shows request lines.

Upgrade note: new AKS clusters and the next AI gateway run with the classic step add these settings. Set
`skipDiagAPIM: "true"` to keep the APIM unchanged.

## Post-v1.25 backport — 2 January 2027: the reviewed project launchers copy `github_host.py`

`GH-update-aifactory-and-run-project.sh` and `ADO-update-aifactory-and-run-project.sh` stopped at start with
`FileNotFoundError: ... github_host.py` in a reviewed project deployment: `project_deployment.py` loads that
file, but the launchers did not copy it to their stable folder. They copy it now, and the reviewed update also
restores and commits `lib/github_host.py` in your repository. Refresh the launchers in your repository root
after you update the accelerator (backported from `c51ae7b5`).
