import shutil
import tempfile
from pathlib import Path

from .catalog import ROOT
from .storage import GalleryError, write_json
from .permissions import check_public


def build_site(index, output, source=None, assets=None, budget=None, *, review=False):
    if source is None and not review:
        check_public(index)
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
