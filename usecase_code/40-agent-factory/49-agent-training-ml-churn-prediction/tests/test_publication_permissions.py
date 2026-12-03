from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from tests.support import consumer
from ml_agent import lake
from ml_agent.configuration import paths
from ml_agent.plan import build_plan, published_versions
from ml_agent.runtime import MLRuntime
from ml_agent.usecases import CHURN, DATA_FILE


class PublicationPermissionTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.config = consumer(Path(self.directory.name), instantiate=False)
        self.plan = build_plan(self.config, now=datetime(2026, 12, 3, tzinfo=timezone.utc))
        self.entry = self.plan["usecases"][CHURN]
        self.client = Mock()
        self.publisher = Mock(return_value={"written": 1})
        self.runtime = MLRuntime(self.config, plan=self.plan, apply=True, publisher=self.publisher,
                                 lake_io=Mock(client=self.client))
        self.local = {"scenario": {"status": "created"}, "notebook": {"notebook": None},
                      "data": {"rows": 7043}}

    def manifest(self):
        root = self.entry["lake"]["project_in"].removesuffix("/in")
        raw = b"approved synthetic csv"
        binding = {"project": "001", "environment": "dev", "dataset": CHURN,
                   "version": self.entry["data_version"], "aifactory": self.config["aifactory"]}
        marker = {"schema": "ml-model-factory-publication/v1", "state": "committed",
                  "kind": "shared-project", **binding,
                  "files": {"in/" + DATA_FILE: hashlib.sha256(raw).hexdigest()}}
        blobs = {root + "/_SUCCESS.json": json.dumps(marker).encode(), root + "/in/" + DATA_FILE: raw}
        self.client.download_blob.side_effect = lambda name: Mock(readall=lambda: blobs[name])
        return root, blobs

    def test_default_create_consumes_without_shared_publication_or_staging(self):
        with patch.object(self.runtime, "_prepare", return_value=(self.local, None)) as prepare, \
                patch.object(lake, "consume_existing", return_value={"written": 0, "reused": 2}) as consume:
            result = self.runtime.create_usecase(CHURN)
        self.publisher.assert_not_called()
        self.assertEqual(prepare.call_args.kwargs, {"stage_shared": False})
        consume.assert_called_once_with(self.config, self.entry, container_client=self.client)
        self.assertEqual(result["publication"]["written"], 0)
        self.assertIn(self.entry["data_version"], published_versions(paths(self.config).state))

    def test_missing_source_does_not_record_success_or_fallback_to_publish(self):
        with patch.object(self.runtime, "_prepare", return_value=(self.local, None)), \
                patch.object(lake, "consume_existing", side_effect=ValueError("Ask admin to publish-shared")):
            with self.assertRaisesRegex(ValueError, "publish-shared"):
                self.runtime.create_usecase(CHURN)
        self.publisher.assert_not_called()
        self.assertEqual(published_versions(paths(self.config).state), [])

    def test_consumer_verifies_exact_project_manifest_and_hashes_readonly(self):
        root, _ = self.manifest()
        result = lake.consume_existing(self.config, self.entry, container_client=self.client)
        self.assertEqual(result["written"], 0)
        self.assertEqual(result["reused"], 2)
        self.assertTrue(all(call.args[0].startswith(root + "/")
                            for call in self.client.download_blob.call_args_list))
        self.assertEqual(set(call[0] for call in self.client.mock_calls), {"download_blob"})

    def test_consumer_accepts_authoritative_publisher_manifest(self):
        from azure_esml.domain_layer.lake_publication import publication_plan
        from ml_model_factory.lake_flow import finish

        staging = Path(self.directory.name) / "publication"
        root = self.entry["lake"]["project_in"].removesuffix("/in")
        release = staging / root
        payload = release / "in" / DATA_FILE
        payload.parent.mkdir(parents=True)
        payload.write_bytes(b"customerID,Churn\nsynthetic-1,No\n")
        finish(release, {
            "kind": "shared-project", "project": "001", "environment": "dev", "dataset": CHURN,
            "version": self.entry["data_version"], "aifactory": self.config["aifactory"],
        })
        plan = publication_plan(staging, [root], account_url=self.config["shared_lake"]["account_url"],
                                container=self.config["shared_lake"]["container"])
        blobs = {item["blob"]: (staging / item["blob"]).read_bytes()
                 for item in plan["publications"][0]["files"]}
        self.client.download_blob.side_effect = lambda name: Mock(readall=lambda: blobs[name])
        receipt = lake.consume_existing(self.config, self.entry, container_client=self.client)
        self.assertEqual(receipt["reused"], plan["files"])
        self.assertFalse(receipt["shared_writes"])
        self.assertEqual(set(call[0] for call in self.client.mock_calls), {"download_blob"})

    def test_consumer_rejects_hash_scope_and_missing_blobs(self):
        root, blobs = self.manifest()
        blobs[root + "/in/" + DATA_FILE] = b"corrupt"
        with self.assertRaisesRegex(ValueError, "differs"):
            lake.consume_existing(self.config, self.entry, container_client=self.client)
        self.entry["lake"]["project_in"] = self.entry["lake"]["project_in"].replace("project001", "project002")
        with self.assertRaisesRegex(ValueError, "project"):
            lake.consume_existing(self.config, self.entry, container_client=self.client)

    def test_missing_manifest_is_actionable_without_any_cloud_writes(self):
        from azure.core.exceptions import ResourceNotFoundError
        self.client.download_blob.side_effect = ResourceNotFoundError("missing")
        with self.assertRaisesRegex(ValueError, "_SUCCESS.json.*publish-shared"):
            lake.consume_existing(self.config, self.entry, container_client=self.client)
        self.assertEqual(set(call[0] for call in self.client.mock_calls), {"download_blob"})

    def test_manifest_cannot_redirect_reads_outside_the_project_release(self):
        root, blobs = self.manifest()
        marker = json.loads(blobs[root + "/_SUCCESS.json"])
        marker["files"]["../../master/private.csv"] = "0" * 64
        blobs[root + "/_SUCCESS.json"] = json.dumps(marker).encode()
        with self.assertRaisesRegex(ValueError, "unsafe path"):
            lake.consume_existing(self.config, self.entry, container_client=self.client)
        self.assertEqual([call.args[0] for call in self.client.download_blob.call_args_list],
                         [root + "/_SUCCESS.json"])

    def test_separate_admin_publication_requires_opt_in_and_is_forbidden_hosted(self):
        with self.assertRaises(PermissionError):
            self.runtime.publish_shared(CHURN)
        with self.assertRaises(PermissionError):
            self.runtime.publish_shared(CHURN, publish_shared=True)
        self.runtime.plan = build_plan(self.config, publish_shared=True)
        roots = self.runtime.plan["usecases"][CHURN]["shared_publication_roots"]
        staged = {"plan": {"publications": [{"key": key} for key in roots]}}
        with patch.object(self.runtime, "_prepare", return_value=(self.local, staged)):
            self.runtime.publish_shared(CHURN, publish_shared=True)
        self.publisher.assert_called_once()
        self.runtime.hosted = True
        with self.assertRaises(PermissionError):
            self.runtime.publish_shared(CHURN, publish_shared=True)

    def test_normal_and_hosted_plans_cannot_authorize_shared_publication(self):
        self.assertNotIn("publish-shared", self.entry["operations"])
        self.assertNotIn("shared_publication_roots", self.entry)
        with self.assertRaises(ValueError):
            build_plan(self.config, hosted=True, publish_shared=True)


if __name__ == "__main__":
    unittest.main()
