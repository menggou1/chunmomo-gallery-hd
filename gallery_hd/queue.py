"""Durable local outbox and remote CAS queue. No source files are deleted here."""
import copy
from datetime import datetime
import hashlib
import json
import re
import shutil
import sqlite3
import tempfile
import time
from pathlib import Path

from .archives import MAGIC, archive_parts, prefix, VOLUME
from .catalog import INDEX, ROOT, empty_index, merge_album, validate_index
from .github import GitHub, RemoteError
from .permissions import (RECORDS, audit, canonical_album, check_public, decide, number_gate,
                         registration, validate_records)
from .processor import password_value, prepare, verify_prepared
from .release import GitHubRelease, publish, verify_catalog
from .storage import ASSET_LIMIT, CHUNK, GIB, Budget, GalleryError, file_digest, process_lock, read_json, regular_file, write_json

BRANCH = "gallery-queue"
QUEUE_FILE = "automation/queue.json"
LOCAL = ROOT / ".gallery/queue.sqlite3"
TERMINAL = {"done", "completed_private"}


def source_digest(path, budget):
    if not VOLUME.fullmatch(path.name):
        return file_digest(path, budget)
    digest, size = hashlib.sha256(), 0
    for part in archive_parts(path):
        with part.open("rb") as stream:
            while chunk := stream.read(CHUNK):
                budget.check()
                size += len(chunk)
                digest.update(chunk)
    return size, digest.hexdigest()


class LocalQueue:
    def __init__(self, path=LOCAL):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute("CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, body TEXT NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS rejections (id INTEGER PRIMARY KEY, body TEXT NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS metadata (name TEXT PRIMARY KEY, body TEXT NOT NULL)")

    def connect(self):
        db = sqlite3.connect(self.path, timeout=30)
        db.execute("PRAGMA busy_timeout=30000")
        db.execute("PRAGMA synchronous=FULL")
        return db

    def list(self):
        with self.connect() as db:
            return [json.loads(row[0]) for row in db.execute("SELECT body FROM jobs ORDER BY rowid")]

    def put(self, job):
        with self.connect() as db:
            db.execute("INSERT INTO jobs VALUES (?, ?) ON CONFLICT(id) DO UPDATE SET body=excluded.body",
                       (job["id"], json.dumps(job, ensure_ascii=False)))

    def patch_fields(self, job_id, fields, *, expected_source=None):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT body FROM jobs WHERE id=?", (job_id,)).fetchone()
            if row is None:
                raise GalleryError("本地任务不存在。")
            job = json.loads(row[0])
            if expected_source is not None and job["source"] != expected_source:
                raise GalleryError("下载路径已改变，请重新选择并核验。")
            job.update(fields)
            db.execute("UPDATE jobs SET body=? WHERE id=?", (json.dumps(job, ensure_ascii=False), job_id))
            return job

    def reject(self, source, reason):
        with self.connect() as db:
            db.execute("INSERT INTO rejections(body) VALUES (?)", (json.dumps({"source": str(source),
                       "status": "rejected", "reason": reason, "at": time.time()}, ensure_ascii=False),))

    def rejections(self):
        with self.connect() as db:
            return [json.loads(row[0]) for row in db.execute("SELECT body FROM rejections ORDER BY id")]

    def set_meta(self, name, value):
        with self.connect() as db:
            db.execute("INSERT INTO metadata VALUES (?, ?) ON CONFLICT(name) DO UPDATE SET body=excluded.body",
                       (name, json.dumps(value, ensure_ascii=False)))

    def metadata(self):
        with self.connect() as db:
            return {name: json.loads(body) for name, body in db.execute("SELECT name,body FROM metadata")}

    def enqueue(self, source, budget, album_id=None, confirm_identity=False):
        source = Path(source).absolute()
        if not regular_file(source):
            raise GalleryError("请选择真实、常规的原始压缩文件。")
        match = re.search(r"([0-9]+)", source.name)
        if not match:
            raise GalleryError("无法从原文件名提取编号；请保留原文件名并核查来源登记。")
        filename_id = canonical_album(match[1])
        records = validate_records(read_json(RECORDS))
        number_gate(filename_id, records)
        album_id = canonical_album(album_id) if album_id is not None else filename_id
        if album_id != filename_id and not confirm_identity:
            raise GalleryError("手动编号与文件名编号不同；须先在交互入口核实真实资源身份。")
        number_gate(album_id, records)
        label = registration(album_id)
        permission = decide(album_id, label, "process")
        if prefix(source, 6) != MAGIC:
            raise GalleryError("当前导入器仅支持签名为 7z 的原始图包，扩展名不决定格式。")
        if source.stat().st_size < ASSET_LIMIT:
            budget.check(source.stat().st_size)
        size, digest = source_digest(source, budget)
        job_id = album_id + "-" + digest
        status = "oversize" if size >= ASSET_LIMIT else "registered"
        if VOLUME.fullmatch(source.name):
            status = "multipart"
        job = {"id": job_id, "album": album_id, "label": permission["label"], "source": str(source),
               "size": size, "sha256": digest, "status": status, "attempts": 0, "created": time.time(),
               "retryAfter": 0, "failure": None, "lane": status if status in ("oversize", "multipart") else "cloud"}
        with self.connect() as db:
            inserted = db.execute("INSERT INTO jobs VALUES (?, ?) ON CONFLICT(id) DO NOTHING",
                                  (job_id, json.dumps(job, ensure_ascii=False))).rowcount
            current = json.loads(db.execute("SELECT body FROM jobs WHERE id=?", (job_id,)).fetchone()[0])
        # A duplicate must never reset another process's live progress or failure.
        if not inserted and current["source"] != str(source) and not Path(current["source"]).exists():
            with process_lock(self.path.with_suffix(".worker")):
                current = next(j for j in self.list() if j["id"] == job_id)
                current["source"] = str(source)
                self.put(current)
        return {"duplicate": not bool(inserted), "job": current}


