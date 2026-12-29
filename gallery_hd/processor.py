import hashlib
import io
import os
import re
import stat
import tempfile
from datetime import datetime, timezone
from itertools import count
from pathlib import Path, PurePosixPath

from PIL import Image, ImageOps

from .image_policy import static_image
from .sanitize import inspect, plan, sanitize
from .video import VIDEO_SUFFIXES, derivatives, verify_video
from .exclusions import Exclusions, check_index
from .archives import MAGIC, VOLUME, canonical, extract_archive, prefix, safe_parts
from .catalog import asset_name, natural_key, source_identity, validate_index
from .storage import ASSET_LIMIT, CHUNK, GalleryError, exclusive, file_digest, is_reparse, read_json, regular_file, walk_files, write_json

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".mpo", ".gif"}
STATES = ("pending", "staged", "processing", "uploaded", "verified", "indexed", "cleaned")
RESOLUTIONS = {"preview": 1800, "thumbnail": 360}


def password_value(path):
    if path is None:
        return os.environ.get("GALLERY_PASSWORD") or None
    try:
        if not path.is_file():
            raise GalleryError("密码文件不可读取，请检查文件是否存在且可访问。")
        with path.open("rb") as stream:
            content = stream.read(4097)
    except OSError:
        raise GalleryError("密码文件不可读取，请检查文件权限及是否被占用。") from None
    try:
        if len(content) > 4096:
            raise ValueError
        encoding = "utf-16" if content.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
        password = content.decode(encoding).rstrip("\r\n")
        if not password or "\r" in password or "\n" in password or "\x00" in password:
            raise ValueError
        return password
    except ValueError:
        raise GalleryError("密码文件格式无效，请保存为单行 UTF-8 或带 BOM 的 UTF-16 文本（最多 4096 字节）。") from None


def image_extension(header):
    if header.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if header.startswith(b"RIFF") and header[8:12] == b"WEBP":
        return "webp"
    return None


def scan_media_layer(root, budget, include_video, entry_count):
    files = [root] if root.is_file() else walk_files(root)
    images = []
    archives = []
    volumes = set()
    first_volumes = set()
    for path in files:
        budget.check()
        number = next(entry_count)
        if number > 20_000:
            raise GalleryError("输入和嵌套压缩包的文件总数超过上限。")
        budget.progress.update(number, name=path.name)
        suffix = path.suffix.lower()
        part = VOLUME.fullmatch(path.name)
        relative = path.name if path == root else path.relative_to(root).as_posix()
        if part and int(part[2]) != 1:
            if path == root:
                raise GalleryError("请选择首卷（例如 .001）。")
            if part[1].lower().endswith(".7z"):
                volumes.add(canonical((*safe_parts(relative)[:-1], part[1])))
            continue
        header = prefix(path, 12)
        extension = image_extension(header)
        if header.startswith(MAGIC):
            parts = safe_parts(relative)
            archives.append((parts, path))
            if part:
                first_volumes.add(canonical((*parts[:-1], part[1])))
        elif suffix == ".7z" or (part and part[1].lower().endswith(".7z")):
            raise GalleryError(f"{relative}: 7z 文件签名无效。")
        elif extension:
            images.append((safe_parts(relative), path, extension))
        elif include_video and suffix in VIDEO_SUFFIXES:
            if header[4:8] != b"ftyp":
                raise GalleryError(f"{relative}: 视频容器签名无效。")
            images.append((safe_parts(relative), path, "mp4"))
        elif include_video and suffix in {".avi", ".mkv", ".webm", ".wmv", ".flv", ".mpeg", ".mpg", ".mts", ".m2ts", ".mov", ".m4v"}:
            raise GalleryError(f"{relative}: 视频容器尚未支持，待验收。")
        elif suffix in IMAGE_SUFFIXES or header.startswith((b"GIF87a", b"GIF89a")):
            detected = "GIF" if header.startswith((b"GIF87a", b"GIF89a")) else "unknown"
            raise GalleryError(f"{relative}: format={detected} size=unknown frames=unknown; 图片签名无效或格式不支持。")
    if volumes - first_volumes:
        raise GalleryError("7z 分卷缺失首卷。")
    return images, archives


