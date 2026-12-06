# Latest version of MLOps

- Using Infra som Enteprise Scale AI Factory, with Dev, Stage, Prod environment. 
- Leveraging the Enteprrise Scale AI Factory UX; considering "AI Factory" view with MLOps, and DataOps

## The full flow on GitHub Actions (ESML v2 route)

Step by step, from adding Stage and Prod to the approval for Prod:
[Quickstart: MLOps and GenAIOps from Dev to Prod](../../../documentation/v2/quickstarts/06-mlops-genaiops.md).

Three workflows take one scenario from a check-in to an approval gate before Prod. They are thin: every step is one
`esml mlops-*` command of the esml-v2 model lifecycle (`azure_esml.domain_layer.mlops.ModelLifecycle`).

| Workflow | Starts when | What it does |
|---|---|---|
| `mlops-setup.yml` | An operator runs it once per environment | Binds the lake datastore, creates the pinned Azure ML environment, publishes the verified data to the lake |
| `mlops-dev.yml` | A scenario or the selection policy changes on `main`, or manually | Trains in Dev, compares the candidate with the registry's leading version, registers and tags only a winner (`leading=true`), packages the winner and starts Stage |
| `mlops-stage.yml` | `mlops-dev.yml` registered a new leader | Registers the same artifact in the Stage (test) workspace, smoke tests it, runs the batch scoring pipeline, then waits at the approval gate; an approval promotes the package to Prod |

How the three questions of promotion are answered:

- **Who is the champion?** The registry's version tagged `leading=true`, compared through the evaluation report of
  the job that trained it. No champion file is kept in the repository. The first model has no champion; the selection
  policy's `on_no_champion` decides whether it may lead.
- **How does a model reach another environment?** As a package: the evaluated artifact, a hash per file and its origin.
  The target workspace registers it as a new version with its own environment tag and `origin_*` tags. A version is
  never relabeled, and one package registers once. The package travels as a workflow artifact, so the environments
  need no shared network or registry.
- **What stops the flow before Prod?** A GitHub environment with required reviewers (`MLOPS_APPROVAL_MODE=environment`)
  or, on plans without that rule for private repositories, an issue that waits for `/approve` or `/reject` from a
  named approver (`scripts/approval_gate.py`, the default).

### Install into a consumer repository

```powershell
python copy_my_subfolders_to_my_grandparent\mlops\03_mlops_2026-09\scripts\install.py --consumer <consumer root> --scenario air-passengers --data <folder with the verified data file and provenance.json>
```

It copies the workflows and the setup action to `.github`, the approval gate to `mlops\scripts`, the scenario and the
selection policy to `mlops`, and writes `mlops\config\esml-rollout.<env>.json` and `shared-lake.<env>.json` for dev,
test and prod. Existing files are kept; `--refresh-workflows` updates only the template's own files.

Fill the `REPLACE_` values of one environment from the AI Factory's own names (read-only `az` calls):

```powershell
python mlops\scripts\configure.py --environment dev
```

It reads the project's `variables.json` (prefix, region, subscription, tenant), derives the common and project
resource groups from the naming convention, and takes the one Azure ML workspace, its storage, a CPU cluster and the
one lake it finds there. A file without placeholders is left alone; when a name is ambiguous nothing is written.

### Repository variables

| Variable | Meaning | Default |
|---|---|---|
| `MLOPS_RUNNER_DEV`, `MLOPS_RUNNER_TEST`, `MLOPS_RUNNER_PROD` | `runs-on` as JSON, for example `["self-hosted","Linux","aifactory-admin-vm"]`. A private workspace and lake need a runner inside that environment's network | `MLOPS_RUNNER`, then `"ubuntu-latest"` |
| `MLOPS_ESML_REF` | Accelerator ref that holds esml-v2 | `main` |
| `MLOPS_START_STAGE` | `false` keeps `mlops-dev.yml` from starting Stage (until the Stage environment is configured) | Stage starts |
| `MLOPS_APPROVAL_MODE` | `environment` or `issue` | `issue` |
| `MLOPS_APPROVAL_ENVIRONMENT` | Environment with required reviewers (mode `environment`) | `mlops-approval` |
| `MLOPS_APPROVERS` | Comma-separated GitHub logins (mode `issue`) | The repository owner |
| `MLOPS_SMOKE_ROWS`, `MLOPS_BATCH_ROWS` | Held-out rows scored in the smoke test and the batch | `3`, `12` |

Each job signs in with the workload identity of its GitHub environment (`Dev`, `Stage`, `Prod`: variables
`AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID`, as the AI Factory creates them). That identity needs
Storage Blob Data Contributor on the lake container; the compute's identity needs it too. The workflows assign no roles.

The sections below describe the earlier single workflow (`ml-factory.yml`, model-factory route), which stays available.

### GenAIOps: the agent retrains the same model

`genaiops-dev.yml` ("GenAIOps Dev - agent retrains and scores") runs the agent use case
[49](../../../usecase_code/40-agent-factory/49-agent-training-ml-churn-prediction/readme.md) on the model that
MLOps Dev trained. `mlops/scripts/agent_config.py` builds everything the agent needs from the MLOps installation:
the rollout configuration, the scenario, the selection policy, the registry's leading model as champion, and the
Foundry account, project and chat deployment it finds in the project resource group. The run then plans, prints
the plan's SHA-256, and runs exactly that plan: route `agent` (the Foundry agent calls the tools) or `direct`
(the same tools without the model). Set `GENAIOPS_MODEL_DEPLOYMENT` only when the Foundry account has more than
one chat deployment. The workflow identity needs the Foundry user role on the Foundry account for route `agent`.

