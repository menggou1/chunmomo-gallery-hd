import hashlib
import os
import re
import tempfile
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .storage import CHUNK, GalleryError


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


def fetch_url(url, output, expected, budget):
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
            with opener.open(request, timeout=30) as response:
                size = response.headers.get("Content-Length")
                if size:
                    budget.check(int(size))
                while chunk := response.read(CHUNK):
                    budget.consume(len(chunk))
                    digest.update(chunk)
                    stream.write(chunk)
        if digest.hexdigest() != expected.lower():
            raise GalleryError("下载内容的 SHA-256 与预期不符。")
        os.link(path, output)
    except (OSError, ValueError):
        raise GalleryError("下载失败，请检查网络、链接有效期、文件系统和目标文件。") from None
    finally:
        Path(path).unlink(missing_ok=True)
