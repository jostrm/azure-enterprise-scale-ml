from __future__ import annotations

import os
import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
YAML_PATH = ROOT / (
    "environment_setup/aifactory/bicep/copy_to_local_settings/azure-devops/"
    "esml-yaml-pipelines/variables/variables.yaml"
)
ENV_TEMPLATE_PATH = ROOT / (
    "environment_setup/aifactory/bicep/copy_to_local_settings/github-actions/.env.template"
)

# ADO -> GitHub variable renames. Keys not listed default to their upper-cased name.
ALIASES = {
    "aifactory_mcp_AppID_seeding_kv_name": "AIFACTORY_MCP_KV_S_NAME_APPID",
    "admin_location": "AIFACTORY_LOCATION",
    "admin_locationSuffix": "AIFACTORY_LOCATION_SHORT",
    "admin_aifactoryPrefixRG": "AIFACTORY_PREFIX",
    "admin_aifactorySuffixRG": "AIFACTORY_SUFFIX",
    "admin_aiSearchTier": "ADMIN_AISEARCH_TIER",
    "aiSearchLocation": "AI_SEARCH_LOCATION",
    "aiSearchFallbackLocationArrayDev": "AI_SEARCH_FALLBACK_LOCATION_ARRAY_DEV",
    "aiSearchFallbackLocationArrayStageProd": "AI_SEARCH_FALLBACK_LOCATION_ARRAY_STAGEPROD",
    "postgreSQLLocation": "POSTGRESQL_LOCATION",
    "postgreSQLFallbackLocationArrayDev": "POSTGRESQL_FALLBACK_LOCATION_ARRAY_DEV",
    "postgreSQLFallbackLocationArrayStageProd": "POSTGRESQL_FALLBACK_LOCATION_ARRAY_STAGEPROD",
    "containerAppsLocation": "CONTAINER_APPS_LOCATION",
    "containerAppsFallbackLocationArrayDev": "CONTAINER_APPS_FALLBACK_LOCATION_ARRAY_DEV",
    "containerAppsFallbackLocationArrayStageProd": "CONTAINER_APPS_FALLBACK_LOCATION_ARRAY_STAGEPROD",
    "containerAppsFallbackVnetAddressPrefix": "CONTAINER_APPS_FALLBACK_VNET_ADDRESS_PREFIX",
    "admin_semanticSearchTier": "AISEARCH_SEMANTIC_TIER",
    "admin_keyvaultSoftDeleteDays": "KEYVAULT_SOFT_DELETE",
    "aifactory_salt": "AIFACTORY_SALT",
    "aifactory_salt_random": "AIFACTORY_SALT_RANDOM",
    "aifactory_version_major": "AIFACTORY_VERSION_MAJOR",
    "aifactory_version_minor": "AIFACTORY_VERSION_MINOR",
    "dev_sub_id": "DEV_SUBSCRIPTION_ID",
    "test_sub_id": "STAGE_SUBSCRIPTION_ID",
    "prod_sub_id": "PROD_SUBSCRIPTION_ID",
    "dev_cidr_range": "DEV_CIDR_RANGE",
    "test_cidr_range": "STAGE_CIDR_RANGE",
    "prod_cidr_range": "PROD_CIDR_RANGE",
    "project_number_000": "PROJECT_NUMBER",
    "project_IP_whitelist": "PROJECT_MEMBERS_IP_ADDRESS",
    "technical_admins_ad_object_id": "PROJECT_MEMBERS",
    "technical_admins_email": "PROJECT_MEMBERS_EMAILS",
    "runNetworkingVar": "RUN_JOB1_NETWORKING",
    "admin_commonResourceSuffix": "ADMIN_COMMON_RESOURCE_SUFFIX",
    "admin_prjResourceSuffix": "ADMIN_PRJ_RESOURCE_SUFFIX",
    "use_ad_groups": "USE_AD_GROUPS",
    "disableLocalAuth": "DISABLE_LOCAL_AUTH",
    "BYOContributorRoleID": "BYO_CONTRIBUTOR_ROLE_ID",
    "disableSubnetJoinAction": "DISABLE_SUBNET_JOIN_ACTION",
    "enableDeleteForDisabledResources": "ENABLE_DELETE_FOR_DISABLED_RESOURCES",
    "deleteAllServicesForProject": "DELETE_ALL_SERVICES_FOR_PROJECT",
    "deleteKeyvaultAlso": "DELETE_KEYVAULT_ALSO",
    "deleteAllForProject": "DELETE_ALL_FOR_PROJECT",
    "cmkDisableForAISearch": "CMK_DISABLE_FOR_AI_SEARCH",
    "cmkDisableForFoundry": "CMK_DISABLE_FOR_FOUNDRY",
    "cleanFoundryCaphost": "CLEAN_FOUNDRY_CAPHOST",
    "policyExemptionAssignmentIds": "POLICY_EXEMPTION_ASSIGNMENT_IDS",
    "policyExemptionDefinitionReferenceIds": "POLICY_EXEMPTION_DEFINITION_REFERENCE_IDS",
    "enableAKS": "ENABLE_AKS",
    "enableAzureMcpServer": "ENABLE_AZURE_MCP_SERVER",
    "aksSkuName": "AKS_SKU_NAME",
    "aksSkuTier": "AKS_SKU_TIER",
    "aksEnablePrivateCluster": "AKS_ENABLE_PRIVATE_CLUSTER",
    "enableElasticsearch": "ENABLE_ELASTICSEARCH",
    "elasticType": "ELASTIC_TYPE",
    "elasticEmail": "ELASTIC_EMAIL",
    "elasticFirstName": "ELASTIC_FIRST_NAME",
    "elasticLastName": "ELASTIC_LAST_NAME",
    "elasticCompanyName": "ELASTIC_COMPANY_NAME",
    "elasticDeploymentSize": "ELASTIC_DEPLOYMENT_SIZE",
    "elasticSku": "ELASTIC_SKU",
    "deployModel_gpt_54_mini": "DEPLOY_MODEL_GPT_54_MINI",
    "subnetProjWebapp": "SUBNET_PROJ_WEBAPP",
    "subnetProjLogicapp": "SUBNET_PROJ_LOGICAPP",
    "logicAppType": "LOGIC_APP_TYPE",
    "tenantId": "TENANT_ID",
    "aifactory-dash-01": "AIFACTORY_DASHBOARD_URL",
    "azure_machinelearning_sp_oid": "TENANT_AZUREML_OID",
    # Per-environment service SKUs (Dev vs Stage/Prod). ADO uses camelCase
    # sku<Service>Dev/StageProd; GitHub uses SKU_<SERVICE>_DEV/STAGEPROD.
    "skuTierAksDev": "SKU_TIER_AKS_DEV",
    "skuTierAksStageProd": "SKU_TIER_AKS_STAGEPROD",
    "skuAksDev": "SKU_AKS_DEV",
    "skuAksStageProd": "SKU_AKS_STAGEPROD",
    "skuStorageAccountDev": "SKU_STORAGEACCOUNT_DEV",
    "skuStorageAccountStageProd": "SKU_STORAGEACCOUNT_STAGEPROD",
    # AI Search reuses the shared ADMIN_AISEARCH_TIER GitHub variable.
    "skuAISearchDev": "ADMIN_AISEARCH_TIER",
    "skuAISearchStageProd": "ADMIN_AISEARCH_TIER",
    "skuAISearchDevArray": "SKU_AI_SEARCH_DEV_ARRAY",
    "skuAISearchStageProdArray": "SKU_AI_SEARCH_STAGE_PROD_ARRAY",
    "skuAIServicesDev": "SKU_AISERVICES_DEV",
    "skuAIServicesStageProd": "SKU_AISERVICES_STAGEPROD",
    "skuOpenAIDev": "SKU_OPENAI_DEV",
    "skuOpenAIStageProd": "SKU_OPENAI_STAGEPROD",
    "skuContentSafetyDev": "SKU_CONTENTSAFETY_DEV",
    "skuContentSafetyStageProd": "SKU_CONTENTSAFETY_STAGEPROD",
    "skuVisionDev": "SKU_VISION_DEV",
    "skuVisionStageProd": "SKU_VISION_STAGEPROD",
    "skuSpeechDev": "SKU_SPEECH_DEV",
    "skuSpeechStageProd": "SKU_SPEECH_STAGEPROD",
    "skuDocIntelligenceDev": "SKU_DOCINTELLIGENCE_DEV",
    "skuDocIntelligenceStageProd": "SKU_DOCINTELLIGENCE_STAGEPROD",
    "skuBingDev": "SKU_BING_DEV",
    "skuBingStageProd": "SKU_BING_STAGEPROD",
    "skuPostgreSQLDev": "SKU_POSTGRESQL_DEV",
    "skuPostgreSQLStageProd": "SKU_POSTGRESQL_STAGEPROD",
    "skuTierPostgreSQLDev": "SKU_TIER_POSTGRESQL_DEV",
    "skuTierPostgreSQLStageProd": "SKU_TIER_POSTGRESQL_STAGEPROD",
    "skuRedisDev": "SKU_REDIS_DEV",
    "skuRedisStageProd": "SKU_REDIS_STAGEPROD",
    "skuSQLDatabaseDev": "SKU_SQLDATABASE_DEV",
    "skuSQLDatabaseStageProd": "SKU_SQLDATABASE_STAGEPROD",
    "skuTierSQLDatabaseDev": "SKU_TIER_SQLDATABASE_DEV",
    "skuTierSQLDatabaseStageProd": "SKU_TIER_SQLDATABASE_STAGEPROD",
    "skuElasticDev": "SKU_ELASTIC_DEV",
    "skuElasticStageProd": "SKU_ELASTIC_STAGEPROD",
    "skuWebAppDev": "SKU_WEBAPP_DEV",
    "skuWebAppStageProd": "SKU_WEBAPP_STAGEPROD",
    "skuTierWebAppDev": "SKU_TIER_WEBAPP_DEV",
    "skuTierWebAppStageProd": "SKU_TIER_WEBAPP_STAGEPROD",
    "skuFunctionDev": "SKU_FUNCTION_DEV",
    "skuFunctionStageProd": "SKU_FUNCTION_STAGEPROD",
    "skuTierFunctionDev": "SKU_TIER_FUNCTION_DEV",
    "skuTierFunctionStageProd": "SKU_TIER_FUNCTION_STAGEPROD",
    "skuAzureMLDev": "SKU_AZUREML_DEV",
    "skuAzureMLStageProd": "SKU_AZUREML_STAGEPROD",
    "skuTierAzureMLDev": "SKU_TIER_AZUREML_DEV",
    "skuTierAzureMLStageProd": "SKU_TIER_AZUREML_STAGEPROD",
    "skuDatabricksDev": "SKU_DATABRICKS_DEV",
    "skuDatabricksStageProd": "SKU_DATABRICKS_STAGEPROD",
    "skuLogicAppsDev": "SKU_LOGICAPPS_DEV",
    "skuLogicAppsStageProd": "SKU_LOGICAPPS_STAGEPROD",
    "skuEventHubsDev": "SKU_EVENTHUBS_DEV",
    "skuEventHubsStageProd": "SKU_EVENTHUBS_STAGEPROD",
    "skuBotServiceDev": "SKU_BOTSERVICE_DEV",
    "skuBotServiceStageProd": "SKU_BOTSERVICE_STAGEPROD",
    # Seeding key vault (ADO is per-env, GitHub template is single)
    "dev_admin_bicep_input_keyvault_subscription": "AIFACTORY_SEEDING_KEYVAULT_SUBSCRIPTION_ID",
    "test_admin_bicep_input_keyvault_subscription": "AIFACTORY_SEEDING_KEYVAULT_SUBSCRIPTION_ID",
    "prod_admin_bicep_input_keyvault_subscription": "AIFACTORY_SEEDING_KEYVAULT_SUBSCRIPTION_ID",
    "dev_admin_bicep_kv_fw": "AIFACTORY_SEEDING_KEYVAULT_NAME",
    "test_admin_bicep_kv_fw": "AIFACTORY_SEEDING_KEYVAULT_NAME",
    "prod_admin_bicep_kv_fw": "AIFACTORY_SEEDING_KEYVAULT_NAME",
    "dev_admin_bicep_kv_fw_rg": "AIFACTORY_SEEDING_KEYVAULT_RG",
    "test_admin_bicep_kv_fw_rg": "AIFACTORY_SEEDING_KEYVAULT_RG",
    "prod_admin_bicep_kv_fw_rg": "AIFACTORY_SEEDING_KEYVAULT_RG",
}

