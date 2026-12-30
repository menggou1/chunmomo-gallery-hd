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
import uuid
from contextlib import closing, contextmanager
from pathlib import Path

from .archives import MAGIC, archive_parts, prefix, VOLUME
from .catalog import INDEX, ROOT, empty_index, merge_album, validate_index
from .github import GitHub, RemoteError, StageMismatch
from .metadata import canonical_album, registration
from .processor import password_value, prepare, verify_prepared
from .release import GitHubRelease, publish, verify_catalog
from .storage import ASSET_LIMIT, CHUNK, GIB, Budget, GalleryError, file_digest, process_lock, read_json, regular_file, write_json

BRANCH = "gallery-queue"
QUEUE_FILE = "automation/queue.json"
LOCAL = ROOT / ".gallery/queue.sqlite3"
TERMINAL = {"done", "completed_private"}


def source_digest(path, budget, *, report=False):
    if not VOLUME.fullmatch(path.name):
        return file_digest(path, budget, report=report)
    digest, size = hashlib.sha256(), 0
    parts = archive_parts(path)
    total = sum(part.stat().st_size for part in parts) if report else None
    for part in parts:
        with part.open("rb") as stream:
            while chunk := stream.read(CHUNK):
                budget.check()
                size += len(chunk)
                digest.update(chunk)
                if report:
                    budget.progress.update(size, total, name=part.name, unit="B")
    return size, digest.hexdigest()


