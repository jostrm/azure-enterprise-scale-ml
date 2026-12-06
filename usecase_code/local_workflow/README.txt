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

ML teaching/quickstart coexistence: the teaching generator recognizes only the
exact local_workflow entry metadata for each quickstart; its own teaching files
remain drift-checked. If Agent49 reports quickstart.ipynb as an unexpected teaching
file, check `python -c "import ml_model_factory.examples as e; print(e.__file__)"`.
Use the generator from the same reviewed checkout/consumer, not an older installed
ESML wheel's bundled engine. For checkout tests, prepend the explicit
usecase_code\50-ml-model-factory\accelerator\src to process-local PYTHONPATH (plus
the selected ESML source as needed). Do not overwrite unrelated consumer edits,
remove drift guards or regenerate arbitrary teaching notebooks to hide the error.

From the repository root:
  python -B usecase_code\local_workflow\generate.py
  python -B usecase_code\local_workflow\generate.py --write
  python -B -m unittest discover -s usecase_code\local_workflow\tests -v

manifest.json records all supported entries, source evidence, scenarios and
explicit exclusions. The ML catalog has 126 leaves, of which 124 are supported:
the two streaming AutoML forecasting routes require observed request-aligned
history and are intentionally excluded. Retired, placeholder, assets, helpers
and navigation directories are not fictitious applications.

Release inventory
-----------------
Run generation from the target checkout only; do not copy main's manifest or
generated clients over missing release templates. Both the template directory
and its source evidence must exist. Missing prerequisites/SharePoint templates
are recorded as exclusions and are never restored by generation. --write only
updates expected generated files; it does not delete previously copied orphans.
Review the resulting diff before integrating.
An absent native ML catalog is an explicit exclusion, not an import failure or a
reason to restore another branch's ML templates. Programmatic generation keeps
its manifest and clients in the requested checkout, never the generator's source
checkout.

ML teaching and quickstart notebooks have different owners. The teaching
generator recognizes only the exact leaf-specific local_workflow metadata on
quickstart.ipynb; it does not rewrite that driver or ignore unrelated notebooks.
The copied-template Agent49 regression exercises its real scenario write/render
path and verifies that the quickstart bytes survive and a second render is clean.
Use the copied factory's current accelerator source/environment when checking
consumer notebooks; installing an older generator does not update that ownership
contract.

Some releases move esml-v2, mcp, healthmodel and
copy_my_subfolders_to_my_grandparent beneath usecase_code. The manifest classifies
these roots when present, but moving SDKs/operators does not make them application
leaves. Existing teaching/copy notebooks must not be executed automatically.
These SDK/operator surfaces are not part of the numbered-template leaf count.
Classification alone is not runnable coverage. Conditional MCP, Health Model and
ESML entries cover real finite operator examples, not fictitious servers.

The four known mcp/usecase_code examples have distinct source-backed contracts:
  foundry_connection_plan.py: explicit IDs/endpoint, offline plan; no apply.
  foundry_readonly.py: configured local preview; --live-read-only explicitly
    enables paid inference and approved MCP reads.
  read_only_client.py: real Factory API health/capability reads over a managed
    stdio child; read-only does NOT mean offline.
  health_models.py: foreground stdio extension, not an HTTP application.
When all four scripts and mcp/pyproject.toml exist beneath usecase_code, generation
adds mcp/usecase_code/quickstart.ipynb and Start-Local.ps1 plus mcp/.local-workflow.
Select EntryScript explicitly (blank means foundry_connection_plan.py). ConfigFile
is reviewed sample-argument JSON; RuntimeFile is the actual Factory agent config
for runtime examples. The generated notebook lists exact required/optional keys.
The helper only runs the native configured preview for foundry_readonly.py; paid
model inference remains a separately approved native CLI operation. For health,
an official MCP client calls only health_api_version on the actual extension and
closes the stdio child on success or error. Both health and read_only_client require
AllowAzure even though they are read-only. No HTTP Start/Stop, deployment or
permission grant is inferred. Runtime examples also require the selected full
repository and separately reviewed shared agent dependencies in the local .venv.
Missing packages/source fail actionably; they are never restored from another
branch. Main's root-level mcp package is not moved or modified by this generator.

When healthmodel/usecase_code and its six real scripts/bundled demo inventory exist,
generation adds one operator notebook/launcher. Run defaults to
06_multiple_models.py --demo: offline planning with temporary local preparation
files cleaned by the native planner, not Azure deployment. EntryScript can select
01_read_health.py/02_alerts.py/05_mcp_tools.py for live read-only observations,
04_ai_triage.py for explicitly approved billed Foundry triage, or
03_external_signals.py for annotation preview only. Live reads/triage require
AllowAzure; every Run requires AllowWrite. No --apply, external URL probing, alert
mutation or HTTP server is exposed. The notebook documents exact JSON inputs and
optional auth/Foundry dependencies not implicitly installed by local Setup.

When esml-v2/examples/app_layer has its two actual CLI scripts, generation adds
one offline operator notebook/launcher. plan_azureml_scenarios.py takes ConfigFile
(reviewed rollout), SourcesFile (scenario JSON directory), Output (new/empty
directory). azureml_rollout.py exposes only prepare with reviewed settings and a
strict preparation selection. No --execute, job submission, model registration or
deployment is forwarded. Existing notebook/Databricks teaching content remains
manually reviewed; pipelines.py/dataops_adapter.py/silver_shareback.py are imported
composition helpers, not standalone apps. Keep the native package's documented
ML factory build/runtime source dependency; do not restore from another branch.

Managed Windows processes bind only 127.0.0.1, refuse occupied ports, persist
PID/executable/root/start-time and require HTTP readiness. Stop verifies a held
OS handle before termination; it never kills by name. Runtime logs live in
.quickstart-runtime and may be sensitive. This is a trusted single-user
workstation workflow, not an authentication boundary between OS users.

Check does not sign in, modify Azure CLI context, change machine settings,
download corpus data, grant roles, deploy, publish or bypass network controls.
Management permissions are not data-plane authorization. Cloud actions require
explicit approval plus approved identity, network connectivity and source scope.
