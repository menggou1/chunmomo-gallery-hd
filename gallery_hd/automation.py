import os
import shutil
import time

from .github import GitHub
from .queue import (CloudQueue, LocalQueue, clean_download, cleanup_check, cloud_process, dispatch_queue, finalize_recorded,
                    local_process, refresh_deployments, retry, upload_pending)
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
        time.sleep(15)


def run_queue(args, work, budget):
    queue = LocalQueue(args.database) if args.database else LocalQueue()
    op = args.operation
    if op == "add":
        if not args.files:
            raise GalleryError("请选择一个或多个原始压缩包。")
        result = []
        for path in args.files:
            try:
                result.append(queue.enqueue(path, budget, args.album, args.confirm_identity))
            except (GalleryError, OSError) as error:
                reason = str(error) if isinstance(error, GalleryError) else type(error).__name__
                queue.reject(path, reason)
                result.append({"file": str(path), "rejected": reason})
        return {"enqueued": result}
    if op == "status":
        return {"tasks": queue.list(), "rejected": queue.rejections(), "metadata": queue.metadata()}
    if op == "disk":
        usage = shutil.disk_usage(work)
        return {"freeBytes": usage.free, "totalBytes": usage.total,
                "oversize": [j for j in queue.list() if j.get("lane") in ("oversize", "multipart") or j["status"] in ("oversize", "multipart")],
                "cleanup": "先核验远端及独立恢复来源，仅明确确认后删除单个下载副本；保留远端原包。"}
    if op == "local":
        return local_process(queue, budget, work, args.password_file)
    if op == "upload":
        return upload_pending(queue, budget)
    github = GitHub(budget)
    if op == "cloud-status":
        remote = refresh_deployments(github)
        # Pull remote completion into the local outbox without losing paths/receipts.
        try:
            with process_lock(queue.path.with_suffix(".worker")):
                for job in queue.list():
                    if job["id"] in remote["jobs"]:
                        cloud = remote["jobs"][job["id"]]
                        if job.get("cloud") != cloud or job.get("status") != cloud["status"]:
                            job["cloud"] = cloud
                            job["status"] = cloud["status"]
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
            print(f"本次任务变化：{len(changed)} 项", flush=True)
            for job in changed:
                print(f"相册 {job.get('album')}：{job.get('status')} {job.get('failure') or ''}", flush=True)
            for job in jobs.values():
                if job.get("status") == "failed" and job not in changed and (not args.job or job["id"] == args.job):
                    print(f"失败相册 {job.get('album')}：{job.get('failure')}", flush=True)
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
        from pathlib import Path
        from .permissions import decide
        job = next((j for j in queue.list() if j["id"] == args.job), None)
        if not job or not job.get("staging"):
            raise GalleryError("缺少可恢复的远端原包回执。")
        decide(job["album"], job["label"], "stage")
        with process_lock(queue.path.with_suffix(".worker")):
            github.download_stage(job["staging"], Path(job["source"]))
            job["restoredAt"] = time.time()
            queue.put(job)
        return {"restored": job["album"], "sha256": job["sha256"], "overwritten": False}
    if op == "deploy-check":
        return deployment_check(github)
    raise GalleryError("未知队列操作。")
