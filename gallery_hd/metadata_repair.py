"""Repair public gallery revisions from verified Release attachments."""
import copy
import logging
import re
import shutil
import tempfile
import time
from pathlib import Path
from urllib.parse import quote

from . import sanitize
from .catalog import ROOT, empty_index, album_revision_sha, asset_name, merge_album, source_identity, validate_index
from .download import DownloadInterrupted, fetch_url
from .github import GitHub, RemoteError
from .processor import find_images, record_state, verify_prepared
from .queue import source_digest
from .release import GitHubRelease, ReleaseRateLimit, UploadInterrupted, verified_url, verify_catalog
from .storage import GalleryError, exclusive, file_digest, read_json, regular_file, write_json


def rate_limited(operation, budget):
    for attempt in range(3):
        try:
            return operation()
        except (RemoteError, ReleaseRateLimit) as error:
            if not error.delay or attempt == 2 or time.monotonic() + error.delay >= budget.deadline:
                raise
            logging.warning("GitHub 限流，等待 %s 秒后继续。", error.delay)
            time.sleep(error.delay)


def selection(index, albums):
    available = {album["id"]: album for album in index["albums"]}
    ids = list(available) if albums == "all" else list(dict.fromkeys(x.strip() for x in albums.split(",")))
    if not ids or any(name not in available for name in ids):
        raise GalleryError("请选择当前索引中存在的相册编号。")
    return [available[name] for name in ids]


def slots(album):
    for photo in album["photos"]:
        for kind, asset in photo["variants"].items():
            extension = asset_name(asset).rsplit(".", 1)[-1]
            name = f'{photo["position"]:03d}-{kind}.{extension}'
            yield photo, kind, asset, name


def download_asset(asset, path, budget):
    expected = asset["bytes"], asset["sha256"]
    if not path.exists():
        for attempt in range(3):
            try:
                rate_limited(lambda: fetch_url(asset["url"], path, asset["sha256"], budget,
                                               expected_size=asset["bytes"]), budget)
                break
            except DownloadInterrupted as error:
                logging.warning("%s 第 %d 次下载中断：%s", path.name, attempt + 1, error)
                delay = 2 ** attempt
                if attempt == 2 or time.monotonic() + delay >= budget.deadline:
                    raise
                time.sleep(delay)
    elif not regular_file(path) or file_digest(path, budget) != expected:
        raise GalleryError(f"已有附件 {path.name} 与正式索引不同，保留文件并停止。")


def scan_album(album, report_path, work, budget, policy):
    base = album_revision_sha(album)
    old = read_json(report_path) if report_path.exists() else {}
    same_revision = old.get("base") == base and old.get("policy") == policy
    if same_revision and old.get("completed"):
        return old
    report = {"album": album["id"], "base": base, "policy": policy, "completed": False,
              "sourceArchive": {"status": "not_checked"}, "records": []}
    previous = {(row["photo"], row["variant"]): row for row in old["records"]} if same_revision else {}
    # Some older Releases have no API digest. Every attachment must still
    # match the official index SHA-256 during the actual download.
    rate_limited(lambda: verify_catalog(merge_album(empty_index(), album), budget,
                                        allow_missing_digest=True), budget)
    try:
        with tempfile.TemporaryDirectory(dir=work) as directory:
            for photo, kind, asset, name in slots(album):
                row = previous.get((photo["id"], kind))
                if row and all(row[key] == asset[key] for key in ("url", "bytes", "sha256")):
                    report["records"].append(row)
                    continue
                path = Path(directory) / name
                download_asset(asset, path, budget)
                row = {"photo": photo["id"], "variant": kind, **asset}
                if kind == "original" and photo.get("mediaType") != "video":
                    row.update(sanitize.scan(path, budget))
                report["records"].append(row)
                write_json(report_path, report)
                path.unlink()
        report["completed"] = True
        return report
    finally:
        write_json(report_path, report)


def scan_catalog(index, albums, report_path, work, budget):
    with exclusive(work / ".metadata-repair.lock"):
        if report_path.exists():
            raise GalleryError("报告已存在，请使用新路径；可复用同一个工作目录恢复已完成相册。")
        validate_index(index)
        policy = file_digest(Path(sanitize.__file__), budget)[1]
        requested = selection(index, albums)
        reports = []
        try:
            for album in requested:
                reports.append(scan_album(album, work / "scans" / f'{album["id"]}.json', work, budget, policy))
        finally:
            write_json(report_path, {"completed": len(reports) == len(requested), "albums": reports})
        return {"completed": True, "scanned": sum(len(report["records"]) for report in reports),
                "matched": sum(bool(row.get("changes")) for report in reports for row in report["records"]),
                "review": sum(bool(row.get("review")) for report in reports for row in report["records"])}


