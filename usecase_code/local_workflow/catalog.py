"""Source-backed inventory; generated clients never infer a server from a folder name."""
from __future__ import annotations

import importlib.util
from pathlib import Path
import sys
from release_catalog import ROOTS as RELEASE_ROOTS, extend as extend_release


ROOTS = {
    "00-install-prereqs": "Administrator-only installer; offline prerequisite notebook, no automatic elevation.",
    "10-azure-function": "Two Function templates; local checks/tests, not invented HTTP servers.",
    "20-agent-foundry": "Current Responses/Fabric scripts; retired examples and imported agent definitions excluded.",
    "30-machine-learning": "Empty README placeholder; canonical runnable templates are in 50-ml-model-factory.",
    "40-agent-factory": "Shared operator, application, hosted framework leaves and dedicated CLIs.",
    "50-ml-model-factory": "Canonical catalog determines supported serving/task/technology leaves.",
}
ROOTS.update(RELEASE_ROOTS)

MOVED_ROOTS = {
    "esml-v2": "SDK/library with conditional offline operator examples; no application server.",
    "mcp": "MCP library/transport/deployment code; conditional operator samples driver covers the four actual scripts, not an invented HTTP application.",
    "healthmodel": "Health-model library/infrastructure with conditional operator samples; no automatic deployment or live health operations.",
    "copy_my_subfolders_to_my_grandparent": RELEASE_ROOTS["copy_my_subfolders_to_my_grandparent"],
}


