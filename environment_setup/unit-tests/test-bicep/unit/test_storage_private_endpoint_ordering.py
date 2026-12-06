"""Compiled ARM ordering of one storage account's private endpoints; no Azure operations.

aif-157 Scenario 3 (worker run 2779, 2026-12-03): the project storage module created its blob, file, queue and table
private endpoints in parallel. Storage serializes private endpoint connections on an account, so three of them failed
with StorageAccountOperationInProgress ("An operation is currently performing on this storage account that requires
exclusive access") and the reviewed deployment failed after mutation started. The endpoints on one account now deploy
one after the other: blob, file, queue, table.
"""

import json
from pathlib import Path
import shutil
import subprocess


ROOT = Path(__file__).resolve().parents[4]
MODULE = ROOT / "environment_setup/aifactory/bicep/modules/storageAccount.bicep"
CHAIN = ["pendSaccBlob", "pendSaccFile", "pendSaccQ", "pendSaccTable"]


def compiled():
    compiler = shutil.which("bicep")
    assert compiler, "Installed Bicep CLI required for the offline compiled dependency check"
    result = subprocess.run([compiler, "build", str(MODULE), "--stdout", "--no-restore"],
                            capture_output=True, text=True, timeout=90, check=False)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_private_endpoints_on_one_storage_account_deploy_one_after_the_other():
    template = compiled()
    resources = template["resources"]
    resources = resources if isinstance(resources, dict) else {item.get("name"): item for item in resources}
    for name in CHAIN:
        assert name in resources, sorted(resources)
        assert resources[name]["type"] == "Microsoft.Network/privateEndpoints", resources[name]["type"]
    for earlier, later in zip(CHAIN, CHAIN[1:]):
        depends = resources[later].get("dependsOn", [])
        assert earlier in depends, f"{later} must wait for {earlier}: {depends}"
