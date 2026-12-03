Local entry workflows
=====================
Start at a template's quickstart.ipynb or Start-Local.ps1. Both call the same
dependency-free workflow.py. Check and Validate are offline/read-only. Validate
means syntax inspection, not proof of identity, data access or cloud readiness.

Run All defaults: all execution/installation/cloud/write switches are false.
Setup requires AllowInstall + AllowWrite and installs only into that leaf's
.venv. Use the Python version reported by Check. Notebook setup optionally adds
ipykernel inside .venv without registering a global kernel. Existing per-template
dependency pins remain authoritative; optional training/cloud/dev extras are
never installed implicitly.

PowerShell examples (run from the selected template):
  .\Start-Local.ps1
  .\Start-Local.ps1 -Action Setup -AllowInstall -AllowWrite -Notebook
  .\Start-Local.ps1 -Action Validate -ConfigFile C:\approved\config.json
  .\Start-Local.ps1 -Action Run -AllowWrite -ConfigFile C:\approved\config.json -Target project001-dev
  .\Start-Local.ps1 -Action Start -AllowAzure -AllowWrite -ConfigFile C:\approved\config.local.json
  .\Start-Local.ps1 -Action Stop -AllowWrite
Only actions listed by Check are supported. Run is manifest-specific, not a
generic shell evaluator. No deployment, publication or grant is inferred.

ML leaves: Run performs the existing engine's offline rendering/preparation,
never automatic execution of another notebook. Choose Scenario and Output.
  Custom / AutoML: RuntimeFile = reviewed runtime.local.json.
  ESML tabular/forecasting pipelines: ConfigFile = esml-rollout.local.json.
  Databricks notebook: ConfigFile = inference-settings.local.json.
  Databricks Azure ML step: ConfigFile = azureml-step.local.json plus RuntimeFile.
The installed/source ESML SDK is a separate prerequisite for ESML preparation.
Original scenario notebooks retain reviewed training/serving teaching flows.
Databricks job rendering defaults to the documented /Workspace/Shared scenario
path and may report unresolved workspace placeholders; resolve them before
separately approved publication. Rendering is not evidence of a cloud run.

Environment-driven templates take ConfigFile as an explicit dotenv file; values
are passed to the child process only. No shell substitution/interpolation is
performed and no values are printed by configuration inspection.

Ownership / copies
------------------
Copy the COMPLETE numbered subtree including hidden .local-workflow. Bootstrap
copies usecase_code wholesale. ML instantiate recursively copies its included
helper. Copying an isolated leaf produces an actionable repair error rather than
running globally installed tools or guessing a sibling checkout.

The generator is authoritative for NEW quickstarts, scripts and identical
runtime bundles. FoundryVoiceSales retains its existing notebook/workflow.
Do not hand-edit generated files or existing ML teaching notebooks.

From the repository root:
  python -B usecase_code\local_workflow\generate.py
  python -B usecase_code\local_workflow\generate.py --write
  python -B -m unittest discover -s usecase_code\local_workflow\tests -v

manifest.json records all supported entries, source evidence, scenarios and
explicit exclusions. The ML catalog has 126 leaves, of which 124 are supported:
the two streaming AutoML forecasting routes require observed request-aligned
history and are intentionally excluded. Retired, placeholder, assets, helpers
and navigation directories are not fictitious applications.

Managed Windows processes bind only 127.0.0.1, refuse occupied ports, persist
PID/executable/root/start-time and require HTTP readiness. Stop verifies a held
OS handle before termination; it never kills by name. Windows virtualenv launches
retain their venv but bypass the redirector, so the recorded PID is the server
process rather than a parent launcher. Runtime logs live in
.quickstart-runtime and may be sensitive. This is a trusted single-user
workstation workflow, not an authentication boundary between OS users.

Check does not sign in, modify Azure CLI context, change machine settings,
download corpus data, grant roles, deploy, publish or bypass network controls.
Management permissions are not data-plane authorization. Cloud actions require
explicit approval plus approved identity, network connectivity and source scope.
