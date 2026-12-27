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
        self.assertEqual({p["id"] for p in result["programmes"]},{"DATA","METHODS","META","QUALIFICATION"})
        self.assertGreaterEqual(len(result["database"]["agenda"]),7)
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
        after = engineering_history.analyze(self.base,[],now)["agenda"][0]
        self.assertGreater(after["score"],before["score"])
        self.assertEqual(after["research_evidence"][0]["topic"],"batch")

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
