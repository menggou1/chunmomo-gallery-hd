"""Offline regression for draft-import without reading or registering live drafts."""
import inspect
from pathlib import Path
import unittest

from gallery_hd.automation import run_queue


class DraftImportTest(unittest.TestCase):
    def test_draft_import_resolves_path_before_restore(self):
        # A branch-local import in restore binds Path throughout run_queue,
        # so draft-import cannot build its download path even on a fresh call.
        self.assertNotIn("Path", run_queue.__code__.co_varnames)
        self.assertIs(inspect.getclosurevars(run_queue).globals.get("Path"), Path)
