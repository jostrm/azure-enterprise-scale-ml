from dataclasses import replace
import unittest
from unittest.mock import patch

from agent_factory import rag_indexing, rag_materialization as materialization
from agent_factory.data import json_bytes, sha256
from tests.test_rag_materialization import FACTORY, FakeSession, source_fixture, target
from tests.test_rag_indexing import FakeSession as SearchSession, PRINCIPAL


def common_selected(**staging):
    source, raw = source_fixture(True)
    selected = replace(source.target, use_common_datalake_storage=True,
                       storage_name=source.storage_name, storage_resource_group="common-rg",
                       storage_container=source.container)
    config = replace(source.config, use_common_datalake_storage=True,
                     storage_name=selected.storage_name, storage_resource_group="common-rg",
                     storage_container=source.container)
    return replace(source, target=selected, config=config, **staging), raw


class StagingPermissionTests(unittest.TestCase):
    def test_common_selection_never_silently_stages_on_source_lake(self):
        source, _ = common_selected()
        with self.assertRaisesRegex(ValueError, "staging_storage_account_resource_id"):
            materialization.destination(source)

    def test_legacy_target_cannot_silently_stage_on_common_source(self):
        source, _ = source_fixture(True)
        group = source.config.resource_group
        name = source.storage_name + "2001"
        source_id = source.storage_id.replace(source.config.common_resource_group, group)
        source_id = source_id.rsplit("/", 1)[0] + "/" + name
        selected = replace(source.target, storage_name=name, common_resource_group=group)
        source = replace(source, config=replace(source.config, common_resource_group=group),
                         target=selected, storage_account_resource_id=source_id)
        with self.assertRaisesRegex(ValueError, "staging_storage_account_resource_id"):
            materialization.destination(source)

    def test_common_account_in_project_group_is_not_a_staging_destination(self):
        source, _ = source_fixture(True)
        group = source.config.resource_group
        source_id = source.storage_id.replace(source.config.common_resource_group, group)
        with self.assertRaisesRegex(ValueError, "Common"):
            replace(source, config=replace(source.config, common_resource_group=group),
                    target=replace(source.target, common_resource_group=group),
                    storage_account_resource_id=source_id,
                    staging_storage_account_resource_id=source_id, staging_container="agent-factory")

    def test_existing_project_bindings_retain_their_fingerprint(self):
        source, _ = source_fixture()
        legacy = {key: value for key, value in source.as_dict().items()
                  if key not in {"staging_storage_account_resource_id", "staging_container"}}
        self.assertEqual(source.binding_fingerprint, sha256(json_bytes(legacy)))

    def staged(self):
        return common_selected(staging_storage_account_resource_id=target().storage_id,
                               staging_container="agent-factory")

    def test_adf_and_search_use_same_explicit_project_destination(self):
        source, raw = self.staged()
        dest = materialization.destination(source)
        self.assertEqual(dest["storage_id"], target().storage_id)
        self.assertEqual(dest["container"], "agent-factory")
        self.assertNotEqual(dest["storage_id"], source.storage_id)
        bodies = materialization.definitions(source, FACTORY)
        sink = bodies["datasets"][bodies["artifact_names"]["destination"]]["properties"]["typeProperties"]["location"]
        self.assertEqual(sink["container"], dest["container"])
        self.assertEqual(sink["folderPath"] + "/" + sink["fileName"], dest["blob_path"])
        search = rag_indexing.definitions(source)["data_source"]
        self.assertEqual(search["credentials"]["connectionString"], f"ResourceId={dest['storage_id']};")
        self.assertEqual(search["container"], {"name": dest["container"], "query": dest["query"]})
        with patch("agent_factory.rag_sources.read_blob", return_value=raw) as read:
            result = materialization.verify_destination(FakeSession(source, raw), source.target, source)
        self.assertEqual(read.call_args.args[1].storage_name, dest["storage_name"])
        self.assertEqual(result["storage"]["account_name"], dest["storage_name"])

    def test_staging_changes_all_artifact_names(self):
        source, _ = self.staged()
        other = replace(source, staging_container="another-staging")
        self.assertNotEqual(materialization.definitions(source, FACTORY)["pipeline_name"],
                            materialization.definitions(other, FACTORY)["pipeline_name"])
        self.assertNotEqual(rag_indexing.artifact_names(source), rag_indexing.artifact_names(other))

    def test_common_or_foreign_staging_rejected(self):
        source, _ = common_selected()
        for storage_id in (source.storage_id, target().storage_id.replace("project-rg", "foreign-rg"),
                           target().storage_id.replace("2001", "1001")):
            with self.subTest(storage_id=storage_id), self.assertRaises(ValueError):
                materialization.destination(replace(source, staging_storage_account_resource_id=storage_id,
                                                    staging_container="agent-factory"))

    def test_search_preflight_checks_staging_not_common_and_reports_distinct_identity(self):
        source, _ = self.staged()
        session = SearchSession(source)
        session.ready()
        with patch.object(rag_indexing, "require_private_endpoint"):
            result = rag_indexing.configure_indexing(session, source.target, source)
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["search_identity_principal_id"], PRINCIPAL)
        self.assertEqual(result["storage"]["account_name"], target().storage_name)
        self.assertIn("Search system-assigned", " ".join(result["required_storage_permissions"]))
        self.assertFalse(any(call[1] == source.storage_id for call in session.calls))

    def test_missing_staging_endpoint_cannot_reuse_common_source_endpoint(self):
        source, raw = self.staged()
        session = FakeSession(source, raw)
        container_id = target().storage_id + "/blobServices/default/containers/agent-factory"
        session.arm_resources[container_id] = {"properties": {"publicAccess": "None"}}
        del session.arm_resources[session.project_link_id]
        result = materialization.configure_materialization(session, source.target, source, FACTORY,
                                                          apply=True, grant_read=True)
        self.assertEqual(result["status"], "needs-setup")
        self.assertTrue(any("destination" in item for item in result["prerequisites"]))
        self.assertEqual(result["destination"]["storage_id"], target().storage_id)


if __name__ == "__main__":
    unittest.main()
