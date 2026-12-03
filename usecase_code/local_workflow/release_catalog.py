"""Source-backed v1.26 templates outside the numbered use-case roots."""


ROOTS = {
    "esml-v2": "Relocated ESML SDK and application-layer examples; no retired repository-root SDK.",
    "healthmodel": "Health model package, offline definitions and explicit deployment tooling.",
    "mcp": "Governed MCP package and pinned API/MCP container release tooling.",
    "copy_my_subfolders_to_my_grandparent": "Runnable ADF and MLOps templates; README-only placeholders excluded.",
}


def extend(add, exclusions):
    add("esml-sdk", "esml-v2", "ESML model comparison", requirements=".", python=">=3.10,<3.14",
        source=["pyproject.toml", "azure_esml/cli.py"],
        run=["-m", "azure_esml", "compare-models", "--policy", "{config}", "--candidate", "{sources}",
             "--no-champion", "--output", "{output}"],
        tests=["-m", "pytest", "-q", "tests"],
        notes="Run performs the native offline no-champion quality-policy comparison, not training or publication. "
              "ConfigFile is the reviewed selection policy; SourcesFile is candidate comparison evidence; Output "
              "is a new decision JSON file. Use the existing SDK render/submit commands separately for pipeline "
              "operations. This SDK lives beside 50-ml-model-factory in usecase_code or the copied consumer subtree.")
    add("esml-application", "esml-v2/examples/app_layer", "ESML scenario planning", requirements="../..",
        python=">=3.10,<3.14", source=["plan_azureml_scenarios.py", "azureml_rollout.py"],
        run=["plan_azureml_scenarios.py", "--config", "{config}", "--scenarios", "{source}", "--output", "{output}"],
        notes="Run uses the real offline scenario planner. ConfigFile is the reviewed rollout JSON; SourceKey "
              "is the existing model-factory scenario directory; Output must be a new empty directory. "
              "It renders receipts and pipelines but never submits jobs or publishes source data. Keep the "
              "relocated SDK and model-factory sibling together; the other app-layer files are supporting examples.")
    add("healthmodel", "healthmodel", "Health model definitions", requirements=".", python="3.13",
        source=["aif_healthmodel.py", "pyproject.toml", "bicep/main.bicep", "src/aifactory_healthmodel/cli.py"],
        run=["aif_healthmodel.py", "models"], tests=["-m", "pytest", "-q", "tests", "-m", "not azure"],
        notes="Run lists and validates the real built-in model definitions offline. For project planning use "
              "aif_healthmodel.py plan with explicit environment/project and --inventory to remain offline. "
              "Native deploy, provider registration, Monitoring Reader grants, signals and AI triage require "
              "separate authorization; no quickstart action invokes them. Test disables both live-test gates.")
    add("healthmodel-bicep-example", "healthmodel/bicep/examples", "Health model Bicep parameter rendering",
        requirements="../..", python=">=3.10,<3.14", source=["render_example.py"],
        run=["render_example.py", "--output", "{output}"],
        notes="Run renders the actual anonymized inventory example offline into an explicit new Output JSON "
              "file. It preserves the checked-in example and refuses existing output files. This is not a "
              "live resource inventory or deployment. Keep the complete healthmodel subtree, including its "
              "definitions, source and anonymized test fixture.")
    add("governed-mcp", "mcp", "Governed MCP tool discovery", requirements=".", python="3.13",
        source=["pyproject.toml", "src/aifactory_mcp/__main__.py"], cloud=True,
        run=["-m", "aifactory_mcp", "tools", "--config", "{config}", "--scope", "{target}", "--object-id", "{source}"],
        tests=["-m", "pytest", "-q", "tests"],
        notes="Run invokes the actual authenticated local stdio MCP client/server to list tools. ConfigFile must "
              "be reviewed agent settings; Target is the exact configured scope and SourceKey the explicit "
              "trusted local operator object ID. AllowAzure and AllowWrite are mandatory because runtime "
              "initialization may access configured services. Install the documented agent/azurefactory dependencies "
              "separately. This is not a fake HTTP server or an approval of factory writes; no managed Start is offered "
              "for the stdio process tree. Container API/MCP workflows are in deploy.")
    add("mcp-containers", "mcp/deploy", "API and MCP container release verification", requirements="..",
        python="3.13", source=["Dockerfile.api", "Dockerfile.mcp", "launch.py", "rollout.py", "prepare-release.py"],
        run=["prepare-release.py", "--verify", "--output", "{output}"],
        tests=["-m", "pytest", "-q", "../tests/test_release_scaffold.py", "../tests/test_rollout_scaffold.py"],
        notes="Run verifies an existing sealed local release at Output using the real release verifier. It never "
              "builds images, downloads wheels, signs in or deploys. Both Dockerfiles and launch.py are real "
              "container entrypoints: the API requires separately pinned API source; MCP requires reviewed "
              "runtime/auth configuration. Preserve those source pins and the Linux wheelhouse. Use prepare-release.py "
              "for separately reviewed packaging and rollout.py for explicit plan/approved deployment phases; "
              "the shipped rollout target is a fixed pilot, not a generic customer deployment.")
    add("mcp-examples", "mcp/usecase_code", "MCP read-only client examples", requirements="..",
        python="3.13", cloud=True,
        source=["read_only_client.py", "foundry_readonly.py", "foundry_connection_plan.py", "health_models.py"],
        run=["read_only_client.py", "--config", "{config}", "--scope", "{target}", "--object-id", "{source}"],
        notes="Run selects the real read_only_client.py to discover tools and read Factory API health/capabilities, "
              "without a model or Azure writes. ConfigFile is reviewed agent settings; Target is the exact scope "
              "and SourceKey the authorized local operator object ID. AllowAzure and AllowWrite explicitly permit "
              "network reads/process state. The separate Foundry connection planner is offline; foundry_readonly.py "
              "requires its own live-read-only opt-in for paid inference. health_models.py is an extensible stdio "
              "server example, not an unauthenticated local web app.")
    copy = "copy_my_subfolders_to_my_grandparent"
    adf = add("adf-run-parameters", copy + "/dataops/azure-datafactory", "ADF run parameter rendering",
        requirements="../../../50-ml-model-factory", python=">=3.10,<3.14",
        source=["prepare_run.py", "main.bicep"],
        run=["prepare_run.py", "--runtime", "{config}", "--copy", "{sources}",
             "--job-payload", "{source}", "--output", "{output}"],
        tests=["-m", "unittest", "discover", "-s", "tests"],
        notes="Run uses the native offline builder: ConfigFile is the reviewed runtime JSON, SourcesFile the "
              "copy JSON, SourceKey the ARM job-payload JSON path, and Output a new parameter JSON file. "
              "CLI YAML is not an ARM job payload. Install/copy the model-factory dependency before moving this "
              "template outside the use-case subtree. Factory child deployment and createRun remain separate "
              "approved operations; no identity, role, network or compute provisioning is performed.")
    mlops = add("mlops-ci", copy + "/mlops/03_mlops_2026-09", "MLOps scenario validation",
        requirements="../../../50-ml-model-factory", python=">=3.10,<3.14",
        source=["scripts/ci.py", "ado/ml-factory.yml", "github/ml-factory.yml"],
        run=["scripts/ci.py", "validate", "--scenario", "{config}"],
        tests=["-m", "pytest", "-q", "tests"],
        notes="Run executes the actual shared CI validate subcommand on ConfigFile (a scenario JSON), offline. "
              "ADO/GitHub files are two provider clients of this same script, not separate local apps. "
              "Install/copy the model-factory dependency before moving the template to its consumer location. "
              "Ingest, train and deploy are explicit pipeline operations and are never called by this launcher.")
    for entry in (adf, mlops):
        entry["bundle_root"] = entry["path"]
        entry["model_factory_requirement"] = True
    exclusions.extend([
        {"path": copy + "/dataops/microsoft-fabric", "reason": "README-only placeholder; no executable template."},
        {"path": copy + "/genaiops", "reason": "README-only placeholder; no executable template."},
        {"path": "esml-v2/azure_esml", "reason": "Shared SDK implementation, covered by the SDK root and app-layer example."},
        {"path": "healthmodel/src, catalog, definitions, bicep/main.bicep", "reason": "Package/assets/infrastructure covered by the healthmodel root; the executable Bicep example is cataloged separately."},
        {"path": "mcp/src, infra", "reason": "Package/infrastructure covered by the MCP root and container workflow."},
    ])
