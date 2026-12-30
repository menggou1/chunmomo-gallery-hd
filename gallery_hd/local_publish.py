"""Publish a verified local-only batch without touching the working tree."""
import logging
import re
import time
from copy import deepcopy
from pathlib import Path

from .catalog import album_revision_sha, asset_name, merge_album, validate_index
from .github import GitHub, NetworkInterrupted, RemoteError
from .queue import CloudQueue, has_cloud_receipt, source_lane
from .release import GitHubRelease, ReleaseInterrupted, publish, verify_catalog
from .storage import GalleryError, process_lock, read_json


class PublishingGitHub(GitHub):
    def request(self, endpoint, method="GET", *args, **kwargs):
        # Only repeat reads. A lost response to a write requires reconciliation.
        for attempt in range(3):
            try:
                return super().request(endpoint, method, *args, **kwargs)
            except NetworkInterrupted:
                if method != "GET" or attempt == 2:
                    raise
                logging.warning("GitHub 查询中断，第 %s 次重试。", attempt + 1)
                time.sleep(self.budget.timeout(5 * (attempt + 1)))


def candidates(queue):
    return [j for j in queue.list()
            if j["status"] == "prepared" and j.get("prepared") and not has_cloud_receipt(j)
            and j.get("lane") in ("oversize", "multipart") and source_lane(j) == j["lane"]
            and j.get("publication", {}).get("phase") != "deployed"]


def head(github):
    return github.request("git/ref/heads/main")["object"]["sha"]


def check_writers(github, album):
    jobs = CloudQueue(github).read()[0]["jobs"]
    if any(j["album"] == album for j in jobs.values()):
        raise GalleryError("云端已有同编号任务，保留本地结果并停止。")
    for state in ("in_progress", "queued", "waiting", "pending"):
        runs = github.request(f"actions/runs?status={state}&per_page=100")
        if runs["total_count"] > len(runs["workflow_runs"]) or any(
                r["path"].split("@")[0].endswith(("/queue.yml", "/ingest.yml", "/import-draft.yml",
                                                 "/repair-metadata.yml", "/repair-overlays.yml"))
                for r in runs["workflow_runs"]):
            raise GalleryError("云端有写入任务，请待结束后从菜单 06 续传。")


def merge_verified(github, album):
    for attempt in range(3):
        check_writers(github, album["id"])
        parent = head(github)
        index, _ = github.get_file("catalog/index.json", parent)
        validate_index(index)
        current = next((a for a in index["albums"] if a["id"] == album["id"]), None)
        if current:
            if album_revision_sha(current) != album_revision_sha(album):
                raise GalleryError("最新 main 已有不同内容的同编号相册，停止覆盖。")
            return parent
        merged = merge_album(index, album)
        validate_index(merged)
        try:
            return github.commit_index(merged, parent, message=f"Publish verified local album {album['id']}")
        except RemoteError as error:
            if error.code not in (409, 422) or attempt == 2:
                raise


def await_workflow(github, workflow, commit):
    budget = github.budget
    budget.progress.phase("等待工作流", f"{workflow} · {commit[:10]}")
    dispatched = False
    previous = None
    first = True
    last_status = None
    while True:
        if head(github) != commit:
            raise GalleryError("main 已更新，请从菜单 06 重跑以核对最新提交。")
        runs = github.request(f"actions/workflows/{workflow}/runs?branch=main&head_sha={commit}&per_page=20")
        run = next((r for r in runs["workflow_runs"] if r["head_sha"] == commit
                    and r["event"] in ("push", "workflow_dispatch")), None)
        if run and last_status != (run["id"], run["status"]):
            last_status = run["id"], run["status"]
            budget.progress.phase(f"{workflow} · {run['status']}", run["html_url"])
        if run and run["status"] == "completed" and run["conclusion"] == "success":
            return run["html_url"]
        if not run and first and workflow == "verify.yml":
            first = False
            time.sleep(budget.timeout(20))
            continue
        first = False
        if not run or run["status"] == "completed":
            if not dispatched:
                github.dispatch(workflow)
                dispatched = True
                previous = run["id"] if run else None
            elif run and run["id"] != previous:
                raise GalleryError(f"工作流未通过，请检查 {run['html_url']} 后续跑。")
        time.sleep(budget.timeout(25))