def build(root: Path) -> dict:
    entries = []
    exclusions = [
        {"path": "30-machine-learning", "reason": ROOTS["30-machine-learning"]},
        {"path": "20-agent-foundry/_legacy", "reason": "Retired classic Assistants examples; preserved as teaching source, not a supported runnable quickstart."},
        {"path": "20-agent-foundry/multi-agent", "reason": "Imported create_agent definitions only; no standalone execution entrypoint."},
        {"path": "40-agent-factory/40-aifactory-agent-v2", "reason": "Explicit README-only placeholder; use the implemented sibling."},
        {"path": "data", "reason": "Source data, not an application."},
        {"path": "**/images, **/data, **/tests, **/infra, **/config, **/scripts", "reason": "Assets, tests, infrastructure and implementation helpers belong to their owning template; not independent runnable leaves."},
        {"path": "40-agent-factory/agent_factory", "reason": "Shared operator package, covered by the 40-agent-factory entry."},
        {"path": "50-ml-model-factory/accelerator, ml-environment, user-config", "reason": "Shared engine, environments, configuration and teaching helpers; covered by model-factory root and catalog leaves."},
    ]

    def add(key, path, title, *, kind="cli", workspace=".", requirements=None,
            run=None, cloud=False, source=None, notes="", python="3.13",
            config=None, tests=None, server=None, existing=False):
        entry = dict(id=key, path=path, title=title, kind=kind, workspace=workspace,
                     requirements=requirements, run=run, cloud=cloud,
                     evidence=source or [], notes=notes, python=python, config=config,
                     tests=tests, server=server, existing=existing)
        entry["actions"] = ["Check", "Validate"]
        if requirements:
            entry["actions"].append("Setup")
        if run:
            entry["actions"].append("Run")
        if server:
            entry["actions"] += ["Start", "Stop"]
        if tests:
            entry["actions"].append("Test")
        entries.append(entry)
        return entry

    add("prerequisites", "00-install-prereqs", "Workstation prerequisites", kind="prerequisites",
        source=["Install_VSCode_SDKs_RunAsAdmin.bat"],
        notes="The existing .bat changes the machine and requires administrator approval. Check only reports installed tools; do not run it from Run All.")
    add("storage-function", "10-azure-function/11_func_read_from_storage", "Storage Azure Function",
        requirements="requirements.txt", source=["function_app.py", "host.json", "azure_func.py"],
        config="local.settings.json", run=["function-health"],
        notes="Run invokes the existing health_check Python Function in-process, offline (not a server or a blob read). Function Core Tools v4 is a separate prerequisite. The standalone azure_func.py contains placeholders and downloads data; review it manually. No managed Start: Core Tools launches workers and is not a single owned loopback process. Deployment is not local execution.")
    add("lifecycle-function", "10-azure-function/12_func_aifactory_lifecycle", "Lifecycle Azure Function",
        requirements="requirements.txt", source=["function_app.py", "host.json"],
        config="local.settings.example.json", tests=["-m", "pytest", "-q", "tests"],
        notes="Test runs the existing offline service/adapter tests. Live Function routes can mutate infrastructure; use the documented approved L1/L2 flow. No managed Start because Core Tools owns a worker tree.")
    add("foundry-examples", "20-agent-foundry", "Responses API and Fabric examples",
        requirements="requirements.txt", run=["agent_04_prompt_rag_responses_api.py"],
        source=["agent_04_prompt_rag_responses_api.py", "agent_05_fabric_data_agent.py"],
        cloud=True, config="../.env",
        notes="Run selects the reviewed Responses API script; set EntryScript to agent_05_fabric_data_agent.py for Fabric. These teaching scripts may publish agents/indexes and make billed calls. Inspect source and supply approved configuration first; no automatic sign-in.")

    factory = "40-agent-factory"
    operator_notes = ("Uses the shared operator, not the hosted main.py on the workstation. Run renders an offline "
                      "plan for the explicit ConfigFile and Target. Hosted runtime dependencies belong in Foundry. "
                      "Management access does not grant source data access; project/data identity and private DNS must be approved separately.")
    add("agent-factory", factory, "Agent Factory operator", requirements="requirements.txt",
        run=["-m", "agent_factory", "plan", "--config", "{config}", "--target", "{target}"],
        source=["agent_factory/__main__.py"], config="config.example.json", notes=operator_notes,
        tests=["-m", "unittest", "discover", "-s", "tests"])
    add("factory-agent", factory + "/40-aifactory-agent", "AI Factory documentation agent",
        requirements="requirements.lock.txt", run=["-m", "aifactory_agent", "--config", "{config}", "knowledge-status"],
        cloud=True, python="3.12", config="config.example.json",
        source=["aifactory_agent/__main__.py", "aifactory_agent/web.py"],
        server={"adapter": "factory-agent", "health": "/health/ready"},
        tests=["-m", "pytest", "-q", "tests"],
        notes="Start uses the existing ASGI application with loopback-only uvicorn, never its 0.0.0.0 CLI serve binding. Supply reviewed config.local.json with existing indexes/agent and auth. The azurefactory CLI dependency must already be installed in this .venv as documented; no automatic source/RBAC bootstrap.")
    voice = add("voice-sales", factory + "/40-foundry-voice-sales--from-fabric", "Foundry voice sales",
        existing=True, source=["Start-FoundryVoiceSales.ps1", "scripts/workflow_process.py", "quickstart.ipynb"],
        notes="Existing purpose-built safe notebook and PowerShell workflow retained unchanged.")
    voice["existing_actions"] = ["Check", "Setup", "Validate", "Diagnose", "Connectivity", "Discover",
                                 "Publish", "Text", "Smoke", "Start", "Stop", "Test"]
    voice["existing_launcher"] = "Start-FoundryVoiceSales.ps1"
    for path, key, title in [
        ("41-single-agent/prompt-agent", "prompt-agent", "Persistent prompt agents"),
        ("42-multi-agent", "multi-agent", "Hosted multi-agent team"),
        *[(f"41-single-agent/hosted-agent/{name}", f"hosted-{name}", f"Hosted {name}")
          for name in ("agent-framework", "anthropic-agents", "custom", "github-copilot-sdk", "langgraph", "openai-agent-sdk")],
    ]:
        depth = len(Path(path).parts)
        workspace = "/".join([".."] * depth)
        item = add(key, factory + "/" + path, title, workspace=workspace,
            requirements=workspace + "/requirements.txt",
            run=["-m", "agent_factory", "plan", "--config", "{config}", "--target", "{target}"],
            config=workspace + "/config.example.json",
            source=[workspace + "/agent_factory/__main__.py"] + (["main.py"] if key != "prompt-agent" else []),
            notes=operator_notes)
        if key == "prompt-agent":
            item["agents"] = ["knowledge", "reviewer", "docs"]
        elif key == "multi-agent":
            item["agents"] = ["knowledge", "reviewer", "helpdesk-team"]
        else:
            suffix = {"anthropic-agents": "anthropic", "github-copilot-sdk": "copilot-sdk",
                      "openai-agent-sdk": "openai-sdk"}.get(path.rsplit("/", 1)[1], path.rsplit("/", 1)[1])
            item["agents"] = ["knowledge", suffix]
    for name, key, title in [
        ("43-data", "data-ingestion", "Approved data ingestion"),
        ("44-azure-mcp", "azure-mcp", "Azure MCP deployment plan"),
        ("45-aifactory-mcp-gateway", "mcp-gateway", "MCP gateway deployment plan"),
        ("46-factory-chat-agent", "factory-chat", "Factory Chat integration"),
        ("47-aifactory-agent-live-voice", "live-voice", "Live voice integration"),
    ]:
        if key == "data-ingestion":
            run = ["-m", "agent_factory", "plan", "--config", "{config}", "--target", "{target}"]
            workspace, evidence = "..", ["worker.py", "../agent_factory/__main__.py"]
        else:
            run, workspace, evidence = ["deploy.py", "plan"], ".", ["deploy.py"]
            if key == "azure-mcp":
                run += ["--config", "{config}", "--target", "{target}"]
        item = add(key, factory + "/" + name, title, workspace=workspace, requirements="../requirements.txt",
            run=run, source=evidence, config="../config.example.json",
            notes="Run uses the existing offline plan entrypoint, not a local MCP/voice server. Read template deployment parameters first. No upload, ingestion, publication or privilege grant is performed. Environment-driven integration plans require the variables documented by deploy.py.")
        if key in ("mcp-gateway", "factory-chat", "live-voice"):
            item["environment_file"] = True
            item["config"] = None
    for name, key in [("42-multi-agent-fabric-iq", "fabric-iq"), ("43-data-fabric-sharepoint", "fabric-sharepoint")]:
        item = add(key, factory + "/" + name, name, requirements="requirements.txt",
            run=["chat.py", "{question}"], source=["chat.py", "agents.py"],
            config="parameters.env.template", cloud=True,
            notes="Ask an existing persisted agent only after configuration and separate publication are complete. Run never calls agents.py/setup_knowledge.py/upload_documents.py. Review Fabric/SharePoint source authorization and private networking independently of Azure roles.")
        item["environment_file"] = True
    next(e for e in entries if e["id"] == "foundry-examples")["environment_file"] = True
    add("rag-plan", factory + "/45-rag-agent", "Shared lake RAG plan", requirements="../requirements.txt",
        source=["main.py"], config="../config.example.json", cloud=True,
        run=["main.py", "plan", "--config", "{config}", "--sources", "{sources}", "--source", "{source}", "--target", "{target}"],
        notes="Select one reviewed binding in SourcesFile and SourceKey. Run is a read-only CLOUD plan: it discovers Azure resources and reads the selected corpus, so ALLOW_AZURE is mandatory; only Check/Validate are offline. Approve this exact source and its private-network/identity access first. When root source selection is Common, supply binding.staging_storage_account_resource_id and binding.staging_container for existing private storage in the project resource group. Common staging is not supported. Ingestion, publication and role changes remain separate privileged workflows.")
    add("split-tables", factory + "/48-rag-with-splitted-tables-acl-adlsgen2", "Split-table synthetic data",
        requirements="requirements.txt", source=["main.py"], config="config.example.json",
        run=["main.py", "generate", "--output", "{output}"],
        tests=["-m", "unittest", "discover", "-s", "tests"],
        notes="Run generates deterministic synthetic files outside the replaceable template. It does not publish or index them. For separately approved cloud consumption, the native consume-existing --config command performs read-only verification of existing project copies. Native publish --apply is a separate intentional administrator operation, never invoked by this launcher. Subsequent ACL and paid-model experiments remain manually approved source workflows.")
    add("churn-training", factory + "/49-agent-training-ml-churn-prediction", "Churn offline reproduction",
        requirements="requirements.txt", source=["main.py"], config="config.example.json",
        run=["main.py", "offline", "--config", "{config}", "--work", "{output}"],
        tests=["-m", "unittest", "discover", "-s", "tests"],
        notes="Run executes the actual offline reproduction with synthetic data in a new external output folder. Install the documented esml-v2[train,storage,dev] dependency in this local .venv separately. No Kaggle download or Azure mutation. The separately approved native create-usecase consumes prepublished project releases and verifies remote manifests/blueprints without shared writes. Shared publication is an administrator-only plan --publish-shared then publish-shared --approved-plan ... --plan-sha256 ... --apply workflow; it is never invoked by this launcher or hosted agent tools. Environment outputs retain the configured project use-case paths.")

    if (root / "mcp/usecase_code").is_dir():
        add("mcp-operator-samples", "mcp/usecase_code", "MCP operator examples",
            kind="mcp-samples", requirements="..", run=["mcp-samples"], python=">=3.11",
            source=["foundry_connection_plan.py", "foundry_readonly.py",
                    "read_only_client.py", "health_models.py", "../pyproject.toml"],
            notes="EntryScript explicitly selects one of four real source examples. The default is an offline "
                  "Foundry connection plan, never apply. foundry_readonly.py runs only its configured local preview, "
                  "never paid inference. read_only_client.py and health_models.py require AllowAzure for real "
                  "Factory API reads even though they are read-only. Health uses a bounded MCP client session "
                  "against the original stdio extension and closes that child; no HTTP Start/Stop is invented. "
                  "Use a reviewed full repository and separately installed shared agent dependencies for runtime "
                  "examples. Management access is not source-data permission.")

    if (root / "healthmodel/usecase_code").is_dir():
        add("healthmodel-operator-samples", "healthmodel/usecase_code", "Health Model operator examples",
            kind="healthmodel-samples", requirements="..", run=["healthmodel-samples"], python=">=3.10",
            source=["01_read_health.py", "02_alerts.py", "03_external_signals.py", "04_ai_triage.py",
                   "05_mcp_tools.py", "06_multiple_models.py", "_common.py", "../pyproject.toml",
                   "../tests/fixtures/test-env-resources.json"],
            notes="Run defaults to the existing 06_multiple_models.py --demo with anonymized offline inventory. "
                  "EntryScript selects read-only health/alert/tool observations, a local annotation preview, "
                  "or explicitly billed AI triage. No apply, external URL probing, alert changes, deployment, "
                  "or invented HTTP server. Live reads/triage require AllowAzure, separately approved identity "
                  "and private networking; triage also requires the documented Foundry dependencies.")
    if (root / "esml-v2/examples/app_layer").is_dir():
        item = add("esml-operator-samples", "esml-v2/examples/app_layer", "ESML offline operator preparation",
            kind="esml-samples", requirements="../..", run=["esml-samples"], python=">=3.10,<3.14",
            source=["plan_azureml_scenarios.py", "azureml_rollout.py", "../../pyproject.toml"],
            notes="Run compiles reviewed model scenarios through the existing offline AppLayer script. "
                  "Alternatively select azureml_rollout.py for its prepare action only. No execute, submit, "
                  "register, publish or deploy action is forwarded. Existing notebooks and imported "
                  "composition helpers remain teaching content and are never executed by this driver.")
        item["editable"] = False  # Native esml_build exposes wheel builds, not editable builds.
    for name, reason in (
        ("healthmodel", "Library, bicep, definitions, catalog and tests support its operator samples; not separate runnable application leaves."),
        ("esml-v2", "SDK and imported AppLayer composition helpers support offline operator preparation and ML leaves. Original teaching notebooks are preserved, never automatically executed."),
        ("mcp", "Library, runtime transports and deployment tooling support the four operator scripts; no inferred daemon."),
        ("copy_my_subfolders_to_my_grandparent", "Mutating copy/bootstrap teaching notebooks, not application leaves; execute only through the separately reviewed bootstrap workflow."),
    ):
        if (root / name).is_dir():
            exclusions.append({"path": name + " (non-entry helper surfaces)", "reason": reason})

    mlroot = root / "50-ml-model-factory"
    module_path = mlroot / "accelerator" / "src" / "ml_model_factory" / "usecases.py"
    if module_path.is_file():
        spec = importlib.util.spec_from_file_location("_quickstart_ml_catalog", module_path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        import json
        scenarios = [json.loads(p.read_text(encoding="utf-8"))
                     for p in sorted((mlroot / "user-config/model/scenarios").glob("*.json"))]
        add("model-factory", "50-ml-model-factory", "ML model factory", kind="ml-root",
            requirements=".", python=">=3.10,<3.14", source=["pyproject.toml", "accelerator/src/ml_model_factory/cli.py"],
            run=["-m", "ml_model_factory", "usecases"], config="user-config/runtime.example.json",
            notes="Run lists actual supported engines/scenarios. Choose a leaf below for its offline rendering workflow; original scenario notebooks remain teaching content.",
            tests=["-m", "pytest", "-q", "accelerator/tests"])
        for leaf in module.catalog():
            path = "50-ml-model-factory/" + str(leaf.folder)
            if not leaf.supported:
                exclusions.append({"path": path, "reason": leaf.reason})
                continue
            depth = len(leaf.folder.parts)
            workspace = "/".join([".."] * depth)
            names = [s["name"] for s in scenarios if s["task"] == leaf.task
                     and str(leaf.folder) in s.get("example_leaves", [str(leaf.folder)])]
            item = add("ml-" + str(leaf.folder).replace("/", "-"), path,
                       f"{leaf.pattern} / {leaf.task_folder} / {leaf.technology.title}", kind="ml",
                       workspace=workspace, requirements=workspace, python=">=3.10,<3.14",
                       source=[workspace + "/accelerator/src/ml_model_factory/cli.py"],
                       run=["ml-render"], config=workspace + "/user-config/runtime.example.json",
                       notes=leaf.training + "\n" + leaf.serving + "\n" + "\n".join(leaf.prerequisites + leaf.limitations))
            item.update(pattern=leaf.pattern, task=leaf.task, task_folder=leaf.task_folder,
                        technology=leaf.technology.key, engine=leaf.technology.engine,
                        mode=leaf.mode, esml=leaf.esml, scenarios=names)
    else:
        exclusions.append({
            "path": "50-ml-model-factory",
            "reason": "Not runnable in this checkout; native ML catalog source is absent: "
                      "accelerator/src/ml_model_factory/usecases.py",
        })
    extend_release(add, exclusions)
    available = []
    for entry in entries:
        missing = [source for source in entry["evidence"]
                   if not (root / entry["path"] / source).is_file()]
        if not (root / entry["path"]).is_dir():
            missing.insert(0, "(template directory)")
        if missing:
            exclusions.append({
                "path": entry["path"],
                "reason": "Not runnable in this checkout; required source is absent: " + ", ".join(missing),
            })
        else:
            available.append(entry)
    roots = {name: description for name, description in {**ROOTS, **MOVED_ROOTS}.items()
             if (root / name).is_dir()}
    return {"schema": 1, "roots": roots, "entries": available, "exclusions": exclusions}
