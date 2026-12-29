"""Projection must join all independent fsyncs before advancing each barrier."""
from contextlib import closing
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from athena import evidence_store, instrument, ledger, research, result_journal as j


class JournalSync(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.journal = j.Journal(self.base)
        self.db = self.enterContext(closing(ledger.initialize(self.base)))
        ledger.control(self.db, {"mode": "running"})
        ledger.control(self.db, {"slots": 64, "seconds": 60})
        self.engine = research.engine()
        self.paths = []
        for _ in range(6):
            job = ledger.claim(self.db, {"LAB-001", "LAB-003", "FRA-01"})
            value = research.investigate(job["lab"], job["number"])
            self.paths.append(j.publish(self.journal, job, self.engine, value))
        self.root = self.base / "evidence-objects-v1"
        self.partitions = {self.root / j.digest(path.read_bytes())[:2] for path in self.paths}
        self.retire = {path.parent for path in self.paths}
        self.assertGreaterEqual(min(len(self.partitions),len(self.retire)), 2)

    def project(self, defer=False):
        return j.project_many(self.journal, self.db, self.paths, self.engine, defer_analysis=defer)

    def test_shared_pool_overlaps_real_flushes_and_joins_before_parent_and_commit(self):
        stages, finished, workers = [], [], set()
        archive = threading.Barrier(2, timeout=5)
        retirement = threading.Barrier(2, timeout=5)
        sync = j.sync_directory
        lock = threading.Lock()
        seen = {archive: 0, retirement: 0}
        def flush(path):
            if path == self.root:
                self.assertCountEqual(finished, [self.base, *self.partitions])
            elif path != self.base:
                barrier = archive if path in self.partitions else retirement
                with lock:
                    workers.add(threading.current_thread())
                    seen[barrier] += 1
                    rendezvous = seen[barrier] <= 2
                if rendezvous:
                    barrier.wait()
            sync(path)
            finished.append(path)

        def trace(stage):
            stages.append(stage)
            if stage == "Wait for writer admission":
                self.assertCountEqual(finished, [self.base, *self.partitions, self.root])
            if stage == "Journal batch complete":
                self.assertCountEqual(finished, [self.base, *self.partitions, self.root, *self.retire])
        instrument.drain()
        with self.journal.sync_pool(), instrument.stages(trace), \
             patch.object(evidence_store, "sync_directory", flush), patch.object(j, "sync_directory", flush):
            self.project()
        self.assertTrue(2 <= len(workers) <= 4)
        self.assertTrue(all(not thread.is_alive() for thread in workers))
        self.assertLess(stages.index("Sync archive partitions"), stages.index("Sync archive root"))
        self.assertLess(stages.index("Commit ledger transaction"), stages.index("Sync journal partitions"))
        metrics = {row["name"]:row for row in instrument.drain()[1]}
        for name, paths in (("Sync archive partitions",self.partitions),("Sync journal partitions",self.retire)):
            self.assertEqual(metrics[name]["calls"], len(paths))
            self.assertGreaterEqual(metrics[name]["ms"], 0)
        self.assertFalse(list(self.journal.pending()))

    def test_archive_failure_fences_all_workers_and_replays(self):
        failed = min(self.partitions)
        completed = []
        def fail(path):
            if path == failed:
                raise OSError("archive fsync fault")
            if path in self.partitions:
                time.sleep(.02)
            j.sync_directory(path)
            completed.append(path)
        with self.journal.sync_pool(), patch.object(evidence_store, "sync_directory", fail):
            with self.assertRaises(j.JournalError):
                self.project()
            self.assertCountEqual(completed, [self.base, *(self.partitions-{failed})])
            self.assertEqual(self.db.execute("SELECT count(*) FROM projected_receipts").fetchone()[0],0)
            self.assertCountEqual(self.journal.pending(), self.paths)
        self.assertEqual(j.replay(self.journal,self.db,self.engine),len(self.paths))

    def test_submission_failure_joins_already_scheduled_flush(self):
        completed = []
        def flush(path):
            time.sleep(.02)
            completed.append(path)
        with self.journal.sync_pool():
            pool = self.journal._sync_pool
            submit = pool.submit
            def partial(fn, path):
                if path != min(self.partitions):
                    raise RuntimeError("partial submission")
                return submit(fn,path)
            with patch.object(pool,"submit",partial), self.assertRaisesRegex(RuntimeError,"partial"):
                j.sync_partitions(self.partitions,pool,"Sync archive partitions",flush)
            self.assertEqual(completed,[min(self.partitions)])

    def test_retirement_failure_joins_before_reporting_and_keeps_durable_evidence(self):
        failed = min(self.retire)
        completed = []
        original = j.sync_directory
        def fail(path):
            if path == failed:
                raise OSError("retirement fsync fault")
            time.sleep(.02)
            original(path)
            completed.append(path)
        with self.journal.sync_pool(), patch.object(j, "sync_directory", fail):
            with self.assertRaisesRegex(j.JournalError, "Cannot sync projected"):
                self.project()
            self.assertCountEqual(completed,self.retire-{failed})
        store = evidence_store.Store(self.base,read_only=True)
        keys = list(self.db.execute("SELECT object_sha256 FROM evidence_objects"))
        self.assertEqual(len(keys),len(self.paths))
        for key, in keys:
            self.assertEqual(j.digest(store.get(key)),key)
        self.assertEqual(self.db.execute("SELECT count(*) FROM projected_receipts").fetchone()[0],len(keys))

    def test_deferred_replay_is_read_only_in_archive_and_fails_closed_on_tampering(self):
        self.assertEqual(self.project(defer=True),set(self.paths))
        store = evidence_store.Store(self.base,read_only=True)
        with self.assertRaises(j.JournalError):
            store.put_many([])
        key = self.db.execute("SELECT object_sha256 FROM evidence_objects LIMIT 1").fetchone()[0]
        # Replace the archive directory entry without changing the journal inode.
        path = store.path(key)
        path.unlink()
        path.write_bytes(b"tampered")
        with patch.object(evidence_store,"sync_directory",side_effect=AssertionError("archive write")):
            with self.assertRaisesRegex(j.JournalError,"digest"):
                self.project()
            self.assertCountEqual(self.journal.pending(),self.paths)
