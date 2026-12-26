"""Exact-value metadata sanitation of staged HD images using ExifTool."""
import hashlib
import json
import os
import re
import shutil
import subprocess
import time

from .storage import GalleryError, file_digest

VALUES = {"孔雀海：kongque.org", "kongque.org"}


def confirmed(value):
    return isinstance(value, str) and value.strip().casefold() in VALUES


def invoke(path, budget, *args):
    executable = shutil.which("exiftool")
    if not executable:
        raise GalleryError("缺少 ExifTool，请安装并加入 PATH。")
    budget.check()
    arguments = [*args, "-charset", "filename=UTF8", str(path.resolve())]
    if any("\n" in arg or "\r" in arg for arg in arguments):
        raise GalleryError("元数据命令参数包含换行。")
    environment = dict(os.environ)
    if os.name == "nt":
        for key in ("LC_ALL", "LC_CTYPE", "LANG"):
            environment.pop(key, None)
    try:
        result = subprocess.run([executable, "-charset", "UTF8", "-@", "-"],
                                input=("\n".join(arguments) + "\n").encode("utf-8"),
                                capture_output=True, env=environment,
                                timeout=max(1, min(60, budget.deadline - time.monotonic())))
    except (OSError, subprocess.SubprocessError):
        raise GalleryError("ExifTool 执行失败或超时。") from None
    warnings = result.stderr.decode("utf-8", errors="replace").splitlines()
    # Older Windows Photo Gallery XMP uses an incorrect namespace URI. The
    # tool normalizes it when rewriting the packet; all retained values are
    # compared after the write. Other warnings still block publication.
    unexpected = [line for line in warnings if line.strip() and
                  not line.startswith(("Warning: [minor] Fixed incorrect URI for xmlns:MicrosoftPhoto - ",
                                       "Warning: [minor] Entries in IFD0 were out of sequence. Fixed. - "))]
    if result.returncode or unexpected:
        raise GalleryError("ExifTool 返回错误或警告，需人工检查原件。")
    return result.stdout


def inspect(path, budget):
    try:
        data = json.loads(invoke(path, budget, "-j", "-G0:1:4", "-a", "-n", "-struct",
                                 "-EXIF:all", "-IPTC:all", "-XMP:all", "-ICC_Profile:all",
                                 "-ImageDataHash", "-api", "ImageHashType=SHA256"))[0]
    except (ValueError, IndexError, TypeError):
        raise GalleryError("ExifTool 元数据回执无效。") from None
    # JPEG metadata blocks may move when their sizes change. Padding and the
    # resulting thumbnail pointer are structural fields, not descriptive tags.
    return {key: value for key, value in data.items() if key != "SourceFile"
            and not (key.startswith("EXIF:") and key.split(":")[-1] in ("Padding", "ThumbnailOffset"))
            and key not in ("IPTC:ApplicationRecordVersion", "IPTC:EnvelopeRecordVersion")}


def tag_address(key):
    parts = key.split(":")
    group = parts[1] if len(parts) > 2 and not re.fullmatch(r"Copy[0-9]+", parts[1]) else parts[0]
    return group, parts[-1]


