---
id: adr-002-tag-routed-billing-targets
status: proposed
sources:
  - environment_setup/aifactory/bicep/scripts/apim_gateway_config.py
  - environment_setup/aifactory/bicep/scripts/apim-gateway-deployment.py
  - environment_setup/aifactory/bicep/copy_to_local_settings/automation/coreteam/finops/gateway_telemetry.py
  - environment_setup/aifactory/bicep/esml-common/ai-gateway/apim/apim-configuration.bicep
  - environment_setup/aifactory/bicep/modules/csFoundry/foundryBillingTarget.bicep
  - environment_setup/aifactory/bicep/esml-util/policyset/Audit-FoundryBillingTag.json
tests:
  - environment_setup/unit-tests/test-bicep/test_gateway_telemetry.py
  - environment_setup/unit-tests/test-bicep/unit/test_apim_gateway_deployment.py
  - environment_setup/unit-tests/test-bicep/unit/test_apim_provisioning_bicep.py
  - environment_setup/unit-tests/test-bicep/unit/test_foundry_billing_targets.py
graph_symbols: []
reviewed_source: 'ca61b12 + working tree; source review 2026-12-14'
---
# ADR-002: Cost attribution through tag-routed billing targets

**Status: proposed.** Source support is not evidence of customer rollout or billing export.

## Context

Finance needs actual charges grouped in Azure Cost Analysis. A gateway header
does not become a billing-record field. Allocating an estimate across callers
would answer a different question.

## Proposed decision and boundaries

Use the existing Entra-authorized caller-to-project mapping. Select one reviewed
target: an account pool dedicated to a cost center (A), or a project-specific
deployment on each member of a shared pool (B). Group charges by the configured
account tag for A and by Foundry's `deployment` billing tag for B. Do not rely
on preview caller attribution, a project preview or arbitrary deployment ARM tags
appearing in billing. Neither user identities nor content belong on billing targets.

Keep the classic path unchanged. [[AI-Gateway-APIM-Provisioning]] has two
independent review boundaries: the publisher must plan offline, while the overlay
inspects an existing service. Both consume the same reviewed document through
`apim_gateway_config.py`. Bind the normalized input to the plan digest, omit
caller lists from published artifacts, and repeat live checks before writes.
The transparent Kong edge does not decide routing or measure additional model usage.

## Consequences

Keep default members separate, constrain retries to the selected pool, partition
cache by authorized project and reject unmapped deployment names. A missing
replica is not permission to fail over to another cost owner. More targets cost
operational effort and consume shared quota. The model deployment name, not a
caller-supplied tag, becomes a finance identifier. Account tagging includes
non-gateway spend on that account. Direct access, inherited policy and network
reachability require independent review. Before relying on the design, observe
the real billing rows after the reporting delay; never backfill historical charges.
