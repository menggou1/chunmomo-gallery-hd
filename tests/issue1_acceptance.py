"""Read-only GitHub acceptance using real persisted source receipts and a copied queue."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import sqlite3
import time
import uuid
from pathlib import Path

from gallery_hd.github import GitHub, StageMismatch
from gallery_hd.queue import CloudQueue, LocalQueue, upload_pending
from gallery_hd.storage import Budget, GIB, GalleryError, write_json


def run(database, work):
    work.mkdir(parents=True, exist_ok=False)
    copied = work / "queue.sqlite3"
    with sqlite3.connect(database) as source, sqlite3.connect(copied) as target:
        source.backup(target)
    queue = LocalQueue(copied)
    budget = Budget(work, 4 * GIB, 900)
    github = GitHub(budget)
    remote = CloudQueue(github).read()[0]["jobs"]
    local = {job["album"]: job for job in queue.list() if job["album"] in ("005", "007", "008")}
    assert set(local) == {"005", "007", "008"}, "Missing real historical tasks"
    complete = local["005"]
    assert remote[complete["id"]]["status"] == "done"
    for album in ("007", "008"):
        assert remote[local[album]["id"]]["status"] == "paused"

    preferred = github.stage(None, "005", complete["size"], complete["sha256"], None,
                             receipt=remote[complete["id"]]["staging"])
    historical = github.stage(None, "005", complete["size"], complete["sha256"], None)
    assert preferred == remote[complete["id"]]["staging"]
    assert github.stage(None, "005", complete["size"], complete["sha256"], None) == historical
    # The real abandoned 005 starter must never be mistaken for a complete source.
    starter = next((release, asset) for _, release, asset in github.stage_candidates("005", complete["sha256"])
                   if asset and asset["state"] == "starter")
    abandoned = {"releaseId": starter[0]["id"], "assetId": starter[1]["id"],
                 "tag": starter[0]["tag_name"], "draft": True,
                 "size": complete["size"], "sha256": complete["sha256"]}
    try:
        github.verify_stage(abandoned)
    except StageMismatch:
        pass
    else:
        raise AssertionError("Abandoned starter was accepted")
    assert github.stage(None, "005", complete["size"], complete["sha256"], None,
                        receipt=abandoned) == historical

    # Concurrent registration checks on a real, already registered identity.
    # No source is transferred and neither call creates a new claim.
    def check_registered(_):
        client = GitHub(Budget(work, GIB, 900))
        return CloudQueue(client).reserve_source(complete["id"], uuid.uuid4().hex)
    with ThreadPoolExecutor(max_workers=2) as executor:
        concurrent = list(executor.map(check_registered, range(2)))
    assert concurrent == [remote[complete["id"]], remote[complete["id"]]]
    # Inject stale local status only into the copied real database; HTTP is real.
    for job in local.values():
        job.update(status="failed", retryAfter=0)
        queue.put(job)
    before = {job["id"]: job for job in queue.list()}
    selected = [local["007"]["id"], local["008"]["id"]]
    result = upload_pending(queue, budget, selected=selected, dispatch_after=False)
    assert len(result["outcomes"]) == 2
    assert all(row["action"] == "registered" and row["status"] == "paused" for row in result["outcomes"])
    after = {job["id"]: job for job in queue.list()}
    assert all(after[key] == value for key, value in before.items() if key not in selected)
    result_done = upload_pending(queue, budget, selected=[complete["id"]], dispatch_after=False)
    assert result_done["outcomes"] == [{"album": "005", "action": "registered", "status": "done"}]
    assert next(job for job in queue.list() if job["id"] == complete["id"])["staging"] == preferred
    # Expired transfer budget must leave an unclaimed real task untouched.
    queue.patch_fields(complete["id"], {"status": "registered"})
    before = queue.list()
    expired = Budget(work, GIB, 1)
    expired.deadline = time.monotonic() - 1
    expired_result = upload_pending(queue, expired, selected=[complete["id"]], dispatch_after=False)
    assert queue.list() == before
    assert expired_result["outcomes"][0]["action"] == "deferred"
    return {"passed": True, "preferredAssetId": preferred["assetId"],
            "historicalAssetId": historical["assetId"], "starterAssetId": abandoned["assetId"],
            "concurrentRegisteredReuse": True, "selected": result["outcomes"],
            "completed": result_done["outcomes"], "expired": expired_result["outcomes"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", required=True, type=Path)
    parser.add_argument("--work", required=True, type=Path)
    args = parser.parse_args()
    if args.work.exists():
        parser.error("报告目录已存在，请换新目录。")
    try:
        result = run(args.database.resolve(), args.work.resolve())
    except (GalleryError, OSError, AssertionError) as error:
        result = {"passed": False, "reason": str(error)}
        if args.work.is_dir():
            write_json(args.work / "failure.json", result)
        raise
    write_json(args.work / "report.json", result)
    print(result)


if __name__ == "__main__":
    main()