def plan(data):
    expected = dict(data)
    changes, review, arguments = [], [], []
    for key, value in data.items():
        if key.split(":")[0] not in ("EXIF", "IPTC", "XMP"):
            continue
        group, tag = tag_address(key)
        target = f"{group}:{tag}"
        # The Windows XPKeywords field stores a semicolon-delimited string.
        entries = value.split(";") if tag == "XPKeywords" and isinstance(value, str) else value
        items = entries if isinstance(entries, list) else [entries]
        hits = [item for item in items if confirmed(item)]
        if not hits:
            if "kongque.org" in json.dumps(value, ensure_ascii=False).casefold():
                review.append(key)
            continue
        if not re.fullmatch(r"[A-Za-z0-9_-]+:[A-Za-z0-9_-]+", target):
            review.append(key)
            continue
        remaining = [item for item in items if not confirmed(item)]
        if any("kongque.org" in json.dumps(item, ensure_ascii=False).casefold() for item in remaining):
            review.append(key)
            continue
        # Refuse ambiguous duplicate-group writes; subsequent full metadata comparison
        # also checks every retained value, including author and copyright.
        if sum(tag_address(k) == (group, tag) for k in data) != 1:
            review.append(key)
            continue
        changes.append({"tag": key, "removed": hits})
        if not remaining:
            expected.pop(key)
            arguments.append(f"-{target}=")
        elif tag == "XPKeywords":
            expected[key] = ";".join(remaining)
            arguments.append(f"-{target}={expected[key]}")
        else:
            expected[key] = remaining
            arguments.extend(f"-{target}-={hit}" for hit in dict.fromkeys(hits))
    return expected, changes, review, arguments


def scan(path, budget):
    _, changes, review, _ = plan(inspect(path, budget))
    size, digest = file_digest(path, budget)
    return {"bytes": size, "sha256": digest, "changes": changes, "review": review}


def pixel_digest(path, budget):
    from .image_policy import static_image

    digest = hashlib.sha256()
    with static_image(path, path.name) as image:
        for top in range(0, image.height, 128):
            budget.check_time()
            with image.crop((0, top, image.width, min(top + 128, image.height))) as strip:
                digest.update(strip.tobytes())
        return image.mode, image.size, digest.hexdigest(), image.getpalette(), image.info.get("transparency")


def sanitize(path, budget):
    original_bytes, original_sha = file_digest(path, budget)
    before = inspect(path, budget)
    expected, changes, review, arguments = plan(before)
    if review:
        raise GalleryError("图片存在需人工确认的混合或重复元数据：" + ", ".join(review))
    if arguments:
        # ExifTool image-data hashes do not establish that every MPO frame survived.
        from PIL import Image
        with Image.open(path) as picture:
            if getattr(picture, "n_frames", 1) != 1:
                raise GalleryError("多帧图片净化需要逐帧编码数据验收，暂缓处理。")
        image_hash = next((value for key, value in before.items() if key.endswith(":ImageDataHash")), None)
        if not image_hash or not re.fullmatch(r"[0-9a-fA-F]{64}", str(image_hash)):
            raise GalleryError("无法取得图片编码数据 SHA-256，停止净化。")
        toolkit = before.get("XMP:XMP-x:XMPToolkit")
        if toolkit is not None and any(arg.startswith("-XMP-") for arg in arguments):
            arguments.append(f"-XMP-x:XMPToolkit={toolkit}")
        if any(arg.startswith("-IPTC:") for arg in arguments):
            arguments.append("-Photoshop:IPTCDigest=new")
        thumbnail = invoke(path, budget, "-b", "-ThumbnailImage")
        profile = invoke(path, budget, "-b", "-ICC_Profile")
        pixels = pixel_digest(path, budget)
        budget.check(original_bytes)
        invoke(path, budget, "-overwrite_original", "-P", "-api", "NoMandatory=1", *arguments)
        budget.consume(path.stat().st_size)
        after = inspect(path, budget)
        if (after != expected or invoke(path, budget, "-b", "-ThumbnailImage") != thumbnail
                or invoke(path, budget, "-b", "-ICC_Profile") != profile
                or pixel_digest(path, budget) != pixels):
            raise GalleryError("净化后编码数据或非目标元数据不一致，停止发布。")
    return {"sourceSHA256": original_sha, "sourceBytes": original_bytes, "removed": changes}


