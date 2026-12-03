"""Shared-lake publication and create-only inference IO through the esml-v2 contracts."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

from .configuration import read_json, write_json
from .usecases import CHURN, DATA_FILE


def bootstrap_config(config: dict) -> dict:
    lake = config["shared_lake"]
    return {
        "schema": "esml.shared-lake-bootstrap/v2", "aifactory": config["aifactory"],
        "environment": config["environment"], "project": f"{config['project_number']:03d}",
        "prefix": lake["prefix"],
        "storage": {"account_url": lake["account_url"], "account_name": urlsplit(lake["account_url"]).netloc.split(".")[0],
                    "container": lake["container"], "datastore": lake["datastore"], "type": "azure_blob",
                    "input_area": "in"},
        "datasets": [{"scenario": CHURN, "dataset": CHURN, "file": DATA_FILE}],
    }


def stage(config: dict, location, version: str) -> dict:
    """Stage master, shared silver, project IN and gold locally; writes nothing to Azure."""
    from azure_esml.domain_layer.lake_seed import stage_kaggle_examples

    root = location.state / "lake-staging" / version
    result = stage_kaggle_examples(bootstrap_config(config), source_root=location.ml_root / "data" / "in",
                                   scenario_root=location.scenarios, root=root, version=version)
    return {"root": str(root), "plan": result["plan"], "publications": result["publications"],
            "samples": result["samples"]}


def credential(config: dict):
    """Azure CLI credential bound to the configured subscription, after verifying its tenant."""
    from azure.identity import AzureCliCredential
    from ml_model_factory.project import azure_cli

    account = azure_cli("account", "show", "--subscription", config["subscription_id"])
    if (str(account.get("id", "")).lower() != config["subscription_id"].lower()
            or str(account.get("tenantId", "")).lower() != config["tenant_id"].lower()):
        raise ValueError("The signed-in Azure CLI subscription does not belong to the configured tenant")
    return AzureCliCredential(subscription=config["subscription_id"], process_timeout=60)


def publish(config: dict, staged: dict, *, credential_factory=credential) -> dict:
    """Create-only publication of exactly the staged plan; existing identical blobs are reused."""
    from azure_esml.domain_layer.lake_publication import publish as publish_plan

    lake = config["shared_lake"]
    target = urlsplit(staged["plan"]["target"])
    if f"{target.scheme}://{target.netloc}" != lake["account_url"] or target.path.strip("/") != lake["container"]:
        raise ValueError("Staged publication targets a different storage account or container")
    return publish_plan(Path(staged["root"]), staged["plan"], credential=credential_factory(config))


def consume_existing(config: dict, entry: dict, *, container_client) -> dict:
    """Read the exact prepublished project release; never create locks, blobs or shared blueprints."""
    from azure.core.exceptions import ResourceNotFoundError
    from azure_esml.domain_layer.shared_lake import SharedLake

    layout = SharedLake(config["aifactory"], config["environment"], config["shared_lake"]["prefix"])
    project = f"{config['project_number']:03d}"
    root = layout.project(project, CHURN, entry["data_version"])
    if entry["lake"]["project_in"] != root + "/in":
        raise ValueError("Prepublished input must match the approved project/environment/dataset/version.")

    def read(path):
        try:
            return container_client.download_blob(path).readall()
        except ResourceNotFoundError:
            raise ValueError(f"Missing prepublished resource: {path}. Ask an approved ingestion operator to run "
                             "`plan --publish-shared`, review its exact paths, then `publish-shared` with that "
                             "approved plan and --apply. No shared writes or identity fallback were attempted.") from None

    marker_path = root + "/_SUCCESS.json"
    marker = read(marker_path)
    manifest = json.loads(marker)
    expected = {"schema": "ml-model-factory-publication/v1", "state": "committed", "kind": "shared-project",
                "project": project, "dataset": CHURN, "version": entry["data_version"],
                "environment": config["environment"], "aifactory": config["aifactory"]}
    if not isinstance(manifest, dict) or any(manifest.get(key) != value for key, value in expected.items()):
        raise ValueError(f"Prepublished project manifest differs from the approved release: {marker_path}")
    files = manifest.get("files")
    if not isinstance(files, dict) or not 1 <= len(files) <= 1000 or "in/" + DATA_FILE not in files:
        raise ValueError("Prepublished project manifest lacks its bounded training input inventory.")
    for name, digest in files.items():
        if (not isinstance(name, str) or any(not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", part)
                                            or ".." in part for part in name.split("/"))
                or not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest)):
            raise ValueError("Prepublished project inventory has an unsafe path or missing SHA-256.")
    for name, digest in files.items():
        if hashlib.sha256(read(root + "/" + name)).hexdigest() != digest:
            raise ValueError(f"Prepublished project content differs from its manifest: {root}/{name}")
    if read(marker_path) != marker:
        raise ValueError("Prepublished project manifest changed during verification; no state was accepted.")
    return {"state": "consumed-existing", "written": 0, "reused": len(files) + 1,
            "project_root": root, "manifest_sha256": hashlib.sha256(marker).hexdigest(),
            "shared_writes": False}


class LakeIO:
    """Create-only uploads and reads below one approved use-case root of the shared lake."""

    def __init__(self, config: dict, *, container_client=None, credential_factory=credential):
        self.config = config
        self.root_prefix = config["shared_lake"]["prefix"].rstrip("/") + "/"
        self._client = container_client
        self._credential_factory = credential_factory

    @property
    def client(self):
        if self._client is None:
            from azure.storage.blob import ContainerClient

            lake = self.config["shared_lake"]
            self._client = ContainerClient(lake["account_url"], lake["container"],
                                           credential=self._credential_factory(self.config))
        return self._client

    def prefix(self, uri: str, *, allowed_root: str) -> str:
        datastore = self.config["shared_lake"]["datastore"]
        expected = f"azureml://datastores/{datastore}/paths/"
        if not isinstance(uri, str) or not uri.startswith(expected):
            raise ValueError("Inference paths must use the configured shared-lake datastore")
        prefix = uri[len(expected):].strip("/")
        if not (prefix + "/").startswith(allowed_root.rstrip("/") + "/"):
            raise ValueError("Inference path is outside the approved use-case lake root")
        return prefix

    def upload_folder(self, folder: Path, prefix: str) -> dict:
        from ml_model_factory.data import sha256

        if list(self.client.list_blobs(name_starts_with=prefix.rstrip("/") + "/")):
            raise ValueError(f"Lake path is not empty; reconcile it instead of overwriting: {prefix}")
        files = {}
        for path in sorted(item for item in Path(folder).rglob("*") if item.is_file()):
            relative = path.relative_to(folder).as_posix()
            with path.open("rb") as stream:
                self.client.upload_blob(f"{prefix.rstrip('/')}/{relative}", stream, overwrite=False)
            files[relative] = sha256(path)
        return files

    def read_parquet(self, prefix: str, name: str = "predictions.parquet"):
        import io

        import pandas as pd

        blobs = sorted(blob.name for blob in self.client.list_blobs(name_starts_with=prefix.rstrip("/") + "/")
                       if blob.name.endswith("/" + name))
        if len(blobs) != 1:
            raise ValueError(f"Expected exactly one {name} below {prefix}; found {len(blobs)}")
        return pd.read_parquet(io.BytesIO(self.client.download_blob(blobs[0]).readall())), blobs[0]

    def download_one(self, prefix: str, destination: Path, *, suffix: str) -> Path:
        """Read-only download of the single file with `suffix` below an approved lake prefix."""
        if not (prefix.rstrip("/") + "/").startswith(self.root_prefix):
            raise ValueError("Downloads are limited to the configured shared-lake namespace")
        blobs = sorted(blob.name for blob in self.client.list_blobs(name_starts_with=prefix.rstrip("/") + "/")
                       if blob.name.lower().endswith(suffix))
        if len(blobs) != 1:
            raise ValueError(f"Expected exactly one {suffix} file below {prefix}; found {len(blobs)}")
        target = Path(destination) / Path(blobs[0]).name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(self.client.download_blob(blobs[0]).readall())
        return target


def record(location, name: str, value: dict) -> Path:
    return write_json(location.state / "receipts" / name, value)


def load_record(location, name: str) -> dict | None:
    path = location.state / "receipts" / name
    return read_json(path) if path.is_file() else None
