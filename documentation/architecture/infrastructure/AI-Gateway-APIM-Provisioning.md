---
id: ai-gateway-apim-provisioning
status: observed
sources:
  - environment_setup/aifactory/bicep/scripts/apim-gateway-deployment.py
  - environment_setup/aifactory/bicep/scripts/apim_gateway_config.py
  - environment_setup/aifactory/bicep/esml-common/ai-gateway/apim/main.bicep
  - environment_setup/aifactory/bicep/esml-common/ai-gateway/apim/network-main.bicep
  - environment_setup/aifactory/bicep/esml-common/ai-gateway/apim/network-subnet.bicep
  - environment_setup/aifactory/bicep/esml-common/ai-gateway/apim/service-main.bicep
  - environment_setup/aifactory/bicep/esml-common/ai-gateway/apim/apim-service.bicep
  - environment_setup/aifactory/bicep/esml-common/ai-gateway/apim/private-endpoint-main.bicep
  - environment_setup/aifactory/bicep/esml-common/ai-gateway/apim/private-endpoint.bicep
  - environment_setup/aifactory/bicep/esml-common/ai-gateway/apim/README.md
  - environment_setup/aifactory/bicep/copy_to_local_settings/ai-gateway/apim.managed.dev.example.json
  - environment_setup/aifactory/bicep/copy_to_local_settings/ai-gateway/apim.existing.dev.example.json
  - environment_setup/aifactory/bicep/copy_to_local_settings/azure-devops/esml-yaml-pipelines/esml-infra-common/infra-ai-gateway.yaml
  - environment_setup/aifactory/bicep/copy_to_local_settings/azure-devops/esml-yaml-pipelines/esml-infra-common/jobs/job-2-ai-gateway.yaml
  - environment_setup/aifactory/bicep/copy_to_local_settings/azure-devops/esml-yaml-pipelines/esml-infra-common/infra-ai-gateway.md
  - environment_setup/aifactory/bicep/copy_to_local_settings/github-actions/infra-ai-gateway.yml
  - environment_setup/aifactory/bicep/copy_to_local_settings/github-actions/03a-GH-create-or-update-github-variables.sh
  - environment_setup/aifactory/variables.json
  - documentation/v2/20-29/29-factory-AI-Gateways.md
  - environment_setup/aifactory/bicep/copy_to_local_settings/automation/coreteam/finops/ai_gateway_finops.py
  - environment_setup/aifactory/bicep/copy_to_local_settings/automation/coreteam/finops/foundry_billing.py
  - environment_setup/aifactory/bicep/copy_to_local_settings/automation/coreteam/finops/gateway_telemetry.py
  - usecase_code/40-agent-factory/40-aifactory-agent/aifactory_agent/model_usage.py
  - usecase_code/40-agent-factory/40-aifactory-agent/aifactory_agent/config.py
  - usecase_code/40-agent-factory/40-aifactory-agent/deploy.py
  - usecase_code/40-agent-factory/40-aifactory-agent/infra/refresh.bicep
  - usecase_code/40-agent-factory/40-aifactory-agent/infra/bootstrap.sh
  - environment_setup/aifactory/bicep/copy_to_local_settings/automation/coreteam/finops/ai-gateway-finops.kql
  - environment_setup/aifactory/bicep/copy_to_local_settings/automation/coreteam/finops/ai-gateway-finops.workbook.json
  - environment_setup/aifactory/bicep/scripts/deploy-aifactory-dashboard.py
  - environment_setup/aifactory/bicep/scripts/deploy-dashboards-only.py
  - environment_setup/aigateway/readme.md
  - environment_setup/aigateway/kong/kong.yaml
  - environment_setup/aigateway/kong/main.bicep
  - environment_setup/aigateway/kong/modules/kong-aci.bicep
  - environment_setup/aigateway/kong/scripts/upload-kong-config.ps1
