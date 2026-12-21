"""Actual local HTTP/page/network acceptance for real prepared 001, no pixel rerun."""
import argparse
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from gallery_hd.storage import read_json, write_json


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *_):
        pass


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("--site-root", required=True, type=Path)
    cli.add_argument("--report", required=True, type=Path)
    cli.add_argument("--browser-executable", type=Path)
    args = cli.parse_args()
    if args.report.exists():
        raise ValueError("report exists")
    root = args.site_root.resolve()
    index = read_json(root / "index.json")
    album = next(a for a in index["albums"] if a["id"] == "001")
    assert len(album["photos"]) == 47 and album["source"]["label"] == "public"
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=str(root)))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    origin = f"http://127.0.0.1:{server.server_port}/"
    result = {"real001": True, "publicPublication": False, "photos": 47, "requests": []}
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(args=["--mute-audio"],
                        executable_path=str(args.browser_executable) if args.browser_executable else None)
            result["browser"] = browser.version
            page = browser.new_page(viewport={"width": 1280, "height": 900})
            errors, responses = [], []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on("response", lambda response: responses.append({"url": response.url, "status": response.status}))
            page.goto(origin)
            title = page.locator('.album-title[href="#album/001"]')
            expect(title).to_be_visible()
            title.click()
            expect(page.locator(".photo")).to_have_count(47)
            image = page.locator(".photo img").first
            expect(image).to_have_js_property("complete", True)
            assert image.evaluate("img => img.naturalWidth") > 0
            layouts = []
            for width in (1920, 1280, 900, 760, 390, 320, 1280):
                page.set_viewport_size({"width": width, "height": 900})
                page.wait_for_function("""() => {
                    const grid = document.querySelector('.photo-grid');
                    const tiles = [...grid.querySelectorAll('.photo')];
                    const rows = [];
                    for (const tile of tiles) {
                        const rect = tile.getBoundingClientRect();
                        if (!rows.length || Math.abs(rows.at(-1)[0].top - rect.top) > 0.5) rows.push([]);
                        rows.at(-1).push(rect);
                    }
                    const bounds = grid.getBoundingClientRect();
                    return rows.length > 1 && rows.every((row, i) =>
                        row.every(rect => Math.abs(rect.height - row[0].height) < 0.5) &&
                        Math.abs(row[0].left - bounds.left) < 0.5 &&
                        (i === rows.length - 1 ? row.at(-1).right <= bounds.right + 0.5 :
                            Math.abs(row.at(-1).right - bounds.right) < 1));
                }""")
                assert page.evaluate("document.documentElement.scrollWidth") == width
                if width in (1920, 1280, 390):
                    grid = page.locator('.photo-grid').bounding_box()
                    last = page.locator('.photo').last.bounding_box()
                    assert abs(last['x'] + last['width'] - grid['x'] - grid['width']) < 1
                    wide_widths = page.locator('.photo').evaluate_all("""tiles => tiles
                        .filter(tile => { const img = tile.querySelector('img'); return img.width > img.height; })
                        .map(tile => tile.getBoundingClientRect().width)""")
                    assert min(wide_widths) >= {1920: 500, 1280: 480, 390: 220}[width]
                layouts.append(width)
            opener = page.locator('.photo .open-photo').first
            opener.hover()
            expect(opener).to_have_text('')
            expect(opener).to_have_accessible_name('预览 001.webp')
            assert opener.get_attribute('title') is None
            first = album["photos"][0]["variants"]
            assert any(r["url"] == origin + first["thumbnail"]["url"] and r["status"] == 200 for r in responses)
            assert not any(r["url"].endswith("-preview.webp") or "-original." in r["url"] for r in responses)
            opener.click()
            expect(page.get_by_role("dialog")).to_be_visible()
            preview = page.locator(".lightbox img")
            expect(preview).to_be_visible(timeout=60000)
            expect(preview).to_have_js_property("complete", True, timeout=60000)
            assert preview.evaluate("img => img.naturalWidth") > 0
            assert any(r["url"] == origin + first["preview"]["url"] and r["status"] == 200 for r in responses)
            page.get_by_label("图片版本").select_option("original")
            expect(preview).to_have_attribute("src", first["original"]["url"], timeout=60000)
            expect(preview).to_have_js_property("complete", True, timeout=60000)
            assert preview.evaluate("img => img.naturalWidth") > 0
            assert any(r["url"] == origin + first["original"]["url"] and r["status"] == 200 for r in responses)
            page.keyboard.press("Escape")
            expect(page.get_by_role("dialog")).not_to_be_visible()
            # Scroll through all real lazy-loaded images before producing visual evidence.
            for tile in page.locator('.photo').all():
                tile.scroll_into_view_if_needed()
                tile.locator('.image-frame:not(.loading):not(.failed)').wait_for(timeout=30000)
            assert page.locator('.photo .image-frame:not(.loading):not(.failed)').count() == 47
            page.evaluate('window.scrollTo(0, 0)')
            assert not errors, errors
            assert not [r for r in responses if r["status"] >= 400], responses
            result.update(requests=responses, pageErrors=errors, threeVersionsHTTP200=True,
                          thumbnailOnlyBeforeOpening=True, justifiedWidths=layouts, titleLink=True,
                          hoverLabelHidden=True, allPhotosDecoded=True, passed=True)
            page.screenshot(path=str(args.report.with_suffix(".png")), full_page=True)
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        write_json(args.report, result)
    print({key: value for key, value in result.items() if key != "requests"})


if __name__ == "__main__":
    main()
