"""Memory-first evidence, resource admission, lifecycle and transfer gates."""
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from athena import memory_research as m, qualification, qualification_study, research_department, workspace


class MemoryResearch(unittest.TestCase):
    def setUp(self):
        self.base=Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()

    def arms(self,topic="ram-fixtures"):
        methods={"zero-copy":("buffered","sendfile"),"shared-fixtures":("private reads","read-only mapping")}.get(topic,("disk","ram"))
        reference=m.SHARED_DIGEST if topic=="shared-fixtures" else m.BYTE_DIGEST
        return [dict(arm=a,method=methods[a=="B"],bytes=m.SIZE,digest=reference,expected=reference,
                     filesystem="tmpfs" if methods[1]=="ram" and a=="B" else "ext4",
                     elapsed=1 if a=="B" else 2,cpu_seconds=.5,threads=1,peak_rss_kib=30000,physical_write_bytes=0)
                for a in "ABBA"]

    def test_equivalence_and_resource_gates(self):
        for topic in m.NAMES:
            with self.subTest(topic=topic):
                arms=self.arms(topic)
                self.assertTrue(m.compare(topic,arms)["supported"])
                self.assertFalse(m.compare(topic,arms[:3])["supported"])
                for field,value in (("digest","other"),("expected","other"),("elapsed",2),
                                    ("cpu_seconds",1),("peak_rss_kib",999999),("method","unknown"),
                                    ("filesystem","ramfs"),("threads",3),("bytes",0)):
                    bad=[dict(a) for a in arms];bad[1][field]=value
                    self.assertFalse(m.compare(topic,bad)["supported"],field)
                self.assertFalse(m.compare(topic,[None]*4)["supported"])

    def test_selector_fails_closed(self):
        with patch.object(m,"memory_headroom",return_value=2<<30),patch.object(m,"filesystem",return_value="tmpfs"),patch.object(m.shutil,"disk_usage",return_value=type("Disk",(),{"free":2<<30})()):
            self.assertEqual(m.choose_scratch(self.base,disposable=True,supported=True)[0],m.RAM)
            for kwargs in (dict(disposable=False,supported=True),dict(disposable=None,supported=True),
                           dict(disposable=True,supported=False),dict(disposable=True,supported=True,required=m.MEMORY_BUDGET+1)):
                self.assertEqual(m.choose_scratch(self.base,**kwargs)[0],self.base)
            for headroom in (None,0):
                with patch.object(m,"memory_headroom",return_value=headroom):
                    self.assertEqual(m.choose_scratch(self.base,disposable=True,supported=True)[0],self.base)
            with patch.object(m,"filesystem",return_value="ext4"):
                self.assertEqual(m.choose_scratch(self.base,disposable=True,supported=True)[0],self.base)

    def test_actual_fixture_methods_equivalent_and_cleanup(self):
        # Independent synthetic operations are small; use known test resource
        # admission to exercise the algorithms even in CI without cgroup mounts.
        # Do not claim that the test host admitted a managed production study.
        if qualification.available_memory() is None or qualification.available_memory()<m.RESERVE+m.PROCESS_CAP+m.MEMORY_BUDGET:
            self.skipTest("Insufficient host memory for bounded real fixture comparison")
        with patch.object(m,"memory_headroom",return_value=qualification.available_memory()):
            if m.filesystem(self.base) in (None,"tmpfs","ramfs"):
                # Installer may run test fixtures on tmpfs already. Use the
                # algorithm directly there, not a false disk comparison.
                folder=self.base
                from hashlib import shake_256
                content=shake_256(b"STD-MFE-01 fixture v1").digest(m.SIZE)
                self.assertEqual(m._file_work(folder,content),m.BYTE_DIGEST)
                for arm in (False,True):
                    self.assertEqual(m._copy_work(folder,content,arm),m.BYTE_DIGEST)
                    self.assertEqual(m._shared_work(folder,content,arm),m.SHARED_DIGEST)
            else:
                for topic in ("zero-copy","shared-fixtures"):
                    for arm in "AB":
                        self.assertEqual(m.probe(self.base,topic,arm)["digest"],m.SHARED_DIGEST if topic=="shared-fixtures" else m.BYTE_DIGEST)
                if m.choose_scratch(self.base,disposable=True,supported=True)[0]==m.RAM:
                    a=m.probe(self.base,"ram-fixtures","A")
                    b=m.probe(self.base,"ram-fixtures","B")
                    self.assertEqual(a["digest"],b["digest"])
                    self.assertEqual(b["filesystem"],"tmpfs")
                else:
                    with self.assertRaises(RuntimeError):
                        m.probe(self.base,"ram-fixtures","B")
        self.assertEqual(list(self.base.iterdir()),[])

    def test_latest_evidence_only_and_rotation(self):
        now=time.time()
        parent=workspace.private(self.base,"memory-research")
        revision=workspace.ROOT.name
        def record(stamp,topic,arms,rev=revision):
            identity=f"study-{int(stamp*1e9)}"
            m._save(parent,identity+".json",dict(id=identity,time=stamp,topic=topic,arms=arms,revision=rev,decision=m.compare(topic,arms)))
        record(now-2*m.DAY,"ram-fixtures",self.arms())
        self.assertEqual(m.due(self.base,now),"zero-copy")
        self.assertEqual(len(m.evidence(self.base,now)),1)
        record(now-100,"ram-fixtures",self.arms()[:1])
        self.assertFalse(m.evidence(self.base,now))
        self.assertIsNone(m.due(self.base,now))
        record(now-10,"zero-copy",self.arms("zero-copy"),"old")
        self.assertFalse(m.evidence(self.base,now))

    def test_run_records_and_resume_preserves_ledger(self):
        ledger=self.base/"director.db";ledger.write_bytes(b"owner bytes")
        with workspace.exclusive(self.base,"qualification-study") as lock:
            with patch.object(qualification_study,"live",return_value=True),patch.object(m,"choose_scratch",return_value=(m.RAM,"fixture")),patch.object(m,"bounded_probe",side_effect=self.arms()):
                m.run(self.base,"fixture",lock)
                m.run(self.base,"fixture",lock)
        self.assertEqual(ledger.read_bytes(),b"owner bytes")
        result=m.dashboard(self.base)
        self.assertEqual(len(result["studies"]),1)
        self.assertEqual(len(result["transfers"]),1)
        self.assertTrue(result["studies"][0]["decision"]["supported"])
        self.assertFalse(result["progress"])
        self.assertEqual(result["transfers"][0]["standard"],"STD-MFE-01 / STD-KTR-01")

    def test_inactive_session_and_shared_lock(self):
        with workspace.exclusive(self.base,"qualification-study") as lock:
            with patch.object(qualification_study,"live",return_value=False),patch.object(m,"bounded_probe") as call:
                m.run(self.base,"fixture",lock)
                call.assert_not_called()
        self.assertFalse((self.base/"memory-research").exists())
        with patch.object(m.w,"home",return_value=self.base),patch.object(m.os,"nice",return_value=0),patch.object(m,"run") as call:
            with workspace.exclusive(self.base,"qualification-study"):
                m.main("fixture")
                call.assert_not_called()

    def test_department_includes_separate_study(self):
        with patch.object(research_department.storage_research,"main") as storage,patch.object(m,"main") as memory:
            research_department.main("fixture")
            storage.assert_called_once_with("fixture")
            memory.assert_called_once_with("fixture")


if __name__=="__main__":
    unittest.main()
