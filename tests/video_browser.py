"""Real HTTP playback, seek and original download acceptance for a prepared video album."""
import argparse
import mimetypes
import re
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import urljoin, urlsplit, urlunsplit

from playwright.sync_api import expect, sync_playwright

from gallery_hd.storage import file_digest, read_json, write_json


class MediaHandler(SimpleHTTPRequestHandler):
    def send_head(self):
        self.remaining = None
        path = Path(self.translate_path(self.path))
        match = re.fullmatch(r"bytes=(\d+)-(\d*)", self.headers.get("Range", ""))
        if path.suffix.lower() != ".mp4" or not path.is_file() or not match:
            return super().send_head()
        size = path.stat().st_size
        start = int(match[1])
        end = min(int(match[2]) if match[2] else size - 1, size - 1)
        if start > end:
            self.send_response(416)
            self.send_header("Content-Range", f"bytes */{size}")
            self.end_headers()
            return None
        self.remaining = end - start + 1
        source = path.open("rb")
        source.seek(start)
        self.send_response(206)
        self.send_header("Content-Type", mimetypes.guess_type(path)[0] or "video/mp4")
        self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.send_header("Content-Length", str(self.remaining))
        self.send_header("Accept-Ranges", "bytes")
        self.end_headers()
        return source

    def copyfile(self, source, outputfile):
        if self.remaining is None:
            return super().copyfile(source, outputfile)
        try:
            while self.remaining:
                chunk = source.read(min(self.remaining, 1024 * 1024))
                if not chunk:
                    break
                outputfile.write(chunk)
                self.remaining -= len(chunk)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass  # Browsers legitimately cancel a range when the user seeks.


def safe_media_url(url):
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))


def accept(site, album_id, browser_path, report, *, site_url=None, index_path=None):
    index = read_json(index_path if site_url else site / "index.json")
    album = next(album for album in index["albums"] if album["id"] == album_id)
    videos = [(i, photo) for i, photo in enumerate(album["photos"]) if photo.get("mediaType") == "video"]
    if not videos:
        raise ValueError("No real video assets in the selected album")
    if report.exists():
        raise ValueError("Report already exists")
    server = worker = None
    if site_url:
        origin = site_url.rstrip("/") + "/"
    else:
        server = ThreadingHTTPServer(("127.0.0.1", 0), partial(MediaHandler, directory=site))
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        origin = f"http://127.0.0.1:{server.server_port}/"
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=str(browser_path), args=["--mute-audio"])
            page = browser.new_page(viewport={"width": 390, "height": 844}, accept_downloads=True)
            errors, responses, results = [], [], []
            page.on("pageerror", lambda error: errors.append(str(error)))
            def record_response(response):
                request = response.request
                while request.redirected_from:
                    request = request.redirected_from
                responses.append({"url": safe_media_url(response.url), "requestURL": safe_media_url(request.url),
                                  "status": response.status})

            page.on("response", record_response)
            if site_url:
                page.goto(f"{origin}#album/{album_id}", wait_until="domcontentloaded")
            else:
                page.goto(origin)
                page.locator(f'.album-title[href="#album/{album_id}"]').click()
            expect(page.locator(".photo")).to_have_count(len(album["photos"]))
            for i, photo in videos:
                original = photo["variants"]["original"]
                preview = photo["variants"]["preview"]
                preview_url = urljoin(origin, preview["url"])
                assert not any(r["requestURL"] == preview_url for r in responses)
                page.locator(".photo .open-photo").nth(i).click()
                video = page.locator(".lightbox video")
                expect(video).to_be_visible()
                page.wait_for_function("""() => { const v = document.querySelector('.lightbox video');
                    return v.readyState >= 1 && v.videoWidth > 0 && Number.isFinite(v.duration); }""", timeout=60_000)
                duration = video.evaluate("v => v.duration")
                assert abs(duration * 1000 - photo["durationMs"]) <= max(250, photo["durationMs"] * .01)
                video.evaluate("v => v.play()")
                page.wait_for_function("""() => { const v = document.querySelector('.lightbox video');
                    return v.currentTime > 0 && v.readyState >= 2; }""", timeout=30_000)
                video.evaluate("v => v.pause()")
                assert video.evaluate("v => v.paused")
                target = duration * .65
                video.evaluate("(v, t) => { v.currentTime = t; }", target)
                page.wait_for_function("""t => { const v = document.querySelector('.lightbox video');
                    return !v.seeking && v.readyState >= 2 && Math.abs(v.currentTime - t) < .25; }""", arg=target, timeout=60_000)
                assert video.evaluate("v => v.error === null")
                for width in (390, 320, 1280):
                    page.set_viewport_size({"width": width, "height": 844})
                    page.wait_for_function("w => document.documentElement.scrollWidth === w", arg=width)
                    frame = video.bounding_box()
                    assert frame and frame["x"] >= 0 and frame["x"] + frame["width"] <= width + 1
                link = page.get_by_role("link", name="下载原视频")
                expect(link).to_be_visible()
                with page.expect_download() as download:
                    link.click()
                actual = file_digest(Path(download.value.path()))
                assert actual == (original["bytes"], original["sha256"])
                assert any(r["requestURL"] == preview_url and r["status"] in (200, 206) for r in responses)
                results.append({"name": photo["name"], "duration": duration, "seek": target,
                                "downloadSHA256": actual[1], "bytes": actual[0],
                                "downloadURL": safe_media_url(download.value.url)})
                page.get_by_role("button", name="关闭").click()
                expect(page.locator(".lightbox video")).to_have_count(0)
            assert not errors, errors
            write_json(report, {"album": album_id, "videos": results, "mediaCount": len(album["photos"]),
                                "responses": responses, "pageErrors": errors, "browser": browser.version})
            browser.close()
    finally:
        if server and worker:
            server.shutdown()
            worker.join()
    print(f"Real browser video acceptance passed: {len(videos)}")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--site-root", type=Path)
    mode.add_argument("--site-url")
    cli.add_argument("--index", type=Path)
    cli.add_argument("--album", required=True)
    cli.add_argument("--browser-executable", type=Path, required=True)
    cli.add_argument("--report", type=Path, required=True)
    args = cli.parse_args()
    if args.site_url and args.index is None:
        cli.error("--site-url requires --index")
    accept(args.site_root.resolve() if args.site_root else None, args.album, args.browser_executable, args.report,
           site_url=args.site_url, index_path=args.index)
