"""Policy checks against the actual maintained registry; no image fixtures or network mocks."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from gallery_hd.catalog import ROOT, validate_index
from gallery_hd.permissions import LABELS, audit, decide, registration
from gallery_hd.processor import prepare
from gallery_hd.storage import GIB, Budget, GalleryError, process_lock, read_json


class ResourcePolicyTest(unittest.TestCase):
    def test_real_registration(self):
        self.assertEqual(registration("001"), "public")
        self.assertEqual(registration("487"), "public")
        self.assertIsNone(registration("488"))

    def test_label_contracts_agree(self):
        catalog = read_json(ROOT / "catalog/index.schema.json")
        rights = read_json(ROOT / "catalog/permissions.schema.json")
        self.assertEqual(set(catalog["$defs"]["album"]["properties"]["source"]["properties"]["label"]["enum"]), set(LABELS))
        self.assertEqual(set(rights["properties"]["albums"]["additionalProperties"]["properties"]["label"]["enum"]), set(LABELS))

    def test_explicit_nonpublic_001_grant(self):
        self.assertEqual(decide("001", "public")["action"], "process")
        self.assertEqual(decide("001", "public", "stage")["label"], "public")
        for operation in ("publish", "archive"):
            with self.subTest(operation=operation), self.assertRaises(GalleryError):
                decide("001", "public", operation)

    def test_number_veto_precedes_every_label(self):
        for album_id in ("000", "501", "900", "901", "1000", "0001", "album-001"):
            for label in (*LABELS, None, "unknown"):
                for operation in ("process", "stage", "publish", "archive"):
                    with self.subTest(album=album_id, label=label, operation=operation), self.assertRaises(GalleryError):
                        decide(album_id, label, operation)

    def test_no_label_only_grants(self):
        for album_id in ("487", "488", "500"):
            for label in LABELS:
                with self.subTest(album=album_id, label=label), self.assertRaises(GalleryError):
                    decide(album_id, label, "publish")

    def test_relabel_does_not_change_001_scope(self):
        for label in ("authorized", "synthetic", "third_party_leakage", "PUBLIC", "", "unknown"):
            with self.subTest(label=label), self.assertRaises(GalleryError):
                decide("001", label, "process")

    def test_isolated_number_rejected_before_opening_source(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with self.assertRaisesRegex(GalleryError, "隔离"):
                prepare(root / "missing-original.7z", root / "901", "901", None,
                        "public", None, Budget(root, GIB, 30), 3)
            self.assertEqual(list(root.iterdir()), [])

    def test_existing_catalog_contract_and_actual_public_blocker(self):
        catalog = read_json(ROOT / "catalog/index.json")
        validate_index(catalog)
        status = audit(catalog)
        self.assertTrue(status)
        self.assertFalse(next(row for row in status if row["album"] == "002")["publishAllowed"])

    def test_lock_released_on_real_process_exit(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "worker.lock"
            with process_lock(path):
                with self.assertRaises(GalleryError):
                    with process_lock(path):
                        self.fail("second writer entered")
            code = "from pathlib import Path; from gallery_hd.storage import process_lock; import os; "
            code += f"lock=process_lock(Path({str(path)!r})); lock.__enter__(); os._exit(17)"
            child = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True)
            self.assertEqual(child.returncode, 17)
            with process_lock(path):
                pass


if __name__ == "__main__":
    unittest.main()
