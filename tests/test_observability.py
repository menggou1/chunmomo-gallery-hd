"""Exercise runtime failure boundaries without synthetic gallery media."""
import _thread
import contextlib
import io
import json
import os
import queue as messages
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.request import build_opener

from gallery_hd.catalog import ROOT
from gallery_hd.github import GitHub
from gallery_hd.progress import Progress
from gallery_hd.processor import password_value
from gallery_hd.queue import LocalQueue, local_process
from gallery_hd.storage import Budget, GIB, GalleryError, file_digest, process_lock
from gallery_hd.supervisor import supervise

UTF8 = {**os.environ, "PYTHONIOENCODING": "utf-8"}


class ObservabilityTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.db = self.root / "queue.sqlite3"
        self.lock = self.db.with_suffix(".worker")

    def cli(self, *args, seconds=30):
        return subprocess.run([sys.executable, "-m", "gallery_hd", "--work", str(self.root),
                               "--max-seconds", str(seconds),
                               "queue", "local", "--database", str(self.db), *args],
                              capture_output=True, encoding="utf-8", env=UTF8, timeout=15)

    def test_empty_queue_does_not_wait_for_worker_and_stdout_is_json(self):
        LocalQueue(self.db)
        with process_lock(self.lock):
            result = self.cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {"results": []})
        self.assertIn("没有可本地处理的任务", result.stderr)
        self.assertNotIn("获取进程锁", result.stderr)

    def test_missing_unreadable_and_bad_encoding_password(self):
        missing = self.root / "missing.txt"
        invalid = self.root / "invalid.txt"
        invalid.write_bytes(b"\x81")
        for path in (missing, self.root, invalid):
            with self.subTest(path=path.name):
                expected = "密码文件格式无效" if path == invalid else "密码文件不可读取"
                with self.assertRaisesRegex(GalleryError, expected):
                    password_value(path)
        password = self.root / "unreadable.txt"
        password.touch()
        original_open = Path.open

        def deny_password(path, *args, **kwargs):
            if path == password:
                raise PermissionError
            return original_open(path, *args, **kwargs)

        with patch.object(Path, "open", deny_password), self.assertRaisesRegex(GalleryError, "密码文件不可读取"):
            password_value(password)

    def test_lock_wait_has_upper_bound(self):
        budget = Budget(self.root, GIB, 3, reserve=0, progress=Progress())
        with contextlib.redirect_stderr(io.StringIO()) as log:
            with process_lock(self.lock), self.assertRaisesRegex(GalleryError, "仍被占用"):
                with process_lock(self.lock, budget, wait=.3):
                    self.fail("acquired a held lock")
        self.assertIn("获取进程锁", log.getvalue())
        self.assertIn("进程锁被占用", log.getvalue())
        self.assertIn(f"最近登记 PID {os.getpid()}", log.getvalue())
        self.assertTrue(self.lock.exists())
        with process_lock(self.lock):
            pass

    def test_cli_time_budget_bounds_sqlite_contention(self):
        LocalQueue(self.db)
        with contextlib.closing(sqlite3.connect(self.db)) as db:
            db.execute("BEGIN EXCLUSIVE")
            start = time.monotonic()
            result = self.cli(seconds=2)
            self.assertLess(time.monotonic() - start, 6)
            self.assertIn(result.returncode, (1, 124), result.stderr)
            self.assertIn("读取本地队列", result.stderr)
            self.assertFalse(result.stdout)
            db.rollback()
        self.assertEqual(json.loads(self.cli().stdout), {"results": []})

    def test_network_read_timeout_over_real_loopback_connection(self):
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            listener.settimeout(4)
            request_received = threading.Event()
            release = threading.Event()

            def serve():
                with listener.accept()[0] as connection:
                    connection.settimeout(2)
                    if connection.recv(4096):
                        request_received.set()
                    release.wait(4)

            server = threading.Thread(target=serve, daemon=True)
            server.start()
            with patch("gallery_hd.github.gh_token", return_value=""), patch("gallery_hd.github.build_opener"):
                github = GitHub(Budget(self.root, GIB, .4, reserve=0))
            port = listener.getsockname()[1]
            opener = build_opener()
            github.opener.open.side_effect = lambda request, timeout: opener.open(f"http://127.0.0.1:{port}", timeout=timeout)
            try:
                with self.assertRaisesRegex(GalleryError, "请求超时"):
                    github.request("git/ref/heads/main")
                self.assertTrue(request_received.is_set())
            finally:
                release.set()
                server.join(timeout=4)

    def test_disk_and_write_budgets(self):
        budget = Budget(self.root, 4, 5, reserve=0)
        budget.consume(3)
        with self.assertRaisesRegex(GalleryError, "写入预算"):
            budget.consume(2)
        self.assertEqual(budget.remaining, 1)
        disk_usage = shutil.disk_usage(self.root)._replace(free=0)
        with patch("gallery_hd.storage.shutil.disk_usage", return_value=disk_usage):
            with self.assertRaisesRegex(GalleryError, "磁盘空间不足"):
                budget.consume(1)
        self.assertEqual(budget.remaining, 1)

    def test_hard_deadline_stops_hung_worker_and_tool_and_recovers_locks(self):
        self.hung_process(interrupt=False)

    def test_interrupt_stops_worker_and_tool_and_recovers_locks(self):
        self.hung_process(interrupt=True)

    def hung_process(self, *, interrupt):
        tool_lock = self.root / "tool.lock"
        ready = self.root / "tool-ready"
        tool = ("from pathlib import Path; import sys,time; from gallery_hd.storage import process_lock\n"
                "with process_lock(Path(sys.argv[1])):\n"
                "    Path(sys.argv[2]).touch(); time.sleep(60)\n")
        worker = ("from pathlib import Path; import os,signal,subprocess,sys,time\n"
                  "from gallery_hd.storage import process_lock\n"
                  "if os.name == 'nt':\n"
                  "    if not sys.stdin.readline(): raise SystemExit(1)\n"
                  "    signal.signal(signal.SIGBREAK, signal.SIG_IGN)\n"
                  "else:\n"
                  "    signal.signal(signal.SIGINT, signal.SIG_IGN)\n"
                  "with process_lock(Path(sys.argv[1])):\n"
                  "    subprocess.Popen([sys.executable,'-c',sys.argv[2],*sys.argv[3:]])\n"
                  "    time.sleep(60)\n")
        timer = None
        if interrupt:
            def press_interrupt():
                until = time.monotonic() + 6
                while not ready.exists() and time.monotonic() < until:
                    time.sleep(.02)
                _thread.interrupt_main()
            timer = threading.Thread(target=press_interrupt, daemon=True)
            timer.start()
        start = time.monotonic()
        with contextlib.redirect_stderr(io.StringIO()) as log:
            code = supervise([sys.executable, "-c", worker, str(self.lock), tool, str(tool_lock), str(ready)],
                             10 if interrupt else 3)
        if timer:
            timer.join(timeout=6)
        self.assertEqual(code, 130 if interrupt else 124, log.getvalue())
        self.assertLess(time.monotonic() - start, 9)
        self.assertTrue(ready.exists(), "the stalled tool must have actually started")
        self.assertTrue(self.lock.exists(), "the lock file must survive process termination")
        budget = Budget(self.root, GIB, 3, reserve=0, progress=Progress())
        with contextlib.redirect_stderr(io.StringIO()) as recovery:
            with process_lock(self.lock, budget), process_lock(tool_lock):
                pass
        self.assertIn("已获得进程锁并接管遗留记录", recovery.getvalue())

    @unittest.skipUnless(os.name == "nt" and shutil.which("powershell"), "requires Windows PowerShell")
    def test_powershell_shows_progress_before_json_result(self):
        # Use the real management function with an isolated queue and no remote calls.
        LocalQueue(self.db)
        command = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$tokens = $null
