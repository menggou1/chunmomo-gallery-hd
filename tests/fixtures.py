import argparse
import os
from pathlib import Path

import py7zr
from PIL import Image, ImageDraw

from gallery_hd.storage import GalleryError

SYNTHETIC_PASSWORD = "synthetic-fixture-only"


def make_fixture(root, password=SYNTHETIC_PASSWORD):
    root.mkdir(parents=True)
    originals = root / "originals"
    originals.mkdir()
    for number in (10, 2, 1):
        with Image.new("RGB", (2040, 1080), "#263e57") as image:
            draw = ImageDraw.Draw(image)
            draw.rectangle((number * 90, 90, number * 90 + 650, 880), fill="#daaa5b")
            draw.ellipse((1030, 140, 1660, 810), fill="#4b9b8c")
            image.save(originals / f"frame{number}.jpg", quality=90)
    inner = root / "source.7z"
    with py7zr.SevenZipFile(inner, "x", password=password, header_encryption=True) as archive:
        archive.writeall(originals, arcname="originals")
    data = inner.read_bytes()
    first = root / "source.7z.001"
    first.write_bytes(data[:45])
    (root / "source.7z.002").write_bytes(data[45:])
    outer = root / "outer.gz"
    with py7zr.SevenZipFile(outer, "x", password=password, header_encryption=True) as archive:
        archive.write(first, arcname=f"parts/{first.name}")
        archive.write(root / "source.7z.002", arcname="parts/source.7z.002")
    return originals, first, outer


def main():
    cli = argparse.ArgumentParser(description="Generate three synthetic gallery images and a nested encrypted fixture")
    cli.add_argument("--output", required=True, type=Path)
    cli.add_argument("--from-environment", action="store_true", help="require GALLERY_PASSWORD for the fixture")
    args = cli.parse_args()
    try:
        password = (os.environ.get("GALLERY_PASSWORD") or "") if args.from_environment else SYNTHETIC_PASSWORD
        if not password:
            raise GalleryError("GALLERY_PASSWORD is missing")
        make_fixture(args.output, password)
    except (OSError, GalleryError):
        cli.exit(1, "Could not generate fixture. Check the environment and choose a new directory.\n")
    print("Generated 3 synthetic images, a split archive, and outer.gz")


if __name__ == "__main__":
    main()
