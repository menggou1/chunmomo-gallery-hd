import json
import logging
import os
import re
import shutil
import subprocess
import time
from email.utils import parsedate_to_datetime
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .catalog import INDEX, REPOSITORY, TAG, album_revision_sha, asset_name, empty_index, merge_album, valid_release_url, validate_index
from .download import read_chunks
from .processor import record_state, verify_prepared
from .storage import GalleryError, exclusive, file_digest, read_json, write_json

API = f"https://api.github.com/repos/{REPOSITORY}"
MIME = {".jpg": "image/jpeg", ".png": "image/png", ".webp": "image/webp", ".mp4": "video/mp4"}
UPLOAD_ATTEMPTS = 3


class ReleaseRateLimit(GalleryError):
    def __init__(self, delay):
        self.delay = delay
        super().__init__(f"GitHub 限流，请至少等待 {delay} 秒后重试。")


class ReleaseInterrupted(GalleryError):
    pass


class UploadInterrupted(ReleaseInterrupted):
    pass


def empty_starter(asset):
    return asset.get("state") == "starter" and type(asset.get("size")) is int and asset["size"] == 0


def repairable(asset, recover_nonzero):
    return empty_starter(asset) or (
        recover_nonzero and asset.get("state") == "starter"
        and type(asset.get("size")) is int and asset["size"] > 0
        and asset.get("digest") is None)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class UploadStream:
    def __init__(self, stream, budget):
        self.stream = stream
        self.budget = budget

    def read(self, size):
        self.budget.check_time()
        return self.stream.read(size)


def gh_token(budget=None):
    token = os.environ.get("GH_TOKEN")
    if token:
        return token
    gh = shutil.which("gh")
    if not gh and os.name == "nt":
        candidate = Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "GitHub CLI/gh.exe"
        if candidate.is_file():
            gh = str(candidate)
    if gh:
        try:
            output = subprocess.run(
                [gh, "auth", "token", "--hostname", "github.com"], capture_output=True, text=True,
                stdin=subprocess.DEVNULL, timeout=budget.timeout(15) if budget else 15, check=True,
            )
            if output.stdout.strip():
                return output.stdout.strip()
        except subprocess.TimeoutExpired:
            raise GalleryError("读取 GitHub CLI 登录凭据超时，请检查 gh 登录状态。") from None
        except (OSError, subprocess.SubprocessError):
            pass
    raise GalleryError("GitHub CLI 未登录，且未设置 GH_TOKEN。")


def retry_delay(error):
    if error.code not in (403, 429):
        return None
    retry = error.headers.get("Retry-After")
    reset = error.headers.get("X-RateLimit-Reset")
    try:
        if retry:
            seconds = float(retry) if retry.isdigit() else parsedate_to_datetime(retry).timestamp() - time.time()
            return max(1, round(seconds) + 1)
        if reset and error.headers.get("X-RateLimit-Remaining") == "0":
            return max(1, int(reset) - int(time.time()) + 1)
    except (TypeError, ValueError, OverflowError):
        pass
    if error.code == 429 or b"secondary rate limit" in error.read(8192).lower():
        return 60
    return None


