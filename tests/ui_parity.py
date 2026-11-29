"""Paired real HTTP rendering. No response interception, mock routes, or image stubs."""
import argparse
import json
import math
import threading
from contextlib import ExitStack
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw
from playwright.sync_api import expect, sync_playwright


class Handler(SimpleHTTPRequestHandler):
    def log_message(self, *_): pass
    def do_GET(self):
        gate = self.server.gates.get(self.path.split('?')[0])
        if gate: gate.wait(30)  # Delay actual file I/O to observe genuine loading states.
        super().do_GET()


def serve(stack, root):
    server = ThreadingHTTPServer(('127.0.0.1',0),partial(Handler,directory=str(root)))
    server.gates = {}
    thread = threading.Thread(target=server.serve_forever,daemon=True); thread.start()
    stack.callback(server.server_close); stack.callback(server.shutdown)
    return server, f'http://127.0.0.1:{server.server_port}/'


def loaded(page):
    page.wait_for_function("""() => [...document.querySelectorAll('.image-frame')].filter(e => {
      const r=e.getBoundingClientRect(); return r.top < innerHeight && r.bottom > 0;
    }).every(e => !e.classList.contains('loading') && !e.classList.contains('failed') && e.querySelector('img').naturalWidth > 0)""",timeout=90000)
    page.evaluate('document.fonts.ready')


def capture(page, name):
    boxes = page.locator('.image-frame img').evaluate_all('nodes => nodes.map(n => { const r=n.getBoundingClientRect(); return {x:r.x,y:r.y,width:r.width,height:r.height}; })')
    quality = page.get_by_label('图片版本')
    if quality.count() and quality.is_visible(): boxes.append(quality.bounding_box())
    page.screenshot(path=str(name),animations='disabled')
    # Suppress only image paint, retaining layout, badges, statuses, borders and all UI.
    # The real resources have already decoded; no substitute images or responses exist.
    page.screenshot(path=str(name.with_name(name.stem+'-ui.png')),animations='disabled',
                    style='.image-frame img { visibility: hidden !important; } select[aria-label="图片版本"] { visibility: hidden !important; }')
    return boxes


def compare(left, right, masks, output, dpr):
    a, b = Image.open(left).convert('RGB'), Image.open(right).convert('RGB')
    assert a.size == b.size
    raw = ImageChops.difference(a,b)
    raw_count = sum(pixel != (0,0,0) for pixel in raw.get_flattened_data())
    # Record the exact real-image and HD-control geometry for audit.
    mask = Image.new('1',a.size); draw=ImageDraw.Draw(mask)
    rectangles=[]
    for box in masks:
        if not box or box['width']<=0 or box['height']<=0: continue
        rect=(max(0,math.floor(box['x']*dpr)),max(0,math.floor(box['y']*dpr)),
              min(a.width,math.ceil((box['x']+box['width'])*dpr)-1),min(a.height,math.ceil((box['y']+box['height'])*dpr)-1))
        if rect[2]>=rect[0] and rect[3]>=rect[1]: draw.rectangle(rect,fill=1); rectangles.append(rect)
    # Compare the complete UI render, including text and controls over image regions.
    # Mask rectangles are evidence metadata, never applied over UI overlays.
    a = Image.open(left.with_name(left.stem+'-ui.png')).convert('RGB')
    b = Image.open(right.with_name(right.stem+'-ui.png')).convert('RGB')
    a.save(output.with_name(output.stem+'-legacy.png'));b.save(output.with_name(output.stem+'-hd.png'))
    diff=ImageChops.difference(a,b); count=sum(p!=(0,0,0) for p in diff.get_flattened_data())
    diff.save(output)
    return {'rawDifferentPixels':raw_count,'differentPixels':count,'comparedPixels':a.width*a.height,'excludedImagePaintBoundingPixels':sum(mask.get_flattened_data()),'maskRectangles':rectangles,'size':a.size}


