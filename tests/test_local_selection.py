"""Menu 06 regression using only approved archive inputs and isolated databases."""
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from unittest.mock import patch

from gallery_hd.catalog import ROOT
from gallery_hd.queue import LocalQueue, local_candidates, local_process, recoverable_upload, restore_local_upload, source_digest
from gallery_hd.storage import Budget, GIB, GalleryError

SAMPLE = ROOT / "work/video-106-acceptance"
OUTER = SAMPLE / "source.7z"
INNER = SAMPLE / "extracted-correct/106/106.7z.001"
HISTORY = ROOT / "work/issue1-real-retry-regression-final-2/queue.sqlite3"


@unittest.skipUnless(INNER.is_file() and OUTER.is_file(), "requires approved 106 outer and split archives")
class LocalSelectionTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=ROOT / "work")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.queue = LocalQueue(self.root / "queue.sqlite3")
        self.budget = Budget(self.root, 8 * GIB, 120)
        self.outer = self.root / "106.7z"
        os.link(OUTER, self.outer)
        self.normal = self.queue.enqueue(self.outer, self.budget)["job"]
        self.split = self.queue.enqueue(INNER, self.budget)["job"]

    def test_scope_and_cli(self):
        self.assertEqual(local_candidates(self.queue), [self.split])
        before = self.queue.list()
        for args in ([], ["--job", self.normal["id"]], ["--local-jobs", self.split["id"], self.normal["id"]]):
            result = subprocess.run([sys.executable, "-m", "gallery_hd", "--work", str(self.root),
                                     "queue", "local", "--database", str(self.queue.path), *args],
                                    capture_output=True, timeout=20)
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertNotIn("检查密码文件".encode(), result.stderr)
            self.assertEqual(self.queue.list(), before)

    def test_size_boundary_and_states(self):
        with patch("gallery_hd.queue.ASSET_LIMIT", self.normal["size"]):
            queue = LocalQueue(self.root / "boundary.sqlite3")
            large = queue.enqueue(self.outer, self.budget)["job"]
            queue.enqueue(INNER, self.budget)
            self.assertEqual(large["lane"], "oversize")
            self.assertEqual(len(local_candidates(queue)), 2)
            for state in ("paused", "queued", "prepared", "pending_index", "completed_private", "done"):
                queue.patch_fields(large["id"], {"status": state})
                self.assertEqual([j["id"] for j in local_candidates(queue)], [self.split["id"]])
        for state in ("processing", "prepared"):
            self.queue.patch_fields(self.normal["id"], {"status": state})
            job = self.queue.list()[0]
            self.assertTrue(recoverable_upload(job))
            restore_local_upload(self.queue, job, self.budget)
            restore_local_upload(self.queue, job, self.budget)
            self.assertEqual(self.queue.list()[0], self.normal)
            self.assertEqual(local_candidates(self.queue), [self.split])

    @unittest.skipUnless(HISTORY.is_file(), "requires archived Issue 1 acceptance receipts")
    def test_cloud_receipt_blocks_legacy_processing(self):
        with closing(sqlite3.connect(HISTORY.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            job = next(j for (body,) in db.execute("SELECT body FROM jobs")
                       if (j := json.loads(body)).get("cloud") and j["status"] == "paused")
        self.queue.put(job)
        self.queue.patch_fields(job["id"], {"status": "processing"})
        before = self.queue.list()
        self.assertFalse(recoverable_upload(before[-1]))
        restore_local_upload(self.queue, self.queue.list()[-1], self.budget)
        self.assertEqual(self.queue.list(), before)
        self.assertEqual(local_candidates(self.queue), [self.split])

    def test_interruption_wrong_password_and_repeat(self):
        key = self.split["id"]
        wrong = self.root / "wrong.txt"
        wrong.write_text(self.split["sha256"], encoding="ascii")
        with patch("gallery_hd.archives.py7zr.SevenZipFile", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                local_process(self.queue, self.budget, self.root, wrong, selected=[key])
        self.assertIn("中断", self.queue.list()[1]["failure"])
        for attempt in (2, 3):
            with self.assertRaisesRegex(GalleryError, "密码"):
                local_process(LocalQueue(self.queue.path), self.budget, self.root, wrong, selected=[key, key])
            normal, failed = self.queue.list()
            self.assertEqual(normal, self.normal)
            self.assertEqual((failed["status"], failed["attempts"]), ("failed", attempt))
        self.assertEqual(source_digest(INNER, self.budget), (self.split["size"], self.split["sha256"]))

    @unittest.skipUnless(shutil.which("powershell"), "requires Windows PowerShell")
    def test_menu_cancellation(self):
        command = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$tokens = $errors = $null
$ast = [System.Management.Automation.Language.Parser]::ParseFile($env:SCRIPT_PATH, [ref]$tokens, [ref]$errors)
if ($errors) { throw $errors[0] }
foreach ($node in $ast.EndBlock.Statements) {
    if ($node -is [System.Management.Automation.Language.FunctionDefinitionAst] -or $node.Extent.Text.StartsWith('$TaskStates =')) {
        . ([ScriptBlock]::Create($node.Extent.Text))
    }
}
$VenvPython = $env:PYTHON_PATH
Invoke-LocalSelection @('--database', $env:TEST_DB)
"""
        for answer in ("0\n", "1\n0\n", "1,2\n"):
            result = subprocess.run(["powershell", "-NoProfile", "-Command", command], input=answer,
                                    env={**os.environ, "SCRIPT_PATH": str(ROOT / "manage.ps1"),
                                         "PYTHON_PATH": sys.executable, "TEST_DB": str(self.queue.path),
                                         "PYTHONIOENCODING": "utf-8"}, encoding="utf-8", capture_output=True, timeout=20)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(str(INNER), result.stdout)
            self.assertNotIn(str(self.outer), result.stdout)
            self.assertNotIn("密码文件", result.stdout)
        self.assertEqual(self.queue.list(), [self.normal, self.split])
