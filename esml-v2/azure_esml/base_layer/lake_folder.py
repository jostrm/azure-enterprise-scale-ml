"""Blob adapter of ILakeFolder: create-only uploads and reads below the lake's reviewed prefix."""

import hashlib
import io
from pathlib import Path

from .contracts import ILakeFolder


class BlobLakeFolder(ILakeFolder):
    def __init__(self, account_url: str, container: str, *, root_prefix: str, credential=None, container_client=None):
        if not root_prefix or not root_prefix.strip("/"):
            raise ValueError("A lake root prefix is required; the whole container is never the scope")
        self.root_prefix = root_prefix.strip("/") + "/"
        if container_client is None:
            if credential is None:
                raise ValueError("Provide an explicit credential or injected container client")
            from azure.storage.blob import ContainerClient

            container_client = ContainerClient(account_url, container, credential=credential)
        self.client = container_client

    def _scoped(self, prefix: str) -> str:
        prefix = prefix.strip("/") + "/"
        if not prefix.startswith(self.root_prefix) or ".." in prefix.split("/"):
            raise ValueError(f"Lake path is outside the reviewed prefix {self.root_prefix}: {prefix}")
        return prefix

    def upload_folder(self, folder: Path, prefix: str) -> dict:
        prefix = self._scoped(prefix)
        if any(True for _ in self.client.list_blobs(name_starts_with=prefix)):
            raise ValueError(f"Lake path is not empty; reconcile it instead of overwriting: {prefix}")
        files = {}
        for path in sorted(item for item in Path(folder).rglob("*") if item.is_file()):
            relative = path.relative_to(folder).as_posix()
            content = path.read_bytes()
            self.client.upload_blob(prefix + relative, content, overwrite=False)
            files[relative] = hashlib.sha256(content).hexdigest()
        if not files:
            raise ValueError("Nothing to upload: the folder holds no files")
        return files

    def download_one(self, prefix: str, destination: Path, *, suffix: str) -> Path:
        prefix = self._scoped(prefix)
        blobs = sorted(blob.name for blob in self.client.list_blobs(name_starts_with=prefix)
                       if blob.name.lower().endswith(suffix.lower()))
        if len(blobs) != 1:
            raise ValueError(f"Expected exactly one {suffix} file below {prefix}; found {len(blobs)}")
        target = Path(destination) / Path(blobs[0]).name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(self.client.download_blob(blobs[0]).readall())
        return target

    def read_parquet(self, prefix: str, name: str = "predictions.parquet"):
        import pandas as pd

        prefix = self._scoped(prefix)
        blobs = sorted(blob.name for blob in self.client.list_blobs(name_starts_with=prefix)
                       if blob.name.endswith("/" + name))
        if len(blobs) != 1:
            raise ValueError(f"Expected exactly one {name} below {prefix}; found {len(blobs)}")
        return pd.read_parquet(io.BytesIO(self.client.download_blob(blobs[0]).readall())), blobs[0]
