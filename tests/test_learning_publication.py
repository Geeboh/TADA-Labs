"""Retrospective learning, public explanations and durability boundaries."""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import json
import sqlite3

from athena import discovery as d, discovery_frontier as f, discoveries, director, dispatch
from athena import intelligence, ledger, pages, publications, result_journal, trial_review, work_queue as q

class LearningPublication(TestCase):
    def setUp(self):
        self.base=Path(self.enterContext(TemporaryDirectory()))
        self.db=self.enterContext(closing(ledger.initialize(self.base)))
        ledger.control(self.db,{"mode":"running"})
        ledger.control(self.db,{"slots":64,"seconds":60})
        q.seed(self.db)
        self.db.execute("UPDATE research_jobs SET state='done'")
        self.db.commit()

    def result(self,p,*,legacy=False):
        with self.db:
            key=q.add(self.db,d.TOPIC,p)
            self.db.execute("UPDATE research_jobs SET state='done',report=?,finished=? WHERE id=?",
                            ("PRIVATE report "+key,1,key))
            job=q.unpack(self.db.execute("SELECT * FROM research_jobs WHERE id=?",(key,)).fetchone())
            a,oka,_=d.measure(p,"A")
            b,okb,_=d.measure(p,"B")
            self.assertTrue(oka and okb)
            self.db.execute("INSERT INTO discovery_measurements VALUES(?,?,?,?)",
                            (key,job["report"],json.dumps(a),json.dumps(b)))
            if not legacy:
                f.record_merit(self.db,job,a,b)
        return key

    def test_historical_secondary_objectives_learn_even_when_reservoir_full(self):
        p=d.recipe("multichannel",512,1,"unrecovered",[512,["xor"]],[512,["xor","planes"]])
        key=self.result(p,legacy=True)
        self.assertGreater(abs(d.measure(p,"A")[0]["Bs"]-d.measure(p,"B")[0]["Bs"]),0)
        with self.db:
            for i in range(128):
                candidate,_=f.systematic(i)
                q.add(self.db,d.TOPIC,candidate)
        self.assertGreaterEqual(self.db.execute("SELECT count(*) FROM research_jobs WHERE state='queued'").fetchone()[0],128)
        f.history_step(self.db)
        rows=list(self.db.execute("SELECT recipe,sources FROM discovery_leads WHERE motive='Challenge substantial secondary objective'"))
        self.assertTrue(rows)
        self.assertTrue(any(key in r["sources"] for r in rows))
        count=len(rows)
        f.history_step(self.db)
        self.assertEqual(self.db.execute("SELECT count(*) FROM discovery_leads WHERE motive='Challenge substantial secondary objective'").fetchone()[0],count)
        self.assertGreater(self.db.execute("SELECT cursor FROM discovery_scan WHERE name='secondary-objectives-v1'").fetchone()[0],0)
        ledger.control(self.db,{"mode":"paused"})
        pos=self.db.execute("SELECT cursor FROM discovery_scan WHERE name='secondary-objectives-v1'").fetchone()[0]
        f.history_step(self.db)
        self.assertEqual(self.db.execute("SELECT cursor FROM discovery_scan WHERE name='secondary-objectives-v1'").fetchone()[0],pos)

    def test_historical_scheduler_independent_of_admission(self):
        r=dispatch.Research(self.base,"fixture")
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(1) as pool:
            r.history_tick(pool,"running",{})
            self.assertIsNotNone(r.history_task)
            r.history_task.result()
            r.history_tick(pool,"paused",{})
            self.assertIsNone(r.history_task)
            r.next_history=0
            r.review_drain=True
            r.history_tick(pool,"running",{})
            self.assertIsNone(r.history_task)

    def test_retroactive_public_studies_recomputed_without_private_metadata_or_acceptance(self):
        for size in (256,512,1024):
            p=d.recipe("multichannel",size,0,"Bs",[size,["xor"]],[size,["xor","planes"]])
            self.result(p,legacy=True)
        f.history_step(self.db)
        findings=f.library_findings(self.db)
        self.assertTrue(findings)
        prior=publications.export(None,{})
        root=b'<p class="lede">Original</p>'
        files=pages.edition(self.db,{"index.html":root,"research.html":root}, "2026-12-29T00:00:00Z")
        reg=json.loads(files["athena/studies/register.json"])
        self.assertTrue(reg["study_findings"])
        row=reg["study_findings"][0]
        html=files["athena/studies/"+row["page"]]
        for label in (b"What is it?",b"What does it do?",b"Why might it work?",b"Why does it matter?",b"What should happen next?",b"Not independently accepted"):
            self.assertIn(label,html)
        self.assertIn(b"bit-plane transformation",html)
        self.assertNotIn(b"PRIVATE",b"".join(files.values()))
        self.assertEqual(files["athena/reviewed/register.json"],prior["register.json"])
        self.assertEqual(self.db.execute("SELECT count(*) FROM trials WHERE review!='pending'").fetchone()[0],0)
        self.assertEqual(files,pages.edition(self.db,files,"2026-12-29T00:15:00Z"))
        # Private text and fabricated measurements cannot enter the public edition.
        findings[0]["title"]="PRIVATE fake title"
        findings[0]["n"]=99999
        safe=discoveries.public_studies(findings)
        self.assertNotIn(b"PRIVATE",b"".join(safe.values()))
        for sample in findings[0]["samples"]:
            sample["candidate"]["Bs"]+=1
        self.assertFalse(json.loads(discoveries.public_studies(findings)["register.json"])["study_findings"])

    def test_review_themes_are_advisory(self):
        job=ledger.claim(self.db,{"LAB-001"})
        from athena import research
        ledger.finish(self.db,job,research.investigate(job["lab"],job["number"]))
        with self.db:
            self.db.execute("UPDATE meta_trial_reviews SET state='escalated',reason=? WHERE trial=?",
                            ("Independently verified substantial finding (42% effect); scientific assessment required",job["id"]))
        packet=director.review_queue(self.db,escalated=True)
        self.assertEqual(packet["themes"][0]["max_reported_effect_percent"],42)
        self.assertIsNone(packet["reviews"][0]["decision"])
        self.assertEqual(self.db.execute("SELECT review FROM trials WHERE id=?",(job["id"],)).fetchone()[0],"pending")

    def test_grouped_retirement_syncs_once_and_checks_all_before_deleting(self):
        journal=result_journal.Journal(self.base)
        # Construct two keys in one hash partition.
        keys={}
        for n in range(1000):
            key=str(n)
            parent=journal.path(key).parent
            if parent in keys:
                pair=(keys[parent],key)
                break
            keys[parent]=key
        paths=[journal.append(key,{"n":key}) for key in pair]
        records=[(p,journal.read(p)) for p in paths]
        with self.assertRaises(result_journal.JournalError):
            journal.retire_many([records[0],(paths[1],{})])
        self.assertTrue(all(p.exists() for p in paths))
        with patch.object(result_journal,"sync_directory",wraps=result_journal.sync_directory) as sync:
            journal.retire_many(records)
            self.assertEqual(sync.call_count,1)
        self.assertFalse(any(p.exists() for p in paths))

    def test_telemetry_wal_reader_does_not_block_writer(self):
        sample=dict(time=1,jobs=1,retries=0,errors=0,transactions=1)
        intelligence._store(self.base,sample,[],[],None)
        with closing(sqlite3.connect(self.base/"instrument.db")) as reader:
            reader.execute("BEGIN")
            reader.execute("SELECT * FROM measurements").fetchall()
            intelligence._store(self.base,dict(sample,time=2),[],[],None)
            self.assertEqual(reader.execute("PRAGMA journal_mode").fetchone()[0],"wal")
        with closing(sqlite3.connect(self.base/"instrument.db")) as reader:
            self.assertEqual(reader.execute("SELECT count(*) FROM measurements").fetchone()[0],2)
