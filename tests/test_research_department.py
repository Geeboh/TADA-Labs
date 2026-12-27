"""Technical research registration and independent managed scheduling."""
from contextlib import closing
import json
import time
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from athena import engineering_history, ledger, maintenance, research_department as r, workspace


class ResearchDepartmentTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.db = self.enterContext(closing(ledger.initialize(self.base)))
        ledger.control(self.db,{"mode":"running"})
        self.scheduler = maintenance.Scheduler(self.base)

    def test_registered_programmes_and_database_agenda(self):
        before = self.db.total_changes
        result = r.dashboard(self.base)
        self.assertEqual(result["department"],"ATHENA-RESEARCH")
        self.assertEqual({p["id"] for p in result["programmes"]},{"DATA","MFE","METHODS","META","QUALIFICATION","CE","ASI","UKR","ER","RA"})
        self.assertGreaterEqual(len(result["database"]["agenda"]),7)
        self.assertEqual(len(result["memory"]["agenda"]),4)
        self.assertEqual(self.db.total_changes,before)

    def test_supported_database_study_informs_matching_engineering_priority(self):
        now=time.time()
        with self.db:
            self.db.executemany("INSERT INTO lessons VALUES(?,'Extraction','','Database contention','fixture','open',NULL)",
                                [(now-300,),(now-100,)])
        before = engineering_history.analyze(self.base,[],now)["agenda"][0]
        folder = self.base/"storage-research"
        folder.mkdir()
        (folder/"study-100.json").write_text(json.dumps(dict(topic="batch",time=now-10,
            decision=dict(supported=True,gain=.3,reason="Synthetic fixture"))))
        self.assertEqual(engineering_history.analyze(self.base,[],now)["agenda"][0]["score"],before["score"])
        arms=[dict(arm=a,elapsed=v,writer_seconds=v,digest="fixture",rows=256,historical=25000,
                   writer_count=4,synchronous=2,journal_mode="wal") for a,v in zip("ABBA",(10,5,5,10))]
        record=dict(topic="batch",time=now-5,mode="sprint",id="study-101",arms=arms,
                    decision=dict(supported=True,gain=.5,reason="Synthetic fixture"))
        (folder/"study-101.json").write_text(json.dumps(record))
        after = engineering_history.analyze(self.base,[],now)["agenda"][0]
        self.assertGreater(after["score"],before["score"])
        self.assertEqual(after["research_evidence"][0]["topic"],"batch")
        self.assertEqual(after["research_evidence"][0]["historical"],25000)
        (folder/"study-102.json").write_text(json.dumps(dict(record,id="study-102",time=now-2)))
        self.assertEqual(engineering_history.analyze(self.base,[],now)["agenda"][0]["score"],after["score"])
        altered=[dict(a,elapsed=10,writer_seconds=10) for a in arms]
        (folder/"study-103.json").write_text(json.dumps(dict(record,id="study-103",time=now-1,arms=altered)))
        self.assertEqual(engineering_history.analyze(self.base,[],now)["agenda"][0]["score"],before["score"])
        (folder/"study-104.json").write_text(json.dumps(dict(record,id="study-104",time=now,arms=[None]*4)))
        self.assertEqual(engineering_history.analyze(self.base,[],now)["agenda"][0]["score"],before["score"])

    def test_memory_handoff_does_not_raise_unrelated_database_priority(self):
        from athena import memory_research
        now=time.time()
        with self.db:
            self.db.executemany("INSERT INTO lessons VALUES(?,'Extraction','','Database contention','fixture','open',NULL)",
                                [(now-300,),(now-100,)])
        before=engineering_history.analyze(self.base,[],now)["agenda"][0]
        handoff=dict(programme="MFE",topic="ram-fixtures",time=now,decision=dict(supported=True,gain=.3),
                     evidence_id="study-fixture",transfer="SPECTRE",standard="STD-MFE-01 / STD-KTR-01")
        with patch.object(memory_research,"evidence",return_value=[handoff]):
            result=engineering_history.analyze(self.base,[],now)
        self.assertIn(handoff,result["research_evidence"])
        self.assertEqual(result["agenda"][0]["score"],before["score"])
        self.assertNotIn(handoff,result["agenda"][0]["research_evidence"])

    def test_session_and_benchmark_isolation(self):
        with (patch.object(workspace,"ROOT",self.base/"versions"/("a"*40)),
              patch.object(maintenance.subprocess,"Popen") as spawn):
            spawn.return_value.poll.return_value=None
            self.scheduler.research_tick()
            self.assertEqual(spawn.call_args.args[0][-2:],["athena.research_department",self.scheduler.session])
            self.scheduler.qualification_tick()
            spawn.assert_called_once()
            spawn.return_value.poll.return_value=0
            self.scheduler.qualification_tick()
            self.assertEqual(spawn.call_count,2)
            self.scheduler.storage_due=0
            spawn.return_value.poll.return_value=None
            self.scheduler.research_tick()
            self.assertEqual(spawn.call_count,2)
            spawn.return_value.poll.return_value=0
            (self.base/"updates.off").touch()
            self.scheduler.storage_due=0
            self.scheduler.research_tick()
            self.assertEqual(spawn.call_count,2)
