"""Exercise real GitHub queue CAS with the actual 001 task metadata."""
import argparse
import time
from pathlib import Path

from gallery_hd.github import GitHub, RemoteError
from gallery_hd.permissions import decide
from gallery_hd.queue import BRANCH, QUEUE_FILE, CloudQueue, LocalQueue
from gallery_hd.storage import GIB, Budget, GalleryError, write_json


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("--report", required=True, type=Path)
    args = cli.parse_args()
    if args.report.exists():
        raise GalleryError("报告已存在，请换新路径。")
    job = next(j for j in LocalQueue().list() if j["album"] == "001")
    decide(job["album"], job["label"], "stage")
    github = GitHub(Budget(Path("work"), GIB, 120))
    cloud = CloudQueue(github)
    def begin(value):
        value["queueCASProbe"] = {"album": job["album"], "sourceSHA256": job["sha256"],
                                  "startedAt": time.time()}
    cloud.change(begin)
    original, stale_sha = github.get_file(QUEUE_FILE, BRANCH)
    def concurrent(value):
        value["queueCASProbe"]["firstWriterCommittedAt"] = time.time()
    cloud.change(concurrent)
    try:
        github.put_file(QUEUE_FILE, original, BRANCH, stale_sha)
    except RemoteError as error:
        if error.code != 409:
            raise
        status = error.code
    else:
        raise AssertionError("stale writer unexpectedly succeeded")
    def recover(value):
        value["queueCASProbe"].update(staleWriterHTTP=status, recoveredAt=time.time())
    final = cloud.change(recover)
    assert "firstWriterCommittedAt" in final["queueCASProbe"]
    report = {"realGitHubAPI": True, "sourceAlbum": "001", "sourceSHA256": job["sha256"],
              "staleWriterHTTP": status, "firstWriterRetained": True, "CASRecovery": True,
              "branch": BRANCH, "resourcePublished": False}
    write_json(args.report, report)
    print(report)


if __name__ == "__main__":
    main()
