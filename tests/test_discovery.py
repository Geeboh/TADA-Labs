from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from itertools import product
import unittest
from unittest.mock import patch
from athena import discovery as d, discovery_frontier as f, ledger, work_queue as q
from athena import dispatch, research_worker, workspace as w


class Discovery(unittest.TestCase):
    def setUp(self):
        self.base=Path(self.enterContext(TemporaryDirectory())).resolve()
        self.db=self.enterContext(closing(ledger.initialize(self.base)))
        ledger.control(self.db,{"mode":"running"})
        ledger.control(self.db,{"slots":48,"seconds":60})
        q.seed(self.db)

    def test_inverse_normalization_integrity(self):
        data=bytes(range(256))
        for op in d.OPS:
            self.assertEqual(data,d.transform(d.transform(data,op),op,True))
        for ops in product(d.OPS,repeat=3):
            normal=d.normalize(ops)
            self.assertEqual(normal,d.normalize(normal))
            def apply(chain):
                value=data
                for op in chain:
                    value=d.transform(value,op)
                return value
            self.assertEqual(apply(ops),apply(normal))
        for family in d.FAMILIES:
            p=d.recipe(family,256,3,"Bs",[32,["delta","planes"]],[128,["zigzag","xor","nibble"]])
            arms=[d.probe(p,a) for a in "ABBA"]
            self.assertIn("gain",d.compare(p,arms))
            for row in arms:
                row["values"]["unrecovered"]=1
                row["work"]["unrecovered"]=1
            self.assertNotIn("gain",d.compare(p,arms))

    def test_linear_directory_and_immutable_compiled_semantics(self):
        import struct
        from itertools import product
        for n in (1,4,128):
            packets=[bytes(i%23+1) for i in range(n)]
            expected=struct.pack(">HH",32*n,32)+b"".join(
                struct.pack(">I",sum(map(len,packets[:i]))) for i in range(n))
            self.assertEqual(d.frame_directory(32*n,32,packets),expected)
        for ops in product(d.OPS,repeat=3):
            spec=[32,list(ops)]
            actual=d.semantic(spec)
            independent=[]
            mapping=bytes(range(256))
            for op in (*ops,None):
                if op in ("nibble","zigzag"):
                    mapping=d.transform(mapping,op)
                else:
                    if mapping!=bytes(range(256)):
                        independent.append("map:"+mapping.hex())
                    mapping=bytes(range(256))
                    if op:
                        independent.append(op)
            self.assertEqual(actual,[32,len(ops),independent])
            actual[2].append("mutated")
            self.assertEqual(d.semantic(spec),[32,len(ops),independent])
    def test_semantic_alias(self):
        a=d.recipe("sparse",256,3,"Bs",[32,["reverse","reverse"]],[64,["nibble","delta"]])
        b=d.recipe("sparse",256,3,"touched",[64,["nibble","delta"]],[32,[]])
        self.assertEqual(f.signature(a),f.signature(b))
        with self.db:
            self.assertTrue(f._add(self.db,a,"test",[]))
            self.assertFalse(f._add(self.db,b,"alias",[]))

    def test_batched_grammar_matches_scalar_order_and_identity(self):
        from contextlib import closing
        from unittest.mock import Mock
        with TemporaryDirectory() as temp, closing(ledger.initialize(Path(temp))) as other:
            recipes=[f.systematic(i)[0] for i in range(64)]
            recipes.extend(recipes[:8])
            with self.db:
                expected=sum(f._add(self.db,p,"Independent grammar exploration",[]) for p in recipes)
            with other:
                # Query count is bounded by batches rather than hypotheses.
                wrapped=Mock(wraps=other)
                actual=f._grammar_batch(wrapped,recipes[:64])+f._grammar_batch(wrapped,recipes[64:])
                self.assertEqual(wrapped.execute.call_count,4)
            self.assertEqual(expected,actual)
            statement="SELECT signature,recipe,job,motive,sources FROM discovery_questions ORDER BY rowid"
            self.assertEqual([tuple(r) for r in self.db.execute(statement)],[tuple(r) for r in other.execute(statement)])

    def test_exhaustion_refill_sustained_and_pause(self):
        with self.db:
            self.db.execute("UPDATE research_jobs SET state='done',finished=1")
        seen=set()
        for wave in range(6):
            f.refill(self.db,48,{})
            jobs=q.claim(self.db,48,{})
            self.assertEqual(len(jobs),48)
            self.assertEqual(q.summary(self.db)["peak"],48)
            for job in jobs:
                self.assertEqual(job["topic"],d.TOPIC)
                key=f.signature(job["params"])
                self.assertNotIn(key,seen)
                seen.add(key)
                arms=[d.probe(job["params"],arm) for arm in "ABBA"]
                decision=d.compare(job["params"],arms)
                self.assertIn("gain",decision)
                row={"parent":job["parent"],"depth":job["depth"],"lab_pin":job["lab_pin"],
                     "claim":job["id"],"params":job["params"],"topic":job["topic"],
                     "revision":job["revision"],"attempt":job["attempts"],
                     "id":f'study-{job["stamp"]}',"arms":arms,"decision":decision}
                values,reason,children=q.outcome(job,row)
                q.finish(self.db,job,values,reason,children,row["id"],evidence=row)
        self.assertEqual(len(seen),288)
        self.assertTrue(self.db.execute("SELECT 1 FROM discovery_questions WHERE motive!='Independent grammar exploration'").fetchone())
        ledger.control(self.db,{"mode":"paused"})
        before=f.status(self.db)
        f.refill(self.db,48,{})
        self.assertEqual(f.status(self.db),before)
        self.assertFalse(q.claim(self.db,48,{}))

    def test_real_guarded_discovery_and_receipt_recovery(self):
        with self.db:
            self.db.execute("UPDATE research_jobs SET state='done'")
        f.refill(self.db,2,{})
        jobs=q.claim(self.db,2,{})
        with w.exclusive(self.base,"qualification-study") as lock,ThreadPoolExecutor(2) as pool:
            rows=list(pool.map(lambda j:research_worker.perform(self.base,j,lock,lambda _:None),jobs))
        for job,row in zip(jobs,rows):
            self.assertEqual(research_worker.recover(self.base,job),row)
        dispatch.Research(self.base,"fixture").recover(self.db)
        self.assertEqual(q.occupied(self.db),0)
        self.assertEqual(self.db.execute("SELECT count(*) FROM research_jobs WHERE topic=? AND state='done'",(d.TOPIC,)).fetchone()[0],2)

    def test_cursor_and_pending_hypotheses_survive_upgrade(self):
        with self.db:
            self.db.execute("UPDATE research_jobs SET state='done'")
        f.refill(self.db,4,{})
        original=f.status(self.db)
        ids={r[0] for r in self.db.execute("SELECT signature FROM discovery_questions")}
        with patch.object(w,"ROOT",self.base/"versions"/("b"*40)):
            q.seed(self.db)
            with self.db:
                self.db.execute("UPDATE research_jobs SET state='done' WHERE revision=? AND topic<>?",(w.ROOT.name,d.TOPIC))
            f.refill(self.db,4,{})
            self.assertGreaterEqual(int(f.status(self.db)["position"]),int(original["position"]))
            self.assertTrue(ids<={r[0] for r in self.db.execute("SELECT signature FROM discovery_questions")})
            self.assertEqual(len(q.claim(self.db,4,{})),4)

    def test_old_descendant_admitted_before_new_roots(self):
        with self.db:
            self.db.execute("UPDATE research_jobs SET state='done'")
            parent=q.unpack(self.db.execute("SELECT * FROM research_jobs WHERE topic='BIT-02'").fetchone())
            identity=q.add(self.db,"BIT-02",{"phase_bits":3,"shifted_words":16},parent)
        f.refill(self.db,48,{})
        self.assertEqual(q.claim(self.db,1,{})[0]["id"],identity)

    def test_converging_evidence_survives_without_redundant_run(self):
        p=d.recipe("terrain",256,3,"Bs",[32,[]],[64,["delta"]])
        with self.db:
            f._add(self.db,p,"first",[])
            f._lead(self.db,p,"contradiction",[{"id":"source-1"}],None)
            f._lead(self.db,p,"contradiction",[{"id":"source-1"}],None)
            f._lead(self.db,p,"transfer",[{"id":"source-2"}],None)
        self.assertEqual(self.db.execute("SELECT count(*) FROM discovery_links").fetchone()[0],2)
        self.assertEqual(self.db.execute("SELECT count(*) FROM discovery_questions").fetchone()[0],1)
        self.assertEqual(self.db.execute("SELECT count(*) FROM discovery_leads").fetchone()[0],0)

    def test_historical_sweep_advances_beyond_recent_window(self):
        with self.db:
            self.db.execute("CREATE TABLE sample_history(seq INTEGER PRIMARY KEY)")
            self.db.executemany("INSERT INTO sample_history VALUES(?)",((i,) for i in range(1,300)))
            found=[]
            for i in range(5):
                found.extend(x["seq"] for x in f._scan(self.db,"test","SELECT seq FROM sample_history WHERE seq>? ORDER BY seq LIMIT 64",()))
        self.assertEqual(found,list(range(1,300)))
