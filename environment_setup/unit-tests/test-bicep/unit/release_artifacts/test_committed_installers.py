"""Offline checks that read the installers committed on main.

A compacted branch leaves the installers out, so .compact-repo.yml drops this folder with them.
tiers.py lists no file from here: files without a tier run in every selection, and a dropped file
would leave a dead entry behind.
"""

import hashlib
import json
import unittest

from unit.test_app_update_feed import FEED, SETUP
from unit.test_install_config_wizard_downloads import FOLDERS, WIZARD


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


class CommittedWizardArchiveTests(unittest.TestCase):
    def test_committed_archives_are_the_manifest_builds(self):
        manifest = json.loads((WIZARD / "release-manifest.json").read_text(encoding="utf-8"))
        artifacts = {artifact["archive"]: artifact for artifact in manifest["artifacts"]}
        for archive, folder in FOLDERS.items():
            path = WIZARD / folder / archive
            self.assertEqual(artifacts[archive]["bytes"], path.stat().st_size, archive)
            self.assertEqual(artifacts[archive]["sha256"], sha256(path), archive)


class PublishedAppUpdateFeedTests(unittest.TestCase):
    def test_all_four_windows_apps_have_a_published_installer(self):
        committed = json.loads((SETUP / "app-updates.json").read_text(encoding="utf-8"))
        expected = {
            "esaif-configwizard": "msi",
            "esaif-configwizard-project": "inno",
            "esaif-tutorialapp": "msi",
            "aifactory-config": "zip",
        }
        for app_id, installer_type in expected.items():
            with self.subTest(app_id=app_id):
                release = committed["apps"][app_id]["platforms"].get("windows-x64")
                self.assertIsNotNone(release, f"{app_id} has no published Windows installer")
                self.assertEqual(installer_type, release["installerType"])
                self.assertTrue(release["files"])
                for artifact in release["files"]:
                    self.assertTrue((SETUP / artifact["path"]).is_file(), artifact["path"])

    def test_committed_feed_describes_real_complete_releases(self):
        committed = json.loads((SETUP / "app-updates.json").read_text(encoding="utf-8"))
        self.assertEqual(FEED.build_feed(SETUP), committed)


if __name__ == "__main__":
    unittest.main()
