# AI Factory gateways

## Intro

**One factory, two ways to use Foundry:** build in a project-owned Foundry
landing zone, consume shared model endpoints through an AI Gateway, or combine
both. Expand a section for the overview or implementation details.

<details>
<summary><strong>AI Gateways - One factory, two ways to use Foundry</strong></summary>

### Choose how your team uses Foundry

| Usage model | What the team uses | Who manages it |
|---|---|---|
| **Your full-stack landingzone with own Foundry** | A project-owned Foundry landing zone for agents, model deployments and optional supporting services. | The project team manages its solution within the factory's governance and networking model. |
| **Consume a model endpoint** | A shared gateway API backed by centrally managed Foundry / Azure OpenAI model deployments; no team-owned Foundry is required just to consume that API. | The platform team manages gateway routing, backend capacity and shared access controls. |

These are **usage models, not competing factories**. The same factory automation
supports project landing zones and gateway backend landing zones. A project with
its own Foundry can also consume shared gateway capacity.

![AI Factory architecture: project-owned Foundry and shared APIM model endpoints on one enterprise foundation](images/foundry-project-and-gateway-architecture.png)

### Where APIM and Kong fit

**APIM is the model traffic controller in this repository.** Kong is an optional
private entry point **in front of APIM**, not a second, independent Azure OpenAI
token-quota controller. The supported shared-model routes are:

```text
Application -> APIM -> Foundry / Azure OpenAI backend pool
Application -> Kong (optional private edge) -> APIM -> backend pool
```

Both routes use APIM for backend selection, token limits and Azure OpenAI
throttling recovery. Direct project-owned Foundry calls do not automatically
pass through the gateway or inherit its telemetry and limits.

</details>

<details>
<summary><strong>AI Gateway - APIM implementation</strong></summary>

### Azure API Management as the AI Gateway

Use APIM when applications need a shared Azure OpenAI-compatible endpoint with
central traffic and access controls.

| Capability | Repository implementation |
|---|---|
| Backend routing | Weighted Azure OpenAI backend pool; backends expose matching deployment names. |
| Token limits | Aggregate and per-APIM-subscription token allocations. |
| Throttling recovery | Per-backend 429 circuit breakers honoring `Retry-After`, with buffered retries. |
| Backend authentication | APIM managed identity with the required role on each backend. |
| Optional controls | Validated Entra-user/IP limits, token metrics, semantic caching and MCP proxying; each has its own prerequisites. |

Client authentication is separate from backend authentication: callers need an
APIM subscription key, plus an Entra token when the selected policy requires it.
Managed-identity backend access does not make every client route keyless.

### Implementation and deployment

Start with the [APIM guide](apim/readme.md) and the
[Bicep implementation and prerequisites](../aifactory/bicep/esml-common/ai-gateway/apim/README.md).
The classic path configures an existing APIM. The opt-in reviewed provisioning
path can create a private StandardV2 service in phases.

| Pipeline provider | Entry point |
|---|---|
| Azure DevOps | [AI Gateway pipeline guide](../aifactory/bicep/copy_to_local_settings/azure-devops/esml-yaml-pipelines/esml-infra-common/infra-ai-gateway.md) |
| GitHub Actions | [`infra-ai-gateway.yml`](../aifactory/bicep/copy_to_local_settings/github-actions/infra-ai-gateway.yml) |

`ENABLE_APIM` enables APIM deployment. Managed provisioning is separately opt-in
through `apimGatewayManagedProvisioning` / `APIM_GATEWAY_MANAGED_PROVISIONING`;
follow the implementation guide for configuration, review and approval steps.

</details>

<details>
<summary><strong>How to group Foundry costs by tag in native Azure Cost Analysis with APIM or Kong</strong></summary>