# ADO-only keys that have no GitHub equivalent and should not fail the parity check.
# Variables whose example/default value intentionally differs between the
# ADO variables.yaml and the GitHub .env.template (tenant-specific examples).
DEFAULT_MISMATCH_ALLOWED = {
    "admin_aifactoryPrefixRG",
    "cleanFoundryCaphost",
    # AI Search maps to the shared ADMIN_AISEARCH_TIER (basic) while the
    # per-env SKU example in variables.yaml is 'standard'.
    "skuAISearchDev",
    "skuAISearchStageProd",
}

KNOWN_MISSING = {
    # iac switch (2026-11-17): the Factory API reads these from the JSON config and sets the TFSTATE_* GitHub
    # variables of infra-common-terraform.yml itself; Terraform is GitHub Actions only, so no .env twin.
    "iac", "tfstateResourceGroup", "tfstateStorageAccount", "tfstateContainer", "tfstateSubscriptionId",
    "azureDevOpsTenantId",  # ADO organization authentication tenant; GHA has no organization tenant.
    "enablePushOnACR",  # ADO-only access repair (ADO_ACCESS_FLAGS in domain/pipeline_contracts.py); no GHA step.
    "adminVMBuildAgentPool",  # ADO agent pool; GHA selects runners by selfHostedRunnerLabel.
    "adminVMBuildAgentName",  # ADO Agent.Name demand; no equivalent GHA agent-name demand.
    "dev_service_connection",
    "test_service_connection",
    "prod_service_connection",
    "dev_seeding_kv_service_connection",
    "test_seeding_kv_service_connection",
    "prod_seeding_kv_service_connection",
    # CI-only or ADO-only variables not mirrored in GH .env template
    # Set by successful persona preflight, never supplied by the operator.
    "persona_preflight_ready",
    "admin_ip_fw",
    "aifactory_branch_chosen",
    "tag_costceter_common",
    "tag_repository",
    "tag_repository_branch",
    "tags",
    "cmkKeyName",
    "useCommonACR",
    "admin_hybridBenefit",
    "enableAMPLS",
    "projectPrefix",
    "projectSuffix",
    "vnetNameBase",
    "vnetResourceGroupBase",
    "common_subnet_name",
    "commonLakeNamePrefixMax8chars",
    "lakeContainerName",
    "adminUsername",
    "centralDnsZoneByPolicyInHub",
    "privDnsSubscription_param",
    "privDnsResourceGroup_param",
    "databricksOID",
    "databricksPrivate",
    "AMLStudioUIPrivate",
    "inputCommonSPIDKey",
    "inputCommonSPSecretKey",
    "commonServicePrincipleOIDKey",
    "enablePublicGenAIAccess",
    "allowPublicAccessWhenBehindVnet",
    "enablePublicAccessWithPerimeter",
    "disableContributorAccessForUsers",
    "disableRBACAdminOnRGForUsers",
    "addBastionHost",
    "enableAdminVM",
    "diagnosticSettingLevel",
    "common_vnet_cidr",
    "common_subnet_cidr",
    "common_subnet_scoring_cidr",
    "common_pbi_subnet_name",
    "common_pbi_subnet_cidr",
    "common_bastion_subnet_name",
    "common_bastion_subnet_cidr",
    "project_service_principal_AppID_seeding_kv_name",
    "project_service_principal_OID_seeding_kv_name",
    "project_service_principal_Secret_seeding_kv_name",
    "admin_projectType",
    "tag_costcenter",
    "tagsProject",
    "acr_IP_whitelist",
    "acr_adminUserEnabled",
    "acr_dedicated",
    "acr_SKU",
    "serviceSettingDeployProjectVM",
    "enableDefenderforAISubLevel",
    "enableDefenderforAIResourceLevel",
    "cmkKeyVersion",
    "updateKeyvaultRbac",
    "enableAIServices",
    "enableAIFoundryHub",
    "addAIFoundryHub",
    "enableAIFoundry",
    "updateAIFoundry",
    "addAIFoundry",
    "enableAFoundryCaphost",
    "foundryDeploymentType",
    "enableAIFactoryCreatedDefaultProjectForAIFv2",
    "disableAgentNetworkInjection",
    "enableDatafactory",
    "enableDatafactoryCommon",
    "enableAzureMachineLearning",
    "addAzureMachineLearning",
    "enableAksForAzureML",
    "aksOutboundType",
    "aksPrivateDNSZone",
    "aksAzureFirewallPrivateIp",
    "enableDatabricks",
    "enableAISearch",
    "addAISearch",
    "enableAISearchSharedPrivateLink",
    "enableAzureOpenAI",
    "enableAzureAIVision",
    "enableAzureSpeech",
    "enableAIDocIntelligence",
    "enableBing",
    "enableBingCustomSearch",
    "bingCustomSearchSku",
    "enableContentSafety",
    "enableCosmosDB",
    "cosmosKind",
    "enablePostgreSQL",
    "postGresAdminEmails",
    "enableRedisCache",
    "enableSQLDatabase",
    "enableFunction",
    "functionRuntime",
    "functionVersion",
    "enableWebApp",
    "webAppRuntime",
    "webAppRuntimeVersion",
    "aseSku",
    "aseSkuCode",
    "aseSkuWorkers",
    "enableContainerApps",
    "enableAppInsightsDashboard",
    "enableLogicApps",
    "enableEventHubs",
    "enableBotService",
    "foundryApiManagementResourceId",
    "admin_aks_nodes_testProd_override",
    "admin_aml_cluster_maxNodes_dev_override",
    "admin_aml_cluster_maxNodes_testProd_override",
    "admin_aml_cluster_sku_testProd_override",
    "admin_aml_computeInstance_dev_sku_override",
    "admin_aml_computeInstance_testProd_sku_override",
    "deployModel_gpt_X",
    "modelGPTXName",
    "modelGPTXVersion",
    "modelGPTXSku",
    "modelGPTXCapacity",
    "deployModel_text_embedding_ada_002",
    "deployModel_text_embedding_3_large",
    "deployModel_text_embedding_3_small",
    "deployModel_gpt_4o_mini",
    "deployModel_gpt_4o",
    "vnetResourceGroup_param",
    "vnetNameFull_param",
    "commonResourceGroup_param",
    "datalakeName_param",
    "kvNameFromCOMMON_param",
    "useCommonACR_override",
    "network_env_dev",
    "network_env_stage",
    "network_env_prod",
    "subnetCommon",
    "subnetCommonScoring",
    "subnetCommonPowerbiGw",
    "subnetProjGenAI",
    "subnetProjAKS",
    "subnetProjAKS2",
    "subnetProjACA",
    "subnetProjACA2",
    "subnetProjDatabricksPublic",
    "subnetProjDatabricksPrivate",
    "byoASEv3",
    "byoAseFullResourceId",
    "byoAseAppServicePlanResourceId",
    "debug_disable_validation_tasks",
    "debug_disable_67_data_ml_platform",
    "debugEnableCleaning",
    "enableRetries",
    "retryMinutes",
    "retryMinutesExtended",
    "maxRetryAttempts",
}


