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