def read_candidate(candidate, local, tag):
    verified = read_json(candidate)
    validate_index(verified)
    if len(verified["albums"]) != 1:
        raise GalleryError("候选索引必须只含当前相册。")
    public = verified["albums"][0]
    normalized = deepcopy(public)
    for photo in normalized["photos"]:
        for asset in photo["variants"].values():
            if asset["url"].split("/")[-2] != tag:
                raise GalleryError("候选引用了不同 Release。")
            asset["url"] = "assets/" + asset_name(asset)
    if album_revision_sha(normalized) != album_revision_sha(local["albums"][0]):
        raise GalleryError("候选与本地回执不一致，停止提交。")
    return verified


def publish_local(queue, work, budget, job_id):
    for attempt in range(3):
        try:
            return _publish_once(queue, work, budget, job_id)
        except GalleryError as error:
            transient = (isinstance(error, RemoteError) and error.code in (408, 500, 502, 503, 504))
            if not transient and not isinstance(error, (NetworkInterrupted, ReleaseInterrupted)):
                raise
            if attempt == 2:
                raise
            logging.warning("第 %s 次发布中断：%s，等待后重新核对本地及远端状态。", attempt + 1, error)
            time.sleep(budget.timeout(30 * (attempt + 1)))


def _publish_once(queue, work, budget, job_id):
    if not job_id:
        raise GalleryError("请选择一个已核验的完整任务 ID。")
    with process_lock(queue.path.with_suffix(".worker"), budget):
        job = next((j for j in candidates(queue) if j["id"] == job_id), None)
        if not job:
            raise GalleryError("所选任务不可发布或已经上线，请刷新列表。")
        album = job["album"]
        batch = Path(job["prepared"]).resolve()
        if (job_id != album + "-" + job["sha256"] or batch != (work / job_id / album).resolve()
                or not batch.is_relative_to(work.resolve())):
            raise GalleryError("任务与工作目录不一致，停止发布。")
        state = read_json(batch / "state.json")
        tag = state.get("release") or f"album-{album}-hd-v1"
        if not re.fullmatch(f"album-{re.escape(album)}-hd-v[1-9][0-9]*", tag):
            raise GalleryError("原发布标签与编号不符。")
        candidate = batch.parent / f"candidate{album}.json"
        local = read_json(batch / "prepared/index.json")
        validate_index(local, local=True)
        if (len(local["albums"]) != 1 or local["albums"][0]["id"] != album
                or not state.get("prepared") or state.get("batch") != album
                or sum(len(p["variants"]) for p in local["albums"][0]["photos"]) != job["assets"]):
            raise GalleryError("本地回执与任务编号不符。")
        github = PublishingGitHub(budget)
        check_writers(github, album)
        if state.get("phase") != "indexed":
            current, _ = github.get_file("catalog/index.json", head(github))
            if any(a["id"] == album for a in current["albums"]):
                raise GalleryError("同编号相册已存在，停止新建发布。")
        def save(phase, **fields):
            queue.patch_fields(job_id, {"publication": dict(phase=phase, release=tag, **fields)},
                               expected_source=job["source"])

        if state.get("phase") == "indexed" and candidate.exists() and state.get("release") == tag:
            verified = read_candidate(candidate, local, tag)
            verify_catalog(verified, budget)
        else:
            save("uploading")
            if not state.get("release"):
                github.ensure_release(tag, draft=False, title=local["albums"][0]["title"])
            release = GitHubRelease(tag, budget, recovery=batch.parent / "recovery")
            verified = publish(batch, candidate, release, budget)
        if len(verified["albums"]) != 1 or verified["albums"][0]["id"] != album:
            raise GalleryError("独立候选包含无关相册，停止提交。")
        save("verified")
        budget.progress.phase("核对云端写入任务并提交最新 main 索引", album)
        commit = merge_verified(github, verified["albums"][0])
        save("indexed", commit=commit)
        verify = await_workflow(github, "verify.yml", commit)
        save("deploying", commit=commit, verify=verify)
        pages = await_workflow(github, "pages.yml", commit)
        save("deployed", commit=commit, verify=verify, pages=pages)
        return {"album": album, "release": tag, "commit": commit, "verify": verify, "pages": pages}