class CloudQueue:
    def __init__(self, github):
        self.github = github

    def read(self):
        try:
            value, sha = self.github.get_file(QUEUE_FILE, BRANCH)
            if value.get("schemaVersion") != 1 or not isinstance(value.get("jobs"), dict) or not isinstance(value.get("deployments"), dict):
                raise GalleryError("云端队列格式错误，保留历史并停止。")
            for key, job in value["jobs"].items():
                if key != job["id"] or key != job["album"] + "-" + job["sha256"] or not re.fullmatch(r"[0-9]{3,}-[0-9a-f]{64}", key):
                    raise GalleryError("云端任务身份无效。")
                if job["sha256"] != job["staging"]["sha256"] or job["size"] != job["staging"]["size"]:
                    raise GalleryError("源包回执与队列身份不一致。")
            return value, sha
        except RemoteError as error:
            if error.code != 404:
                raise
            return {"schemaVersion": 1, "jobs": {}, "deployments": {}}, None

    def change(self, mutation):
        self.github.ensure_branch(BRANCH)
        for attempt in range(4):
            value, sha = self.read()
            mutation(value)
            try:
                self.github.put_file(QUEUE_FILE, value, BRANCH, sha)
                return value
            except RemoteError as error:
                if error.code not in (409, 422) or attempt == 3:
                    raise
        raise GalleryError("云端队列并发冲突，请恢复后重试。")

    def register(self, job):
        decide(job["album"], job["label"], "stage")
        def update(value):
            if job["id"] in value["jobs"]:
                old = value["jobs"][job["id"]]
                if old["sha256"] != job["sha256"] or old["album"] != job["album"]:
                    raise GalleryError("重复任务内容冲突。")
                return
            # Local paths, passwords, signed URLs, tokens never enter the remote queue.
            value["jobs"][job["id"]] = {k: job[k] for k in ("id", "album", "label", "size", "sha256", "staging")}
            value["jobs"][job["id"]].update(status="queued", attempts=0, retryAfter=0, failure=None)
        self.change(update)

    def patch(self, job_id, **fields):
        def update(value):
            value["jobs"][job_id].update(fields, updated=time.time())
        self.change(update)

    def claim(self, job_id, owner):
        def update(value):
            job = value["jobs"][job_id]
            if job["status"] not in ("queued", "failed", "processing"):
                raise GalleryError("任务已暂停、完成或等待合并。")
            if job.get("retryAfter", 0) > time.time():
                raise GalleryError("任务仍在限流等待期。")
            if job.get("leaseUntil", 0) > time.time():
                raise GalleryError("任务已被其他处理器领取。")
            job.update(status="processing", leaseUntil=time.time() + 7200, owner=owner,
                       attempts=job["attempts"] + 1)
        return self.change(update)["jobs"][job_id]


