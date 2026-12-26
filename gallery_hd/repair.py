"""Scan published albums for redundant overlaid copies using Release previews."""
import argparse
import json
import tempfile
from pathlib import Path

from .adjacent import compare, dotted_pair, title_count
from .catalog import INDEX, validate_index
from .download import fetch_url
from .exclusions import DEFAULT_RULES, Exclusions, fingerprint
from .storage import Budget, GIB, GalleryError, read_json, write_json


def scan_album(album, filters, directory, budget):
    photos = [photo for photo in album["photos"] if photo.get("mediaType") != "video"]
    expected = title_count(album["title"])
    result = {"album": album["id"], "expected": expected, "indexed": len(photos)}
    if expected is None or len(photos) != expected + 1:
        return {**result, "status": "count_not_eligible"}
    pairs = [(first, second) for first, second in zip(photos, photos[1:])
             if dotted_pair(first["name"], second["name"])]
    if len(pairs) != 1:
        return {**result, "status": "no_unique_named_pair", "pairs": len(pairs)}
    first, second = pairs[0]
    first_sha = first.get("sourceSHA256", first["variants"]["original"]["sha256"])
    second_sha = second.get("sourceSHA256", second["variants"]["original"]["sha256"])
    if first_sha == second_sha or any(sha in filters.decisions for sha in (first_sha, second_sha)):
        return {**result, "status": "manual_or_identical", "position": first["position"]}
    snapshots = []
    try:
        with tempfile.TemporaryDirectory(dir=directory) as temporary:
            for number, photo in enumerate((first, second), 1):
                asset = photo["variants"]["preview"]
                path = Path(temporary) / f"{number}.webp"
                budget.check(asset["bytes"])
                fetch_url(asset["url"], path, asset["sha256"], budget)
                if path.stat().st_size != asset["bytes"]:
                    raise GalleryError("发布预览大小与索引不符。")
                feature = fingerprint(path, budget, snapshots)
                if filters.match(feature)["action"] != "keep":
                    return {**result, "status": "preview_requires_review"}
            evidence = compare(snapshots[0], snapshots[1], first["name"], second["name"])
    finally:
        for snapshot in snapshots:
            snapshot.close()
    result.update(first=first["position"], second=second["position"],
                  firstName=first["name"], secondName=second["name"], evidence=evidence)
    if not evidence or not evidence["likelyOverlayOnFirst"]:
        return {**result, "status": "image_not_corroborated"}
    existing = filters.config.get("hiddenOriginals", {}).get(album["id"])
    if existing == first_sha:
        return {**result, "status": "already_hidden", "originalSHA256": first_sha}
    if existing and any(photo.get("sourceSHA256", photo["variants"]["original"]["sha256"]) == existing for photo in photos):
        return {**result, "status": "conflicting_hidden_rule"}
    return {**result, "status": "candidate", "originalSHA256": first_sha}


def run(index_path, selection, apply, report):
    if report.exists():
        raise GalleryError("报告路径已存在，请换新路径。")
    if apply and index_path.resolve() != INDEX.resolve():
        raise GalleryError("应用模式须使用当前仓库索引。")
    index = read_json(index_path)
    validate_index(index)
    filters = Exclusions()
    albums = {album["id"]: album for album in index["albums"]}
    requested = list(albums) if selection == "all" else list(dict.fromkeys(
        item.strip() for item in selection.split(",") if item.strip()))
    if not requested or any(item not in albums for item in requested):
        raise GalleryError("相册选择为空或包含索引中不存在的编号。")
    rows = []
    with tempfile.TemporaryDirectory() as temporary:
        budget = Budget(Path(temporary), 2 * GIB, 1800)
        try:
            for album in requested:
                rows.append(scan_album(albums[album], filters, Path(temporary), budget))
        except GalleryError as error:
            rows.append({"album": album, "status": "failed", "reason": str(error)})
            write_json(report, {"completed": False, "applied": False, "albums": rows})
            raise
    candidates = [row for row in rows if row["status"] == "candidate"]
    if apply and candidates:
        if read_json(index_path) != index or Exclusions().config != filters.config:
            raise GalleryError("扫描期间索引或规则发生变化，请重新扫描。")
        hidden = filters.config.setdefault("hiddenOriginals", {})
        for row in candidates:
            hidden[row["album"]] = row["originalSHA256"]
        write_json(DEFAULT_RULES, filters.config)
    result = {"completed": True, "applied": bool(apply and candidates), "albums": rows}
    write_json(report, result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--albums", required=True, help="逗号分隔的相册编号，或 all")
    parser.add_argument("--index", type=Path, default=INDEX)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--apply", action="store_true", help="更新本地展示规则")
    args = parser.parse_args()
    try:
        print(json.dumps(run(args.index, args.albums, args.apply, args.report), ensure_ascii=False, indent=2))
    except GalleryError as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