class GitHubRelease:
    def __init__(self, tag, budget, *, recovery=None):
        self.recovery = recovery
        if not TAG.fullmatch(tag):
            raise GalleryError("Release tag 仅支持字母、数字、点、下划线和连字符。")
        self.tag = tag
        self.budget = budget
        budget.progress.phase("读取 GitHub 登录凭据")
        self.token = gh_token(budget)
        budget.progress.phase("核验 GitHub Release")
        self.opener = build_opener(NoRedirect())
        self.last_upload = None
        if self.request(API)["private"]:
            raise GalleryError("目标仓库必须公开，Pages 才能直接使用 Release 资源。")
        release = self.request(f"{API}/releases/tags/{quote(tag)}")
        if release["draft"] or release["tag_name"] != tag:
            raise GalleryError("请选择已发布、可追加附件的 Release。")
        release_id = int(release["id"])
        self.assets_url = f"{API}/releases/{release_id}/assets"
        self.upload_url = f"https://uploads.github.com/repos/{REPOSITORY}/releases/{release_id}/assets"

    def request(self, url, path=None, *, method="GET"):
        attempts = 2 if path is None and method == "GET" else 1
        for attempt in range(attempts):
            self.budget.check()
            try:
                if path is None:
                    return self.open_json(url, method=method)
                with path.open("rb") as source:
                    stream = UploadStream(source, self.budget)
                    return self.open_json(url, stream, os.fstat(source.fileno()).st_size, MIME[path.suffix], method="POST")
            except HTTPError as error:
                with error:
                    delay = retry_delay(error)
                    if delay is not None:
                        remaining = self.budget.deadline - time.monotonic()
                        if attempt + 1 < attempts and delay < remaining and delay <= 60:
                            self.budget.progress.phase("等待 GitHub 限流冷却", f"{delay} 秒")
                            time.sleep(delay)
                            self.budget.progress.phase("重试 GitHub Release 查询")
                            continue
                        raise ReleaseRateLimit(delay) from None
                    if error.code in (408, 500, 502, 503, 504):
                        if path is not None:
                            raise UploadInterrupted(f"GitHub 上传返回 HTTP {error.code}。") from None
                        if attempt + 1 < attempts:
                            logging.warning("Release 查询 HTTP %s，5 秒后重试一次。", error.code)
                            time.sleep(self.budget.timeout(5))
                            continue
                    raise GalleryError(f"GitHub 返回 HTTP {error.code}，请检查权限、Release 和同名附件。") from None
            except (OSError, URLError, ValueError, HTTPException):
                if attempt + 1 < attempts:
                    logging.warning("Release 查询中断，5 秒后重试一次。")
                    time.sleep(self.budget.timeout(5))
                    continue
                error_type = UploadInterrupted if path is not None else ReleaseInterrupted
                raise error_type("GitHub 请求中断或返回无效数据；请检查网络后重试核对。") from None

    def open_json(self, url, source=None, length=None, mime=None, *, method="GET"):
        headers = {
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {self.token}",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "chunmomo-gallery-hd",
        }
        if source is not None:
            headers.update({"Content-Length": str(length), "Content-Type": mime})
        request = Request(url, data=source, headers=headers, method=method)
        with self.opener.open(request, timeout=self.budget.timeout(120 if source is not None else 30)) as response:
            raw = b"".join(read_chunks(response, self.budget, 8 * 1024 ** 2 + 1))
            if len(raw) > 8 * 1024 ** 2:
                raise GalleryError("GitHub Release 响应超过容量上限。")
            if method == "DELETE":
                if response.status != 204:
                    raise GalleryError("GitHub 未确认删除占位项，停止并重新核查。")
                return None
            return json.loads(raw)

    def list_assets(self):
        found = {}
        page = 1
        while True:
            assets = self.request(f"{self.assets_url}?per_page=100&page={page}")
            for entry in assets:
                if entry["name"] in found:
                    raise GalleryError("GitHub 附件分页存在重复名称，请稍后重试。")
                found[entry["name"]] = entry
            if len(assets) < 100:
                return found
            page += 1

    def upload(self, path):
        if self.last_upload is not None:
            time.sleep(max(0, 1 - (time.monotonic() - self.last_upload)))
        try:
            self.request(f"{self.upload_url}?{urlencode({'name': path.name})}", path)
        finally:
            self.last_upload = time.monotonic()

    def delete_empty_starter(self, name, asset):
        if not empty_starter(asset):
            raise GalleryError(f"远端附件 {name} 不是零字节 starter，保留并停止。")
        endpoint = f"{API}/releases/assets/{int(asset['id'])}"
        current = self.request(endpoint)
        if current.get("id") != asset["id"] or current.get("name") != name or not empty_starter(current):
            raise GalleryError(f"远端附件 {name} 已变化，保留并停止。")
        logging.warning("清理远端零字节 starter 附件 %s（ID %s）", name, asset["id"])
        self.request(endpoint, method="DELETE")

    def replace_starter(self, path, expected, asset):
        if empty_starter(asset):
            return self.delete_empty_starter(path.name, asset)
        if not repairable(asset, self.recovery is not None) or asset["name"] != path.name:
            raise GalleryError("附件不符合占位恢复条件。")
        directory = self.recovery / self.tag / str(int(asset["id"]))
        directory.mkdir(parents=True, exist_ok=True)
        backup = directory / path.name
        identity = (expected["bytes"], expected["sha256"])
        if file_digest(path, self.budget) != identity:
            raise GalleryError("本地附件已变化，停止恢复。")
        if not backup.exists():
            self.budget.consume(identity[0], directory=directory)
            with path.open("rb") as source, backup.open("xb") as target:
                shutil.copyfileobj(source, target)
        if backup.samefile(path) or file_digest(backup, self.budget) != identity:
            raise GalleryError("恢复副本核验失败，保留远端附件。")
        write_json(directory / "receipt.json", {"asset": asset, "expected": expected})
        endpoint = f"{API}/releases/assets/{int(asset['id'])}"
        current = self.request(endpoint)
        if any(current.get(k) != asset.get(k) for k in ("id", "name", "state", "size", "digest", "updated_at")):
            raise GalleryError("远端占位已变化，停止并重新核对。")
        logging.warning("已核验恢复副本，清理 starter %s，ID %s", path.name, asset["id"])
        self.request(endpoint, method="DELETE")


