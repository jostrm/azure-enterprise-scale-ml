"""The native teaching generator recognizes only exact independently owned drivers."""
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

HERE = Path(__file__).resolve().parents[1]
MLROOT = HERE.parent / "50-ml-model-factory"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(MLROOT / "accelerator/src"))
import catalog
import generate
from ml_model_factory import examples
from ml_model_factory.templates import instantiate
from ml_model_factory.usecases import find


class TeachingCoexistenceTests(unittest.TestCase):
    def test_instantiated_quickstart_is_not_teaching_drift_but_unowned_notebook_is(self):
        scratch = HERE / ".test-artifacts" / uuid4().hex
        scratch.mkdir(parents=True)
        try:
            source = scratch / "source"
            for relative in ("pyproject.toml", "accelerator/src/ml_model_factory/__init__.py",
                             "user-config/model/scenarios/churn.json"):
                path = source / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(MLROOT / relative, path)
            leaf = find("batch", "classification", "azureml-pipeline")
            home = source / leaf.folder
            home.mkdir(parents=True)
            shutil.copyfile(MLROOT / leaf.folder / "readme.md", home / "readme.md")
            entry = next(e for e in catalog.build(HERE.parent)["entries"]
                         if e["path"] == "50-ml-model-factory/" + leaf.folder.as_posix())
            (home / "quickstart.ipynb").write_text(generate.notebook(entry), encoding="utf-8")
            with patch.object(examples, "catalog", return_value=[leaf]), \
                 patch.dict(os.environ, {"TEMP": str(scratch), "TMP": str(scratch), "TMPDIR": str(scratch)}), \
                 patch.object(tempfile, "tempdir", str(scratch)):
                examples.render_all(source, write=True)
                consumer = scratch / "consumer"
                instantiate(source, consumer)
                result = examples.render_all(consumer)
                self.assertEqual([], result["stale"])
                self.assertEqual([], result["unexpected_notebooks"])
                driver = consumer / leaf.folder / "quickstart.ipynb"
                value = json.loads(driver.read_text(encoding="utf-8"))
                value["metadata"]["local_workflow"]["entry"] = "different-leaf"
                driver.write_text(json.dumps(value), encoding="utf-8")
                result = examples.render_all(consumer)
                self.assertEqual([driver.relative_to(consumer).as_posix()], result["unexpected_notebooks"])
        finally:
            shutil.rmtree(scratch)


if __name__ == "__main__":
    unittest.main()