def verify_source(album, archive, expected, password, work, budget):
    if not regular_file(archive) or source_digest(archive, budget) != expected:
        raise GalleryError("原包大小或 SHA-256 与提供的凭据不一致。")
    with tempfile.TemporaryDirectory(dir=work) as directory:
        entries = find_images(archive, Path(directory), password, budget, 3, include_video=True)
        indexed = {photo["name"]: photo for photo in album["photos"]}
        verified = set()
        for parts, path, _ in entries:
            name = "/".join(parts)
            if name in indexed:
                photo = indexed[name]
                original = photo["variants"]["original"]
                size = photo.get("sourceBytes", photo.get("historicalMetadata", {}).get("bytes", original["bytes"]))
                if file_digest(path, budget) != (size, source_identity(photo)):
                    raise GalleryError(f"原包内媒体大小或 SHA-256 与历史索引不一致：{name}")
                verified.add(name)
        if verified != indexed.keys() or source_digest(archive, budget) != expected:
            raise GalleryError("原包未覆盖历史索引媒体，或在核验期间变化。")
    return {"status": "verified", "bytes": expected[0], "sha256": expected[1]}


def prepare_album(album, report, batch, budget, *, source=None, password=None):
    base = album_revision_sha(album)
    if not report.get("completed") or base != report.get("base"):
        raise GalleryError("报告未完成，或目标相册已经变化，请重新扫描。")
    records = {(row["photo"], row["variant"]): row for row in report["records"]}
    if len(records) != len(report["records"]) or len(records) != len(album["photos"]) * 3:
        raise GalleryError("扫描报告未覆盖完整相册。")
    if any(records.get((photo["id"], kind), {}).get(key) != asset[key]
           for photo, kind, asset, _ in slots(album) for key in ("bytes", "sha256", "url")):
        raise GalleryError("扫描报告的附件与当前索引不同。")
    image_keys = {(photo["id"], "original") for photo in album["photos"] if photo.get("mediaType") != "video"}
    if any(records[key]["review"] for key in image_keys):
        raise GalleryError("相册包含需人工复核的图片元数据。")
    hits = sum(bool(records[key]["changes"]) for key in image_keys)
    if not hits:
        return {"status": "no_hits", "matched": 0, "sourceArchive": {"status": "not_checked"}}
    batch.mkdir(parents=True, exist_ok=True)
    with exclusive(batch / ".lock"):
        historical = batch / "historical-attachments"
        manifest = historical / "album.json"
        if manifest.exists() and album_revision_sha(read_json(manifest)) != base:
            raise GalleryError("已有历史附件对应其他相册基线，请使用新的工作目录。")
        if (batch / "prepared").exists():
            state = read_json(batch / "state.json")
            if state.get("repairBase") != base or state.get("scanPolicy") != report["policy"]:
                raise GalleryError("已有修复批次对应其他基线或净化版本，请使用新的工作目录。")
        if source:
            archive, expected = source
            if archive.resolve().is_relative_to(batch.resolve()):
                raise GalleryError("原包须保存在独立于修复批次的目录。")
            integrity = verify_source(album, archive, expected, password, batch, budget)
        else:
            integrity = {"status": "unavailable"}
        # Keep baseline bytes separate from all files ExifTool can write.
        if not manifest.exists():
            write_json(manifest, album)
        for _, _, asset, name in slots(album):
            download_asset(asset, historical / name, budget)
        if (batch / "prepared").exists():
            verify_prepared(batch, budget)
        else:
            updated = copy.deepcopy(album)
            updated.pop("metadataRepairRecovery", None)
            updated.update(position=1, metadataRepairBaseSHA256=base)
            with tempfile.TemporaryDirectory(dir=batch) as directory:
                prepared = Path(directory) / "prepared"
                assets = prepared / "assets"
                assets.mkdir(parents=True)
                for photo, kind, asset, name in slots(updated):
                    path = assets / name
                    baseline = historical / name
                    budget.check(asset["bytes"])
                    shutil.copyfile(baseline, path)
                    budget.consume(asset["bytes"])
                    key = (photo["id"], kind)
                    if key in image_keys:
                        row = records[key]
                        if row["changes"]:
                            if "historicalMetadata" in photo:
                                raise GalleryError("历史净化附件再次命中，需人工复核。")
                            metadata = sanitize.sanitize(path, budget)
                            if metadata["removed"] != row["changes"]:
                                raise GalleryError("实际净化命中与扫描报告不同。")
                        else:
                            scanned = sanitize.scan(path, budget)
                            if scanned["changes"] or scanned["review"]:
                                raise GalleryError("无命中回执与实际附件不同。")
                        if "historicalMetadata" not in photo:
                            photo["historicalMetadata"] = {"bytes": asset["bytes"], "sha256": asset["sha256"],
                                                           "removed": row["changes"]}
                        asset["bytes"], asset["sha256"] = file_digest(path, budget)
                    asset["url"] = f"assets/{name}"
                candidate = {"schemaVersion": 1, "albums": [updated]}
                validate_index(candidate, local=True)
                write_json(prepared / "index.json", candidate)
                record_state(batch, "processing", batch=album["id"], metadataRepair=True,
                             repairBase=base, scanPolicy=report["policy"])
                prepared.rename(batch / "prepared")
            verify_prepared(batch, budget)
        result = {"status": "prepared", "matched": hits, "sourceArchive": integrity,
                  "baselineAssets": len(records), "base": base}
        record_state(batch, prepared=True, **result)
        return result


