"""Independent expected outputs, negative controls, real queue claims and receipts."""
import copy
import itertools
import json
import shutil
import subprocess
import tempfile
import time
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from athena import ledger, next_phase as n, phase_knowledge as knowledge, phase_polymorph as p
from athena import research_worker, workspace, work_queue


class Polymorph(unittest.TestCase):
    def test_matched_studies_and_falsifiers(self):
        self.assertEqual(set(p.TOPICS),set(p.DIRECTIONS))
        self.assertEqual(set("".join(p.DIRECTIONS.values())),set("ABCDEFGHIJKLMNOP"))
        for topic in p.TOPICS:
            with self.subTest(topic=topic):
                arms=[n.probe(topic,a) for a in "ABBA"]
                d=n.compare(topic,arms)
                self.assertIn("gain",d)
                self.assertTrue(all(a["checks"] for a in arms))
                self.assertEqual(set(d["case_values"]),{"construction-0","construction-1","held-out-2","held-out-3"})
                self.assertIn("E",d["unknown"])
                self.assertIn("Bio",d["unknown"])
                self.assertIn("Bt",d["unknown"])
                self.assertTrue(all(len(json.dumps(a))<65536 for a in arms))
                self.assertFalse(d["dominates_known"])
                if topic in ("POLYMORPH-no-overlap","POLYMORPH-degradation"):
                    self.assertLess(d["gain"],0)
                    self.assertFalse(d["supported"])
                else:
                    self.assertTrue(d["supported"])
                for field in ("profile","topic","output","contract","details"):
                    altered=copy.deepcopy(arms)
                    altered[1][field]="tampered"
                    self.assertNotIn("gain",n.compare(topic,altered))
                self.assertNotIn("gain",n.compare("exact-reuse",arms))
                self.assertNotIn("gain",n.compare(topic,arms[:-1]))
                altered=copy.deepcopy(arms)
                altered[0]["cost"]["Tcpu"]=float("nan")
                self.assertNotIn("gain",n.compare(topic,altered))

    def test_independent_oracle_all_wire_views_and_faults(self):
        for views in itertools.chain(p.fixtures().values(),p.fixtures(True).values()):
            for mode in ("whole","compressed-copies","indexed","cas","capsule"):
                artifact=p.encode(views,mode)
                r=p.Reader(artifact,cache=True)
                for name,chunks in views.items():
                    # Independent direct fixture oracle, not a second Reader.
                    self.assertEqual(r.view(name),b"".join(chunks))
                m,b,pin=artifact
                with self.assertRaises(ValueError):
                    p.Reader((m,b+b"x",pin))
                with self.assertRaises(ValueError):
                    p.Reader((m,b,"0"*64))
                with self.assertRaises(ValueError):
                    p.Reader((m,b"",pin)).view("v0")
                for mutation in (dict(version=True),dict(kind="executable"),dict(invalid=0)):
                    doc=json.loads(m);doc.update(mutation)
                    altered=p.packed(doc)
                    with self.assertRaises(ValueError):
                        p.Reader((altered,b,p.sha(altered)))
                with self.assertRaises(ValueError):
                    r.view("undeclared")
                # Trusted manifest but malicious declared extent/codec.
                doc=json.loads(m);doc["entries"][0]["raw"]=p.LIMIT+1
                altered=p.packed(doc)
                with self.assertRaises(ValueError):
                    p.Reader((altered,b,p.sha(altered)))
        # Sharing is not resilience: same corrupted span may invalidate more views.
        a,b=[n.probe("POLYMORPH-degradation",arm) for arm in "AB"]
        self.assertGreater(b["work"]["unrecovered"],a["work"]["unrecovered"])
        self.assertLess(b["cost"]["R"],a["cost"]["R"])

    def test_text_reader_rejects_unknown_schema_and_duplicate_keys(self):
        views=next(iter(p.fixtures().values()))
        for arm in "AB":
            blob,pin=p.portable_packet(views,arm)
            self.assertEqual(p.portable_decode(blob,pin),p.oracle(views))
            doc=json.loads(blob); doc["version"]=2
            changed=p.packed(doc)
            with self.assertRaises(ValueError):
                p.portable_decode(changed,p.sha(changed))
            changed=b'{"version":1,'+blob[1:]
            with self.assertRaises(ValueError):
                p.portable_decode(changed,p.sha(changed))
            with self.assertRaises(ValueError):
                p.portable_decode(blob,"0"*64)
        doc=json.loads(p.portable_packet(views,"B")[0])
        doc["views"]["v0"]=[-1]
        blob=p.packed(doc)
        with self.assertRaises(ValueError):
            p.portable_decode(blob,p.sha(blob))

    @unittest.skipUnless(shutil.which("node"),"Optional independent Node reference runtime unavailable")
    def test_independent_javascript_reference(self):
        rows=[]
        for views in p.fixtures().values():
            for arm in "AB":
                blob,pin=p.portable_packet(views,arm)
                rows.append([blob.decode(),pin,{k:v.hex() for k,v in p.oracle(views).items()}])
        script="""
import {readPassiveText} from './athena/polymorph_reference.mjs';
import {webcrypto} from 'node:crypto';
import {readFileSync} from 'node:fs';
for (const [text,pin,views] of JSON.parse(readFileSync(0,'utf8'))) {
  for (const [k, expected] of Object.entries(views)) {
    const value=await readPassiveText(text,pin,k,webcrypto.subtle);
    if(Buffer.from(value).toString('hex')!==expected) throw Error('oracle mismatch');
  }
  for (const [t,h,k] of [[text,'0'.repeat(64),'v0'],[text,pin,'absent']]) {
    let rejected=false;
    try {await readPassiveText(t,h,k,webcrypto.subtle)} catch {rejected=true}
    if(!rejected) throw Error('bad request accepted');
  }
}
"""
        completed=subprocess.run(["node","--input-type=module","-e",script],cwd=workspace.ROOT,
                                 input=json.dumps(rows),capture_output=True,text=True,timeout=20)
        self.assertEqual(completed.returncode,0,completed.stderr)

    def test_registry_and_real_queue_routing(self):
        path=workspace.ROOT/"docs/IDEA-059-POLYMORPH.md"
        key=("main","docs/IDEA-059-POLYMORPH.md")
        self.assertIn(key[1],knowledge._SOURCES["main"])
        # The immutable installer stages code/tests and the discovery library,
        # not the prose research registers (which are read via Git on-host).
        if path.is_file() or (workspace.ROOT/".git").exists():
            doc=path.read_bytes()
            inventory=knowledge.inventory(Path("/unused"),captured=({key:dict(ref="main",revision="a"*40,path=key[1])},{key:doc}))
            self.assertEqual({d["id"] for d in inventory["directions"]},{"IDEA-059"+x for x in "ABCDEFGHIJKLMNOP"})
        with tempfile.TemporaryDirectory() as temp, closing(ledger.initialize(Path(temp))) as db:
            ledger.control(db,{"mode":"running"})
            ledger.control(db,{"slots":16,"seconds":60})
            work_queue.seed(db)
            work_queue.seed(db)
            rows={r["topic"]:r for r in db.execute("SELECT * FROM research_jobs")}
            self.assertEqual(set(rows),set(n.TOPICS))
            for topic in p.TOPICS:
                self.assertEqual(rows[topic]["owner"],p.OWNERS.get(topic))
                self.assertIn("STD-KTR-01",rows[topic]["question"])
                self.assertTrue(all(i in rows[topic]["question"] for i in p.original_ids(topic)))
            # Let previous jobs remain queued; use a temporary second fixture
            # with only POLYMORPH jobs eligible, not a real scheduler reset.
            with db:
                db.execute("UPDATE research_jobs SET state='done' WHERE programme<>'POLYMORPH'")
            jobs=work_queue.claim(db,16,{})
            self.assertTrue(jobs)
            self.assertFalse(set(p.OWNERS)&{j["topic"] for j in jobs})
            job=next(j for j in jobs if j["topic"]=="POLYMORPH-no-overlap")
            with workspace.exclusive(Path(temp),"qualification-study") as lock:
                row=research_worker.perform(Path(temp),job,lock,lambda step:None)
            self.assertEqual(research_worker.recover(Path(temp),job),row)
            self.assertFalse(row["decision"]["supported"])
            self.assertLess(row["decision"]["gain"],0)
            self.assertGreater(work_queue.outcome(job,row)[0][1],work_queue.outcome(job,row)[0][0])
            self.assertEqual(work_queue.summary(db)["topics"][-1]["programme"],"POLYMORPH")

    def test_retrospective_negative_followup(self):
        from athena import discovery_frontier as frontier
        with tempfile.TemporaryDirectory() as temp, closing(ledger.initialize(Path(temp))) as db:
            work_queue.seed(db)
            for d in [db.execute("SELECT * FROM research_jobs WHERE topic='POLYMORPH-no-overlap'").fetchone()]:
                job=work_queue.unpack(d)
                with db:
                    frontier.learn_original(db,job,[10,20],"synthetic-retained-negative")
                    first=db.execute("SELECT motive,sources FROM discovery_leads ORDER BY rowid").fetchall()
                    frontier.learn_original(db,job,[10,20],"synthetic-retained-negative")
                    second=db.execute("SELECT motive,sources FROM discovery_leads ORDER BY rowid").fetchall()
                self.assertTrue(first)
                self.assertEqual(first,second)
                self.assertTrue(all("adverse POLYMORPH" in r["motive"] for r in first))
                self.assertTrue(all(json.loads(r["sources"])[0]["topic"]=="POLYMORPH-no-overlap" for r in first))

    def test_transfer_only_supported_exact_revision(self):
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp)
            topic="POLYMORPH-formats"
            arms=[n.probe(topic,a) for a in "ABBA"]
            row=dict(topic=topic,id="study-2",time=time.time(),revision=workspace.ROOT.name,
                     implementation_revision=workspace.ROOT.name,arms=arms,decision=n.compare(topic,arms))
            path=workspace.private(base,"next-phase-research")/"study-2.json"
            path.write_text(json.dumps(row))
            result=n.evidence(base)
            self.assertEqual(len(result),1)
            contract=result[0]["contract"]
            self.assertEqual(set(contract["original_research_ids"]),{topic,*p.original_ids(topic)})
            self.assertIn("FRA-01",contract["candidate_recipients"])
            self.assertTrue(contract["verification"]["independent_recipient_required"])
            self.assertFalse(contract["production_admitted"])
            row["implementation_revision"]="stale"
            path.write_text(json.dumps(row))
            self.assertEqual(n.evidence(base),[])
