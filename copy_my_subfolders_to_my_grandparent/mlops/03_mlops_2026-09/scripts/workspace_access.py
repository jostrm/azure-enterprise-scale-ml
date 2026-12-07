"""MLOps Setup: let the workflow identity write to the storage account of one Azure ML workspace.

    python mlops/scripts/workspace_access.py --config mlops/config/esml-rollout.prod.json

MLOps Stage imports the approved model into the test and prod workspaces from the runner (esml mlops-import), as the
workflow's own identity. The project pipeline gives that identity control-plane roles, not blob data access, so the
upload is refused. This step assigns Storage Blob Data Contributor on that one storage account to the identity the
workflow is signed in as. It runs in the pipeline (MLOps Setup), needs no operator and no Microsoft Graph, and can be
repeated: the assignment has a fixed name, and one that already exists is fine.

The identity must be allowed to assign roles in the project resource group (the ESAF deployment identity is: Role
Based Access Control Administrator). Uses the az CLI the workflow is already signed in with.
"""

import argparse
import base64
import json
from pathlib import Path
import re
import subprocess
import sys
import uuid

BLOB_DATA_CONTRIBUTOR = "ba92f5b4-2d11-453d-a403-e96b0029c9fe"  # built-in role: Storage Blob Data Contributor
GUID = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}", re.IGNORECASE)
STORAGE_ID = re.compile(
    r"/subscriptions/(?P<subscription>[^/]+)/resourceGroups/[^/]+/providers/Microsoft\.Storage/storageAccounts/(?P<name>[a-z0-9]{3,24})",
    re.IGNORECASE)


def run_az(arguments):
    """One az call: (exit code, stdout, stderr). The az CLI is a script on Windows, hence the shell there."""
    done = subprocess.run(["az", *arguments, "--only-show-errors", "--output", "json"], capture_output=True,
                          text=True, check=False, shell=sys.platform == "win32")
    return done.returncode, done.stdout, done.stderr


def principal_of(access_token: str) -> str:
    """The object id (oid) of the signed-in identity, from its own access token: no directory read is needed."""
    try:
        body = access_token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
        principal = claims["oid"]
    except (IndexError, KeyError, TypeError, ValueError) as error:
        raise ValueError("the access token names no identity (oid)") from error
    if not isinstance(principal, str) or not GUID.fullmatch(principal):
        raise ValueError("the access token names no identity (oid)")
    return principal


def workspace_id(config: dict) -> str:
    runtime = config.get("runtime") or {}
    try:
        return (f"/subscriptions/{runtime['subscription_id']}/resourceGroups/{runtime['resource_group']}"
                f"/providers/Microsoft.MachineLearningServices/workspaces/{runtime['workspace_name']}")
    except KeyError as error:
        raise ValueError(f"the rollout configuration has no runtime.{error.args[0]}") from error


def answer(az, arguments, what: str) -> dict:
    code, out, err = az(arguments)
    if code:
        raise RuntimeError(f"could not {what}: {(err or out).strip()}")
    return json.loads(out)


def ensure(config: dict, az=run_az) -> dict:
    """Assign the role once; returns what was done. Raises when the workspace or the assignment cannot be settled."""
    workspace = workspace_id(config)
    subscription = config["runtime"]["subscription_id"]
    token = answer(az, ["account", "get-access-token", "--resource", "https://management.azure.com/"],
                   "read the workflow identity")
    principal = principal_of(token["accessToken"])
    storage = (answer(az, ["rest", "--method", "get", "--url",
                           f"https://management.azure.com{workspace}?api-version=2024-10-01"],
                      "read the workspace").get("properties") or {}).get("storageAccount")
    found = STORAGE_ID.fullmatch(storage) if isinstance(storage, str) else None
    if not found or found["subscription"].lower() != subscription.lower():
        raise ValueError("the workspace names no storage account in its own subscription")
    name = str(uuid.uuid5(uuid.NAMESPACE_URL, f"{storage.lower()}|{principal.lower()}|{BLOB_DATA_CONTRIBUTOR}"))
    code, out, err = az(["role", "assignment", "create", "--name", name, "--scope", storage,
                         "--role", BLOB_DATA_CONTRIBUTOR, "--assignee-object-id", principal,
                         "--assignee-principal-type", "ServicePrincipal"])
    if code and "RoleAssignmentExists" not in err + out:
        raise RuntimeError(f"could not assign Storage Blob Data Contributor on {found['name']}: {(err or out).strip()}")
    return {"storage_account": found["name"], "principal": principal, "role": "Storage Blob Data Contributor",
            "assignment": "already there" if code else "created"}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", required=True, help="the environment's rollout configuration (esml-rollout.<env>.json)")
    arguments = parser.parse_args()
    print(json.dumps(ensure(json.loads(Path(arguments.config).read_text(encoding="utf-8"))), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
