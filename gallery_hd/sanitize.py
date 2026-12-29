"""Exact-value metadata sanitation of staged HD images using ExifTool."""
import hashlib
import json
import os
import re
import shutil
import subprocess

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
                                timeout=budget.timeout(60))
    except subprocess.TimeoutExpired:
        raise GalleryError("ExifTool 执行超时，请检查当前文件及运行预算。") from None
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


def inspect(path, budget, *, other=False):
    groups = ("-all", "-u", "-e", "--EXIF:all", "--IPTC:all", "--XMP:all") if other else (
        "-EXIF:all", "-IPTC:all", "-XMP:all", "-ICC_Profile:all")
    try:
        data = json.loads(invoke(path, budget, "-j", "-G0:1:4", "-a", "-n", "-struct",
                                 *groups, "-ImageDataHash", "-api", "ImageHashType=SHA256"))[0]
    except (ValueError, IndexError, TypeError):
        raise GalleryError("ExifTool 元数据回执无效。") from None
    # JPEG metadata blocks may move when their sizes change. Padding and the
    # resulting thumbnail pointer are structural fields, not descriptive tags.
    return {key: value for key, value in data.items() if key != "SourceFile"
            and not (key.startswith("EXIF:") and key.split(":")[-1] in ("Padding", "ThumbnailOffset"))
            and not key.startswith(("File:System:", "ExifTool:"))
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
        iptc_changed = any(arg.startswith("-IPTC:") for arg in arguments)
        if iptc_changed:
            arguments.append("-Photoshop:IPTCDigest=new")
        other_before = inspect(path, budget, other=True)
        binary_tags = ["-ThumbnailImage", "-PhotoshopThumbnail", "-ICC_Profile"]
        binary_metadata = [invoke(path, budget, "-b", tag) for tag in binary_tags]
        pixels = pixel_digest(path, budget)
        budget.check(original_bytes)
        invoke(path, budget, "-overwrite_original", "-P", "-api", "NoMandatory=1", *arguments)
        budget.consume(path.stat().st_size)
        after = inspect(path, budget)
        other_after = inspect(path, budget, other=True)
        if iptc_changed:
            if other_after.get("Photoshop:IPTCDigest") != other_after.get("File:CurrentIPTCDigest"):
                raise GalleryError("净化后 IPTC 数据与 Photoshop 摘要不同。")
            for key in ("Photoshop:IPTCDigest", "File:CurrentIPTCDigest"):
                other_before.pop(key, None)
                other_after.pop(key, None)
        if (after != expected or other_before != other_after or [invoke(path, budget, "-b", tag) for tag in binary_tags] != binary_metadata
                or pixel_digest(path, budget) != pixels):
            raise GalleryError("净化后编码数据或非目标元数据不一致，停止发布。")
    return {"sourceSHA256": original_sha, "sourceBytes": original_bytes, "removed": changes}