def _load_overrides_from_env() -> tuple[dict[str, str], set[str]]:
    """Allow ad-hoc overrides without changing the test file.

    Env vars:
      ENV_PARITY_ALIASES: comma-separated pairs like "src=DEST,foo=BAR"
      ENV_PARITY_KNOWN_MISSING: comma-separated keys to ignore from ADO
    """

    alias_env = {}
    raw_aliases = os.environ.get("ENV_PARITY_ALIASES", "").strip()
    if raw_aliases:
        for part in raw_aliases.split(","):
            if "=" not in part:
                continue
            src, dst = part.split("=", 1)
            if src and dst:
                alias_env[src.strip()] = dst.strip()

    missing_env: set[str] = set()
    raw_missing = os.environ.get("ENV_PARITY_KNOWN_MISSING", "").strip()
    if raw_missing:
        for part in raw_missing.split(","):
            if part.strip():
                missing_env.add(part.strip())

    return alias_env, missing_env


def _parse_yaml_vars(path: Path) -> dict[str, str]:
    data: dict[str, str] = {}
    for line in path.read_text().splitlines():
        if not line.startswith("  "):
            continue
        if line.strip().startswith("#"):
            continue
        match = re.match(r"\s{2}([A-Za-z0-9_-]+):\s*(.*)", line)
        if not match:
            continue
        key, raw = match.groups()
        raw = raw.split("#", 1)[0].strip()
        data[key] = raw.strip('"')
    return data


