import copy
import os
import re
import shutil
import tempfile
import time
from collections import Counter
from pathlib import Path

from .archives import MAGIC, prefix
from .catalog import validate_index
from .github import GitHub, StageMismatch
from .queue import (CloudQueue, LocalQueue, clean_download, cleanup_check, cloud_process, dispatch_queue, finalize_recorded,
                    local_candidates, local_process, refresh_deployments, retry, retry_remote, upload_pending)
from .metadata import registration
from .progress import notice
from .storage import GalleryError, process_lock


def deployment_check(github):
    """Pages must wait for a real, successful verification of the exact head."""
    expected = os.environ.get("GITHUB_SHA")
    if not expected:
        raise GalleryError("部署门禁必须在 Pages 工作流内运行。")
    while True:
        github.budget.check_time()
        head = github.request("git/ref/heads/main")["object"]["sha"]
        if head != expected:
            raise GalleryError("main 已改变；禁止部署过期提交，请由队列重新集中部署。")
        runs = github.request(f"actions/workflows/verify.yml/runs?head_sha={expected}&per_page=100")["workflow_runs"]
        runs = [r for r in runs if r["head_sha"] == expected and r["head_branch"] == "main"]
        if runs:
            latest = max(runs, key=lambda r: r["id"])
            if latest["status"] == "completed":
                if latest["conclusion"] != "success":
                    raise GalleryError("该提交 CI 未通过，禁止部署。")
                return {"ciVerified": expected, "run": latest["id"]}
        time.sleep(github.budget.timeout(15))


SOURCE_TAG = re.compile(r"source-([0-9]{3,})-([0-9a-f]{64})(?:-retry-([1-9][0-9]*))?")


def import_source(cloud, work, album, digest, receipt, *, batch=False):
    github = cloud.github
    with tempfile.TemporaryDirectory(dir=work) as temporary:
        source = Path(temporary) / "source.7z"
        github.download_stage(receipt, source)
        if prefix(source, len(MAGIC)) != MAGIC:
            raise StageMismatch("草稿附件不是支持的 7z 源包。")
    github.verify_stage(receipt)
    return cloud.register({"id": f"{album}-{digest}", "album": album,
                           "label": registration(album), "size": receipt["size"],
                           "sha256": digest, "staging": receipt}, unique_album=batch)


def scan_sources(releases, state, published, assets_for):
    jobs = state["jobs"]
    occupied = {job["album"] for job in jobs.values()}
    active = {key.split("-")[0] for key, claim in state.get("sourceClaims", {}).items()
              if claim["expires"] > time.time()}
    rows, groups = [], {}
    for release in releases:
        tag = release["tag_name"]
        if not release["draft"] or not isinstance(tag, str) or not tag.startswith("source-"):
            continue
        row = {"releaseId": release["id"], "status": "invalid_tag"}
        rows.append(row)
        match = SOURCE_TAG.fullmatch(tag)
        if not match:
            continue
        album, digest, retry = match.groups()
        if album == "000" or (len(album) > 3 and album.startswith("0")):
            continue
        row.update(album=album, tag=tag)
        if f"{album}-{digest}" in jobs:
            row["status"] = "registered"
        elif album in published:
            row["status"] = "published"
        elif album in occupied or album in active:
            row["status"] = "busy"
        else:
            # Release listings can omit recent assets and incomplete starters.
            asset = assets_for(release).get("source.7z")
            if not asset:
                row["status"] = "missing_asset"
                continue
            size = asset.get("size")
            if asset.get("state") == "starter":
                row.update(status="starter", size=size, assetId=asset["id"])
                continue
            if (type(size) is not int or not 0 < size < 2**31 or asset["state"] != "uploaded"
                    or asset.get("digest") != "sha256:" + digest):
                row["status"] = "invalid_asset"
                continue
            row.update(size=size, assetId=asset["id"], sha256=digest, draft=True, status="duplicate")
            groups.setdefault(album, []).append((int(retry or 0), row))
    for group in groups.values():
        if len({(r["sha256"], r["size"]) for _, r in group}) != 1:
            for _, row in group:
                row["status"] = "conflict"
        else:
            max(group, key=lambda pair: (pair[0], pair[1]["releaseId"]))[1]["status"] = "eligible"
    return rows


