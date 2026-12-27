"""Engineering restarts, exposure attribution and updater ordering on local journals."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

from athena import engineering, engineering_forge as forge, engineering_history as history
from athena import engineering_lab as lab, engineering_release as release, ledger, maintenance, workspace


BASE, HEAD, ACTIVE, NEXT = (c*40 for c in "abcd")


class EngineeringLifecycle(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.db = self.enterContext(closing(ledger.initialize(self.base)))
        ledger.control(self.db,{"mode":"running"})
        maintenance.write(self.base,"dashboard.session","fixture")
        self.jobs = self.enterContext(closing(engineering.journal(self.base)))
        self.enterContext(patch.object(workspace,"ROOT",self.base/"versions"/ACTIVE))
        self.clean = self.enterContext(patch.object(lab,"clean"))
        self.publish = self.enterContext(patch.object(release,"advance",return_value=dict(
            stage="merged",detail="Offline release",pr=12,merged=NEXT)))
        self.now = time.time()

    def department(self):
        return engineering.Department(self.base,self.jobs,"fixture")

    def symptoms(self, *ages):
        with self.db:
            self.db.executemany("""INSERT INTO lessons VALUES(?,?,'','Database contention',
                'synthetic operation','open',NULL)""",
                [(self.now-age,name) for age,name in ages])

    def persist(self,record):
        with self.jobs:
            self.jobs.execute("INSERT OR REPLACE INTO jobs VALUES(?,?,?,?)",
                (record["id"],record["updated"],record["stage"],json.dumps(record)))

    def test_interrupted_review_restarts_without_discrediting_the_strategy(self):
        self.symptoms(*[(age,"Extraction") for age in (650,510,370,230,90)])
        reviews = []

        def omp(base,prompt,review=False):
            if not review:
                return dict(strategies=["linear","staged"])
            reviews.append(prompt)
            if len(reviews)==1:
                raise SystemExit("simulated interruption during fresh review")
            return dict(head=HEAD,verdict="approve",risks=[],
                        rationale="Fixture approval of the independently tested revision.")

        def build(base,record,source):
            tree = lab.location(base,record)
            (tree/lab.POLICY).parent.mkdir(parents=True)
            (tree/lab.POLICY).write_text(source)
            return tree,HEAD,lab.branch_for(record)

        # Simulate the baseline release, model, Git worktrees and installer export.
        # Proposal, verification, review checks and restart decisions run unchanged.
        with (patch.object(forge,"installed",return_value=forge.render()),
              patch.object(lab,"ask",side_effect=omp),
              patch.object(lab,"build",side_effect=build),
              patch.object(lab,"suite") as suite,
              patch.object(lab,"blob",side_effect=lambda tree,head,path: (tree/path).read_bytes()),
              patch.object(workspace,"git",side_effect=lambda tree,op,*args:
                           (tree/lab.POLICY).read_text() if op=="diff" else forge.installed())):
            with self.assertRaises(SystemExit):
                self.department().tick()
            interrupted, = engineering.records(self.jobs)
            self.assertEqual(interrupted["stage"],"reviewing")
            self.department().tick()
            deferred, = engineering.records(self.jobs)
            self.assertEqual(deferred["stage"],"deferred")
            self.assertTrue(deferred["retryable"])
            self.assertFalse(deferred["strategy_failed"])
            self.clean.assert_called_once()
            self.publish.assert_not_called()
            deferred["updated"] -= 901
            self.persist(deferred)
            retry = self.department()
            self.assertNotIn(interrupted["strategy"],retry.analytics["agenda"][0]["avoided"])
            retry.tick()
            fixed, prior = engineering.records(self.jobs)
            self.assertEqual(prior["id"],interrupted["id"])
            self.assertNotEqual(fixed["id"],prior["id"])
            self.assertEqual(fixed["stage"],"merged")
            self.assertEqual(fixed["strategy"],prior["strategy"])
            self.assertEqual(fixed["approved"],HEAD)
            self.assertEqual(len(reviews),2)
            self.assertEqual(suite.call_count,2)
            self.publish.assert_called_once()
            self.assertEqual(maintenance.read(self.base,"engineering.update"),NEXT)

    def performance(self):
        start = self.now-1000
        with closing(sqlite3.connect(self.base/"instrument.db")) as db, db:
            db.execute("CREATE TABLE measurements(time REAL,sample TEXT,departments TEXT)")
            db.executemany("INSERT INTO measurements VALUES(?,?,'[]')",[
                (start+i*10,json.dumps(dict(elapsed=10,transactions=10,retries=int(i%10==0),
                                            requests=5,contention=0,p95=24))) for i in range(1,91)])
        job = dict(id="1"*16,kind="Performance",lab="SQLite",key=history.identity("SQLite","Performance"),
                   base=BASE,head=HEAD,approved=HEAD,merged=ACTIVE,path=lab.POLICY,
                   created=start-60,updated=start,started=start,stage="observing",pr=11,events=[],
                   strategy="linear",attempt=1,before=dict(transactions=500,retries=60))
        self.persist(job)
        return job

    def test_cross_department_contention_overrides_faster_retry_rate(self):
        self.performance()
        self.symptoms((210,"Extraction"),(90,"Documentation"))
        self.department().tick()
        job, = engineering.records(self.jobs)
        self.assertEqual(job["observation"]["faults"],2)
        self.assertEqual(job["observation"]["retries"],9)
        self.assertEqual(job["stage"],"rollback requested")
        self.assertEqual(engineering.rollback_request(self.base,ACTIVE)["base"],BASE)
        self.assertEqual(maintenance.read(self.base,"engineering.update"),ACTIVE)

    def test_rollback_request_precedes_newer_stale_pull_request(self):
        job = self.performance()
        self.persist(dict(job,stage="rollback requested"))
        stale = dict(job,id="2"*16,created=self.now-10,updated=self.now-5,stage="published",pr=12)
        del stale["merged"]
        self.persist(stale)
        self.department().tick()
        self.assertEqual(maintenance.read(self.base,"engineering.update"),ACTIVE)
        self.assertEqual(engineering.records(self.jobs)[0],stale)
        self.publish.assert_not_called()

    def test_clean_sustained_exposure_verifies_performance(self):
        self.performance()
        self.symptoms((1250,"Extraction"),(1150,"Documentation"))
        self.department().tick()
        job, = engineering.records(self.jobs)
        self.assertEqual(job["stage"],"verified")
        self.assertEqual(job["observation"]["faults"],0)
        self.assertEqual(job["observation"]["transactions"],900)
        self.assertEqual(job["observation"]["coverage"],900)
        self.assertFalse(engineering.rollback_request(self.base,ACTIVE))
        self.assertFalse(maintenance.read(self.base,"engineering.update"))
