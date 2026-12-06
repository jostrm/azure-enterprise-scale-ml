"""Customer-independent contracts for workspace operations and folder discovery."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
import re
from uuid import UUID


@dataclass(frozen=True)
class WorkspaceTarget:
    tenant_id: str
    subscription_id: str
    resource_group: str
    workspace_name: str

    def __post_init__(self):
        for field in ("tenant_id", "subscription_id"):
            value = getattr(self, field)
            if not isinstance(value, str) or not re.fullmatch(
                r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}", value
            ):
                raise ValueError(f"{field} must be a hyphenated UUID")
            object.__setattr__(self, field, str(UUID(value)))
        for field in ("resource_group", "workspace_name"):
            value = getattr(self, field)
            if (
                not isinstance(value, str)
                or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.()-]{0,127}", value)
                or value.endswith(".")
            ):
                raise ValueError(f"{field} must be a nonempty, safe resource identifier")


class MLBackend(ABC):
    @abstractmethod
    def submit(self, document: dict, base_path: Path) -> dict:
        """Submit an explicit job document; resolve local paths against base_path."""

    @abstractmethod
    def get_job(self, name: str) -> dict:
        """Read a job's small, serializable metadata record."""

    @abstractmethod
    def list_jobs(self, limit: int = 100) -> list[dict]:
        """Read at most limit recent jobs, without an experiment server filter."""

    @abstractmethod
    def download_job(self, name: str, destination: Path, output_name: str) -> None:
        """Download one named output into a new destination; never overwrite one."""

    @abstractmethod
    def ensure_datastore(self, definition: dict) -> dict:
        """Create a missing credentialless store or verify an identical existing one."""

    @abstractmethod
    def get_datastore(self, name: str) -> dict:
        """Read datastore binding metadata without provisioning or changing it."""

    @abstractmethod
    def register_data(self, definition: dict) -> dict:
        """Register an explicit immutable data version, or reuse matching metadata."""

    @abstractmethod
    def get_data(self, name: str, version: str) -> dict:
        """Read an explicit data version, never a label."""

    @abstractmethod
    def get_model(self, name: str, version: str) -> dict:
        """Read an explicit model version, never a label."""

    @abstractmethod
    def register_model(self, definition: dict) -> dict:
        """Register a model; omit version to let Azure assign a candidate version."""

    @abstractmethod
    def register_component(self, definition: dict, base_path: Path) -> dict:
        """Register a new pinned component version; never replace an existing version."""

    @abstractmethod
    def publish(
        self, component: dict, endpoint: dict, deployment: dict, base_path: Path, *,
        reuse_component: bool = False,
    ) -> dict:
        """Publish without changing endpoint defaults.

        Existing component versions fail unless reuse_component explicitly selects
        the registered version instead of the supplied component implementation.
        """

    @abstractmethod
    def invoke(self, endpoint_name: str, deployment_name: str, inputs: dict, outputs: dict) -> dict:
        """Invoke a named deployment with typed path bindings or scalar inputs.

        Local input paths are relative to the current working directory. Typed
        literals use {"type": "integer", "default": 1}, for example.
        """


class IModelRegistry(ABC):
    """The registry operations of the model lifecycle (leader tag, promotion); a port apart from MLBackend,
    so jobs-only backends and their fakes stay unchanged (interface segregation)."""

    @abstractmethod
    def list_versions(self, name: str) -> list[dict]:
        """Every registered version of the model as {name, version, id, type, tags}; empty when there is none."""

    @abstractmethod
    def set_tags(self, name: str, version: str, tags: dict) -> dict:
        """Replace the tags of one existing version (the artifact itself is immutable) and return the version."""

    @abstractmethod
    def download(self, name: str, version: str, destination: Path) -> None:
        """Download the version's artifact below a new destination folder."""


class ILakeFolder(ABC):
    """Create-only folder uploads and single-file reads in the selected lake container (scoring input and output)."""

    @abstractmethod
    def upload_folder(self, folder: Path, prefix: str) -> dict:
        """Upload every file below folder to an empty lake prefix; returns {relative path: sha256}."""

    @abstractmethod
    def read_parquet(self, prefix: str, name: str = "predictions.parquet"):
        """The single parquet file with this name below prefix, as (DataFrame, blob name)."""

    @abstractmethod
    def download_one(self, prefix: str, destination: Path, *, suffix: str) -> Path:
        """Download the single file with this suffix below prefix into destination; returns the local file."""


class IFolderCatalog(ABC):
    @abstractmethod
    def list_folders(self, prefix: str) -> tuple[str, ...]:
        """Return sorted direct child folder names, not files or recursive paths."""
