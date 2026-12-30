"""Small GitHub transport: bounded retries, CAS writes, private draft staging."""
import base64
import hashlib
import json
import os
import re
import tempfile
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, build_opener

from .catalog import REPOSITORY
from .download import HttpsRedirect, read_chunks
from .release import API, NoRedirect, UploadStream, gh_token, retry_delay
from .storage import ASSET_LIMIT, CHUNK, GalleryError, file_digest


class NetworkInterrupted(GalleryError):
    pass


class RemoteError(GalleryError):
    def __init__(self, code, delay=0):
        self.code, self.delay = code, delay
        super().__init__(f"GitHub HTTP {code}；" + (f"至少等待 {delay} 秒后恢复。" if delay else "请检查权限、网络或并发更新。"))


class StageMismatch(GalleryError):
    pass


class ProgressStream(UploadStream):
    def __init__(self, stream, budget, total, progress):
        super().__init__(stream, budget)
        self.total, self.progress, self.done = total, progress, 0
        self.start, self.last = time.monotonic(), 0

    def read(self, size):
        data = super().read(size)
        self.done += len(data)
        now = time.monotonic()
        if now - self.last >= 1 or self.done == self.total:
            self.progress({"bytes": self.done, "total": self.total,
                           "bytesPerSecond": round(self.done / max(.001, now - self.start))})
            self.last = now
        return data


