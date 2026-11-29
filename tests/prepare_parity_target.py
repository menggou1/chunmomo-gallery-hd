"""Build an actual local two-album catalog from verified prepared 001/002 receipts."""
import argparse
import shutil
from pathlib import Path
from gallery_hd.catalog import merge_album, empty_index
from gallery_hd.processor import verify_prepared
from gallery_hd.site import build_site
from gallery_hd.storage import Budget, GIB, read_json

cli=argparse.ArgumentParser()
cli.add_argument('--work',type=Path,required=True)
cli.add_argument('--reference',type=Path,required=True)
cli.add_argument('--output',type=Path,required=True)
args=cli.parse_args()
assert not args.output.exists()
assets_dir=args.output.parent/(args.output.name+'-assets');assets_dir.mkdir()
index=empty_index();assets={}
budget=Budget(args.work,8*GIB,900)
for album_id in ['001','002']:
    batch=args.work/album_id
    prepared,manifest=verify_prepared(batch,budget)
    album=prepared['albums'][0]
    album['title']=read_json(args.reference/'data/albums'/f'{album_id}.json')['name']
    index=merge_album(index,album)
    for name in manifest:
        if name not in assets: shutil.copyfile(batch/'prepared/assets'/name,assets_dir/name)
    assets.update(manifest)
build_site(index,args.output,assets_dir,assets,budget)
print(f'Built actual 001/002: {len(assets)} assets')
