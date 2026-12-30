"""Offline checks using real 137 recovery records. Never call release mutations."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from gallery_hd.catalog import ROOT
from gallery_hd.local_publish import read_candidate
from gallery_hd.queue import LocalQueue
from gallery_hd.release import repairable
from gallery_hd.storage import GalleryError, file_digest, read_json


class LocalPublishTest(unittest.TestCase):
    def test_missing_selection_stops_before_login(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db = root / "queue.sqlite3"
            result = subprocess.run([sys.executable, "-m", "gallery_hd", "--work", str(root),
                                     "queue", "publish-local", "--database", str(db)],
                                    capture_output=True, encoding="utf-8", timeout=20,
                                    env={**os.environ, "PYTHONIOENCODING": "utf-8"})
            self.assertEqual(result.returncode, 1)
            self.assertIn("请使用 --job", result.stderr)
            self.assertNotIn("登录凭据", result.stderr)
            self.assertEqual(LocalQueue(db).list(), [])

    def test_recovery_boundaries(self):
        records = list((ROOT / "work").glob("137-*/recovery-967396065/receipts.json"))
        if not records:
            self.skipTest("requires archived real 137 starter and uploaded receipts")
        path = records[0]
        receipts = read_json(path)
        name = "023-thumbnail.webp"
        local = path.parent / name
        index = read_json(path.parent.parent / "137/prepared/index.json")
        expected = index["albums"][0]["photos"][22]["variants"]["thumbnail"]
        self.assertEqual(file_digest(local), (expected["bytes"], expected["sha256"]))
        self.assertEqual(receipts[name]["id"], 967396065)
        self.assertEqual(receipts[name]["state"], "starter")
        self.assertEqual(receipts[name]["size"], 8406)
        self.assertFalse(any(repairable(a, False) for a in receipts.values()))
        self.assertEqual([n for n, a in receipts.items() if repairable(a, True)], [name])

    def test_resume_verified_candidate(self):
        records = list((ROOT / "work").glob("137-*/candidate137.json"))
        if not records:
            self.skipTest("requires real verified 137 publication")
        path = records[0]
        local = read_json(path.parent / "137/prepared/index.json")
        candidate = read_candidate(path, local, "album-137-hd-v1")
        self.assertEqual(len(candidate["albums"][0]["photos"]), 194)
        with self.assertRaises(GalleryError):
            read_candidate(path, local, "album-022-hd-v2")