def prepare_repair(index, report, album_id, batch, budget, **kwargs):
    validate_index(index)
    album, = selection(index, album_id)
    matching = [entry for entry in report["albums"] if entry["album"] == album_id]
    if len(matching) != 1:
        raise GalleryError("报告没有该相册的完整扫描结果。")
    return prepare_album(album, matching[0], batch, budget, **kwargs)


def main_catalog(github, budget):
    parent = rate_limited(lambda: github.request("git/ref/heads/main"), budget)["object"]["sha"]
    index, _ = rate_limited(lambda: github.get_file("catalog/index.json", parent), budget)
    validate_index(index)
    return parent, index


def matching_source(github, releases, album_id, directory, budget, source_tag):
    pattern = re.compile(r"source-" + re.escape(album_id) + r"-([0-9a-f]{64})(?:-retry-[1-9][0-9]*)?")
    sources = {}
    for release in releases:
        match = pattern.fullmatch(release["tag_name"])
        if not release["draft"] or not match or (source_tag and release["tag_name"] != source_tag):
            continue
        try:
            asset = rate_limited(lambda: github.assets(release), budget).get("source.7z")
        except RemoteError as error:
            if error.code != 404 or source_tag:
                raise
            continue
        if not asset or (asset.get("state"), asset.get("size")) == ("starter", 0):
            continue
        digest = match[1]
        size = asset["size"]
        github.check_asset(asset, size, digest)
        if size <= 0 or (digest in sources and sources[digest]["size"] != size):
            raise GalleryError("同摘要的原包草稿回执不一致。")
        sources[digest] = {"releaseId": release["id"], "assetId": asset["id"], "size": size,
                           "sha256": digest, "draft": True, "tag": release["tag_name"]}
    if not sources:
        if source_tag:
            raise GalleryError("指定原包草稿没有可验证的原包附件。")
        return None
    if len(sources) != 1:
        raise GalleryError("找到多个不同摘要的原包，需维护者核验后指定可用来源。")
    receipt, = sources.values()
    archive = directory / "source.7z"
    try:
        rate_limited(lambda: github.download_stage(receipt, archive), budget)
    except RemoteError as error:
        if error.code != 404 or source_tag:
            raise
        return None
    return archive, (receipt["size"], receipt["sha256"])


def ensure_owned_release(github, releases, tag, body, budget):
    existing = next((entry for entry in releases if entry["tag_name"] == tag), None)
    if existing is None:
        try:
            rate_limited(lambda: github.request(f"git/ref/tags/{quote(tag)}"), budget)
        except RemoteError as error:
            if error.code != 404:
                raise
        else:
            raise GalleryError(f"标签 {tag} 已存在但没有匹配 Release，保留并停止。")
        existing = rate_limited(lambda: github.request("releases", "POST", {
            "tag_name": tag, "target_commitish": "main", "name": tag, "body": body,
            "draft": False, "make_latest": "false"}), budget)
        releases.append(existing)
    if existing["draft"] or existing.get("body") != body:
        raise GalleryError(f"Release {tag} 已存在且归属不同，保留并停止。")
    return rate_limited(lambda: GitHubRelease(tag, budget), budget)


