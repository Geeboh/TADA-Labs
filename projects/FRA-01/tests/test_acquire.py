"""Pinned acquisition must be optional, resumable and incapable of replacement."""

import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fra01 import acquire, corpus


class TestFetch(unittest.TestCase):
    def setUp(self):
        runtime = Path(__file__).resolve().parents[3] / ".runtime" / "fra-01"
        runtime.mkdir(parents=True, exist_ok=True)
        directory = tempfile.TemporaryDirectory(dir=runtime)
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.dest = self.root / "sources" / "calgary"
        self.data = {"one": b"abc", "two": b"1234"}
        self.pin = self.root / "calgary.json"
        self.pin.write_text(json.dumps({"schema": corpus.MANIFEST, "files": [
            {"id": key, "path": key, "sha256": hashlib.sha256(data).hexdigest(),
             "size": len(data), "licence": "test", "provenance": "synthetic"}
            for key, data in self.data.items()
        ]}))
        self.enterContext(patch.object(acquire, "MANIFESTS", self.root))
        opener = self.enterContext(patch("urllib.request.build_opener"))
        self.open = opener.return_value.open
        self.open.side_effect = self.response

    def response(self, url, timeout):
        self.assertTrue(url.startswith(acquire.BASE + "/calgary/"))
        self.assertEqual(timeout, 30)
        response = io.BytesIO(self.data[url.split("/")[-1]])
        response.status = 200
        response.geturl = lambda: url
        return response

    def test_stopped_fetch_reuses_only_verified_files(self):
        self.data["two"] = b"bad!"
        with self.assertRaisesRegex(ValueError, "pin mismatch"):
            acquire.fetch("calgary", self.dest)
        self.assertEqual((self.dest / "one").read_bytes(), b"abc")
        self.assertEqual([p.name for p in self.dest.iterdir()], ["one"])
        self.data["two"] = b"1234"
        self.open.reset_mock()
        result = acquire.fetch("calgary", self.dest)
        self.assertEqual(self.open.call_count, 1)
        self.assertEqual(result.read_bytes(), self.pin.read_bytes())
        with corpus.external(result) as cases:
            self.assertEqual(cases, self.data)
        acquire.fetch("calgary", self.dest)
        self.assertEqual(self.open.call_count, 1)

    def test_no_replacement_or_link_traversal(self):
        self.dest.mkdir(parents=True)
        existing = self.dest / "two"
        existing.write_bytes(b"xxxx")
        with self.assertRaises(ValueError):
            acquire.fetch("calgary", self.dest)
        self.assertEqual(existing.read_bytes(), b"xxxx")
        existing.unlink()
        existing.symlink_to(self.pin)
        with self.assertRaises(ValueError):
            acquire.fetch("calgary", self.dest)
        (self.root / "link").symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(OSError):
            acquire.fetch("calgary", self.root / "link" / "calgary")
        with self.assertRaises(ValueError):
            acquire.fetch("other", self.root / "other")
        self.open.assert_not_called()

    def test_no_partial_download_or_redirect(self):
        self.data["one"] = b"abc-extra"
        with self.assertRaisesRegex(ValueError, "pin mismatch"):
            acquire.fetch("calgary", self.dest)
        self.assertEqual(list(self.dest.iterdir()), [])
        response = self.response(acquire.BASE + "/calgary/one", 30)
        response.geturl = lambda: "http://unexpected.example"
        self.open.side_effect = None
        self.open.return_value = response
        with self.assertRaisesRegex(ValueError, "unexpected corpus response"):
            acquire.fetch("calgary", self.dest)
        self.assertEqual(list(self.dest.iterdir()), [])
        self.assertIsNone(acquire._NoRedirect().redirect_request(None, None, 302, "", {}, ""))

    def test_race_during_download_never_overwrites(self):
        def race(url, timeout):
            (self.dest / "one").write_bytes(b"concurrent")
            return self.response(url, timeout)
        self.open.side_effect = race
        with self.assertRaises(FileExistsError):
            acquire.fetch("calgary", self.dest)
        self.assertEqual((self.dest / "one").read_bytes(), b"concurrent")
        self.assertEqual(len(list(self.dest.iterdir())), 1)