tests:
  - environment_setup/unit-tests/test-bicep/unit/test_apim_gateway_deployment.py
  - environment_setup/unit-tests/test-bicep/unit/test_apim_gateway_workflows.py
  - environment_setup/unit-tests/test-bicep/unit/test_apim_gateway_examples.py
  - environment_setup/unit-tests/test-bicep/unit/test_apim_provisioning_bicep.py
  - environment_setup/unit-tests/test-bicep/unit/test_bicep_matrix.py
  - environment_setup/unit-tests/test-bicep/unit/test_pipeline_feature_contracts.py
  - environment_setup/unit-tests/test-bicep/unit/test_mcp_ai_gateway_flags.py
  - environment_setup/unit-tests/test-bicep/test_ai_gateway_finops.py
  - environment_setup/unit-tests/test-bicep/test_foundry_billing.py
  - environment_setup/unit-tests/test-bicep/test_gateway_telemetry.py
  - environment_setup/unit-tests/test-bicep/test_gateway_navigation.py
  - environment_setup/unit-tests/test-bicep/unit/test_kong_edge.py
  - usecase_code/40-agent-factory/40-aifactory-agent/tests/test_model_usage.py
  - usecase_code/40-agent-factory/40-aifactory-agent/tests/test_workload_usage_identity.py
  - environment_setup/unit-tests/test-bicep/test_aifactory_dashboard.py
  - environment_setup/unit-tests/test-bicep/test_dashboard_only.py
graph_symbols:
  - environment_setup/aifactory/bicep/scripts/apim-gateway-deployment.py::class:Deployment
  - environment_setup/aifactory/bicep/scripts/apim-gateway-deployment.py::function:Deployment.execute
  - environment_setup/aifactory/bicep/scripts/apim-gateway-deployment.py::function:review_plan
  - environment_setup/aifactory/bicep/scripts/apim_gateway_config.py::function:validate_config
  - environment_setup/aifactory/bicep/scripts/apim_gateway_config.py::function:load_config
reviewed_source: 'ca81e99b + project attribution and Kong reporting working tree; source review 2026-12-07'
---
# AI gateway: reviewed APIM runner and managed provisioning

## Two paths, one switch

The AI gateway pipelines (ADO `infra-ai-gateway.yaml` -> `jobs/job-2-ai-gateway.yaml`, GHA
`infra-ai-gateway.yml`) have two mutually exclusive APIM paths, chosen by
`apimGatewayManagedProvisioning` / `APIM_GATEWAY_MANAGED_PROVISIONING` (default `false`):

- **Classic (default).** "Deploy APIM Azure OpenAI pool" patches the SKU of an existing APIM and
  deploys `main.bicep`. Its script, the MCP step and Kong keep their behaviour while the switch is
  off; contract tests pin that.
- **Reviewed runner (opt-in).** With `ENABLE_APIM` and the switch on, `apim-gateway-deployment.py`
  replaces the classic step: an offline `plan`, a read-only `what-if` of the next phase, and an
  `apply` of at most one phase that needs the reviewed `planDigest` and `previewDigest`. The
  configuration is a consumer JSON (`apimGatewayConfigFile`) or, when empty, an `existing`
  configuration built from the `apimGateway*` variables.

The runner is the only writer in the opt-in path; the pipeline scripts only serialize arguments
(no `az` calls, no inline input evaluation) and publish `plan.json`, `receipt.json` and phase
previews as artifacts, also on failure.

## Optional native billing targets (source only, 2026-12-14)

[[ADR-002-Tag-Routed-Billing-Targets]] describes the opt-in combined APIM and
`billingTelemetry` input. The reviewed configuration validator binds each
authorized project to a cost-consistent pool before either runner proceeds.
Only the APIM parameters, not caller mappings, reach the configuration template.
The API-level overlay adds the authorized selection and deployment rewrite.
ARM inventory and policy checks do not establish data-plane connectivity or
Cost Management propagation. See `environment_setup/aigateway/apim/readme.md`.

## Managed lifecycle (Template Method over phase templates)

`Deployment.execute` runs one fixed algorithm per invocation - inventory, resolve the next phase,
preview, verify approvals, write once, post-check - over the `PHASE_TEMPLATES` map:
`network` (`network-main.bicep`, only an explicitly requested new subnet), `service-bootstrap` and
`service-lockdown` (`service-main.bicep`, StandardV2, public access Enabled then Disabled),
`private-endpoint` (`private-endpoint-main.bicep`), `configuration` (`main.bicep`, shared with the
classic step). Ownership is an `aifactory-gateway-owner` tag equal to `ownershipId`; anything else is
refused rather than adopted. Writes are never retried and nothing is deleted automatically.