def scan_catalog(index_path, selection, report, work, budget):
    import tempfile
    from pathlib import Path
    from .catalog import album_revision_sha, validate_index
    from .download import fetch_url
    from .storage import read_json, write_json

    if report.exists():
        raise GalleryError("报告已存在，请使用新路径。")
    index = read_json(index_path)
    validate_index(index)
    albums = {album["id"]: album for album in index["albums"]}
    requested = list(albums) if selection == "all" else list(dict.fromkeys(
        item.strip() for item in selection.split(",") if item.strip()))
    if not requested or any(item not in albums for item in requested):
        raise GalleryError("请选择索引中存在的相册编号。")
    if not shutil.which("exiftool"):
        raise GalleryError("缺少 ExifTool，请安装并加入 PATH。")
    result = {"indexSHA256": file_digest(index_path, budget)[1], "albums": requested,
              "albumSHA256": {name: album_revision_sha(albums[name]) for name in requested},
              "completed": False, "records": []}
    try:
        with tempfile.TemporaryDirectory(dir=work) as directory:
            for album_id in requested:
                for photo in albums[album_id]["photos"]:
                    if photo.get("mediaType") == "video":
                        continue
                    asset = photo["variants"]["original"]
                    path = Path(directory) / asset["url"].rsplit("/", 1)[-1]
                    try:
                        fetch_url(asset["url"], path, asset["sha256"], budget)
                        if path.stat().st_size != asset["bytes"]:
                            raise GalleryError("附件大小与索引不一致。")
                        row = scan(path, budget)
                        result["records"].append({"album": album_id, "photo": photo["id"],
                                                  "url": asset["url"], **row})
                        write_json(report, result)
                    finally:
                        path.unlink(missing_ok=True)
        if file_digest(index_path, budget)[1] != result["indexSHA256"]:
            current = read_json(index_path)
            validate_index(current)
            current_albums = {album["id"]: album_revision_sha(album) for album in current["albums"]}
            if any(current_albums.get(name) != digest for name, digest in result["albumSHA256"].items()):
                raise GalleryError("扫描期间目标相册发生变化，请重新扫描。")
        result["completed"] = True
    except (GalleryError, OSError) as error:
        result["failure"] = str(error)
        raise
    finally:
        write_json(report, result)
    return {"completed": True, "scanned": len(result["records"]),
            "matched": sum(bool(row["changes"]) for row in result["records"]),
            "review": sum(bool(row["review"]) for row in result["records"])}


