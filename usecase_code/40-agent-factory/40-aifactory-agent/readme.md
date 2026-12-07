# Enterprise Scale AI Factory Agent

[![ESAF Agent Chat: conversation starters and a captured reply with source references and explicit scope limitations.](images/esaf-agent-chat-banner.png)](images/esaf-agent-chat-banner.png)

*Captured example UI; the reply's catalog count and limitations describe that session, not today's full template inventory. Select the banner to enlarge.*

<details>
<summary>Conceptual RAG flow</summary>

<p align="center">
  <img src="./images/aifactory-agent.gif" alt="Animated RAG flow: indexed documentation is retrieved within the user's access scope to ground the agent's answer" width="720">
</p>

</details>

A versioned Microsoft Foundry prompt agent with Azure AI Search grounding,
backend-enforced scope/authorization, existing Factory API/CLI adapters, and a
private web frontend. Selecting Platform or Project changes explanations, not
permissions. Configuration persistence, agent deployment and Azure provisioning
are distinct operations.

You can also [ask about Azure dashboards and current project costs](#ask-about-azure-dashboards-and-current-project-costs):
the chatbot can retrieve Azure Cost Management analysis for the selected project's
resource group, rather than guessing spend from documentation or resource names.

## Use case template example

### Live Voice Agent Chat

An AI colleague you can talk to or type to in a **web browser**, running in Azure
inside your **Enterprise Scale AI Factory (ESAF) project**. This full-stack
template combines a private **Azure Container Apps** web application,
**Microsoft Foundry**, **Azure AI Search**, and optional **Azure Voice Live** with
your project's private networking and firewall controls. Voice and typed chat
share the same governed backend, project scope, authorization and grounded answers.

**Security configuration:** encryption is a property of the deployed Azure
services. **Double encryption** must be supported, explicitly configured and
verified for each relevant service; it is not an end-to-end guarantee or an
automatic default of this application.

**Teams meeting audio:** the opt-in [attended ACS bridge](#teams-meeting-audio-attended-preview)
joins a real Teams meeting as a visibly named external AI participant, sends
incoming meeting audio through the existing governed voice relay, and publishes
returned speech into the meeting. It requires an authorized operator to keep a
supported browser open. This is separate from ordinary
[browser live voice](#live-voice-optional), a reverse proxy, and the unattended
Graph application-hosted media-bot architecture. The implementation and local
contracts are not evidence of a deployed, audible Teams conversation; live
acceptance remains required.

<table>
<tr>
<td align="center" valign="top" width="50%">
<a href="../../../documentation/v2/20-29/images/26-esaf-agent-chat-voice-light.png"><img src="../../../documentation/v2/20-29/images/26-esaf-agent-chat-voice-light.png" width="480" alt="Live Voice Agent Chat in light appearance, with a grounded answer and source citations"></a><br>
<sub><b>Light appearance:</b> grounded answers, source citations and the active project scope.</sub>
</td>
<td align="center" valign="top" width="50%">
<a href="../../../documentation/v2/20-29/images/26-esaf-agent-chat-voice-purple.png"><img src="../../../documentation/v2/20-29/images/26-esaf-agent-chat-voice-purple.png" width="480" alt="Live Voice Agent Chat with the Purple theme in dark appearance, showing voice controls and conversation starters"></a><br>
<sub><b>Purple theme, dark appearance:</b> voice controls and suggested conversation starters.</sub>
</td>
</tr>
</table>

*Illustrative companion UI screenshots; appearance and enabled features depend on the deployed version and configuration. Select an image to view it at full size.*

See [Private application deployment](#private-application-deployment) and
[Live voice](#live-voice-optional) for setup and prerequisites.

### Deploy ESAF Agent Chat to Azure

[![Deploy ESAF Agent Chat to Azure](../../../portal/agent-chat/deploy-button.svg)](https://portal.azure.com/#blade/Microsoft_Azure_CreateUIDef/CustomDeploymentBlade/uri/https%3A%2F%2Fraw.githubusercontent.com%2Fjostrm%2Fazure-enterprise-scale-ml%2Fmain%2Fportal%2Fagent-chat%2Fazuredeploy.json/uiFormDefinitionUri/https%3A%2F%2Fraw.githubusercontent.com%2Fjostrm%2Fazure-enterprise-scale-ml%2Fmain%2Fportal%2Fagent-chat%2Fform.json)

This preview button deploys the **Foundry agent, knowledge index, private browser chat and live voice**
into an **existing Dev project**. It is separate from the blue Factory infrastructure button:
it does not create a Factory, VM, AI models or an Entra sign-in registration.

Choose your **Deployment VM (existing Linux runner)** and **Dev project number**, then review the
deployment before selecting **Create**. Azure runs the existing deployers on that VM, where they can
reach your private services. It reads the VM's region and attached identities, and reads the project
subscription from its `variables.json`. The VM must already have the prepared checkout, tools, network
access and an identity authorized to deploy into that project.

**You normally do not need to enter paths.** The previous parameter names are now optional, plain-language
fields under **Advanced settings**:

| Field | What it means | Automatic value |
|---|---|---|
| Factory project folder on VM (`consumerRoot`) | Your prepared project repository **on the Linux VM**, not on your PC. It contains project settings and the `azure-enterprise-scale-ml` submodule. | `/opt/esaf/consumer` |
| Prepared Python on VM (`pythonExecutable`) | The Python program inside the operator environment that already has the required packages. | `<project folder>/.venv-agent-operator/bin/python` |
| VM identity override (`managedIdentityClientId`) | Which attached identity deploys the application. No need to copy its ID when selection is unambiguous. | The sole user-assigned identity; otherwise the system identity if there are no user-assigned identities. |

If the VM has **multiple user-assigned identities**, choose the authorized client ID in Advanced settings;
the deployment never guesses or tries identities until one works. You can explicitly enter `system` for
the system identity. Finding an identity does not grant it project permissions. Azure cannot discover an
arbitrary checkout or Python installation from the VM name, so custom locations need the path overrides.
The standard paths must already exist; the button does not download the repository or prepare that environment.

**Create changes Azure and incurs charges**, including knowledge-index embeddings. It waits for the deployment
and private readiness endpoint; then sign in through your approved private network and try text and voice.
See the [runner preparation, permissions and troubleshooting guide](../../../documentation/v2/quickstarts/04-first-agent-chat.md#deploy-agent-chat-from-the-azure-portal)
before the first run. Do not run this deployment concurrently with a project pipeline.

## Boundaries

- Use existing Foundry, Search, project data storage and internal Container Apps
  resources. No separate Factory API host is required to deploy this solution.
- The existing Factory HTTP API is required **only** for Factory operations that
  use it. Its clients are real `AzureFactoryClient` / `azurefactory` integrations,
  not another provisioning engine. An unavailable endpoint is reported as a
  blocker, never mocked into success.
- The initial deployment enables one explicit DEV scope. No subscription-wide
  write, arbitrary shell or audience-based elevation. Factory actions stay
  disabled until their dedicated grants and reviewed server-side targets exist.
- The application managed identity has no Azure Contributor or Owner grant.
  Search read and Foundry inference use their supported service-level roles.
  Dedicated agent-endpoint invocation uses **Foundry Agent Consumer** on only
  the configured agent. The OpenAI inference role alone cannot invoke a
  Foundry agent. No Foundry User/Owner or agent/model management grant is
  needed for this endpoint;
  application scope filters and user grants remain mandatory.
- The private network and existing service tiers are not changed. The shared
  Container Apps environment references a common-group subnet; this deployment
  does not modify it or its DNS.
- A dedicated Entra registration or an approved existing one is needed for web
  sign-in. Unconfigured sign-in fails closed. Operator CLI questions use the
  actual signed-in user's object ID and the same configured authorization.
- Live voice (Azure Voice Live) is optional and off by default. It adds speech in
  and out only: authorization, scope, retrieval, tools and citations still come
  from the same governed backend (see [Live voice](#live-voice-optional)).

## Prerequisites

Use **Python 3.12**, PowerShell and Azure CLI for this application. Its deployment
bundle targets Python 3.12/Linux wheels; it has a separate dependency lock from
the parent Agent Factory operator, which uses Python 3.13. Do not share their
virtual environments or install the parent `requirements.txt` here.
If these tools are missing, use the
[installation links in the parent guide](../readme.md#prerequisites), selecting
Python **3.12** for this application. The optional infrastructure deployment
also needs Azure CLI's Bicep support and an existing internal Container Apps
environment; neither is needed just to display CLI help.

Before a live run, have an existing Foundry project with compatible chat and
embedding deployments, Azure AI Search with the configured semantic/vector
capabilities, project data Blob Storage, and private DNS/network access to those
services. Connect the approved VPN when running from a workstation. Your
operator needs the relevant agent-management and ingestion data-plane
permissions; the runtime identity has the narrower roles described above.
No command below creates a whole AI Factory.

Use a full purple checkout for the local repository corpus and
`environment_setup\azurefactory-cli` adapter. In a consumer copy, point
`knowledge.repository_root` and `workloads.repository_root` at the actual
approved purple checkout/submodule and adjust the CLI install path below.
Do not assume the consumer repository has the same source layout.
Package installation requires access to your approved package feed.
Node.js/npm is not required to run the checked-in, vendored browser assets.

For operator questions, `auth.grants` must contain your actual Entra object ID
and allowed scope/permissions. Web use additionally requires configured Entra
browser sign-in and an exact approved redirect URI; a running HTTP server is
not an authentication setup. The Factory API is optional for documentation-only
questions, but required for tools that call it. Keep Factory writes disabled
until their separate grants, profiles and approvals are ready.

## How to set up the Python environment

All Azure identifiers, endpoints, model deployment, Search/storage choices,
Factory API URL, project scopes, users and corpus paths live in configuration,
not application code. `config.example.json` contains the initial target and no
credentials. It contains example resource IDs and user grants, **not a portable
configuration for your tenant**. Copy it to `config.local.json`, which is ignored
by Git, only if that file does not already exist.

```powershell
Set-Location "C:\code\code_py_25\003_aifactory_sub\azure-enterprise-scale-ml\usecase_code\40-agent-factory\40-aifactory-agent"
py -3.12 --version
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.lock.txt
.\.venv\Scripts\python.exe -m pip install -e ..\..\..\environment_setup\azurefactory-cli
if (-not (Test-Path .\config.local.json)) {
    Copy-Item .\config.example.json .\config.local.json
}
.\.venv\Scripts\python.exe -m aifactory_agent --help
```

Change the checkout path for your machine. Create the environment once; reuse
the explicit interpreter in later terminals without activation or global Python
changes. If `.venv` already uses a different Python, use a new environment name
and adjust the examples rather than replacing existing work.

Use `credential: "cli"` only for operator deployment. Cached Azure sign-in must
belong to the configured tenant. Production configuration is generated with
`managed_identity`, never user token caches or CLI passwords. No automatic
interactive login, subscription switching, secret fallback or device-code login.

For another tenant/subscription, replace configuration values and supply existing
private service resources. Paths resolve relative to the configuration file.
The packaged cloud snapshot uses a Linux-native repository path automatically.

## How to run the code

All commands here run from **this `40-aifactory-agent` folder**, not its parent.
Use this folder's `.venv` and `config.local.json`; the parent's
`agent_factory --config` schema and `--apply` convention do not apply.

1. Edit `config.local.json` for your existing services, repository paths, scope
   keys and user grants. Keep `azure.credential` set to `cli` for operator work.
   Use cached Azure CLI sign-in; only if missing, run
   `az login --tenant "<your-configured-tenant-id>"` with browser sign-in.
2. On a **new** target, review and authorize the two writes below: `deploy-agent`
   creates/reuses the owned Foundry agent version; `ingest` creates/reconciles
   the owned retrieval resources, embeds documents and updates the manifest.
   These commands act immediately; there is **no `--apply` flag**. Skip them
   when simply returning to an already prepared deployment.

```powershell
.\.venv\Scripts\python.exe -m aifactory_agent --config config.local.json deploy-agent
.\.venv\Scripts\python.exe -m aifactory_agent --config config.local.json ingest
```

3. Read the knowledge status, then ask an operator question. Replace
   `project001-dev` with a scope key you are granted in your configuration.
   `ask` makes billed model/retrieval calls; it is not an offline demo.

```powershell
.\.venv\Scripts\python.exe -m aifactory_agent --config config.local.json knowledge-status
.\.venv\Scripts\python.exe -m aifactory_agent --config config.local.json ask `
  --scope project001-dev --audience project `
  --question "How can a project team start using Foundry agents in an existing AI Factory?"
```

Expect JSON command results and an evidence-grounded answer with citations.
A corpus without a verified complete committed snapshot, a missing grant or an
unreachable endpoint is a setup blocker, not permission to disable authentication
or enable public networking. A failed or stale refresh can use the last verified
successful snapshot with an explicit dated freshness warning.
Changing `--audience` adjusts explanations, not authorization.

4. For a local development server process, start the command below. `serve`
   listens on **all interfaces** (`0.0.0.0`); use an approved development
   host/firewall, do not expose it publicly, and stop it with Ctrl+C.
   `http://localhost:8080/health/live` can check process liveness. Authenticated
   browser use needs a separately approved origin/redirect; the provided
   browser-registration helper accepts only an HTTPS root URL on port 443,
   not this HTTP development address. Follow
   [Private application deployment](#private-application-deployment) for the
   private Azure web application.

```powershell
.\.venv\Scripts\python.exe -m aifactory_agent --config config.local.json serve --port 8080
```

`/health/live` confirms the process is alive. `/health/ready` also checks
prerequisites; neither is a substitute for successful sign-in and a grounded
question. Return visits normally need only the same environment/configuration
and `ask` or `serve`, not another agent or infrastructure deployment.

## Model and agent

The initial Azure catalog advertised `gpt-6.1-sol`, version `2026-09-29`, with
Agents v2 and Responses support in Sweden Central. The initial deployment is
`aifactory-agent-gpt-6-1-sol`, EU `DataZoneStandard`, capacity 10. Verify catalog,
quota, capabilities and project compatibility again for a different target.
Do not replace an unavailable requested model without approval.

```powershell
.\.venv\Scripts\python.exe -m aifactory_agent --config config.local.json deploy-agent
```

For a normal project pipeline, set `enableFactoryChatAgent: "true"` in ADO
`variables.yaml` or `ENABLE_FACTORY_CHAT_AGENT="true"` in the GHA environment
template. The late Foundry phase discovers the selected project's existing
AIServices account, project endpoint and succeeded `modelGPTXName` deployment,
then creates or versions the owned `enterprise-scale-ai-factory` prompt Agent.
The flag defaults to false, never deletes an Agent, and refuses to overwrite an
Agent with the same name that is not owned by this implementation. This step
creates the Foundry Agent resource; hosting the private browser/MAUI chat backend
and its knowledge refresh remains a separate application deployment.

The name is ownership-checked. A changed definition creates a new agent version;
an identical definition reuses the existing version. Set `agent_version` to pin
invocations or roll back. Foundry instructions and function definitions are in
`aifactory_agent\foundry.py`. The backend executes client-side functions; creating
an agent alone does not host those functions in the Foundry portal.

For consumption-only application hosting, set
`agent_invocation: "agent_endpoint"` in the local deployment configuration.
The injected gateway uses the SDK's dedicated endpoint for `agent_name` and
does not send a second agent reference or request agent-definition reads.
This SDK surface requires explicit preview opt-in; no credentials, endpoint,
or model are substituted if it fails. The existing endpoint's version selector
controls routing and is never changed by an invocation.

`project_reference` remains the default for compatibility with operator
workflows. It supports `agent_version` in the Responses reference.
`agent_endpoint` rejects an `agent_version` override instead of silently
ignoring it; configure endpoint routing separately through an approved
operator change when pinning is required.

Changing invocation mode does not remove old Azure role assignments in an
incremental deployment. Review and explicitly remove only superseded owned
assignments. The configured agent endpoint uses a single-agent Consumer
assignment, not a project-wide management role; client-side tool grants and
signed operation approvals are still independently enforced.

## Grounding, refresh and citations

```powershell
.\.venv\Scripts\python.exe -m aifactory_agent --config config.local.json ingest
.\.venv\Scripts\python.exe -m aifactory_agent --config config.local.json knowledge-status
```

The initial corpus includes the setup/ITSM guides, Foundry examples, substantive
ML documentation, API/CLI references and **all** `RELEASE_*.md` files, including
future files. The original `30-machine-learning` directory has only an empty
README; that is a source coverage gap, not machine-learning evidence.

Inclusion/exclusion rules are configurable. Credentials/environment files,
dependencies, generated output, tests/evaluations and unrelated formats are
excluded. Fenced commands, heading context and source lines are retained.
Chunks carry source path/type, headings, content hash, version/release metadata,
scope access and citations. Release notes remain historical information.

Changed refreshes build a complete isolated Search generation named
`<configured-index-prefix>-g-<snapshot-id>` without mutating the serving index.
Upload acknowledgments are not immediate search visibility: refresh waits up to
60 seconds under the renewing manifest lease for count, document fingerprints,
schema, ownership and scope checks to pass. Only then does an atomic Blob
manifest update promote the generation. Each answer pins its retrieval and
knowledge-status tools to that same snapshot.

Blocked, failed, in-progress or stale refreshes leave the last complete successful
snapshot available for text and voice, with its committed timestamp and an
explicit freshness warning. Status reports `availability: last_successful`
separately from `refresh_status`; this is not a claim of fresh or live deployed
evidence. Missing, corrupt, foreign-owned or unreconciled snapshots remain
unavailable. A complete legacy index can serve fallback after verification, but
an old pending in-place mutation cannot. The ingestion CLI exits nonzero when
refresh does not finish ready even if fallback remains available.

Creating generations requires separately approved index-definition write
permission for the refresh operator/identity (for example, Search Service
Contributor scoped to the configured Search service), in addition to document
write permission. The application stays read-only. No permission is granted
automatically. Unchanged verified refreshes reuse their index without creation.
Generations, including failed stages, are retained; refresh never automatically
deletes indexes or changes service capacity. Operators must separately approve
capacity/retention maintenance, preserve the serving and still-pinned
generations, and verify ownership before any cleanup. Quota exhaustion fails
refresh explicitly without disabling the verified last-successful snapshot.
`deleted_count` describes sources omitted from the new generation, not deletion
from retained indexes.

Refreshing an immutable cloud source snapshot does not fetch newer repository
content: package/deploy an updated approved snapshot first, then refresh it.

Hybrid text/vector retrieval uses configured semantic reranking. The initial
Search service has free semantic ranking; its quota is shared. Errors are
surfaced, not silently downgraded. Approve a service change separately if a larger
semantic quota or Search tier is needed.

Documentation is intended behavior. Authenticated SDK/API observations are live
state. Installed factory version is explicitly unknown until authoritative
environment evidence establishes it; repository HEAD or newest release notes are
not installation evidence.

### Optional dual-graph grounding

Search providers keep the existing `KnowledgePort` contract. The separate,
optional `DualGraphPort` is injected through `AgentDependencies.dual_graph_factory`
and `AgentServices.dual_graph()`. Chat's scoped `GraphQueryService` and MCP's local
authorization adapter use the same `DualGraphStore` query core. Neither starts
Graphify or contacts an embedding/model service for graph queries.
Existing three-argument custom conversation factories remain compatible; new
`graph_conversation_factory` factories receive the graph port as a fourth argument.

Opt in explicitly in the deployment configuration (paths are relative to that
configuration file):

```json
"dual_graph": {
  "snapshot_root": "../../../meta/graphify",
  "expected_snapshot_id": "<reviewed 64-character lowercase SHA-256 snapshot ID>",
  "allowed_scopes": ["project001-dev"],
  "allow_source_access": false
}
```

Omit `expected_snapshot_id` only for local, unpinned exploration. `dual_graph` is
absent by default; examples do **not** grant graph access. Add `graph.read` to a
reviewed caller's exact-scope grant separately. Neither `factory.read` nor
`knowledge.read` implies it. Authorization and the configured scope allowlist are
checked before opening snapshot files. Source-checkout access is separately
opt-in; false means only the snapshot is read, never the workstation checkout.

Substantive code, architecture, pipeline and dependency questions request both
structural and architecture context **before** model inference, while preserving
Search documents. Greetings, health commands and unrelated questions perform no
additional graph query. Missing, unauthorized, stale or unverified graph context
is explicitly degraded; existing authorized Search and Factory operations remain
available. Graph output, notes and frontmatter are untrusted evidence, not policy.
Read-only `graph_query` supports bounded traversal and architecture lookup, not
generation, arbitrary paths, shell commands, approval or writes.

Search citations retain `[S1]` IDs; structural `[G1]` and architecture `[A1]` IDs
are separate and tied to the snapshot. The UI displays snapshot provenance and
warnings. A snapshot ID, source revision/dirty state and live Azure observations
are different facts: none establishes the current deployed version.

Packaging requires `expected_snapshot_id`. A moving `meta/graphify` root must
pass complete integrity **and** source-freshness checks. An explicitly pinned
`snapshots/<id>` directory is a known immutable input and does not require a
checkout. Only captured, verified manifest/graph/note bytes enter the bundle;
cloud configuration points to the immutable Linux snapshot directory and
disables checkout access. No moving branch is cloned or generated at startup.
Graph snapshots and developer test/evaluation material are hard-excluded from
Search ingestion and corpus packaging even under broad documentation includes.

## Operator questions

```powershell
.\.venv\Scripts\python.exe -m aifactory_agent --config config.local.json ask `
  --scope project001-dev --audience platform `
  --question "Does saving configuration deploy resources, and how does Full bootstrap differ?"

.\.venv\Scripts\python.exe -m aifactory_agent --config config.local.json ask `
  --scope project001-dev --audience project `
  --question "How can a project team start using Foundry agents in an existing AI Factory?"
```

Both commands use the persisted Foundry agent and real Search retrieval. Model
answers must cite supplied evidence. Tool calls are bounded, errors propagate,
and inference/writes are not blindly retried.

## Ask about Azure dashboards and current project costs

Use the AI Factory chatbot to ask about the information behind Azure dashboards,
including **Cost Analysis for the currently selected project's resource group**.
For example, select the authorized `project001-dev` scope in the chat application
and ask:

> What is the current Azure running cost for the currently selected project001 in the current AI Factory?

For this question, "current running cost" means **actual month-to-date (MTD)
charges**, alongside Azure's separate **full-month forecast**. It is not an
instantaneous hourly burn rate or an idle-cost estimate. A successful cost-tool
response supplies the selected subscription/resource group, billing period,
actual totals and breakdown by Azure service, forecast, currency and observation
time for the agent to explain. No example monetary amounts are invented here.

The scope selected in **chat** is authoritative: confirm its factory, project
and environment before asking. `project001` alone is not a globally unique
resource-group name, and naming another project in the question does not change
scope or grant access. The operator CLI uses the same scoped conversation:

```powershell
.\.venv\Scripts\python.exe -m aifactory_agent --config config.local.json ask `
  --scope project001-dev --audience project `
  --question "What is the current Azure running cost for the currently selected project001 in the current AI Factory?"
```

Chat summarizes the returned cost analysis; it does **not** scrape, embed or
automatically open the Azure Portal Cost Analysis blade. For a direct structured
report without model tool selection, use
`/get-monthly-forecasted-project-estimated-azure-cost` in the authenticated
**Factory actions and cost monitoring** panel and supply the exact project
resource-group name. The original `monthtly` spelling remains supported.

### How the agent knows: scope, tools and live Azure calls

1. **Authenticate and resolve the selection.** `POST /api/chat` carries the
   question, `scope_key` and audience. The backend validates the caller and
   `knowledge.read`, checks knowledge readiness and retrieves documentation.
   `Conversation.answer()` supplies the server-configured `active_scope` to the
   Foundry agent, including the factory/project/environment, subscription and
   resource group. Search and optional dual-graph evidence explain the Factory;
   neither contains authoritative current billing.
2. **Request the read-only cost tool.** The Foundry agent can issue
   `cost_monthly_project_forecast` with
   `{"resource_group": "<resource-group-from-active_scope>"}`.
   `FactoryTools.descriptors()` exposes cost tools only for callers with both
   `factory.read` and `cost.read`. The conversation intersects canonical tools
   with those descriptors, validates arguments, rechecks authorization and
   dispatches through `FactoryTools.execute()` to `CostSkills.execute()`.
3. **Enforce the target and obtain an ARM token.** `CostSkills` checks the same
   exact-scope grants and rejects a project resource group different from the
   configured selection. The subscription is server-selected, not a model
   argument. The backend uses `ManagedIdentityCredential` in the hosted app
   (or configured `AzureCliCredential` for operator use) to request
   `https://management.azure.com/.default`. The browser/model does not receive
   that token.
4. **Read Azure Cost Management now.** `CostSkills._execute()` calls
   `_billing()` twice: once for actual MTD charges and once for Azure's
   full-month forecast, using the resource-group-scoped endpoints below.
   These are read-only analytics requests even though the HTTP method is POST.
   This path calls ARM directly; it does not require a separate Factory HTTP
   API, scrape dashboard tiles, run arbitrary shell commands or refresh Search.
5. **Explain the returned evidence.** The backend returns `actual_mtd` and
   `azure_forecast_full_month` as a `function_call_output` to the Foundry agent.
   The agent then composes the chat answer. Tool calls are bounded and audited;
   the chat response records their names in `tool_activity`. Documentation
   citations support the explanation, not the live monetary amounts: those
   come from the Azure tool response and its reported scope/time/currency.

The two Azure requests are:

```http
POST https://management.azure.com/subscriptions/{subscriptionId}/resourceGroups/{resourceGroup}/providers/Microsoft.CostManagement/query?api-version=2025-03-01
POST https://management.azure.com/subscriptions/{subscriptionId}/resourceGroups/{resourceGroup}/providers/Microsoft.CostManagement/forecast?api-version=2025-03-01
```

Both send `type: "ActualCost"`, `timeframe: "Custom"`, daily granularity and
`Sum(Cost)`. The actual query covers the UTC calendar-month start through the
observation time and groups by `ServiceName`. The forecast covers the whole UTC
calendar month with `includeActualCost: true` and
`includeFreshPartialCost: false`. Its total already includes its actual-cost
component: **do not add the independent MTD total again**. Amounts are retained
as decimal strings per returned billing currency, with no currency conversion.

The panel is an alternative entry point into the same cost adapter:
`POST /api/skills/get-monthly-forecasted-project-estimated-azure-cost/run` with
`{"scope_key": "project001-dev", "arguments": {"resource_group": "<selected-project-rg>"}}`.
It returns the structured report directly, without the Foundry answer loop.

### What "real time" means, and what it does not

**The Azure API is queried on demand; Azure billing is not instantaneous.**
`observed_at` records when the backend made the observation, not when every
resource last incurred a charge. Open-period charges can arrive late. The
forecast report includes `actual_cutoff_by_currency` and
`actual_data_lag_days_by_currency`, based on Azure's posted `CostStatus` rows.
Forecast rows after that cutoff can therefore include dates before the query
time. The agent does not extrapolate its own forecast or treat missing data as
zero spend.

Compare with Portal Cost Analysis using the same resource group, **Actual cost**
basis, period and currency; a differently filtered dashboard need not match.
This is the selected resource group's cost, not the whole factory or all shared
dependencies. Other cost questions use distinct tools:

| Question | Backend tool | Evidence and boundary |
| --- | --- | --- |
| Current project spend and monthly outlook | `cost_monthly_project_forecast` | Azure actual MTD and Azure full-month forecast for the exact selected project RG. |
| Default project's idle baseline | `cost_default_project_idle` | Pinned canonical default `variables.json` plus Azure Retail Prices, separately compared with actual MTD; not the project's applied settings or measured inactivity. |
| Common/shared RG idle baseline and spend | `cost_common_idle` | ARM resource inventory and Azure Retail Prices, separately compared with actual MTD; requires an explicit `costs.common_resource_groups` allowlist entry for this scope. |

The execution identity needs appropriate Azure Cost Management read access
(for example, **Cost Management Reader** at the approved scope); resource
inventory reads also need resource Reader access. These Azure permissions do
not replace the application's per-user scope grants. Selecting Platform view,
having a dashboard link or enabling the chatbot does not grant billing access.
Azure denials, insufficient billing/forecast history, invalid responses and
incomplete pagination are surfaced as unavailable, never replaced with invented
totals. The current monthly tool requires both actual and forecast data to
produce its combined report.

Questions about other dashboard measures, such as token usage, latency or
resource health, require corresponding authorized live tools; these cost tools
do not read every dashboard tile. A deployed agent definition and backend that
include the tools, valid sign-in/grants, service connectivity and normal chat
knowledge readiness are prerequisites. This documentation describes source
behavior, not proof that a particular deployed app has those prerequisites.

Implementation: [canonical tool definitions](../agent_factory/factory_chat_agent.py),
[conversation and tool loop](aifactory_agent/foundry.py),
[authorized tool dispatch](aifactory_agent/tools.py),
[Azure cost adapter](aifactory_agent/costs.py), and
[HTTP entry points](aifactory_agent/web.py). The
[cost contract tests](tests/test_costs.py) cover scope enforcement, billing lag,
currency separation, forecast double-counting and unavailable data.

## Private application deployment

The bare application URL `/` opens **Enterprise Scale Azure Factory Agent** in
the three-panel companion layout by default. No `layout=companion` query is
required (existing links still work). The same-origin loader works over HTTPS
and loopback HTTP; embedded host integration remains HTTPS-only. An incompatible
page keeps its original controls, and `?layout=legacy` is an explicit fallback.

The left panel contains New conversation, audio, Azure/VPN information and
**Theme**/**Appearance**. Conversation and composer occupy the center. The right
panel contains **Behind the answer**, tool activity and live speech transcript,
with **View** and **Actions** at the bottom. Existing forms, handlers, permissions
and confirmations are preserved; the layout does not acquire tokens or start
the microphone. The app-only browser launcher is not duplicated in a browser.

Themes are **Gray**, **Purple** (purple accents on neutral gray surfaces), and
**Blue / Yellow** (navy Dark or pale blue-gray Light surfaces with a yellow
footer). Purple ESAF is removed. Appearance respects the system unless
`?scoutTheme=light|dark` is supplied. Existing `palette=gray-blue|purple`
fragment and `scoutPalette`/host-message contracts remain unchanged; Blue / Yellow
is presentation-only and retained as `companionTheme=blue-yellow`. Old
`companionTheme=purple-accent` links migrate to Purple. Error red remains reserved
for errors, not normal action buttons.

The thinking line is indeterminate, with a reduced-motion alternative. Current
question and latest answer have local thumbs up/down, plain-text copy, and
confirmed display-only deletion; these do not write feedback to a service or
delete server operation history. The `esaif-maui-layout*` files are bundled in
`aifactory_agent/static` for normal deployments, not injected by a development
browser. They mirror the Config Wizard presentation resources; synchronize them
with its `tools\Export-AgentChatPresentation.ps1` when changing the shared UX.

Answers render Markdown headings, emphasis, nested lists, tables, blockquotes
and code, with evidence markers linked to the corresponding source entries.
The renderer uses constructor-injected parsing and DOM dependencies and builds
allowed DOM nodes, never model-supplied HTML. Unsafe links are nonclickable;
images are alt text only, so answers cannot trigger remote image requests.
Action popups, typed deletion phrases and backend authorization are unchanged.

The Markdown browser parser is pinned in `package-lock.json` and vendored
with its MIT license and SHA-256 metadata under `static\vendor`. Runtime
requests load only same-origin assets; no CDN or startup package install is
needed. When upgrading the parser, verify the lockfile archive integrity and
update the vendored build/metadata together before packaging.

Infrastructure definitions are `infra\identity.bicep` and
`infra\application.bicep`. The latter creates a new application in the existing
internal environment. It does not configure public networking or a new registry.

The digest-pinned Microsoft Azure CLI image downloads an integrity-pinned code
bundle from the task-owned private Blob container using its managed identity.
Dependencies are installed **offline** from locked Linux wheels. No code is
downloaded from GitHub or dependencies from package feeds during startup.
This source-bundle approach avoids creating a public registry or changing a
shared private registry/network. Treat the bundle as executable deployment
content and protect its container and deployment permissions.

```powershell
.\.venv\Scripts\python.exe -m pip download --dest .build\wheels `
  --platform manylinux2014_x86_64 --platform manylinux_2_28_x86_64 `
  --python-version 312 --implementation cp --abi cp312 --only-binary ":all:" `
  -r requirements.lock.txt pip==25.3

# Privileged bootstrap plan (creates identities, scoped RBAC and app/job attachments):
.\.venv\Scripts\python.exe deploy.py --config config.local.json `
  --environment aif-mcp-project001-dev-env --mode bootstrap

# Authorized deployment identity only, after approval of the scope and grants:
.\.venv\Scripts\python.exe deploy.py --config config.local.json `
  --environment aif-mcp-project001-dev-env --mode bootstrap --apply

# Later, using the ordinary project updater's own authorized context:
.\.venv\Scripts\python.exe deploy.py --config config.local.json `
  --environment aif-mcp-project001-dev-env --mode update
.\.venv\Scripts\python.exe deploy.py --config config.local.json `
  --environment aif-mcp-project001-dev-env --mode update --apply
```

`bootstrap` is the explicit privileged initial/full deployment, including the
refresh job and its separate identity. `full` (also the backwards-compatible
default) retains that behavior; it is **not** a project-user update path.
A precreated identity alone is insufficient: full deployment still creates
role assignments and submits identity attachments.

`update` reads the exact owned app, refresh job and named identities, checks the
tenant, attached client/principal IDs, internal environment and existing required
scoped roles, then patches only workload templates, schedule/scale and bundle
tags. It submits **no** identity, role-assignment or identity-attachment writes,
never invokes the identity/application/refresh Bicep templates, and verifies the
persisted update. Use the same `--app-name`, `--identity-name`,
`--refresh-job-name` and `--refresh-identity-name` overrides used at bootstrap.
Missing grants/resources or mismatched identities stop the update; they are not
silently repaired. Enabling voice or changing the approved service targets may
require an authorized bootstrap to establish their roles first.

The updater still needs workload write and metadata-read permissions, private
connectivity and **separately approved Blob write access to the configured bundle
container**. Resource-management rights are not data rights. `groups-v1` managed
identity/access-administration exclusions remain deliberate; do not grant
blanket Managed Identity Contributor or RBAC Administrator to make updates work.
Web Entra registration, ACS prerequisites and consent remain explicit external
administrative operations. This command never creates those Entra permissions.

Application resources are tagged `managed-by: enterprise-scale-ai-factory-agent`.
The bootstrap needs Blob-role propagation and private DNS. The startup probe
allows bounded initialization time. `/health/live` means process alive;
`/health/ready` includes prerequisites and must not be interpreted as operational
readiness while sign-in or knowledge is blocked.

## Teams meeting audio (attended preview)

**Status (2026-11-20): bidirectional meeting audio demonstrated in the authorized
Spider project001 development test.** The visibly admitted ACS participant
received non-silent Teams audio, the existing private project001 backend returned
an authoritative answer, and a participant confirmed hearing its speech clearly
inside Teams. No audio or transcript was retained as evidence.

This is not full lifecycle or production acceptance. The test also exposed an
authorization-denied turn that ended the session, exact SDK origins absent from
the initial CSP, and delayed local self-monitoring. The participant confirmed
that local-speaker suppression removed the delayed copy of their voice.
The initial half-duplex configuration also blocked spoken interruption and the
inherited delegated answer chain added substantial response latency. Natural full-duplex
barge-in, all lifecycle negative cases and managed Voice Agent hosted-conversation-
engine integration are not established by this successful audio loop.
Mock tests, deployment health and generated PCM remain insufficient evidence
without actual remote playback confirmation.

The transport follows the
[Microsoft ACS meeting delegate sample](https://github.com/Azure-Samples/voicelive-webapp/tree/main/samples/teams-meeting-delegate):

```text
Teams meeting (visible external AI participant)
    <-> ACS Calling SDK in attended Edge/Chrome
    <-> authenticated private ESAF /api/voice/ws
    <-> existing Voice Live + Conversation.answer/prepare
    <-> existing exact-scope knowledge, grants and grounding
```

Only the remote Teams stream enters the relay. The outgoing `LocalAudioStream`
contains generated audio, never the operator's microphone. No public reverse
proxy, Windows media VM, Graph calling application permission, Teams-native bot
registration, or Teams app package is required for this external ACS participant
route. It is **not** an unattended bot: closing the tab, losing the connection,
changing account/scope, or expiry ends the session. A Teams app manifest alone
would not add media functionality.

The [Voice Agent community hub](https://github.com/microsoft/voice-agent) also
describes delegation, inline subagents and a hosted conversation engine. Those
are different voice orchestration options, not Teams transports. This bridge
reuses the existing ESAF voice orchestration; it does **not** deploy or prove the
new managed Voice Agent hosted-conversation-engine feature. That separate PG
experiment needs a compatible hosted adapter, supported private connectivity,
authenticated session binding and an enabled regional
[`voice_conversation_engine:1.0.0` route](https://learn.microsoft.com/azure/foundry/how-to/voice-first-with-hosted-agent).
An arbitrary private HTTP endpoint cannot replace that protocol.

### Prerequisites and authorization

- An existing private Agent Chat deployment with working browser sign-in,
  grounding, approved knowledge and enabled Voice Live. Ordinary chat remains
  unchanged when `teams_meetings.enabled` is false.
- A separately approved Azure Communication Services resource. Its trusted token
  broker is the existing runtime managed identity; no connection string, key or
  Foundry credential is sent to the browser. The browser receives a short-lived
  ACS VoIP token, which is **not** itself meeting-bound.
- A dedicated work/school Teams test meeting, explicitly approved meeting link,
  informed consenting participants, and an organizer who controls admission.
  The organizer's policy must allow ACS/anonymous participation and audio.
  Do not disable tenant protections, E2EE, lobby rules or other policies silently.
- A small, controlled roster in one explicitly approved meeting tenant: at most 32 approved remote users, one
  endpoint each. Anonymous, PSTN, room/shared-device, other bots, unknown
  identities, incomplete rosters and unapproved users are rejected.
- By default the meeting and backend share a tenant, and every allowed listener
  must already have the exact scope's `knowledge.read` grant. The application
  rechecks those grants. An explicitly approved external audience instead needs
  the meeting-only disclosure policy described below. A roster ID or a spoken name is
  not an authenticated user token; this attended pilot relies additionally on
  organizer-controlled admission in the approved meeting tenant and an explicitly meeting-safe
  knowledge scope. It is not a general confidential multi-tenant meeting solution.

For a meeting in another tenant, set both `meeting_tenant_id` to its independently
verified tenant ID and `external_audience_disclosure_approved: true` in that exact
meeting policy. The operator must explicitly approve the entire readable scope
for the exact verified Teams object IDs in `allowed_participant_object_ids`.
This is permission to hear answers in this one meeting, **not** an application
grant, guest invitation, tenant-wide permission, or Azure role. Do not copy
foreign object IDs into the backend tenant's `auth.grants` or invent guest mappings.
The host still authenticates to the backend and retains its existing exact-scope
grant; meeting tools remain knowledge-only. Tenant, audience-list or approval
changes invalidate active sessions, including voice resets. Without this explicit
opt-in, cross-tenant disclosure is denied. Long join links must contain matching
tenant context; short links are bound to the exact operator-approved policy.

The meeting principal has only `knowledge.read` for the one approved scope.
Factory, costs, graph and write capabilities are excluded even when the host
has broader permissions. Neither the voice model nor a participant can approve
Factory changes. `meeting_safe_knowledge` explicitly approves **all knowledge
readable in that scope** for this meeting, not merely a harmless example question.
Do not set it for an unrestricted project corpus containing private material.

**Admission race:** Teams roster notifications cannot recall audio already sent.
Pause/leave **before** admitting anyone new. Any observed participant, endpoint
or count uncertainty immediately closes processing/output and leaves; rejoining
requires explicit approval again. This is not an atomic pre-admission guarantee.

### Configuration and deployment

Merge an explicitly reviewed block into the existing application configuration:

```json
{
  "teams_meetings": {
    "enabled": true,
    "voice_mode": "inherit",
    "full_duplex": false,
    "acs_endpoint": "https://<acs-resource>.communication.azure.com",
    "allowed_host_object_ids": ["<authenticated-operator-object-id>"],
    "connect_origins": [
      "https://<reviewed-acs-signaling-host>",
      "wss://<reviewed-acs-signaling-host>"
    ],
    "policies": [{
      "id": "approved-synthetic-test",
      "scope_key": "project001-dev",
      "meeting_url": "<exact-approved-https-Teams-meeting-link>",
      "meeting_tenant_id": null,
      "external_audience_disclosure_approved": false,
      "meeting_safe_knowledge": true,
      "allowed_participant_object_ids": ["<approved-listener-object-id>"]
    }],
    "display_name": "ESAF Agent",
    "max_session_seconds": 900
  }
}
```

Replace every placeholder; the closed schema rejects arbitrary URLs, wildcard
origins and missing policy. `connect_origins` is an exact operator-reviewed CSP
allowlist for the selected ACS deployment, not a generic wildcard workaround.
Use [ACS network requirements](https://learn.microsoft.com/azure/communication-services/concepts/voice-video-calling/network-requirements)
and actual SDK connection diagnostics to resolve required origins; never make the
private backend public to fix a browser signaling failure. The browser needs both
its approved private ESAF route and ACS/Teams media connectivity.

`infra/teams-meeting-acs.bicep` is a separate resource-group-scoped template for
an approved new ACS resource. It disables local/key authentication and changes
no existing app or network. Its optional `grantTokenBrokerContributor` flag is
**false by default**. Contributor at the single ACS resource is a documented
pilot option but grants resource-management rights and is **not a token-only
least-privilege role**. Require explicit approval or an independently validated
narrower role; never grant it at subscription scope for convenience.

```powershell
# Set these from the approved project's configuration and existing runtime identity.
az deployment group what-if --subscription $subscriptionId --resource-group $resourceGroup `
  --template-file .\infra\teams-meeting-acs.bicep `
  --parameters communicationServiceName=$acsName runtimePrincipalId=$runtimePrincipalId `
    dataLocation=Europe grantTokenBrokerContributor=false
```

Only after reviewing the exact resource and RBAC changes, deploy using the same
parameters with `az deployment group create`. Existing ACS resources should be
reviewed and reused rather than overwritten by this creation template. Use the
returned host name in `acs_endpoint`. The configuration accepts both global
(`<name>.communication.azure.com`) and regional
(`<name>.<geography>.communication.azure.com`) ACS hosts; use the actual deployed
host name rather than constructing one. The normal application `deploy.py --config`
flow consumes the meeting settings and includes the browser bundle and locked
identity SDK; it does not provision ACS or silently grant its roles.

Meeting tickets and cleanup state are process-local. Enabled deployments enforce
**one replica and one ASGI worker**; ordinary browser deployments keep their
existing scale defaults. Restarts and deployments end active meetings. This is a
non-HA pilot, not distributed session coordination.

The ACS Calling SDK 1.46.1 and Communication Common 2.5.0 are locally bundled under
`static/vendor`; supplier licenses are preserved in `static/teams-meeting-frontend`.
No runtime CDN is needed. To rebuild with the locked development dependencies,
run `npm ci` and `npm run build` in that frontend folder, then remove its
`node_modules` after development. Application packaging excludes that directory
while retaining the generated SDK and supplier notices.

### Join, mute, stop and leave

In supported desktop Edge/Chrome, sign in to the private Agent Chat page, select
the approved scope, enter the exact approved meeting link and acknowledge consent.
Select **Join with AI audio** and have the organizer admit **ESAF AI meeting
assistant**. The tab must stay open and attended; use headphones if the operator
also attends through a separate Teams client. WebView2 is not the supported host
for this pilot.

**Mute assistant** suppresses new capture/output, flushes queued speech and ends
the current governed voice session while keeping the ACS participant connected.
**Resume assistant** uses a fresh one-use ticket and a new voice-service
connection, only while the roster remains approved. Generation checks prevent
the previous session's cleanup or delayed output from affecting the new one;
expiry is never extended. Already-submitted synchronous reads may finish, but
their canceled output cannot resume playback.
**Stop speaking** similarly replaces the voice session before listening again.
This adds a new voice handshake, not another Teams participant. **Leave meeting**
immediately tears down local media, closes the relay and attempts ACS identity
cleanup. The bridge never calls `stopAudio()`, which can fall back to the device
microphone. Failed remote cleanup is shown explicitly; token revocation alone
does not instantly disconnect a participant.

For delegated voice, audio metadata must match its following PCM frame and
cannot cross a reset. Browser speaker playback receipts are preserved for the
ordinary browser interface. The Teams bridge does not turn its sender's render
position into a claim that remote attendees heard the audio: it sends no playback
receipts, so interrupted native history is truncated conservatively. Human
confirmation in a Teams client remains the playback acceptance evidence.

The compatibility default `full_duplex: false` suppresses incoming audio while
the assistant speaks; spoken interruption cannot work in that mode. With the
explicit server-side `teams_meetings.full_duplex: true`, remote participant audio
continues into the voice relay during playback, allowing Voice Live's speech
detection to cancel the current response and flush unsent outgoing audio.
The SDK local speaker remains muted; raw meeting input is never mixed with the
assistant's outgoing speech. Pause, reset, consent and roster gates still apply.
Remote acoustic echo conditions and interruption perceived by Teams participants
require a live follow-up; this flag alone does not establish a latency guarantee.

`teams_meetings.voice_mode: "inherit"` preserves ordinary browser voice behavior.
An explicit `"realtime"` selects the existing governed native speech path for
meeting tickets only: `Conversation.prepare` supplies scoped evidence and
per-call authorization before native generation, and final citation validation
still applies. It avoids waiting for a complete `Conversation.answer` from a
second model before beginning speech. Model/voice/endpoint settings are inherited,
not chosen by the browser; incompatible native model configuration fails closed.
Ordinary browser voice remains unchanged. This is native Voice Live, not the
separate managed Voice Agent hosted-conversation-engine feature.

Use **Stop speaking** for explicit session-reset interruption. Reconnect is fail-closed:
the assistant leaves and requires a fresh explicit join, rather than silently
capturing again. These limitations must be included in the live test report.

The ACS local speaker is muted separately with `muteIncomingAudio()`: otherwise
an operator attending in Teams on the same computer can hear a delayed copy of
their own speech from the assistant's browser. Raw remote capture and the
assistant's outgoing speech remain active; this is not microphone mute, call
hold, or evidence that AI processing has stopped. If local playback cannot be
muted, the bridge leaves instead of introducing a second audible meeting path.

For an independently authorized Windows Snipping Tool recording, enable its
**microphone capture** and **system audio** separately, and choose the same
working input device used by Teams in Snipping Tool's own recording toolbar.
Changing Agent Chat's microphone affects browser-only voice, not Teams or the
screen recorder. Do not restore local self-monitoring to make the recorder pick
up your voice: that reintroduces echo and can create feedback. This application
neither starts nor configures screen recordings.

No recording, transcript storage or meeting recap is implemented by this bridge.
It refuses or leaves when Teams recording/transcription or additional Teams
consent is active, with a visible notice; it never grants consent automatically.
Check downstream Voice Live/model tracing and retention independently. A muted
incoming playback device does not mean the SDK stopped receiving audio.

### Live acceptance and rollback

In a subsequent synthetic comparison through the actual private meeting relay
(no Teams join, microphone capture or recording), two identical generated
questions took **16.84 s and 11.99 s** from speech end to first returned audio in
inherited delegated mode. The explicit native meeting profile took **6.87 s and
6.37 s**, with one completed exact-scope answer and three validated citations in
each run. That is about a **54% mean reduction across these two samples**, not an
instant-response guarantee. A grounding timing of 5.17 s accounted for most of
the remaining delay; authorization and snapshot validation were not skipped.
Additional interruption runs returned first audio in 6.37 s, 11.65 s and 6.25 s.
The slow outlier shows that response latency remains variable and is not solved
to a consistently near-instant target.

A separate synthetic overlapping utterance received the native interruption
acknowledgement in **513 ms**, with no further audio bytes during the remaining
utterance after acknowledgement. A repeat acknowledged interruption in **495 ms**,
returned zero audio bytes during the remainder of the overlapping input, then
completed a replacement exact-scope answer with three validated citations.
All synthetic sessions were closed and their ACS identities cleaned up.
This establishes live relay/model behavior plus the
client's automated capture/flush contract; it does not replace a follow-up test
of interruption and audible latency inside real Teams clients.

Use synthetic, non-sensitive questions and record only non-content evidence:
approved call/session identifiers, configured backend/scope, nonzero inbound and
outbound audio counts, response timing, lifecycle outcome and a participant's
confirmation of hearing the expected answer **in Teams**. Do not save raw audio,
transcripts, tokens, meeting links or content-bearing diagnostics by default.

Demonstrate the visible roster entry, real inbound speech, grounding through the
intended project001 backend, audible answer, mute/resume, Stop speaking, Leave,
expiry, connection loss, duplicate-join rejection, denied host/scope/listener,
recording-state changes and newcomer handling. Verify that stop/leave ends audio
forwarding and that stale output cannot replay after rejoining. Browser-only
playback and a green readiness endpoint do not pass these criteria.

Rollback: leave active meetings, disable `teams_meetings`, redeploy the previous
approved application revision/configuration, and remove only this pilot's
explicitly created ACS resource/role assignment after confirming no consumers.
The existing private browser chat and voice remain available. No Windows VM
cost is required for this route; ACS usage, existing voice/model inference,
Search and Container Apps still incur their applicable metered costs. No fixed
price or measured latency is asserted here.

## Source links in Teams meeting chat (opt-in)

The attended bridge can prepare a **source-link message** from a completed,
validated meeting answer. It does not post automatically when the model speaks
or when somebody says "send the link". In the attended UI, eligible source links
automatically open the exact preview, including any collapsed companion drawers.
Preparing a preview does not obtain a chat token or send anything. The operator
reviews the destination and text, checks the explicit approval box, and selects
**Post approved links**. The client API retains manual **Preview source links**
unless automatic preview is explicitly selected. This is not arbitrary message
sending or a transcript/answer export.

**Implementation is separate from live acceptance.** Delivery on a specific
ACS resource and meeting requires an actual approved send and confirmation in
Teams. An SDK import, chat token, prepared draft or mock send does not prove it.

### Configure one approved persistent-chat destination

Add these fields to the existing `teams_meetings` settings and the matching
meeting policy, retaining the rest of that configuration:

```json
{
  "teams_meetings": {
    "chat_enabled": true,
    "chat_allowed_link_hosts": ["learn.microsoft.com", "github.com"],
    "policies": [{
      "id": "approved-test",
      "chat_thread_id": "<verified-19:meeting-thread-id@thread.v2>",
      "chat_disclosure_approved": true
    }]
  }
}
```

This is a **configuration fragment**, not a complete configuration or a runnable
placeholder. Defaults leave chat disabled. Obtain the actual thread ID from the
connected call's `call.info.threadId`, independently verify it belongs to the
approved meeting, and configure that exact value. A short meeting URL or a
person's email is not a chat thread ID. The browser compares its connected call
to the configured thread before previewing or sending; the backend enforces the
same binding independently. There is no dynamic model-selected destination.

Chat disclosure approval is separate from audio consent: Teams chat persists,
may be accessible to absent members or later readers, and follows its own
retention/DLP rules. The operator must approve the selected source URLs for
**everyone with access to the chat**, not merely the current media roster.
Do not add guest accounts, general Agent Chat grants or Azure roles to make this
work. Sharing a URL does not grant permission to open a private document.

### Server-side transport and safety

The ordinary browser receives only its existing ACS **VoIP** token. On a
confirmed send, the server's managed-identity token broker acquires a separate
**chat-scoped token for the same admitted ACS identity**, and sends through the
Python `azure-communication-chat==1.3.0` SDK. No chat token, connection string,
Foundry credential or Chat SDK is added to the browser.

Only `source_url` values from a completed answer's citations are candidates.
URLs extracted from free-form model prose, transcripts or client-provided text
are not accepted. The server applies the configured exact HTTPS host allowlist,
bounds/deduplication and unsafe-URL restrictions. Query-bearing URLs are rejected
instead of potentially disclosing signed credentials. Some otherwise legitimate
links will therefore be unavailable for this deliberately narrow first version.

The server keeps bounded, short-lived offer/preview state in memory, not complete
meeting transcripts. Preview and send are bound to the authenticated host and
client, meeting session, current voice generation, approved thread and current
policy. Reset, expiry, audience/policy changes and leave invalidate stale work.
Changing the preview text in the browser cannot change the server's exact draft.
A later answer also replaces the offer and clears any unsubmitted approval; the
UI explains when no replacement links are available. No preview survives an
invalid session merely to keep the posting button enabled.

Sending is single-flight. A repeated request cannot silently send another copy.
If delivery is uncertain after a timeout, the UI says so and does not retry
automatically; check Teams before asking for a new post. Already transmitted
messages cannot be recalled merely because the meeting later ends. Chat failure
is surfaced separately and does not intentionally terminate the working voice
connection.

When diagnosing a missing post, distinguish the completed answer's link offer,
the `/links/preview` request, the explicit operator confirmation, and the
`/links/send` response. No preview/send request means delivery was never attempted,
not that Teams rejected the message. The UI distinguishes expired/replaced
offers, sign-in, denied access, rate limits and uncertain delivery using bounded
server-owned error codes; it never displays raw service errors. Even a successful
send response still needs confirmation that the intended meeting chat displays
the message and that its links are usable.

The endpoints are:

```text
POST /api/teams-meetings/sessions/{id}/links/preview
POST /api/teams-meetings/sessions/{id}/links/send
```

Both require the existing authenticated host. The send request contains a
server-owned draft identifier and explicit confirmation, never arbitrary text
or arbitrary URLs.

### Platform limits and live test

Microsoft documents ACS meeting chat in
[Add Teams meeting chat to your app](https://learn.microsoft.com/azure/communication-services/quickstarts/chat/meeting-interop).
The same admitted ACS identity participates in chat while allowed by the meeting
and service. This implementation neither creates an unrelated chat nor uses
Graph migration permissions to impersonate a user.

**ACS Chat, including Teams meeting interop chat, retires September 30, 2028.**
The [current retirement guide](https://learn.microsoft.com/azure/communication-services/acs-retirement-and-breaking-changes-guide)
also warns about restrictions on retiring services. A newly created resource's
chat eligibility must be verified; failures do not authorize using an unrelated
older resource or changing tenant policies. A Teams-native messaging bot
installed in the target meeting chat is the longer-term alternative, separate
from the existing ACS audio transport.

For acceptance, use one harmless public source link. Confirm the exact message
in the preview, send once, verify its message ID and its appearance as the
assistant in the intended Teams chat, and open the link. Also exercise wrong
thread, expired preview, revoked policy and duplicate request cases. Verify
voice remains functional and no chat message is sent before confirmation.

## Live voice (optional)

Talk to the agent like a voice assistant. The page shows a voice card with a
pulsing circular orb that reflects what the agent is doing: *connecting*,
*listening*, *thinking*, *speaking* or *error*. With reduced-motion preferences
the orb stays still and the state is still announced as text. Typing keeps
working when voice is disabled, unavailable or blocked.

**Audio settings** in the voice panel selects a microphone or **System default**.
The choice is kept only in memory for the current page; no device preference, audio,
transcript or token is saved by these settings. **Refresh devices** only lists devices.
**Allow microphone** explicitly requests browser/app permission, briefly opens a local
stream to reveal labels, and immediately stops every track without transmitting audio.
Device names may remain generic until permission is granted. Browser/app, OS privacy
restrictions and the page's Permissions-Policy still apply; settings cannot bypass them.
Changing inputs or losing the selected device stops voice and requires **Start talking**
again. An unavailable selection stays visible; another microphone is never silently selected.

The optional `audio-input.js` controller takes injected browser APIs and supplies exact
device constraints to the existing voice capture path, before its first `await`.
`audio-input-ui.js` binds only `voice-*` nodes inside the original voice card, with labels
from `audio-input.en.js`; it does not depend on the three-panel layout or native host privileges.
Legacy embeds without these assets keep their existing default-input behavior.

Enable it with `"voice": {"enabled": true}` in the configuration. The project
pipeline sets this when `enableAIFactoryAgentLiveVoice` is `true` next to
`enableFactoryChatAgent`, which creates the Foundry Agent (see
[47-aifactory-agent-live-voice](../47-aifactory-agent-live-voice/readme.md)). That step
only creates apps it created itself (a read-only baseline configuration); for an app you
deployed by hand, add the `voice` block to your own `config.local.json` and run `deploy.py`
(the operator flow). The user guide is
[chapter 21](../../../documentation/v2/10-19/21-agent-factory-chat.md).

**Which voice technology does it use?**

All three modes use the **Azure Voice Live API** (`wss://<foundry-account>.services.ai.azure.com/voice-live/realtime`,
`api-version` `2026-04-10`) on the project Foundry account. No separate Azure Speech resource or Speech SDK
pipeline (speech to text, then chat, then text to speech) is used. The mode decides who writes the answer and
whose voice speaks it:

| `voice.mode` | Speech in | Who writes the answer | Voice out |
|---|---|---|---|
| `speech_shell` (default; the pipeline baseline) | Voice Live transcription and turn detection | The same `Conversation.answer()` as typed chat (grounded, cited) | An Azure neural voice through Voice Live (`voice_type: "azure-standard"`, default `en-US-Ava:DragonHDLatestNeural`) |
| `realtime` (opt-in) | The GPT realtime model hears the audio itself (`gpt-realtime-mini`, `gpt-realtime` or `gpt-realtime-datazone`) | The realtime model, with the evidence, read tools and citation checks from `Conversation.prepare` | The realtime model's own voice (`voice_type: "openai"`, for example `coral`) |
| `delegated` (opt-in; preserves the existing Spider browser deployment) | Voice Live audio and final transcription | The same authenticated `Conversation.answer()` as typed chat; the voice model is only a presentation layer | Native speech of the authoritative specialist result; spoken rephrasing remains provisional |

Choose the mode in your configuration (or in the customer overlay named by `aifactoryAgentConfigFile`), for
example `"voice": {"mode": "realtime", "model": "gpt-realtime-mini", "voice_type": "openai", "voice_name": "coral"}`.
`speech_shell` keeps typed and spoken answers identical; `realtime` answers faster and sounds more natural, with
the verification trade-off described below.

For `delegated`, `delegation_trigger: "model_tool"` forces the transcribed question
through `ask_specialist` before speech; `"transcript"` calls the same specialist
directly after transcription, avoiding that preliminary model-tool response.
Neither trigger grants permissions or delegates business reasoning to the voice
model. Preserve the deployed mode and trigger during a Teams rollout rather than
silently switching an existing browser to `speech_shell` or `realtime`.
This compatibility mode is direct Voice Live orchestration, **not** a managed
Foundry Voice Agent or the hosted conversation-engine protocol.

**How it works**

- The compatibility default, `voice.mode: "speech_shell"`, uses Azure **Voice Live**
  (`api-version` `2026-04-10`) as a *speech shell*: speech to
  text, turn detection, noise suppression, echo cancellation and text to speech.
  It never writes the answer (`create_response` is off).
- Every final transcript is answered by the same governed `Conversation.answer()`
  as a typed question: same sign-in, exact scope grant, readiness checks,
  retrieval, tools, citations and audit. The full answer and its citations appear
  in the normal answer card; a short spoken rendition (no citation markers,
  markdown, URLs or code, long tables summarised as "...is on screen") is spoken.
- Opt-in `voice.mode: "realtime"` uses `gpt-realtime-mini`, `gpt-realtime` or `gpt-realtime-datazone` on the
  same Voice Live connection. The native model receives audio and streams its own
  reply; it never invokes the external full-text `Conversation.answer` model or
  sends an answer as `pre_generated_assistant_message`. Transcription is used only
  as a scoped retrieval query. `Conversation.prepare` supplies the same readiness,
  evidence, approved read-tool intersection, argument checks, authorization, audit
  and final citation validation as text. VAD automatic response creation remains
  off so evidence readiness is checked **before** native `response.create`.
- Native audio and live transcripts are **provisional**. Only completed, citation-
  checked responses populate the authoritative answer card. An unsupported
  (invented) citation ID stops the turn and flushes queued audio, but audio already
  heard cannot be recalled. A speech model rarely says `[S1]` aloud, so a spoken
  reply that omits the markers is published with the retrieved sources attached
  and `citation_validation: "sources_attached"` (`"passed"` when it cites them).
  Citation checks do not prove semantic entailment. This latency/verification
  trade-off is explicit, not equivalent to validating all speech before playback.
  As in typed chat, a failed read tool (`ok: false`) goes back to the model as
  data and is logged as `voice_tool_failed` with its error code only; a denied
  tool and bounded-round exhaustion stop the turn. The model can never approve or
  execute writes. A native tool call starts as soon as its arguments are complete
  (`response.output_item.done`), while the model may still be speaking, and
  independent calls in one response run concurrently. Each call is still authorized
  and audited, runs exactly once and stays inside the round limit. Its output reaches
  the model only after `response.done` has listed the whole response.
- The browser never receives Foundry credentials. It opens
  `WS /api/voice/ws` on the application; the backend connects to
  `wss://<foundry-account>.services.ai.azure.com/voice-live/realtime` with its
  managed identity (token scope `https://ai.azure.com/.default`).
- The first frame carries the caller's Entra access token, scope and audience
  (never a URL or cookie). The server validates the token and the exact-scope
  `knowledge.read` grant, checks the `Origin`, caps pre-authentication sockets,
  rate-limits audio, ends idle or over-long sessions (never later than the expiry of
  the token that opened them) and replaces a user's older session with the newer one. The browser cannot choose the model, voice,
  instructions or tools. It can select only an operator-configured language profile.
- Speaking while the agent answers (barge-in) cancels the pending answer and the
  speech. Speech is generated faster than real time, so the browser can still be
  playing an answer that has finished generating. The relay estimates playback from
  the audio it relayed (PCM16 bytes / 48,000 per second, plus a 0.5 s margin) and
  flushes the browser's queue whenever the user starts speaking before that
  estimate runs out. The server never interrupts or answers on its own
  (`interrupt_response` and `create_response` stay off). The next grounded turn
  deletes the interrupted answer from the Voice Live conversation before it creates
  a new response, so the model never builds on speech the user did not hear.
  Tokens and transcripts are never logged; errors shown to the browser
  carry no internal detail.
- Voice failures (including a status 401 or voice-only authentication error) never
  clear or renew the text token. **Use typed chat** focuses the existing form,
  optionally copies the last utterance without submitting, and releases voice.
  **Check voice again** rechecks capabilities; **Start talking** retries a failed
  voice session. Language changes close/reopen voice only, with the same Chat sign-in.
  Native service rejection or a failed native response ends voice and directs the
  user to typing; it never silently switches to the shell, another model, or
  ungrounded generation, and never asks for service secrets or new consent.
- The `Permissions-Policy` header allows the microphone only for the application
  itself when voice is enabled and denies it otherwise. The routes
  `/api/voice/status` and `/api/voice/ws` do not exist when voice is disabled.

**Embedded MAUI compatibility.** `host=esaif-maui` is text-only unless the
compatible desktop host explicitly opens `voice=on` and the authenticated
capability response declares `mode: realtime`, `protocol: 1` and
`embedded_voice_version: 1`. Older/speech-shell deployments and `voice=off`
remain microphone-denied. A compatible host must independently pin the HTTPS
origin and document and permit only user-initiated microphone access; a query
parameter is not a desktop permission grant. Voice status and language changes
reuse the current text session rather than acquiring a separate token.

**Configuration** (`voice` block; all optional except `enabled`)

| Field | Default | Meaning |
|---|---|---|
| `enabled` | `false` | Registers the voice routes and shows the voice card. |
| `mode` | `speech_shell` | Set `realtime` with a supported native model to remove the external answer-model/TTS chain. |
| `delegation_trigger` | `model_tool` | In `delegated` mode, `transcript` invokes the authenticated specialist directly from the final transcript. Other modes reject this override. |
| `endpoint` | derived | `https://<foundry-account>.services.ai.azure.com` from `azure.foundry_account`; only Foundry/Cognitive Services hosts are accepted. |
| `model` | `gpt-4.1-nano` | Shell billing tier; native mode requires `gpt-realtime-mini`, `gpt-realtime` or `gpt-realtime-datazone`. Approve regional availability and processing scope separately. |
| `voice_name` | `en-US-Ava:DragonHDLatestNeural` | Fixed for the whole session. |
| `voice_type` | `azure-standard` | `openai` with an approved native voice (for example `coral`) produces model-native audio. `azure-standard` selects Azure synthesis within Voice Live instead. |
| `input_languages` | `["en-US"]` | Explicit BCP-47 speech languages (1-10). Realtime mode allows exactly one unless `multilingual` is on; then they are hints and the first one is the fallback. |
| `multilingual` | `false` | Realtime only. Understands any spoken language and replies in the user's language (see below). |
| `turn_detection` | `azure_semantic_vad` | Also `azure_semantic_vad_multilingual`, `server_vad`; `silence_duration_ms` 500. |
| `max_session_seconds` / `idle_timeout_seconds` | `900` / `120` | Session bounds. |
| `max_concurrent_sessions` | `4` | Per application replica. |
| `max_spoken_characters` / `answer_timeout_seconds` | `1200` / `120` | Shell speech length; native responses are capped at 4096 output tokens (model-native audio counts toward the cap; an answer cut by it keeps playing and is published with `spoken_truncated: true`). Deadline covers native preparation, tools and response. |
| `greeting` | "Factory Agent online. How can I help?" | Shell speaks it; native displays it without a separate synthesis request. `null` disables it. |
| `default_language` / `language_profiles` | `en-US` / `{}` | Optional server-owned BCP-47 locale profiles; each specifies `voice_name`, optional `voice_type`, optional `greeting`. The default must be a configured profile. |
| `allowed_origins` | `[]` | Extra browser origins; same-origin is always allowed. |

**Identity and network.** With voice enabled, `deploy.py` adds two roles to the
application identity on the project Foundry account: *Cognitive Services User* and
*Azure AI User* (never removed when voice is turned off). *Cognitive Services User*
can also list keys while local authentication is enabled on the account; prefer keeping
local authentication disabled. Whether *Azure AI User* alone is enough for the Voice Live
data plane is not verified here: check it in a test environment, then drop the
broader role in `infra/identity.bicep`. The application must resolve and reach the
Foundry `services.ai.azure.com` private endpoint. The ingress transport (`http`, HTTP/1.1)
already supports WebSockets.

**Native operator configuration with English/Swedish examples** (merge into your existing config,
do not replace auth, grants, ownership, endpoints or scope settings):

```json
"voice": {
  "enabled": true,
  "mode": "realtime",
  "api_version": "2026-04-10",
  "model": "gpt-realtime-mini",
  "token_scope": "https://ai.azure.com/.default",
  "voice_type": "openai",
  "voice_name": "coral",
  "input_languages": ["en-US"],
  "default_language": "en-US",
  "language_profiles": {
    "en-US": {"voice_type": "openai", "voice_name": "coral", "greeting": "How can I help?"},
    "sv-SE": {"voice_type": "openai", "voice_name": "coral", "greeting": "Hej! Hur kan jag hjälpa dig?"}
  },
  "turn_detection": "server_vad",
  "silence_duration_ms": 350,
  "noise_suppression": true,
  "echo_cancellation": true,
  "max_session_seconds": 900,
  "idle_timeout_seconds": 120,
  "max_concurrent_sessions": 4,
  "answer_timeout_seconds": 60,
  "greeting": null,
  "allowed_origins": []
}
```

Profiles are not restricted to two languages: add supported locales such as
`de-DE`, `fr-FR` or `ja-JP` to `language_profiles` using the same profile shape. The browser
lists every configured profile. Verify the selected model's input language and
voice's output support first: Voice Live's broad Azure Speech locale coverage is
not a claim that every native model supports every locale.

**Processing approval.** Microsoft lists Sweden Central `gpt-realtime-mini` and
`gpt-realtime` as **Global** inference. `gpt-realtime-datazone` is **Data zone**,
not Sweden-only processing; that does not establish the separate transcription
or synthesis processing scope. Approve the exact model and component scopes
before rollout. The native-input table lists 57 languages for `gpt-realtime` and
`gpt-realtime-mini`, not the 150+ Azure TTS locales; it does not separately
enumerate data-zone model language support.
See [regional processing scopes](https://learn.microsoft.com/en-us/azure/ai-services/speech-service/regions?tabs=voice-live#llm-availability-and-processing-scope)
and [native input languages](https://learn.microsoft.com/en-us/azure/ai-services/speech-service/voice-live-language-support?tabs=speechinput#gpt-realtime-and-gpt-realtime-mini-supported-languages).

The backend uses `gpt-4o-mini-transcribe` with the locale's ISO language code for native
retrieval transcription, and `server_vad` for these profiles (English semantic
VAD is not used for Swedish). The reply language is server-selected instructions;
the browser cannot send arbitrary instructions or a voice name. Voice is fixed
after the first speech, so the selector starts a fresh voice session.

**Multilingual realtime (opt-in).** By default a realtime session listens and
replies in one language. Set `"multilingual": true` to let users speak any language
the native model supports without picking one first:

- Transcription omits the language, so `gpt-4o-mini-transcribe` detects it per
  utterance (it is still only the retrieval query).
- The model is told to reply in the language of the user's latest utterance.
  `input_languages` (several allowed, for example `["sv-SE", "en-US"]`) are listed
  as expected languages, and the first one is used when the language is unclear.
- Turn detection is `azure_semantic_vad_multilingual`, which Voice Live supports
  with all models, including `gpt-realtime` and `gpt-realtime-mini`. Set
  `"turn_detection": "server_vad"` to keep the volume-based fallback.
- With `language_profiles`, the selected profile still chooses the voice and
  greeting and is the fallback language, but it no longer limits what the user
  may speak. `GET /api/voice/status` reports `voice.multilingual`, and the voice
  card says that any language works.
- Use a voice that can speak every language you expect: the native `openai`
  voices (for example `coral`) or Azure Multilingual/HD voices.

Without `multilingual`, behaviour is unchanged: one language per session,
`server_vad`, and transcription pinned to that language.

If you prefer a specifically Swedish Azure synthesis voice, configure the Swedish
profile as `{"voice_type":"azure-standard","voice_name":"sv-SE-SofieNeural"}`.
This is Azure TTS **within Voice Live**, not native model audio; there is still no
application-side full-answer/TTS chain. Verify the voice and model availability
in the resource region. In legacy shell mode, Swedish is not in the automatic multilingual list: set
`input_languages` to, for example, `["sv-SE", "en-US"]` and a Swedish voice such as
`sv-SE-SofieNeural`. Voice quality and language coverage differ per region and voice.

**Cost.** Voice Live is billed per use by the tier of the configured `model`, even
though the shell model writes no answer, in addition to the shell's external model
and Search usage. Native mode eliminates that external answer inference, not
retrieval/embedding costs. HD voices are regional. Sessions are bounded by
`max_session_seconds`. Verify current rates for your agreement; none are invented here.

**Limits and measurement.** Utterances are standalone questions, as in typed chat.
Native turns isolate conversation history because their citation identifiers are
question-local. Each prepared turn pins retrieval and knowledge-status tools to
the same complete committed snapshot, including explicitly warned last-successful
fallback. No browser playback-clock acknowledgement is available; barge-in uses the
relay's playback estimate described above. Canceled read-only worker calls
may finish in their thread, but their results cannot resume a canceled turn.
The native first-audio histogram `aifactory.voice.first_audio.duration` and safe
`voice_first_audio` log measure end-of-speech to the first relayed audio frame;
they do not measure browser speaker playback. Grounding runs before any native
speech, by design. Its cost is logged as `voice_grounding_ready ... latency_ms=` and
recorded in `aifactory.voice.grounding.duration`. Compare warmed English/Swedish
median/p95 and interrupted turns on the approved private network after deployment.
Initial transcription, readiness, Search, optional embeddings/graph queries, tools,
network and cold-start latency remain; no sub-second claim is made from fake tests.
The compatibility
agent does not speak filler while it thinks; session caps are per replica; and the
live handshake through the private endpoint was not exercised against Azure in this
repository's tests, which use fakes and a real browser.

Protocol authority: [Voice Live overview](https://learn.microsoft.com/en-us/azure/ai-services/speech-service/voice-live),
[configuration/transcription](https://learn.microsoft.com/en-us/azure/ai-services/speech-service/voice-live-how-to),
and [Voice Live 2026-04-10 events](https://learn.microsoft.com/en-us/azure/ai-services/speech-service/voice-live-api-reference-2026-04-10).
Passing offline tests is not proof that the operator-owned live revision has changed.

## Authentication, tools and approvals

### OOAD and dependency injection

`aifactory_agent\ports.py` defines structural interfaces for knowledge,
model sessions, Factory API/tools, cost reporting, audit and operation storage.
`AgentServices` is the per-agent composition root. `AgentDependencies` supplies
constructor-injected factories and authentication; HTTP handlers and operator
CLI use these services rather than constructing cloud clients themselves.
`AgentServiceFactory` is an abstract factory interface, with `AgentFactory`
creating independent compositions from explicit configuration profiles.

```python
from aifactory_agent.config import load_settings
from aifactory_agent.services import AgentFactory
from aifactory_agent.web import create_app

factory = AgentFactory({
    "platform": load_settings("platform.config.json"),
    "reviewer": load_settings("reviewer.config.json"),
})
platform = factory.create("platform")
reviewer = factory.create("reviewer")
platform_app = create_app(platform.settings, services=platform)
reviewer_app = create_app(reviewer.settings, services=reviewer)
```

Each configuration specifies its own agent name/model, scopes, grants and
knowledge ownership. Use separate owned indexes/containers where corpus policies
differ. Knowledge and approval services have a per-agent lazy lifetime; caller
and scope-bound tool/cost adapters are created per request. There is no global
singleton that stores a principal, credential-bearing API session, approval or
conversation history. Operation records are isolated in an agent namespace,
and that namespace is covered by the plan hash and record signature. Old
unnamespaced approvals are not migrated or replayed automatically; prepare anew.

New capabilities are developed with failing interface tests first, then real
adapters and green tests. Fakes implement the same interfaces without cloud
construction or monkeypatching production authorization. Use Factory/Strategy
for selecting implementations, Adapter for SDK boundaries, and Command/State
for persisted operations. Do not add every pattern speculatively.

This follows the [Azure Well-Architected Framework](https://learn.microsoft.com/en-us/azure/well-architected/)
and [cloud design patterns](https://learn.microsoft.com/en-us/azure/architecture/patterns/):
least privilege and signed approvals (security), explicit uncertain outcomes and
bounded retries (reliability), async job observations (performance), sourced
cost coverage (cost optimization), and immutable bundles/tests/audit
(operational excellence). This is design alignment, not a claim of a completed
Well-Architected production assessment.

Configure `auth.client_id`, `auth.audience`, `required_scope` and exact object-ID
grants before web use. Entra tokens are checked for the configured tenant,
issuer, audience, validity and delegated scope. No browser-provided user ID,
audience toggle, model argument or managed identity establishes user authority.
Tokens stay in browser memory; the frontend uses authorization-code PKCE. After
the backend validates a browser principal, tab-scoped session storage retains
only a versioned SHA-256 binding of that principal and the configured public
client/audience. It stores no token, refresh secret, email or raw object ID.

The operator can plan and configure a **dedicated** single-tenant browser identity:

```powershell
.\.venv\Scripts\python.exe -m aifactory_agent.browser_auth `
  --config config.example.json `
  --redirect-uri "https://<private-agent-host>/" `
  --user-object-id "<existing-granted-user-object-id>"

# Only after the separately approved tenant identity plan:
.\.venv\Scripts\python.exe -m aifactory_agent.browser_auth `
  --config config.example.json `
  --redirect-uri "https://<private-agent-host>/" `
  --user-object-id "<existing-granted-user-object-id>" --apply
```

This creates an owned application and service principal with only the Agent's
`access_as_user` delegated scope, an exact SPA redirect, v2 tokens and that
user's app assignment. No client secret, Microsoft Graph permission, Azure
resource role, MAUI registration edit or Factory write enablement is included.
Registration drift is a blocker, not silently reset.

Each Agent gets its own registration, named after the redirect URI host:
`Enterprise Scale AI Factory Agent (<app>.<environment>)`, for example
`Enterprise Scale AI Factory Agent (aifactory-agent-project001-dev.nicegrass-1a2b3c4d)`
(the Container App name and the first label of the environment's default
domain). So several Factories and projects in one tenant never share or fight
over one application. `--display-name "<name>"` sets another name; pass the same
value on every later run. The plan and result show it as `display_name`.
A legacy registration with the fixed name `Enterprise Scale AI Factory Agent`
(before 2026-11) is still reused, but only for the same redirect URI; another
Factory's legacy registration is left untouched and a new, named one is created.
The owner tag, exclusive directory ownership and drift checks apply to both. Settings are saved to ignored
`config.local.json`; use it for the next approved `deploy.py --apply`.

The standalone browser may reuse the Microsoft sign-in session already on the
machine. On page refresh it may request a new PKCE code with `prompt=none`, but
publishes the restored session only after `/api/context` matches the prior
principal/configuration binding. Account changes, missing/corrupt bindings,
explicit sign-out and recovery failures clear the marker and require interactive
sign-in; tenant or consent policy may also require interaction. It never borrows
ARM or other Azure CLI tokens: those target different APIs. The embedded MAUI
host below requests a separate Azure CLI token for this Agent API's own audience
only, after the explicit pre-authorization it describes.
For v2 access tokens the backend `auth.audience` is the API's client-ID UUID;
the requested scope remains `api://<client-id>/access_as_user`. Your tenant may
require an administrator to approve consent to this Agent-specific permission.

Factory adapter inputs are closed typed schemas and server-side selected IDs.
`factory_cli_health` uses an allowlisted argument array and never model-generated
shell text. Prefer direct API tools for capabilities supported by both.
Unavoidable API keys use a configured Key Vault secret URL or an explicitly
supplied process secret; they never appear in command arguments or receipts.

Factory writes are disabled in the example until the actual endpoint, exact
catalog identifiers and supported contract have been confirmed. Supported
configuration changes require a persisted, caller/scope/revision-bound plan,
expiry, explicit approval of the exact plan hash, and a one-use execution state.
The model cannot approve. Drift or uncertain execution stops the workflow;
lost replies are not permission to replay a non-idempotent write.

### Embedded in the AI Factory app (ESAIF Agent Chat)

The MAUI app's **ESAIF Agent Chat** menu opens this UX inside WebView2 with
`?host=esaif-maui` and reuses the app's **Login to Azure** (the shared Azure CLI
session). Host mode starts only when that query value and `window.chrome.webview`
are both present; ordinary browsers keep authorization-code PKCE unchanged.

- The page posts `esaif.agentChat.tokenRequest` (`version` 1, random `requestId`,
  `reason` `connect`/`renew`/`rejected`). The app answers only when the sender and
  the current top-level document are this exact origin, with a token for its
  locally pinned `api://<client-id>` audience (`esaif.agentChat.token`) or an
  actionable `esaif.agentChat.tokenError`. Tokens stay in memory; no redirect,
  browser storage, URL or log carries them. The page reports what the server
  confirmed with `esaif.agentChat.status` (`connected` after a complete
  `/api/context`, `rejected` with the token's opaque `issuanceId` after a 401,
  `disconnected` whenever a confirmed session is cleared); the app never treats
  an issued token as a session, and quarantines exactly the rejected issuance so
  it is never presented again. A 401 for an older token that was already renewed
  is reported as `esaif.agentChat.tokenRejected` (that issuance only) and keeps
  the renewed session.
- Renewal happens through the app before expiry. The server-confirmed
  `/api/context` principal must be unchanged; otherwise the session is cleared.
  A 401 (with or without a JSON body) clears the session and the next
  **Connect** asks for a fresh token; network, 5xx or malformed renewal
  responses keep the still-valid session.
- In-app navigation is limited to this origin. Citations and links open in the
  system browser; Microsoft sign-in pages, frames, downloads, permission prompts
  and popups are blocked. Confirmations and server-side approvals are unchanged.

Prerequisites are explicit and reviewed:

```json
"auth": { "additional_client_ids": ["04b07795-8ddb-461a-bbee-02f9e1bf7b46"] }
```

`additional_client_ids` accepts only reviewed public clients (currently
Microsoft Azure CLI). Every token must carry an authorized-client (`azp`) claim
from the primary registration or that list, plus this tenant, issuer and
audience, the `access_as_user` scope and an existing grant. The client ID is
recorded in tool audit events, operation transitions and approvals.
`browser_auth` derives the pre-authorizations from the same configuration and,
before any directory call, refuses to run when `config.local.json` targets
another tenant, another registration or different clients. It binds an existing
`auth.client_id` (from either file) to that exact application, looked up by its
immutable `appId` (never adopted or recreated by name), requires the operator
to be its only directory owner, re-reads the application immediately before the
`api` PATCH (preserving the scope) and confirms the result afterwards; any
other pre-authorization is drift.
Redeploy with `deploy.py` so the running app accepts the client. Accepting Azure
CLI lets any process using that user's Azure CLI session call this API with the
user's own grants; app assignment and per-user grants still apply. To remove it,
remove both the configuration entry and the Entra pre-authorization.

### Factory skills

The authenticated **Factory actions and cost monitoring** panel exposes eleven
named skills. These are agent capabilities, not shell aliases or automatic
permissions:

Example-question tiles fill and focus the question box; they never send a
question automatically. The **Explanation view** selects the tiles: eight for
the platform team (core team responsibilities, onboarding, setting up and
updating a Factory, dashboards and FinOps, AI gateways, tools and walkthrough
videos, docs, dual knowledge graphs and the Factory MCP) and eight for project
teams (responsibilities, ML and Agent Factory use case templates, idle costs,
template walkthrough videos, DataOps/MLOps/GenAIOps, Dev to Production CI/CD
and dashboards). The view changes explanations, never permissions. Action shortcuts select the existing scoped form,
not an execution endpoint. An accessible **Are you sure?** dialog, with Cancel
as the default, is required before preparing a plan, approving its hash,
executing, continuing or cancelling. The dialog shows the exact target,
effects, saved plan and request endpoint. Switching scope, signing out or a
material plan/observation change invalidates the confirmation. Harmless status
timestamps do not. Popups supplement, never replace, backend grants, deletion
phrases, expiry checks and one-use signed approvals.

| Command | Behavior |
| --- | --- |
| `/create-private-aifactory-full-bootstrap-private-with-own-hub-vpn-and-default-proj` | Prepare Full bootstrap from an approved server-side private hub/VPN/default-project profile. |
| `/delete-aifactory` | Prepare whole-factory deletion against an explicitly authorized resource manifest; preserve Entra security groups. |
| `/add-project-to-aifactory` | Prepare a new project in the configured factory and scale set. Configuration persistence and Azure deployment are reported separately. |
| `/get-default-project-estimated-azure-idle-running-cost` | Estimate provisioned project baseline from the canonical default `variables.json`, including enabled services and selected SKUs, and compare with Azure Cost Analysis. |
| `/get-aifactory-common-estimated-azure-idle-running-cost` | Analyze a supplied common resource group only when it is explicitly authorized for the active scope. |
| `/get-monthtly-forecasted-project-estimated-azure-cost` | Read actual and forecast monthly project costs for the active project's resource group. The correctly spelled `monthly` alias is also accepted. |
| `/get-aifactory-health` | Read the existing Factory API health without changing configuration. |
| `/get-aifactory-settings` | Read only the exact server-selected factory/project/environment settings. |
| `/get-aifactory-operation-status` | Observe an operation owned by the requesting user in the active scope; never accept an arbitrary backend job or folder. |
| `/create-agent-oftype-for-project` | Select an immediate agent-template folder and the exact approved Foundry project resource ID; prepare one version without changing routing. |
| `/create-ml-model-oftype-for-project` | Select an immediate ML template folder, `batch`/`online`/`streaming` mode, and the exact approved workspace or project resource group ID; prepare asynchronous training without implicit registration or serving promotion. |

Action permissions are distinct: `factory.create`, `factory.delete` and
`project.add`, `agent.create` and `model.create`. Department `config.write`
does **not** grant any of them.
Monitoring requires `cost.read` and `factory.read`. All grants are checked
against the requesting caller and exact active scope; selecting the Platform
view grants nothing.

`GET /api/skills?scope_key=...` returns closed argument schemas and setup
blockers. Read-only reports use `POST /api/skills/{name}/run`. Actions use
`POST /api/skills/{name}/propose` to create a pending signed Blob record, then
the existing separate hash approval and one-use execution endpoints. There is
no raw-plan execution endpoint and no action preparation from model chat.
Deletion additionally requires the exact backend-provided confirmation phrase.
Unknown, running and paused jobs are never presented as completed. Status
observation does not retry, re-confirm or automatically continue a write.
An interrupted approved Full bootstrap can be explicitly continued through
`POST /api/operations/{id}/continue` with the original `plan_hash` and the
current paused-stage `observation_hash`. The store claims that observation once
with Blob CAS. Continuation preserves the initial approval and job binding,
validates the original whole-workflow authorization and expiry, and refuses
changed scope, recovery, stale observations and uncertain write replay.

Configure `actions.enabled_skills` explicitly, keyed
`actions.bootstrap_profiles` for creation, and
`actions.deletion_resource_groups` for whole-factory deletion. A bootstrap
profile must pin the backend program, source assets and normalized workflow
input hash, identify every approved resource group/deployment identity, and
specify the private hub, nonoverlapping VPN pool and provider repository bounds.
An existing project grant is not permission to create or delete an entire factory.
`factory.operation_signing_secret_url` must identify a dedicated Key Vault
HMAC secret, separate from the Factory API credential. Deployment profiles are
server configuration, never model-supplied JSON.

`costs.common_resource_groups` is an explicit resource-group name allowlist
keyed by authorized scope. `costs.currency` defaults to USD; estimates never
convert or combine currencies. The checked-in default template is
`environment_setup\aifactory\variables.json`, pinned by SHA-256 and included
in the offline application bundle. A template override additionally requires
`costs.default_variables_sha256`; a changed/unpinned template fails closed.
Grant the execution identity resource Reader and the appropriate Azure Cost
Management read access only on approved billing targets. The skills do not
grant roles or elevate the caller.

### Skill result presentation

The web panel presents cost figures as separate per-currency actual and forecast
cards, with service/component tables, billing periods, posted-data cutoffs and
explicit partial-estimate coverage. Amounts retain the server's decimal strings;
the browser does not sum costs, round them or convert currencies. Unknown idle
totals remain unknown. Diagnostic/template results and saved operation evidence
use labeled fields and lists. Raw responses and full pricing evidence remain
available in collapsed disclosures. This presentation does not change signed
plans, approval controls, operation states or provisioning behavior.

### Project-template workload strategies

`GET /api/templates?scope_key=...` discovers actual immediate source-folder types,
with exact configured targets and explicit blockers. Agent templates come from
`usecase_code\40-agent-factory`; shared helpers, generated folders and empty
placeholders are not deployable agent types. ML templates come from
`usecase_code\50-ml-model-factory\usecase-type\batch`, `online` and `streaming`. The same
type name can appear in more than one mode, so `serving_mode` is required.

```json
{
  "scope_key": "project001-dev",
  "arguments": {
    "type": "41-single-agent",
    "project_resource_id": "/subscriptions/<subscription>/resourceGroups/<project-rg>/providers/Microsoft.CognitiveServices/accounts/<account>/projects/<project>"
  }
}
```

```json
{
  "scope_key": "project001-dev",
  "arguments": {
    "type": "regression",
    "serving_mode": "batch",
    "project_resource_id": "/subscriptions/<subscription>/resourceGroups/<project-rg>/providers/Microsoft.MachineLearningServices/workspaces/<workspace>"
  }
}
```

Send these to the corresponding `/api/skills/{name}/propose` endpoint, not
directly to execution. Every selection requires a server-approved
`workloads.profiles[scope_key]` entry and `workloads.enabled_skills`.
Profiles specify `profile_id`, `kind`, `type`, `family`,
`project_resource_id`, and a credential-free repository-relative `config_path`.
Agent profiles select one `catalog_selection` and `agent_prefix`; hosted
profiles also select explicit runtime/source and output bounds. Model profiles
select `serving_mode`, canonical `scenario_path`, `training_mode` and
`output_directory`. Neither caller text nor folder names select an arbitrary
module, command, repository path, compute or deployment identity.

`TemplateCatalog` is an interface and `WorkloadAdapter` an abstract Strategy
with typed plans/results. Constructor-injected `WorkloadRegistry` instances
select real prompt/hosted/AML adapters; they reuse the purple factories rather
than introduce another provisioning engine. Source/config manifests and exact
project IDs are hash-bound to the signed approval and revalidated before use.
Creation uses the purple SDK directly and does not require a Factory API key.

The thin cloud bundle includes only approved-profile source types and their
required code/configuration; it does not copy datasets, private/generated
files or the entire checkout. Unconfigured types are discoverable only when
the full approved source tree is separately available. Missing SDKs, profiles,
source/configuration or permissions are blockers, never placeholder success.
Agent version creation is not endpoint routing. Training submission is not a
completed/registered model or an online deployment; these phases remain explicit.

Idle running cost means the provisioned baseline with no workload traffic; it
does not assert measured inactivity. Retail/template estimates, Cost Analysis
actual charges and Azure forecasts remain separate, with currency, period,
source, assumptions and missing-price/data coverage surfaced explicitly.
An unpriced enabled resource or unavailable billing data is **unknown**, not
zero cost. Do not infer a price from a similar SKU or mix currencies.

Operation history/audit data lives in the owned private Blob container. Record
the requester, scope, operation, correlation ID, timestamps and observed outcome,
not secret values or entire conversations. Pending plans can be cancelled;
underlying jobs can be cancelled only if the Factory interface supports it.
Closing a progress feed does not cancel a job.

## Operations, updates, rollback and teardown

- Refresh the approved corpus after documentation/release changes. Rebuild the
  immutable bundle after application or dependency changes.
- Keep the previous agent version, bundle hash and Container Apps revision.
  The app runs one active revision: a deploy retires the previous one once the
  new one is ready, so no idle replicas keep billing. For an application
  rollback, revert `agent_version` and reactivate the known-good revision with
  `az containerapp revision activate`. This does not roll back a Factory operation.
- Application Insights integration can be configured using
  `azure.application_insights_connection_string`. Capture health, retrieval/tool
  errors, latency and model token usage without prompt bodies or credentials.
  Container Apps startup/application logs remain available in Azure.
- **Chat usage events (`aifactory.chat`)** feed the My Project **Usage & outcomes** report. With
  `azure.application_insights_connection_string` set (deploy.py resolves it from `azure.application_insights_name`),
  the app sends one Application Insights custom event per authorized question (text chat and each spoken turn),
  emitted in one place: `aifactory_agent/chat_events.py`. Properties are strings only:
  `event_id`, `factory`, `scaleset`, `project`, `environment`, `kind`, optional `store`, and for
  `kind=question` `conversation_id` and `question_id` (optional pseudonymous `device_id`, not sent today).
  `kind=feedback` (`conversation_id`, `question_id`, `rating` = `up`/`down`) is supported by the emitter but not
  sent: the chat's thumbs are local only. IDs are random 32-hex values; question/answer text, names, emails, IPs
  and Entra object IDs are never sent. The placement comes from the `telemetry` settings section:
  `factory_id` and `scale_set_id` (registered catalog IDs; default `factory.factory_id`/`factory.scale_set_id`),
  `project_number` (1-3 digits), `environment` (`dev`/`stage`/`prod`) and optional `store`. The live voice pipeline
  writes `project_number` and `environment`, and the catalog IDs from `aifactoryAgentFactoryId` /
  `aifactoryAgentScaleSetId`. If any of the four is missing, no event is sent and one warning is logged.
  Events are never sampled (log records carry no sample rate; `enable_trace_based_sampling_for_logs=False`), so
  each row has `ItemCount` 1. Keep ingestion sampling off on the Application Insights resource.
- For access failures, inspect the exact requesting user grant, token audience,
  service-role propagation, private DNS and the active scope. Do not enable
  public access or grant Contributor as a shortcut.
- Teardown requires a separately approved exact manifest: this application's
  revisions, its managed identity/role assignments, task-owned index/container
  contents, owned agent versions and owned model deployment if no other workload
  uses it. Preserve Foundry, Search, storage, Cosmos, Key Vault, Container Apps
  environment, networking, Entra groups and all unrelated resources. Deleting
  the resource group is never an appropriate teardown command.

## Costs and service tiers

Pricing assumptions: USD retail, Sweden Central, 730 hours/month, before free
grants, discounts and taxes. Azure Retail Prices API observed active Container
Apps rates of $0.000024/vCPU-second and $0.000003/GiB-second. One continuously
active 0.5-vCPU/1-GiB app is approximately **$39.42/month** for compute alone.
Replica counts are configurable; scale-to-zero reduces compute but introduces
cold starts. Private access still requires the factory's private connectivity.

Existing Basic Search is reused unchanged. A separate Basic unit was priced at
$0.101/hour ($73.73/month); three S1 units at $0.336/unit-hour would be
$735.84/month, **not** a change authorized or performed by this implementation.
Production availability/isolation may require separately approved replicas,
partitions or dedicated services.

Model/embedding usage, storage, monitoring, requests and existing environment
charges are additional. GPT 6.1 prices were not present in the queried retail
records; the public pricing page exposed placeholders. No total model price is
invented. Use your verified agreement/calculator rates and actual usage.

Optional live voice adds Azure Voice Live usage (see [Live voice](#live-voice-optional)),
billed by speech tier and audio duration; it is off by default.

## Automated tests and evaluations

Use the repository's existing pytest runner; live evaluations are separate from
mocked unit tests. `evaluations.json` covers both audiences, release/current/live
distinctions, unsupported instructions, injection, unauthorized scope, unapproved
writes, arbitrary shell and live state. Tests cover schema/authorization, approval
replay/concurrency, corpus changes/deletions, failure-safe manifests and portability.

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests
```

See `deployment-status.json` for observed deployment/evaluation evidence and the
explicit separation between demonstrated, unexercised and blocked capabilities.