class LocalQueue:
    def __init__(self, path=LOCAL, *, budget=None):
        self.path = Path(path)
        self.budget = budget
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute("CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, body TEXT NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS rejections (id INTEGER PRIMARY KEY, body TEXT NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS metadata (name TEXT PRIMARY KEY, body TEXT NOT NULL)")

    @contextmanager
    def connect(self):
        timeout = self.budget.timeout(5) if self.budget else 5
        with closing(sqlite3.connect(self.path, timeout=timeout)) as db, db:
            db.execute("PRAGMA synchronous=FULL")
            yield db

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
        album_id = canonical_album(album_id) if album_id is not None else filename_id
        if album_id != filename_id and not confirm_identity:
            raise GalleryError("手动编号与文件名编号不同；须先在交互入口核实真实资源身份。")
        label = registration(album_id)
        if prefix(source, 6) != MAGIC:
            raise GalleryError("当前导入器仅支持签名为 7z 的原始图包，扩展名不决定格式。")
        if source.stat().st_size < ASSET_LIMIT:
            budget.check(source.stat().st_size)
        size, digest = source_digest(source, budget, report=True)
        job_id = album_id + "-" + digest
        status = "oversize" if size >= ASSET_LIMIT else "registered"
        if VOLUME.fullmatch(source.name):
            status = "multipart"
        job = {"id": job_id, "album": album_id, "label": label, "source": str(source),
               "size": size, "sha256": digest, "status": status, "attempts": 0, "created": time.time(),
               "retryAfter": 0, "failure": None, "lane": status if status in ("oversize", "multipart") else "cloud"}
        with self.connect() as db:
            inserted = db.execute("INSERT INTO jobs VALUES (?, ?) ON CONFLICT(id) DO NOTHING",
                                  (job_id, json.dumps(job, ensure_ascii=False))).rowcount
            current = json.loads(db.execute("SELECT body FROM jobs WHERE id=?", (job_id,)).fetchone()[0])
        # A duplicate must never reset another process's live progress or failure.
        if not inserted and current["source"] != str(source) and not Path(current["source"]).exists():
            with process_lock(self.path.with_suffix(".worker"), budget):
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
                receipt = job["staging"]
                expected = re.escape("source-" + key) + r"(?:-retry-[1-9][0-9]*)?"
                if (job["sha256"] != receipt["sha256"] or job["size"] != receipt["size"]
                        or receipt.get("draft") is not True or not re.fullmatch(expected, receipt["tag"])):
                    raise GalleryError("源包回执与队列身份不一致。")
            return value, sha
        except RemoteError as error:
            if error.code != 404:
                raise
            # Confirm that the queue really is absent, not a failed blob read.
            try:
                ref = self.github.request(f"git/ref/heads/{BRANCH}")
            except RemoteError as missing:
                if missing.code != 404:
                    raise
                self.github.request("git/ref/heads/main")
            else:
                commit = self.github.request(f"git/commits/{ref['object']['sha']}")
                tree = self.github.request(f"git/trees/{commit['tree']['sha']}?recursive=1")
                if tree.get("truncated") or any(item["path"] == QUEUE_FILE for item in tree["tree"]):
                    raise GalleryError("队列文件存在或无法确认缺失；停止远端登记。")
            return {"schemaVersion": 1, "jobs": {}, "deployments": {}}, None

    def change(self, mutation):
        self.github.ensure_branch(BRANCH)
        for attempt in range(4):
            value, sha = self.read()
            before = copy.deepcopy(value)
            mutation(value)
            if value == before:
                return value
            try:
                self.github.put_file(QUEUE_FILE, value, BRANCH, sha)
                return value
            except RemoteError as error:
                if error.code not in (409, 422) or attempt == 3:
                    raise
        raise GalleryError("云端队列并发冲突，请恢复后重试。")

    def reserve_source(self, job_id, owner):
        """Serialize transfers for the same source across independent local databases."""
        expires = time.time() + max(0, self.github.budget.deadline - time.monotonic()) + 120
        def update(value):
            if job_id in value["jobs"]:
                return
            claims = value.setdefault("sourceClaims", {})
            claim = claims.get(job_id)
            if claim and claim["owner"] != owner and claim["expires"] > time.time():
                raise GalleryError("同一源包正由另一传输进程处理；等待租约到期或登记完成。")
            claims[job_id] = {"owner": owner, "expires": expires}
        return self.change(update)["jobs"].get(job_id)

    def release_source(self, job_id, owner):
        def update(value):
            claims = value.get("sourceClaims", {})
            if claims.get(job_id, {}).get("owner") == owner:
                del claims[job_id]
        self.change(update)

    def register(self, job, *, owner=None, unique_album=False):
        def update(value):
            claims = value.get("sourceClaims", {})
            if unique_album and (any(j["album"] == job["album"] and j["id"] != job["id"]
                                     for j in value["jobs"].values())
                                 or any(k.startswith(job["album"] + "-") and c["expires"] > time.time()
                                        for k, c in claims.items())):
                raise StageMismatch("同编号存在其他任务或有效上传租约，跳过登记。")
            claim = claims.get(job["id"])
            if claim and claim["owner"] != owner and claim["expires"] > time.time():
                raise GalleryError("同一源包仍有活动传输租约，暂缓登记。")
            if job["id"] in value["jobs"]:
                old = value["jobs"][job["id"]]
                if old["sha256"] != job["sha256"] or old["album"] != job["album"]:
                    raise GalleryError("重复任务内容冲突。")
            else:
                # Local paths, passwords, signed URLs, tokens never enter the remote queue.
                value["jobs"][job["id"]] = {k: job[k] for k in ("id", "album", "label", "size", "sha256", "staging")}
                value["jobs"][job["id"]].update(status="queued", attempts=0, retryAfter=0, failure=None)
            if claim:
                del claims[job["id"]]
        return self.change(update)["jobs"][job["id"]]

    def patch(self, job_id, **fields):
        def update(value):
            value["jobs"][job_id].update(fields, updated=time.time())
        self.change(update)

    def claim(self, job_id, owner):
        def update(value):
            nonlocal claimed
            job = value["jobs"][job_id]
            claimed = False
            # A controller may have paused this job since Drain took its snapshot.
            if (job["status"] not in ("queued", "processing") or job.get("retryAfter", 0) > time.time()
                    or job.get("leaseUntil", 0) > time.time()):
                return
            claimed = True
            job.update(status="processing", leaseUntil=time.time() + 7200, owner=owner,
                       attempts=job["attempts"] + 1)
        claimed = False
        updated = self.change(update)
        return updated["jobs"][job_id] if claimed else None


def safe_failure(error):
    return str(error) if isinstance(error, GalleryError) else type(error).__name__


def dispatch_queue(queue, github):
    try:
        github.dispatch("queue.yml")
    except GalleryError as error:
        queue.set_meta("dispatch", {"status": "failed", "reason": safe_failure(error), "at": time.time()})
        raise
    queue.set_meta("dispatch", {"status": "dispatched", "at": time.time()})


def sync_remote_job(queue, github, job, remote):
    if (job["size"], job["sha256"]) != (remote["size"], remote["sha256"]):
        raise StageMismatch("本地任务与云端源包身份不一致。")
    github.verify_stage(remote["staging"])
    job.update(status=remote["status"], cloud=remote, staging=remote["staging"],
               remoteVerifiedAt=time.time(), failure=remote.get("failure"),
               retryAfter=remote.get("retryAfter", 0))
    queue.put(job)