$errors = $null
$ast = [System.Management.Automation.Language.Parser]::ParseFile($env:GALLERY_PS_SCRIPT, [ref]$tokens, [ref]$errors)
$fn = $ast.Find({ param($node) $node -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -eq 'Invoke-Gallery' }, $true)
. ([ScriptBlock]::Create($fn.Extent.Text))
$VenvPython = $env:GALLERY_TEST_PYTHON
Invoke-Gallery @('--work', $env:GALLERY_TEST_WORK, 'queue', 'local', '--database', $env:GALLERY_TEST_DB)
"""
        env = {**UTF8, "GALLERY_PS_SCRIPT": str(ROOT / "manage.ps1"), "GALLERY_TEST_PYTHON": sys.executable,
               "GALLERY_TEST_WORK": str(self.root), "GALLERY_TEST_DB": str(self.db)}
        lines = messages.Queue()
        with contextlib.closing(sqlite3.connect(self.db)) as db, subprocess.Popen(
                ["powershell", "-NoProfile", "-Command", command], cwd=ROOT, env=env,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                encoding="utf-8", errors="replace") as shell:
            db.execute("BEGIN EXCLUSIVE")
            def collect():
                for line in shell.stdout:
                    lines.put(line)
            threading.Thread(target=collect, daemon=True).start()
            try:
                observed = []
                while not any("读取本地队列" in line for line in observed):
                    observed.append(lines.get(timeout=10))
                self.assertIsNone(shell.poll(), "".join(observed))
                db.rollback()
                while not any("本地处理并核验 0 个任务" in line for line in observed):
                    observed.append(lines.get(timeout=10))
                self.assertIn("启动 queue local", "".join(observed))
                self.assertEqual(shell.wait(timeout=5), 0, "".join(observed))
            finally:
                if shell.poll() is None:
                    shell.kill()


class ApprovedLocalQueueTest(unittest.TestCase):
    def test_real_022_interrupted_extraction_then_full_retry(self):
        source = os.environ.get("GALLERY_PROGRESS_022")
        password = os.environ.get("GALLERY_PROGRESS_PASSWORD_FILE")
        if not source or not password:
            self.skipTest("requires approved 022 archive and password file")
        with tempfile.TemporaryDirectory(dir=ROOT / "work") as directory:
            root = Path(directory)
            sample = root / "022.7z"
            os.link(source, sample)
            queue = LocalQueue(root / "queue.sqlite3")
            budget = lambda: Budget(root, 8 * GIB, 900)
            # Exercise the size boundary with the approved archive.
            limit = patch("gallery_hd.queue.ASSET_LIMIT", sample.stat().st_size)
            limit.start()
            self.addCleanup(limit.stop)
            job = queue.enqueue(sample, budget())["job"]
            self.assertEqual(job["album"], "022")
            with patch("gallery_hd.archives.py7zr.SevenZipFile", side_effect=KeyboardInterrupt):
                with self.assertRaises(KeyboardInterrupt):
                    local_process(queue, budget(), root / "processed", Path(password), selected=[job["id"]])
            interrupted = queue.list()[0]
            self.assertEqual(interrupted["status"], "failed")
            self.assertIn("已中断", interrupted["failure"])
            self.assertFalse((root / "processed" / job["id"] / "022" / "prepared").exists())
            reopened = LocalQueue(queue.path)
            result = local_process(reopened, budget(), root / "processed", Path(password), selected=[job["id"]])
            self.assertEqual(result, {"results": [{"id": job["id"], "verified": "local", "assets": 102}]})
            self.assertEqual(reopened.list()[0]["status"], "prepared")
            self.assertEqual(reopened.list()[0]["attempts"], 2)
            self.assertEqual(file_digest(sample), (job["size"], job["sha256"]))
