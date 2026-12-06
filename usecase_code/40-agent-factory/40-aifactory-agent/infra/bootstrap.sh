set -eu
az login --identity --client-id "$AZURE_CLIENT_ID" --allow-no-subscriptions --output none
az storage blob download --account-name "$BUNDLE_ACCOUNT" \
  --container-name "$BUNDLE_CONTAINER" --name "$BUNDLE_BLOB" \
  --file /tmp/agent-bundle.tar.gz --auth-mode login --only-show-errors --output none
printf '%s  %s\n' "$BUNDLE_SHA256" /tmp/agent-bundle.tar.gz | sha256sum -c -
mkdir -p /tmp/agent-app
python3 -c 'import tarfile; tarfile.open("/tmp/agent-bundle.tar.gz", "r:gz").extractall("/tmp/agent-app", filter="data")'
cd /tmp/agent-app
export PYTHONPATH="/tmp/agent-app/wheels/pip-25.3-py3-none-any.whl"
python3 -m pip install --quiet --no-index --no-compile --find-links wheels \
  --target /tmp/agent-deps -r requirements.lock.txt
export PYTHONPATH="/tmp/agent-deps:/tmp/agent-app:/tmp/agent-app/workload_sources/usecase_code/40-agent-factory:/tmp/agent-app/workload_sources/usecase_code/50-ml-model-factory/accelerator/src:/tmp/agent-app/shared:/tmp/agent-app/repository/environment_setup/azurefactory-cli/src"
if [ "${AGENT_COMMAND:-serve}" = "ingest" ]; then
  python3 -c 'import os; from aifactory_agent.config import configure_refresh_identity; configure_refresh_identity("config.json", client_id=os.environ["AZURE_CLIENT_ID"], workload_principal_json=os.environ.get("AIFACTORY_WORKLOAD_PRINCIPAL"))'
  exec python3 -m aifactory_agent --config config.json ingest
fi
exec python3 -m aifactory_agent --config config.json serve --port 8080
