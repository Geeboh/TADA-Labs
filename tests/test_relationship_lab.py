"""A new detector has its own complete scan, independent of the original rules."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, redirect_stderr
from functools import lru_cache
from io import StringIO
import json
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from athena import (briefing, director, extraction as x, extractors, ledger, research,
                    relationship_lab as lab, rules, workspace)


@lru_cache(maxsize=128)
def _fixture(engine, name, case):
    """Only immutable synthetic inputs, scoped by source identity and test run."""
    result = research.investigate(name, case)
    return research.dump(result), research.digest(result)


def qualification_seed():
    # Sixteen shared LAB-001 inputs account for most of the repeated generation.
    # The installer can prepare them before forking independently isolated tests.
    # No ledger, admission, worker output, verifier verdict or assertion is cached.
    engine = research.engine()
    for step in range(1, 17):
        _fixture(engine, "LAB-001", research.sweep(6, step))


class RelationshipTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory()))
        self.db = self.enterContext(closing(ledger.initialize(self.base)))
        ledger.control(self.db, {"mode": "running"})
        self.pin = "a"*40
        self.engine = research.engine()
        self.enterContext(patch.object(workspace, "check_tree", return_value=self.pin))

    def record(self, name="LAB-001", step=1, width=6, review="pending", case=None):
        k = research.sweep(width, step) if case is None else case
        result, digest = _fixture(self.engine, name, k)
        with self.db:
            ledger.propose(self.db, name, k, None, "PRIVATE", 1)
            self.db.execute("""UPDATE trials SET state='done',result=?,digest=?,review=?,review_note='PRIVATE',
                           revision=?,finished=rowid WHERE lab=? AND number=?""",
                            (result, digest, review, self.pin, name, k))
        return f"{name}-{k:05d}"

    def populate(self, count=16, name="LAB-001", width=6):
        return [self.record(name, step, width) for step in range(1, count+1)]

    def study(self):
        return lab.study(self.db, self.base, self.pin)

    def status(self):
        return rules.report(self.db, self.base)["extraction"]

    def test_fixture_cache_retains_exact_synthetic_evidence_and_engine_identity(self):
        key = research.sweep(6, 1)
        result = research.investigate("LAB-001", key)
        frozen = (research.dump(result), research.digest(result))
        self.assertEqual(_fixture(self.engine, "LAB-001", key), frozen)
        # A different engine identifier forces regeneration; independent
        # additions to the cache never mutate a previous fixture.
        with patch.object(research, "investigate", wraps=research.investigate) as generate:
            self.assertEqual(_fixture(self.engine + "/different", "LAB-001", key), frozen)
            generate.assert_called_once_with("LAB-001", key)
        trial = self.record()
        with self.db:
            self.db.execute("UPDATE trials SET digest='corrupt' WHERE id=?", (trial,))
        self.assertEqual(_fixture(self.engine, "LAB-001", key), frozen)
        self.assertEqual(self.record(), trial)
        row = self.db.execute("SELECT result,digest FROM trials WHERE id=?", (trial,)).fetchone()
        self.assertEqual(tuple(row), frozen)

    def test_search_and_full_retroactive_pass_per_admission_resume_and_late_completion(self):
        self.assertFalse(lab.due(self.db))
        self.populate()
        self.record(step=19, review="rejected")
        invalid = self.record(step=21)
        with self.db:
            self.db.execute("UPDATE trials SET digest='corrupt' WHERE id=?", (invalid,))
            rules.backfill(self.db)
        self.assertTrue(lab.due(self.db))
        self.assertEqual(self.study(), "admitted")
        check = lab.replay(self.db, 1)
        self.assertTrue(any(v["check"]["passed"] for v in check["verdicts"]))
        self.assertFalse(lab.due(self.db))
        self.assertEqual(self.status()["methods"][0]["remaining"], 18)
        self.assertEqual(x.scan(self.db, 5), 5)
        with closing(ledger.initialize(self.base)) as db:
            self.assertEqual(x.scan(db), 13)
            self.assertEqual(x.scan(db), 0)
        first = self.status()["methods"][0]
        self.assertEqual(first["scanned"], 18)
        self.assertGreaterEqual(first["skipped"], 2)
        self.assertGreater(first["matches"], 0)
        self.assertEqual(self.study(), "admitted")
        new, old = self.status()["methods"]
        self.assertEqual(old, first)
        self.assertNotEqual(new["id"], old["id"])
        self.assertEqual(new["remaining"], 18)
        self.assertEqual(x.scan(self.db), 18)
        # A trial enqueued at startup has a lower rowid than the archived cases.
        self.record(case=0)
        self.assertEqual(x.scan(self.db), 1)
        self.assertEqual(x.scan(self.db), 0)
        for m in self.status()["methods"]:
            self.assertEqual(m["scanned"], 19)
            self.assertEqual(m["counterexamples"]+m["matches"]+m["skipped"], 19)
        report = rules.report(self.db, self.base)
        self.assertNotIn("PRIVATE", json.dumps(report))
        learned = [r for r in report["groups"][1]["rules"] if r["id"].startswith("extracted/")]
        self.assertEqual(len(learned), 2)
        self.assertTrue(all(r["examples"][0]["points"] for r in learned))
        self.assertEqual(self.db.execute("PRAGMA integrity_check").fetchone()[0], "ok")

    def test_replacement_or_rejection_revokes_evidence_and_affected_admissions(self):
        seed = self.populate()[0]
        self.assertEqual(self.study(), "admitted")
        x.scan(self.db)
        with self.db:
            self.db.execute("UPDATE trials SET review='accepted' WHERE id=?", (seed,))
        self.assertEqual(len(self.status()["methods"]), 1)
        with self.db:
            self.db.execute("UPDATE trials SET review='rejected' WHERE id=?", (seed,))
        self.assertFalse(self.status()["methods"])
        self.assertEqual(self.status()["rounds"][0]["decision"], "withdrawn")
        self.assertEqual(self.db.execute("SELECT count(*) FROM extraction_evidence").fetchone()[0], 0)
        with self.assertRaises(ValueError):
            lab.replay(self.db, 1)

    def test_cannot_qualify_on_replayed_or_changing_evidence(self):
        seed = self.populate()[1]
        with patch.object(lab, "_propose", return_value=[]), self.assertRaisesRegex(ValueError, "replay"):
            self.study()
        self.assertFalse(self.status()["rounds"])
        real = lab._propose
        def changed(*args):
            candidates = real(*args)
            with closing(ledger.connect(self.base)) as other, other:
                other.execute("UPDATE trials SET review='rejected' WHERE id=?", (seed,))
            return candidates
        with patch.object(lab, "_propose", changed), self.assertRaisesRegex(ValueError, "evidence changed"):
            self.study()
        self.assertFalse(self.status()["methods"])
        self.assertFalse(self.status()["rounds"])

    def test_admission_includes_completions_during_qualification(self):
        self.populate()
        propose = lab._propose
        def finish_trial(*args):
            candidates = propose(*args)
            with closing(ledger.connect(self.base)) as other, patch.object(self, "db", other):
                self.record(step=17)
            return candidates
        with patch.object(lab, "_propose", finish_trial):
            self.assertEqual(self.study(), "admitted")
        with self.db:
            self.db.execute("UPDATE extraction_rounds SET time=0")
        self.assertEqual(self.db.execute("SELECT last_seq FROM extraction_rounds").fetchone()[0], 17)
        self.assertEqual(x.scan(self.db, 16), 16)
        self.assertFalse(lab.due(self.db))
        self.assertEqual(x.scan(self.db), 1)
        self.assertTrue(lab.due(self.db))

    def test_no_evidence_or_progress_committed_on_interrupted_scan(self):
        self.populate()
        self.study()
        self.db.execute("""CREATE TEMP TRIGGER fault BEFORE UPDATE OF pos ON extraction_methods
                           BEGIN SELECT raise(ABORT,'interrupted scan'); END""")
        import sqlite3
        with self.assertRaisesRegex(sqlite3.IntegrityError, "interrupted scan"):
            x.scan(self.db)
        self.assertEqual(self.db.execute("SELECT count(*) FROM extraction_evidence").fetchone()[0], 0)
        self.assertEqual(self.status()["methods"][0]["scanned"], 0)
        with closing(ledger.initialize(self.base)) as restarted:
            self.assertEqual(x.scan(restarted), 16)
        self.assertEqual(self.status()["methods"][0]["remaining"], 0)

    def test_pause_during_scan_does_not_skip_work_or_hold_a_write_lock(self):
        self.populate()
        self.study()
        real = extractors.evaluate
        def pause(*args):
            with closing(ledger.connect(self.base)) as other:
                ledger.control(other, {"mode": "paused"})
            return real(*args)
        with patch.object(extractors, "evaluate", pause):
            self.assertEqual(x.scan(self.db, 1), 0)
        self.assertEqual(self.status()["methods"][0]["scanned"], 0)
        ledger.control(self.db, {"mode": "running"})
        self.assertEqual(x.scan(self.db), 16)

    def test_flat_inputs_decline_replay_and_cooldown(self):
        for width in range(2, 15):
            self.record(step=64, width=width)
        self.assertEqual(self.study(), "declined")
        self.assertFalse(self.status()["methods"])
        self.assertEqual(lab.replay(self.db, 1)["decision"], "declined")
        self.assertFalse(lab.due(self.db))
        with self.db:
            self.db.execute("UPDATE extraction_rounds SET time=0")
        self.assertTrue(lab.due(self.db))

    def test_preexisting_ledger_index_backfill_and_repeated_startup(self):
        self.populate()
        with self.db:
            self.db.execute("DELETE FROM extraction_sources")
            self.db.execute("DELETE FROM extraction_lab")
        for _ in range(2):
            with closing(ledger.initialize(self.base)) as db:
                self.assertEqual(db.execute("SELECT count(*) FROM extraction_sources").fetchone()[0], 16)
        self.assertEqual(self.study(), "admitted")
        x.scan(self.db)
        self.assertEqual(self.status()["methods"][0]["scanned"], 16)
        with patch.object(x, "engine", return_value="changed"):
            x.check_engine(self.db)
        self.assertFalse(self.status()["methods"])
        self.assertEqual(self.status()["rounds"][0]["decision"], "withdrawn")

    def test_only_new_conditions_count_towards_promotion(self):
        self.populate()
        self.assertEqual(self.study(), "admitted")
        self.populate(name="INV-LAB-001")
        self.populate(name="FRA-01")
        x.scan(self.db)
        self.assertFalse(list(x.leads(self.db)))
        self.assertFalse(briefing.brief(self.db)["relationship_leads"])
        # A controlled qualified detector to exercise the promotion gate independently of ranking.
        recipe = dict(source="suffix",x="weighted",y="bytes",transform="level",test="minimum")
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO extraction_methods(id,generation,recipe) VALUES(?,1,?)",
                            (research.digest(recipe),research.dump(recipe)))
        self.populate(width=8)
        self.populate(name="LAB-003",width=8)
        while x.scan(self.db):
            pass
        leads = list(x.leads(self.db))
        self.assertTrue(leads)
        self.assertIn(b"/rules#extracted/", (director.render(self.base)/"index.html").read_bytes())
        self.assertIn("formula", briefing.brief(self.db)["relationship_leads"][0])

    def test_side_lab_uses_git_writer_recovers_from_blocked_setup_and_checks_pin(self):
        self.populate()
        service = lab.Service()
        with ThreadPoolExecutor(1) as setup, ThreadPoolExecutor(1) as analyst:
            def tick():
                service.next = 0
                service.tick(self.base,self.db,setup,analyst)
                if service.pending:
                    service.pending.exception(timeout=15)
            with patch.object(workspace,"prepare",side_effect=RuntimeError("private")):
                tick()
                tick()
            self.assertIn("Deferred", self.status()["status"])
            self.assertTrue(x.running(self.db))
            # An actual SQLite error includes its standard code and full private
            # diagnostics; the dashboard never needs the raw exception string.
            with closing(sqlite3.connect(":memory:")) as failing:
                try:
                    failing.execute("SELECT * FROM nonexistent")
                except sqlite3.OperationalError as error:
                    failure = error
            log = StringIO()
            with (patch.object(workspace,"prepare",side_effect=failure),
                  redirect_stderr(log)):
                tick()
                tick()
            self.assertIn("SQLITE_ERROR",self.status()["status"])
            self.assertNotIn("nonexistent",self.status()["status"])
            self.assertIn("no such table",log.getvalue())
            from athena import engineering_diagnosis
            trace = engineering_diagnosis.report(self.base,{"lab":"Extraction"})
            self.assertEqual(trace["sqlite_code"],"SQLITE_ERROR")
            self.assertEqual(trace["error"],"OperationalError")
            self.assertEqual(self.db.execute("SELECT count(*) FROM lessons WHERE lab='Extraction'").fetchone()[0],2)
            with patch.object(workspace,"prepare",return_value=(self.base,self.pin)) as prepare:
                tick()
                tick()
                tick()
                prepare.assert_called_once_with(self.base, x.LAB)
            self.assertEqual(self.status()["methods"][0]["scanned"],16)
            self.record(step=17)
            # Reproduce genuine lock contention in a separate disposable DB.
            probe = self.base/"lock-probe.db"
            with closing(sqlite3.connect(probe,timeout=0)) as writer, closing(sqlite3.connect(probe,timeout=0)) as peer:
                writer.execute("BEGIN IMMEDIATE")
                try:
                    peer.execute("BEGIN IMMEDIATE")
                except sqlite3.OperationalError as error:
                    busy = error
                writer.rollback()
            with patch.object(lab,"work",side_effect=busy),redirect_stderr(StringIO()):
                tick()
                tick()
            self.assertIn("Database contention",self.status()["status"])
            self.assertIn("SQLITE_BUSY",self.status()["status"])
            self.assertEqual(self.status()["methods"][0]["scanned"],16)
            with patch.object(workspace,"prepare",return_value=(self.base,self.pin)):
                tick()
                tick()
                tick()
            self.assertEqual(self.status()["methods"][0]["scanned"],17)
            with patch.object(workspace,"prepare",return_value=(self.base,"b"*40)):
                with self.assertRaisesRegex(ValueError,"branch changed"):
                    lab.prepare(self.base)