def check_remote_cooldown(queue):
    until = queue.metadata().get("remoteCooldownUntil", 0)
    if time.time() < until:
        raise GalleryError(f"远端查询处于冷却期，请至少等待 {round(until - time.time()) + 1} 秒。")


def remember_remote_cooldown(queue, error):
    if getattr(error, "delay", 0):
        queue.set_meta("remoteCooldownUntil", time.time() + error.delay)


def has_cloud_receipt(job):
    return any(job.get(key) is not None for key in ("cloud", "staging", "remoteVerifiedAt"))


def source_lane(job):
    volume = VOLUME.fullmatch(Path(job["source"]).name)
    if volume:
        return "multipart" if int(volume[2]) == 1 else "invalid"
    return "oversize" if job["size"] >= ASSET_LIMIT else "cloud"


def local_candidates(queue):
    candidates = []
    for job in queue.list():
        lane = source_lane(job)
        if lane not in ("multipart", "oversize") or job.get("lane", lane) != lane or has_cloud_receipt(job):
            continue
        if job["status"] in (lane, "failed", "processing", "local_processing"):
            candidates.append(job)
    return candidates


def recoverable_upload(job):
    # Legacy local processing shared its status with Actions. Only recover
    # unregistered ordinary sources after the authoritative remote lookup.
    return (job["status"] in ("processing", "prepared") and not has_cloud_receipt(job)
            and source_lane(job) == "cloud" and job.get("lane", "cloud") == "cloud")


def restore_local_upload(queue, job, budget):
    """Called under the worker lock only after confirming remote absence."""
    if not recoverable_upload(job):
        return
    if source_digest(Path(job["source"]), budget, report=True) != (job["size"], job["sha256"]):
        raise GalleryError("源文件已变化，保留原任务。")
    job.update(status="registered", failure=None)
    queue.put(job)