`main.bicep` stays the single configuration template for both paths: the runner passes exactly the
parameters the classic step passes, so the policy package and `mcpServers` keep their defaults in
the runner path (a known limitation, not a separate contract).

## Coupling to the MCP and Kong

The MCP step (`addAIFactoryMCP2APIM`, see [[MCP-Boundary]]) and Kong locate the APIM through the
`apimGateway*` variables. In the runner path they run only when the same run's apply reached the
`configuration` phase (`gatewayConfigured` in the runner summary -> ADO variable
`apimGatewayManagedConfigured`, GHA step output `managed_apim.configured`), and `load_config`
refuses a JSON that names a different APIM than non-empty `apimGateway*` variables.

## Environments and serialization

ADO keeps the Dev -> Stage -> Prod promotion with `deploymentTarget: all` (default) and can select
one stage; `apply` across `all` is refused before the runner starts. GHA serializes runner runs per
environment with a workflow concurrency group, and leaves classic runs unserialized as before.
Digests are content equality, not authorization or a lock: environment approvals and one writer per
APIM remain operator responsibilities.

## Evidence limits

All evidence is offline: unit tests with a fake Azure CLI, compiled Bicep and parsed pipelines. No
what-if or deployment of the runner has run against Azure (status `observed` describes source).
User guide: `documentation/v2/20-29/29-factory-AI-Gateways.md`.

## Gateway FinOps reporting (source addition, 2026-11-25)

The reusable report lives under
`environment_setup/aifactory/bicep/copy_to_local_settings/automation/coreteam/finops`.
Its Python builder renders the Azure Monitor workbook from the canonical KQL and
validated configuration. The generated JSON is also importable without deployment tooling.
The existing common-dashboard reconciler and dashboard-only pipeline save one workbook
in the DEV common resource group and publish its launch tile on the common dashboard.
The workbook uses existing, viewer-authorized Log Analytics workspaces; dashboard refresh
does not enable diagnostics, provision a gateway, grant roles, or ingest telemetry.

Native APIM LLM logs supply token usage and are correlated with gateway logs for the
APIM subscription. An APIM subscription is not an Azure subscription, and the APIM
developer user is not an authenticated application end user. Per-user estimates require
the documented metadata-only producer and an explicitly trusted telemetry source.
Missing identity, cache details, rates, or complete usage remain visibly unattributed
or unpriced. Estimated token charges are not invoice amounts; provisioned capacity and
other meters require separate billing reconciliation.

Consumer configuration is optional and repository-relative through
`dev.aiGatewayFinopsConfigFile`. Without an explicit replacement, refreshed workbooks
preserve validated saved settings. The dashboard-only plan remains read-only and its
workbook writes are constrained to the deterministic common workbook resource.
See `environment_setup/aigateway/readme.md` for prerequisites, producer usage,
configuration, and plan/deploy commands.

This addition describes source and offline evidence only. No live workspace query,
portal workbook execution, APIM configuration change, or Azure deployment is established
by this note. Earlier provisioning observations above retain their original scope.

### Thirty-day billing and requester drilldowns

The workbook now composes `foundry_billing.py` live Azure Resource Manager
Cost Management queries with the separate log-based requester estimates.
The billing path filters actual resource IDs and the `deployment` billing tag,
retaining daily raw meters (including cache read/write and non-token charges)
and separate currencies. Its POST results expose pagination and column-schema
status instead of claiming an incomplete page is the entire bill.

Subscription-overview ARM paths use `{BillingSubscription}` directly. The portal
resolves the type-6 picker to an ARM subscription ID; adding `/subscriptions/`
to that value duplicates the path segment and
fails with `InvalidSubscriptionId`. Both the overview and its status query share
the resolved scope, independent of the telemetry GroupBy selector.

Requester estimates support explicit validated Entra tenant/object/kind identity
across gateways and direct Foundry calls. Direct calls require a validated
Foundry target and exact reviewed direct-scope rates. Scope-local pseudonyms
remain supported but are not an organization-wide identity. Parent/child
requester, Foundry, deployment and day nodes aggregate leaves only once.

