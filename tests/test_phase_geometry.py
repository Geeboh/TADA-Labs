import copy
import json
import struct
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from athena import phase_geometry as g, next_phase as n, workspace, ledger, work_queue as q
from athena import discovery_frontier as frontier, research_worker

class Geometry(unittest.TestCase):
    def test_all_arms_and_adverse_results(self):
        # Do not enforce implementation-dependent zlib byte values here.
        # All matched decisions must be measurable including ties and losses.
        for topic in g.TOPICS:
            with self.subTest(topic=topic):
                arms=[n.probe(topic,a) for a in "ABBA"]
                decision=n.compare(topic,arms)
                self.assertIn("gain",decision)
                self.assertTrue(all(a["checks"] for a in arms))
                self.assertTrue(all(len(json.dumps(a))<65536 for a in arms))
                for key in ("output","details","topic","contract"):
                    altered=copy.deepcopy(arms)
                    altered[1][key]="changed"
                    self.assertNotIn("gain",n.compare(topic,altered))
                self.assertNotIn("gain",n.compare("exact-reuse",arms))
                if topic=="AMG-noise":
                    self.assertEqual(decision["gain"],0)
                if topic=="AMG-invariance":
                    self.assertLess(decision["gain"],0)
                    self.assertFalse(decision["dominates_known"])
                    self.assertEqual(arms[0]["details"]["row"]["changed"],1)
                    self.assertEqual(arms[1]["details"]["column"]["changed"],1)
                if topic=="AMG-resilience":
                    self.assertEqual(arms[0]["cost"]["Bs"],arms[1]["cost"]["Bs"])
                    self.assertEqual(arms[1]["work"]["unrecovered"],0)
                    self.assertGreater(arms[0]["work"]["unrecovered"],0)
                if topic=="AMG-access":
                    for arm in arms:
                        self.assertTrue(all(r["bytes"]<=r["budget"] for r in arm["details"].values()))

    def test_rank_inverse_exhaustive_small(self):
        for bits in range(2,12):
            size=1<<bits
            ranks=[g.rank(x,size) for x in range(size)]
            self.assertEqual(sorted(ranks),list(range(size)))
            self.assertEqual([g.unrank(r,size) for r in ranks],list(range(size)))
        for n,k in ((8,4),(16,8),(32,16),(64,32)):
            self.assertLessEqual(g.ambiguity(n,k,True),1<<(n-k))

    def test_wire_exact_and_fail_closed(self):
        data=g.fixtures()["shuffled_rows"]
        order,arranged=g.order_rows(data,19)
        import zlib
        body=order+zlib.compress(arranged,9)
        folded=g.HEADER.pack(len(data),19,4,len(body))+body
        self.assertEqual(g.decode_frame(folded),data)
        bad=bytearray(folded)
        bad[g.HEADER.size+1]=bad[g.HEADER.size]
        with self.assertRaises(ValueError):
            g.decode_frame(bad)
        for width in (1,17,19,32):
            p=g.packet(data,width,(67,129,275),True)
            self.assertEqual(g.restore(p),data)
            self.assertEqual(g.query_work(p,True)[1],[[len(data[a:b]),sum(data[a:b])] for a,b in g.QUERIES])
            with self.assertRaises((ValueError,struct.error)):
                g.restore(p[:-1])
            with self.assertRaises(ValueError):
                g.restore(p+b"x")

    def test_seed_and_correlated_receipts(self):
        with TemporaryDirectory() as tmp, closing(ledger.initialize(Path(tmp))) as db:
            ledger.control(db,{"mode":"running"})
            q.seed(db)
            topics=[r[0] for r in db.execute("SELECT topic FROM research_jobs ORDER BY rowid")]
            self.assertEqual(set(topics),set(n.TOPICS))
            self.assertEqual(topics[:len(n.phase_database.TOPICS)+len(g.TOPICS)],
                             list(n.phase_database.TOPICS)+list(g.TOPICS))
            self.assertTrue(set(g.PRIORITY)<=set(topics))
            q.seed(db)
            self.assertEqual(db.execute("SELECT count(*) FROM research_jobs").fetchone()[0],len(topics))
            with db:
                # Explicit test-only recorded receipts. A partial group must
                # produce no compound lead; all three sources are required.
                for t in ("URO-61","AMG-seams"):
                    db.execute("UPDATE research_jobs SET state='done',a=10,b=10,report=? WHERE topic=?",("test-"+t,t))
                frontier.cross_geometry(db)
                self.assertEqual(db.execute("SELECT count(*) FROM discovery_leads").fetchone()[0],0)
                db.execute("UPDATE research_jobs SET state='done',a=10,b=11,report=? WHERE topic='AMG-invariance'",("test-AMG-invariance",))
                frontier.cross_geometry(db)
                frontier.cross_geometry(db)
                rows=db.execute("SELECT motive,sources FROM discovery_leads").fetchall()
                self.assertEqual(len(rows),1)
                self.assertIn("adverse",rows[0]["motive"])
                self.assertEqual({r["topic"] for r in json.loads(rows[0]["sources"])},{"URO-61","AMG-seams","AMG-invariance"})

    def test_guarded_receipt_recovery(self):
        with TemporaryDirectory() as tmp, closing(ledger.initialize(Path(tmp))) as db:
            base=Path(tmp)
            ledger.control(db,{"mode":"running"})
            ledger.control(db,{"slots":16,"seconds":60})
            q.seed(db)
            job=next(j for j in q.claim(db,16,{}) if j["topic"]=="AMG-certainty")
            with workspace.exclusive(base,"qualification-study") as lock:
                row=research_worker.perform(base,job,lock,lambda step:None)
            self.assertEqual(research_worker.recover(base,job),row)
            self.assertEqual(q.outcome(job,row)[0],[256,16])