def versioned_release(github, releases, album, body, budget):
    pattern = re.compile(r"album-" + re.escape(album["id"]) + r"-hd-v([1-9][0-9]*)")
    tags = {entry["tag_name"] for entry in releases}
    tags.update(asset["url"].rsplit("/", 2)[1] for _, _, asset, _ in slots(album))
    versions = [int(match[1]) for tag in tags if (match := pattern.fullmatch(tag))]
    marker = body.rsplit("\n", 1)[0]
    owned = [entry for entry in releases if pattern.fullmatch(entry["tag_name"]) and
             (entry.get("body") or "").rsplit("\n", 1)[0] == marker]
    if len(owned) > 1 or (owned and owned[0]["body"] != body):
        raise GalleryError("同一历史基线已保留不同的修复结果，请使用原净化版本恢复。")
    tag = owned[0]["tag_name"] if owned else f'album-{album["id"]}-hd-v{max(versions, default=0) + 1}'
    return ensure_owned_release(github, releases, tag, body, budget)


def upload_and_verify(release, assets, directory, budget):
    existing = rate_limited(release.list_assets, budget)
    if existing.keys() - assets.keys():
        raise GalleryError(f"{release.tag} 存在清单外附件，保留全部附件并停止。")
    # Verify every existing name before adding any missing assets.
    for name, remote in existing.items():
        verified_url(release.tag, name, remote, assets[name])
    for name in sorted(assets.keys() - existing.keys()):
        path = directory / name
        for attempt in range(3):
            try:
                release.upload(path)
                break
            except (UploadInterrupted, ReleaseRateLimit) as error:
                logging.warning("%s 第 %d 次上传失败：%s", name, attempt + 1, error)
                delay = getattr(error, "delay", 0) or 2 ** attempt
                if attempt == 2 or time.monotonic() + delay >= budget.deadline:
                    raise
                time.sleep(delay)
                remote = rate_limited(release.list_assets, budget).get(name)
                if remote:
                    verified_url(release.tag, name, remote, assets[name])
                    break
    remote = rate_limited(release.list_assets, budget)
    if remote.keys() != assets.keys():
        raise GalleryError(f"{release.tag} 远端附件清单与修复回执不同。")
    urls = {name: verified_url(release.tag, name, remote[name], asset) for name, asset in assets.items()}
    with tempfile.TemporaryDirectory(dir=directory.parent) as temporary:
        for name, url in urls.items():
            path = Path(temporary) / name
            download_asset({**assets[name], "url": url}, path, budget)
            path.unlink()
    return urls


def publish_album(github, releases, album, batch, prepared, budget):
    base = album_revision_sha(album)
    integrity = prepared["sourceArchive"]
    index, assets = verify_prepared(batch, budget)
    candidate = index["albums"][0]
    _, current = main_catalog(github, budget)
    live, = selection(current, album["id"])
    if album_revision_sha(live) != base:
        raise GalleryError("正式索引中的目标相册已变化，停止发布。")
    if integrity["status"] == "unavailable":
        backup_tag = f"metadata-backup-{base}"
        backup = ensure_owned_release(github, releases, backup_tag,
                                      f'Historical published attachments backup for album {album["id"]}.\n\n'
                                      f"Album revision SHA-256: {base}\nFiles follow indexed positions and variant names.", budget)
        baseline = {name: asset for _, _, asset, name in slots(album)}
        upload_and_verify(backup, baseline, batch / "historical-attachments", budget)
        integrity["backupRelease"] = backup_tag
        integrity["backupVerifiedAssets"] = len(baseline)
        record_state(batch, sourceArchive=integrity)
    candidate_sha = album_revision_sha(candidate)
    body = f"Verified image metadata repair.\n\nAlbum revision SHA-256: {base}\nCandidate SHA-256: {candidate_sha}"
    release = versioned_release(github, releases, album, body, budget)
    urls = upload_and_verify(release, assets, batch / "prepared/assets", budget)
    for _, _, asset, _ in slots(candidate):
        asset["url"] = urls[asset_name(asset)]
    candidate["metadataRepairRecovery"] = integrity if integrity["status"] == "unavailable" else {"status": "verified"}
    return candidate, release.tag