def upload_pending(queue, budget, progress=None, *, selected=None, failed_only=False, dispatch_after=True):
    github = GitHub(budget)
    cloud = CloudQueue(github)
    outcomes = []
    dispatch = False
    with process_lock(queue.path.with_suffix(".worker"), budget):
        check_remote_cooldown(queue)
        candidates = []
        for job in queue.list():
            if selected is not None and job["id"] not in selected:
                continue
            if job.get("lane") in ("oversize", "multipart") or source_lane(job) != "cloud":
                continue
            if failed_only and job["status"] not in ("failed", "uploading", "staged"):
                continue
            if (selected is None and not failed_only and not recoverable_upload(job)
                    and job["status"] not in ("registered", "uploading", "staged")):
                continue
            candidates.append(job)
        if not candidates:
            budget.progress.phase("没有可上传的任务")
        for number, job in enumerate(candidates, 1):
            budget.progress.task = f"任务 {number}/{len(candidates)} · 相册 {job['album']}"
            budget.progress.phase("核对云端源包回执", Path(job["source"]).name)
            try:
                budget.check()
                remote = cloud.read()[0]["jobs"].get(job["id"])
            except (GalleryError, OSError, ValueError, KeyError) as error:
                remember_remote_cooldown(queue, error)
                outcomes.append({"album": job["album"], "action": "deferred", "reason": safe_failure(error)})
                break
            if remote:
                try:
                    sync_remote_job(queue, github, job, remote)
                except (GalleryError, OSError, ValueError, KeyError) as error:
                    remember_remote_cooldown(queue, error)
                    outcomes.append({"album": job["album"], "action": "deferred", "reason": safe_failure(error)})
                    if isinstance(error, StageMismatch) or getattr(error, "code", None) == 404:
                        continue
                    break
                outcomes.append({"album": job["album"], "action": "registered", "status": remote["status"]})
                dispatch |= remote["status"] == "queued"
                continue
            try:
                restore_local_upload(queue, job, budget)
            except (GalleryError, OSError) as error:
                outcomes.append({"album": job["album"], "action": "deferred", "reason": safe_failure(error)})
                continue
            if job["status"] not in ("registered", "uploading", "staged", "failed"):
                continue
            if job.get("retryAfter", 0) > time.time():
                outcomes.append({"album": job["album"], "action": "cooldown", "retryAfter": job["retryAfter"]})
                continue
            owner = job.get("sourceOwner") or uuid.uuid4().hex
            job["sourceOwner"] = owner
            queue.put(job)
            try:
                remote = cloud.reserve_source(job["id"], owner)
                if remote:
                    sync_remote_job(queue, github, job, remote)
                    outcomes.append({"album": job["album"], "action": "registered", "status": remote["status"]})
                    dispatch |= remote["status"] == "queued"
                    continue
            except (GalleryError, OSError, ValueError, KeyError) as error:
                remember_remote_cooldown(queue, error)
                outcomes.append({"album": job["album"], "action": "deferred", "reason": safe_failure(error)})
                break
            actions = []
            try:
                job.update(status="uploading", attempts=job["attempts"] + 1, failure=None)
                queue.put(job)
                budget.progress.phase("暂存源包到 GitHub", Path(job["source"]).name)
                def on_progress(value):
                    job["progress"] = value
                    queue.put(job)
                    budget.progress.update(value["bytes"], value["total"], name=Path(job["source"]).name,
                                           unit="B", transfer=True)
                    if progress is not None:
                        progress(f"相册 {job['album']} 上传 {100 * value['bytes'] / value['total']:.1f}% "
                                 f"{value['bytesPerSecond'] / 1024**2:.2f} MiB/s")
                job["staging"] = github.stage(Path(job["source"]), job["album"], job["size"],
                                              job["sha256"], on_progress, receipt=job.get("staging"),
                                              on_action=actions.append)
                job.update(status="staged", remoteVerifiedAt=time.time())
                queue.put(job)
                registered = cloud.register(job, owner=owner)
                sync_remote_job(queue, github, job, registered)
                dispatch |= registered["status"] == "queued"
                outcome = {"album": job["album"], "action": actions[-1], "status": job["status"]}
                if actions[-1] == "transferred":
                    outcome["transferMode"] = "retry" if job["attempts"] > 1 else "initial"
                outcomes.append(outcome)
            except (GalleryError, OSError, ValueError, KeyError) as error:
                job.update(status="failed", failure=safe_failure(error),
                           retryAfter=time.time() + max(getattr(error, "delay", 0), 60))
                job.setdefault("uploadFailures", []).append({"at": time.time(), "reason": job["failure"],
                                                            "transferAttempted": "transferred" in actions})
                if not getattr(error, "delay", 0):
                    try:
                        cloud.release_source(job["id"], owner)
                    except GalleryError as release_error:
                        job["uploadFailures"][-1]["claimReleaseFailure"] = safe_failure(release_error)
                queue.put(job)
                outcomes.append({"album": job["album"], "action": "failed", "reason": job["failure"],
                                 "transferAttempted": "transferred" in actions})
                if getattr(error, "delay", 0):
                    remember_remote_cooldown(queue, error)
                    break
        queue.set_meta("lastUpload", {"at": time.time(), "outcomes": outcomes})
        if dispatch and dispatch_after:
            dispatch_queue(queue, github)
    return {"tasks": queue.list(), "outcomes": outcomes}


def local_process(queue, budget, work, password_file=None, *, selected=None):
    progress = budget.progress
    progress.phase("查找可本地处理的任务")
    ids = list(dict.fromkeys(selected or []))

    def pending():
        eligible = {job["id"]: job for job in local_candidates(queue)}
        if not ids and not eligible:
            return []
        if not ids:
            raise GalleryError("请用 --job 或 --local-jobs 明确指定本地任务。")
        if any(key not in eligible for key in ids):
            raise GalleryError("所选任务不存在或已不可本地处理，请重新查看 queue disk。")
        return [eligible[key] for key in ids]

    results = []
    if not pending():
        progress.phase("没有可本地处理的任务")
        return {"results": results}
    progress.phase("检查密码文件")
    password = password_value(password_file)
    with process_lock(queue.path.with_suffix(".worker"), budget):
        jobs = pending()
        for number, job in enumerate(jobs, 1):
            progress.task = f"任务 {number}/{len(jobs)} · 相册 {job['album']}"
            source = Path(job["source"])
            started = False
            try:
                progress.phase("校验本地源包 SHA-256", source.name)
                if source_lane(job) == "multipart" and len(archive_parts(source)) < 2:
                    raise GalleryError("仅找到首卷，请核对原始分卷。")
                if source_digest(source, budget, report=True) != (job["size"], job["sha256"]):
                    raise GalleryError("源文件已变化，停止本地处理。")
                batch = work / job["id"] / job["album"]
                job.update(status="local_processing", attempts=job["attempts"] + 1)
                queue.put(job)
                started = True
                if not (batch / "prepared/index.json").exists():
                    prepare(source, batch, job["album"], None, job["label"], password, budget, 3)
                index, assets = verify_prepared(batch, budget)
                budget.check_time()
                job.update(status="prepared", prepared=str(batch), photos=len(index["albums"][0]["photos"]),
                           assets=len(assets), failure=None)
                queue.put(job)
                results.append({"id": job["id"], "verified": "local", "assets": len(assets)})
                progress.phase("本地任务已准备并核验", f"{len(assets)} 个附件")
            except KeyboardInterrupt:
                if started:
                    # An expired budget may prevent writing a failure receipt;
                    # the already committed local_processing state is retryable.
                    try:
                        queue.patch_fields(job["id"], {"status": "failed", "failure": "本地处理已中断，可重试。"})
                    except (GalleryError, OSError, sqlite3.Error):
                        pass
                raise
            except (GalleryError, OSError, ValueError, KeyError) as error:
                job.update(status="failed", failure=safe_failure(error))
                try:
                    queue.put(job)
                except GalleryError:
                    # The time budget expired; retain the last committed state.
                    pass
                raise
    return {"results": results}


