"""Measured performance signals and reversibility on durable synthetic ledgers."""
from contextlib import closing
import json
from pathlib import Path
import tempfile
import time
import unittest

from athena import improvement, ledger, performance


class PerformanceTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db = self.enterContext(closing(ledger.initialize(self.root)))
        self.db.execute("UPDATE director SET slots=4")
        self.db.commit()
        self.number = 50

    def jobs(self, count, duration, lab="LAB-001", slots=2, weight=2, failures=0, start=0):
        with self.db:
            for k in range(count):
                self.number += 1
                begin = start + k*5
                state = "failed" if k < failures else "done"
                self.db.execute("""INSERT INTO trials(id,lab,number,started,finished,state,weight,allocated)
                        VALUES(?,?,?,?,?,?,?,?)""",
                        (f"{lab}-{self.number:05d}", lab, self.number, begin,
                         begin+duration, state, weight, slots))
                if state == "failed":
                    self.db.execute("INSERT INTO lessons VALUES(?,?,?,?,?,'open',NULL)",
                                    (begin+duration, lab, str(self.number), "Worker error", "Diagnose"))

    def fast(self):
        self.jobs(16, .125)
        ticket = improvement.due(self.db)
        self.assertTrue(ticket)
        self.assertIsNone(improvement.due(self.db))
        improvement.assess(self.db, ticket, "a"*40)
        status = improvement.report(self.db)
        self.assertEqual(status["policy"], {"LAB-001/2": 1})
        self.assertIn("Performance", status["runs"][0]["trigger"])
        return status

    def test_small_queue_triggers_independent_replay_under_limits(self):
        self.fast()
        verdict = json.loads(self.db.execute("SELECT evidence FROM improvements").fetchone()[0])
        replay = verdict["replay"]
        self.assertEqual(replay["before"]["elapsed_ms"], 375)
        self.assertEqual(replay["after"]["elapsed_ms"], 250)
        self.assertEqual(replay["before"]["slot_ms"], 1500)
        self.assertEqual(replay["after"]["slot_ms"], 750)
        self.assertIsNone(improvement.due(self.db))

    def test_live_throughput_regression_rolls_back_without_reusing_old_samples(self):
        self.fast()
        self.jobs(8, .5, slots=1, start=time.time()+1)
        ticket = improvement.due(self.db)
        self.assertTrue(ticket)
        evidence = improvement.report(self.db)["performance"]["classes"][0]
        self.assertEqual(evidence["status"], "regression")
        self.assertTrue(evidence["post_activation"])
        self.assertEqual(evidence["before"]["per_minute"], 480)
        self.assertEqual(evidence["after"]["per_minute"], 120)
        improvement.assess(self.db, ticket, "rev")
        self.assertEqual(improvement.policy(self.db), (2, {}))
        self.assertEqual(improvement.report(self.db)["runs"][0]["decision"], "rolled back")

    def test_higher_failure_rate_also_reverts_after_restart(self):
        self.fast()
        self.jobs(8, .125, slots=1, failures=2, start=time.time()+1)
        with closing(ledger.initialize(self.root)) as db:
            ticket = improvement.due(db)
            self.assertTrue(ticket)
            improvement.assess(db, ticket, "rev")
            self.assertEqual(improvement.policy(db), (2, {}))
            self.assertIn("Failed attempts", improvement.report(db)["runs"][0]["reason"])

    def test_overlapping_intervals_exclude_idle_and_prior_failures_are_counted(self):
        self.jobs(16, .25, slots=2, lab="FRA-01")
        with self.db:
            self.db.execute("""INSERT INTO prior_attempts VALUES ('FRA-01','FRA-01-00066',1,75,75.25,2)""")
        self.db.execute("PRAGMA query_only=ON")
        status = improvement.report(self.db)["performance"]
        recent = status["classes"][0]["after"]
        self.assertEqual(recent["failures"], 1)
        self.assertEqual(recent["per_minute"], 240)
        self.assertAlmostEqual(recent["slot_seconds_per_completion"], 4/7, places=5)

    def test_operational_regression_in_dynamic_lab_and_one_slot_is_fixed(self):
        with self.db:
            self.db.execute("INSERT INTO labs(lab,cap) VALUES ('FIELD-TEST',4)")
        self.jobs(8, .25, lab="FIELD-TEST", weight=1, slots=1)
        self.jobs(8, .5, lab="FIELD-TEST", weight=1, slots=1, start=50)
        ticket = improvement.due(self.db)
        self.assertTrue(ticket)
        improvement.assess(self.db, ticket, "rev")
        status = improvement.report(self.db)
        self.assertIn("FIELD-TEST", status["runs"][0]["trigger"])
        self.assertEqual(status["policy"], {})
        self.jobs(10, .25, lab="FRA-01")
        self.assertIsNone(improvement.due(self.db))  # old signal does not commission more studies

    def test_unrelated_study_does_not_activate_sparse_workload_with_failed_attempt(self):
        self.jobs(8, .25, lab="FRA-01", weight=1, slots=1)
        self.jobs(8, .5, lab="FRA-01", weight=1, slots=1, start=50)
        self.jobs(8, .125, start=30)
        self.jobs(1, .125, start=100, failures=1)
        improvement.assess(self.db, improvement.due(self.db), "rev")
        self.assertEqual(improvement.policy(self.db), (0, {}))
        self.assertIn("complete performance baseline", improvement.report(self.db)["runs"][0]["reason"])

    def test_monitor_and_rollback_each_workload_across_unrelated_activations(self):
        self.fast()
        self.jobs(16, .125, lab="FRA-01", start=time.time()+1)
        ticket = improvement.due(self.db)
        improvement.assess(self.db, ticket, "rev")
        self.assertEqual(improvement.policy(self.db), (2, {"LAB-001/2": 1, "FRA-01/2": 1}))
        self.jobs(8, .5, slots=1, start=time.time()+100)
        ticket = improvement.due(self.db)
        improvement.assess(self.db, ticket, "rev")
        self.assertEqual(improvement.policy(self.db), (3, {"FRA-01/2": 1}))
        self.assertEqual([r[0] for r in self.db.execute("SELECT workload FROM reservation_watch")],
                         ["FRA-01/2"])

    def test_gate_rejects_replay_that_delays_a_lab(self):
        self.jobs(16, 1.25)
        ticket = improvement.due(self.db)
        improvement.assess(self.db, ticket, "rev")
        status = improvement.report(self.db)
        self.assertIn("delayed a lab", status["runs"][0]["reason"])
        self.assertEqual(status["policy"], {})

    def test_earlier_data_cannot_hide_recent_failures(self):
        self.jobs(16, .125, failures=0)
        self.jobs(8, .125, failures=3, start=100)
        improvement.assess(self.db, improvement.due(self.db), "rev")
        self.assertEqual(improvement.policy(self.db), (0, {}))
        self.assertIn("failed attempts", improvement.report(self.db)["runs"][0]["reason"])

    def test_no_change_when_existing_lab_cap_already_limits_reservations(self):
        with self.db:
            self.db.execute("UPDATE labs SET cap=1 WHERE lab='LAB-001'")
        self.jobs(16, .125, slots=1)
        improvement.assess(self.db, improvement.due(self.db), "rev")
        self.assertEqual(improvement.policy(self.db), (0, {}))
        self.assertIn("neither time nor slot", improvement.report(self.db)["runs"][0]["reason"])
        self.jobs(8, .125, slots=1, start=time.time()+1)
        self.assertIsNone(improvement.due(self.db))  # let the publication worker run
        with self.db:
            self.db.execute("UPDATE improvements SET time=time-61")
        self.assertTrue(improvement.due(self.db))

    def test_replay_enforces_both_capacity_limits(self):
        jobs = [dict(lab=k, weight=2, elapsed_ms=10) for k in ("A","B","B","A")]
        result = performance.replay(jobs, {"B/2": 1}, 3, {"A": 2, "B": 1})
        self.assertEqual(result["lab_finish_ms"], {"A": 20, "B": 20})
        self.assertEqual(result["slot_ms"], 60)
