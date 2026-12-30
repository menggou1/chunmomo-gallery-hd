"""Draft import regression and opt-in, read-only GitHub integration."""
import inspect
import os
import tempfile
from pathlib import Path
import unittest

from gallery_hd.automation import SOURCE_TAG, batch_sources, import_source, run_queue
from gallery_hd.github import GitHub
from gallery_hd.storage import Budget, GIB


class DraftImportTest(unittest.TestCase):
    def test_draft_import_resolves_path_before_restore(self):
        # A branch-local import in restore binds Path throughout run_queue,
        # so draft-import cannot build its download path even on a fresh call.
        for function in (run_queue, import_source):
            self.assertNotIn("Path", function.__code__.co_varnames)
            self.assertIs(inspect.getclosurevars(function).globals.get("Path"), Path)

    @unittest.skipUnless(os.environ.get("GALLERY_DRAFT_SCAN_LIVE") == "1", "requires authenticated read-only scan")
    def test_live_paged_scan_and_asset_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            github = GitHub(Budget(root, GIB, 900))
            report = batch_sources(github, root, False)
            self.assertEqual(sum(report["counts"].values()), report["scanned"])
            self.assertGreater(report["scanned"], 0)
            self.assertFalse(list(root.iterdir()))
            albums = set()
            for row in report["drafts"]:
                if row["status"] != "eligible":
                    continue
                self.assertNotIn(row["album"], albums)
                albums.add(row["album"])
                self.assertEqual(SOURCE_TAG.fullmatch(row["tag"]).groups()[:2],
                                 (row["album"], row["sha256"]))
                self.assertEqual(github.verify_stage(row)["id"], row["assetId"])
            print("Scanned:", report["scanned"], report["counts"])