def batch_sources(github, work, apply):
    cloud = CloudQueue(github)
    state = cloud.read()[0]
    index, _ = github.get_file("catalog/index.json")
    validate_index(index)
    github.budget.progress.phase("分页扫描源包草稿")
    rows = scan_sources(github.releases(), state, {a["id"] for a in index["albums"]}, github.assets)
    pending = sorted((r for r in rows if r["status"] == "eligible"), key=lambda r: int(r["album"]))
    if apply:
        # Each successful registration is durable; a rerun will skip it.
        for number, row in enumerate(pending, 1):
            github.budget.progress.task = f"草稿 {number}/{len(pending)} · 相册 {row['album']}"
            receipt = {key: row[key] for key in ("releaseId", "assetId", "tag", "size", "sha256", "draft")}
            if row["size"] > github.budget.remaining:
                row["status"] = "deferred"
                notice(f"相册 {row['album']} · 本轮剩余写入预算不足，请重跑。")
                continue
            try:
                job = import_source(cloud, work, row["album"], row["sha256"], receipt, batch=True)
                row["status"] = job["status"]
            except StageMismatch as error:
                row.update(status="rejected", reason=str(error))
            notice(f"相册 {row['album']} · {row['status']}")
    return {"scanned": len(rows), "counts": dict(Counter(r["status"] for r in rows)),
            "drafts": [r for r in rows if r["status"] not in ("registered", "published")]}


