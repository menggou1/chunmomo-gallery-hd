import re

from .catalog import LABELS, ROOT
from .storage import GalleryError


def canonical_album(value):
    value = str(value).strip()
    if not re.fullmatch(r"[0-9]+", value) or int(value) < 1:
        raise GalleryError("相册编号必须是大于 0 的数字。")
    return str(int(value)).zfill(3)


def registration(album_id):
    # Read the maintained registration; do not duplicate its range in code.
    labels = set()
    path = ROOT / "docs/RESOURCES.md"
    if not path.exists():
        return "unknown"
    text = path.read_text(encoding="utf-8")
    for line in text.splitlines():
        match = re.fullmatch(r"\|\s*(\d+)(?:[–—-](\d+))?\s*\|\s*`([a-z_]+)`\s*\|", line)
        if match and int(match[1]) <= int(album_id) <= int(match[2] or match[1]):
            labels.add(match[3])
    if len(labels) == 1 and labels.issubset(LABELS):
        return labels.pop()
    return "unknown"