def discover_media(root, stage, password, budget, max_depth, *, include_video=False):
    entry_count = count(1)
    title_parents = {}

    def collect(current, depth, namespace=(), album_parent=None):
        budget.progress.phase(f"扫描第 {depth + 1} 层媒体与压缩包", root.name if depth == 0 else "/".join(namespace))
        images, archives = scan_media_layer(current, budget, include_video, entry_count)
        if not images and len(archives) != 1:
            raise GalleryError("未找到支持的图片，或输入中包含多个候选压缩包；请逐册指定。")
        if archives and depth >= max_depth:
            raise GalleryError("嵌套压缩包超过深度限制。")
        for parts, path, extension in images:
            title_parents[path] = album_parent if album_parent is not None else path.parent
            yield namespace + parts, path, extension
        for parts, path in sorted(archives, key=lambda entry: canonical(entry[0])):
            target = Path(tempfile.mkdtemp(prefix="layer-", dir=stage))
            try:
                extract_archive(path, target, password, budget)
            except GalleryError as error:
                raise GalleryError(f"{'/'.join(parts)}: {error}") from None
            # Unwrap a single archive-only layer. In a mixed layer, retain the
            # enclosing album folder and namespace each inner archive's files.
            if images:
                yield from collect(target, depth + 1, namespace + parts,
                                   album_parent if album_parent is not None else path.parent)
            else:
                yield from collect(target, depth + 1, namespace, album_parent)

    images = list(collect(root, 0))
    common = list(images[0][0][:-1])
    for parts, _, _ in images:
        while tuple(common) != parts[:len(common)] or len(common) >= len(parts):
            common.pop()
    images = [(safe_parts("/".join(parts[len(common):])), path, extension)
              for parts, path, extension in images]
    if len({canonical(parts) for parts, _, _ in images}) != len(images):
        raise GalleryError("图片路径重复或存在大小写冲突。")
    images.sort(key=lambda entry: natural_key("/".join(entry[0])))
    return images, title_parents


def find_images(root, stage, password, budget, max_depth, *, include_video=False):
    images, _ = discover_media(root, stage, password, budget, max_depth, include_video=include_video)
    return images


def save_bytes(stream, size, ext, destination, budget, name):
    if not 0 < size < ASSET_LIMIT:
        raise GalleryError("附件为空或达到平台单附件大小上限。")
    budget.check(size)
    fd, temp = tempfile.mkstemp(dir=destination, prefix=".asset-")
    temporary = Path(temp)
    try:
        digest = hashlib.sha256()
        written = 0
        with os.fdopen(fd, "wb") as output:
            while chunk := stream.read(CHUNK):
                written += len(chunk)
                if written > size:
                    raise GalleryError("复制时源文件长度发生变化。")
                budget.consume(len(chunk))
                output.write(chunk)
                digest.update(chunk)
        if written != size:
            raise GalleryError("复制时源文件长度发生变化。")
        sha256 = digest.hexdigest()
        if not (destination / name).exists():
            temporary.replace(destination / name)
        elif file_digest(destination / name) != (written, sha256):
            raise GalleryError("同名附件内容不同，请使用新的工作目录。")
        return {"url": f"assets/{name}", "bytes": written, "sha256": sha256}
    finally:
        temporary.unlink(missing_ok=True)


def make_photo(entry, output, position, budget):
    parts, source, extension = entry
    with source.open("rb") as stream:
        original_asset = save_bytes(stream, os.fstat(stream.fileno()).st_size, extension, output, budget, f"{position:03d}-original.{extension}")
    staged = output / asset_name(original_asset)
    metadata = sanitize(staged, budget)
    if metadata["sourceSHA256"] != original_asset["sha256"]:
        raise GalleryError("待净化副本与原件摘要不一致。")
    original_asset["bytes"], original_asset["sha256"] = file_digest(staged, budget)
    variants = {"original": original_asset}
    # Decode the exact bytes that will be published as the original.
    with static_image(output / asset_name(original_asset), "/".join(parts)) as original:
        with ImageOps.exif_transpose(original) as oriented:
            original_asset.update(width=oriented.width, height=oriented.height)
            mode = "RGBA" if oriented.has_transparency_data else "RGB"
            for variant, limit in RESOLUTIONS.items():
                with oriented.convert(mode) as resized, io.BytesIO() as encoded:
                    resized.thumbnail((limit, limit), Image.Resampling.LANCZOS)
                    resized.save(encoded, format="WEBP", quality=82)
                    size = encoded.tell()
                    encoded.seek(0)
                    asset = save_bytes(encoded, size, "webp", output, budget, f"{position:03d}-{variant}.webp")
                    variants[variant] = {**asset, "width": resized.width, "height": resized.height}
    identity = "/".join(canonical(parts)) + "\x00" + metadata["sourceSHA256"]
    return {
        "id": hashlib.sha256(identity.encode("utf-8")).hexdigest(),
        "name": str(PurePosixPath(*parts)),
        "position": position,
        "variants": variants,
        "sourceSHA256": metadata["sourceSHA256"],
        "sourceBytes": metadata["sourceBytes"],
        "metadataRemoved": metadata["removed"],
    }



