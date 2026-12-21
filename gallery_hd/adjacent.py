"""Detect an extra, locally overlaid copy of an adjacent photo."""
import os
import re
from pathlib import Path

from PIL import ImageChops, ImageStat


def expected_count(entries):
    if not entries:
        return None
    title = Path(os.path.commonpath([str(path.parent) for _, path, _ in entries])).name
    return title_count(title)


def title_count(title):
    matches = re.findall(r"(?<!\d)([1-9]\d{0,4})\s*[pP](?![a-zA-Z])", title)
    return int(matches[0]) if len(matches) == 1 else None


def dotted_pair(previous_path, current_path):
    a, b = Path(previous_path), Path(current_path)
    return (a.parent == b.parent and a.stem.endswith(".")
            and a.stem[:-1].casefold() == b.stem.casefold()
            and a.suffix.casefold() == b.suffix.casefold())


def compare(first, second, previous_path, current_path):
    if abs(first.info["aspect"] / second.info["aspect"] - 1) > .005:
        return None
    dotted = dotted_pair(previous_path, current_path)
    delta = ImageChops.difference(first, second)
    hist = delta.histogram()
    total = sum(hist)
    unchanged = sum(hist[:6]) / total
    changed = sum(hist[20:]) / total
    if unchanged < .80 or changed > .16 or ImageStat.Stat(second).stddev[0] < 10:
        return None
    mask = delta.point(lambda v: 255 if v >= 20 else 0)
    box = mask.getbbox()
    if box is None or changed < .0008:
        return None
    x, y, right, bottom = box
    area = (right - x) * (bottom - y) / total
    return {"extraDot": dotted, "unchangedFraction": round(unchanged, 5),
            "changedFraction": round(changed, 5), "boundingFraction": round(area, 5),
            "likelyOverlayOnFirst": dotted and unchanged >= .90 and changed <= .06 and area < .55}


def resolve(records, expected, candidates):
    count = sum(row["action"] == "keep" for row in records)
    if expected is None or count != expected + 1 or any(row["action"] == "review" for row in records):
        return
    strong = [pair for pair in candidates if pair["likelyOverlayOnFirst"]]
    if len(strong) != 1:
        return
    pair = strong[0]
    first, second = records[pair["first"] - 1], records[pair["second"] - 1]
    if (first["method"] == second["method"] == "no-match"
            and first["sha256"] != second["sha256"]):
        first.update(action="exclude", method="adjacent-overlay", duplicateOf=pair["second"])
