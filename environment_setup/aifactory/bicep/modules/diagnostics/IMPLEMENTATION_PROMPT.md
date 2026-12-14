# Prompt: implement ESAF logging coverage, retention and the hub logging workspace

Copy everything below the line into Claude Code (or another coding agent) from the repository root.

---

You are implementing a feature in the ESAF repository `azure-enterprise-scale-ml` (Bicep, Azure DevOps and
GitHub Actions pipelines, Python tests).

## Setup

1. `git fetch origin && git switch feature/logging-hub-workspace-retention`. Work only on this branch.
   Rebase on `origin/main` first if it moved. Never push to `main`.
2. Follow `AGENTS.md`: run `graph_status` and `dual_graph_context` for "Log Analytics workspace diagnostic
   settings hub mode"; if the snapshot is missing or stale, say so and inspect source directly.
3. Read, in this order:
   - `environment_setup/aifactory/bicep/modules/diagnostics/IMPLEMENTATION_PLAN.md`: phases, decisions D1–D9, evidence.
   - `environment_setup/aifactory/bicep/modules/diagnostics/readme.md`: the target behavior. The code must match it.
   - `documentation/v2/concepts/hub-and-network-modes.md`: the three hub modes.

## What to build

- `logAnalyticsRetentionDays`, default **30**, comment: up to 365 for one year (Azure allows 7–730).
- `enableHubLoggingWorkspace` (default `false`):
  - `false`: every log goes to the common workspace of its environment, exactly as today.
  - `true` + external hub (`centralDnsZoneByPolicyInHub: true`): one workspace in the external hub subscription:
    `hubLogAnalyticsWorkspaceId` if set, else create or reuse `la-esaf-hub-<locationSuffix>` in
    `privDnsSubscription_param` / `privDnsResourceGroup_param`.
  - `true` + own hub (`enableAIFactoryHub: true`, or `access_hub_mode == 'integrated' && setup_hub_access`):
    only the one workspace in ESAF's own hub, which is the **Dev** common workspace. Stage and Prod send there.
  - `true` + standalone: keep per-environment workspaces and print a pipeline warning.
- `hubLogAnalyticsWorkspaceId` (BYO, never modified), `updateDiagnosticSettings` (default `false`),
  `enableVmMonitoring` (`true`), `enableAksContainerInsights` (`false`), `skipDiagACR` and `skipDiagAPIM` (`false`).
- Flip `skipDiagDocIntelligence` and `skipDiagAOAI` defaults to `false`.
- Close the gaps in plan Phase 4: shared ACR, APIM, PostgreSQL level, Logic Apps Consumption, VMs (Azure
  Monitor Agent + DCR), optional AKS Container Insights.

## Rules

- **One resolver.** Put the workspace choice in one exported Bicep function (`modules/common/logging.bicep`)
  and expose `logAnalyticsWorkspaceId` from `modules/common/CmnAIfactoryNaming.bicep`. Replace every
  per-phase `existing` workspace lookup with it. No phase may compute the workspace on its own.
- **Backward compatible.** With no new setting changed, `what-if` for common and project must show no change
  except the retention value (which stays 30). Keep `laWorkspaceName`, setting names and the `!exists` guards;
  add `|| updateDiagnosticSettings` to them.
- **Never weaken** networking, RBAC, Key Vault or AMPLS settings. Do not modify a BYO workspace.
- **Keep the skip flags.** They exist because Azure Policy `DeployIfNotExists` settings to the same workspace
  cause *Data sink '…' is already used in diagnostic setting 'default'* (commits `75c981c9`, `c0a4b853`,
  `1c7941ad`). Every new diagnostic module gets its own skip flag.
- **Three templates in sync.** Every new variable goes in `variables.yaml`, `variables.json`,
  `github-actions/.env.template`, `03a-GH-create-or-update-github-variables.sh`, the keyset fixture and
  `test_template_flag_sync.py`, and is passed by both the Azure DevOps and GitHub Actions pipelines.
- **Test first.** For each phase, write or update the unit test in `environment_setup/unit-tests/test-bicep`
  first, watch it fail, then implement. Include a resolution-matrix test (3 hub modes × on/off × BYO ID).
- Smallest complete change per phase; one commit per phase with a message that says what and why.

## Done when

1. `az bicep build` passes for every changed `.bicep` file.
2. `pytest environment_setup/unit-tests/test-bicep -q` passes.
3. `documentation/gh-io/tools/generate_parameters.py` has regenerated the parameter docs, and
   `documentation/architecture/infrastructure/IaC-and-Private-Networking.md` describes the new defaults.
4. `modules/diagnostics/readme.md` matches the code; its "Status" note is removed.
5. The branch is pushed. Do not open a pull request unless asked.

## Hand-off

Report: what changed per phase, test results, graph snapshot state, anything in the readme or plan that the
code contradicted, and the exact `what-if` and Spider deployment steps from plan Phase 6 that still need a
person with Azure access. Do not deploy to Azure yourself.
