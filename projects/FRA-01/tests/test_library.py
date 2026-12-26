"""Offline contract checks. No browser, package, corpus or private campaign required."""
from hashlib import sha256
from html.parser import HTMLParser
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from library import build, render, reports


class Inspect(HTMLParser):
    def __init__(self, data):
        super().__init__()
        self.ids, self.links, self.inputs = [], [], []
        self.feed(data.decode())
        self.close()

    def handle_starttag(self, tag, pairs):
        attrs = dict(pairs)
        if "id" in attrs:
            self.ids.append(attrs["id"])
        if "href" in attrs:
            self.links.append(attrs["href"])
        if tag in ("button", "select", "input"):
            self.inputs.append(tag)
        if any(name in attrs for name in ("src", "srcset", "action")):
            raise AssertionError("external resource in offline discovery")


class LibraryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files = build.build()
        cls.catalog = json.loads(cls.files["catalog.json"])
        cls.sample = json.loads((build.ROOT/"library/records/hidden-cell.json").read_bytes())

    def test_published_matches_rebuild(self):
        render.write(self.files, build.DEST, check=True)
        self.assertEqual(self.files, build.build())
        self.assertEqual(self.catalog["schema"], "bounded-library/1")
        self.assertTrue({"Positive","Mixed","Negative"} <= {r["result"] for r in self.catalog["records"]})

    def test_self_contained_pages_and_graph(self):
        index = Inspect(self.files["index.html"])
        records = self.catalog["records"]
        self.assertEqual({s.split("#")[0] for s in index.links}, self.files.keys()-{"catalog.json", "research.json"})
        self.assertEqual(len(records), len(self.files)-4)
        for r in records:
            data = self.files[r["slug"]+".html"]
            page = Inspect(data)
            self.assertEqual(len(page.ids), len(set(page.ids)), r["slug"])
            self.assertTrue(page.inputs)
            if r["slug"] == "half-byte":
                # Optional reading linked by the original note. Never loaded at runtime.
                page.links.remove("https://yuvalfilmus.cs.technion.ac.il/Manuscripts/Harper.pdf")
            self.assertEqual(set(page.links), {"index.html", *(k+".html" for k in r["related"])})
            self.assertTrue(set(page.links) <= self.files.keys())
            self.assertNotIn(b".runtime/", data)
            self.assertNotIn(b"fetch(", data)
            self.assertIn(b"Content-Security-Policy", data)
            for key in r["evidence"]:
                src = self.catalog["sources"][key]
                self.assertIn(src["sha256"].encode(), data)
                self.assertEqual(len(src["sha256"]), 64)

    def test_checked_arm_matches_archive_and_refuses_drift(self):
        with TemporaryDirectory() as td:
            root = Path(td)
            ledger = json.loads((build.ROOT/"data/fringe-v1.json").read_bytes())
            for arm, pins in ledger["runs"].items():
                run = root/arm
                run.mkdir()
                (run/"complete.json").write_text(json.dumps(pins))
                for key in pins:
                    name = key+".json"
                    (run/name).write_bytes((build.ROOT/"evidence/fringe"/name).read_bytes())
                self.assertEqual(build.build(run), self.files)
                (run/name).write_bytes(b"corrupt")
                with self.assertRaisesRegex(ValueError, "unverified evidence"):
                    build.publish_run(run)
                self.assertFalse((run/"discoveries").exists())
                (run/"complete.json").write_text("{}")
                with self.assertRaisesRegex(ValueError, "unrecognised run"):
                    build.build(run)

    def test_output_drift_extra_and_links(self):
        with TemporaryDirectory() as td:
            user_page = Path(td)/"index.html"
            user_page.write_text("not generated")
            with self.assertRaisesRegex(ValueError, "unowned"):
                render.write(self.files, Path(td))
            self.assertEqual(user_page.read_text(), "not generated")
            dest = Path(td)/"out"
            render.write(self.files, dest)
            index = dest/"index.html"
            index.write_text("changed")
            with self.assertRaisesRegex(ValueError, "stale"):
                render.write(self.files, dest, check=True)
            index.unlink()
            first = dest/"half-byte.html"
            first.write_text("previous edition")
            index.symlink_to(dest/"catalog.json")
            with self.assertRaisesRegex(ValueError, "unsafe"):
                render.write(self.files, dest)
            self.assertEqual(first.read_text(), "previous edition")
            extra = dest/"keep.txt"
            extra.write_text("keep")
            with self.assertRaisesRegex(ValueError, "unexpected output"):
                render.write(self.files, dest)
            self.assertEqual(extra.read_text(), "keep")

    def bundle(self, item):
        with TemporaryDirectory() as td:
            rows, src = [], {}
            (Path(td)/"hidden-cell.json").write_text(json.dumps(item))
            render.load_records(Path(td), rows, src)
            return render.render(rows, src, "Another project")

    def test_portable_data_only_record(self):
        raw = self.bundle(self.sample)
        self.assertEqual(set(raw), {"index.html","hidden-cell.html","catalog.json"})
        self.assertIn(b"Another project", raw["index.html"])
        path = build.ROOT/"library/records/hidden-cell.json"
        self.assertIn(sha256(path.read_bytes()).hexdigest().encode(), self.files["hidden-cell.html"])

    def test_record_text_is_inert(self):
        injected = "</script><img src=x onerror=alert(1)>"
        item = {**self.sample, "question": injected, "cases": [
            {**self.sample["cases"][0], "interpretation": injected}, self.sample["cases"][1]]}
        out = self.bundle(item)
        for name in ("index.html", "hidden-cell.html"):
            self.assertNotIn(b"<img", out[name])
            self.assertEqual(out[name].count(b"</script>"), 1)
            Inspect(out[name])

    def test_incomplete_and_unsafe_records(self):
        for change in [dict(related=["missing"]), dict(related=["hidden-cell"]), dict(boundary=""),
                       dict(cases=self.sample["cases"][:1]), dict(result="Proven"), dict(replay=""),
                       dict(script="alert(1)"), dict(slug="../escape"), dict(schema="other")]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.bundle({**self.sample, **change})

    def test_recovery_id_list_against_exhaustive_atlas(self):
        from fra01 import atlas
        data, _ = build.evidence(build.ROOT)
        ids = [i for i, table in enumerate(atlas.tables()) if table == bytes(range(256))]
        self.assertIn(209, ids)
        self.assertEqual(ids, data["recovery"]["aliases"]["identity_ids"])

    def test_report_totals_are_recomputed(self):
        data, _ = build.evidence(build.ROOT)
        changed = data["residual"].replace("156,116", "156,119", 1)
        self.assertNotEqual(data["residual"], changed)
        with self.assertRaises(ValueError):
            reports.entries({**data,"residual": changed})