Observed live on Spider on 2026-11-25: the workbook was saved and opened through
its common-dashboard tile, with existing tiles retained; deployment selection
returned daily billed input, output, cache-read and cache-write rows and a chart.
Read-only synthetic KQL fixtures exercised requester aggregation without
ingesting test events. Existing Spider telemetry did not contain trusted
requester usage, so real historical requester costs remain unavailable.
No gateway, diagnostics, networking or RBAC changes were made by this rollout.

The workbook API rejects `If-None-Match` on creation and sometimes returns a
code-less exact-resource HTTP 404. The adapter recognizes only that exact
absence response, rechecks before create, and uses an unconditional create
under a single-writer assumption. This does not claim atomic create-only
protection. Existing-workbook updates use the saved ETag in header and body,
which was accepted by the live service; failed/uncertain writes are not retried.

### Compact reports and billing request reuse

The Report selector isolates billed costs from requester estimates and grouped
usage. Query-derived source parameters can refresh when shared dependencies change
even when another report is selected; visibility is not a caching guarantee. Hidden text
parameters retain the dynamic Cost Management response until JSON formatting,
then local JSON-provider views reuse it for rows, pagination and charts.
The source parameter has no saved response value; renderer preservation remains
an allowlist of viewer settings, never fetched billing data. A failed refresh
clears dependent results instead of presenting stale costs as current.

Billing requests identify one stable `ClientType` (`ESAF-FinOps-Workbook`).
This corrects the observed shared anonymous-client quota contention; it does not
bypass entity, tenant or QPU quotas or authorize a different caller. Optional
details remain on demand and compact grids retain their underlying result sets.
Missing caller telemetry remains visibly unavailable; no collection or identity
mapping is enabled by changing report layout.

### Explicit identity-linked collection

The separate `gateway_telemetry.py` plan/apply runner configures an existing
APIM service's exact selected APIs, native Azure Monitor logger and Log Analytics
destination. It retains subscription-key requirements, adds Entra tenant/audience
and verified caller-claim validation, and emits allowlisted identity metadata into
native request traces. Diagnostics use 100% sampling, no captured HTTP headers or
bodies, no client IP and no LLM prompt/completion messages. API diagnostic metadata
uses the explicitly versioned LLM logging API; other APIM operations remain on
their stable API. The overlay must follow API publication so redeployment cannot
remove collection. Operation-level policy inheritance is a separate boundary.

Native identity joins require optional reviewed `gatewayApis` scopes and an exact
gateway/correlation match. Identity traces are not token-usage events. Native
gateway failures without LLM usage remain audited and unpriced. Tuple-valued
observations are serialized before Kusto `make_set` aggregation, preventing array
flattening from turning one observation into a false conflict. The authoritative
client join header is `x-aifactory-request-id`; backend `apim-request-id` differs.

The Agent's opt-in direct-call adapter records immutable Blob starts before
physical model attempts and terminal records containing replayable usage events.
It forwards actual validated caller identity, scopes concurrent contexts, exposes
retries, initializes telemetry for serving/CLI ingestion/operator queries, and
flushes before process exit. The canonical producer is copied into deployed
bundles and resolved from the configured repository for source-side ingestion.
Exporter delivery is not acknowledged by a logger call; no automatic Blob replay
is implied. Unmatched starts and unsupported voice/tool meter coverage remain gaps.

Observed live on Spider on 2026-12-01: key-only, malformed-token, wrong-audience
and missing-key model-gateway requests were rejected, while an authenticated
request succeeded. Native logs recorded every acceptance-test attempt with no
body/header payloads and an identity trace on the accepted request. Authenticated
Agent calls produced identity-linked embedding and Responses events with token
usage and cached-input details. These observations establish those tested paths,
not universal coverage of callers bypassing both the gateway and instrumented app.

### Refresh-job workload binding persistence

