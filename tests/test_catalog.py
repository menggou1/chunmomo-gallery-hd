import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from gallery_hd.catalog import ROOT, validate_index
from gallery_hd.storage import GalleryError, process_lock, read_json


class CatalogAndLockTest(unittest.TestCase):
    def test_existing_catalog_contract(self):
        catalog = read_json(ROOT / "catalog/index.json")
        validate_index(catalog)

    def test_lock_released_on_real_process_exit(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "worker.lock"
            with process_lock(path):
                with self.assertRaises(GalleryError):
                    with process_lock(path):
                        self.fail("second writer entered")
            code = "from pathlib import Path; from gallery_hd.storage import GalleryError, process_lock; import os; "
            code += f"lock=process_lock(Path({str(path)!r})); lock.__enter__(); os._exit(17)"
            child = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True)
            self.assertEqual(child.returncode, 17)
            with process_lock(path):
                pass


if __name__ == "__main__":
    unittest.main()