## Model identity for SDK/CLI v2 registration

The current model-factory registration path requires explicit `aifactory`,
three-digit `project`, and `environment_name` in runtime JSON, or matching lake
scope. `environment_name` means dev/test/prod; runtime `environment` remains the
Azure ML environment asset. Do not confuse these two values.

Both SDK and CLI v2 use the same model-tag dictionary and quality/lineage gate.
Tags must agree with the selected factory, project, environment, use case and
dataset/snapshot/run paths. Missing or conflicting identity stops registration.
Registered models remain candidates until a separate promotion/deployment decision.
CI does not silently rewrite training origin when selecting a deployment target.

See [MLOps and model tags](../../../documentation/v2/30-39/37-mlops.md)
and [the lake layout](../../../documentation/v2/30-39/34-datalake-onboard-data.md)
for the full execution and storage contracts.

## Model-factory ownership layout

Provision `--package usecase_code\50-ml-model-factory`; the root
`pyproject.toml` installs `accelerator\src\ml_model_factory`. Keep `.venv` at
that root, so the workflow Python defaults are unchanged. Customer scenarios
live in `user-config\model\scenarios`, while reusable scripts and environments
live under `accelerator`. Notebooks are under `usecase-type\batch`, `online`
and `streaming`. Source data belongs in `data\in`, prepared data in `data\out`,
and local model/report output in `ml-environment\outputs`.

The workflows' explicit repository-workspace `generated` directories are CI
staging/artifact paths, not canonical model-factory source or local-data defaults.
Rendered job bundles retain self-contained internal package/script paths.

Without `--output`, `ci.py train` writes to the validated checkout's
`ml-environment\outputs`; `ci.py deploy` uses its `deploy` subfolder. Explicit
outputs remain unchanged, and `ingest` still requires an explicit output
(normally `data\in\<scenario>`). With an installed wheel outside the checkout,
pass `--source <model-factory-root>` to train/deploy so rendering uses the
reviewed templates rather than guessing from `site-packages`.

## Opt-in candidate/champion selection

Without selection configured, training keeps the existing behavior: a successful
pipeline that passes the registration quality/lineage gate is registered as a
candidate. **Configure selection to prevent automatic registration of a model
that does not beat the champion.** This does not switch endpoint traffic.

Both ADO and GitHub read the same optional object from the environment-specific
runtime JSON (no additional workflow inputs or SDK v1 configuration):

```json
{
  "model_selection": {
    "policy": "model\\model-selection.json",
    "champion_evaluation": "champions\\reviewed-comparison.json"
  }
}
```

Add this object alongside the existing runtime fields. Selection file paths
resolve relative to the **runtime JSON's directory**, not the runner's working
directory; absolute paths also work. Choose the paths for your checkout layout.
The example assumes the runtime JSON is directly under `user-config`.
The editable canonical policy is
[`usecase_code/50-ml-model-factory/user-config/model/model-selection.json`](../../../usecase_code/50-ml-model-factory/user-config/model/model-selection.json).
It has profiles for all seven supported tasks. Each selected metric has its own
maximize/minimize direction and signed `min_delta`: positive requires improvement,
negative allows a bounded regression. Absolute deltas use metric units; relative
deltas divide direction-correct improvement by the champion's absolute value.
Every selected rule must pass; there is no weighted score across unlike metrics.

Use a reviewed, immutable champion's `comparison.json` produced by the evaluation
wrapper on the same scoped held-out data and feature contract. Missing/undefined
selected metrics or incompatible evidence block registration. The current
candidate is **never** supplied as a manual file: CI downloads the completed job's
named `report` output through SDK v2 and requires exactly one `comparison.json`.
Its factory/project/environment, use case and task must match this run. The
existing server-side status, quality and lineage registration checks still apply.
For a winning candidate, CI also passes the same loaded policy and champion to
the SDK registration gate. That gate downloads and rechecks the report immediately
before writing the registry, verifies evidence against model/metrics lineage, and
adds winner/policy/evidence tags. CI's earlier comparison is not a registration
authorization token.

For a deliberate first model, replace `champion_evaluation` with
`"no_champion": true`; the policy must also permit initial selection. A missing
champion file never means bootstrap. The standalone training command also accepts
`--selection-policy POLICY` plus exactly one of
`--champion-evaluation EVIDENCE` or `--no-champion`. These flags replace the entire
runtime selection object and use the same runtime-relative path resolution.

Outcomes:

- `candidate_wins`: continue through the existing registration gate; write
  `registered-model.json` only after registration returns a model ID.
- `champion_kept`: successful training with registration skipped, no receipt,
  and a structured JSON outcome on stdout.
- `blocked`: fail with actionable reasons; do not write to the model registry.

CI saves `selection-decision.json` with the actual submitted job, named output,
policy/evidence hashes and comparison details, plus `training-status.json`.
The registration gate's independent result is saved as
`registration-selection-decision.json` when reached.
Workflows publish the status/decision artifacts even for a blocked comparison;
the registration artifact is conditional on an actual receipt. Review these
artifacts as provenance, not as a substitute for the registration gate. Deployment
remains a separate, explicitly approved action with an explicit model ID.