def prepare_repair(index_path, report_path, album_id, source_archive, job_id, batch, budget, password=None):
    """Stage a complete new revision using verified, already published attachments."""
    import copy
    import tempfile
    from pathlib import Path
    from .catalog import album_revision_sha, asset_name, validate_index
    from .download import fetch_url
    from .github import GitHub
    from .processor import find_images, record_state
    from .queue import BRANCH, CloudQueue, source_digest
    from .storage import exclusive, read_json, write_json

    index = read_json(index_path)
    validate_index(index)
    report = read_json(report_path)
    if not report.get("completed"):
        raise GalleryError("历史扫描报告未完成，请重新扫描。")
    album = next((item for item in index["albums"] if item["id"] == album_id), None)
    if not album:
        raise GalleryError("相册不在已扫描索引中。")
    if (report["indexSHA256"] != file_digest(index_path, budget)[1] and
            report.get("albumSHA256", {}).get(album_id) != album_revision_sha(album)):
        raise GalleryError("目标相册与扫描报告不一致，请重新扫描。")
    rows = {row["photo"]: row for row in report["records"] if row["album"] == album_id}
    image_photos = [photo for photo in album["photos"] if photo.get("mediaType") != "video"]
    if not image_photos:
        raise GalleryError("该相册没有需要图片元数据处理的图片。")
    if set(rows) != {photo["id"] for photo in image_photos}:
        raise GalleryError("报告未覆盖完整相册。")
    for photo in image_photos:
        row, asset = rows[photo["id"]], photo["variants"]["original"]
        if row["review"] or any(row[key] != asset[key] for key in ("url", "sha256", "bytes")):
            raise GalleryError("报告需复核或与附件回执不同。")
    github = GitHub(budget)
    job = CloudQueue(github).read()[0]["jobs"].get(job_id)
    if not job or job["album"] != album_id or not job.get("staging"):
        raise GalleryError("缺少该相册的已登记远端源包回执。")
    receipt = job["staging"]
    github.verify_stage(receipt)
    if source_digest(source_archive, budget) != (receipt["size"], receipt["sha256"]):
        raise GalleryError("独立源压缩包的摘要与远端回执不同。")
    if source_archive.resolve().is_relative_to(batch):
        raise GalleryError("源压缩包须保存在独立工作目录。")
    linked = False
    if job.get("candidate"):
        historical, _ = github.get_file(job["candidate"], BRANCH)
        validate_index(historical)
        historical_album = next((item for item in historical["albums"] if item["id"] == album_id), None)
        original_by_id = {photo["id"]: photo["variants"]["original"] for photo in historical_album["photos"]} if historical_album else {}
        linked = all(original_by_id.get(photo["id"]) == photo["variants"]["original"] for photo in album["photos"])
    if not linked:
        # Older albums may predate queue candidates. Prove the same original
        # images from the verified source archive, including their relative names.
        batch.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=batch.parent) as directory:
            images = find_images(source_archive.resolve(), Path(directory), password, budget, 3, include_video=True)
            originals = {"/".join(parts): file_digest(path, budget)[1] for parts, path, _ in images}
            if any(originals.get(photo["name"]) != photo.get("sourceSHA256", photo["variants"]["original"]["sha256"])
                   for photo in album["photos"]):
                raise GalleryError("源包内图片名称或摘要与历史相册不一致。")
    base_tags = sorted({asset["url"].rsplit("/", 2)[1] for photo in album["photos"] for asset in photo["variants"].values()})
    batch.mkdir(parents=True, exist_ok=True)
    with exclusive(batch / ".lock"):
        if (batch / "prepared").exists():
            raise GalleryError("批次已有结果，请使用新的工作目录。")
        record_state(batch, "processing", batch=album_id, metadataRepair=True, sourceStage=receipt,
                     repairBaseTags=base_tags)
        try:
            with tempfile.TemporaryDirectory(dir=batch) as directory:
                prepared = Path(directory) / "prepared"
                assets = prepared / "assets"
                assets.mkdir(parents=True)
                updated = copy.deepcopy(album)
                updated["position"] = 1
                updated["metadataRepairBaseSHA256"] = album_revision_sha(album)
                for photo in updated["photos"]:
                    for kind, asset in photo["variants"].items():
                        extension = asset_name(asset).rsplit(".", 1)[-1]
                        name = f'{photo["position"]:03d}-{kind}.{extension}'
                        path = assets / name
                        fetch_url(asset["url"], path, asset["sha256"], budget)
                        if file_digest(path, budget) != (asset["bytes"], asset["sha256"]):
                            raise GalleryError("下载附件摘要或大小与历史索引不一致。")
                        if kind == "original" and photo.get("mediaType") != "video":
                            metadata = sanitize(path, budget)
                            if metadata["removed"] != rows[photo["id"]]["changes"]:
                                raise GalleryError("实际净化命中与扫描报告不同。")
                            if "sourceSHA256" not in photo:
                                photo.update(sourceSHA256=metadata["sourceSHA256"], sourceBytes=metadata["sourceBytes"],
                                             metadataRemoved=metadata["removed"])
                            elif metadata["removed"]:
                                raise GalleryError("已净化回执再次命中，请回到原包人工复核。")
                            asset["bytes"], asset["sha256"] = file_digest(path, budget)
                        asset["url"] = f"assets/{name}"
                candidate = {"schemaVersion": 1, "albums": [updated]}
                validate_index(candidate, local=True)
                write_json(prepared / "index.json", candidate)
                prepared.rename(batch / "prepared")
            record_state(batch, prepared=True, photos=len(album["photos"]))
        except (GalleryError, OSError) as error:
            record_state(batch, failure=str(error))
            raise
    return {"prepared": True, "album": album_id, "photos": len(album["photos"]), "sourceArchiveSHA256": receipt["sha256"]}
