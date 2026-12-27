"""Storage research stays confined to disposable durable WAL fixtures."""
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from athena import maintenance,storage_research as s,workspace as w


class StorageResearch(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()

    def test_every_sqlite_topic_retains_exact_fixture_and_durable_settings(self):
        digests = set()
        for key,_,_,metric in s.TOPICS:
            if metric is None:
                continue
            for arm in "AB":
                with self.subTest(topic=key,arm=arm):
                    report = s.probe(self.base/(key+arm),key,arm,historical=128,new=32)
                    digests.add(report["digest"])
                    self.assertEqual(report["rows"],32)
                    self.assertEqual(report["synchronous"],2)
                    self.assertEqual(report["journal_mode"],"wal")
                    self.assertGreater(report["elapsed"],0)
                    self.assertGreater(report["writer_seconds"],0)
                    self.assertGreater(report["reader_p95_ms"],0)
                    if key=="batch":
                        self.assertEqual(report["commits"],32 if arm=="A" else 2)
                    if key=="index":
                        self.assertEqual("historical_query" in report["query_plan"],arm=="B")
                    if key=="derived":
                        self.assertEqual(report["separate"],arm=="B")
        self.assertEqual(len(digests),1)

    def test_compare_needs_complete_matching_and_repeatable_arms(self):
        def report(arm,value,digest="fixture"):
            return dict(arm=arm,elapsed=value,writer_seconds=value,reader_p95_ms=value,digest=digest,rows=16,
                        synchronous=2,journal_mode="wal")
        arms = [report(arm,value) for arm,value in zip("ABBA",(10,5,5,10))]
        self.assertTrue(s.compare("batch",arms)["supported"])
        self.assertFalse(s.compare("batch",arms[:3])["supported"])
        altered = [dict(r) for r in arms]
        altered[2]["digest"]="different"
        self.assertFalse(s.compare("batch",altered)["supported"])
        altered = [dict(r) for r in arms]
        altered[2]["synchronous"]=1
        self.assertFalse(s.compare("batch",altered)["supported"])
        altered = [dict(r) for r in arms]
        altered[2]["elapsed"]=11
        self.assertFalse(s.compare("batch",altered)["supported"])
        altered[2]["elapsed"]=13
        altered[2]["writer_seconds"]=13
        self.assertFalse(s.compare("index",altered)["supported"])
        # A faster reader can mask a substantial regression in writer throughput.
        altered = [dict(r,writer_seconds=v) for r,v in zip(arms,(1,5,5,1))]
        self.assertFalse(s.compare("index",altered)["supported"])

    def test_agenda_rotation_and_backend_capability_gates(self):
        self.assertEqual(s.due(self.base,now=10*s.DAY),"batch")
        agenda = s.dashboard(self.base)["agenda"]
        self.assertEqual(len(agenda),8)
        self.assertTrue(all(r["status"]=="Adapter research queued" for r in agenda[-2:]))
        folder = w.private(self.base,"storage-research")
        maintenance.write(folder,"study-1.json",json.dumps(dict(topic="batch",time=10*s.DAY,
                          decision=dict(supported=True,reason="Synthetic comparison"))))
        self.assertIsNone(s.due(self.base,now=10*s.DAY+60))
        self.assertEqual(s.due(self.base,now=11*s.DAY),"writers")
        self.assertEqual(s.dashboard(self.base)["agenda"][0]["status"],"Further research")
        self.assertNotIn("postgresql",[s.due(self.base,now=11*s.DAY)])
        maintenance.write(folder,"progress.json",json.dumps(dict(time=time.time()-181,topic="batch")))
        self.assertEqual(s.dashboard(self.base)["progress"],{})

    def test_worker_records_identical_arm_results_without_touching_live_ledger(self):
        # Deliberately private and unrelated payload: the research must not read
        # or modify even an invalid live ledger during the experiment.
        live = self.base/"director.db"
        live.write_bytes(b"owner bytes")
        with patch.object(s.qualification_study,"live",return_value=True), \
             patch.object(s,"bounded_probe",side_effect=lambda root,topic,arm:
                          s.probe(root,topic,arm,historical=128,new=16)):
            s.run(self.base,"fixture")
            s.run(self.base,"fixture")
        self.assertEqual(live.read_bytes(),b"owner bytes")
        report, = s.dashboard(self.base)["studies"]
        self.assertEqual([a["arm"] for a in report["arms"]],list("ABBA"))
        self.assertEqual(len({a["digest"] for a in report["arms"]}),1)
        self.assertFalse((self.base/"storage-research"/"progress.json").exists())
        self.assertEqual(s.dashboard(self.base)["progress"],{})

    def test_inactive_session_no_research_and_real_bounded_probe(self):
        with patch.object(s.qualification_study,"live",return_value=False):
            s.run(self.base,"fixture")
        self.assertFalse((self.base/"storage-research").exists())
        result = s.bounded_probe(self.base/"bounded","batch","B")
        self.assertEqual(result["rows"],s.NEW)
        self.assertEqual(result["digest"],s._fingerprint(s._fixture(i) for i in range(s.HISTORICAL+s.NEW)))
