"""Browser acceptance against the real published catalog and actual cover requests."""
import argparse
import json
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument('--site-root', required=True, type=Path)
    cli.add_argument('--browser-executable', type=Path)
    args = cli.parse_args()
    index = json.loads((args.site_root / 'index.json').read_text(encoding='utf-8'))
    ids = sorted((album['id'] for album in index['albums']), key=int)
    assert len(ids) > 48, 'A real catalog spanning at least three pages is required'
    server = ThreadingHTTPServer(('127.0.0.1', 0), partial(SimpleHTTPRequestHandler, directory=str(args.site_root)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=str(args.browser_executable) if args.browser_executable else None)
            page = browser.new_page(viewport={'width': 1280, 'height': 900})
            errors, responses = [], []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.on('response', lambda response: responses.append((response.url, response.status)))
            page.goto(f'http://127.0.0.1:{server.server_port}/')
            display = page.get_by_label('展示方式')
            cards = page.locator('.album-card')
            navigation = page.locator('.page-navigation')
            first = page.get_by_role('button', name='首页', exact=True)
            last = page.get_by_role('button', name='尾页', exact=True)
            previous = page.get_by_role('button', name='上一页', exact=True)
            next_page = page.get_by_role('button', name='下一页', exact=True)
            number = page.get_by_label('页码')

            def check_page(start, end):
                expect(cards).to_have_count(end - start)
                assert cards.locator('.album-number').all_text_contents() == ids[start:end]

            expect(display).to_have_value('waterfall')
            expect(navigation).to_be_hidden()
            expect(cards).to_have_count(24)
            page.locator('.sentinel').scroll_into_view_if_needed()
            expect(cards).to_have_count(48)
            display.select_option('paged')
            check_page(0, 24)
            expect(first).to_be_disabled()
            expect(previous).to_be_disabled()
            next_page.click()
            check_page(24, 48)
            expect(number).to_have_value('2')
            previous.click()
            check_page(0, 24)
            last.click()
            last_start = ((len(ids) - 1) // 24) * 24
            check_page(last_start, len(ids))
            expect(last).to_be_disabled()
            expect(next_page).to_be_disabled()
            first.click()
            check_page(0, 24)
            number.fill('2')
            number.press('Enter')
            check_page(24, 48)
            number.fill('9999')
            page.get_by_role('button', name='跳转').click()
            check_page(last_start, len(ids))
            number.fill('0')
            number.press('Enter')
            check_page(0, 24)
            page.get_by_label('相册排序').select_option('newest')
            assert cards.locator('.album-number').all_text_contents() == list(reversed(ids))[:24]
            search = page.get_by_label('搜索相册名称或编号')
            search.fill(ids[0])
            expect(number).to_have_value('1')
            expect(cards.locator('.album-number')).to_contain_text(ids[0])
            search.fill('no-matching-albums-999999')
            expect(cards).to_have_count(0)
            expect(navigation).to_be_hidden()
            search.clear()
            page.get_by_label('相册排序').select_option('oldest')
            check_page(0, 24)
            for width in (390, 320):
                page.set_viewport_size({'width': width, 'height': 900})
                assert page.evaluate('document.documentElement.scrollWidth') == width
                expect(navigation).to_be_visible()
            page.set_viewport_size({'width': 1280, 'height': 900})
            image = cards.first.locator('img')
            image.scroll_into_view_if_needed()
            page.wait_for_function('img => img.naturalWidth > 0', arg=image.element_handle(), timeout=45000)
            assert any(url.endswith('/index.json') and status == 200 for url, status in responses)
            assert any('thumbnail' in url and status == 200 for url, status in responses)
            assert not errors, errors
            display.select_option('waterfall')
            expect(navigation).to_be_hidden()
            page.locator('.sentinel').scroll_into_view_if_needed()
            expect(cards).to_have_count(48)
            print(f'passed=True, albums={len(ids)}, pages={(len(ids) + 23) // 24}, realCoverHTTP200=True, mobileWidths=[390, 320]')
            browser.close()
    finally:
        server.shutdown()
        server.server_close()


if __name__ == '__main__':
    main()
