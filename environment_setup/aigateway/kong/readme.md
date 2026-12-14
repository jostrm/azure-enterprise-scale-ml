# Kong Edge Gateway for AI Factory

Kong Gateway is an optional private edge proxy for the APIM Azure OpenAI pool, using the existing `kong/kong-gateway:3.9` image. It authenticates callers with a separate Kong key, transparently forwards the caller's `Authorization`, `Ocp-Apim-Subscription-Key` and `x-aifactory-project-id` to APIM, and preserves the request path, including `/openai/...`.

```text
client -- Kong key + APIM key + Entra bearer + project --> Kong (optional private ACI)
       -- APIM key + Entra bearer + project ------------> APIM
       -- managed identity ----------------------------> weighted Azure OpenAI pool
```

APIM is deliberately the only Azure OpenAI traffic controller. It applies aggregate and per-caller token limits, selects weighted backends, honors Azure OpenAI `Retry-After`, and opens a per-backend circuit on a `429`.

## Why Kong does not directly load-balance Azure OpenAI

For [native billing targets](../apim/readme.md#native-billing-targets), Kong
passes the optional project header unchanged. It neither authorizes a cost
center nor rewrites a model or retries model requests. APIM alone routes
authorized requests; edge observations do not add usage. In Cost Analysis use
the account billing key for A or the Foundry `deployment` tag for B, never an
edge header. See [finance setup](../readme.md#native-azure-cost-analysis-by-billing-target).

The old content in this folder was an unfinished proof of concept, not a safe deployable gateway. It contained one hard-coded Azure OpenAI endpoint, required a shared Azure OpenAI API key, referenced pipeline files that did not exist, and only limited requests—not tokens.

Kong OSS provides weighted round-robin and can mark a target unhealthy after a `429`, but it does not provide Azure OpenAI token accounting or a `Retry-After`-aware cooldown. Direct multi-subscription routing would also require secure per-backend Azure OpenAI authentication. Routing Kong to APIM retains the complete, supported implementation instead of creating two conflicting quota controllers.

## Deployment

Use either of the opt-in gateway workflows:

| System | Workflow |
|---|---|
| Azure DevOps | `copy_to_local_settings/azure-devops/esml-yaml-pipelines/esml-infra-common/infra-ai-gateway.yaml` |
| GitHub Actions | `copy_to_local_settings/github-actions/infra-ai-gateway.yml` |

Set `ENABLE_APIM` to deploy APIM. Set `ENABLE_KONG` only when a private Kong entry point is also required. Kong requires the `kongConsumerApiKey` Azure DevOps secret variable or the `KONG_CONSUMER_API_KEY` GitHub Environment secret.

The workflow deploys Kong, uploads the rendered `kong.yaml` **and** the small `aifactory-finops` plugin to its existing Azure File Share, then restarts the container to load them. Uploading configuration alone does not load it, enable Azure ingestion, or establish runtime success. The plugin is loaded from `/kong-config/kong/plugins/aifactory-finops` through `KONG_LUA_PACKAGE_PATH`; no custom image, database or sidecar is required. The Kong Admin API only listens on the container loopback interface and is not exposed on the ACI private IP.

The renderer validates the APIM DNS hostname, quotes keys as YAML-safe JSON scalars, and rejects unknown/missing placeholders. The upload script gets the Kong key from `KONG_CONSUMER_API_KEY` (or its explicit parameter), passes the storage credential through the process environment rather than CLI arguments, and removes its generated local file on success or failure. Protect the Azure Files configuration as a credential-bearing deployment artifact. APIM upstream TLS verification uses the container system trust store; do not disable verification to work around private DNS or certificate errors.

## Required client headers

```text
x-api-key: <Kong consumer key>
Ocp-Apim-Subscription-Key: <APIM subscription key>
Authorization: Bearer <Entra access token for the configured APIM audience>
x-aifactory-project-id: <reviewed project slug>
Content-Type: application/json
```

The Kong key is hidden before forwarding. APIM validates the Entra caller tuple and authorizes the project against the reviewed server-side registry. A Kong consumer, request header or caller-supplied cost center is **not** project authorization. Only APIM's authorized project response header is recorded. APIM's `x-aifactory-request-id` and authorized `x-aifactory-project-id` response headers pass back unchanged, including when APIM returns them on backend errors. Kong never substitutes a caller correlation header for APIM's authoritative ID.

## Metadata-only operational logs

The global plugin emits one JSON line in Kong's **log** phase, after response completion:

```json
{"finops":{"schema":"aifactory.ai-gateway.kong-edge/v1","edge_request_id":"<Kong-generated ID>","gateway_correlation_id":"<APIM response UUID>","response_code":200,"duration_ms":42,"project_id":"project-a"}}
```

The whole record is allowlisted. It does not use `file-log`, `kong.log.serialize()`, a blacklist of default fields, or request/body inspection. It includes no headers, keys, cookies, user IP, raw URL/query, prompt/completion, consumer credentials, model usage or charge. Missing/invalid/duplicate APIM response metadata is omitted; project metadata also requires a valid APIM correlation. Project IDs follow APIM's exact lowercase `[a-z0-9][a-z0-9._-]{0,63}` contract, including dots, underscores and trailing punctuation. The edge ID is Kong 3.9's server-generated `$kong_request_id`, not the caller's `X-Request-ID`.

Standard proxy/admin/status/GUI access logs are disabled. Their error logs go to `/dev/null`, because Nginx error logging can append client/request details even at severe levels. This deliberately sacrifices detailed per-request diagnostics to the privacy boundary; do not re-enable those logs in a workspace collecting this stream. Startup/ACI platform events can still appear separately and are not FinOps records. The operational record is best-effort: a worker crash, rejected request before Kong's plugin lifecycle, or unavailable stdout/collector can leave no record.

### Opt-in collection into the existing workspace

Set the following **only through the deployment workflow's reviewed settings and secret store**:

| ADO variable | GitHub variable / Environment secret | Default |
|---|---|---|
| `kongGatewayLogAnalyticsEnabled` | `KONG_GATEWAY_LOG_ANALYTICS_ENABLED` | `false` |
| `kongGatewayLogAnalyticsWorkspaceId` | `KONG_GATEWAY_LOG_ANALYTICS_WORKSPACE_ID` | empty |
| secret `kongGatewayLogAnalyticsWorkspaceKey` | secret `KONG_GATEWAY_LOG_ANALYTICS_WORKSPACE_KEY` | empty |

The nonsecret false/empty defaults are present in canonical `environment_setup/aifactory/variables.json`, ADO `variables.yaml` and the GitHub `.env.template`. The separate gateway workflow reads ADO variables or GitHub variables/secrets, not `variables.json` directly. The existing `03a-GH-create-or-update-github-variables.sh` bootstrap uploads the enablement/workspace ID as variables and the key only as an Environment secret; never put the key in JSON or the ADO YAML.

The workspace ID is its **customer UUID**, not its ARM resource ID. Both wrappers serialize credentials to a restricted local parameter file and clean it up with an exit trap. Bicep passes `logAnalyticsEnabled`, `logAnalyticsWorkspaceId` and a secure `logAnalyticsWorkspaceKey` into ACI's `diagnostics.logAnalytics`, with `logType: ContainerInstanceLogs`. This connects container stdout to the existing workspace's `ContainerInstanceLog_CL` table. It creates no workspace, role assignment, public Kong ingress, or new public network access.

**Compatibility prerequisite:** this workspace-key-based ACI integration requires the workspace's existing public ingestion reachability and local authentication. Microsoft documents that it does not support a private-endpoint-only workspace. Do not relax workspace networking/authentication to make this opt-in work. If those prerequisites are unavailable, leave collection disabled and report Kong operational telemetry as unavailable; a separately reviewed collector integration is required.

Configuration is not ingestion proof. After an approved deployment, verify the loaded plugin/image and private reachability, then query actual `ContainerInstanceLog_CL` rows in the selected workspace. Initial ingestion may take up to ten minutes. The report's reviewed mapping must pair the actual `containerGroupResourceId` (also a deployment output) with its upstream `gatewayResourceId`:

```json
{"containerGroupResourceId":"/subscriptions/<sub>/resourceGroups/<rg>/providers/Microsoft.ContainerInstance/containerGroups/<aci>","gatewayResourceId":"/subscriptions/<sub>/resourceGroups/<rg>/providers/Microsoft.ApiManagement/service/<apim>"}
```

Trust the ACI source `_ResourceId`, **never a resource ID inside a log message**. The documented legacy table stores text in `Message` and may have no container-name column; the exact configured container-group resource is therefore the source boundary. This template has only the `kong-gateway` container. Reject a known mismatched native container name, but absence in the legacy schema does not invalidate a mapped group. Adding sidecars requires reviewing this group-wide trust boundary.

Join edge operations to authoritative APIM usage only by the mapped APIM resource and APIM response correlation. An edge request is not a second model-usage or cost event. The [gateway FinOps workbook](../readme.md) keeps missing collection, unmatched operations and incomplete usage visible rather than fabricating historical costs.

### Failures, streaming and retries

- Kong key rejection or failure before an APIM response has no authoritative APIM correlation/project; it remains an unmatched, unpriced edge operation.
- APIM project rejections (`400` malformed/duplicate, `403` unknown/unauthorized) can return authoritative correlation without a project. Earlier JWT/claim rejection may terminate before APIM's response policies; do not assume every `401` has a correlation header.
- APIM backend errors can correlate when APIM returns its authoritative headers. A connection reset before headers cannot. A `200` streaming response can still be incomplete after headers; status alone does not establish model success or complete token usage.
- `response_buffering: false` preserves streaming. The plugin does not implement the buffering `response` phase and logs only at stream completion/disconnect; in-flight streams are not yet reported.
- Kong service retries are disabled (`retries: 0`) to avoid replaying a model POST independently of APIM. APIM owns backend retries; one edge operation does not enumerate those attempts. Client retries create separate Kong IDs and usually separate APIM IDs. Never infer or sum model usage from edge counts.

## Offline validation and evidence

From `environment_setup/unit-tests/test-bicep`, run:

```powershell
python -m pytest unit\test_kong_edge.py unit\test_apim_gateway_workflows.py -q
```

Tests parse the declarative configuration, execute safe rendering and mocked uploads, compile Bicep, and check both deployment wrappers. The optional local Docker proof exercises the actual pinned Kong image, header propagation, metadata-only output and error correlation against an in-container synthetic upstream. It only uses an already-running Docker daemon and cached image; it never pulls images, starts Docker, contacts Azure or calls a model. A skipped runtime proof is not runtime verification.

Implementation references:

- [Kong 3.9 service-response PDK and allowed log phase](https://github.com/Kong/kong/blob/3.9.0/kong/pdk/service/response.lua)
- [Kong 3.9 server-generated request ID](https://github.com/Kong/kong/blob/3.9.0/kong/observability/tracing/request_id.lua)
- [Kong plugin lifecycle; response phase buffers, log phase runs at completion](https://developer.konghq.com/custom-plugins/handler.lua/)
- [Kong 3.9 default file-log serializes the whole request](https://github.com/Kong/kong/blob/3.9.0/kong/plugins/file-log/handler.lua)
- [ACI collection prerequisites, limitations and table](https://learn.microsoft.com/en-us/azure/container-instances/container-instances-log-analytics)
- [ACI monitoring reference and legacy table columns](https://learn.microsoft.com/en-us/azure/container-instances/monitor-azure-container-instances-reference)
- [ACI 2023-05-01 diagnostics schema](https://learn.microsoft.com/en-us/azure/templates/microsoft.containerinstance/2023-05-01/containergroups)
