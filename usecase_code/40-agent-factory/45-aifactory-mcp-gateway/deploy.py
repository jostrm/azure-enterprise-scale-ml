"""Late project-pipeline step for the opt-in AI Factory MCP and AI Gateway SKU (project001 Dev).

Reads the pipeline variables by their exact names from the environment, validates them offline, and
then plans (GET only) or applies (owned writes only). Disabled flags and Stage/Prod runs exit cleanly
without contacting Azure. An invalid or incomplete configuration is never ignored silently: the pipeline
apply warns and skips (``apply --apply``: a GitHub Actions / Azure DevOps warning, exit 0, no Azure contact),
so the project run still reaches its goal; validate and plan fail on it (exit 1).

``apim-parameters --output FILE`` serves the AI gateway pipeline (addAIFactoryMCP2APIM): it reads the
MCP and the APIM (GET only) and writes the apim-mcp-server.bicep parameters file that the pipeline
deploys. A skipped run writes no file.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agent_factory.azure import AzureSession  # noqa: E402
from agent_factory.mcp_gateway import (  # noqa: E402
    PROJECT_NUMBER, IntegrationRequest, McpGatewayIntegration, decide, decide_apim,
)
from agent_factory.pipeline_warning import SKIPPED_INCOMPLETE, skipped_incomplete, warn_skipped  # noqa: E402

INPUTS = (
    "enableAIFactoryMCP", "enableAIGatewaySKU", "addAIFactoryMCP2AIGatewaySKU",
    "enableContainerApps", "enableAIFoundry", "deleteAllServicesForProject", "deleteAllForProject",
    "dev_test_prod_sub_id", "tenantId", "dev_test_prod", "project_number_000", "admin_location",
    "admin_aifactoryPrefixRG", "projectPrefix", "admin_locationSuffix", "admin_aifactorySuffixRG",
    "projectSuffix", "projectResourceGroup", "aifactoryMcpImage", "aifactoryMcpApiImage",
    "aifactoryMcpEntraAppId", "aifactoryMcpContainerAppsEnvironment", "aiGatewaySkuResourceId",
    "aiGatewaySkuOutboundSubnetId", "aifactoryMcpClassicApimResourceIds", "aifactoryMcpContainerAppResourceId",
    "addAIFactoryMCP2APIM", "apimGatewaySubscriptionId", "apimGatewayResourceGroup", "apimGatewayServiceName",
    "aifactoryMcpEntraAppIdFromSeedingKeyvault",
)
# What the AI gateway pipeline binds for apim-parameters: the APIM, the MCP app and how to find project001 Dev.
APIM_INPUTS = (
    "enableAIFactoryMCP", "addAIFactoryMCP2APIM", "dev_test_prod_sub_id", "tenantId", "dev_test_prod",
    "admin_location", "admin_aifactoryPrefixRG", "projectPrefix", "admin_locationSuffix", "admin_aifactorySuffixRG",
    "projectSuffix", "aifactoryMcpEntraAppId", "aifactoryMcpContainerAppResourceId", "apimGatewaySubscriptionId",
    "apimGatewayResourceGroup", "apimGatewayServiceName",
)


def run(args, environ=os.environ, session_factory=AzureSession, *, skip_incomplete=False) -> dict:
    if args.command == "apim-parameters":
        return apim_parameters(args, {name: environ.get(name) for name in APIM_INPUTS}, session_factory)
    try:
        request = IntegrationRequest.from_values({
            **{name: environ.get(name) for name in INPUTS},
            "aifactoryMcpDeploymentMode": getattr(args, "mode", None) or "full",
            "aifactoryMcpRegistryResourceIds": ",".join(getattr(args, "registry_resource_id", None) or []),
        })
        decision = decide(request)
    except ValueError as error:
        if not skip_incomplete:
            raise
        return skipped_incomplete(str(error))
    if args.command == "apply" and not args.apply:
        raise ValueError("apply requires --apply.")
    if not decision.act:
        return {"mode": "skipped", "reason": decision.reason, "mutations": False}
    if args.command == "validate":
        return {"mode": "validated", "reason": decision.reason, "mutations": False}
    session = session_factory(request.subscription_id, request.tenant_id)
    return McpGatewayIntegration(session).run(request, apply=args.command == "apply")


def apim_parameters(args, values, session_factory) -> dict:
    # The MCP is hosted only in project001, whichever project the shared variables name.
    request = IntegrationRequest.from_values({**values, "project_number_000": PROJECT_NUMBER})
    decision = decide_apim(request)
    if not decision.act:
        return {"mode": "skipped", "reason": decision.reason, "mutations": False}
    session = session_factory(request.subscription_id, request.tenant_id)
    result = McpGatewayIntegration(session).apim_parameters(request)
    if args.output:
        Path(args.output).write_text(json.dumps(result["parameters"], indent=2), encoding="utf-8")
    return result


def main(argv=None, environ=os.environ, session_factory=AzureSession) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["validate", "plan", "apply", "apim-parameters"])
    parser.add_argument("--apply", action="store_true", help="Required with apply; plan and validate never write.")
    parser.add_argument("--output", help="apim-parameters: file that receives the apim-mcp-server.bicep parameters.")
    parser.add_argument("--mode", choices=["full", "bootstrap", "update"],
                        help="Update requires approved existing identity/RBAC/attachments; full/bootstrap remain privileged.")
    parser.add_argument("--registry-resource-id", action="append",
                        help="Exact approved ACR ID; repeat for each image registry. Required for owned MCP updates.")
    args = parser.parse_args(argv)
    try:
        result = run(args, environ, session_factory,
                     skip_incomplete=(args.command == "apply" and args.apply
                                      and args.mode != "update"))
    except ValueError as error:
        print(f"MCP & AI Gateway configuration error: {error}", file=sys.stderr)
        return 1
    if result["mode"] == SKIPPED_INCOMPLETE:
        warn_skipped("AI Factory MCP & AI Gateway", result)
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