def make_video(entry, output, position, budget):
    parts, source, extension = entry
    with source.open("rb") as stream:
        original = save_bytes(stream, os.fstat(stream.fileno()).st_size, extension, output, budget,
                              f"{position:03d}-original.mp4")
    details, preview, thumbnail = derivatives(output / asset_name(original), output, position, budget)
    original.update(width=details["width"], height=details["height"])
    identity = "/".join(canonical(parts)) + "\x00" + original["sha256"]
    return {"id": hashlib.sha256(identity.encode("utf-8")).hexdigest(), "name": str(PurePosixPath(*parts)),
            "position": position, "mediaType": "video", "durationMs": details["durationMs"],
            "sourceSHA256": original["sha256"], "sourceBytes": original["bytes"], "metadataRemoved": [],
            "variants": {"original": original, "preview": preview, "thumbnail": thumbnail}}

def record_state(directory, phase=None, failure=None, **fields):
    path = directory / "state.json"
    current = read_json(path) if path.exists() else {"phase": "pending", "history": []}
    if phase and (not current["history"] or phase != current["phase"]):
        previous = current["phase"]
        if phase in ("pending", "staged", "processing") or STATES.index(phase) > STATES.index(previous):
            current["phase"] = phase
            current["history"].append({"phase": phase, "at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
    current.update(fields)
    current["failure"] = failure
    write_json(path, current)


def prepare(source, batch, batch_id, title, label, password, budget, max_depth):
    info = source.lstat()
    if stat.S_ISLNK(info.st_mode) or is_reparse(info):
        raise GalleryError("输入不能是符号链接或重解析点。")
    source = source.resolve(strict=True)
    if source.is_relative_to(batch) or batch.is_relative_to(source):
        raise GalleryError("输入与工作目录重叠；请选择独立的工作目录。")
    if not (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode)):
        raise GalleryError("输入必须是常规文件或目录。")
    batch.mkdir(parents=True, exist_ok=True)
    with exclusive(batch / ".lock", budget):
        if (batch / "prepared").exists():
            raise GalleryError("此工作目录已有结果；可执行 verify 或使用另一工作目录重跑。")
        record_state(batch, "pending", batch=batch_id)
        try:
            budget.check()
            kind = "files"
            if source.is_file() and prefix(source, 6) == MAGIC:
                kind = "split-7z" if VOLUME.fullmatch(source.name) else "7z"
            record_state(batch, "staged")
            with tempfile.TemporaryDirectory(prefix=".prepare-", dir=batch) as directory:
                stage = Path(directory)
                prepared = stage / "prepared"
                output = prepared / "assets"
                output.mkdir(parents=True)
                record_state(batch, "processing")
                media, title_parents = discover_media(source, stage, password, budget, max_depth,
                                                      include_video=True)
                videos = [entry for entry in media if entry[2] == "mp4"]
                images, report = Exclusions().scan((entry for entry in media if entry[2] != "mp4"), budget)
                media = sorted([*images, *videos], key=lambda entry: natural_key("/".join(entry[0])))
                report["videos"] = len(videos)
                write_json(batch / "filter-report.json", report)
                if report["review"]:
                    raise GalleryError("存在疑似广告图；请检查 filter-report.json 并按 SHA-256 确认后重跑。")
                if not media:
                    raise GalleryError("过滤后无可发布媒体；原始文件未改变，结果见 filter-report.json。")
                parents = [str(title_parents[path]) for _, path, _ in media]
                image_directory = Path(os.path.commonpath(parents))
                if image_directory == stage or (image_directory.parent == stage and image_directory.name.startswith("layer-")):
                    raise GalleryError("图包内缺少具名图片文件夹，无法解析相册名；请提供实际图片目录。")
                title = image_directory.name
                number = re.search(r"\bNO\.?\s*(\d+)", title, re.IGNORECASE)
                if number and int(number[1]) != int(batch_id):
                    raise GalleryError("源图包内编号与任务编号不一致；请核对原包和任务编号。")
                if not title.strip() or len(title) > 1024:
                    raise GalleryError("图片文件夹名称须包含 1 至 1024 个字符。")
                photos = []
                budget.progress.phase("生成高清副本、预览和缩略图")
                for position, entry in enumerate(media, 1):
                    budget.check()
                    budget.progress.update(position - 1, len(media), name="/".join(entry[0]))
                    handler = make_video if entry[2] == "mp4" else make_photo
                    photos.append(handler(entry, output, position, budget))
                budget.progress.update(len(photos), len(media))
                album = {
                    "id": batch_id, "title": title, "position": 1,
                    "source": {"label": label, "kind": kind}, "photos": photos,
                }
                index = {"schemaVersion": 1, "albums": [album]}
                validate_index(index, local=True)
                write_json(prepared / "index.json", index)
                budget.check_time()
                prepared.rename(batch / "prepared")
            record_state(batch, prepared=True, photos=len(photos))
            return index
        except KeyboardInterrupt:
            record_state(batch, failure="本地准备已中断，可重试。")
            raise
        except (GalleryError, OSError) as error:
            record_state(batch, failure=str(error) if isinstance(error, GalleryError) else type(error).__name__)
            raise


def verify_prepared(batch, budget):
    budget.progress.phase("核验本地回执和附件", batch.name)
    prepared = batch / "prepared"
    index = read_json(prepared / "index.json")
    validate_index(index, local=True)
    if (batch / "filter-report.json").exists():
        check_index(index, read_json(batch / "filter-report.json"))
    if len(index["albums"]) != 1 or index["albums"][0]["id"] != batch.name:
        raise GalleryError("工作目录与相册回执不一致。")
    assets = {}
    for photo in index["albums"][0]["photos"]:
        for asset in photo["variants"].values():
            assets[asset_name(asset)] = asset
    actual = {entry.name for entry in (prepared / "assets").iterdir()}
    if actual != assets.keys():
        raise GalleryError("本地附件与回执清单不一致。")
    for number, (name, asset) in enumerate(assets.items()):
        budget.progress.update(number, len(assets), name=name)
        path = prepared / "assets" / name
        if not regular_file(path):
            raise GalleryError("本地附件包含非常规文件。")
        if file_digest(path, budget) != (asset["bytes"], asset["sha256"]):
            raise GalleryError(f"本地附件 {name} 的大小或 SHA-256 不一致。")
    budget.progress.update(len(assets), len(assets))
    budget.progress.phase("复核视频与图片元数据")
    photos = index["albums"][0]["photos"]
    for number, photo in enumerate(photos):
        budget.progress.update(number, len(photos), name=photo["name"])
        if photo.get("mediaType") == "video":
            verify_video(photo, prepared / "assets", budget)
        elif "sourceSHA256" in photo or "historicalMetadata" in photo:
            path = prepared / "assets" / asset_name(photo["variants"]["original"])
            _, matches, review, _ = plan(inspect(path, budget))
            if matches or review:
                raise GalleryError("净化回执对应的高清附件仍存在异常或待确认元数据。")
    budget.progress.update(len(photos), len(photos))
    image_photos = [photo for photo in index["albums"][0]["photos"] if photo.get("mediaType") != "video"]
    entries = [((photo["name"],), prepared / "assets" / asset_name(photo["variants"]["original"]), "")
               for photo in image_photos]
    exclusions = Exclusions()
    _, report = exclusions.scan(entries, budget, adjacent=False)
    if any(record["action"] in ("exclude", "review") and
           exclusions.decisions.get(source_identity(photo)) != "include"
           for photo, record in zip(image_photos, report["records"], strict=True)):
        raise GalleryError("本地回执包含当前规则排除或待确认的图片；请从原始资料在新工作目录重新 prepare。")
    return index, assets
