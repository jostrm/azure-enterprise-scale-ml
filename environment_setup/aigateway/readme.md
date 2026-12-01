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

### AI gateway FinOps workbook

**Availability:** `main` contains the **AI Gateway - Usage and Cost by App and
User** workbook and its telemetry helpers. `release/v1.25` and `release/v1.26`
do not yet contain those files. Synchronizing this overview does not install or
backport the workbook.

The workbook separates billed Azure costs from observed usage and estimated
requester showback. Missing identity, usage or pricing remains unknown, not zero.
**Kong file logs are not an input to this APIM workbook.**
See the [workbook instructions on main](https://github.com/jostrm/azure-enterprise-scale-ml/blob/main/environment_setup/aigateway/readme.md#ai-gateway-finops-workbook);
run them only from a checkout containing the referenced helpers.

The detailed setup reference is retained on `main`; the APIM and Kong implementation guides linked above apply to this branch.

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

Use the [Kong implementation and deployment guide](kong/readme.md).
`ENABLE_KONG` enables the optional edge; configure the upstream APIM and supply
the required Kong consumer-key secret through the selected pipeline.

**Do not use the former direct-Kong-to-Azure-OpenAI proof of concept.** Its shared
backend key, request-only limits and obsolete pipeline examples do not describe
the current implementation. The supported configuration is
[`kong/kong.yaml`](kong/kong.yaml), with APIM as its upstream.

</details>
