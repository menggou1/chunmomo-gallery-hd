import argparse
import json
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *_):
        pass


def check_pages(browser, base, preview):
    page = browser.new_page(viewport={"width": 390, "height": 844}, color_scheme="dark")
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(base + "/empty/")
    expect(page.locator("#status")).to_have_text("暂无已发布相册")
    page.route("**/empty/index.json", lambda route: route.fulfill(status=500))
    page.reload()
    expect(page.locator("#status")).to_have_text("图库加载失败，请刷新重试")

    assets = json.loads((preview / "index.json").read_text(encoding="utf-8"))["albums"][0]["photos"]
    assert [photo["name"] for photo in assets] == ["frame1.jpg", "frame2.jpg", "frame10.jpg"]
    requests = []
    page.on("request", lambda request: requests.append(urlsplit(request.url).path))
    page.goto(base + f"/{preview.name}/")
    tiles = page.get_by_role("listitem")
    expect(tiles).to_have_count(3)
    for index in range(3):
        expect(tiles.nth(index).locator("img")).to_have_js_property("complete", True)
        assert tiles.nth(index).locator("img").evaluate("(image) => image.naturalWidth") > 0
    assert page.evaluate("document.documentElement.scrollWidth") == 390

    def location(photo, variant):
        return f"/{preview.name}/" + assets[photo]["variants"][variant]["url"]

    assert {path for path in requests if "/assets/" in path} == {location(i, "thumbnail") for i in range(3)}
    first = page.get_by_role("button", name="frame1.jpg")
    first.click()
    preview_image = page.locator("#photo-image")
    expect(page.get_by_role("dialog")).to_be_visible()
    expect(preview_image).to_be_visible()
    assert location(0, "preview") in requests
    assert location(0, "original") not in requests
    page.get_by_role("button", name="加载原图").click()
    expect(preview_image).to_be_visible()
    assert location(0, "original") in requests
    page.keyboard.press("ArrowRight")
    expect(page.locator("#photo-name")).to_have_text("frame2.jpg")
    expect(preview_image).to_be_visible()
    assert location(1, "preview") in requests
    assert location(1, "original") not in requests
    page.keyboard.press("Escape")
    expect(page.get_by_role("dialog")).not_to_be_visible()
    expect(first).to_be_focused()
    assert not errors, errors
    page.close()


def main():
    cli = argparse.ArgumentParser(description="Verify synthetic browser requests, layout, and dialog")
    cli.add_argument("--site-root", type=Path, required=True, help="directory containing empty/ and synthetic/")
    cli.add_argument("--browser-executable", type=Path)
    args = cli.parse_args()
    handler = partial(QuietHandler, directory=args.site_root)
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            with sync_playwright() as playwright:
                executable = str(args.browser_executable) if args.browser_executable else None
                browser = playwright.chromium.launch(executable_path=executable)
                check_pages(browser, f"http://127.0.0.1:{server.server_port}", args.site_root / "synthetic")
                browser.close()
        finally:
            server.shutdown()
            worker.join()
    print("Browser checks passed")


if __name__ == "__main__":
    main()
