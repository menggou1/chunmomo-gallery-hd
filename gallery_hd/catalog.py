import hashlib
import json
import re
import unicodedata
from pathlib import Path
from urllib.parse import urlsplit

from jsonschema import Draft202012Validator

from .storage import GalleryError, read_json

ROOT = Path(__file__).resolve().parents[1]
REPOSITORY = "menggou1/chunmomo-gallery-hd"
INDEX = ROOT / "catalog/index.json"
BATCH_ID = re.compile("[a-z0-9][a-z0-9_-]{0,63}")
TAG = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
FILE_NAME = re.compile(r"(?:[0-9a-f]{64}|[0-9]{3,}-(?:original|preview|thumbnail))\.(?:jpg|png|webp|mp4)")
SCHEMA = read_json(ROOT / "catalog/index.schema.json")
LABELS = tuple(SCHEMA["$defs"]["album"]["properties"]["source"]["properties"]["label"]["enum"])
VALIDATOR = Draft202012Validator(SCHEMA)


def natural_key(value):
    normalized = unicodedata.normalize("NFC", value).casefold()
    tokens = re.split(r"([0-9]+)", normalized)
    key = tuple((1, int(part), len(part)) if part.isascii() and part.isdigit() else (0, part) for part in tokens)
    return key, normalized, value


def empty_index():
    return {"schemaVersion": 1, "albums": []}


def asset_name(asset):
    return asset["url"].rsplit("/", 1)[-1]


def valid_release_url(url, name):
    parsed = urlsplit(url)
    parts = parsed.path.split("/")
    return (
        parsed.scheme == "https"
        and parsed.netloc == "github.com"
        and not parsed.query and not parsed.fragment
        and len(parts) == 7
        and "/".join(parts[1:3]) == REPOSITORY
        and parts[3:5] == ["releases", "download"]
        and TAG.fullmatch(parts[5])
        and url == f"https://github.com/{REPOSITORY}/releases/download/{parts[5]}/{name}"
    )


def source_identity(photo):
    baseline = photo.get("historicalMetadata", photo["variants"]["original"])
    return photo.get("sourceSHA256", baseline["sha256"])


