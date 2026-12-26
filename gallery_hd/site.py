import shutil
import tempfile
from pathlib import Path

from .catalog import ROOT
from .exclusions import Exclusions
from .storage import GalleryError, write_json


def display_index(index):
    """Create the browser index, leaving catalog and Release asset names intact."""
    filters = Exclusions()
    hidden = filters.config.get("hiddenOriginals", {})
    albums = []
    for album in index["albums"]:
        photos = []
        for photo in album["photos"]:
            sha = photo.get("sourceSHA256", photo["variants"]["original"]["sha256"])
            if hidden.get(album["id"]) == sha and filters.decisions.get(sha) != "include":
                continue
            photos.append({**photo, "position": len(photos) + 1})
        if not photos:
            raise GalleryError(f'{album["id"]} 的全部图片都被排除，请检查规则。')
        albums.append({**album, "photos": photos})
    return {**index, "albums": albums}


def build_site(index, output, source=None, assets=None, budget=None, *, review=False):
    if source is None:
        index = display_index(index)
    if output.exists():
        raise GalleryError("站点输出路径已存在；请选择新的输出目录。")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".site-", dir=output.parent) as directory:
        staged = Path(directory) / "site"
        shutil.copytree(ROOT / "site", staged)
        if source is not None:
            budget.check(sum(asset["bytes"] for asset in assets.values()))
            target = staged / "assets"
            target.mkdir()
            for name, asset in assets.items():
                budget.consume(asset["bytes"])
                shutil.copyfile(source / name, target / name)
        write_json(staged / "index.json", index)
        for album in index["albums"]:
            write_json(staged / "albums" / f'{album["id"]}.json', album)
        staged.rename(output)
