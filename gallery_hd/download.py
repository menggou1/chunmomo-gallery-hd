import hashlib
import os
import re
import tempfile
from http.client import IncompleteRead
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .storage import CHUNK, GalleryError


class DownloadInterrupted(GalleryError):
    pass


def read_chunks(response, budget, limit=None):
    """Check the deadline between socket reads, even on a slow trickle."""
    while limit is None or limit > 0:
        budget.check_time()
        chunk = response.read1(CHUNK if limit is None else min(CHUNK, limit))
        budget.check_time()
        if not chunk:
            return
        yield chunk
        if limit is not None:
            limit -= len(chunk)


def safe_url(url):
    parsed = urlsplit(url)
    return (
        parsed.scheme == "https" and bool(parsed.hostname)
        and not parsed.username and not parsed.password and not parsed.fragment
        and "\r" not in url and "\n" not in url
    )


class HttpsRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not safe_url(newurl):
            raise GalleryError("输入下载重定向到不受支持的地址。")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch_source(output, expected, budget):
    return fetch_url(os.environ.get("GALLERY_SOURCE_URL", ""), output, expected, budget)


def fetch_url(url, output, expected, budget, *, expected_size=None):
    if not re.fullmatch(r"[0-9a-fA-F]{64}", expected):
        raise GalleryError("请输入完整的 SHA-256。")
    try:
        if not safe_url(url):
            raise GalleryError("请通过 GALLERY_SOURCE_URL 提供有效的 HTTPS 下载地址。")
    except ValueError:
        raise GalleryError("下载地址无效。") from None
    if output.exists():
        raise GalleryError("下载目标已存在；请使用新路径。")
    output.parent.mkdir(parents=True, exist_ok=True)
    opener = build_opener(HttpsRedirect())
    fd, path = tempfile.mkstemp(prefix=".fetch-", dir=output.parent)
    try:
        digest = hashlib.sha256()
        with os.fdopen(fd, "wb") as stream:
            request = Request(url, headers={"User-Agent": "chunmomo-gallery-hd"})
            budget.progress.phase("连接 HTTPS 下载源", output.name)
            with opener.open(request, timeout=budget.timeout()) as response:
                written = 0
                size = response.headers.get("Content-Length")
                if size:
                    if expected_size is not None and int(size) != expected_size:
                        raise GalleryError("附件 Content-Length 与索引不一致。")
                    budget.check(int(size))
                total = int(size) if size else expected_size
                budget.progress.phase("下载并计算 SHA-256", output.name)
                for chunk in read_chunks(response, budget):
                    written += len(chunk)
                    if expected_size is not None and written > expected_size:
                        raise GalleryError("附件大小超过索引回执。")
                    budget.consume(len(chunk))
                    digest.update(chunk)
                    stream.write(chunk)
                    budget.progress.update(written, total, name=output.name, unit="B", transfer=True)
        if total is not None and written != total:
            raise GalleryError("下载内容的大小与索引不一致。")
        if digest.hexdigest() != expected.lower():
            raise GalleryError("下载内容的 SHA-256 与预期不符。")
        os.link(path, output)
    except HTTPError as error:
        from .release import ReleaseRateLimit, retry_delay
        with error:
            delay = retry_delay(error)
            if delay:
                raise ReleaseRateLimit(delay) from None
        if error.code in (408, 500, 502, 503, 504):
            raise DownloadInterrupted(f"下载返回 HTTP {error.code}。") from None
        raise GalleryError(f"下载返回 HTTP {error.code}，请检查链接或网络。") from None
    except (TimeoutError, URLError, ConnectionError, IncompleteRead) as error:
        raise DownloadInterrupted(f"下载连接中断（{type(error).__name__}）。") from None
    except (OSError, ValueError):
        raise GalleryError("下载失败，请检查网络、链接有效期、文件系统和目标文件。") from None
    finally:
        Path(path).unlink(missing_ok=True)
