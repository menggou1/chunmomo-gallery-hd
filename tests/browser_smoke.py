import argparse
import json
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *_):
        pass


def check_pages(browser, site, catalog, *, local):
    page = browser.new_page(viewport={"width": 390, "height": 844}, color_scheme="dark")
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    albums = catalog["albums"]
    assets = albums[0]["photos"]
    assert albums[0]["id"] == "002" and len(assets) == 12
    requests = []
    page.on("request", lambda request: requests.append(request.url))
    page.goto(site)
    tiles = page.get_by_role("listitem")
    expect(tiles).to_have_count(len(assets))
    for index in range(2):
        expect(tiles.nth(index).locator("img")).to_have_js_property("complete", True, timeout=15_000)
        assert tiles.nth(index).locator("img").evaluate("(image) => image.naturalWidth") > 0
    assert page.evaluate("document.documentElement.scrollWidth") == 390

    def location(photo, variant):
        url = assets[photo]["variants"][variant]["url"]
        return site + url if local else url

    thumbnail_set = {location(i, "thumbnail") for i in range(len(assets))}
    untouched = {location(i, name) for i in range(len(assets)) for name in ("preview", "original")}
    assert thumbnail_set.intersection(requests)
    assert not untouched.difference(thumbnail_set).intersection(requests)
    first = tiles.first.get_by_role("button")
    first.click()
    preview_image = page.locator("#photo-image")
    expect(page.get_by_role("dialog")).to_be_visible()
    expect(preview_image).to_be_visible(timeout=30_000)
    assert location(0, "preview") in requests
    assert location(0, "original") not in requests
    page.get_by_role("button", name="加载原图").click()
    expect(preview_image).to_be_visible(timeout=60_000)
    assert location(0, "original") in requests
    page.keyboard.press("ArrowRight")
    expect(page.locator("#photo-name")).to_have_text(assets[1]["name"])
    expect(preview_image).to_be_visible(timeout=30_000)
    assert location(1, "preview") in requests
    assert location(1, "original") not in requests
    page.keyboard.press("Escape")
    expect(page.get_by_role("dialog")).not_to_be_visible()
    expect(first).to_be_focused()
    assert not errors, errors
    page.route("**/index.json", lambda route: route.fulfill(status=500))
    page.reload()
    expect(page.locator("#status")).to_have_text("图库加载失败，请刷新重试")
    page.close()


def main():
    cli = argparse.ArgumentParser(description="Verify approved sample 002 in the browser")
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--site-root", type=Path, help="local build directory containing index.html")
    mode.add_argument("--site-url", help="public Pages URL")
    cli.add_argument("--index", type=Path, help="pinned catalog for --site-url")
    cli.add_argument("--browser-executable", type=Path)
    args = cli.parse_args()
    if args.site_url and args.index is None:
        cli.error("--site-url requires --index")
    index_file = args.index if args.site_url else args.site_root / "index.json"
    catalog = json.loads(index_file.read_text(encoding="utf-8"))
    with sync_playwright() as playwright:
        executable = str(args.browser_executable) if args.browser_executable else None
        browser = playwright.chromium.launch(executable_path=executable)
        if args.site_url:
            check_pages(browser, args.site_url.rstrip("/") + "/", catalog, local=False)
        else:
            handler = partial(QuietHandler, directory=args.site_root)
            with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
                worker = threading.Thread(target=server.serve_forever, daemon=True)
                worker.start()
                try:
                    check_pages(browser, f"http://127.0.0.1:{server.server_port}/", catalog, local=True)
                finally:
                    server.shutdown()
                    worker.join()
        browser.close()
    print("Browser checks passed")


if __name__ == "__main__":
    main()
