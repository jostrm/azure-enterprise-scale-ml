"""Loopback-only adapters over existing applications; no deployment or privilege changes."""
import argparse
from pathlib import Path
import sys


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--adapter", required=True, choices=["factory-agent"])
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--port", type=int, required=True)
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error("port must be 1024..65535")
    sys.path.insert(0, str(args.workspace))
    from aifactory_agent.config import load_settings, resolve_application_insights
    from aifactory_agent.services import AgentServices
    from aifactory_agent.web import create_app
    from aifactory_agent.telemetry import configure, flush
    import uvicorn

    settings = load_settings(args.config)
    if settings.usage_tracking.enabled and settings.azure.credential == "cli":
        settings = resolve_application_insights(settings)
    services = AgentServices(settings)
    sys.path.insert(0, str(settings.knowledge.repository_root / "environment_setup" / "azurefactory-cli" / "src"))
    configure(settings)
    try:
        uvicorn.run(create_app(settings, services=services), host="127.0.0.1",
                    port=args.port, proxy_headers=False, ws_max_size=1 << 20)
    finally:
        if settings.azure.application_insights_connection_string:
            flush(required=settings.usage_tracking.enabled)


if __name__ == "__main__":
    main()
