"""Real missing-file recovery and native mobile touch parity using actual prepared sites."""
import argparse
import json
import os
import shutil
from contextlib import ExitStack
from pathlib import Path
from playwright.sync_api import expect, sync_playwright
from tests.ui_parity import serve, loaded, capture, compare

cli=argparse.ArgumentParser()
cli.add_argument('--reference',type=Path,required=True);cli.add_argument('--target',type=Path,required=True)
cli.add_argument('--output',type=Path,required=True);cli.add_argument('--browser-executable',type=Path)
args=cli.parse_args();args.output.mkdir(parents=True,exist_ok=False)
roots=[]
for name,src in [('legacy',args.reference),('hd',args.target)]:
    dst=args.output/name;dst.mkdir()
    for p in src.iterdir():
        if p.name=='index.html' or p.suffix in ('.js','.css'):shutil.copyfile(p,dst/p.name)
    roots.append(dst)
records=[]
with sync_playwright() as pw, ExitStack() as stack:
    servers=[serve(stack,p.resolve())[1] for p in roots]
    browser=pw.chromium.launch(executable_path=str(args.browser_executable) if args.browser_executable else None,args=['--mute-audio']);stack.callback(browser.close)
    for w in (1440,390):
        ctx=browser.new_context(viewport={'width':w,'height':900},has_touch=True,color_scheme='light')
        pages=[ctx.new_page(),ctx.new_page()]
        for page,url in zip(pages,servers):page.goto(url)
        if w==1440:
            for page in pages:expect(page.get_by_role('alert')).to_contain_text('404')
            paths=[];masks=[]
            for i,page in enumerate(pages):
                p=args.output/f'failure-{i}-raw.png';masks+=capture(page,p);paths.append(p)
            records.append({'state':'actual-http404',**compare(*paths,masks,args.output/'failure-diff.png',1)})
            # Restore actual generated files; no fake responses or invented catalog.
            shutil.copytree(args.reference/'data',roots[0]/'data')
            shutil.copyfile(args.target/'index.json',roots[1]/'index.json')
            for directory in ('albums','assets'):shutil.copytree(args.target/directory,roots[1]/directory,copy_function=os.link)
            for page in pages:page.get_by_role('button',name='重新加载',exact=True).click()
        for page in pages:
            expect(page.locator('.album-card')).to_have_count(2);loaded(page)
            page.locator('a[href="#album/002"]').click();expect(page.locator('.photo')).to_have_count(11);loaded(page)
            page.locator('.open-photo').first.click();loaded(page)
            session=ctx.new_cdp_session(page)
            session.send('Input.dispatchTouchEvent',{'type':'touchStart','touchPoints':[{'x':w*0.8,'y':300}]})
            session.send('Input.dispatchTouchEvent',{'type':'touchMove','touchPoints':[{'x':w*0.2,'y':300}]})
            session.send('Input.dispatchTouchEvent',{'type':'touchEnd','touchPoints':[]})
            loaded(page)
            expect(page.locator('.lightbox [aria-live]')).to_contain_text('2 / 11')
        paths=[];masks=[]
        for i,page in enumerate(pages):
            p=args.output/f'swipe-{w}-{i}-raw.png';masks+=capture(page,p);paths.append(p)
        records.append({'state':f'native-touch-swipe-{w}',**compare(*paths,masks,args.output/f'swipe-{w}-diff.png',1)})
        ctx.close()
result={'pairs':len(records),'totalDifferentPixels':sum(r['differentPixels'] for r in records),'records':records}
(args.output/'result.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
assert result['totalDifferentPixels']==0,result
print(json.dumps({k:v for k,v in result.items() if k!='records'}))
