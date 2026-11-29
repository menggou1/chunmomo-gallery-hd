"""Download a real published album and verify every numbered asset's actual bytes."""
import argparse
import hashlib
import json
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from gallery_hd.catalog import validate_index, asset_name
from gallery_hd.storage import read_json, write_json

cli=argparse.ArgumentParser()
cli.add_argument('--index',type=Path,default=Path('catalog/index.json'))
cli.add_argument('--album',required=True)
cli.add_argument('--report',type=Path,required=True)
args=cli.parse_args()
assert not args.report.exists(),'use a new report path; prior evidence is retained'
index=read_json(args.index);validate_index(index)
album=next(a for a in index['albums'] if a['id']==args.album)
records=[]
for photo in album['photos']:
    for kind,asset in photo['variants'].items():
        expected=f"{photo['position']:03d}-{kind}."+asset_name(asset).rsplit('.',1)[-1]
        assert asset_name(asset)==expected
        digest=hashlib.sha256();received=0
        try:
            with urlopen(Request(asset['url'],headers={'User-Agent':'gallery-hd-acceptance'}),timeout=30) as response:
                assert response.status==200
                while data:=response.read(1024*1024):
                    received+=len(data)
                    assert received<=asset['bytes'],'unexpected response length'
                    digest.update(data)
            assert received==asset["bytes"] and digest.hexdigest()==asset["sha256"],expected
        except Exception as error:
            write_json(args.report,{'album':args.album,'verifiedAssets':len(records),'records':records,
                                    'failure':{'url':asset['url'],'type':type(error).__name__,'status':error.code if isinstance(error,HTTPError) else None}})
            raise RuntimeError('Actual asset download failed; inspect report and network/rate-limit state before retrying') from None
        records.append({'position':photo['position'],'type':kind,'filename':expected,'url':asset['url'],
                        'bytes':received,'sha256':digest.hexdigest(),'verified':True})
        print(json.dumps({'verified':expected,'bytes':received}),flush=True)
        time.sleep(1)
write_json(args.report,{'album':args.album,'title':album['title'],'photos':len(album['photos']),
                        'verifiedAssets':len(records),'downloadedBytes':sum(r['bytes'] for r in records),'records':records})
print(json.dumps({'verifiedAssets':len(records),'actualDownloads':True}))