def safe_failure(error):
    return str(error) if isinstance(error, GalleryError) else type(error).__name__


def dispatch_queue(queue, github):
    try:
        github.dispatch("queue.yml")
    except GalleryError as error:
        queue.set_meta("dispatch", {"status": "failed", "reason": safe_failure(error), "at": time.time()})
        raise
    queue.set_meta("dispatch", {"status": "dispatched", "at": time.time()})


def upload_pending(queue, budget, progress=None):
    if progress is None:
        progress = lambda message: print(message, flush=True)
    github = GitHub(budget)
    cloud = CloudQueue(github)
    with process_lock(queue.path.with_suffix(".worker")):
        for job in queue.list():
            if job.get("lane") in ("oversize", "multipart") or job["size"] >= ASSET_LIMIT:
                continue
            if job["status"] in TERMINAL | {"queued", "oversize", "multipart"}:
                continue
            if job.get("staging") and job["status"] in ("processing", "pending_index", "paused", "blocked"):
                continue
            if job.get("retryAfter", 0) > time.time():
                continue
            try:
                decide(job["album"], job["label"], "stage")
                source = Path(job["source"])
                if file_digest(source, budget) != (job["size"], job["sha256"]):
                    raise GalleryError("源文件已变化；保留原任务，不上传。")
                job.update(status="uploading", attempts=job["attempts"] + 1, failure=None)
                queue.put(job)
                def on_progress(value):
                    job["progress"] = value
                    queue.put(job)
                    progress(f"相册 {job['album']} 上传 {100 * value['bytes'] / value['total']:.1f}% "
                             f"{value['bytesPerSecond'] / 1024**2:.2f} MiB/s")
                job["staging"] = github.stage(source, job["album"], job["size"], job["sha256"], on_progress)
                job.update(status="staged", remoteVerifiedAt=time.time())
                queue.put(job)
                cloud.register(job)
                job["status"] = "queued"
                queue.put(job)
            except (GalleryError, OSError, ValueError, KeyError) as error:
                job.update(status="failed", failure=safe_failure(error),
                           retryAfter=time.time() + max(getattr(error, "delay", 0), 60))
                queue.put(job)
                progress(json.dumps({"job": job["id"], "failure": job["failure"]}, ensure_ascii=False))
        # Queue persistence succeeds even if dispatch is temporarily unavailable.
        if any(j["status"] == "queued" for j in queue.list()):
            dispatch_queue(queue, github)
    return {"tasks": queue.list()}


def local_process(queue, budget, work, password_file=None):
    results = []
    with process_lock(queue.path.with_suffix(".worker")):
        for job in queue.list():
            if job["status"] in TERMINAL or job["status"] == "queued":
                continue
            try:
                decide(job["album"], job["label"], "process")
                if source_digest(Path(job["source"]), budget) != (job["size"], job["sha256"]):
                    raise GalleryError("源文件已变化，停止本地处理。")
                batch = work / job["id"] / job["album"]
                job.update(status="processing", attempts=job["attempts"] + 1)
                queue.put(job)
                if not (batch / "prepared/index.json").exists():
                    prepare(Path(job["source"]), batch, job["album"], None, job["label"],
                            password_value(password_file), budget, 3)
                index, assets = verify_prepared(batch, budget)
                job.update(status="prepared", prepared=str(batch), photos=len(index["albums"][0]["photos"]),
                           assets=len(assets), failure=None)
                queue.put(job)
                results.append({"id": job["id"], "verified": "local", "assets": len(assets)})
            except (GalleryError, OSError, ValueError, KeyError) as error:
                job.update(status="failed", failure=safe_failure(error))
                queue.put(job)
                raise
    return {"results": results}