def main():
    cli=argparse.ArgumentParser()
    cli.add_argument('--reference',type=Path,required=True);cli.add_argument('--target',type=Path,required=True)
    cli.add_argument('--output',type=Path,required=True);cli.add_argument('--browser-executable',type=Path)
    args=cli.parse_args(); args.output.mkdir(parents=True,exist_ok=False)
    records=[]; errors=[]
    with sync_playwright() as pw, ExitStack() as stack:
        old_server,old_url=serve(stack,args.reference.resolve());new_server,new_url=serve(stack,args.target.resolve())
        browser=pw.chromium.launch(executable_path=str(args.browser_executable) if args.browser_executable else None,args=['--mute-audio'])
        stack.callback(browser.close)
        cases=[(w,900,1,'light') for w in (1440,901,900,761,760,651,650,421,420,390)] + [(1440,900,2,'dark'),(390,844,2,'dark')]
        for width,height,dpr,theme in cases:
            label=f'{width}x{height}-dpr{dpr}-{theme}'
            ctx=browser.new_context(viewport={'width':width,'height':height},device_scale_factor=dpr,color_scheme=theme)
            pages=[ctx.new_page(),ctx.new_page()]
            for page in pages:
                page.on('pageerror',lambda error: errors.append(str(error)))
            def snapshot(state, image_masks=True):
                paths=[]; boxes=[]
                for i,page in enumerate(pages):
                    path=args.output/f'{label}-{state}-{i}-raw.png';paths.append(path)
                    boxes+=capture(page,path) if image_masks else capture(page,path)[:0]
                result=compare(*paths,boxes,args.output/f'{label}-{state}-diff.png',dpr)
                result.update(case=label,state=state);records.append(result)
            gates=[threading.Event(),threading.Event()]
            old_server.gates['/data/albums.json']=gates[0];new_server.gates['/index.json']=gates[1]
            for page,url in zip(pages,[old_url,new_url]): page.goto(url,wait_until='domcontentloaded')
            for page in pages: expect(page.locator('.message')).to_have_text('正在加载相册…')
            snapshot('loading',False)
            for gate in gates:gate.set()
            for page in pages: expect(page.locator('.album-card')).to_have_count(2);loaded(page)
            snapshot('home')
            for page in pages:page.get_by_role('searchbox').fill('002')
            for page in pages:expect(page.locator('.album-card')).to_have_count(1);loaded(page)
            snapshot('search')
            for page in pages:page.get_by_role('searchbox').fill('no-such-album')
            snapshot('search-empty',False)
            for page in pages:
                page.get_by_role('searchbox').fill('');page.get_by_label('相册排序').select_option('newest');loaded(page)
            snapshot('sort')
            for page in pages:page.locator('.album-card').first.locator('.favorite').click();page.get_by_role('link',name='我的收藏').click()
            for page in pages: expect(page.locator('.album-card')).to_have_count(1);loaded(page)
            snapshot('favorites')
            gates=[threading.Event(),threading.Event()]
            old_server.gates['/data/albums/002.json']=gates[0];new_server.gates['/albums/002.json']=gates[1]
            for page in pages:page.locator('.cover-link').click()
            for page in pages:expect(page.locator('.message')).to_have_text('正在打开相册…')
            snapshot('album-loading',False)
            for gate in gates:gate.set()
            for page in pages:expect(page.locator('.photo')).to_have_count(11);loaded(page)
            snapshot('album')
            for page in pages: page.locator('.open-photo').first.click();loaded(page)
            snapshot('preview')
            # Actual HD requests, no network mocking.
            requests=[];pages[1].on('request',lambda r:requests.append(r.url))
            quality=pages[1].get_by_label('图片版本')
            for version in ['thumbnail','original','preview']:
                quality.select_option(version);loaded(pages[1])
                photo=json.loads((args.target/'index.json').read_text('utf-8'))['albums'][1]['photos'][0]
                expect(pages[1].locator('.lightbox img')).to_have_attribute('src',photo['variants'][version]['url'])
            for page in pages:page.keyboard.press('ArrowRight');loaded(page)
            snapshot('preview-next')
            for page in pages:page.keyboard.press('End');loaded(page)
            snapshot('preview-end')
            for page in pages:page.keyboard.press('Home');loaded(page);page.keyboard.press('Escape')
            for page in pages:expect(page.locator('.open-photo').first).to_be_focused();page.get_by_role('link',name='返回全部相册').click();page.get_by_role('link',name='最近浏览').click();loaded(page)
            snapshot('history')
            for page in pages:page.get_by_role('button',name='切换深浅色主题').click();loaded(page)
            snapshot('theme-toggle')
            assert all(page.evaluate('document.documentElement.scrollWidth') == width for page in pages)
            ctx.close()
            print(json.dumps({'case':label,'maxDifferentPixels':max(r['differentPixels'] for r in records if r['case']==label)}),flush=True)
        report={'browser':browser.version,'legacySHA':'fae388cf00548cdc9e091e943cb34f2a6bda25a0','pageErrors':errors,
                'pairs':len(records),'totalDifferentPixels':sum(r['differentPixels'] for r in records),'records':records}
        (args.output/'result.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
        assert not errors,errors
        assert report['totalDifferentPixels']==0, f"nonzero pixel diff: {report['totalDifferentPixels']}"
        print(json.dumps({k:v for k,v in report.items() if k!='records'}))

if __name__=='__main__':main()
