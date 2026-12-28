"""Research counts and lineage use the retained graph, independent of trial order."""
from contextlib import closing
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from athena import institution, ledger, research


class InstitutionTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory()))
        self.db = self.enterContext(closing(ledger.initialize(self.base)))

    def trial(self, lab, n, *, end=100, seconds=2, parent=None, question="Q",
              outcome="Negative", state="done", review="pending", fingerprint=None,
              slots=1, hypothesis="H"):
        identity = f"{lab}-{n:05d}"
        result = dict(lab=lab, case=n, question=question, outcome=outcome,
                      input_sha256=fingerprint, finding="PRIVATE", decision="admitted" if lab == "METHODS" else None)
        begin = end-seconds if end is not None and seconds is not None else None
        with self.db:
            self.db.execute("""INSERT INTO trials (id,lab,number,parent,hypothesis,result,digest,
                state,started,finished,allocated,review,review_note,reason,error)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,'PRIVATE','PRIVATE','PRIVATE')""",
                (identity, lab, n, parent, hypothesis, research.dump(result) if state == "done" else None,
                 research.digest(result) if state == "done" else None, state, begin, end, slots, review))
        return identity

    def test_empty_read_only_snapshot_skips_idle_labs_and_obeys_transaction(self):
        self.db.execute("PRAGMA query_only=ON")
        self.db.execute("BEGIN")
        report = institution.report(self.db)
        self.assertTrue(self.db.in_transaction)
        self.assertEqual(report["totals"]["done"], 0)
        self.assertEqual(report["totals"]["queued"], 6)
        self.assertIsNone(report["totals"]["p95"])
        for key in ("series", "directions", "links", "topics", "terminal", "lineage"):
            self.assertEqual(report[key], [])
        self.assertTrue(all(not row["series"] for row in report["labs"]))

    def test_directional_graph_distinguishes_completion_salvage_rejection_and_leaves(self):
        a = self.trial("LAB-001", 24, end=61)
        b = self.trial("FRA-01", 24, parent=a, outcome="Positive")
        c = self.trial("FRA-01", 25, parent=a, outcome="Inconclusive", review="rejected")
        self.trial("FRA-01", 26, parent=a, state="queued", end=None)
        self.trial("FRA-01", 27, parent=a, state="failed", end=111)
        self.trial("LAB-001", 28, parent=b, outcome="Mixed", end=105)
        self.trial("LAB-001", 29, parent=c, state="running", end=None)
        with self.db:
            self.db.execute("INSERT INTO cross_checks VALUES('LAB-001','FRA-01','Q','Negative',?,?)", (a,b))
            for trial, family in [(b, "retained"), (c, "withdrawn")]:
                self.db.execute("INSERT INTO highlights SELECT id,?,lab,number,40,review FROM trials WHERE id=?", (family, trial))
                self.db.execute("INSERT INTO rule_evidence SELECT id,?,'f','w',40,digest FROM trials WHERE id=?", (family, trial))
            self.db.execute("UPDATE labs SET paused=1,blocked='PRIVATE' WHERE lab='FRA-01'")
        report = institution.report(self.db)
        self.assertNotIn("PRIVATE", json.dumps(report, allow_nan=False))
        self.assertEqual(len(report["links"]), 2)
        link = report["links"][0]
        self.assertEqual((link["source"], link["target"]), ("LAB-001", "FRA-01"))
        self.assertEqual([link[k] for k in ("sent", "done", "positive", "matched", "checks", "findings", "failed")],
                         [4, 2, 1, 1, 1, 1, 1])
        self.assertIn(dict(source=a, target=b), link["examples"])
        totals = report["totals"]
        self.assertEqual((totals["positive"], totals["negative"], totals["inconclusive"], totals["mixed"]), (1, 1, 1, 1))
        self.assertEqual((totals["transfers"], totals["salvaged"], totals["leaves"]), (3, 1, 1))
        self.assertEqual((totals["ideas"], totals["findings"], totals["rules"]), (1, 1, 1))
        self.assertIsNone(totals["dead_ends"])
        self.assertEqual(report["lineage"][0]["parent"], b)
        self.assertEqual(len(report["terminal"]), 1)
        fra = next(r for r in report["directions"] if r["lab"] == "FRA-01")
        self.assertTrue(fra["blocked"] and fra["paused"] and fra["enabled"])
        self.assertEqual((fra["done"], fra["queued"], fra["failed"]), (2, 3, 1))
        self.assertEqual(fra["latest"], 100)
        self.assertEqual(fra["terminal"], c)
        with self.db:
            self.db.execute("UPDATE trials SET review='rejected' WHERE id=?", (b,))
        next_report = institution.report(self.db)
        self.assertEqual(next_report["totals"]["findings"], 0)
        self.assertEqual(next_report["totals"]["salvaged"], 0)
        self.assertEqual(next_report["totals"]["rules"], 0)

    def test_dated_firsts_use_finish_order_undated_totals_remain_explicit(self):
        self.trial("LAB-003", 23, end=181, seconds=4, slots=2, fingerprint="0"*64, review="accepted")
        self.trial("LAB-003", 25, end=None, outcome="Unusual", question="Undated")
        self.trial("LAB-001", 24, end=61, seconds=6, slots=3, fingerprint="0"*64)
        self.trial("LAB-003", 29, end=190, seconds=1, state="failed")
        self.trial("LAB-003", 30, end=195, seconds=None, outcome="Mixed", hypothesis="H2")
        report = institution.report(self.db)
        series, totals = report["series"], report["totals"]
        self.assertEqual([r["time"] for r in series], [60, 120, 180])
        self.assertEqual([r["topics"] for r in series], [1, 0, 0])
        self.assertEqual([r["labs"] for r in series], [1, 0, 1])
        self.assertEqual([r["hypotheses"] for r in series], [1, 0, 1])
        self.assertEqual([r["done"] for r in series], [1, 0, 2])
        self.assertEqual((totals["other"], totals["topics"], totals["undated"]), (1, 2, 1))
        self.assertEqual((totals["slot_seconds"], totals["timed"], totals["untimed"]), (27, 3, 2))
        self.assertEqual((totals["p50"], totals["p95"]), (4, 6))
        bins = {item["upper"]: item["count"] for item in totals["latency"]}
        self.assertEqual((bins[1], bins[5], bins[10], sum(bins.values())), (1, 1, 1, 3))
        self.assertEqual([totals[k] for k in ("unique_conditions", "repeated_conditions", "unknown_conditions")], [1, 1, 2])
        self.assertEqual(next(r for r in report["labs"] if r["lab"] == "LAB-003")["series"][2]["topics"], 1)

    def test_methods_coverage_counts_gaps_and_distinguishes_skipped(self):
        self.trial("METHODS", 100001, outcome="Positive")
        ids = [self.trial("LAB-001", n) for n in (24, 25, 26)]
        with self.db:
            self.db.execute("UPDATE trials SET review='rejected' WHERE id=?", (ids[0],))
            self.db.execute("INSERT INTO method_rounds VALUES(100001,'METHODS-100001','runtime',0,'[]')")
            self.db.execute("INSERT INTO extraction_rounds(generation,tested,decision) VALUES(1,4,'admitted')")
            self.db.execute("INSERT INTO extraction_methods(id,generation,pos,recipe) VALUES('method',1,4,'{}')")
            self.db.executemany("INSERT INTO extraction_evidence VALUES('method',?,?)", [(3,1), (4,0)])
        methods = institution.report(self.db)["methods"]
        self.assertEqual((methods["rounds"], methods["admitted"], methods["detectors"]), (1,1,1))
        self.assertEqual((methods["scanned"], methods["skipped"], methods["remaining"]), (3,1,1))
        self.assertEqual((methods["matches"], methods["counterexamples"], methods["tested"]), (1,1,4))

    def test_repeated_highlights_count_as_one_family_and_one_salvaged_parent(self):
        source = self.trial("FRA-01", 75)
        for n in (76,77,78):
            trial = self.trial("LAB-003", n, parent=source, end=n+30)
            with self.db:
                self.db.execute("INSERT INTO highlights SELECT id,'family',lab,number,40,review FROM trials WHERE id=?", (trial,))
        r = institution.report(self.db)
        self.assertEqual(r["totals"]["salvaged"], 1)
        self.assertEqual(r["totals"]["findings"], 1)
        self.assertEqual(r["links"][0]["findings"], 3)
        self.assertEqual(r["topics"][0]["findings"], 1)
        self.assertEqual(sum(row["findings"] for row in r["series"]), 1)
        self.assertEqual(r["links"][0]["matched"], 0)

    def test_limits_and_malformed_historical_result(self):
        for n in range(2, 150):
            self.trial("LAB-001", n, end=3600*n, question=f"Q{n}")
        with self.db:
            self.db.execute("UPDATE trials SET result='malformed' WHERE number=2")
        r = institution.report(self.db)
        self.assertEqual((r["totals"]["done"], r["totals"]["other"]), (148, 1))
        self.assertLessEqual(len(r["series"]), 96)
        self.assertEqual((len(r["topics"]), len(r["terminal"]), len(r["lineage"])), (64,24,48))
        self.assertEqual(sum(b["done"] for b in r["series"]), 148)
        self.assertNotIn("Q99",[t["question"] for t in r["topics"]])
        tracked=institution.report(self.db,tracked_questions={"Q99","missing"})
        self.assertEqual(tracked["decision_questions"],["Q99","missing"])
        self.assertEqual([t["question"] for t in tracked["decision_topics"]],["Q99"])