def cloud_process(github, work, budget, owner, *, private_only=False, selected=None):
    cloud = CloudQueue(github)
    snapshots = cloud.read()[0]["jobs"]
    if selected and selected not in snapshots:
        raise GalleryError("指定真实验收任务尚未登记。")
    for job_id, snapshot in snapshots.items():
        if selected and selected != job_id:
            continue
        if snapshot["status"] == "completed_private" and not private_only:
            try:
                decide(snapshot["album"], snapshot["label"], "publish")
            except GalleryError:
                continue
            # Once a genuine permission record is added, finish the existing task
            # without requiring another upload or another per-album approval.
            cloud.patch(job_id, status="queued")
            snapshot = {**snapshot, "status": "queued"}
        if snapshot["status"] in TERMINAL | {"pending_index", "blocked", "paused"} or snapshot.get("retryAfter", 0) > time.time():
            continue
        if snapshot.get("leaseUntil", 0) > time.time():
            continue
        job = cloud.claim(job_id, owner)
        try:
            decide(job["album"], job["label"], "stage")
            source = work / job_id / "source.7z"
            github.download_stage(job["staging"], source)
            batch = work / job_id / "processed" / job["album"]
            if not (batch / "prepared/index.json").exists():
                prepare(source, batch, job["album"], None, job["label"], password_value(None), budget, 3)
            index, assets = verify_prepared(batch, budget)
            try:
                check_public(index)
                publish_allowed = True
            except GalleryError:
                publish_allowed = False
            if not publish_allowed or private_only:
                cloud.patch(job_id, status="completed_private", leaseUntil=0, failure=None,
                            photos=len(index["albums"][0]["photos"]), assets=len(assets),
                            manifestSHA256=hashlib.sha256(json.dumps(index["albums"][0]["photos"], sort_keys=True,
                                separators=(",", ":")).encode()).hexdigest(),
                            publicAcceptance="pending_permission" if not publish_allowed else "private_only")
                continue
            live_records, _ = github.get_file("catalog/permissions.json")
            live_registration, _ = github.get_text("docs/RESOURCES.md")
            check_public(index, records=live_records["albums"], registrations=live_registration)
            # Reuse only a release owned by this exact source task; never overwrite revisions.
            tag = job.get("targetTag")
            if not tag:
                releases = list(github.releases())
                versions = [int(m[1]) for r in releases
                            if (m := re.fullmatch(r"album-" + job["album"] + r"-hd-v([1-9][0-9]*)", r["tag_name"]))]
                tag = f"album-{job['album']}-hd-v{max(versions, default=0) + 1}"
                cloud.patch(job_id, targetTag=tag)
            github.ensure_release(tag, draft=False, title=index["albums"][0]["title"])
            candidate_path = work / job_id / "candidate.json"
            candidate = publish(batch, candidate_path, GitHubRelease(tag, budget), budget)
            candidate_name = f"automation/candidates/{job_id}.json"
            try:
                old, sha = github.get_file(candidate_name, BRANCH)
                if old != candidate:
                    raise GalleryError("既有候选与当前结果不同，停止并保留。")
            except RemoteError as error:
                if error.code != 404:
                    raise
                github.put_file(candidate_name, candidate, BRANCH)
            cloud.patch(job_id, status="pending_index", candidate=candidate_name, leaseUntil=0, failure=None, publicAcceptance="pending_index")
        except (GalleryError, OSError, ValueError, KeyError) as error:
            cloud.patch(job_id, status="failed", failure=safe_failure(error), leaseUntil=0,
                        retryAfter=time.time() + max(getattr(error, "delay", 0), min(3600, 60 * 2 ** min(job["attempts"], 6))))
    return {"jobs": cloud.read()[0]["jobs"]}


