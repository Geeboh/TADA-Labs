"""Pinned lifecycle recovery uses real journal projection and fenced owners."""
from contextlib import closing, redirect_stdout
import fcntl
import io
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch, Mock

from athena import ledger, research, result_journal, workspace

SOURCE=Path(__file__).resolve().parents[1]

class UpdateRecovery(unittest.TestCase):
    def setUp(self):
        self.base=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.current=self.base/"versions"/("a"*40)/"athena-install"
        self.current.parent.mkdir(parents=True)
        self.current.touch()
        # Copy exact pinned code, rather than importing the candidate in the
        # recovery child. The fake OMP is limited to this isolated fixture.
        shutil.copytree(SOURCE/"athena",self.current.parent/"athena",
                        ignore=shutil.ignore_patterns("__pycache__"))
        self.app=runpy.run_path(str(SOURCE/"athena-install"))
        self.scope=self.app["recover_pinned_journal"].__globals__
        self.bin=self.base/"bin"
        self.bin.mkdir()
        guard=self.bin/"omp"
        guard.write_text("#!/bin/sh\nprintf 'true\\n'\n")
        guard.chmod(0o700)
        self.enterContext(patch.dict(self.scope,{"runtime_python":lambda *_:sys.executable,
            "ENV":dict(os.environ,PATH=str(self.bin)+":"+os.environ.get("PATH",""))}))
        self.enterContext(redirect_stdout(io.StringIO()))

    def receipt(self, *, wrong_runtime=False):
        with closing(ledger.initialize(self.base)) as db:
            ledger.control(db,{"mode":"running"})
            with db:
                db.execute("UPDATE labs SET revision=?",("a"*40,))
            job=ledger.claim(db,{"LAB-001"})
        result=research.investigate(job["lab"],job["number"])
        journal=result_journal.Journal(self.base)
        with patch.object(workspace,"ROOT",self.current.parent if not wrong_runtime else SOURCE):
            path=result_journal.publish(journal,job,research.engine(),result)
        return path,job,result

    def test_real_receipt_replays_before_switch_without_requeue_or_render(self):
        path,job,result=self.receipt()
        self.app["recover_pinned_journal"](self.base,self.current,early=True)
        self.assertFalse(path.exists())
        with closing(ledger.connect(self.base)) as db:
            row=db.execute("SELECT state,digest FROM trials WHERE id=?",(job["id"],)).fetchone()
            self.assertEqual(tuple(row),("done",research.digest(result)))
        # An already recovered case is an idempotent no-op.
        with patch.object(subprocess,"run") as run:
            self.app["recover_pinned_journal"](self.base,self.current)
            run.assert_not_called()

    def test_live_owner_defers_early_and_blocks_final_without_touching_receipts(self):
        path,_,_=self.receipt()
        with (self.base/"director.lock").open("a") as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            with patch.object(subprocess,"run") as run:
                self.app["recover_pinned_journal"](self.base,self.current,early=True)
                with self.assertRaisesRegex(RuntimeError,"drained"):
                    self.app["recover_pinned_journal"](self.base,self.current)
                run.assert_not_called()
        self.assertTrue(path.exists())

    def test_wrong_runtime_receipt_blocks_without_retirement(self):
        path,_,_=self.receipt(wrong_runtime=True)
        original=path.read_bytes()
        with self.assertRaisesRegex(RuntimeError,"recovery failed"):
            self.app["recover_pinned_journal"](self.base,self.current)
        self.assertEqual(path.read_bytes(),original)

    def test_candidate_doctor_calls_early_recovery_first_and_only_one_scan(self):
        link=self.base/"launcher"
        link.symlink_to(self.current)
        target=self.base/"versions"/("b"*40)/"athena-install"
        target.parent.mkdir()
        target.touch()
        (target.parent/"athena").mkdir()
        (target.parent/"athena"/"__main__.py").write_text('"--read-only"')
        events=[]
        with patch.dict(self.scope,dict(LINK=link,
                recover_pinned_journal=lambda *_a,**_kw:events.append("recover"),
                run_doctor=lambda *_a,**_kw:events.append("doctor"))):
            self.app["_candidate_doctor"](self.base,target)
        self.assertEqual(events,["recover","doctor"])

    def test_activation_recovery_failure_leaves_selection_unchanged(self):
        link=self.base/"launcher"
        link.symlink_to(self.current)
        target=self.base/"versions"/("b"*40)/"athena-install"
        target.parent.mkdir()
        target.touch()
        from types import SimpleNamespace
        with patch.dict(self.scope,dict(recover_pinned_journal=Mock(side_effect=RuntimeError("recovery failed")),
                launch=Mock(),policy=Mock())):
            guard=Mock()
            with self.assertRaisesRegex(RuntimeError,"recovery failed"):
                self.app["activate"](link,self.base/"previous",self.current,target,self.base,
                                      SimpleNamespace(auto_update=None),"local",None,switch_guard=guard)
            guard.assert_not_called()
        self.assertEqual(link.resolve(),self.current)

    def test_failed_receipt_gate_replays_authoritatively_and_rechecks(self):
        link=self.base/"launcher"
        link.symlink_to(self.current)
        target=self.base/"versions"/("b"*40)/"athena-install"
        guard=Mock(side_effect=[RuntimeError("Native receipt drain could not be verified; inspect"),None])
        with patch.dict(self.scope,dict(recover_pinned_journal=Mock())):
            self.app["switch_with_recovery"](self.base,link,target,self.current,guard)
            recover=self.scope["recover_pinned_journal"]
            self.assertEqual(recover.call_count,2)
            self.assertEqual(recover.call_args.kwargs,{"force":True})
        self.assertEqual(guard.call_count,2)

    def test_recovery_child_inherits_both_held_producer_locks(self):
        self.receipt()
        def observe(*args,**kwargs):
            self.assertEqual(len(kwargs["pass_fds"]),2)
            for name,fd in zip(("dashboard","director"),kwargs["pass_fds"]):
                self.assertEqual(os.fstat(fd).st_ino,(self.base/(name+".lock")).stat().st_ino)
                with (self.base/(name+".lock")).open("a") as other:
                    with self.assertRaises(BlockingIOError):
                        fcntl.flock(other,fcntl.LOCK_EX|fcntl.LOCK_NB)
        with patch.object(subprocess,"run",side_effect=observe):
            self.app["recover_pinned_journal"](self.base,self.current)