def verified_url(tag, name, actual, expected, *, allow_missing_digest=False):
    if actual and actual.get("state") == "starter" and not empty_starter(actual):
        raise GalleryError(f"远端附件 {name} 为非零字节或大小未知的 starter，保留并停止；请核查原始回执。")
    if (
        not actual
        or actual.get("state") != "uploaded"
        or actual.get("size") != expected["bytes"]
        or (actual.get("digest") != "sha256:" + expected["sha256"]
            and not (allow_missing_digest and actual.get("digest") is None))
        or not valid_release_url(actual.get("browser_download_url", ""), name)
        or actual["browser_download_url"].split("/")[-2] != tag
    ):
        raise GalleryError(f"远端附件 {name} 的状态、大小、SHA-256 或 URL 不符合回执。")
    return actual["browser_download_url"]


def verify_remote(release, assets, *, allow_missing_digest=False):
    remote = release.list_assets()
    return {name: verified_url(release.tag, name, remote.get(name), asset,
                               allow_missing_digest=allow_missing_digest)
            for name, asset in assets.items()}


def upload_with_recovery(release, path, expected, existing):
    for attempt in range(1, UPLOAD_ATTEMPTS + 1):
        if existing is not None:
            if not repairable(existing, release.recovery is not None):
                verified_url(release.tag, path.name, existing, expected)
                return
            release.replace_starter(path, expected, existing)
        try:
            release.upload(path)
            return
        except UploadInterrupted as error:
            logging.warning("附件 %s 第 %s/%s 次上传失败：%s", path.name, attempt, UPLOAD_ATTEMPTS, error)
            time.sleep(release.budget.timeout(5 * attempt))
            # A lost response may still have committed the asset. Query before retrying.
            existing = release.list_assets().get(path.name)
            if existing is not None and not repairable(existing, release.recovery is not None):
                verified_url(release.tag, path.name, existing, expected)
                return
            if attempt == UPLOAD_ATTEMPTS:
                raise


