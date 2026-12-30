"""Bounded recovery oracles, invalid/ambiguous witnesses and real queue receipt."""
import copy
import json
import tempfile
import unittest
import zlib
from contextlib import closing
from pathlib import Path

from athena import (investigations, ledger, next_phase as n, phase_knowledge,
                    phase_reconstruction as p, research_worker, work_queue as q, workspace)


class Reconstruction(unittest.TestCase):
    def test_all_root_abba_and_negative_controls(self):
        for topic in p.TOPICS:
            with self.subTest(topic=topic):
                arms=[n.probe(topic,a) for a in "ABBA"]
                decision=n.compare(topic,arms)
                self.assertIn("gain",decision)
                self.assertTrue(all(a["checks"] for a in arms))
                self.assertTrue(all(len(json.dumps(a))<65536 for a in arms))
                metric=p.TOPICS[topic][2]
                vals=[a["cost"].get(metric,a["work"].get(metric)) for a in arms]
                self.assertEqual(vals,vals[::-1])
                self.assertEqual(decision["supported"],topic not in ("PCGR-09","PCGR-11"))
                if topic=="PCGR-02":
                    self.assertIn("Bs",decision["tradeoffs"])
                    self.assertIn("touched",decision["tradeoffs"])
                if topic=="PCGR-05":
                    counts=arms[1]["details"]["stage_counts"]
                    self.assertTrue(all(all(a>=b for a,b in zip(counts[i:i+5],counts[i+1:i+6]))
                                        and counts[i+5]==1 for i in range(0,len(counts),6)))
                for key in ("topic","contract","details","work","output","params"):
                    changed=copy.deepcopy(arms)
                    changed[1][key]="altered"
                    self.assertNotIn("gain",n.compare(topic,changed))
                self.assertNotIn("gain",n.compare("exact-reuse",arms))
                self.assertNotIn("gain",n.compare(topic,arms[:-1]))

    def test_exact_crc_oracle_and_invalid_witness(self):
        for i in range(256):
            data=bytes((72,i,180))
            for pos in (tuple(range(8,16)),tuple(range(24))):
                base=bytearray(data)
                for k in pos: base[k//8]&=~(1<<(k%8))
                status,rank,recovered=p.crc_solutions(bytes(base),pos,zlib.crc32(data))
                self.assertEqual((status,rank,recovered),("unique",len(pos),data))
        self.assertEqual(p.crc_solutions(bytes(4),tuple(range(32)),zlib.crc32(b"abcd")),
                         ("unique",32,b"abcd"))
        self.assertEqual(p.crc_solutions(b"\0",(),zlib.crc32(b"\x01"))[0],"contradictory")
        for positions in [(0,0),(-1,),(8,),tuple(range(33))]:
            with self.assertRaises(ValueError):
                p.crc_solutions(b"\0",positions,0)

    def test_candidate_census_not_first_match(self):
        for budget,expected in [(0,"incomplete"),(1,"incomplete"),(16,"ambiguous")]:
            self.assertEqual(p.bounded_search(range(16),lambda x:x%4==0,budget)[0],expected)
        self.assertEqual(p.bounded_search(range(16),lambda x:x==7,16),("unique",[7],16))
        self.assertEqual(p.bounded_search(range(16),lambda x:False,16),("contradictory",[],16))
        self.assertEqual(len(p.classes(p.PAIRS,1)[(15,)]),16)
        # A fixed sum does not identify ordering. Joint distinguishing
        # observations return exactly the complete candidate set.
        self.assertEqual(p.classes(p.PAIRS,17)[(10,17)],[(3,7)])
        value=(2,5,9,12)
        self.assertEqual(p.props(value),(28,1080,2,12,254))

    def test_every_pair_property_frame_roundtrips(self):
        for a in p.PAIRS:
            for mask in p.SUBSETS:
                self.assertEqual(p.read_wire(p.wire(a,mask)),(mask,p.signature(a,mask)))
        for bad in (b"",b"\0",b"\x40",b"\x01",b"\x01\x01\x01"):
            with self.assertRaises(ValueError):
                p.read_wire(bad)

    def test_register_and_exact_guarded_receipt_followup(self):
        with tempfile.TemporaryDirectory() as tmp,closing(ledger.initialize(Path(tmp))) as db:
            base=Path(tmp)
            ledger.control(db,{"mode":"running"})
            ledger.control(db,{"slots":48,"seconds":60})
            q.seed(db);q.seed(db)
            self.assertEqual(db.execute("SELECT count(*) FROM research_jobs").fetchone()[0],len(n.TOPICS))
            self.assertEqual({r[0] for r in db.execute("SELECT topic FROM research_jobs WHERE programme IN ('PCGR','AMPS')")},set(p.TOPICS))
            # Keep the test isolated to an actual new root and its children.
            with db:
                db.execute("DELETE FROM research_jobs WHERE topic!='AMPS-06'")
            job,=q.claim(db,1,{})
            with workspace.exclusive(base,"qualification-study") as lock:
                row=research_worker.perform(base,job,lock,lambda step:None)
            self.assertEqual(research_worker.recover(base,job),row)
            values,reason,children=q.outcome(job,row)
            self.assertEqual(len(children),3)
            q.finish(db,job,values,reason,children,row["id"])
            child,=q.claim(db,1,{})
            self.assertEqual(child["parent"],job["id"])
            with workspace.exclusive(base,"qualification-study") as lock:
                nextrow=research_worker.perform(base,child,lock,lambda step:None)
            vals,why,more=q.outcome(child,nextrow)
            q.finish(db,child,vals,why,more,nextrow["id"])
            self.assertTrue(more)
            with self.assertRaises(ValueError):
                q.finish(db,child,vals,why,more,nextrow["id"])
            # Manifested registry directions appear in institutional inventory.
            path="docs/ATHENA-NEXT-PHASE.md"
            key=("main",path)
            raw=(workspace.ROOT/path).read_bytes()
            register=phase_knowledge.inventory(None,captured=({key:dict(path=path)},{key:raw}))
            self.assertTrue(set(p.TOPICS)<={r["id"] for r in register["directions"]})

    def test_parameter_scope_and_evidence_gate(self):
        params=dict(alphabet=4,**{"class":"equal"})
        arms=[investigations.probe("AMPS-03",params,a) for a in "ABBA"]
        decision=investigations.compare("AMPS-03",params,arms)
        self.assertIn("gain",decision)
        self.assertNotIn("gain",n.compare("AMPS-03",arms))
        other=dict(params,alphabet=8)
        self.assertNotIn("gain",investigations.compare("AMPS-03",other,arms))
        self.assertFalse(investigations.children("AMPS-03",params,dict(decision,gain=-9),arms))
        for bad in (dict(alphabet=True,**{"class":"all"}),{"alphabet":16,"class":"all"},{"alphabet":4,"class":"wrong"}):
            with self.assertRaises(ValueError):
                investigations.probe("AMPS-03",bad,"A")

if __name__=="__main__":
    unittest.main()