def _parse_env_template(path: Path) -> dict[str, str]:
    data: dict[str, str] = {}
    for line in path.read_text().splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if "=" not in stripped:
            continue
        key, raw = stripped.split("=", 1)
        raw = raw.split("#", 1)[0].strip()
        data[key] = raw.strip('"')
    return data


def _is_placeholder(value: str) -> bool:
    lowered = value.lower()
    return (
        not value
        or "<" in value
        or "todo" in lowered
        or value in {"-"}
    )


def _env_key(key: str, aliases: dict[str, str], env_vars: dict[str, str]) -> str:
    if key in aliases:
        return aliases[key]
    # GitHub variable names allow only letters, digits and underscores, so a
    # hyphenated ADO key (scaling-mode) maps like an underscored one (SCALING_MODE).
    normalized = key.replace("_", "").replace("-", "").lower()
    matches = [candidate for candidate in env_vars
               if candidate.replace("_", "").lower() == normalized]
    if len(matches) > 1:
        raise AssertionError(f"Ambiguous environment alias for {key}: {matches}")
    return matches[0] if matches else key.replace("-", "_").upper()


class TestADOToGitHubEnvParity(unittest.TestCase):
    def test_persona_readiness_is_runtime_state_not_a_public_input(self) -> None:
        self.assertIn("persona_preflight_ready", KNOWN_MISSING)
        self.assertEqual("false", _parse_yaml_vars(YAML_PATH)["persona_preflight_ready"])
        self.assertNotIn("PERSONA_PREFLIGHT_READY", _parse_env_template(ENV_TEMPLATE_PATH))

    def test_yaml_parsers_keep_hyphenated_keys(self) -> None:
        # Local import keeps this module loadable on its own (aif-variable-parity skill).
        from base.config import parse_yaml_vars

        for parse in (_parse_yaml_vars, parse_yaml_vars):
            yaml_vars = parse(YAML_PATH)
            self.assertEqual("shared-subscriptions", yaml_vars.get("scaling-mode"), parse.__name__)
            for key in ("aifactory-dash-01", "org-department-name", "org-department-id"):
                self.assertIn(key, yaml_vars, parse.__name__)
        self.assertEqual(parse_yaml_vars(YAML_PATH), _parse_yaml_vars(YAML_PATH))

    def test_hyphenated_yaml_keys_map_to_underscore_env_names(self) -> None:
        self.assertEqual("SCALING_MODE", _env_key("scaling-mode", {}, {"SCALING_MODE": ""}))
        self.assertEqual("ORG_UNREVIEWED", _env_key("org-unreviewed", {}, {}))
        env_vars = _parse_env_template(ENV_TEMPLATE_PATH)
        hyphenated = [key for key in _parse_yaml_vars(YAML_PATH) if "-" in key]
        self.assertTrue(hyphenated)
        unresolved = [key for key in hyphenated if _env_key(key, ALIASES, env_vars) not in env_vars]
        self.assertFalse(unresolved, f"hyphenated variables.yaml keys without a .env.template variable: {unresolved}")

    def test_camel_case_aliases_require_unique_matches(self) -> None:
        self.assertEqual(
            "APIM_GATEWAY_SKU", _env_key("apimGatewaySku", {}, {"APIM_GATEWAY_SKU": ""}),
        )
        self.assertEqual("UNREVIEWED", _env_key("unreviewed", {}, {}))
        with self.assertRaisesRegex(AssertionError, "Ambiguous"):
            _env_key("enableFeature", {}, {"ENABLE_FEATURE": "", "ENABLEFEATURE": ""})

    def test_variables_yaml_has_env_equivalent(self) -> None:
        yaml_vars = _parse_yaml_vars(YAML_PATH)
        env_vars = _parse_env_template(ENV_TEMPLATE_PATH)

        alias_override, missing_override = _load_overrides_from_env()
        aliases = {**ALIASES, **alias_override}
        known_missing = KNOWN_MISSING | missing_override

        missing = []
        mismatched_defaults = []

        for key, yaml_val in yaml_vars.items():
            if key in known_missing:
                continue

            env_key = _env_key(key, aliases, env_vars)
            if env_key not in env_vars:
                missing.append(f"{key} -> {env_key}")
                continue

            env_val = env_vars[env_key]
            if _is_placeholder(yaml_val) or _is_placeholder(env_val):
                continue

            if key in DEFAULT_MISMATCH_ALLOWED:
                continue

            if yaml_val != env_val:
                mismatched_defaults.append((key, env_key, yaml_val, env_val))

        self.assertFalse(
            missing,
            msg=(
                "Variables in variables.yaml missing from .env.template: "
                + ", ".join(missing)
            ),
        )

        self.assertFalse(
            mismatched_defaults,
            msg=(
                "Default values differ between variables.yaml and .env.template: "
                + "; ".join(
                    f"{src}({dst})='{yval}'!='{eval}'"
                    for src, dst, yval, eval in mismatched_defaults
                )
            ),
        )


if __name__ == "__main__":
    unittest.main()