def publish(batch, index_path, release, budget, *, upload_missing=True):
    if not re.fullmatch(r"album-" + re.escape(batch.name) + r"-hd-v[1-9][0-9]*", release.tag):
        raise GalleryError("发布标签须为 album-<相册ID>-hd-v<版本>，例如 album-002-hd-v1。")
    with exclusive(batch / ".lock", budget):
        state = read_json(batch / "state.json")
        if state.get("release", release.tag) != release.tag:
            raise GalleryError("同一批次须用原 Release 续传；更换 Release 请使用新工作目录。")
        try:
            if state.get("metadataRepair"):
                raise GalleryError("历史净化须通过 repair-metadata.yml 验证恢复来源并发布。")
            prepared, assets = verify_prepared(batch, budget)
            if upload_missing and any("sourceSHA256" not in photo for photo in prepared["albums"][0]["photos"]):
                raise GalleryError("旧回执缺少元数据净化记录，请使用原包重新 prepare。")
            for photo in prepared["albums"][0]["photos"]:
                for variant, asset in photo["variants"].items():
                    expected = f'{photo["position"]:03d}-{variant}.' + asset_name(asset).rsplit(".", 1)[-1]
                    if asset_name(asset) != expected:
                        raise GalleryError("旧摘要命名回执仅供读取；请在新工作目录重新 prepare 后发布。")
            if index_path.exists():
                validate_index(read_json(index_path))
            if upload_missing:
                budget.progress.phase("读取 Release 既有附件", release.tag)
                record_state(batch, release=release.tag)
                existing = release.list_assets()
                for name in assets.keys() & existing.keys():
                    if not repairable(existing[name], release.recovery is not None):
                        verified_url(release.tag, name, existing[name], assets[name])
                budget.progress.phase("发布处理后的附件", release.tag)
                for number, name in enumerate(sorted(assets)):
                    budget.progress.update(number, len(assets), name=name)
                    if name in existing and not repairable(existing[name], release.recovery is not None):
                        continue
                    budget.check()
                    path = batch / "prepared/assets" / name
                    try:
                        upload_with_recovery(release, path, assets[name], existing.get(name))
                    except UploadInterrupted:
                        if release.recovery is None:
                            raise
                        logging.warning("附件 %s 连续中断，等待 60 秒后重新核对并进行最后一轮补传。", name)
                        time.sleep(budget.timeout(60))
                        upload_with_recovery(release, path, assets[name], release.list_assets().get(name))
                record_state(batch, "uploaded")
                budget.progress.update(len(assets), len(assets))
            budget.progress.phase("核验已发布附件", release.tag)
            urls = verify_remote(release, assets)
            record_state(batch, "verified", release=release.tag)
            album = prepared["albums"][0]
            for photo in album["photos"]:
                for asset in photo["variants"].values():
                    asset["url"] = urls[asset_name(asset)]
            budget.progress.phase("合并已核验相册索引", batch.name)
            index = update_index(index_path, album, require_repair_base=index_path.resolve() == INDEX.resolve(),
                                 budget=budget)
            record_state(batch, "indexed", assets=len(assets))
            return index
        except (GalleryError, OSError, ValueError) as error:
            record_state(batch, failure=str(error) if isinstance(error, GalleryError) else type(error).__name__)
            raise


def verify_catalog(index, budget, *, allow_missing_digest=False):
    releases = {}
    for album in index["albums"]:
        for photo in album["photos"]:
            for asset in photo["variants"].values():
                tag, name = asset["url"].rsplit("/", 2)[1:]
                releases.setdefault(tag, {})[name] = asset
    count = 0
    for tag, assets in releases.items():
        urls = verify_remote(GitHubRelease(tag, budget), assets, allow_missing_digest=allow_missing_digest)
        if any(urls[name] != asset["url"] for name, asset in assets.items()):
            raise GalleryError("索引地址与远端附件地址不一致。")
        count += len(assets)
    return count


def update_index(index_path, album, *, require_repair_base=False, budget=None):
    with exclusive(index_path.with_suffix(index_path.suffix + ".lock"), budget):
        index = read_json(index_path) if index_path.exists() else empty_index()
        validate_index(index)
        base_sha = album.get("metadataRepairBaseSHA256")
        if base_sha:
            existing = next((item for item in index["albums"] if item["id"] == album["id"]), None)
            if existing is None and require_repair_base:
                raise GalleryError("待修复相册已从正式索引移除，停止合并。")
            if existing is not None and album_revision_sha(existing) not in (base_sha, album_revision_sha(album)):
                raise GalleryError("历史相册在扫描后已变更，停止合并并重新扫描。")
        index = merge_album(index, album)
        validate_index(index)
        write_json(index_path, index)
    return index


def apply_candidate(candidate_path, index_path, album_id, budget):
    if candidate_path.resolve() == index_path.resolve():
        raise GalleryError("候选索引须与正式索引分开保存。")
    candidate = read_json(candidate_path)
    validate_index(candidate)
    album = next((entry for entry in candidate["albums"] if entry["id"] == album_id), None)
    if album is None:
        raise GalleryError("候选索引中找不到指定相册。")
    single = merge_album(empty_index(), album)
    count = verify_catalog(single, budget)
    index = update_index(index_path, album, require_repair_base=True, budget=budget)
    return {"applied": album_id, "albums": len(index["albums"]), "verifiedAssets": count}
