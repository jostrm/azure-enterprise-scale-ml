# APIM Azure OpenAI Gateway

[Back to the AI Factory gateways overview](../readme.md)

The supported APIM implementation is in
[`aifactory/bicep/esml-common/ai-gateway/apim`](../../aifactory/bicep/esml-common/ai-gateway/apim/README.md).

It configures an existing APIM service with an Azure OpenAI weighted backend pool, 429 circuit breakers that accept `Retry-After`, aggregate and per-caller token limits, managed-identity backend authentication, and buffered retries.

The implementation guide covers existing-service configuration, opt-in managed
StandardV2 provisioning, backend prerequisites, optional policies and MCP
proxying. Kong, when enabled, is an edge proxy in front of this APIM; it does not
replace APIM's token-quota and backend-routing controls.

For billed costs, observed application/user usage and estimated showback, see the
[AI gateway FinOps workbook and branch availability](../readme.md#ai-gateway-finops-workbook).
The workbook and telemetry helpers are currently on `main`, not
`release/v1.25` or `release/v1.26`. Importing the workbook alone does not collect
telemetry or change gateway policies.

## Native billing targets

Use the [combined, synthetic example](../../aifactory/bicep/copy_to_local_settings/ai-gateway/apim.billing.dev.example.json)
with the reviewed runner, not the classic defaults. Use **one file per API**:
`billingTelemetry` contains the existing tenant, workspace, API and authorized
project mappings. Keep real values in the consumer repository. Never use a
personal identifier or request content as a project, deployment or cost center.

| Project `billing` | Behavior after Entra and exact caller authorization |
| --- | --- |
| Omitted | Use the default pool. Untagged calls also keep the default. |
| `{"pattern":"A","backendPoolName":"finance-pool"}` | Only accounts dedicated and tagged to that cost center. |
| `{"pattern":"B","backendPoolName":"engineering-pool","deployments":{"gpt-5.1":"gpt-5.1--design"}}` | Replace the Chat Completions deployment path or `model` in `/responses` and `/v1/responses`. Missing or unmapped names return 403 before the backend. |

`api.billingPools` contains `{name,costCenterId,backends}`; `backends` lists
member names, not URLs. Every `azureOpenAIBackends` entry needs `costCenterId`
in this mode. Reserve separate nonmembers for the default pool so an untagged
call cannot address a dedicated deployment directly. Use disjoint pools, one
pattern and cost center per pool, 1–30 members each. Budget the aggregate TPM
**per pool**. Separate accounts/deployments do not add quota: review the shared
subscription, region, model and deployment type. The semantic cache, when enabled,
also partitions by authorized project. Retries and circuit breakers stay in-pool.

### Review and sequencing

From the accelerator root, substitute the same reviewed consumer file in both
commands. The first is offline. The second requires the correct existing Azure
login and makes GETs only; **unknown is not approval**.

```powershell
$root = ".\environment_setup\aifactory\bicep"
$review = "D:\consumer\apim.billing.dev.json"
python "$root\scripts\apim-gateway-deployment.py" --action plan --environment dev --config $review --output-dir "$env:TEMP\gateway-review"
python "$root\copy_to_local_settings\automation\coreteam\finops\gateway_telemetry.py" plan --config $review
```

1. Review the offline plan. `api.billingTagKey` defaults to `costCenter`.
   Use a letter followed by at most 63 letters, digits, dots, underscores or
   hyphens. Do not reuse `deployment`, `agent.name`, `project` or `aifProjectId`.
2. For a later authorized rollout, review the [incremental target template](../../aifactory/bicep/modules/csFoundry/foundryBillingTarget.bicep)
   in the existing account's resource group after Foundry provisioning. For A,
   set `pattern`, `accountName`, `costCenter` and `billingTagKey`. Serialize tag
   writes: the merged account tag set is a replacement, not an atomic patch.
   For B, also specify `projectId`, `modelName`, `modelVersion`, SKU (`skuName`)
   and `capacity`. Review every replica, existing name ownership and the 32-deployment
   limit before provisioning. No truncation: `modelName--projectId` must fit 64
   characters. The [deployment API](https://learn.microsoft.com/azure/templates/microsoft.cognitiveservices/2025-06-01/accounts/deployments)
   accepts `costCenter`, `aifProjectId` and the configured key as resource tags.
   Do not assume they flow to Cost Management. The [audit definition](../../aifactory/bicep/esml-util/policyset/Audit-FoundryBillingTag.json)
   is not assigned automatically.
3. Check APIM managed identity access and private DNS, routes and NSGs from
   APIM's network to **each** backend. `assignOpenAIUserRole: true` uses the existing
   OpenAI User assignment module. Do not assume the workstation's DNS or an approved
   private endpoint proves APIM connectivity. Review inherited policies, other
   APIs and direct access to prevent alternative routes to dedicated units.
4. Keep traffic gated during publication. Follow the existing separately approved
   what-if and apply phases. Publishing replaces the API policy; reapply the
   telemetry overlay before resuming traffic. The GET-only plan must see matching
   tags, endpoints, live pool membership, operations, retry and cache policy.
   Missing targets or unpublished pools block it. Use `--previous-config` for
   reviewed owned project migrations only; do not use it to change API scope.
   No billing configuration means no billing overlay or new routing behavior.

See [finance setup and latency](../readme.md#native-azure-cost-analysis-by-billing-target).