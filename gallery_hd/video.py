"""Video originals, browser-compatible previews and static posters."""
import json
import math
import shutil
import subprocess

from .storage import ASSET_LIMIT, GalleryError, file_digest
from .image_policy import static_image

VIDEO_SUFFIXES = {".mp4"}


def run_tool(tool, args, budget):
    executable = shutil.which(tool)
    if not executable:
        raise GalleryError(f"缺少 {tool}，请安装 FFmpeg 并加入 PATH。")
    budget.check()
    try:
        result = subprocess.run([executable, *args], capture_output=True,
                                stdin=subprocess.DEVNULL, timeout=budget.timeout(float("inf")))
    except subprocess.TimeoutExpired:
        raise GalleryError(f"{tool} 执行超时，请检查当前视频及运行预算。") from None
    except (OSError, subprocess.SubprocessError):
        raise GalleryError(f"{tool} 执行失败或超时。") from None
    if result.returncode:
        raise GalleryError(f"{tool} 无法正常处理视频，请检查原件及编码。")
    return result.stdout


def probe(path, budget):
    try:
        data = json.loads(run_tool("ffprobe", ["-v", "error", "-protocol_whitelist", "file,pipe",
                                                  "-show_format", "-show_streams", "-of", "json", str(path)], budget))
        if "mp4" not in data["format"]["format_name"].split(","):
            raise ValueError
        stream = next(s for s in data["streams"] if s["codec_type"] == "video"
                      and not s.get("disposition", {}).get("attached_pic"))
        duration = float(data["format"]["duration"])
        width, height = int(stream["width"]), int(stream["height"])
        if not math.isfinite(duration) or duration <= 0 or width <= 0 or height <= 0 or width * height > 110_000_000:
            raise ValueError
        rotation = next((int(s["rotation"]) for s in stream.get("side_data_list", []) if "rotation" in s), 0)
        if rotation % 180:
            width, height = height, width
        audio = next((s for s in data["streams"] if s["codec_type"] == "audio"), None)
        return {"width": width, "height": height, "durationMs": max(1, round(duration * 1000)),
                "videoIndex": stream["index"], "codec": stream["codec_name"],
                "audio": audio is not None, "audioCodec": audio["codec_name"] if audio else None}
    except (ValueError, TypeError, KeyError, StopIteration, OverflowError):
        raise GalleryError("视频容器、画面或时长无效；待人工复核。") from None


def receipt(path, width, height, budget):
    size, sha = file_digest(path, budget)
    if not 0 < size < ASSET_LIMIT:
        raise GalleryError("视频派生附件为空或达到平台大小上限。")
    return {"url": f"assets/{path.name}", "width": width, "height": height, "bytes": size, "sha256": sha}


def verify_preview(original, preview):
    tolerance = max(250, round(original["durationMs"] * .01))
    if (abs(original["durationMs"] - preview["durationMs"]) > tolerance or
            original["audio"] != preview["audio"] or preview["codec"] != "h264" or
            (preview["audio"] and preview["audioCodec"] != "aac") or
            max(preview["width"], preview["height"]) > 1800):
        raise GalleryError("视频预览时长、音轨、编码或尺寸与预期不同。")


def verify_video(photo, assets, budget):
    variants = photo["variants"]
    original = probe(assets / variants["original"]["url"].rsplit("/", 1)[-1], budget)
    preview = probe(assets / variants["preview"]["url"].rsplit("/", 1)[-1], budget)
    if original["durationMs"] != photo["durationMs"]:
        raise GalleryError("原视频时长与回执不一致。")
    verify_preview(original, preview)
    for name, details in (("original", original), ("preview", preview)):
        if any(details[key] != variants[name][key] for key in ("width", "height")):
            raise GalleryError("视频尺寸与回执不一致。")
    poster = variants["thumbnail"]
    with static_image(assets / poster["url"].rsplit("/", 1)[-1], photo["name"]) as image:
        if (image.width, image.height) != (poster["width"], poster["height"]):
            raise GalleryError("视频封面尺寸与回执不一致。")


def derivatives(source, output, position, budget):
    original = probe(source, budget)
    preview = output / f"{position:03d}-preview.mp4"
    poster = output / f"{position:03d}-thumbnail.webp"
    budget.check(1)
    max_bytes = min(budget.remaining, ASSET_LIMIT - 1, shutil.disk_usage(budget.directory).free - budget.reserve)
    run_tool("ffmpeg", ["-v", "error", "-nostdin", "-xerror", "-protocol_whitelist", "file,pipe",
                         "-i", str(source), "-map", f'0:{original["videoIndex"]}', "-map", "0:a:0?",
                         "-map_metadata", "-1", "-map_chapters", "-1", "-vf",
                         "scale=w='min(1800,iw)':h='min(1800,ih)':force_original_aspect_ratio=decrease:force_divisible_by=2,setsar=1",
                         "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "fast", "-crf", "23", "-threads", "4",
                         "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", "-fs", str(max_bytes),
                         "-n", str(preview)], budget)
    budget.consume(preview.stat().st_size)
    details = probe(preview, budget)
    verify_preview(original, details)
    run_tool("ffmpeg", ["-v", "error", "-nostdin", "-xerror", "-protocol_whitelist", "file,pipe",
                         "-ss", str(min(1, original["durationMs"] / 2000)), "-i", str(preview), "-frames:v", "1",
                         "-vf", "scale=w='min(360,iw)':h='min(360,ih)':force_original_aspect_ratio=decrease",
                         "-c:v", "libwebp", "-quality", "82", "-n", str(poster)], budget)
    budget.consume(poster.stat().st_size)
    with static_image(poster, poster.name) as image:
        thumbnail = receipt(poster, image.width, image.height, budget)
    return original, receipt(preview, details["width"], details["height"], budget), thumbnail
