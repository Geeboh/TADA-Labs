"""Storage research stays confined to disposable durable WAL fixtures."""
import json
from pathlib import Path
import tempfile
import sqlite3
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
        self.assertFalse(s.compare("batch",[None]*4)["supported"])
        self.assertFalse(s.compare("batch",None)["supported"])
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
             patch.object(s,"plan",side_effect=lambda base: dict(topic=s.due(base),mode="daily")), \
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

    def test_consecutive_sprint_and_durable_campaign(self):
        now=10*s.DAY
        folder=w.private(self.base,"storage-research")
        self.assertEqual(s.plan(self.base,now)["topic"],"writers")
        for i,topic in enumerate(s.SPRINT):
            self.assertEqual(s.plan(self.base,now)["topic"],topic)
            maintenance.write(folder,f"study-{100+i}.json",json.dumps(dict(topic=topic,time=now,mode="sprint",campaign=s.CAMPAIGN)))
            self.assertEqual(s.plan(self.base,now+1)["topic"],s.SPRINT[i+1] if i+1<len(s.SPRINT) else s.due(self.base,now+1))
            now+=1
        maintenance.write(folder,"campaign.json",json.dumps(dict(campaign=s.CAMPAIGN,attempted=list(s.SPRINT))))
        for path in folder.glob("study-*.json"):
            path.unlink()
        self.assertEqual(s.campaign(self.base,[]),list(s.SPRINT))
        self.assertEqual(s.plan(self.base,now)["mode"],"daily")

    def test_bounded_telemetry_and_recurring_contention_budget(self):
        now=10*s.DAY
        folder=w.private(self.base,"storage-research")
        maintenance.write(folder,"campaign.json",json.dumps(dict(campaign=s.CAMPAIGN,attempted=list(s.SPRINT))))
        with sqlite3.connect(self.base/"instrument.db") as db:
            db.execute("CREATE TABLE measurements(time REAL,sample TEXT)")
            db.executemany("INSERT INTO measurements VALUES(?,?)",
                [(now-i*60,json.dumps(dict(retries=1,contention=1))) for i in range(3)]+
                [(now-10000,json.dumps(dict(retries=100,contention=100)))])
        self.assertEqual(s.pressure(self.base,now),dict(samples=3,episodes=None))
        self.assertFalse((self.base/"director.db").exists())
        with sqlite3.connect(self.base/"director.db") as db:
            db.execute("CREATE TABLE lessons(time REAL,lab TEXT,kind TEXT)")
            db.executemany("INSERT INTO lessons VALUES(?,?,?)",
                [(now-i,"Lab","Database contention") for i in range(10)]+
                [(now-120,"Lab","Database contention")])
        self.assertEqual(s.pressure(self.base,now)["episodes"],2)
        maintenance.write(folder,"study-001.json",json.dumps(dict(topic="derived",time=now-3600,mode="daily")))
        for i,topic in enumerate(s.SPRINT[:3]):
            self.assertEqual(s.plan(self.base,now)["topic"],topic)
            maintenance.write(folder,f"study-{100+i}.json",json.dumps(dict(topic=topic,time=now,mode="contention")))
            self.assertIsNone(s.plan(self.base,now+1)["topic"])
            now+=s.COOLDOWN
        with patch.object(s,"pressure",return_value=dict(samples=4,episodes=2)):
            self.assertEqual(s.plan(self.base,now)["mode"],"daily")
            self.assertIsNone(s.plan(self.base,now)["topic"])

    def test_sprint_resources_defer_without_consuming_attempt(self):
        with patch.object(s.qualification_study,"live",return_value=True), \
             patch("athena.memory_research.memory_headroom",return_value=None):
            s.run(self.base,"fixture",object())
        self.assertEqual(s.dashboard(self.base)["sprint"]["attempted"],[])
        self.assertIn("Insufficient",s.dashboard(self.base)["sprint"]["reason"])
        self.assertFalse(s.dashboard(self.base)["studies"])

    def test_accelerated_worker_retains_profile_and_campaign_state(self):
        from contextlib import ExitStack
        with ExitStack() as stack:
            stack.enter_context(patch.object(s.qualification_study,"live",return_value=True))
            stack.enter_context(patch.object(s,"sprint_resources"))
            stack.enter_context(patch.object(s,"sprint_probe",side_effect=lambda root,topic,arm,lock:
                s.probe(root,topic,arm,historical=128,new=32,writer_count=4)))
            s.run(self.base,"fixture",object())
        data=s.dashboard(self.base)
        self.assertEqual(data["sprint"]["attempted"],["writers"])
        report,=data["studies"]
        self.assertEqual(report["campaign"],s.CAMPAIGN)
        self.assertTrue(all(a["writer_count"]==4 and a["historical"]==128 for a in report["arms"]))
        self.assertEqual(len({a["digest"] for a in report["arms"]}),1)
        altered=[dict(a) for a in report["arms"]]
        altered[2]["writer_count"]=2
        self.assertFalse(s.compare("writers",altered)["supported"])

    def test_daily_rotation_cannot_starve_under_continuous_pressure(self):
        now=10*s.DAY
        folder=w.private(self.base,"storage-research")
        maintenance.write(folder,"campaign.json",json.dumps(dict(campaign=s.CAMPAIGN,attempted=list(s.SPRINT))))
        daily=0
        with patch.object(s,"pressure",return_value=dict(samples=5,episodes=3)):
            for i in range(3*24*60//5):
                selection=s.plan(self.base,now)
                if selection["topic"]:
                    daily+=selection["mode"]=="daily"
                    maintenance.write(folder,f"study-{10000+i}.json",json.dumps(dict(topic=selection["topic"],
                        time=now,mode=selection["mode"])))
                now+=s.COOLDOWN
        self.assertEqual(daily,3)

    def test_unstarted_attempt_then_recover_and_clean_abandoned_fixtures(self):
        folder=w.private(self.base,"storage-research")
        abandoned=folder/"sprint-probe-abcdefgh"
        abandoned.mkdir()
        (abandoned/"probe.db").write_bytes(b"synthetic")
        preserved=folder/"sprint-probe-owner-evidence"
        preserved.mkdir()
        with patch.object(s.qualification_study,"live",side_effect=[True,False]), \
             patch.object(s,"sprint_resources"):
            s.run(self.base,"fixture",object())
        self.assertFalse(abandoned.exists())
        self.assertTrue(preserved.exists())
        self.assertEqual(s.dashboard(self.base)["sprint"]["attempted"],[])
        with patch.object(s.qualification_study,"live",return_value=True), \
             patch.object(s,"sprint_resources"), \
             patch.object(s,"sprint_probe",side_effect=s.ResourceDeferred("test resource change")):
            s.run(self.base,"fixture",object())
        self.assertEqual(s.dashboard(self.base)["sprint"]["attempted"],[])
        self.assertFalse(s.dashboard(self.base)["studies"])

    def test_smaller_daily_fallback_does_not_spend_sprint_attempt(self):
        def resources(folder,*,smaller=False):
            if not smaller:
                raise s.ResourceDeferred("Large profile unavailable")
        with patch.object(s.qualification_study,"live",return_value=True), \
             patch.object(s,"sprint_resources",side_effect=resources), \
             patch.object(s,"bounded_probe",side_effect=lambda root,topic,arm:
                s.probe(root,topic,arm,historical=128,new=16)):
            s.run(self.base,"fixture",object())
        study,=s.dashboard(self.base)["studies"]
        self.assertEqual(study["mode"],"daily")
        self.assertEqual(s.dashboard(self.base)["sprint"]["attempted"],[])
