"""Run the managed updater against a disposable launcher and a real SQLite ledger."""
from contextlib import closing, redirect_stdout, ExitStack
from io import StringIO
import json
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest
from unittest.mock import ANY, Mock, patch

from athena import ledger, maintenance as m

OLD, NEW = "a" * 40, "b" * 40
IP = "10.20.30.4"


class MaintenanceTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(redirect_stdout(StringIO()))
        self.base = root / ".runtime/athena"
        self.versions = self.base / "versions"
        self.current = self.versions / OLD / "athena-install"
        self.target = self.versions / NEW / "athena-install"
        self.link = root / "athena"
        for path in (self.current, self.target):
            path.parent.mkdir(parents=True)
            path.touch()
            (path.parent/"athena").mkdir()
            (path.parent/"athena"/"__main__.py").write_text('"--read-only"')
        self.link.symlink_to(self.current)
        self.db = self.enterContext(closing(ledger.initialize(self.base)))
        ledger.control(self.db, {"mode": "running"})
        director_lock=self.enterContext(ExitStack())
        director_lock.enter_context(m.w.exclusive(self.base))
        m.write(self.base, "dashboard.url", f"http://{IP}:8789/")
        self.app = runpy.run_path(str(Path(__file__).resolve().parents[1] / "athena-install"))
        self.app.update(LINK=self.link, materialize=Mock(return_value=self.target), drain=Mock(side_effect=lambda *a,**kw:director_lock.close()),
                        selected_address=Mock(return_value=IP), launch=Mock())
        self.app["stage_candidate"]=Mock(return_value=(self.target,self.app))
        self.enterContext(patch.object(m.w, "ROOT", self.current.parent))
        self.enterContext(patch.object(m.runpy, "run_path", return_value=self.app))
        self.git = self.enterContext(patch.object(m.w, "git", return_value=NEW))
        self.candidate = self.enterContext(patch.object(m.updates, "candidate", return_value=NEW))
        self.doctor = self.enterContext(patch.object(subprocess, "run"))
        self.scheduler = m.Scheduler(self.base)
        self.session = self.scheduler.session

    def test_default_automatic_preserves_lan_and_previous_release(self):
        self.assertTrue(m.status(self.base)["enabled"])
        m.upgrade(self.base, self.session)
        self.candidate.assert_called_once_with(self.base.parent.parent, OLD)
        self.assertEqual(self.doctor.call_args.args[0][-2:], ["doctor", "--read-only"])
        self.app["drain"].assert_called_once_with(self.base, IP, managed=True)
        self.app["launch"].assert_called_once_with(self.target.parent, self.base, IP, supervised=True)
        self.assertEqual(self.link.resolve(), self.target)
        self.assertEqual((self.versions / "previous").resolve(), self.current)
        self.assertEqual(m.status(self.base)["result"], "Installed and resumed")

    def test_forward_handoff_uses_candidate_lifecycle_not_old_installer(self):
        candidate=dict(self.app,compatible=Mock(),candidate_doctor=Mock(),
                       selected_address=Mock(return_value=IP),drain=self.app["drain"],launch=Mock())
        self.app["stage_candidate"].return_value=(self.target,candidate)
        self.app["materialize"].side_effect=AssertionError("obsolete staging")
        self.app["candidate_doctor"]=Mock(side_effect=AssertionError("obsolete doctor"))
        self.app["selected_address"].side_effect=AssertionError("obsolete address selection")
        self.app["launch"].side_effect=AssertionError("obsolete launch")
        m.upgrade(self.base,self.session)
        self.app["stage_candidate"].assert_called_once_with(self.base.parent.parent,self.versions,NEW)
        candidate["candidate_doctor"].assert_called_once_with(self.base,self.target,cancel=ANY)
        candidate["launch"].assert_called_once_with(self.target.parent,self.base,IP,supervised=True)
        self.assertEqual(self.link.resolve(),self.target)

    def test_managed_recovery_after_drain_before_selection(self):
        events=[]
        original_drain=self.app["drain"].side_effect
        guard=self.app["guarded_switch"]
        self.app["drain"].side_effect=lambda *a,**kw:(original_drain(*a,**kw),events.append("drain"))
        self.app["recover_pinned_journal"]=Mock(side_effect=lambda *_:events.append("recover"))
        self.enterContext(patch.dict(self.app["switch_with_recovery"].__globals__,recover_pinned_journal=self.app["recover_pinned_journal"]))
        self.app["guarded_switch"]=Mock(side_effect=lambda *a,**kw:(events.append("switch"),guard(*a,**kw)))
        m.upgrade(self.base,self.session)
        self.assertEqual(events,["drain","recover","switch"])
        self.app["recover_pinned_journal"].assert_called_once_with(self.base,self.current)
        self.assertEqual(self.link.resolve(),self.target)

    def test_managed_recovery_failure_restarts_old_runtime_without_switch(self):
        self.app["recover_pinned_journal"]=Mock(side_effect=RuntimeError("recovery failed"))
        self.enterContext(patch.dict(self.app["switch_with_recovery"].__globals__,recover_pinned_journal=self.app["recover_pinned_journal"]))
        self.app["guarded_switch"]=Mock()
        m.upgrade(self.base,self.session)
        self.app["guarded_switch"].assert_not_called()
        self.app["launch"].assert_called_once_with(self.current.parent,self.base,IP,supervised=True)
        self.assertEqual(self.link.resolve(),self.current)

    def test_previous_guard_blocks_permissive_legacy_candidate(self):
        candidate=dict(self.app,compatible=Mock())
        self.app["compatible"]=Mock(side_effect=ValueError("native backend incompatible"))
        with patch.dict(self.app,{"stage_candidate":Mock(return_value=(self.target,candidate))}):
            with self.assertRaisesRegex(ValueError,"native backend incompatible"):
                m.upgrade(self.base,self.session)
        candidate["compatible"].assert_not_called()
        self.app["drain"].assert_not_called()
        self.assertEqual(self.link.resolve(),self.current)

    def test_director_failure_does_not_prevent_corrective_release(self):
        with patch.object(m.w, "active", return_value=False):
            m.upgrade(self.base, self.session)
        self.candidate.assert_called_once_with(self.base.parent.parent, OLD)
        self.assertEqual(self.link.resolve(), self.target)
        self.assertEqual(m.status(self.base)["result"], "Installed and resumed")

    def test_no_checks_after_opt_out_pause_stop_or_session_change(self):
        self.app["policy"](self.base, False)
        self.app["policy"](self.base, False)
        m.upgrade(self.base, self.session)
        self.assertFalse(m.status(self.base)["enabled"])
        self.app["policy"](self.base, True)
        for mode in ("paused", "stopped"):
            ledger.control(self.db, {"mode": mode})
            m.upgrade(self.base, self.session)
        ledger.control(self.db, {"mode": "running"})
        self.scheduler.close()
        m.upgrade(self.base, self.session)
        self.candidate.assert_not_called()

    def test_nothing_to_install_and_head_changed_during_staging(self):
        self.candidate.return_value = None
        m.upgrade(self.base, self.session)
        self.app["stage_candidate"].assert_not_called()
        self.candidate.return_value = NEW
        self.git.return_value = "c" * 40
        m.upgrade(self.base, self.session)
        self.app["drain"].assert_not_called()

    def test_operator_can_cancel_during_checks(self):
        for marker in ("shutdown", "updates.off"):
            path = self.base / marker
            self.doctor.side_effect = lambda *_a, **_kw: path.touch()
            m.upgrade(self.base, self.session)
            path.unlink()
        self.doctor.side_effect = lambda *_a, **_kw: ledger.control(self.db, {"mode": "paused"})
        m.upgrade(self.base, self.session)
        self.assertEqual(self.doctor.call_count, 3)
        self.app["drain"].assert_not_called()
        self.assertEqual(self.link.resolve(), self.current)

    def test_manual_installation_owner_preempts_automatic_doctor(self):
        candidate=dict(self.app,candidate_doctor=Mock())
        self.app["stage_candidate"].return_value=(self.target,candidate)
        def blocked(_base,_target,*,cancel):
            self.assertIsNone(cancel())
            with m.w.exclusive(self.base,"installation"):
                reason=cancel()
                self.assertIn("operator lifecycle",reason)
                raise candidate["DoctorCancelled"](reason)
        candidate["candidate_doctor"].side_effect=blocked
        m.upgrade(self.base,self.session)
        self.assertIn("Update cancelled",m.status(self.base)["result"])
        self.app["drain"].assert_not_called()
        self.assertEqual(self.link.resolve(),self.current)

    def test_session_withdrawal_cancels_during_live_doctor(self):
        candidate=dict(self.app,candidate_doctor=Mock())
        self.app["stage_candidate"].return_value=(self.target,candidate)
        def withdrawn(_base,_target,*,cancel):
            self.assertIsNone(cancel())
            self.scheduler.close()
            reason=cancel()
            self.assertEqual(reason,"dashboard session withdrawn")
            raise candidate["DoctorCancelled"](reason)
        candidate["candidate_doctor"].side_effect=withdrawn
        m.upgrade(self.base,self.session)
        self.assertIn("session withdrawn",m.status(self.base)["result"])
        self.app["drain"].assert_not_called()
        self.assertEqual(self.link.resolve(),self.current)

    def test_cheap_cancel_poll_does_not_reopen_native_session_each_time(self):
        candidate=dict(self.app,candidate_doctor=Mock())
        self.app["stage_candidate"].return_value=(self.target,candidate)
        with patch.object(m,"running",return_value=True) as mode:
            def observe(_base,_target,*,cancel):
                before=mode.call_count
                for _ in range(10):
                    self.assertIsNone(cancel())
                self.assertEqual(mode.call_count,before)
                now=m.time.monotonic()
                with patch.object(m.time,"monotonic",return_value=now+m.QUALIFICATION_MODE_POLL+1):
                    self.assertIsNone(cancel())
                self.assertEqual(mode.call_count,before+1)
                self.scheduler.close()
                self.assertEqual(cancel(),"dashboard session withdrawn")
                self.assertEqual(mode.call_count,before+1)
                raise candidate["DoctorCancelled"]("withdrawn")
            candidate["candidate_doctor"].side_effect=observe
            m.upgrade(self.base,self.session)
        self.app["drain"].assert_not_called()

    def test_failure_to_qualify_cannot_stop_current_version(self):
        for action in (self.app["stage_candidate"], self.doctor):
            action.side_effect = subprocess.CalledProcessError(1, ["check"])
            with self.assertRaises(subprocess.CalledProcessError):
                m.upgrade(self.base, self.session)
            action.side_effect = None
        self.app["drain"].assert_not_called()
        self.assertFalse((self.base / "shutdown").exists())
        self.assertEqual(self.link.resolve(), self.current)

    def test_startup_failure_restores_old_and_quarantines_bad_build(self):
        self.app["launch"].side_effect = [RuntimeError("test"), None]
        previous = self.versions / "previous"
        previous.symlink_to(self.versions / "earlier")
        m.upgrade(self.base, self.session)
        self.app["launch"].assert_called_with(self.current.parent, self.base, IP, supervised=True)
        self.assertEqual(self.link.resolve(), self.current)
        self.assertEqual(previous.resolve(), self.versions / "earlier")
        self.assertIn("restored", m.status(self.base)["result"])
        m.upgrade(self.base, self.session)
        self.app["drain"].assert_called_once()

    def test_engineering_startup_failure_holds_descendants_carrying_regression(self):
        from athena import engineering as e
        job = dict(base=OLD,merged=NEW,head="d"*40,approved="d"*40,path=e.lab.POLICY)
        with closing(e.journal(self.base)) as db, db:
            db.execute("INSERT INTO jobs VALUES('job',1,'merged',?)",(json.dumps(job),))
        m.write(self.base,"engineering.update",NEW)
        self.app["launch"].side_effect = [RuntimeError("test"),None]
        m.upgrade(self.base,self.session)
        record = json.loads(m.read(self.base,"engineering.quarantine"))
        self.assertEqual(record,dict(base=OLD,parent=OLD,merged=NEW,path=e.lab.POLICY))
        self.assertEqual(self.link.resolve(),self.current)
        self.assertFalse(m.read(self.base,"engineering.update"))
        self.candidate.return_value = "c"*40
        self.git.return_value = "e"*40
        m.upgrade(self.base,self.session)
        self.app["drain"].assert_called_once()
        self.git.side_effect = ["e"*40,"f"*40]
        self.assertFalse(e.quarantined(self.base.parent.parent,self.base,"c"*40))

    def test_rollback_requalifies_only_the_expected_previous_runtime(self):
        repair = dict(base=NEW,parent=NEW,merged=OLD,path="athena/operating_policy.py")
        with patch("athena.engineering.rollback_request",return_value=repair):
            with self.assertRaises(ValueError):
                m.upgrade(self.base,self.session)
            self.app["drain"].assert_not_called()
            (self.versions/"previous").symlink_to(self.target)
            self.git.side_effect = [NEW,repair["path"]]
            m.upgrade(self.base,self.session)
        self.candidate.assert_not_called()
        self.assertEqual(self.link.resolve(),self.target)
        self.assertEqual(m.read(self.base,"updates.failed"),OLD)
        self.assertEqual(json.loads(m.read(self.base,"engineering.quarantine")),repair)
        self.assertEqual(json.loads(m.read(self.base,"engineering.activation"))["revision"],NEW)
        self.assertEqual(m.status(self.base)["result"],"Rolled back and resumed")

    def test_schedule_only_one_child_and_opt_out_without_restart(self):
        with patch.object(subprocess, "Popen") as spawn, patch.object(m.time, "monotonic", return_value=1):
            self.scheduler.due = 0
            self.scheduler.tick()
            self.assertEqual(self.scheduler.due, 901)
            self.assertTrue(spawn.call_args.kwargs["start_new_session"])
            self.scheduler.due = 0
            spawn.return_value.poll.return_value = None
            self.scheduler.tick()
            spawn.return_value.poll.return_value = 0
            self.app["policy"](self.base, False)
            self.scheduler.tick()
            spawn.assert_called_once()