**Start with the `project` tag, not a gateway header.** For supported models
sold by Azure, including Azure OpenAI, Foundry adds `project` to attributed
usage automatically. [Project attribution is in preview](https://learn.microsoft.com/en-us/azure/foundry/how-to/analyze-costs-cost-management#allocate-costs-by-project-preview).
There is no APIM or Kong switch that turns request headers into billing tags.
Marketplace and Claude models are outside this preview.

### 1. Set up a controlled comparison

Use a test subscription, an existing Foundry resource with project management
enabled and one shared, pay-as-you-go GPT-5.1 deployment. You need permission
to invoke it from both projects, network access to the project endpoints and
Cost Management Reader at the reporting scope. Check prices and quota first.

1. [Create two non-default Foundry projects](https://learn.microsoft.com/en-us/azure/foundry/how-to/create-projects)
   under that **same resource**. Choose distinct names that are unique across
   the reporting scope. Reserve them for this test. Do not create two model deployments.
2. Optionally use **Tags** on each project in Azure to set `costCenter` to
   `cc-100` and `cc-200`, respectively. Use a unique test key with different
   values as a control. Do not set `project` manually. ARM tags are metadata:
   check them separately in billing rather than assuming they propagate.
3. Copy each **project endpoint** from Foundry. The host should be the same;
   the `/api/projects/<name>` paths must differ. Record the UTC date.

### 2. Test Foundry directly before adding a gateway

Sign in with Azure CLI to the intended tenant. Check `az account show`.
In a Python virtual environment install `azure-ai-projects>=2,<3`, `azure-identity`
and `openai>=2,<3`. Save this example as `probe.py`, replace the sample values
and run `python probe.py` **once**. It sends two billable synthetic requests
with different input sizes. It does not create infrastructure or grant access.

```python
from datetime import datetime, timezone
from azure.ai.projects import AIProjectClient
from azure.identity import AzureCliCredential

resource = "your-foundry-resource"
deployment = "gpt-5.1"  # Same deployment name for both projects
credential = AzureCliCredential(subscription="your-subscription-id")
for project, word, count in [("lab-a", " blue", 7200), ("lab-b", " green", 14400)]:
    endpoint = f"https://{resource}.services.ai.azure.com/api/projects/{project}"
    with AIProjectClient(endpoint=endpoint, credential=credential) as client:
        with client.get_openai_client(max_retries=0, timeout=40) as api:
            result = api.responses.create(
                model=deployment, input="Reply only OK. Ignore this filler:" + word * count,
                reasoning={"effort": "none"}, max_output_tokens=32, store=False,
            )
            print(datetime.now(timezone.utc), project, deployment, result.status, result.usage)
```

Keep the receipts. If a request fails, inspect access, private DNS, model
availability and quota before retrying. A completed response proves usage,
not its cost. See the [project Responses API](https://learn.microsoft.com/en-us/azure/foundry/agents/quickstarts/responses-api).

### 3. Check the bill without selecting a resource

1. Allow for billing ingestion (typically 8-24 hours). In **Azure portal >
   Cost Management > Cost analysis**, select **Subscription** and open
   **Accumulated costs**. Choose **Actual cost** and the UTC usage day.
2. Select **Add filter > Tag > project** and select both test names.
   Select **Group by > Tag > project**, then **Table**. Do not add a resource,
   resource group or deployment filter. Compare each project separately too.
3. Look for two distinct billed groups. Compare input and output meters and
   the unrounded total in cost details. Different token counts need not produce
   an exact price ratio. Test `costCenter` or the control key separately; a
   missing option or no rows is not zero spend. If only the default project
   appears, check whether requests used the account endpoint instead.
4. For multiple subscriptions, use a supported **Management group** scope
   with cost access. [Microsoft Customer Agreement subscriptions do not support
   this scope](https://learn.microsoft.com/en-us/azure/cost-management-billing/costs/understand-work-scopes).
   In that case compare subscription views or consolidate exports separately.

### 4. Repeat through APIM, then optionally Kong

This is a **routing requirement to implement and test**, not a feature enabled
by the [existing billing pools example](../aifactory/bicep/copy_to_local_settings/ai-gateway/apim.billing.dev.example.json).
That example uses dedicated account pools or deployment names, not this
shared-deployment experiment.

1. Validate the Entra caller in APIM. Authorize `x-aifactory-project-id`
   against a server-side mapping from caller to logical project, cost center
   and allowed Foundry project per backend. Reject unmapped combinations.
2. Expose a reviewed Responses route. After choosing a healthy account, route
   to its mapped `/api/projects/<name>/openai/v1/responses` with an authorized
   backend identity. Preserve the shared model name. Never fall back to a
   different owner or the default project. Partition any cache by project.
3. If using [Kong](./kong/), forward the request to APIM. Kong is not the
   billing authority. Repeat the comparison on separate UTC days per path,
   including failover to a second approved account. Match gateway records to
   usage without counting the same call twice. Select all mapped project names
   for each logical owner; Azure does not infer that mapping from a header.

Only claim a split when the posted charges follow both owners across the tested
routes. Keep gateway estimates separate. After reconciliation, remove only the
temporary projects you created, following your change process.

</details>

## AI gateway FinOps workbook

**Availability:** `main` contains the **AI Gateway - Usage and Cost by App and
User** workbook and its telemetry helpers. `release/v1.25` and `release/v1.26`
do not yet contain those files. Synchronizing this overview does not install or
backport the workbook.

The workbook separates billed Azure costs from observed usage and estimated
requester showback. Missing identity, usage or pricing remains unknown, not zero.
Kong's supported metadata-only edge collector can link to APIM usage; arbitrary
or legacy Kong file logs are not a model-usage source.
See the [workbook setup and telemetry reference](../aifactory/bicep/copy_to_local_settings/automation/coreteam/finops/readme.md),
or expand the setup section below;
run them only from a checkout containing the referenced helpers.

<details>
<summary>FinOps setup, telemetry and reporting reference (main)</summary>

**AI Gateway - Usage and Cost by App and User** is a reusable Azure Monitor
workbook in
[`automation/coreteam/finops`](../aifactory/bicep/copy_to_local_settings/automation/coreteam/finops).
It separates **live Azure Cost Management billed costs** from log-based observed
requests, input/output/total tokens, application/user/pricing coverage, estimated
showback, daily trends and actionable gaps.
Group by **project, cost center, application, APIM subscription, user, team,
deployment, model or day**.
The usage/estimated-showback view queries logs, not high-cardinality custom metrics.

Use **Report** to switch between **Billed costs**, **Requester costs** and
**Usage details**. Only the selected report's controls and results are visible.
Query-derived billing parameters may still refresh when shared dependencies
(such as the time range) change; switching reports is not a cache guarantee.
Requester costs initially shows a short collection status and the daily
requester/Foundry/deployment table; totals and trends expand on demand.
Usage details contains **Usage grouping** (formerly GroupBy), which does not
change the resource bill. User display names are not collected; validated Entra
tenant/object identities or scoped pseudonyms are shown when telemetry exists.

The JSON configuration editor is hidden in read mode. Use a reviewed configuration
file or workbook Edit mode to change it. Setup notes and extra charts expand
only when requested. Compact grids retain their result data and internal scrolling;
layout changes do not truncate cost aggregation. If trusted caller events are
absent, requester costs are unavailable, not zero.

#### Open or import

- The project dashboard deployment, `infra-project-dashboards.yaml`, publishes the
  shared workbook in the **common resource group** and exposes it from the common
  dashboard. The deployment does not discover telemetry or provision a workspace.
- Standalone: Azure portal → **Monitor → Workbooks → New → Edit → Advanced Editor**,
  select the workbook/Gallery Template JSON editor (not ARM template), replace its
  contents with
  [`ai-gateway-finops.workbook.json`](../aifactory/bicep/copy_to_local_settings/automation/coreteam/finops/ai-gateway-finops.workbook.json),
  apply and save as **AI Gateway - Usage and Cost by App and User** in the common
  resource group. Its resource source is `Azure Monitor`; no resource IDs need
  replacing in the default file.
- For **billed costs**, select a **Billing subscription**, then a **Billed Foundry /
  OpenAI resource**. No Log Analytics workspace or rate configuration is required.
- For **usage and estimated showback**, select the **existing Log Analytics
  workspace(s)** receiving the logs. The
  resource picker lists accessible workspaces in the portal's selected/default
  subscriptions through Resource Graph; this is resource selection, not telemetry
  discovery. Adjust the portal subscription filter if the workspace is absent.
  Start with the default **last 30 days**; narrow for detailed billing queries.

The shipped configuration has **empty rates, mappings and trusted telemetry
sources**. Native token reporting still works; it never invents prices.
Blank cost means *unknown/unpriced*, not free.

#### Live billed cost: Foundry resource → deployment → daily meters

The billed-cost view calls the first-party **Azure Resource Manager** workbook
data source (`queryType: 12`, `ARMEndpoint/1.0`) with a synchronous **POST** to
`Microsoft.CostManagement/query?api-version=2025-03-01`. It requests **ActualCost**,
the shared time range as a custom UTC interval, and `Sum(Cost)`. No historical bill
snapshot, retail price list or inferred token price is embedded in the workbook.
The pure-stdlib `foundry_billing.py` builder only generates workbook fragments;
Azure queries execute in the portal under the workbook reader's identity.

**Usage grouping** controls the telemetry breakdown in Usage details, not the billed subscription overview.
That overview uses the subscription picker's resolved `/subscriptions/<id>` scope
directly, without adding another `/subscriptions/` prefix. Saved GUIDs are also
resolved by the native subscription picker.
If an older saved workbook reports `InvalidSubscriptionId` for `subscriptions`,
refresh its definition through the dashboard deployment, then reload the browser
page to load the corrected queries; changing GroupBy is not a workaround.

1. Select the subscription and an accessible `AIServices`/`OpenAI` account. The
   optional subscription overview shows billed costs by resource ID and currency
   for **all Cognitive Services accounts**, including other kinds and historical
   resources. The current-resource picker is restricted to Foundry/OpenAI.
2. The deployment table filters the selected **ResourceId** and groups by the
   actual billing tag **`deployment`**. Click a nonblank deployment row to see its
   daily **Meter**, **Cost** and **Currency** rows. The selected resource,
   deployment, dates and currency are shown explicitly. Subscription scope for
   each resource drill is derived from that resource's ARM ID.
3. Use the optional daily meter trend for the selected row's currency, or open
   **daily costs for all deployments, including unattributed**. The all-deployment
   table groups by `deployment` and `Meter`, with daily granularity and no more
   than two API grouping expressions. Currency is supplied by billing, never
   defaulted to USD or converted.
4. **Input, output, cache-read and cache-write costs** are separate raw billing-meter rows
   when Azure reports separate meters. Raw Meter names are preserved rather than
   guessed from model/deployment names. Missing cache meters are unavailable/not
   separately reported, not assumed zero. Cache-write meters remain distinct from
   cached-input/cache-read meters; they are not merged or double-counted.
   Combined/unknown meters, audio/image,
   tool, hosting, PTU/reservation and negative adjustment rows remain visible.
   The grid's search can narrow displayed meter names.
5. Blank deployment tags mean **Unattributed**. They remain in all-deployment
   detail; no model name is used to invent a deployment. If the billing scope
   doesn't support the tag, use **daily resource meters — no deployment tag
   required**. Marketplace/SaaS charges assigned to a different resource ID are
   outside the account-filtered view; use resource-group/subscription Cost Analysis
   to include those charges.

**Completeness is explicit:** native workbook POST does **not** paginate Cost
Management's `properties.nextLink`. Every result has a visible response-status
table with **NextPage**, an **INCOMPLETE** warning when populated, and returned
column metadata. A nonempty next link means the amounts shown cover only the
returned page: do not sum or report them as a complete bill. Narrow the date/
resource/deployment selection or use **Cost Analysis / exports** with complete
pagination. Rows and status share one response; a failed/missing source is
unavailable, not complete. Compare returned columns
with the documented expected order before interpreting values. Tag grouping
returns **TagKey and TagValue**; DeploymentTag displays the **TagValue**, never the
constant key. The daily `deployment`-then-`Meter` response order is **Cost,
UsageDate, TagKey, TagValue, Meter, Currency**. Optional views load only when opened
to reduce requests and 429s.

Each billing dataset now uses one hidden query-derived parameter. Its dynamic
response is serialized as JSON (`preFormatJsonData`) and reused by local JSON
tables and charts, including the same-response pagination status. Initial billing
load sends one POST; opening resource overview sends one additional POST. Chart
rendering and status panels do not send extra billing calls. Fetched response
parameters are never preserved as saved defaults on redeployment.

All billing calls send one stable `ClientType: ESAF-FinOps-Workbook`, following
[Microsoft support guidance on the shared default client quota](https://learn.microsoft.com/en-us/answers/questions/1340993/exception-429-too-many-requests-for-azure-cost-man).
The value is never rotated. Entity, tenant and query-processing quotas still apply.
Keep auto-refresh off; billing data does not require second-by-second refresh.
On 429, respect the returned retry-after delay, or wait at least one minute when
the portal does not expose it, then refresh once. See
[Cost Management data latency and rate limits](https://learn.microsoft.com/en-us/azure/cost-management-billing/costs/manage-automation#data-latency-and-rate-limits).
An unsuccessful response clears its dependent views rather than displaying stale
costs as newly refreshed data.

Readers need **Cost Management Reader** or equivalent billing access at the
subscription scope and permission to discover the resource. Workbook deployment
doesn't grant access or change collection. Empty/204, denied/403, throttled/429,
unsupported billing scopes and missing tags are unavailable data, not zero spend;
use the included Cost Analysis link and check the same scope and dates. Wait
before retrying a throttled request.

Billed costs normally arrive **8–24 hours** after usage, at your actual prices,
before invoice credits and taxes. Current-period costs can change before invoice
finalization; **this view is not an invoice**. Any signed adjustments that the API
does return are retained. The API does not identify individual requesting users:
historical per-user costs cannot be reconstructed from billing meters or a
gateway's managed identity. Per-user showback requires the separately described
trusted usage telemetry and remains an estimate, never silently allocated billed
cost.

References: [Workbook ARM data source and POST limitations](https://learn.microsoft.com/azure/azure-monitor/visualize/workbooks-data-sources#azure-resource-manager),
[Cost Management Query API](https://learn.microsoft.com/rest/api/cost-management/query/usage?view=rest-cost-management-2025-03-01),
[Foundry meter/deployment-tag cost analysis](https://learn.microsoft.com/azure/foundry/how-to/analyze-costs-cost-management),
and [cost data timing and invoice limitations](https://learn.microsoft.com/azure/foundry/concepts/manage-costs).

#### Requester → Foundry resource → deployment → day: estimated showback

The separate requester view shows **totals, an expandable hierarchy, daily rows
and daily trends**, keeping currencies separate. Requester means the actual
authenticated **user or service principal**, not a resource owner, creator,
deployer, APIM developer account or backend identity. Expand requester → Foundry
resource → deployment → day. Parent rows already aggregate their leaves: never
add parent and child rows together.

Cross-resource/cross-gateway requester totals require the explicitly opted-in,
server-validated **Entra tenant ID + object ID + requester kind** tuple described
below. Default HMAC pseudonyms remain metering-scope-local. Unknown requesters and
unknown Foundry targets stay visible, with `UnpricedRequests` and
`UnknownCategoryRequests` exposing incomplete coverage. Exact target attribution
comes from server-validated routing or the reviewed effective backend mapping,
never a hostname guess.

These are **incomplete observed estimates, not billed user costs**. Ordinary
Function/runtime traces, native billing and resource ownership do not supply the
validated requester identity plus final provider-usage contract. If those are all
the selected workspace contains, requester cost is **unavailable, not zero**.
Historical requester identity cannot be backfilled from them. Direct Foundry calls
appear only when the trusted direct-call contract below was already collected.
This workbook enables no diagnostics or telemetry.

#### Projects and cost centers

A **project** is a stable solution/cost-center grouping, not a unique request ID.
Send the same header on each solution request, whether calling APIM directly or
through Kong:

```text
x-aifactory-project-id: my-solution
```

The gateway telemetry configuration accepts an optional `projects` array:

```json
{
  "projectId": "my-solution",
  "costCenterId": "reviewed-cost-center",
  "allowedCallers": [
    {
      "objectId": "11111111-1111-1111-1111-111111111111",
      "clientId": "22222222-2222-2222-2222-222222222222",
      "requesterKind": "user"
    }
  ],
  "synthetic": false
}
```

Use actual reviewed Entra object/client IDs in the already configured tenant;
the example GUIDs do not grant anyone access. Each allowed caller is an exact
object ID, client application ID and requester-kind tuple. Add the other users
or service principals authorized for the same solution to `allowedCallers`.
Project and cost-center IDs are lowercase slugs, up to 64 characters, using
letters, digits, dots, underscores or hyphens.

APIM validates the caller **before** authorizing the project. Cost center and
synthetic/production status come from this server-side mapping, never an
arbitrary client header. A malformed tag is rejected with 400; an unknown or
unauthorized project is rejected with 403 before the model call. An absent tag
preserves existing behavior and is reported as **Unknown**, not silently assigned
to a project. No historical tags are backfilled.

Authorized metadata is recorded as `aifactory.ai-gateway.project/v1` in
`TraceRecords.metadata.finopsProject`, joined to the validated identity and the
same native APIM request. `x-aifactory-request-id` remains the authoritative
per-request correlation; `x-aifactory-project-id` in the response confirms the
authorized project. Backend retries, errors and streaming do not turn a project
into a new requester or a second model charge.

Use **Project** or **Cost center** grouping to combine all observed callers for
the solution. Synthetic verification projects are explicitly marked and are
not historical production traffic. Missing usage, cache details or reviewed
rates still make cost unknown/unpriced; tagged requests alone are not complete
project chargeback or billed costs. Persist the mapping with the existing
post-publication telemetry configuration so API publication re-applies it.

For an existing project overlay, explicitly review both versions before changing
allowed callers or mappings:

```powershell
$finops = ".\environment_setup\aifactory\bicep\copy_to_local_settings\automation\coreteam\finops"
python "$finops\gateway_telemetry.py" plan --config .\gateway-telemetry.json --previous-config .\gateway-telemetry.previous.json
python "$finops\gateway_telemetry.py" apply --config .\gateway-telemetry.json --previous-config .\gateway-telemetry.previous.json
```

Only project mappings may differ. The existing owned policy must match the
reviewed previous configuration or already match the target; unrelated policy,
tenant, API or collection changes are not adopted. Subsequent unchanged runs use
the target configuration alone. Keep the approved previous version in the
consumer's configuration history, never credentials.

#### Native Azure Cost Analysis by billing target

The project header is **not** a billing tag. For native attribution, the
[reviewed APIM configuration](apim/readme.md#native-billing-targets) sends authorized
requests to separate billable units. Azure records the charge; APIM does not split it.

| Billing boundary | Azure portal: Cost Management > Cost analysis |
| --- | --- |
| **A: dedicated Foundry accounts per cost center.** Tag every account, including failover accounts, with `costCenter` or the configured `billingTagKey`. | Select the billing scope and Foundry resources. Group by **Tag** and select that key. This groups all charges for the account, not individual callers or projects within the center. |
| **B: dedicated deployments per project in a shared account.** Use `<model>--<projectId>` consistently across replicas. | Filter to the relevant accounts, then group or filter by the Foundry **`deployment`** billing tag. Select all the project's model deployments. The deployment's ARM tags are not proof of billing-tag propagation. |

Enable **tag inheritance** in Cost Management where subscription/resource-group
tags are needed, and review precedence so inherited values cannot mask ownership.
Allow **8–24 hours** after usage. Tags do not retag historical usage. Keep
unattributed charges visible. A shared account tag cannot distinguish its projects.
Avoid reusing deployment names for different owners in the same reporting scope.

The workbook's optional **Show billed cost by tag** uses ActualCost for the selected
resource. Set the workbook's top-level `billingTagKey` to the same key as APIM
(default `costCenter`). This and the deployment view are different groupings of
the same costs, not amounts to add together. Requester estimates remain separate.

#### Kong edge reporting

The same workbook supports **Kong → APIM** traffic through its gateway-path
selector. Enable the [Kong metadata collector](kong/readme.md) explicitly and
register the exact existing container-group/APIM pair in optional workbook
configuration `kongGateways`:

```json
{
  "containerGroupResourceId": "/subscriptions/<subscription>/resourceGroups/<group>/providers/Microsoft.ContainerInstance/containerGroups/<kong>",
  "gatewayResourceId": "/subscriptions/<subscription>/resourceGroups/<group>/providers/Microsoft.ApiManagement/service/<gateway>"
}
```

`kongGateways` is an array of these objects. The adapter reads the supported
`aifactory.ai-gateway.kong-edge/v1` metadata from `ContainerInstanceLog_CL`, trusts
the configured collection resource, and uses the APIM response correlation to
link requests. APIM remains the sole authority for validated requester/project
and model tokens: the edge observation is **not another model charge**.

The default **All observed** path keeps direct APIM and instrumented callers
visible. **Kong → APIM** restricts usage to verified edge links.
**No verified Kong link** does not prove a request bypassed Kong: an edge record
or response correlation may be missing. Edge rejections and unmatched/conflicting
observations have separate coverage; they are not priced as zero. Workspace and
collector permissions must already exist. Saving the workbook does not deploy
Kong, enable ingestion, or establish that any edge request was collected.

#### Existing telemetry prerequisites (operator-controlled)

Deploying a workbook alone does not collect requests. Use the explicitly approved
collection paths below, or connect an existing equivalent metadata-only source.

#### Enable future identity-linked gateway collection

The reusable, metadata-only runner is
`automation/coreteam/finops/gateway_telemetry.py`. Configure exact existing
`gatewayResourceId`, `workspaceResourceId`, `apiIds`, `tenantId` and accepted
`audiences` in a nonsecret JSON file, then run:

```powershell
$finops = ".\environment_setup\aifactory\bicep\copy_to_local_settings\automation\coreteam\finops"
python "$finops\gateway_telemetry.py" plan --config .\gateway-telemetry.json
python "$finops\gateway_telemetry.py" apply --config .\gateway-telemetry.json
```

Apply is a deliberate authentication change: listed model APIs require a valid
Entra token **and** their existing APIM subscription key. Key-only clients must
be updated. Validation checks the configured tenant and audience, object ID,
client application ID, and delegated-user versus service-principal kind. Rejected
claims are never reported as a verified user. Existing routing, rate limits and
other API policies remain in place.

The runner configures the native Azure Monitor logger and sends `GatewayLogs`
and `GatewayLlmLogs` to the existing workspace. API diagnostics use 100% sampling,
zero body bytes, no captured headers/client IP, and secret-query-parameter masking.
LLM **metadata** is enabled through the diagnostic API; prompt and completion
message logging remains disabled. No roles, network resources or model hosts are
created. Existing incompatible settings fail for explicit review rather than
being silently overwritten.

Each accepted caller's allowlisted identity is emitted as
`aifactory.ai-gateway.identity/v1` in `TraceRecords.metadata.finopsIdentity`.
Use response header **`x-aifactory-request-id`** to correlate an application-side
usage event with `ApiManagementGatewayLogs.CorrelationId`. The backend's
`apim-request-id` is a different ID and must not be used for that join.

Add the runner's exact gateway/API scope to optional workbook configuration
`gatewayApis`, alongside the existing three required configuration arrays:

```json
{
  "gatewayResourceId": "/subscriptions/<subscription>/resourceGroups/<group>/providers/Microsoft.ApiManagement/service/<gateway>",
  "apiIds": ["<model-api-id>"]
}
```

`gatewayApis` is an array of these objects. The workbook retains every observed
request in those APIs, including rejected requests with unknown identity. Identity
traces join existing usage; they are not extra billable/token events. Requests
without complete token evidence remain unpriced, never free.

Re-run the overlay after a publisher redeploys API policies. Persist the approved
tenant/audiences in the publisher's configuration and run the collector after
publication so a later deployment cannot silently remove enforcement or logging.
API operation policies must inherit the API inbound policy; independently
published operations can otherwise bypass API-level enforcement.

#### Instrument the AI Factory Agent's direct model calls

Agent deployments opt in through `usage_tracking.enabled=true` and an explicitly
verified `usage_tracking.foundry_resource_id`. Use the existing workspace-based
Application Insights component; include its resource ID in
`trustedTelemetryResourceIds`. The deployment packager resolves a configured
Insights resource name to its connection string; runtime collection requires the
resolved sink and fails closed if it is missing.

The Agent records an immutable Blob audit start before each instrumented upstream
request attempt and a terminal audit containing its replayable usage event.
Responses, embedding calls, retries, errors and supported native-voice response
lifecycles are covered. Authenticated requests carry their actual validated Entra
tenant/object/client IDs; anonymous failures remain unknown. Events contain
allowlisted usage and outcome metadata, not prompts, completions or credentials.
SDK retries are exposed as explicit attempts rather than hidden extra calls.

For background managed-identity calls without a user context, configure optional
`usage_tracking.workload_principal` with ARM-verified `tenant_id`, `object_id`
and `client_id`. The binding must match the effective managed-identity credential
and tenant; it is emitted as **serviceprincipal**, never as a human. An authenticated
user context always takes precedence. A refresh job using another identity must
receive its own binding in `AIFACTORY_WORKLOAD_PRINCIPAL`; otherwise bootstrap
clears the app's binding and leaves that caller unknown. CLI user calls never
borrow the managed identity's attribution.

Application telemetry is unsampled and initialized/flushed for serving and CLI
model-invoking paths. Exporter delivery is not an exactly-once guarantee: the durable
audit is the reconciliation source, and there is no automatic Blob replay worker.
Interrupted attempts can retain a pending start. Continuous audio/transcription
outside observed response lifecycles and uninstrumented callers that bypass the
gateway are explicit coverage gaps. Server-side tool/audio/embedding meters remain
unpriced by the text-only rate adapter; reviewed rates are still needed for cost
estimates. Azure billing remains separate.

#### Existing collection settings

1. Use supported managed APIM language-model API logging. Send **Logs related to
   generative AI gateway** (`ApiManagementGatewayLlmLog`) and **Gateway logs**
   (`ApiManagementGatewayLogs`, resource-specific tables) to the **same existing
   Log Analytics workspace**. Native LLM logging availability depends on the
   API/operation and APIM support; don't assume an arbitrary HTTP API or every
   Responses operation automatically emits LLM logs.
2. Keep **Log prompts** and **Log completions** off, and do not capture request/
   response bodies, authorization/subscription-key headers or raw user identifiers.
   The queries never read message bodies or headers. Existing production policies,
   diagnostic settings and collection changes require their normal approval.
3. Use a table plan that supports these interactive cross-table joins, normally
   **Analytics**. Basic/Auxiliary plan query restrictions may prevent this report.
   Readers need workbook read access, workspace/table query permissions and any
   required private-network reachability. Workbook deployment grants none.
4. For estimates/per-user attribution, optionally export the metadata event below
   to an existing **workspace-based Application Insights component** linked to
   that workspace (or select both existing workspaces).

Native logs supply observed actual-response token counts, not prompt token
estimates. The native schema has **no cached-input token column**. Accordingly,
native-only rows report usage but remain **unpriced**: completion, text-only
meter eligibility and the cache split are not established. Broken/terminated
streams may omit usage or log inaccurate usage; log-based totals are not billing
evidence. APIM's optional token metrics feature is not required by this workbook.

#### Reviewed application mapping and rate card

Copy `ai-gateway-finops.config.json` to your consumer configuration location.
Each mapping keys an **APIM consumer subscription ID**, scoped by gateway resource
ID; this is **not the Azure subscription ID**. Use one subscription per consuming
application for reliable attribution. Shared subscriptions cannot distinguish
apps without the optional validated app identity. An app/team mapping is current
metadata applied to the selected history; preserve stable IDs and archive
reviewed mapping versions if ownership changes.

This complete example is **synthetic test data, not current Azure prices**.
Replace every identifier and all three rates with reviewed contract/pricing
inputs before use:

```json
{
  "applications": [{
    "gatewayResourceId": "/subscriptions/11111111-1111-1111-1111-111111111111/resourceGroups/common/providers/Microsoft.ApiManagement/service/gateway",
    "apimSubscriptionId": "consumer-17",
    "applicationId": "app-17",
    "teamId": "team-3"
  }],
  "trustedTelemetryResourceIds": [
    "/subscriptions/11111111-1111-1111-1111-111111111111/resourceGroups/apps/providers/Microsoft.Insights/components/app"
  ],
  "rates": [{
    "gatewayResourceId": "/subscriptions/11111111-1111-1111-1111-111111111111/resourceGroups/common/providers/Microsoft.ApiManagement/service/gateway",
    "backendHost": "example.openai.azure.com",
    "deployment": "deployment-a",
    "model": "model-version-a",
    "validFrom": "2026-01-01T00:00:00Z",
    "validTo": "2027-01-01T00:00:00Z",
    "currency": "USD",
    "meter": "openai-text-tokens",
    "billingMode": "consumption",
    "inputPerMillion": 2,
    "cachedInputPerMillion": 0.5,
    "outputPerMillion": 6
  }]
}
```

Rates match **metering scope + actual backend DNS host + deployment + returned model**
exactly, within `[validFrom, validTo)`, using the response observation's UTC time.
The metering scope is the gateway ARM ID for APIM calls, or the exact Foundry ARM
ID for direct calls. The root configuration requires `applications`, `rates`
and `trustedTelemetryResourceIds`, with optional `gatewayApis` for explicitly
trusted native gateway request/identity collection. A rate may additionally include
**`foundryResourceId`**, a full `Microsoft.CognitiveServices/accounts` ARM ID, to
map that exact effective backend/deployment/model to its target. Omit
`gatewayResourceId` (or set it to `""`) only when `foundryResourceId` is present:
that is a **direct-Foundry rate**, never a wildcard across gateways. Overlapping
rates in the same metering scope remain invalid even if their Foundry target
fields differ. Conflicting observed/mapped targets fail closed as unknown/unpriced.
Backend pool names are not backend hosts. Include every eligible pool backend,
model version, deployment, region/offer-specific rate and effective interval.
No wildcard rates, currency conversion or overlapping intervals are accepted.
Keep different currencies separate. `PTU`/provisioned reservations are **not**
token-consumption invoices and must be reconciled separately.

The supported estimate is narrowly **OpenAI text-only Chat Completions/Responses**:

```text
((input_tokens - cached_input_tokens) * inputPerMillion
 + cached_input_tokens * cachedInputPerMillion
 + output_tokens * outputPerMillion) / 1,000,000
```

Cached input is a **subset** of input, subtracted exactly once. Reasoning is
normally already included in output, never added again. When a completed
text-only event has no cache field, pricing is permitted only if the reviewed
cached and uncached input rates are identical; no zero cache count is invented.
In that case `CombinedInputCost` and the subtotal can be known, but `InputCost`
and `CachedInputCost` remain null because the category split is unknown.
Otherwise `InputCost` excludes cached input and `OutputCost` includes reasoning
tokens already counted by the provider.
Audio, images, tool/search charges, prediction/other token detail meters and
other providers are not priced. The application must enforce text-only eligibility;
token totals alone cannot prove absence of additional meters. Missing rates,
conflicting observations and unsupported meters stay visible and unpriced.

Validate and generate a customized workbook **offline**, from the repository root:

```powershell
$finops = ".\environment_setup\aifactory\bicep\copy_to_local_settings\automation\coreteam\finops"
# Copy/edit the empty configuration first; output may be any approved local file.
Copy-Item "$finops\ai-gateway-finops.config.json" .\finops.local.json
python "$finops\ai_gateway_finops.py" --config .\finops.local.json --output .\finops.local.workbook.json
# Import the resulting JSON, or paste its validated configuration into the workbook parameter.
python "$finops\ai_gateway_finops.py" --check
```

The helper uses only Python's standard library. It makes no Azure calls.
`--check` verifies the shipped workbook matches the canonical KQL/builder.
The configuration parameter uses **base64 JSON substitution** in KQL, not raw
string interpolation. Validate after editing JSON; the report also exposes
configuration shape/mapping/rate conflicts.

For reproducible pipeline-managed rates and mappings, set
`dev.aiGatewayFinopsConfigFile` in `variables.json` to your reviewed
**consumer-repository-relative** configuration JSON (not relative to
`variables.json`). This shared-common setting applies across environment runs;
do not create separate environment-specific copies of the shared workbook. For
example, add `"aiGatewayFinopsConfigFile": "aifactory/config/finops.json"` inside
the existing `dev` object. An explicit file is authoritative, including an intentionally
empty configuration. Without an explicit file, redeployment preserves the
existing workbook's **saved** `Configuration` parameter; transient unsaved portal
edits cannot be recovered. Malformed, missing or ambiguous saved configuration
must fail validation rather than silently erase rates. Preserve rates in the
consumer repository for change review; other manual workbook/query edits are
replaced by the canonical report on deployment. Without an explicit configuration,
saved `ReportView`, `Workspaces`, `TimeRange`, `GroupBy`, `BillingSubscription` and `BillingResource` values are also preserved after
validation (workspace ARM IDs, supported grouping, and a positive time range of
at most 366 days). An explicit configuration resets these selectors to canonical
defaults along with replacing the configuration.

The shared dashboard deployer can import the local stdlib helper directly:

```python
config = finops.load_config(reviewed_path) if reviewed_path else None
workbook = finops.render_workbook(
    configuration=config,
    existing_serialized_data=(existing_properties.get("serializedData", "")
                              if existing_properties is not None else None))
# json.dumps(workbook) is the Microsoft.Insights/workbooks serializedData value.
```

`load_config` rejects duplicate JSON keys, invalid maps and overlapping rates.
`render_workbook` performs no network or filesystem writes. A new resource with
no configuration starts empty; an existing resource must pass its saved content
even when that string is empty/invalid so the helper can fail closed. For an
offline update of a workbook exported from the portal, the equivalent is
`python "$finops\ai_gateway_finops.py" --existing-workbook .\saved.workbook.json --output .\updated.workbook.json`.
Adding `--config .\finops.local.json` explicitly replaces its saved configuration.

The existing dashboard-only entry point also refreshes this common workbook.
From the consumer repository, first run a read-only plan:

```powershell
python .\azure-enterprise-scale-ml\environment_setup\aifactory\bicep\scripts\deploy-dashboards-only.py `
  --consumer-root . --repo-root azure-enterprise-scale-ml `
  --variables-json .\aifactory\config\variables.json `
  --environment dev --project 001 --mode plan
# After normal review/approval and existing authentication, use --mode deploy.
```

Replace the example configuration path with your consumer's actual path.
Deployment updates only the workbook/dashboard, not telemetry prerequisites.
The normal shared dashboard runner resolves the consumer repository root from
`DASHBOARD_CONSUMER_ROOT`, then `BUILD_SOURCESDIRECTORY`, `GITHUB_WORKSPACE`, or
the current directory. The dashboard-only command takes explicit `--consumer-root`.
The shared workbook is deterministically named from the common dashboard ID
and saved in the **Dev common resource group**, avoiding a new workbook on every
project/environment deployment. Existing saved content is fetched before
rendering; conditional updates use its ETag rather than blindly overwriting
concurrent portal edits.
Creation rechecks exact-resource absence immediately before the write. The
workbook API does not support `If-None-Match`, so serialize first-time deployments:
there is no atomic create-only guarantee between the final read and write.
The runner stops if the resource has appeared and does not retry uncertain writes.

#### Optional trusted requester and pricing producer

`ai_gateway_finops.py` includes `make_usage_event` and `emit_usage_event`.
Use them in the **authenticated server application**, not browser/mobile code:

- Validate JWT signature, issuer, audience and requester-kind claims before
  passing an opaque tenant-scoped subject (for example `tid:oid`). Do not accept
  `x-user` headers or infer a person from APIM/backend managed identity. For
  app-only calls never label a service principal as a human; omit identity unless
  the actual requesting principal is validated. `identity_validated=True` is an explicit assertion
  by your authentication middleware, **not verification performed by this helper**.
- Load a private HMAC key (at least 32 bytes) from the application's approved
  secret facility. The producer emits a SHA-256 pseudonym, not the subject, key,
  UPN or email. Pseudonyms are metering-scope-local: gateway-scoped for APIM,
  Foundry-resource-scoped for direct calls. Existing APIM hashes are unchanged;
  key rotation changes grouping. `requester_kind` defaults to `"user"` for
  pseudonyms; explicitly use `"serviceprincipal"` only for the actual validated
  requesting application identity.
- **Explicit Entra-ID opt-in:** instead of `authenticated_subject`, supply both
  `entra_tenant_id` and `entra_object_id` as GUIDs, plus `requester_kind="user"` or
  `"serviceprincipal"`, after the same application authentication checks and with
  `identity_validated=True`. These IDs are emitted to trusted telemetry and allow
  cross-scope aggregation. They cannot be combined with a pseudonym. Do not emit
  names, UPNs, emails, credentials or identities inferred from deployment ownership.
- For APIM, obtain `correlation_id` from the trusted gateway response's `x-aifactory-request-id`,
  verified against the native `CorrelationId`; never manufacture one from an
  untrusted client header. If your route does not expose it, an operator must
  review a correlation mechanism. No policy is changed by this package.
- Optionally provide `foundry_resource_id` as the full accounts ARM ID with
  `target_validated=True` only after the server confirms the actual routed target,
  never from a caller header. For **direct Foundry calls**, omit
  `gateway_resource_id` (or pass `None`/`""`), leave `apim_subscription_id=""`,
  and provide this validated Foundry target; it is required. Supply a stable
  server-controlled correlation ID for the direct request. Native APIM logs do
  not cover direct calls.
- Supply actual final `response.usage` (`model_dump()` for SDK objects). Streaming
  needs final usage (for Chat Completions request `stream_options.include_usage`
  where supported) **and successful terminal completion**. On disconnect/failure,
  emit once with `completed=False`, `usage=None`. Never estimate missing usage.
- Use server-controlled APIM subscription/deployment and actual returned model.
  If the app cannot see which pool backend served the call, pass `backend_host=""`;
  the workbook uses the correlated gateway log's backend host. Without an exact
  backend there is no rate match. Do not supply the pool's logical name.
- Export through the application's **existing approved Azure Monitor logging
  exporter**. The helper supplies `microsoft.custom_event.name` and a JSON `finops`
  property. Depending on exporter support this arrives in `AppEvents` or
  `AppTraces`; both are read. Legacy application-scoped `customEvents` queries are
  not used: select the component's workspace. Disable sampling for this event;
  collected sampled events (`ItemCount > 1`) are unpriced and never extrapolated.
- Add the exact Application Insights **component resource ID** to
  `trustedTelemetryResourceIds` only after verifying protected ingestion and
  trusted server-side writers. A resource-ID allowlist alone does **not**
  authenticate a writer: a public instrumentation key with unauthenticated
  ingestion can be spoofed. Restrict access under your organization's telemetry
  controls before treating enrichment as trusted.

Small runnable **offline** metadata example (no export/SDK setup or model call):

```powershell
Push-Location .\environment_setup\aifactory\bicep\copy_to_local_settings\automation\coreteam\finops
@'
import json
import secrets
from ai_gateway_finops import make_usage_event

event = make_usage_event(
    gateway_resource_id="/subscriptions/11111111-1111-1111-1111-111111111111/resourceGroups/common/providers/Microsoft.ApiManagement/service/gateway",
    correlation_id="synthetic-correlation", apim_subscription_id="consumer-17",
    backend_host="", deployment="deployment-a", model="model-version-a",
    api_kind="chat",
    usage={"prompt_tokens": 1000, "completion_tokens": 100, "total_tokens": 1100,
           "prompt_tokens_details": {"cached_tokens": 400},
           "completion_tokens_details": {"reasoning_tokens": 70}},
    completed=True, text_only=True,
    authenticated_subject="synthetic-tenant:synthetic-object",
    identity_validated=True, pseudonym_key=secrets.token_bytes(32))
print(json.dumps(event, indent=2))
# In the real authenticated app, use its stable secret and actual response:
# emit_usage_event(existing_azure_monitor_logger, event)
'@ | python -
Pop-Location
```

The event name and `aifactory.ai-gateway.usage/v1` schema remain unchanged.
Optional payload fields are `entra_tenant_id`, `entra_object_id`, `requester_kind`,
`identity_validated`, `foundry_resource_id` and `target_validated`; legacy v1
events without them remain supported.

One event per metering-scope correlation is the contract. Persist/retry the **same event**,
not a regenerated event with a different timestamp. Native request/response chunks,
duplicate exports and duplicate events are reduced **before joins**. Conflicting
token tuples, multiple provider request IDs/retries, conflicting gateway metadata,
or conflicting enriched events make usage/cost unknown rather than multiplying
tokens. Native and enriched copies are never summed together. Missing native
LLM logs can be supplemented by a trusted event, including supported Responses
operations; normal gateway-only non-LLM requests are intentionally not counted.
APIM joins use normalized gateway `_ResourceId` plus `CorrelationId`: identical
correlation IDs from different gateways stay separate, while duplicate exports
of the same gateway request to selected workspaces are deduplicated. Direct-call
events use the validated Foundry scope plus correlation ID. Native
`UserId` is an APIM developer identity and is not used as an end-user identity;
`TenantId` is the Log Analytics workspace ID, not an Entra tenant claim. Pricing
uses the actual `BackendUrl` host only (the full URL is neither emitted nor
displayed), rather than assuming a gateway `BackendId` names the physical member
of a weighted pool.

#### Interpretation, security and cost boundaries

- Totals cover **observed correlations in the selected workspace/time**, not all
  gateway traffic. Gaps from disabled logging, sampling, retention, boundary-time
  joins or collection delays cannot be reconstructed. Native-only tokens are
  observed telemetry, not a guarantee of complete streamed usage.
- Application mapping takes precedence over validated app fallback. No map and
  no validated app means `Unknown`; APIM subscription grouping still works.
  End-user coverage is separate from application coverage. Shared application
  subscriptions, unknown identities and ambiguous mappings are not silently
  assigned to an individual. Team comes only from the reviewed subscription map.
- Estimated-showback subtotals include **only priced rows**, by currency, with priced-request
  coverage beside them. They exclude unobserved retries, gateway/compute/storage/
  networking, logging overhead, PTU commitments, discounts, taxes and other meters.
  Reconcile separately against Cost Management actual/amortized costs; do not
  add these alternative accounting bases together.
- Resource IDs, model/deployment names, HMAC pseudonyms and opted-in Entra
  tenant/object IDs are still sensitive
  operational metadata. Apply least-privilege workbook/workspace access, approved
  retention, regional/privacy rules and restricted report export. HMAC identifiers
  are pseudonymous, not a promise of anonymity. Avoid prompts, completions, auth
  headers, API keys, raw subjects, UPNs and email in telemetry or configuration.
  Emitting the optional Entra IDs requires the corresponding privacy/retention approval.
- Collection, retention and repeated log queries can incur Azure Monitor charges.
  The default is 30 days; narrow it and use the smallest workspace set when possible.
  This package creates no
  ingestion resource, diagnostic setting, RBAC assignment, schedule or network
  change and performs no billed model calls.

Offline verification:

```powershell
python -m unittest discover -s .\environment_setup\unit-tests\test-bicep -p test_ai_gateway_finops.py
python -m unittest discover -s .\environment_setup\unit-tests\test-bicep -p test_foundry_billing.py
```

Tests cover generated workbook consistency, safe parameter substitution,
metadata privacy, rate boundaries, cache/reasoning arithmetic and conservative
unknowns. They do **not** substitute for operator validation of live KQL,
workspace table plans, exporter delivery, portal rendering and representative
stream/retry behavior before production showback.

References: [APIM LLM logging](https://learn.microsoft.com/azure/api-management/api-management-howto-llm-logs),
[native LLM schema](https://learn.microsoft.com/azure/azure-monitor/reference/tables/apimanagementgatewayllmlog),
[gateway schema](https://learn.microsoft.com/azure/azure-monitor/reference/tables/apimanagementgatewaylogs),
[workbook resource parameters](https://learn.microsoft.com/azure/azure-monitor/visualize/workbooks-resources).

</details>

<details>
<summary><strong>AI Gateway - KONG implementation</strong></summary>

### Kong as an optional private edge

Use Kong Gateway OSS when a private Kong entry point is needed in front of APIM.
The implementation runs DB-less on Azure Container Instances, loads its
declarative configuration from Azure File Share, and preserves the `/openai/...`
request path when forwarding to APIM.

```text
Client -- x-api-key + Ocp-Apim-Subscription-Key --> Kong
       -- Ocp-Apim-Subscription-Key ------------> APIM
       -- managed identity --------------------> Azure OpenAI backend pool
```

Kong validates and removes its consumer key before forwarding. The APIM
subscription key remains available for APIM's per-caller token allocation.
APIM continues to own token accounting, weighted routing, retries and circuit
breakers. The Kong Admin API listens only on the container loopback interface.
For Entra-protected APIs, forward the caller's `Authorization` bearer token too.
The optional `x-aifactory-project-id` is authorized by APIM, not by Kong's key.
The shared [FinOps workbook](#ai-gateway-finops-workbook) joins metadata-only edge
observations to APIM usage without counting the model charge twice.

Use the [Kong implementation and deployment guide](kong/readme.md).
`ENABLE_KONG` enables the optional edge; configure the upstream APIM and supply
the required Kong consumer-key secret through the selected pipeline.

**Do not use the former direct-Kong-to-Azure-OpenAI proof of concept.** Its shared
backend key, request-only limits and obsolete pipeline examples do not describe
the current implementation. The supported configuration is
[`kong/kong.yaml`](kong/kong.yaml), with APIM as its upstream.

</details>
