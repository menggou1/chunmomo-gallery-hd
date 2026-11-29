"""Real 002 acceptance; requires maintainer files, never substitutes generated images."""
import argparse
import json
import shutil
from pathlib import Path

from PIL import Image, ImageEnhance

from gallery_hd.exclusions import DEFAULT_RULES, Exclusions, check_index, fingerprint
from gallery_hd.processor import prepare, verify_prepared
from gallery_hd.storage import Budget, GIB, GalleryError, file_digest, read_json, write_json


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument('--sample', type=Path, required=True)
    cli.add_argument('--output', type=Path, required=True)
    args = cli.parse_args()
    source, root = args.sample.resolve(), args.output.resolve()
    assert source.is_file() and source.name == '297.jpg', 'real maintainer 297.jpg is required'
    assert not root.exists(), 'use a new output directory; evidence is retained'
    negatives = sorted(p for p in source.parent.glob('*.jpg') if p != source)
    assert len(negatives) == 11, 'all 11 actual 002 negatives are required'
    before = {p.name: file_digest(p) for p in [source, *negatives]}
    root.mkdir(parents=True)
    positive = root/'positive'; positive.mkdir()
    shutil.copyfile(source, positive/'297.jpg')
    shutil.copyfile(source, positive/'renamed-real-sample.jpg')
    with Image.open(source) as image:
        image.resize((579, 772), Image.Resampling.LANCZOS).save(positive/'resized.jpg', quality=82)
        image.save(positive/'reencoded.jpg', quality=65)
        ImageEnhance.Brightness(image).enhance(1.18).save(root/'uncertain.jpg', quality=85)
    exclusions = Exclusions()
    def entries(directory):
        return [((p.name,), p, 'jpg') for p in sorted(directory.glob('*.jpg'))]
    _, positives = exclusions.scan(entries(positive))
    assert positives['excluded'] == 4 and positives['review'] == 0, positives
    absent = root/'absent'; absent.mkdir()
    shutil.copyfile(negatives[0], absent/negatives[0].name)
    _, absent_report = exclusions.scan(entries(absent))
    assert absent_report['excluded'] == absent_report['review'] == 0
    _, negative_report = exclusions.scan([((p.name,), p, 'jpg') for p in negatives])
    assert negative_report['kept'] == 11 and negative_report['excluded'] == negative_report['review'] == 0
    uncertain = root/'uncertain.jpg'
    result = exclusions.match(fingerprint(uncertain))
    assert result['action'] == 'review', result
    ambiguous_dir = root/'ambiguous'; ambiguous_dir.mkdir()
    shutil.copyfile(uncertain, ambiguous_dir/'uncertain.jpg')
    def budget(): return Budget(root, 4*GIB, 900)
    try:
        prepare(ambiguous_dir,root/'blocked'/'002','002','002','third_party_leakage',None,budget(),0)
    except GalleryError as error:
        assert '疑似' in str(error)
    else: raise AssertionError('uncertain match must block prepare')
    assert not (root/'blocked/002/prepared').exists()
    sha = fingerprint(uncertain)['sha256']
    custom = root/'decisions.json'; config = read_json(DEFAULT_RULES)
    config['decisions'][sha] = 'include'; write_json(custom,config)
    assert Exclusions(custom).match(fingerprint(uncertain))['action'] == 'keep'
    config['decisions'][sha] = 'exclude'; write_json(custom,config)
    assert Exclusions(custom).match(fingerprint(uncertain))['action'] == 'exclude'
    # Use the actual complete directory, including the ad, for pipeline acceptance.
    batch = root/'processed'/'002'
    index = prepare(source.parent,batch,'002',read_json(Path('catalog/index.json'))['albums'][0]['title'],
                    'third_party_leakage',None,budget(),0)
    assert len(index['albums'][0]['photos']) == 11
    report = read_json(batch/'filter-report.json')
    assert report['excluded'] == 1 and report['review'] == 0
    verified, assets = verify_prepared(batch,budget())
    assert verified == index and len(assets) == 33
    assert not any(p['name']=='297.jpg' for p in index['albums'][0]['photos'])
    check_index(index,report)
    check_index(read_json(Path('catalog/index.json')),report)
    # All-positive directory exits cleanly, no formal index or derived assets.
    try:
        prepare(positive,root/'all-ad'/'002','002','002','third_party_leakage',None,budget(),0)
    except GalleryError as error: assert '无可发布' in str(error)
    else: raise AssertionError('all-ad input must not publish')
    assert not (root/'all-ad/002/prepared').exists()
    empty_ad_index = prepare(absent,root/'no-ad'/'002','002','002','third_party_leakage',None,budget(),0)
    assert len(empty_ad_index['albums'][0]['photos']) == 1
    assert before == {p.name: file_digest(p) for p in [source,*negatives]}, 'sources changed'
    # Confirm not one of the known ad or transformed-ad hashes is in generated output.
    forbidden = {p['sha256'] for p in positives['records']}
    assert not any(asset['sha256'] in forbidden for asset in assets.values())
    summary = {'sampleSHA256':before[source.name][1], 'positiveMatches':4,'positiveTotal':4,
               'falsePositives':0,'negativeTotal':11,'uncertainAction':result,
               'preparedPhotos':11,'preparedAssets':33,'sourceHashesUnchanged':True,
               'adAbsentDirectoryPassed':True,'allAdDirectoryBlocked':True,'manualDecisionsPassed':True,
               'records':[{**r,'path':Path(r['path']).name} for r in positives['records']+negative_report['records']]}
    write_json(root/'result.json', summary)
    print(json.dumps({k:v for k,v in summary.items() if k!='records'}))

if __name__=='__main__': main()