def finalize(github, budget):
    cloud = CloudQueue(github)
    value = cloud.read()[0]
    pending = [j for j in value["jobs"].values() if j["status"] == "pending_index"]
    if pending:
        for attempt in range(4):
            parent = github.request("git/ref/heads/main")["object"]["sha"]
            current, sha = github.get_file("catalog/index.json", parent)
            records, _ = github.get_file("catalog/permissions.json", parent)
            registrations, _ = github.get_text("docs/RESOURCES.md", parent)
            merged = copy.deepcopy(current)
            for job in pending:
                candidate, _ = github.get_file(job["candidate"], BRANCH)
                validate_index(candidate)
                if len(candidate["albums"]) != 1 or candidate["albums"][0]["id"] != job["album"]:
                    raise GalleryError("候选与任务编号不一致。")
                album = candidate["albums"][0]
                decide(album["id"], album["source"]["label"], "publish", records=records["albums"], registrations=registrations)
                verify_catalog(candidate, budget)
                merged = merge_album(merged, album)
            validate_index(merged)
            for album in merged["albums"]:
                decide(album["id"], album["source"]["label"], "publish", records=records["albums"], registrations=registrations)
            check_public(merged)
            verify_catalog(merged, budget)
            if current == merged:
                commit = github.request("git/ref/heads/main")["object"]["sha"]
            else:
                try:
                    commit = github.commit_index(merged, parent)
                except RemoteError as error:
                    if error.code in (409, 422) and attempt < 3:
                        continue
                    raise
            def finish(state):
                for job in pending:
                    state["jobs"][job["id"]].update(status="done", indexCommit=commit, publicAcceptance="accepted")
                state["deployments"].setdefault(commit, {"status": "pending"})
            cloud.change(finish)
            break
    # Separate durable outbox prevents a crash after commit from losing deployment.
    for commit, deployment in cloud.read()[0]["deployments"].items():
        if deployment["status"] != "pending":
            continue
        target = github.request("git/ref/heads/main")["object"]["sha"]
        dispatched_at = time.time()
        github.dispatch("verify.yml")
        github.dispatch("pages.yml")
        def dispatched(state):
            state["deployments"][commit].update(status="dispatched", targetSHA=target, at=time.time(), runNotBefore=dispatched_at)
        cloud.change(dispatched)
    return refresh_deployments(github)


def refresh_deployments(github):
    cloud = CloudQueue(github)
    state = cloud.read()[0]
    changes = {}
    stale_jobs = [job_id for job_id, job in state["jobs"].items()
                  if job.get("status") == "done" and job.get("publicAcceptance") != "accepted"]
    runs_by_target = {}
    for commit, deployment in state["deployments"].items():
        if deployment["status"] != "dispatched":
            continue
        target = deployment["targetSHA"]
        if target not in runs_by_target:
            runs_by_target[target] = github.request(f"actions/workflows/pages.yml/runs?head_sha={target}&per_page=100")["workflow_runs"]
        runs = runs_by_target[target]
        runs = [r for r in runs if r["head_sha"] == target and r["head_branch"] == "main"
                and (not deployment.get("runNotBefore") or
                     datetime.fromisoformat(r["created_at"].replace("Z", "+00:00")).timestamp() >= deployment["runNotBefore"] - 1)]
        if not runs:
            continue
        latest = max(runs, key=lambda r: r["id"])
        if latest["status"] == "completed":
            success = latest["conclusion"] == "success"
            changes[commit] = {"status": "deployed" if success else "failed", "run": latest["id"],
                               "conclusion": latest["conclusion"], "url": latest["html_url"],
                               "retryAfter": time.time() + 60, "targetSHA": target}
    if changes or stale_jobs:
        def update(value):
            for job_id in stale_jobs:
                if value["jobs"].get(job_id, {}).get("status") == "done":
                    value["jobs"][job_id]["publicAcceptance"] = "accepted"
            for commit, fields in changes.items():
                if (value["deployments"][commit]["status"] == "dispatched" and
                        value["deployments"][commit].get("targetSHA") == fields["targetSHA"]):
                    value["deployments"][commit].update(fields)
        return cloud.change(update)
    return state


