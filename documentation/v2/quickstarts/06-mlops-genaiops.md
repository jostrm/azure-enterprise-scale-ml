[Docs](../README.md) › [Setup docs](README.md)

# Quickstart: MLOps and GenAIOps from Dev to Prod

In this quickstart, you give one project a Stage and a Prod environment, then let GitHub Actions carry a model
from a check-in to Prod: retrain, compare with the leading model, promote, smoke test, batch score, and wait for
your approval. You finish with an agent that retrains and scores the same model.

| Part | Who | What you do |
|---|---|---|
| [1. Add Stage and Prod](#1-add-stage-and-prod) | Platform team | Four ESAF calls: one scale set and one project per environment. |
| [2. Install the MLOps template](#2-install-the-mlops-template) | Project team | Copy the workflows into your repository and fill the configuration with one command. |
| [3. Train the first model in Dev](#3-train-the-first-model-in-dev) | Project team | Prepare the three environments and register a first leading model. |
| [4. Check in a better model](#4-check-in-a-better-model) | Project team | Push a scenario change. The workflows retrain, compare, promote to Stage and stop at the approval gate. |
| [5. Approve for Prod](#5-approve-for-prod) | Approver | Comment `/approve`. The same model is registered in Prod. |
| [6. Let an agent retrain the model](#6-let-an-agent-retrain-the-model) | Project team | Run the agent use case on the leading model. |

Dev, Stage and Prod can each live in their own subscription. In this quickstart they share one subscription, as
three resource groups per project: `...-project001-<region>-dev-001-rg`, `...-test-001-rg` and `...-prod-001-rg`.
ESAF says `stage`; the resource group and the Azure Machine Learning configuration say `test`. They are the same
environment.

## Prerequisites

- A Factory from [Quickstart: Create your AI Factory](02-create-factory.md) with project 001 in Dev, created with
  Azure Machine Learning and AI Foundry switched on, on GitHub Actions.
- The Factory API running and your tool connected, in a terminal at the root of your repository. See
  [Quickstart: Install the ESAF tools](01-install-esaf.md).
- The [GitHub CLI](https://cli.github.com/) and the Azure CLI, both signed in, and the Factory's self-hosted
  runner online.
- Two free private address ranges, for example `10.224.0.0/16` and `10.225.0.0/16`.
- The verified data file of the scenario and its `provenance.json` in one folder, for example
  `..\data\air-passengers`. The data isn't bundled. See the
  [ML Model Factory guide](../../../usecase_code/50-ml-model-factory/user-config/readme.md).

The workflows sign in with the Factory's deployment identity and run on the Factory's runner. Check these four
before you start; the workflows assign no roles.

| What | Needed for | Where |
|---|---|---|
| `Microsoft.Authorization/roleDefinitions/write` for the deployment identity | The project pipeline creates one custom role in the common resource group. | Every common resource group |
| A network path from the runner to the lake | The pipelines and the workflows read and write the lake, which is private. A standalone Factory has one network per scale set and no hub, so give the runner a private endpoint to the Stage and Prod lakes, or register a runner per scale set. | Stage and Prod |
| Storage Blob Data Contributor for the deployment identity | The promotion uploads the model to the workspace's storage account. | Azure Machine Learning workspace storage in Stage and Prod |
| Foundry User for the deployment identity | The agent in part 6 creates and calls a Foundry agent. | AI Foundry account in Dev |

## 1. Add Stage and Prod

> [!WARNING]
> Running a scenario is the approval. It deploys billable resources to Azure, and there is no separate confirm
> step.

A project keeps its number in every environment. Scale set `001` exists in Dev; you add the same suffix for
Stage and for Prod, then add project 001 to each with the settings it has in Dev.

Save the project settings once:

```powershell
'{"enableAzureMachineLearning": "true", "enableAIFoundry": "true", "enableAFoundryCaphost": "true", "deployModel_gpt_X": "true", "modelGPTXName": "gpt-5.4-mini", "modelGPTXVersion": "2026-03-17", "modelGPTXSku": "DataZoneStandard", "modelGPTXCapacity": "30", "enableAksForAzureML": "false", "ENABLE_APIM": "false", "ENABLE_KONG": "false"}' | Set-Content .\project-settings.json
```

### Stage

<details markdown="1" data-factory-tool="CLI (PowerShell)" open>
<summary>CLI (PowerShell)</summary>

```powershell
azurefactory esaf add-scale-set 001 stage --cidr 10.224.0.0/16 --wait
```

```powershell
azurefactory esaf upsert-project 001 stage --scale-set 001 --settings-json .\project-settings.json --wait
```

</details>
<!-- /factory-tool -->

<details markdown="1" data-factory-tool="CLI (bash)">
<summary>CLI (bash)</summary>

```bash
azurefactory esaf add-scale-set 001 stage --cidr 10.224.0.0/16 --wait
azurefactory esaf upsert-project 001 stage --scale-set 001 --settings-json ./project-settings.json --wait
```

</details>
<!-- /factory-tool -->

<details markdown="1" data-factory-tool="Python SDK">
<summary>Python SDK</summary>

```python
import json
from azurefactory import esaf

settings = json.load(open("project-settings.json", encoding="utf-8"))
esaf.add_scale_set("001", "stage", cidr="10.224.0.0/16").wait()
state = esaf.upsert_project("001", "stage", scale_set="001", settings=settings).wait()
print(state["status"], "-", state["message"])
```

</details>
<!-- /factory-tool -->

### Prod

<details markdown="1" data-factory-tool="CLI (PowerShell)" open>
<summary>CLI (PowerShell)</summary>

```powershell
azurefactory esaf add-scale-set 001 prod --cidr 10.225.0.0/16 --wait
```

```powershell
azurefactory esaf upsert-project 001 prod --scale-set 001 --settings-json .\project-settings.json --wait
```

</details>
<!-- /factory-tool -->

<details markdown="1" data-factory-tool="CLI (bash)">
<summary>CLI (bash)</summary>

```bash
azurefactory esaf add-scale-set 001 prod --cidr 10.225.0.0/16 --wait
azurefactory esaf upsert-project 001 prod --scale-set 001 --settings-json ./project-settings.json --wait
```

</details>
<!-- /factory-tool -->

<details markdown="1" data-factory-tool="Python SDK">
<summary>Python SDK</summary>

```python
esaf.add_scale_set("001", "prod", cidr="10.225.0.0/16").wait()
state = esaf.upsert_project("001", "prod", scale_set="001", settings=settings).wait()
print(state["status"], "-", state["message"])
```

</details>
<!-- /factory-tool -->

A scale set takes 15 to 30 minutes and a project 60 to 90 minutes. Each call runs the same pipelines as Dev,
`infra-common.yml` and `infra-project.yml`, with the environment set to `test` or `prod`. ESAF adds the
environment to the existing project: one project, one `variables.json`, one resource group per environment.

List the result. You see a common and a project resource group for `dev`, `test` and `prod`:

```powershell
az group list --query "[].name" -o tsv | Select-String 'esml-(common|project001)-'
```

## 2. Install the MLOps template

The template ships on the `main` branch of the accelerator. Check out only its folders next to your repository:

```powershell
git clone --depth 1 --filter=blob:none --sparse https://github.com/jostrm/azure-enterprise-scale-ml ..\esml-main
git -C ..\esml-main sparse-checkout set copy_my_subfolders_to_my_grandparent/mlops usecase_code/50-ml-model-factory/user-config/model
```

Install it into your repository, with the scenario and its verified data:

```powershell
python ..\esml-main\copy_my_subfolders_to_my_grandparent\mlops\03_mlops_2026-09\scripts\install.py --consumer . --scenario air-passengers --data ..\data\air-passengers
```

The installer copies four workflows and their setup action to `.github`, the scenario and the selection policy
to `mlops`, and one configuration per environment to `mlops\config`. It keeps files that already exist.

The scenario ships with a seasonal period of 12. Start from a weak baseline instead, so that your first check-in
has a model to beat:

```powershell
(Get-Content mlops\scenarios\air-passengers.json -Raw).Replace('"seasonal_period": 12', '"seasonal_period": 1') | Set-Content mlops\scenarios\air-passengers.json -NoNewline
```

Fill the configuration of the three environments. The command reads your project's `variables.json` and finds
the workspace, the compute cluster and the lake of each environment in Azure. It changes nothing in Azure:

```powershell
'dev', 'test', 'prod' | ForEach-Object { python mlops\scripts\configure.py --environment $_ }
```

Tell the workflows which runner to use and who may approve a model for Prod:

```powershell
'DEV', 'TEST', 'PROD' | ForEach-Object { '["self-hosted","Linux","aifactory-admin-vm"]' | gh variable set "MLOPS_RUNNER_$_" }
gh variable set MLOPS_APPROVERS --body (gh api user --jq .login)
```

> [!NOTE]
> **Stage and Prod in Dev's subscription.** They then deploy with Dev's GitHub environment and identity. Tell
> the workflows so. Skip this when Stage and Prod have their own GitHub environments, `Stage` and `Prod`.

```powershell
'STAGE', 'PROD' | ForEach-Object { gh variable set "MLOPS_ENVIRONMENT_$_" --body Dev }
'{"dev":"Dev","test":"Dev","prod":"Dev"}' | gh variable set MLOPS_GITHUB_ENVIRONMENTS
```

Commit the installation. `[skip ci]` keeps this first push from starting a training run before the environments
are prepared:

```powershell
git add .github mlops
git commit -m "Install the MLOps template [skip ci]"
git push
```

## 3. Train the first model in Dev

Define one helper for this terminal session. It returns the latest run of a workflow:

```powershell
function Get-LastRunId($workflow) { gh run list --workflow $workflow --limit 1 --json databaseId --jq '.[0].databaseId' }
```

Prepare each environment once. The setup workflow binds the lake as a datastore, creates the pinned Azure
Machine Learning environment and publishes the verified data to the lake:

```powershell
'dev', 'test', 'prod' | ForEach-Object { gh workflow run mlops-setup.yml -f environment=$_ }
```

The setup publishes the data once per environment and data version. To run it again for an environment that
already holds the data, add `-f seed_lake=false`: a second publication of the same version is refused.

Wait until the three runs show a check mark (`completed`, `success`):

```powershell
gh run list --workflow mlops-setup.yml --limit 3
```

Train the baseline in Dev. `start_stage=false` keeps this first model in Dev:

```powershell
gh workflow run mlops-dev.yml -f start_stage=false
```

Follow the run. It takes about 10 minutes:

```powershell
gh run watch (Get-LastRunId mlops-dev.yml) --exit-status
```

Read the outcome. The registry had no leading model, so the baseline takes the lead:

```powershell
gh run view (Get-LastRunId mlops-dev.yml) --log | Select-String '"decision"|"leader"'
```

`"decision": "candidate_wins"` and a leader such as `azureml:M05_air_passengers:1` mean that version 1 is
registered in the Dev workspace with the tag `leading=true`.

## 4. Check in a better model

Change the scenario to a seasonal period of 12, commit and push:

```powershell
(Get-Content mlops\scenarios\air-passengers.json -Raw).Replace('"seasonal_period": 1', '"seasonal_period": 12') | Set-Content mlops\scenarios\air-passengers.json -NoNewline
git add mlops\scenarios
git commit -m "air-passengers: seasonal period 12"
git push
```

The push starts **MLOps Dev**. Follow it:

```powershell
gh run watch (Get-LastRunId mlops-dev.yml) --exit-status
```

The run trains the candidate in an Azure Machine Learning pipeline and compares it with the leading version
through the selection policy in `mlops\config\model-selection.json`. Only a winner is registered. It gets the
tag `leading=true`, the old leader gets `leading=false`, and the run packages the winner and starts **MLOps
Stage**:

```powershell
gh run view (Get-LastRunId mlops-dev.yml) --log | Select-String '"decision"|"leader"'
```

**MLOps Stage** registers the same package in the Stage workspace, smoke-tests it and runs the batch scoring
pipeline. Then it opens an issue and waits. After about 10 minutes, three jobs are done and the approval gate is
in progress:

```powershell
gh run view (Get-LastRunId mlops-stage.yml)
```

A model is never retrained or relabeled on its way to Prod. It travels as a package with a SHA-256 hash per
file, and each workspace records where it came from.

## 5. Approve for Prod

The approval gate is an issue that holds the evidence: the model, the batch predictions and the run.

```powershell
gh issue list
```

Read it, then approve with a comment. Use the number from the list. Only a login in `MLOPS_APPROVERS` counts,
`/reject` stops the run, and the gate closes after 6 hours:

```powershell
gh issue comment 1 --body "/approve"
```

Follow the rest of the run. It registers the approved package in the Prod workspace:

```powershell
gh run watch (Get-LastRunId mlops-stage.yml) --exit-status
```

### Verify the result

Ask the Prod workspace for the model. The leading version came from Dev:

```powershell
$prod = (Get-Content mlops\config\esml-rollout.prod.json | ConvertFrom-Json).runtime
az rest --method get --url "https://management.azure.com/subscriptions/$($prod.subscription_id)/resourceGroups/$($prod.resource_group)/providers/Microsoft.MachineLearningServices/workspaces/$($prod.workspace_name)/models/M05_air_passengers/versions?api-version=2024-10-01" --query "value[].{version:name, leading:properties.tags.leading, from:properties.tags.origin_environment, fromVersion:properties.tags.origin_model_version}" -o table
```

## 6. Let an agent retrain the model

The [agent use case](../../../usecase_code/40-agent-factory/49-agent-training-ml-churn-prediction/readme.md)
gives a Foundry agent four tools: read the status, retrain, run batch inference and summarize the predictions.
The workflow prepares the agent from your MLOps configuration and the leading model in Dev. Every write to
Azure is bound to a plan, and the run approves exactly that plan.

```powershell
gh workflow run genaiops-dev.yml
```

Follow the run. It takes about 12 minutes:

```powershell
gh run watch (Get-LastRunId genaiops-dev.yml) --exit-status
```

Download the receipts and read the tool calls and the agent's answer:

```powershell
gh run download (Get-LastRunId genaiops-dev.yml) -n agent-receipts -D ..\agent-receipts
$answer = Get-ChildItem ..\agent-receipts -Recurse -Filter answer.json | Get-Content -Raw | ConvertFrom-Json
$answer.function_calls | Format-Table name, ok
$answer.answer
```

The agent retrains through the same pipeline as MLOps Dev and applies the same selection policy. With unchanged
data, the candidate equals the leading model, so the answer says `champion_kept` and the batch forecast comes
from the model you checked in.

## Clean up resources

Delete the project in each environment, then the scale sets, with
[Quickstart: Clean up](05-clean-up.md). Delete Prod and Stage before Dev.

## Next step

- [MLOps: Machine learning model factory](../30-39/37-mlops.md) explains the model lifecycle, the selection
  policy and the promotion package.
- [The MLOps template](../../../copy_my_subfolders_to_my_grandparent/mlops/03_mlops_2026-09/readme.md) lists
  every workflow variable.