def cloud_process(github, work, budget, owner, *, private_only=False, selected=None):
    cloud = CloudQueue(github)
    snapshots = cloud.read()[0]["jobs"]
    if selected and selected not in snapshots:
        raise GalleryError("指定真实验收任务尚未登记。")
    candidates = [(job_id, snapshot) for job_id, snapshot in snapshots.items() if not selected or selected == job_id]
    for number, (job_id, snapshot) in enumerate(candidates, 1):
        if (snapshot["status"] in TERMINAL | {"pending_index", "blocked", "paused", "failed"}
                or snapshot.get("retryAfter", 0) > time.time() or snapshot.get("leaseUntil", 0) > time.time()):
            continue
        if time.monotonic() >= budget.deadline:
            break
        budget.progress.task = f"任务 {number}/{len(candidates)} · 相册 {snapshot['album']}"
        budget.progress.phase("领取云端任务")
        job = cloud.claim(job_id, owner)
        if job is None:
            continue
        try:
            source = work / job_id / "source.7z"
            github.download_stage(job["staging"], source)
            batch = work / job_id / "processed" / job["album"]
            if not (batch / "prepared/index.json").exists():
                prepare(source, batch, job["album"], None, job["label"], password_value(None), budget, 3)
            index, assets = verify_prepared(batch, budget)
            if private_only:
                cloud.patch(job_id, status="completed_private", leaseUntil=0, failure=None,
                            photos=len(index["albums"][0]["photos"]), assets=len(assets),
                            manifestSHA256=hashlib.sha256(json.dumps(index["albums"][0]["photos"], sort_keys=True,
                                separators=(",", ":")).encode()).hexdigest(),
                            publicAcceptance="private_only")
                continue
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
    budget.progress.task = ""
    budget.progress.phase("读取云端任务结果")
    return {"jobs": cloud.read()[0]["jobs"]}


def finalize(github, budget):
    cloud = CloudQueue(github)
    value = cloud.read()[0]
    pending = [j for j in value["jobs"].values() if j["status"] == "pending_index"]
    if pending:
        for attempt in range(4):
            parent = github.request("git/ref/heads/main")["object"]["sha"]
            current, sha = github.get_file("catalog/index.json", parent)
            merged = copy.deepcopy(current)
            for job in pending:
                candidate, _ = github.get_file(job["candidate"], BRANCH)
                validate_index(candidate)
                if len(candidate["albums"]) != 1 or candidate["albums"][0]["id"] != job["album"]:
                    raise GalleryError("候选与任务编号不一致。")
                album = candidate["albums"][0]
                verify_catalog(candidate, budget)
                merged = merge_album(merged, album)
            validate_index(merged)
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


