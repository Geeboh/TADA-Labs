"""Real guarded comparisons and interruption boundaries for the director pool."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

from athena import next_phase as phase, research_worker as worker, workspace as w


class ResearchWorkerTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.lock = self.enterContext(w.exclusive(self.base, "qualification-study"))
        self.job = dict(id="claim-1", stamp=time.time_ns(), revision=w.ROOT.name,
                        seconds=60, params={}, topic="BIT-11", lab_pin=None)

    def test_distinct_workers_share_guard_exclusion_not_progress_or_scratch(self):
        jobs = [self.job, dict(self.job, id="claim-2", stamp=self.job["stamp"]+1, topic="NUM-01")]
        progress = [[], []]
        with ThreadPoolExecutor(2) as pool:
            runs = [pool.submit(worker.perform, self.base, job, self.lock, steps.append)
                    for job, steps in zip(jobs, progress)]
            rows = [run.result() for run in runs]
        self.assertEqual(progress, [[1,2,3,4]]*2)
        self.assertEqual([r["decision"]["supported"] for r in rows], [True,False])
        self.assertEqual(phase.history(self.base), rows[::-1])
        self.assertEqual(len(list((self.base/"next-phase-research").iterdir())), 2)
        self.assertFalse(self.lock.closed)
        for job, row in zip(jobs, rows):
            self.assertEqual(row["claim"], job["id"])
            self.assertEqual(worker.recover(self.base, job), row)
            self.assertIsNone(worker.recover(self.base, dict(job, id="other")))
            # Simulate a crash after the report, before the ledger transaction.
            with patch.object(worker, "_probe", side_effect=AssertionError("duplicate launch")):
                self.assertEqual(worker.perform(self.base, job, self.lock, self.fail), row)
        bad = dict(rows[0], decision={"gain": 1})
        phase._save_json(self.base/"next-phase-research", bad["id"]+".json", bad)
        self.assertIsNone(worker.recover(self.base, jobs[0]))
        with self.assertRaisesRegex(RuntimeError, "already recorded"):
            worker.perform(self.base, jobs[0], self.lock, self.fail)

    def test_descendant_cannot_displace_a_seed_or_enter_seed_transfer(self):
        job = dict(self.job, topic="BIT-02", parent="seed", depth=1,
                   params={"phase_bits":3, "shifted_words":16})
        row = worker.perform(self.base, job, self.lock, lambda i:None)
        self.assertIn("gain", row["decision"])
        self.assertEqual(row["parent"], "seed")
        self.assertEqual(row["params"], job["params"])
        self.assertEqual(worker.recover(self.base, job), row)
        self.assertFalse(phase.history(self.base))
        self.assertTrue((self.base/"research-followups"/(row["id"]+".json")).is_file())
        self.assertIsNone(worker.recover(self.base, dict(job, params={"phase_bits":1})))

    def test_direct_followups_omit_only_duplicate_success_reports(self):
        job = dict(self.job, topic="BIT-02", parent="seed", depth=1,
                   params={"phase_bits":3, "shifted_words":16})
        row = worker.perform(self.base, job, self.lock, lambda _:None, retain_success=False)
        self.assertIn("gain", row["decision"])
        path = self.base/"research-followups"/(row["id"]+".json")
        self.assertFalse(path.exists())
        worker.retain_report(self.base, job, row)
        worker.retain_report(self.base, job, row)
        self.assertEqual(worker.recover(self.base, job), row)
        with self.assertRaisesRegex(RuntimeError, "matching complete result"):
            worker.retain_report(self.base, job, dict(row, decision={}))
        failed = dict(job, stamp=job["stamp"]+1)
        with patch.object(worker, "_probe", side_effect=RuntimeError("test interruption")):
            with self.assertRaisesRegex(RuntimeError, "interruption"):
                worker.perform(self.base, failed, self.lock, lambda _:None, retain_success=False)
        self.assertTrue((path.parent/f'study-{failed["stamp"]}.json').is_file())
        seed = dict(self.job, stamp=job["stamp"]+2)
        root = worker.perform(self.base, seed, self.lock, lambda _:None, retain_success=False)
        self.assertEqual(phase.history(self.base), [root])
        self.assertEqual(worker.recover(self.base, seed), root)

    def test_incomplete_pin_change_does_not_publish_success(self):
        pin = {"branch":"research/lab-004","revision":"b"*40}
        job = dict(self.job, topic="indexed-access", lab_pin=pin)
        def fake_arm(job, cwd, scratch, arm, lock, deadline):
            self.assertEqual(cwd, self.base/"trees"/"LAB-004")
            self.assertTrue(Path(scratch).is_dir())
            return phase.probe(job["topic"], arm)
        with patch.object(worker, "_probe", side_effect=fake_arm), patch.object(
                phase, "checked_pin", side_effect=[pin]*4+[dict(pin, revision="c"*40)]):
            with self.assertRaisesRegex(RuntimeError, "pin changed"):
                worker.perform(self.base, job, self.lock, lambda i:None)
        row, = phase.history(self.base)
        self.assertEqual(len(row["arms"]), 4)
        self.assertNotIn("gain", row["decision"])
        with patch.object(phase, "checked_pin", return_value=pin):
            self.assertIsNone(worker.recover(self.base, job))
            self.assertFalse(phase.evidence(self.base))

    def test_malformed_arms_and_timeout_are_inconclusive(self):
        for index, output in enumerate((b"[]", b"{", b"{}",
                b'{"protocol":"next-phase-1","arm":"A","detail":NaN}', b"X"*65537)):
            job = dict(self.job, stamp=self.job["stamp"]+index)
            with patch.object(worker.subprocess, "Popen") as launch:
                guard = launch.return_value.__enter__.return_value
                guard.returncode = 0
                guard.communicate.return_value = output, None
                with self.assertRaises(RuntimeError):
                    worker.perform(self.base, job, self.lock, lambda i:None)
                self.assertEqual(launch.call_args.kwargs["pass_fds"], (self.lock.fileno(),))
                self.assertTrue(launch.call_args.kwargs["start_new_session"])
                self.assertIsNone(worker.recover(self.base, job))
        with patch.object(worker.subprocess, "Popen") as launch:
            with self.assertRaisesRegex(RuntimeError, "deadline"):
                worker.perform(self.base, dict(self.job, stamp=time.time_ns(), seconds=0), self.lock, Mock())
            launch.assert_not_called()
        self.assertFalse(any(r["decision"]["supported"] for r in phase.history(self.base)))