def finalize_recorded(github, budget):
    try:
        result = finalize(github, budget)
    except (GalleryError, OSError, ValueError, KeyError) as error:
        def failure(value):
            value["mergeFailure"] = {"reason": safe_failure(error), "at": time.time()}
        CloudQueue(github).change(failure)
        raise
    if result.get("mergeFailure"):
        def clear(value):
            value.pop("mergeFailure", None)
        CloudQueue(github).change(clear)
    return result


def retry(queue, github=None, *, summary=False):
    retried = []
    with process_lock(queue.path.with_suffix(".worker")):
        for job in queue.list():
            if job["status"] == "failed" and job.get("retryAfter", 0) <= time.time():
                job.update(status="registered", failure=None)
                queue.put(job)
                retried.append({"id": job["id"], "album": job["album"], "status": job["status"]})
    if github:
        cloud_retried = []
        def update(value):
            cloud_retried.clear()
            for job in value["jobs"].values():
                if job["status"] == "failed" and job.get("retryAfter", 0) <= time.time():
                    job.update(status="queued", failure=None, leaseUntil=0)
                    cloud_retried.append({"id": job["id"], "album": job["album"], "status": job["status"]})
            for deployment in value["deployments"].values():
                if deployment["status"] == "failed" and deployment.get("retryAfter", 0) <= time.time():
                    deployment["status"] = "pending"
        CloudQueue(github).change(update)
        retried.extend(cloud_retried)
        dispatch_queue(queue, github)
    result = {"tasks": queue.list()}
    if summary:
        result["retried"] = list({job["id"]: job for job in retried}.values())
    return result


def cleanup_check(queue, github, job_id, recovery=None):
    job = next((j for j in queue.list() if j["id"] == job_id), None)
    if not job or not job.get("staging"):
        raise GalleryError("缺少远端暂存核验回执；禁止清理。")
    decide(job["album"], job["label"], "stage")
    source = Path(job["source"])
    remote = CloudQueue(github).read()[0]["jobs"].get(job_id)
    if not remote or remote["staging"] != job["staging"]:
        raise GalleryError("源包尚未完成云端队列登记；请先恢复任务，未删除下载副本。")
    github.verify_stage(job["staging"])
    if recovery is not None:
        recovery = Path(recovery).resolve(strict=True)
        if source.resolve() == recovery or source.samefile(recovery):
            raise GalleryError("恢复来源必须独立于下载副本。")
        if not regular_file(recovery) or file_digest(recovery, github.budget) != (job["size"], job["sha256"]):
            raise GalleryError("独立恢复来源大小或 SHA-256 不一致。")
        recovery_evidence = {"file": str(recovery)}
    else:
        # The retained remote original is an independent recovery source. Prove it
        # by actually downloading its bytes, rather than trusting metadata alone.
        scratch = ROOT / ".gallery/recovery-checks"
        scratch.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".verify-", dir=scratch) as temporary:
            github.download_stage(job["staging"], Path(temporary) / "source.7z")
        recovery_evidence = {"retainedDraftAsset": job["staging"], "actualDownloadVerified": True}
    if file_digest(source, github.budget) != (job["size"], job["sha256"]):
        raise GalleryError("本地下载副本已变化，禁止清理。")
    evidence = {"job": job_id, "source": str(source), "recovery": recovery_evidence, "sha256": job["sha256"],
                "checkedAt": time.time(), "remoteVerified": True, "deleted": False}
    queue.patch_fields(job_id, {"cleanupEvidence": evidence}, expected_source=str(source))
    return evidence


def clean_download(queue, github, job_id, recovery, confirmation):
    if confirmation != job_id:
        raise GalleryError("清理确认与原任务不一致；未删除。")
    with process_lock(queue.path.with_suffix(".worker")):
        evidence = cleanup_check(queue, github, job_id, recovery)
        source = Path(evidence["source"])
        # Delete exactly the explicitly confirmed file, never a directory or historical asset.
        source.unlink()
        job = next(j for j in queue.list() if j["id"] == job_id)
        evidence.update(deleted=True, deletedAt=time.time())
        job["cleanupEvidence"] = evidence
        queue.put(job)
        return evidence