class GitHub:
    def __init__(self, budget):
        budget.progress.phase("读取 GitHub 登录凭据")
        self.budget, self.token = budget, gh_token(budget)
        budget.progress.phase("请求 GitHub API")
        self.opener = build_opener(NoRedirect())

    def headers(self):
        return {"Authorization": f"Bearer {self.token}", "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "chunmomo-gallery-hd"}

    def request(self, endpoint, method="GET", data=None, path=None, progress=None):
        url = endpoint if endpoint.startswith("https://") else API + "/" + endpoint
        if not (url.startswith(API + "/") or url == API or
                url.startswith(f"https://uploads.github.com/repos/{REPOSITORY}/")):
            raise GalleryError("拒绝向其他仓库发送凭据。")
        for attempt in range(2 if method == "GET" else 1):
            self.budget.check()
            headers = self.headers()
            source = None
            try:
                payload = None
                if path:
                    source = path.open("rb")
                    size = os.fstat(source.fileno()).st_size
                    if not 0 < size < ASSET_LIMIT:
                        raise GalleryError("单附件必须小于 2 GiB；进入超大文件队列，不拆分规避限制。")
                    payload = ProgressStream(source, self.budget, size, progress or (lambda _: None))
                    headers.update({"Content-Length": str(size), "Content-Type": "application/octet-stream"})
                elif data is not None:
                    payload = json.dumps(data).encode()
                    headers["Content-Type"] = "application/json"
                request = Request(url, data=payload, method=method, headers=headers)
                with self.opener.open(request, timeout=self.budget.timeout()) as response:
                    raw = b"".join(read_chunks(response, self.budget, 144 * CHUNK + 1))
                    if len(raw) > 144 * CHUNK:
                        raise GalleryError("GitHub元数据超过支持容量，停止并保留任务。")
                    return json.loads(raw) if raw else None
            except HTTPError as error:
                with error:
                    delay = retry_delay(error) or 0
                    remaining = self.budget.deadline - time.monotonic()
                    if method == "GET" and attempt == 0 and 0 < delay <= 30 and delay < remaining:
                        self.budget.progress.phase("等待 GitHub 限流冷却", f"{delay} 秒")
                        time.sleep(delay)
                        self.budget.progress.phase("重试 GitHub 查询")
                        continue
                    raise RemoteError(error.code, delay) from None
            except (OSError, URLError, ValueError) as error:
                if isinstance(getattr(error, "reason", error), TimeoutError):
                    raise NetworkInterrupted("GitHub 网络请求超时；请检查连接后重试。") from None
                raise NetworkInterrupted("GitHub 网络请求中断；状态已保留，请恢复后重试。") from None
            finally:
                if source:
                    source.close()

    def get_content(self, path, branch="main"):
        value = self.request(f"contents/{quote(path, safe='/')}?ref={quote(branch, safe='')}")
        blob = value if value.get("encoding") == "base64" else self.request(f"git/blobs/{value['sha']}")
        if blob.get("encoding") != "base64":
            raise GalleryError("GitHub文件编码不受支持，拒绝不完整索引。")
        return base64.b64decode(blob["content"]), value["sha"]

    def get_file(self, path, branch="main"):
        content, sha = self.get_content(path, branch)
        return json.loads(content), sha

    def get_text(self, path, branch="main"):
        content, sha = self.get_content(path, branch)
        return content.decode("utf-8-sig"), sha

    def commit_index(self, index, parent, *, message="feat: merge verified gallery queue candidates"):
        """CAS the whole main ref, so concurrent policy changes invalidate the write."""
        base = self.request(f"git/commits/{parent}")
        tree = self.request("git/trees", "POST", {"base_tree": base["tree"]["sha"], "tree": [
            {"path": "catalog/index.json", "mode": "100644", "type": "blob",
             "content": json.dumps(index, ensure_ascii=False, indent=2) + "\n"}]})
        commit = self.request("git/commits", "POST", {"message": message,
                              "tree": tree["sha"], "parents": [parent]})
        self.request("git/refs/heads/main", "PATCH", {"sha": commit["sha"], "force": False})
        return commit["sha"]

    def put_file(self, path, value, branch, sha=None, message="chore: persist gallery queue"):
        content = (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode()
        payload = {"message": message, "branch": branch, "content": base64.b64encode(content).decode()}
        if sha:
            payload["sha"] = sha
        return self.request(f"contents/{quote(path, safe='/')}", "PUT", payload)

    def ensure_branch(self, branch):
        try:
            self.request(f"git/ref/heads/{branch}")
        except RemoteError as error:
            if error.code != 404:
                raise
            head = self.request("git/ref/heads/main")["object"]["sha"]
            try:
                self.request("git/refs", "POST", {"ref": f"refs/heads/{branch}", "sha": head})
            except RemoteError as conflict:
                if conflict.code != 422:
                    raise
                self.request(f"git/ref/heads/{branch}")

    def releases(self):
        page = 1
        while True:
            rows = self.request(f"releases?per_page=100&page={page}")
            yield from rows
            if len(rows) < 100:
                break
            page += 1

    def assets(self, release):
        result, page = {}, 1
        while True:
            rows = self.request(f"releases/{release['id']}/assets?per_page=100&page={page}")
            for asset in rows:
                if asset["name"] in result:
                    raise GalleryError("附件名称冲突，请检查历史上传。")
                result[asset["name"]] = asset
            if len(rows) < 100:
                return result
            page += 1

    def ensure_release(self, tag, *, draft, title=None, target="main"):
        found = next((r for r in self.releases() if r["tag_name"] == tag), None)
        if found:
            if found["draft"] != draft:
                raise GalleryError("暂存位置公开性与预期不同，拒绝上传。")
            return found
        return self.request("releases", "POST", {"tag_name": tag, "target_commitish": target,
                            "name": title or tag, "draft": draft, "make_latest": "false"})

    def stage_candidates(self, album_id, digest):
        base = f"source-{album_id}-{digest}"
        pattern = re.compile(re.escape(base) + r"(?:-retry-([1-9][0-9]*))?")
        candidates = []
        for release in self.releases():
            match = pattern.fullmatch(release["tag_name"])
            if match:
                candidates.append((int(match[1] or 0), release, self.assets(release).get("source.7z")))
        return sorted(candidates, key=lambda row: (row[0], row[1]["id"]))

    def stage(self, path, album_id, size, digest, progress, *, receipt=None, on_action=None):
        def make_receipt(release, asset):
            return {"releaseId": release["id"], "assetId": asset["id"], "size": size,
                    "sha256": digest, "draft": True, "tag": release["tag_name"]}

        invalid_receipt = None
        if receipt:
            try:
                expected = re.escape(f"source-{album_id}-{digest}") + r"(?:-retry-[1-9][0-9]*)?"
                if (receipt["size"], receipt["sha256"]) != (size, digest) or not re.fullmatch(expected, receipt["tag"]):
                    raise StageMismatch("旧回执与任务摘要不一致。")
                self.verify_stage(receipt)
                if on_action:
                    on_action("reused")
                return receipt
            except StageMismatch as error:
                invalid_receipt = error
            except RemoteError as error:
                if error.code != 404:
                    raise
                invalid_receipt = error
        candidates = self.stage_candidates(album_id, digest)
        for _, release, asset in candidates:
            if release["draft"] and asset and asset.get("state") == "uploaded" and (
                    asset.get("size"), asset.get("digest")) == (size, "sha256:" + digest):
                result = make_receipt(release, asset)
                self.verify_stage(result)
                if on_action:
                    on_action("reused")
                return result
        if invalid_receipt:
            raise invalid_receipt
        if any(not release["draft"] or (asset and asset.get("state") != "starter")
               for _, release, asset in candidates):
            raise GalleryError("历史源包草稿公开性或附件摘要异常；请先诊断。")
        available = next((release for _, release, asset in candidates if not asset), None)
        if available is None:
            base = f"source-{album_id}-{digest}"
            tag = base if not candidates else base + "-retry-" + str(candidates[-1][0] + 1)
            available = self.ensure_release(tag, draft=True)
        # Re-read after selecting an empty draft; another process may have uploaded.
        asset = self.assets(available).get("source.7z")
        if asset:
            self.check_asset(asset, size, digest)
            if on_action:
                on_action("reused")
        else:
            if not path or file_digest(path, self.budget) != (size, digest):
                raise GalleryError("源文件不存在或已变化；保留原任务，不上传。")
            if on_action:
                on_action("transferred")
            url = available["upload_url"].split("{")[0] + "?" + urlencode({"name": "source.7z"})
            asset = self.request(url, "POST", path=path, progress=progress)
        result = make_receipt(available, asset)
        self.verify_stage(result)
        return result

    @staticmethod
    def check_asset(asset, size, digest):
        if asset.get("state") != "uploaded" or asset.get("size") != size or asset.get("digest") != "sha256:" + digest:
            raise StageMismatch("远端源包状态、大小或 SHA-256 不一致；禁止清理或处理。")

    def verify_stage(self, receipt):
        release = self.request(f"releases/{int(receipt['releaseId'])}")
        if receipt.get("draft") is not True or not release["draft"] or release["tag_name"] != receipt["tag"]:
            raise StageMismatch("原包暂存不再是预期私有草稿，停止。")
        asset = self.request(f"releases/assets/{int(receipt['assetId'])}")
        if self.assets(release).get("source.7z", {}).get("id") != asset["id"]:
            raise StageMismatch("暂存附件不属于原回执 Release。")
        self.check_asset(asset, receipt["size"], receipt["sha256"])
        return asset

    def download_stage(self, receipt, output):
        self.budget.progress.phase("核验远端暂存回执", output.name)
        self.verify_stage(receipt)
        if output.exists():
            if file_digest(output, self.budget) == (receipt["size"], receipt["sha256"]):
                return
            raise GalleryError("已有下载摘要不一致，保留文件并停止。")
        output.parent.mkdir(parents=True, exist_ok=True)
        self.budget.check(receipt["size"], directory=output.parent)
        headers = self.headers()
        headers["Accept"] = "application/octet-stream"
        request = Request(API + f"/releases/assets/{int(receipt['assetId'])}", headers=headers)
        self.budget.progress.phase("连接 GitHub 暂存下载", output.name)
        try:
            try:
                response = self.opener.open(request, timeout=self.budget.timeout())
            except HTTPError as redirect:
                with redirect:
                    if redirect.code not in (301, 302, 303, 307, 308):
                        raise RemoteError(redirect.code, retry_delay(redirect) or 0) from None
                    location = redirect.headers.get("Location", "")
                    from .download import safe_url
                    if not safe_url(location):
                        raise GalleryError("暂存下载地址无效。")
                # Never forward the token to the signed object-storage URL.
                response = build_opener(HttpsRedirect()).open(Request(location), timeout=self.budget.timeout())
            with response:
                self.budget.progress.phase("下载并核验暂存源包", output.name)
                with tempfile.NamedTemporaryFile(dir=output.parent, prefix=".stage-",
                                                 suffix=".partial", delete=False) as stream:
                    partial = Path(stream.name)
                    digest, size = hashlib.sha256(), 0
                    for chunk in read_chunks(response, self.budget):
                        self.budget.consume(len(chunk), directory=output.parent)
                        size += len(chunk)
                        if size > receipt["size"]:
                            raise GalleryError("远端下载超过预期长度。")
                        digest.update(chunk)
                        stream.write(chunk)
                        self.budget.progress.update(size, receipt["size"], name=output.name, unit="B", transfer=True)
            if (size, digest.hexdigest()) != (receipt["size"], receipt["sha256"]):
                raise GalleryError("实际下载 SHA-256 不一致。")
            self.budget.check_time()
            if os.name == "nt":
                partial.rename(output)  # Windows rename fails if the destination already exists.
            else:
                os.link(partial, output)
                partial.unlink()
        except TimeoutError:
            raise GalleryError("暂存下载超时；如已写入，部分下载保留为 .partial，可按原命令重试。") from None
        except (OSError, URLError):
            raise GalleryError("暂存下载中断；检查目标及网络后重试，已写入的部分下载保留为 .partial。") from None

    def dispatch(self, workflow):
        self.request(f"actions/workflows/{workflow}/dispatches", "POST", {"ref": "main"})
