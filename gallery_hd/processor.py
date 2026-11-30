import hashlib
import io
import os
import re
import stat
import tempfile
import warnings
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

from PIL import Image, ImageOps

from .exclusions import Exclusions, check_index
from .permissions import decide
from .archives import MAGIC, VOLUME, canonical, extract_archive, prefix, safe_parts
from .catalog import asset_name, natural_key, validate_index
from .storage import ASSET_LIMIT, CHUNK, GalleryError, exclusive, file_digest, is_reparse, read_json, regular_file, walk_files, write_json

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp"}
STATES = ("pending", "staged", "processing", "uploaded", "verified", "indexed", "cleaned")
RESOLUTIONS = {"preview": 1800, "thumbnail": 360}
Image.MAX_IMAGE_PIXELS = 90_000_000


def password_value(path):
    if path is None:
        return os.environ.get("GALLERY_PASSWORD") or None
    try:
        with path.open("rb") as stream:
            content = stream.read(4097)
        if len(content) > 4096:
            raise ValueError
        encoding = "utf-16" if content.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
        password = content.decode(encoding).rstrip("\r\n")
        if not password or "\r" in password or "\n" in password or "\x00" in password:
            raise ValueError
        return password
    except (OSError, ValueError):
        raise GalleryError("密码文件不可读取，或不是单行 UTF-8/UTF-16 文本。") from None


def image_extension(header):
    if header.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if header.startswith(b"RIFF") and header[8:12] == b"WEBP":
        return "webp"
    return None


def find_images(root, stage, password, budget, max_depth, depth=0):
    files = [root] if root.is_file() else walk_files(root)
    images = []
    archives = []
    for path in files:
        budget.check()
        suffix = path.suffix.lower()
        part = VOLUME.fullmatch(path.name)
        if part and int(part[2]) != 1:
            if path == root:
                raise GalleryError("请选择首卷（例如 .001）。")
            continue
        header = prefix(path, 12)
        extension = image_extension(header)
        if extension:
            relative = path.name if path == root else path.relative_to(root).as_posix()
            images.append((safe_parts(relative), path, extension))
        elif header.startswith(MAGIC):
            archives.append(path)
        elif suffix in IMAGE_SUFFIXES:
            raise GalleryError("图片签名无效或格式不支持。")
    if images:
        # Common wrapper directories do not change album identity.
        common = list(images[0][0][:-1])
        for parts, _, _ in images:
            while tuple(common) != parts[:len(common)] or len(common) >= len(parts):
                common.pop()
        images = [(parts[len(common):], path, extension) for parts, path, extension in images]
        keys = [canonical(parts) for parts, _, _ in images]
        if len(set(keys)) != len(keys):
            raise GalleryError("图片路径重复或存在大小写冲突。")
        images.sort(key=lambda entry: natural_key("/".join(entry[0])))
        return images
    if len(archives) != 1:
        raise GalleryError("未找到支持的图片，或输入中包含多个候选压缩包；请逐册指定。")
    if depth >= max_depth:
        raise GalleryError("嵌套压缩包超过深度限制。")
    target = stage / f"layer-{depth + 1}"
    target.mkdir()
    extract_archive(archives[0], target, password, budget)
    return find_images(target, stage, password, budget, max_depth, depth + 1)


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
    variants = {"original": original_asset}
    # Decode the exact bytes that will be published as the original.
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(output / asset_name(original_asset), formats=("JPEG", "PNG", "WEBP")) as original:
                if getattr(original, "is_animated", False):
                    raise GalleryError("目前只支持静态图片。")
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
    except (OSError, Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise GalleryError(f"第 {position} 张图片无法解码或超出像素上限。") from None
    identity = "/".join(canonical(parts)) + "\x00" + original_asset["sha256"]
    return {
        "id": hashlib.sha256(identity.encode("utf-8")).hexdigest(),
        "name": str(PurePosixPath(*parts)),
        "position": position,
        "variants": variants,
    }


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
    decide(batch_id, label, "process")
    info = source.lstat()
    if stat.S_ISLNK(info.st_mode) or is_reparse(info):
        raise GalleryError("输入不能是符号链接或重解析点。")
    source = source.resolve(strict=True)
    if source.is_relative_to(batch) or batch.is_relative_to(source):
        raise GalleryError("输入与工作目录重叠；请选择独立的工作目录。")
    if not (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode)):
        raise GalleryError("输入必须是常规文件或目录。")
    batch.mkdir(parents=True, exist_ok=True)
    with exclusive(batch / ".lock"):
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
                images = find_images(source, stage, password, budget, max_depth)
                images, report = Exclusions().scan(images, budget)
                write_json(batch / "filter-report.json", report)
                if report["review"]:
                    raise GalleryError("存在疑似广告图；请检查 filter-report.json 并按 SHA-256 确认后重跑。")
                if not images:
                    raise GalleryError("过滤后无可发布图片；原始文件未改变，结果见 filter-report.json。")
                parents = [str(path.parent) for _, path, _ in images]
                image_directory = Path(os.path.commonpath(parents))
                if image_directory == stage or (image_directory.parent == stage and image_directory.name.startswith("layer-")):
                    raise GalleryError("图包内缺少具名图片文件夹，无法解析相册名；请提供实际图片目录。")
                title = image_directory.name
                number = re.search(r"\bNO\.?\s*(\d+)", title, re.IGNORECASE)
                if number and int(number[1]) != int(batch_id):
                    raise GalleryError("源图包内编号与任务编号不一致；禁止重新编号绕过权限。")
                if not title.strip() or len(title) > 1024:
                    raise GalleryError("图片文件夹名称须包含 1 至 1024 个字符。")
                photos = [make_photo(entry, output, position, budget) for position, entry in enumerate(images, 1)]
                album = {
                    "id": batch_id, "title": title, "position": 1,
                    "source": {"label": label, "kind": kind}, "photos": photos,
                }
                index = {"schemaVersion": 1, "albums": [album]}
                validate_index(index, local=True)
                write_json(prepared / "index.json", index)
                prepared.rename(batch / "prepared")
            record_state(batch, prepared=True, photos=len(photos))
            return index
        except (GalleryError, OSError) as error:
            record_state(batch, failure=str(error) if isinstance(error, GalleryError) else type(error).__name__)
            raise


def verify_prepared(batch, budget):
    prepared = batch / "prepared"
    index = read_json(prepared / "index.json")
    validate_index(index, local=True)
    for album in index["albums"]:
        decide(album["id"], album["source"]["label"], "process")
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
    for name, asset in assets.items():
        path = prepared / "assets" / name
        if not regular_file(path):
            raise GalleryError("本地附件包含非常规文件。")
        if file_digest(path, budget) != (asset["bytes"], asset["sha256"]):
            raise GalleryError(f"本地附件 {name} 的大小或 SHA-256 不一致。")
    entries = [((photo["name"],), prepared / "assets" / asset_name(photo["variants"]["original"]), "")
               for photo in index["albums"][0]["photos"]]
    _, report = Exclusions().scan(entries, budget)
    if report["excluded"] or report["review"]:
        raise GalleryError("本地回执包含当前规则排除或待确认的图片；请从原始资料在新工作目录重新 prepare。")
    return index, assets
