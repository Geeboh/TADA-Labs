from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest
from unittest.mock import patch

from athena import atlas_replay, deep_dive, replay_snapshot, science_intake as intake, workspace

ROOT = workspace.ROOT


class ScienceIntake(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory()))

    def test_thousand_submissions_do_not_change_frozen_dependencies(self):
        evidence = (ROOT / "docs/representation/uro/evidence.json").read_bytes()
        before = atlas_replay.qualified_software(ROOT,evidence)
        seen = set()
        for i in range(1000):
            row = intake.submit(self.base, f"Investigate reversible representation {i}")
            self.assertTrue(row["created"])
            seen.add(row["id"])
        self.assertEqual(len(seen),1000)
        after = ""
        listed = set()
        while True:
            page = intake.list_page(self.base,after,100)
            listed.update(r["id"] for r in page["items"])
            if page["next"] is None:
                break
            after=page["next"]
        self.assertEqual(seen,listed)
        self.assertEqual(before,atlas_replay.qualified_software(ROOT,evidence))
        self.assertFalse((self.base/"director.db").exists())
        self.assertFalse((self.base/"deep-dives").exists())

    def test_retry_and_multiple_channels_never_duplicate_assignment(self):
        question="Does X differ from x?"
        first=intake.submit(self.base,question)
        second=intake.submit(self.base,question,channel="autonomous")
        self.assertEqual(first["id"],second["id"])
        self.assertFalse(second["created"])
        self.assertNotEqual(first["receipt"],second["receipt"])
        self.assertNotEqual(first["id"],intake.identity(question.lower()))
        a=deep_dive.nominate(self.base,first["id"])
        b=deep_dive.nominate(self.base,first["id"])
        self.assertEqual(a["id"],b["id"])
        self.assertEqual(a["status"],"Proposed")
        self.assertEqual(len(deep_dive.dashboard(self.base)["active"]),1)
        self.assertEqual(deep_dive.tracked_questions(self.base),set())
        change=dict(id=a["id"],revision=a["revision"],action="approve",mode="auto",settings=a["defaults"])
        approved=deep_dive.control(self.base,change)
        self.assertEqual(approved["status"],"Approved")
        self.assertEqual(approved["approval"]["scope"]["submitted_sha256"],sha256(question.encode()).hexdigest())
        with self.assertRaises(ValueError):
            deep_dive.control(self.base,change)

    def test_lock_contention_and_retry(self):
        gate=Barrier(2)
        def contender():
            gate.wait()
            with self.assertRaises(RuntimeError):
                intake.submit(self.base,"one question",channel="autonomous")
        with ThreadPoolExecutor(1) as workers:
            with workspace.exclusive(self.base,"science-inbox"):
                task=workers.submit(contender)
                gate.wait()
                task.result(timeout=5)
        self.assertTrue(intake.submit(self.base,"one question")["created"])
        self.assertFalse(intake.submit(self.base,"one question",channel="autonomous")["created"])

    def test_tamper_fails_before_approval(self):
        row=intake.submit(self.base,"Question A")
        proposal=deep_dive.nominate(self.base,row["id"])
        path=self.base/"science-inbox"/(row["id"]+".json")
        altered=json.loads(path.read_bytes());altered["text"]="Question B"
        path.write_text(json.dumps(altered))
        with self.assertRaises(ValueError):
            deep_dive.control(self.base,dict(id=proposal["id"],revision=proposal["revision"],
                 action="approve",mode="auto",settings=proposal["defaults"]))

    def test_replay_uses_pinned_archive_not_live_sources(self):
        evidence=(ROOT/"docs/representation/uro/evidence.json").read_bytes()
        with TemporaryDirectory() as temp:
            root=Path(temp)
            for name in (replay_snapshot.ARCHIVE,replay_snapshot.MANIFEST):
                target=root/name;target.parent.mkdir(parents=True,exist_ok=True)
                target.write_bytes((ROOT/name).read_bytes())
            path=root/"athena/phase_knowledge.py";path.parent.mkdir();path.write_text("raise RuntimeError('live inventory unavailable')")
            self.assertEqual(atlas_replay.qualified_software(root,evidence),
                             atlas_replay.qualified_software(ROOT,evidence))
            (root/replay_snapshot.ARCHIVE).write_bytes(b"tampered")
            with self.assertRaises(ValueError):
                atlas_replay.qualified_software(root,evidence)