def validate_index(index, *, local=False):
    error = next(VALIDATOR.iter_errors(index), None)
    if error:
        location = ".".join(str(part) for part in error.absolute_path) or "root"
        raise GalleryError(f"索引与 v1 schema 不一致（{location}）。")
    # Public/local entry points must also reject legacy exact matches.
    from .exclusions import Exclusions
    exclusions = Exclusions()
    forbidden = {rule["sha256"] for rule in exclusions.rules
                 if exclusions.decisions.get(rule["sha256"]) != "include"}
    forbidden.update(sha for sha, decision in exclusions.decisions.items() if decision == "exclude")
    if any(source_identity(photo) in forbidden or photo["variants"]["original"]["sha256"] in forbidden
           for album in index["albums"] for photo in album["photos"]):
        raise GalleryError("索引包含当前规则排除的图片；请从原始资料重新处理。")
    album_ids = set()
    urls = {}
    album_order = [album["id"] for album in index["albums"]]
    if album_order != sorted(album_order, key=natural_key):
        raise GalleryError("索引相册未按 ID 自然排序。")
    for position, album in enumerate(index["albums"], 1):
        if not BATCH_ID.fullmatch(album["id"]) or album["id"] in album_ids or album["position"] != position:
            raise GalleryError("索引中相册 ID 或排序位置无效。")
        album_ids.add(album["id"])
        recovery = album.get("metadataRepairRecovery")
        if recovery:
            base = album.get("metadataRepairBaseSHA256")
            if not base or (recovery["status"] == "unavailable" and (
                recovery["backupRelease"] != f"metadata-backup-{base}" or
                recovery["backupVerifiedAssets"] != 3 * len(album["photos"])
            )):
                raise GalleryError("历史相册恢复回执与基线或附件清单不同。")
        photo_ids = set()
        photo_order = [photo["name"] for photo in album["photos"]]
        if photo_order != sorted(photo_order, key=natural_key):
            raise GalleryError("索引图片未按名称自然排序。")
        for photo_position, photo in enumerate(album["photos"], 1):
            if photo["id"] in photo_ids or photo["position"] != photo_position:
                raise GalleryError("索引中图片 ID 或排序位置无效。")
            photo_ids.add(photo["id"])
            original = photo["variants"]["original"]
            history = photo.get("historicalMetadata")
            if history:
                from .sanitize import confirmed
                if (photo.get("mediaType") == "video" or not album.get("metadataRepairBaseSHA256")
                        or (not local and recovery is None)):
                    raise GalleryError("历史净化回执须有图片基线，正式索引还须有恢复记录。")
                if any(not confirmed(value) for change in history["removed"] for value in change["removed"]):
                    raise GalleryError("历史净化回执包含未确认的删除值。")
                changed = history["sha256"] != original["sha256"]
                if changed != bool(history["removed"]) or (not changed and history["bytes"] != original["bytes"]):
                    raise GalleryError("历史附件前后摘要与净化回执不一致。")
            metadata_fields = {"sourceSHA256", "sourceBytes", "metadataRemoved"}
            if metadata_fields & photo.keys():
                if not metadata_fields <= photo.keys():
                    raise GalleryError("图片净化回执字段不完整。")
                from .sanitize import confirmed
                if any(not confirmed(value) for change in photo["metadataRemoved"] for value in change["removed"]):
                    raise GalleryError("图片净化回执包含未确认的删除值。")
                baseline = history or original
                changed = photo["sourceSHA256"] != baseline["sha256"]
                if changed != bool(photo["metadataRemoved"]) or (not changed and photo["sourceBytes"] != baseline["bytes"]):
                    raise GalleryError("图片净化前后摘要与命中记录不一致。")
            video = photo.get("mediaType") == "video"
            if video and ("durationMs" not in photo or not metadata_fields <= photo.keys() or photo["metadataRemoved"]):
                raise GalleryError("视频时长或原件完整性回执缺失。")
            if not video and "durationMs" in photo:
                raise GalleryError("图片回执不应包含视频时长。")
            for variant, asset in photo["variants"].items():
                url = asset["url"]
                name = asset_name(asset)
                legacy = name == asset["sha256"] + "." + name.rsplit(".", 1)[-1]
                expected = f"{photo_position:03d}-{variant}." + name.rsplit(".", 1)[-1]
                if not FILE_NAME.fullmatch(name) or (not legacy and name != expected):
                    raise GalleryError("索引附件名与图片序号、类型或旧版摘要不一致。")
                valid_url = url == f"assets/{name}" if local else valid_release_url(url, name)
                if not valid_url:
                    raise GalleryError("索引包含无效的资源 URL。")
                if not local and not legacy and not re.fullmatch(r"album-" + re.escape(album["id"]) + r"-hd-v[1-9][0-9]*", urlsplit(url).path.split("/")[-2]):
                    raise GalleryError("新附件须使用 album-<相册ID>-hd-v<版本> 标签。")
                limit = {"thumbnail": 360, "preview": 1800}.get(variant)
                expected_video = video and variant in ("original", "preview")
                if name.endswith(".mp4") != expected_video:
                    raise GalleryError("媒体类型与附件扩展名不一致。")
                if limit and ((not expected_video and not name.endswith(".webp")) or max(asset["width"], asset["height"]) > limit):
                    raise GalleryError("索引派生物尺寸或格式超限。")
                properties = {key: value for key, value in asset.items() if key != "url"}
                if urls.setdefault(url, properties) != properties:
                    raise GalleryError("同一资源 URL 对应了不同元数据。")


def album_revision_sha(album):
    revision = {key: value for key, value in album.items() if key != "position"}
    payload = json.dumps(revision, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def merge_album(index, album):
    albums = [item for item in index["albums"] if item["id"] != album["id"]]
    albums.append(album)
    albums.sort(key=lambda item: natural_key(item["id"]))
    return {
        "schemaVersion": 1,
        "albums": [{**entry, "position": position} for position, entry in enumerate(albums, 1)],
    }