def retry_remote(cloud, remote, outcomes, verified, deferred_ids, *, preview=None, deployments=True):
    github = cloud.github
    for job_id, job in remote.items():
        if job["status"] != "failed" or job_id in deferred_ids:
            continue
        if job.get("leaseUntil", 0) > time.time():
            outcomes.append({"album": job["album"], "action": "leased"})
            continue
        if job.get("retryAfter", 0) > time.time():
            outcomes.append({"album": job["album"], "action": "cooldown", "retryAfter": job["retryAfter"]})
            continue
        if job_id not in verified:
            try:
                github.verify_stage(job["staging"])
            except GalleryError as error:
                outcomes.append({"album": job["album"], "action": "deferred", "reason": safe_failure(error)})
                if not isinstance(error, StageMismatch) and getattr(error, "code", None) != 404:
                    raise
                continue
            verified[job_id] = job["staging"]

    retried, pending = [], []

    def update(value):
        pending.clear()
        retried.clear()
        for job in value["jobs"].values():
            if (job["status"] == "failed" and job.get("retryAfter", 0) <= time.time()
                    and job.get("leaseUntil", 0) <= time.time()
                    and job == remote.get(job["id"]) and verified.get(job["id"]) == job["staging"]):
                job.update(status="queued", failure=None, leaseUntil=0)
                retried.append({"id": job["id"], "album": job["album"], "status": job["status"]})
        if not deployments:
            return
        for commit, deployment in value["deployments"].items():
            if deployment["status"] == "failed" and deployment.get("retryAfter", 0) <= time.time():
                pending.append(commit)
                deployment["status"] = "pending"
    if preview is None:
        updated = cloud.change(update)
    else:
        updated = copy.deepcopy(preview)
        update(updated)
    changed = {item["id"] for item in retried}
    for key in verified.keys() - changed:
        if remote[key]["status"] == "failed":
            outcomes.append({"album": remote[key]["album"], "action": "changed"})
    return updated["jobs"], retried, pending


def retry(queue, github=None, *, summary=False, dispatch_after=True):
    retried = []
    outcomes = []
    if github:
        check_remote_cooldown(queue)
        cloud = CloudQueue(github)
        try:
            remote = cloud.read()[0]["jobs"]
        except GalleryError as error:
            remember_remote_cooldown(queue, error)
            raise
        local_ids = []
        verified = {}
        deferred_ids = set()
        with process_lock(queue.path.with_suffix(".worker"), github.budget):
            for job in queue.list():
                if job["status"] not in ("failed", "uploading", "staged"):
                    continue
                if job["id"] not in remote:
                    local_ids.append(job["id"])
                    continue
                registered = remote[job["id"]]
                try:
                    sync_remote_job(queue, github, job, registered)
                except GalleryError as error:
                    deferred_ids.add(job["id"])
                    outcomes.append({"album": job["album"], "action": "deferred", "reason": safe_failure(error)})
                    if not isinstance(error, StageMismatch) and getattr(error, "code", None) != 404:
                        remember_remote_cooldown(queue, error)
                        raise
                    continue
                verified[job["id"]] = registered["staging"]
                outcomes.append({"album": job["album"], "action": "registered", "status": registered["status"]})
        try:
            updated, retried, _ = retry_remote(cloud, remote, outcomes, verified, deferred_ids)
        except GalleryError as error:
            remember_remote_cooldown(queue, error)
            raise
        if retried:
            retried_ids = {item["id"] for item in retried}
            with process_lock(queue.path.with_suffix(".worker"), github.budget):
                for job in queue.list():
                    if job["id"] in retried_ids:
                        sync_remote_job(queue, github, job, updated[job["id"]])
        if local_ids:
            outcomes.extend(upload_pending(queue, github.budget, selected=local_ids, failed_only=True,
                                           dispatch_after=False)["outcomes"])
        queue.set_meta("lastRetry", {"at": time.time(), "outcomes": outcomes, "retried": retried})
        if dispatch_after:
            dispatch_queue(queue, github)
    else:
        with process_lock(queue.path.with_suffix(".worker"), queue.budget):
            for job in queue.list():
                if job["status"] == "failed" and job.get("retryAfter", 0) <= time.time():
                    job.update(status="registered", failure=None)
                    queue.put(job)
                    retried.append({"id": job["id"], "album": job["album"], "status": job["status"]})
    result = {"tasks": queue.list()}
    if summary:
        result["retried"] = retried
        result["outcomes"] = outcomes
    return result


def cleanup_check(queue, github, job_id, recovery=None):
    job = next((j for j in queue.list() if j["id"] == job_id), None)
    if not job or not job.get("staging"):
        raise GalleryError("缺少远端暂存核验回执；禁止清理。")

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
    with process_lock(queue.path.with_suffix(".worker"), github.budget):
        evidence = cleanup_check(queue, github, job_id, recovery)
        source = Path(evidence["source"])
        # Delete exactly the explicitly confirmed file, never a directory or historical asset.
        source.unlink()
        job = next(j for j in queue.list() if j["id"] == job_id)
        evidence.update(deleted=True, deletedAt=time.time())
        job["cleanupEvidence"] = evidence
        queue.put(job)
        return evidence
