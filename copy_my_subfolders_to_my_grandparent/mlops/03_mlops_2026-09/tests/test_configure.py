"""MLOps: one command fills an environment's rollout configuration from the AI Factory's own names (no hand copy)."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

TEMPLATE = Path(__file__).parents[1]


def load(name: str):
    spec = importlib.util.spec_from_file_location(name, TEMPLATE / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


configure, install = load("configure"), load("install")

SUB_DEV, SUB_TEST = "11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222"
TENANT = "33333333-3333-3333-3333-333333333333"
VARIABLES = {"admin_aifactoryPrefixRG": "aif20-", "admin_aifactorySuffixRG": "-001", "admin_locationSuffix": "sdc",
             "projectPrefix": "esml-", "projectSuffix": "-rg", "tenantId": TENANT,
             "dev_sub_id": SUB_DEV, "test_sub_id": SUB_TEST, "prod_sub_id": SUB_TEST}
COMMON, GROUP = "aif20-esml-common-sdc-test-001", "aif20-esml-project001-sdc-test-001-rg"
STORAGE_ID = (f"/subscriptions/{SUB_TEST}/resourceGroups/{GROUP}/providers/Microsoft.Storage/storageAccounts/"
              "saprj001sdcabcde1001test")


def consumer(root: Path) -> Path:
    install.install(root, scenario="air-passengers")
    variables = root / "azurefactory/factories/aif-220/scalesets/001/projects/project001/variables.json"
    variables.parent.mkdir(parents=True)
    variables.write_text(json.dumps({"dev": VARIABLES, "stage_prod": VARIABLES}), encoding="utf-8")
    return root


class Az:
    """Answers `az ... -o json` like one environment of a factory: project group and common group."""

    def __init__(self, workspaces=("aml-001-sdc-test-abcde-001",), lakes=("mrvelabcdeesml001test",),
                 computes=(("p001-m01sdc-test", "AmlCompute", "Standard_DS3_v2"), ("gpu-test", "AmlCompute", "Standard_NC6s_v3"),
                           ("ci-someone", "ComputeInstance", "Standard_DS3_v2"))):
        self.workspaces, self.lakes, self.computes, self.calls = workspaces, lakes, computes, []

    def __call__(self, arguments):
        self.calls.append(arguments)
        text = " ".join(arguments)
        if "/computes?" in text:
            return {"value": [{"name": name, "properties": {"computeType": kind, "properties": {"vmSize": size}}}
                              for name, kind, size in self.computes]}
        if "Microsoft.MachineLearningServices/workspaces/" in text:
            return {"properties": {"storageAccount": STORAGE_ID}}
        if "Microsoft.MachineLearningServices/workspaces" in text:
            return [{"name": name, "kind": "Default"} for name in self.workspaces] + [{"name": "hub", "kind": "Hub"}]
        if arguments[:3] == ["storage", "account", "list"]:
            return ([{"name": name, "isHnsEnabled": True} for name in self.lakes]
                    + [{"name": "plainstorage", "isHnsEnabled": False}])
        raise AssertionError(f"unexpected az call: {text}")


class ConfigureTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = consumer(Path(self.folder.name) / "repo")

    def read(self, name: str) -> dict:
        return json.loads((self.root / "mlops" / "config" / name).read_text(encoding="utf-8"))

    def test_an_environment_is_filled_from_the_factory_names_and_what_is_deployed_there(self):
        az = Az()
        result = configure.configure(self.root, environment="test", data_date="2026-12-04", run=az)
        rollout, lake = self.read("esml-rollout.test.json"), self.read("shared-lake.test.json")
        self.assertNotIn("REPLACE_", json.dumps([rollout, lake]))
        self.assertEqual((rollout["aifactory"], rollout["data_date_utc"]), ("aif20", "2026-12-04"))
        self.assertEqual(rollout["runtime"] | {"job_identity": None, "command_timeout_seconds": None, "environment": None}, {
            "tenant_id": TENANT, "subscription_id": SUB_TEST, "resource_group": GROUP, "common_resource_group": COMMON,
            "workspace_name": "aml-001-sdc-test-abcde-001", "environment_name": "test", "compute": "p001-m01sdc-test",
            "job_identity": None, "command_timeout_seconds": None, "environment": None})
        self.assertEqual(rollout["storage_targets"]["common"]["account_name"], "mrvelabcdeesml001test")
        self.assertEqual(rollout["storage_targets"]["project"]["account_name"], "saprj001sdcabcde1001test")
        self.assertEqual(rollout["scenarios"]["air-passengers"]["compute"], "p001-m01sdc-test")
        self.assertEqual(lake["storage"]["account_url"], "https://mrvelabcdeesml001test.blob.core.windows.net")
        self.assertEqual(result["workspace"], "aml-001-sdc-test-abcde-001")
        self.assertEqual(sorted(result["filled"]), ["mlops/config/esml-rollout.test.json", "mlops/config/shared-lake.test.json"])
        self.assertTrue(az.calls and all(SUB_TEST in " ".join(call) for call in az.calls), az.calls)
        self.assertIn("REPLACE_", (self.root / "mlops/config/esml-rollout.dev.json").read_text(encoding="utf-8"),
                      "only the named environment is filled")

    def test_dev_reads_the_dev_section_and_subscription(self):
        az = Az(workspaces=("aml-001-sdc-dev-abcde-001",))
        configure.configure(self.root, environment="dev", data_date="2026-12-04", run=az)
        runtime = self.read("esml-rollout.dev.json")["runtime"]
        self.assertEqual((runtime["subscription_id"], runtime["resource_group"], runtime["common_resource_group"]),
                         (SUB_DEV, "aif20-esml-project001-sdc-dev-001-rg", "aif20-esml-common-sdc-dev-001"))

    def test_a_filled_configuration_is_left_alone(self):
        configure.configure(self.root, environment="test", data_date="2026-12-04", run=Az())
        before = (self.root / "mlops/config/esml-rollout.test.json").read_bytes()
        az = Az(workspaces=("another-workspace",))
        result = configure.configure(self.root, environment="test", data_date="2027-01-01", run=az)
        self.assertEqual((result["filled"], az.calls), ([], []))
        self.assertEqual((self.root / "mlops/config/esml-rollout.test.json").read_bytes(), before)

    def test_configure_refuses_to_guess(self):
        cases = ((Az(workspaces=()), "one Azure ML workspace"), (Az(workspaces=("a", "b")), "one Azure ML workspace"),
                 (Az(lakes=()), "one lake"), (Az(lakes=("a", "b")), "one lake"),
                 (Az(computes=(("gpu", "AmlCompute", "Standard_NC6s_v3"),)), "CPU compute cluster"))
        for az, message in cases:
            with self.assertRaisesRegex(ValueError, message):
                configure.configure(self.root, environment="test", data_date="2026-12-04", run=az)
            self.assertIn("REPLACE_", (self.root / "mlops/config/esml-rollout.test.json").read_text(encoding="utf-8"),
                          "nothing is written when a name cannot be found")
        other = self.root / "azurefactory/factories/aif-221/scalesets/001/projects/project001/variables.json"
        other.parent.mkdir(parents=True)
        other.write_text("{}", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "variables.json"):
            configure.configure(self.root, environment="test", data_date="2026-12-04", run=Az())

    def test_the_installer_ships_the_command(self):
        self.assertEqual(install.PROVIDED["scripts/configure.py"], "mlops/scripts/configure.py")
        self.assertTrue((self.root / "mlops/scripts/configure.py").is_file())


if __name__ == "__main__":
    unittest.main()