def run_queue(args, work, budget):
    op = args.operation
    if args.local_jobs and op != "local":
        raise GalleryError("--local-jobs 仅适用于 queue local。")
    if op == "cloud-control":
        if args.files or args.album or args.upload_jobs or args.database or args.tag:
            raise GalleryError("云端控制仅接受 --mode、--job 和 --apply。")
        return cloud_control(GitHub(budget), args.mode or "list", args.job, args.apply)
    if args.mode or args.apply:
        raise GalleryError("--mode 和 --apply 仅适用于 cloud-control。")
    budget.progress.phase("读取本地队列")
    queue = LocalQueue(args.database, budget=budget) if args.database else LocalQueue(budget=budget)
    if op == "add":
        if not args.files:
            raise GalleryError("请选择一个或多个原始压缩包。")
        result = []
        for number, path in enumerate(args.files, 1):
            budget.progress.task = f"任务 {number}/{len(args.files)}"
            budget.progress.phase("登记并校验源包", path.name)
            try:
                result.append(queue.enqueue(path, budget, args.album, args.confirm_identity))
            except (GalleryError, OSError) as error:
                reason = str(error) if isinstance(error, GalleryError) else type(error).__name__
                queue.reject(path, reason)
                result.append({"file": str(path), "rejected": reason})
        return {"enqueued": result}
    if op == "status":
        return {"tasks": queue.list(), "rejected": queue.rejections(), "metadata": queue.metadata()}
    if op == "publish-local":
        from .local_publish import publish_local
        if args.files or args.upload_jobs or not args.job:
            raise GalleryError("请使用 --job 指定一个已核验的任务。")
        return publish_local(queue, work, budget, args.job)
    if op == "disk":
        from .local_publish import candidates
        usage = shutil.disk_usage(work)
        return {"freeBytes": usage.free, "totalBytes": usage.total,
                "localCandidates": local_candidates(queue), "publishCandidates": candidates(queue),
                "oversize": [j for j in queue.list() if j.get("lane") in ("oversize", "multipart") or j["status"] in ("oversize", "multipart")],
                "cleanup": "先核验远端及独立恢复来源，仅明确确认后删除单个下载副本；保留远端原包。"}
    if op == "local":
        if args.files or args.upload_jobs or (args.local_jobs and args.job):
            raise GalleryError("请使用 --job 或 --local-jobs 指定任务 ID。")
        return local_process(queue, budget, work, args.password_file,
                             selected=args.local_jobs or ([args.job] if args.job else None))
    if op == "upload":
        return upload_pending(queue, budget, selected=args.upload_jobs or ([args.job] if args.job else None))
    github = GitHub(budget)
    if op in ("draft-scan", "draft-import-all"):
        if args.files or args.tag or args.size or args.job or args.album or args.upload_jobs:
            raise GalleryError("全量扫描不接受单项筛选条件。")
        return batch_sources(github, work, op == "draft-import-all")
    if op in ("draft-diagnose", "draft-import"):
        cloud = CloudQueue(github)
        jobs = cloud.read()[0]["jobs"]
        if op == "draft-import":
            match = SOURCE_TAG.fullmatch(args.tag or "")
            if not match or not args.size or args.size >= 2**31:
                raise GalleryError("导入须提供规范草稿 Tag 和真实源包字节数。")
            album, digest, _ = match.groups()
            job_id = f"{album}-{digest}"
            if job_id in jobs:
                if jobs[job_id]["size"] != args.size:
                    raise GalleryError("已登记任务大小不一致。")
                github.verify_stage(jobs[job_id]["staging"])
                return {"existing": True, "job": jobs[job_id]}
            candidates = github.stage_candidates(album, digest)
            exact = next(((release, asset) for _, release, asset in candidates
                          if release["tag_name"] == args.tag), None)
            if not exact or not exact[0]["draft"] or not exact[1]:
                raise GalleryError("指定草稿不存在、已公开或缺少 source.7z。")
            release, asset = exact
            github.check_asset(asset, args.size, digest)
            receipt = {"releaseId": release["id"], "assetId": asset["id"], "tag": args.tag,
                       "size": args.size, "sha256": digest, "draft": True}
            return {"existing": False, "job": import_source(cloud, work, album, digest, receipt)}
        references = {j["staging"]["assetId"]: j["id"] for j in jobs.values()}
        release_references = {j["staging"]["releaseId"]: j["id"] for j in jobs.values()}
        rows = []
        for release in github.releases():
            match = SOURCE_TAG.fullmatch(release["tag_name"])
            if not match or (args.album and args.album != match[1]):
                continue
            asset = github.assets(release).get("source.7z") or {}
            rows.append({"tag": release["tag_name"], "draft": release["draft"], "releaseId": release["id"],
                         "assetId": asset.get("id"), "state": asset.get("state", "empty"), "size": asset.get("size"),
                         "digest": asset.get("digest"), "referencedBy": references.get(asset.get("id")),
                         "releaseReferencedBy": release_references.get(release["id"]),
                         "digestMatchesTag": asset.get("digest") == "sha256:" + match[2]})
        return {"drafts": rows}
    if op == "cloud-status":
        remote = refresh_deployments(github)
        # Pull remote completion into the local outbox without losing paths/receipts.
        try:
            with process_lock(queue.path.with_suffix(".worker"), budget, wait=0):
                for job in queue.list():
                    if job["id"] in remote["jobs"]:
                        cloud = remote["jobs"][job["id"]]
                        if (job["size"], job["sha256"]) != (cloud["size"], cloud["sha256"]):
                            continue
                        if (job.get("cloud") != cloud or job.get("status") != cloud["status"]
                                or job.get("staging") != cloud["staging"]):
                            if job.get("staging") != cloud["staging"]:
                                job.pop("remoteVerifiedAt", None)
                            job.update(cloud=cloud, status=cloud["status"], staging=cloud["staging"],
                                       failure=cloud.get("failure"), retryAfter=cloud.get("retryAfter", 0))
                            queue.put(job)
        except GalleryError:
            pass  # The active local writer owns its progress; remote reads remain available.
        repository = {"mainSHA": github.request("git/ref/heads/main")["object"]["sha"]}
        for field, workflow in (("latestCI", "verify.yml"), ("latestPages", "pages.yml")):
            runs = github.request(f"actions/workflows/{workflow}/runs?branch=main&per_page=1")["workflow_runs"]
            repository[field] = {key: runs[0][key] for key in ("id", "head_sha", "status", "conclusion", "html_url")} if runs else None
        remote["repositoryState"] = repository
        return remote
    if op == "retry":
        return retry(queue, github, summary=args.summary)
    if op == "cloud":
        before = CloudQueue(github).read()[0] if args.summary else None
        result = cloud_process(github, work, budget, os.environ.get("GITHUB_RUN_ID", "local-private-review"),
                               private_only=args.private_only, selected=args.job)
        if not args.private_only:
            result = finalize_recorded(github, budget)
        jobs = result["jobs"]
        if args.summary:
            changed = [j for key, j in jobs.items() if before["jobs"].get(key) != j]
            notice(f"本次任务变化：{len(changed)} 项")
            for job in changed:
                notice(f"相册 {job.get('album')}：{job.get('status')} {job.get('failure') or ''}")
            for job in jobs.values():
                if job.get("status") == "failed" and job not in changed and (not args.job or job["id"] == args.job):
                    notice(f"失败相册 {job.get('album')}：{job.get('failure')}")
        if args.job and jobs[args.job]["status"] not in ("completed_private", "done"):
            raise GalleryError("真实验收任务未完成；失败及租约状态已保存在云端队列。")
        if any(j["status"] == "failed" for j in jobs.values() if not args.job or j["id"] == args.job):
            raise GalleryError("队列包含失败任务，请查看持久化失败原因。")
        if not args.private_only and any(d["status"] == "failed" for d in result["deployments"].values()):
            raise GalleryError("存在失败部署；运行编号及实际结论已登记，05可在等待期后重试。")
        if args.summary:
            return {"processed": len(changed)}
        return result
    if op == "finalize":
        return finalize_recorded(github, budget)
    if op in ("pause", "resume"):
        cloud = CloudQueue(github)
        def control(value):
            job = value["jobs"].get(args.job)
            if not job:
                raise GalleryError("找不到云端任务。")
            if job.get("leaseUntil", 0) > time.time() or job["status"] in ("done", "completed_private", "pending_index"):
                raise GalleryError("任务已领取或完成，不能暂停或恢复。")
            job.update(status="paused" if op == "pause" else "queued")
        cloud.change(control)
        if op == "resume":
            dispatch_queue(queue, github)
        return {"job": args.job, "status": "paused" if op == "pause" else "queued"}
    if op in ("cleanup-check", "cleanup"):
        if not args.job:
            raise GalleryError("需要原任务 ID。默认实际下载保留的远端原包以验证独立恢复来源。")
        if op == "cleanup":
            return clean_download(queue, github, args.job, args.recovery, args.confirm)
        return cleanup_check(queue, github, args.job, args.recovery)
    if op == "restore":
        job = next((j for j in queue.list() if j["id"] == args.job), None)
        if not job or not job.get("staging"):
            raise GalleryError("缺少可恢复的远端原包回执。")
        with process_lock(queue.path.with_suffix(".worker"), budget):
            github.download_stage(job["staging"], Path(job["source"]))
            job["restoredAt"] = time.time()
            queue.put(job)
        return {"restored": job["album"], "sha256": job["sha256"], "overwritten": False}
    if op == "deploy-check":
        return deployment_check(github)
    raise GalleryError("未知队列操作。")


