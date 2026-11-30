"""Real 001 acceptance only. Never create replacement archives or fake responses."""
import argparse
import hashlib
import json
from pathlib import Path

from gallery_hd.archives import MAGIC, prefix
from gallery_hd.catalog import empty_index, merge_album, validate_index
from gallery_hd.permissions import audit, decide
from gallery_hd.processor import password_value, prepare, verify_prepared
from gallery_hd.queue import LocalQueue, local_process
from gallery_hd.storage import GIB, Budget, GalleryError, file_digest, read_json, write_json


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("--source-root", required=True, type=Path)
    cli.add_argument("--output", required=True, type=Path)
    args = cli.parse_args()
    root, output = args.source_root.resolve(), args.output.resolve()
    if output.exists() or output.is_relative_to(root):
        raise GalleryError("验收输出须为源目录之外的新目录。")
    output.mkdir(parents=True)
    outer = root / "001.gz"
    inner = root / "001/001/001.7z.001"
    images = root / "001/001"
    password_file = root / "解压码.txt"
    if not outer.is_file() or not inner.is_file() or not password_file.is_file():
        raise GalleryError("缺少真实001外包、首卷或密码文件，待验收。")
    budget = lambda: Budget(output, 8 * GIB, 3600)
    original_digest = file_digest(outer, budget())
    assert prefix(outer, 6) == MAGIC
    queue_path = output / "queue.sqlite3"
    queue = LocalQueue(queue_path)
    first = queue.enqueue(outer, budget())
    assert not first["duplicate"]
    assert LocalQueue(queue_path).enqueue(outer, budget())["duplicate"]
    # Cause a real resource-budget failure, then recover from persisted state.
    try:
        local_process(queue, Budget(output, 32, 60), output / "processed", password_file)
    except GalleryError:
        pass
    else:
        raise AssertionError("expected actual archive budget failure")
    failed = LocalQueue(queue_path).list()[0]
    assert failed["status"] == "failed" and failed["failure"]
    write_json(output / "failed-attempt.json", {"status": failed["status"], "failure": failed["failure"]})
    local_process(LocalQueue(queue_path), budget(), output / "processed", password_file)
    restored = LocalQueue(queue_path).list()[0]
    assert restored["status"] == "prepared" and restored["attempts"] == 2
    first_index, assets = verify_prepared(Path(restored["prepared"]), budget())
    manifests = [first_index["albums"][0]["photos"]]
    for name, source in (("inner", inner), ("directory", images)):
        batch = output / name / "001"
        index = prepare(source, batch, "001", None, "public", password_value(password_file), budget(), 3)
        assert verify_prepared(batch, budget())[0] == index
        manifests.append(index["albums"][0]["photos"])
    assert manifests[0] == manifests[1] == manifests[2]
    assert file_digest(outer, budget()) == original_digest
    report = read_json(Path(restored["prepared"]) / "filter-report.json")
    assert (report["scanned"], report["excluded"], report["review"], report["kept"]) == (48, 1, 0, 47)
    album = first_index["albums"][0]
    assert album["source"] == {"label": "public", "kind": "7z"}
    assert album["title"] == "蠢沫沫 - NO.001 8.6死库水[47P-482.9M]"
    assert len(assets) == 141
    for photo in album["photos"]:
        source = next(p for p in images.rglob("*") if p.is_file() and p.name == Path(photo["name"]).name)
        original = photo["variants"]["original"]
        assert file_digest(source) == (original["bytes"], original["sha256"])
    # This candidate remains private and retains local URLs. No fabricated public receipts.
    candidate = merge_album(empty_index(), album)
    validate_index(candidate, local=True)
    merged = merge_album(candidate, album)
    assert merged == candidate
    write_json(output / "private-candidate.json", candidate)
    write_json(output / "private-merged.json", merged)
    assert not audit(candidate)[0]["publishAllowed"]
    result = {"realOriginal": True, "sourceSize": original_digest[0], "sourceSHA256": original_digest[1],
              "sourceKind": "7z", "equivalentInputs": ["outer", "original_split", "original_directory"],
              "photos": 47, "assets": 141, "filter": {k: report[k] for k in ("scanned", "excluded", "review", "kept")},
              "title": album["title"], "sourceLabel": "public", "originalsSHA256Verified": 47,
              "manifestSHA256": hashlib.sha256(json.dumps(album["photos"], sort_keys=True,
                                                separators=(",", ":")).encode()).hexdigest(),
              "queueRestart": True, "duplicateDetected": True, "actualFailureRecovered": True,
              "privateCandidateMerged": True, "publicAcceptance": "pending_permission"}
    write_json(output / "result.json", result)
    print(result)


if __name__ == "__main__":
    main()
