"""Load the canonical producer from a bundle or an explicitly configured operator source root."""
from functools import lru_cache
from importlib import import_module
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path


PRODUCER_PATHS = (
    Path("environment_setup") / "aifactory" / "bicep" / "copy_to_local_settings"
    / "automation" / "coreteam" / "finops" / "ai_gateway_finops.py",
    Path("aifactory") / "automation" / "coreteam" / "finops" / "ai_gateway_finops.py",
)


class UsageProducerError(RuntimeError):
    pass


def producer_source(repository_root: Path) -> Path:
    root = Path(repository_root).resolve()
    for relative in PRODUCER_PATHS:
        candidate = root / relative
        if candidate.is_symlink() or not candidate.resolve().is_relative_to(root):
            raise UsageProducerError("The canonical usage producer must stay inside its approved source root.")
        if candidate.is_file():
            if candidate.stat().st_size > 2_000_000:
                raise UsageProducerError("The canonical usage producer exceeds the source size bound.")
            return candidate
    raise UsageProducerError("The canonical usage producer is missing from the configured operator source root.")


@lru_cache(maxsize=8)
def _source_module(path: str, modified_ns: int, size: int):
    try:
        spec = spec_from_file_location("_aifactory_operator_finops", path)
        module = module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    except Exception:
        raise UsageProducerError("The canonical usage producer could not be loaded from the operator source root.") from None


def load_usage_producer(settings):
    name = "aifactory_agent._finops_usage"
    try:
        return import_module(name)
    except ModuleNotFoundError as error:
        if error.name != name:
            raise UsageProducerError("The packaged canonical usage producer has an unavailable dependency.") from None
    # Managed runtime bundles must contain executable dependencies; retrieval corpus is never code fallback.
    if settings.azure.credential != "cli":
        raise UsageProducerError("The packaged canonical usage producer is missing.")
    source = producer_source(settings.knowledge.repository_root)
    stat = source.stat()
    return _source_module(str(source), stat.st_mtime_ns, stat.st_size)