def commit_album(github, candidate, pending_path, budget):
    album_id = candidate["id"]
    for attempt in range(4):
        parent, index = main_catalog(github, budget)
        live, = selection(index, album_id)
        if album_revision_sha(live) == album_revision_sha(candidate):
            return parent
        if album_revision_sha(live) != candidate["metadataRepairBaseSHA256"]:
            raise GalleryError("正式索引中的目标相册已变化，保留新版附件并停止合并。")
        filters, _ = rate_limited(lambda: github.get_file("filters/exclusions.json", parent), budget)
        if filters != read_json(ROOT / "filters/exclusions.json"):
            raise GalleryError("正式展示排除规则已变化，请从最新 main 恢复。")
        merged = merge_album(index, candidate)
        validate_index(merged)
        pending = read_json(pending_path) if pending_path.exists() else {}
        pending[album_id] = album_revision_sha(candidate)
        write_json(pending_path, pending)
        try:
            return rate_limited(lambda: github.commit_index(
                merged, parent, message=f"fix: publish verified metadata repair for {album_id}"), budget)
        except RemoteError as error:
            if error.code not in (409, 422) or attempt == 3:
                raise


def dispatch_pending(github, pending_path, budget):
    if not pending_path.exists():
        return
    pending = read_json(pending_path)
    if pending:
        _, index = main_catalog(github, budget)
        if any(pending.get(album["id"]) == album_revision_sha(album) for album in index["albums"]):
            for workflow in ("verify.yml", "pages.yml"):
                rate_limited(lambda: github.dispatch(workflow), budget)
        write_json(pending_path, {})


def run_remote(albums, apply, work, budget, password, source_tag=None):
    if source_tag and (not apply or not re.fullmatch(r"source-" + re.escape(albums.strip()) +
                                                    r"-[0-9a-f]{64}(?:-retry-[1-9][0-9]*)?", source_tag)):
        raise GalleryError("指定原包草稿时须使用正式修复模式并指定与草稿匹配的单册。")
    github = GitHub(budget)
    checkpoint = work / "checkpoint"
    policy = file_digest(Path(sanitize.__file__), budget)[1]
    pending = checkpoint / "pending-deployment.json"
    results = {}
    releases = None
    with exclusive(work / ".metadata-repair.lock"):
        # Handle a previously committed index update even when its new scan has no hits.
        if apply:
            dispatch_pending(github, pending, budget)
        parent, index = main_catalog(github, budget)
        report_path = checkpoint / "result.json"
        failed = False
        for album in selection(index, albums):
            name = album["id"]
            try:
                report = scan_album(album, checkpoint / "scans" / f"{name}.json", work, budget, policy)
                hits = sum(bool(row.get("changes")) for row in report["records"])
                review = sum(bool(row.get("review")) for row in report["records"])
                result = {"status": "scanned", "matched": hits, "review": review,
                          "verifiedAssets": len(report["records"]), "sourceArchive": {"status": "not_checked"}}
                results[name] = result
                if apply and review:
                    raise GalleryError("相册包含需人工复核的图片元数据。")
                if apply and hits:
                    if releases is None:
                        releases = rate_limited(lambda: list(github.releases()), budget)
                    with tempfile.TemporaryDirectory(dir=work) as stage:
                        directory = Path(stage)
                        source = matching_source(github, releases, name, directory, budget, source_tag)
                        batch = directory / name
                        prepared = prepare_album(album, report, batch, budget, source=source, password=password)
                        result.update(prepared)
                        candidate, tag = publish_album(github, releases, album, batch, prepared, budget)
                        result.update(release=tag)
                        result.update(status="indexed", indexCommit=commit_album(github, candidate, pending, budget))
                elif apply:
                    result["status"] = "no_hits"
            except (GalleryError, OSError, ValueError) as error:
                failed = True
                result = results.setdefault(name, {})
                result.update(status="failed", error=str(error) if isinstance(error, GalleryError) else type(error).__name__)
                logging.error("相册 %s：%s", name, result["error"])
                # A run-level limit cannot be fixed by starting the next album.
                if (getattr(error, "delay", 0) or budget.deadline - time.monotonic() < 45 or
                        isinstance(error, GalleryError) and ("预算" in str(error) or "磁盘空间" in str(error))):
                    break
            finally:
                write_json(report_path, {"indexCommit": parent, "mode": "repair" if apply else "scan",
                                         "completed": False, "albums": results})
        if apply and pending.exists() and read_json(pending):
            if budget.deadline - time.monotonic() < 30:
                raise GalleryError("索引部署仍待触发，请使用检查点恢复。")
            dispatch_pending(github, pending, budget)
        result = {"indexCommit": parent, "mode": "repair" if apply else "scan",
                  "completed": not failed, "albums": results}
        write_json(report_path, result)
        if failed:
            raise GalleryError("存在失败或待复核的相册，请查看 checkpoint/result.json 后恢复。")
        return result