The standard Agent deployer discloses refresh identity binding in its plan and
passes `usage_tracking.enabled` to `refresh.bicep` as `bindWorkloadIdentity`.
That template parameter defaults to `false` for direct callers. When enabled,
the job environment includes `AIFACTORY_WORKLOAD_PRINCIPAL` as JSON with
`tenant_id`, `object_id` and `client_id` read from the same ARM managed identity
attached to the refresh job and selected by `AZURE_CLIENT_ID`. No app principal
or caller-supplied identity metadata is copied into that binding.

Every standard deployment re-materializes this job-specific binding, so a later
deployment with usage tracking still enabled does not erase it. An explicit
opt-out omits the environment variable. The existing bootstrap then clears the
app's packaged binding rather than misattributing refresh work to the app.
With a binding present, the existing configuration validator requires the
deployment tenant and effective managed-identity client ID to match. Invalid
metadata fails before rewriting runtime configuration.

This is a source-only persistence correction, not a rollout or proof of a
scheduled execution. It changes no role assignments, authentication grants,
FinOps producer files or foreground caller-attribution behavior.

### Project authorization and edge reporting

The request header `x-aifactory-project-id` selects a stable solution, independently
of APIM's server-generated per-request correlation. The telemetry overlay's
reviewed `projects` configuration maps that project to a cost center and an exact
allowlist of authenticated object/client/requester-kind tuples in its configured
tenant. Synthetic status is also server configured. A client-supplied cost center
or synthetic assertion is not authority.

The additive project policy follows the existing validated-identity boundary.
Missing tags retain the untagged path; malformed tags and unauthorized projects
are rejected before the backend. An authorized project trace joins the same
allowlisted native gateway/API/correlation and validated requester, rather than
creating an additional usage record. Historical or conflicting metadata remains
unknown. Project and cost-center summaries retain separate currencies and
unpriced/unknown coverage; they do not allocate an Azure invoice by assumption.

Kong remains an optional private edge in front of APIM. Kong observations describe
edge requests, not another model charge. The report adapter binds collection to
reviewed container-group/APIM resource pairs and joins upstream APIM response
correlation to authoritative model usage. Edge rejections and missing/conflicting
joins remain visible separately; they cannot imply zero model cost or complete
end-to-end coverage. The Kong implementation guide owns the supported logging and
collection setup.

These are source contracts, not proof of a deployed Kong collector or a live
project-attributed request. Deployment and actual ingested evidence must be
established separately. The previously published refresh binding correction is
unchanged.

Observed live on Spider on 2026-12-07 at 12:55 CET: the project overlay changed only
the two configured model-API policies, retaining existing diagnostics. Three
bounded synthetic model calls across two explicitly synthetic projects returned
200, including one streaming response; provider usage totaled 42 input and 30
output tokens. Unknown and malformed project tags returned 403 and 400. A tagged
missing-deployment call returned 404 while retaining authorized project and
server correlation. This establishes those response paths, not log ingestion or
complete project cost. Reviewed rates remained empty.

Subsequent native workspace queries that day also returned all six exact request
correlations. Four authorized traces retained the expected synthetic project and
cost center (including the backend 404); the two project rejections had no
authorized project trace. Three native LLM records matched provider token usage,
including the streaming call. This establishes ingestion for this bounded batch,
not universal traffic coverage, monetary pricing or a Kong runtime.

The existing Spider workbook was subsequently refreshed in place with prior
settings retained and no dashboard-tile changes. Its actual project-total query
returned three observations for synthetic project A (including the backend 404)
and one for B, all unpriced; rejected tags remained Unknown. Kong coverage returned
`Not configured`. Missing optional Kong tables produced an explicit Kusto
fuzzy-resolution warning. Portal visual rendering was not observed because the
browser lacked a matching signed-in account; ARM persistence and query execution
do not establish that separate UI result.

Read-only ARM evidence on the same day showed the daily scheduled refresh
execution `aifactory-agent-refresh-dev-29943540` succeeded at 04:00:00-04:00:56 CET
with its own attached-identity workload binding, distinct from the application.
No job-serviceprincipal model events were found in the queried workspace; private
Blob audit access was unavailable from the disconnected-VPN workstation. Thus
scheduled completion and binding are proven, but model/audit attribution is not.
The subscription had no deployed Kong container group, so no live Kong runtime or
collector result is claimed.
