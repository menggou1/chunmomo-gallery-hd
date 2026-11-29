"""Locate the maintainer's optional, read-only sample 002."""

import os
import unittest
from pathlib import Path


def approved_sample():
    configured = os.environ.get("GALLERY_TEST_ROOT")
    if not configured:
        raise unittest.SkipTest("set GALLERY_TEST_ROOT to the approved 002 sample directory")
    root = Path(configured).resolve()
    return root / "002.gz", root / "002", root / "解压码.txt"