def cloud_control(github, mode, target, apply):
    cloud = CloudQueue(github)
    state, sha = cloud.read()
    if not sha:
        raise GalleryError("未找到云端队列。")
    jobs = state["jobs"]
    if mode == "list":
        if apply or target:
            raise GalleryError("list 只读，请留空任务并取消 apply。")
        return {"jobs": [{k: job.get(k) for k in ("id", "status", "attempts", "retryAfter", "leaseUntil")}
                         for job in jobs.values() if job["status"] not in ("done", "completed_private")],
                "deployments": {k: d["status"] for k, d in state["deployments"].items()
                                if d["status"] != "deployed"}}

    result = {"mode": mode, "preview": not apply, "dispatched": False}
    batch = mode == "retry" and target == "all"
    if not batch:
        matches = [key for key, job in jobs.items() if target in (key, job["album"])]
        if len(matches) != 1:
            raise GalleryError("请指定唯一相册编号或完整任务 ID。仅 retry 可显式指定 all。")
        key, = matches
        job = jobs[key]
        jobs = {key: job}

    if mode == "retry":
        if not batch and job["status"] != "failed":
            raise GalleryError("只能重试失败任务。")
        outcomes = []
        _, retried, pending = retry_remote(cloud, jobs, outcomes, {}, set(),
                                           preview=None if apply else state, deployments=batch)
        result.update(retried=retried, deployments=pending, outcomes=outcomes)
        dispatch = bool(retried or pending)
    else:
        before, after = {"pause": ("queued", "paused"), "resume": ("paused", "queued")}[mode]

        def control(value):
            current = value["jobs"].get(key)
            if current != job or current["status"] != before or current.get("leaseUntil", 0) > time.time():
                raise GalleryError("任务已变化、被领取或状态不允许，请刷新列表。")
            current["status"] = after

        if apply:
            cloud.change(control)
        else:
            control(copy.deepcopy(state))
        result.update(job=key, previous=before, status=after, retryAfter=job.get("retryAfter", 0))
        dispatch = mode == "resume"
    if apply and dispatch:
        try:
            github.dispatch("queue.yml")
        except GalleryError as error:
            raise GalleryError("队列已更新，Drain 触发失败，请检查调度或等待定时运行。") from error
        result["dispatched"] = True
    return result
