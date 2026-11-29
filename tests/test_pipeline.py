import hashlib
import io
import os
import tempfile
import unittest
from email.message import Message
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

import py7zr

from gallery_hd.archives import extract_archive, safe_parts
from gallery_hd.catalog import REPOSITORY, empty_index, validate_index
from gallery_hd.download import fetch_source
from gallery_hd.processor import prepare, verify_prepared
from gallery_hd.release import publish, retry_delay
from gallery_hd.site import build_site
from gallery_hd.storage import GIB, Budget, GalleryError, file_digest, read_json, write_json
from tests.fixtures import SYNTHETIC_PASSWORD, make_fixture


class ExampleRelease:
    tag = "gallery-synthetic"

    def __init__(self):
        self.assets = {}
        self.upload_count = 0
        self.fail_after = None
        self.corrupt_verification = False

    def list_assets(self):
        if self.corrupt_verification and self.assets:
            return {name: {**asset, "digest": "sha256:" + "0" * 64} for name, asset in self.assets.items()}
        return self.assets.copy()

    def upload(self, path):
        self.upload_count += 1
        if self.upload_count == self.fail_after:
            raise GalleryError("Synthetic interruption")
        size, sha256 = file_digest(path)
        self.assets[path.name] = {
            "state": "uploaded", "size": size, "digest": "sha256:" + sha256,
            "browser_download_url": f"https://github.com/{REPOSITORY}/releases/download/{self.tag}/{path.name}",
        }


class PipelineTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.root = Path(cls.temp.name).resolve()
        cls.originals, cls.first, cls.outer = make_fixture(cls.root / "input")

    def budget(self, limit=GIB):
        return Budget(self.root, limit, 120, reserve=0)

    def stage(self, source, name, password=SYNTHETIC_PASSWORD, depth=3, limit=GIB):
        batch = self.root / name / "album"
        index = prepare(source, batch, "album", "Synthetic", "synthetic", password, self.budget(limit), depth)
        return batch, index

    def test_source_outer_and_split_have_equivalent_resources(self):
        cases = ((self.originals, "files"), (self.outer, "7z"), (self.first, "split-7z"))
        manifests = []
        for source, kind in cases:
            batch, index = self.stage(source, kind)
            self.assertEqual(index["albums"][0]["source"]["kind"], kind)
            photos = index["albums"][0]["photos"]
            self.assertEqual([photo["name"] for photo in photos], ["frame1.jpg", "frame2.jpg", "frame10.jpg"])
            for photo in photos:
                original = photo["variants"]["original"]
                self.assertEqual(file_digest(self.originals / photo["name"]), (original["bytes"], original["sha256"]))
            self.assertEqual(verify_prepared(batch, self.budget())[0], index)
            manifests.append(photos)
        self.assertEqual(manifests[0], manifests[1])
        self.assertEqual(manifests[1], manifests[2])

    def test_wrong_password_depth_and_disk_budget_leave_no_prepared_output(self):
        for name, password, depth, limit in (
            ("password", "incorrect", 3, GIB), ("depth", SYNTHETIC_PASSWORD, 1, GIB),
            ("budget", SYNTHETIC_PASSWORD, 3, 32),
        ):
            with self.subTest(name=name), self.assertRaises(GalleryError):
                self.stage(self.outer, name, password, depth, limit)
            batch = self.root / name / "album"
            self.assertFalse((batch / "prepared").exists())
            self.assertIsNotNone(read_json(batch / "state.json")["failure"])

    def test_missing_volume_and_invalid_entry_paths(self):
        incomplete = self.root / "incomplete"
        incomplete.mkdir()
        first = incomplete / self.first.name
        first.write_bytes(self.first.read_bytes())
        with self.assertRaisesRegex(GalleryError, "截断或分卷缺失"):
            self.stage(first, "missing")
        (incomplete / "source.7z.003").write_bytes(b"x")
        with self.assertRaisesRegex(GalleryError, "分卷缺失或编号重复"):
            self.stage(first, "gapped")
        for path in ("../escape.jpg", "x/../../escape.jpg", "C:/escape.jpg", "/bad.jpg", "a/NUL.png", "a/file:ads"):
            with self.subTest(path=path), self.assertRaises(GalleryError):
                safe_parts(path)

    def test_case_collisions_rejected_before_extraction(self):
        source = self.root / "collision.7z"
        with py7zr.SevenZipFile(source, "x") as archive:
            archive.write(self.originals / "frame1.jpg", "Photo/one.jpg")
            archive.write(self.originals / "frame2.jpg", "photo/two.jpg")
        target = self.root / "collision-output"
        target.mkdir()
        with self.assertRaisesRegex(GalleryError, "父目录路径冲突"):
            extract_archive(source, target, None, self.budget())
        self.assertEqual(list(target.iterdir()), [])

    def test_archive_link_rejected(self):
        link = self.root / "link"
        try:
            link.symlink_to(self.originals / "frame1.jpg")
        except OSError as error:
            if os.name == "nt" and getattr(error, "winerror", None) in (5, 1314):
                self.skipTest("Windows did not grant symlink creation privilege")
            raise
        source = self.root / "link.7z"
        with py7zr.SevenZipFile(source, "x") as archive:
            archive.write(link, "link.jpg")
        with self.assertRaisesRegex(GalleryError, "链接"):
            self.stage(source, "link-test")

    def test_publish_resumes_and_index_is_atomic(self):
        batch, _ = self.stage(self.originals, "resume")
        index_file = self.root / "index-resume.json"
        write_json(index_file, empty_index())
        release = ExampleRelease()
        release.fail_after = 2
        with self.assertRaisesRegex(GalleryError, "interruption"):
            publish(batch, index_file, release, self.budget())
        self.assertEqual(read_json(index_file), empty_index())
        self.assertEqual(len(release.assets), 1)
        self.assertEqual(read_json(batch / "state.json")["phase"], "processing")
        index = publish(batch, index_file, release, self.budget())
        self.assertEqual(release.upload_count, len(release.assets) + 1)
        self.assertEqual(read_json(index_file), index)
        self.assertEqual(read_json(batch / "state.json")["phase"], "indexed")
        validate_index(index)
        count = release.upload_count
        self.assertEqual(publish(batch, index_file, release, self.budget()), index)
        self.assertEqual(release.upload_count, count)

    def test_remote_hash_mismatch_keeps_index_unchanged(self):
        batch, _ = self.stage(self.originals, "mismatch")
        index_file = self.root / "index-mismatch.json"
        write_json(index_file, empty_index())
        release = ExampleRelease()
        release.corrupt_verification = True
        with self.assertRaisesRegex(GalleryError, "SHA-256"):
            publish(batch, index_file, release, self.budget())
        self.assertEqual(read_json(index_file), empty_index())
        self.assertEqual(read_json(batch / "state.json")["phase"], "uploaded")

    def test_local_corruption_and_public_output(self):
        batch, _ = self.stage(self.originals, "corruption")
        index, assets = verify_prepared(batch, self.budget())
        output = self.root / "local-site"
        build_site(index, output, batch / "prepared/assets", assets, self.budget())
        self.assertEqual(read_json(output / "index.json"), index)
        self.assertEqual({path.name for path in (output / "assets").iterdir()}, assets.keys())
        next((batch / "prepared/assets").iterdir()).write_bytes(b"changed")
        with self.assertRaisesRegex(GalleryError, "SHA-256"):
            verify_prepared(batch, self.budget())
        public = self.root / "public-site"
        build_site(empty_index(), public)
        self.assertFalse((public / "assets").exists())

    def test_rate_limit_wait_and_permissions_error(self):
        headers = Message()
        headers["Retry-After"] = "4"
        self.assertGreaterEqual(retry_delay(HTTPError("", 429, "", headers, None)), 4)
        self.assertIsNone(retry_delay(HTTPError("", 404, "", Message(), None)))

    def test_fetch_is_hash_gated_and_keeps_existing_target(self):
        data = b"synthetic download"
        digest = hashlib.sha256(data).hexdigest()
        output = self.root / "fetched.7z"

        def response(*_args, **_kwargs):
            stream = io.BytesIO(data)
            stream.headers = {"Content-Length": str(len(data))}
            return stream

        with (
            patch.dict(os.environ, {"GALLERY_SOURCE_URL": "https://example.invalid/source"}),
            patch("gallery_hd.download.build_opener") as opener,
        ):
            opener.return_value.open.side_effect = response
            with self.assertRaisesRegex(GalleryError, "SHA-256"):
                fetch_source(output, "0" * 64, self.budget())
            self.assertFalse(output.exists())
            fetch_source(output, digest, self.budget())
            self.assertEqual(output.read_bytes(), data)
            with self.assertRaisesRegex(GalleryError, "目标已存在"):
                fetch_source(output, digest, self.budget())
            self.assertEqual(output.read_bytes(), data)


if __name__ == "__main__":
    unittest.main()
