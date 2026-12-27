"""Resource experiments never substitute a timing result for qualification."""
from contextlib import closing
from pathlib import Path
import json
import os
import runpy
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from athena import ledger, maintenance, qualification_study as q, workspace


REV = "a"*40


def report(seconds=50, workers=4, storage="disk", passed=True):
    return dict(revision=REV, elapsed=seconds, workers=workers, storage=storage,
                passed=passed,expected=2,tests=[
                    dict(id="test_a",outcome="passed",wall=seconds,cpu=1,read_bytes=0,write_bytes=4096),
                    dict(id="test_b",outcome="skipped",wall=0,cpu=0,read_bytes=0,write_bytes=0)])


class QualificationStudies(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.history = self.base/"qualification-history"
        self.history.mkdir()

    def arms(self):
        return [dict(arm=k,exit=0,report=report(seconds=duration,storage=storage))
                for k,duration,storage in (("A",50,"disk"),("B",20,"ram"),("B",22,"ram"),("A",48,"disk"))]

    def test_matched_pairs_and_all_test_outcomes_required(self):
        experiment = self.arms()
        self.assertTrue(q.compare(experiment)["adopted"])
        self.assertFalse(q.compare(experiment[:3])["adopted"])
        experiment[-1]["exit"]=1
        self.assertFalse(q.compare(experiment)["adopted"])
        for mutation in ("outcome","missing","duplicate","revision","failure","slow","same"):
            experiment = self.arms()
            target = experiment[1]["report"]
            if mutation=="outcome":
                target["tests"][1]["outcome"]="passed"
            if mutation=="missing":
                target["tests"].pop()
            if mutation=="duplicate":
                target["tests"][1]["id"]="test_a"
            if mutation=="revision":
                target["revision"]="b"*40
            if mutation=="failure":
                target["passed"]=False
            if mutation=="slow":
                target["elapsed"]=48
            if mutation=="same":
                target["storage"]="disk"
            self.assertFalse(q.compare(experiment)["adopted"],mutation)

    def test_history_and_cooldown(self):
        self.assertTrue(q.due(self.base,REV,100000))
        self.history.joinpath("install-99000000000000-z.json").write_text(json.dumps(report()))
        self.assertTrue(q.due(self.base,REV,100000))
        self.history.joinpath("study-99999000000000.json").write_text(json.dumps(dict(revision=REV)))
        self.assertFalse(q.due(self.base,REV,100000))
        data = q.dashboard(self.base)
        self.assertEqual(data["slow"][0]["id"],"test_a")
        self.assertEqual(data["installs"][0]["elapsed"],50)
        self.assertEqual(len(data["studies"]),1)

    def test_mfe_lead_only_for_new_supported_evidence_and_real_slow_disk_install(self):
        from athena import memory_research
        lead=dict(topic="ram-fixtures",revision=REV,evidence_id="study-123")
        install=self.history/"install-99000000000000-z.json"
        with patch.object(memory_research,"evidence",return_value=[lead]):
            self.assertIsNone(q.mfe_lead(self.base,REV,""))
            install.write_text(json.dumps(report(seconds=50,storage="disk")))
            self.assertEqual(q.mfe_lead(self.base,REV,""),"study-123")
            self.assertIsNone(q.mfe_lead(self.base,REV,"disk"))
            self.assertIsNone(q.mfe_lead(self.base,REV,"ram"))
            self.history.joinpath("study-99999000000000.json").write_text(json.dumps(dict(mfe_evidence="study-123")))
            self.assertIsNone(q.mfe_lead(self.base,REV,""))
            self.history.joinpath("study-99999000000000.json").unlink()
            for data in (report(seconds=2),report(storage="ram"),report(passed=False)):
                install.write_text(json.dumps(data))
                self.assertIsNone(q.mfe_lead(self.base,REV,""))

    def test_mfe_prioritises_full_storage_qualification_not_policy_override(self):
        base=self.base
        source=base/"versions"/REV
        for name in ("athena","tests","docs/athena-library"):
            (source/name).mkdir(parents=True)
        (source/"athena-install").touch()
        self.history.joinpath("study-99999000000000.json").write_text(json.dumps(dict(axis="storage")))
        modes=[]
        def run(args,**kwargs):
            mode=kwargs["env"]["ATHENA_QUALIFICATION_TMPFS"]
            modes.append(mode)
            # Candidate has changed one test outcome: no policy adoption.
            data=report(seconds=50 if mode=="disk" else 5,storage="disk" if mode=="disk" else "ram")
            if mode=="auto":data["tests"][0]["outcome"]="skipped"
            Path(kwargs["env"]["ATHENA_QUALIFICATION_REPORT"]).write_text(json.dumps(data))
            return subprocess.CompletedProcess(args,0)
        with patch.object(workspace,"ROOT",source),patch.object(q,"live",return_value=True), \
                patch.object(q,"due",return_value=True),patch.object(q.qualification,"workers",return_value=8), \
                patch.dict(os.environ,{"ATHENA_QUALIFICATION_TMPFS":"","ATHENA_QUALIFICATION_WORKERS":""}), \
                patch.object(q,"mfe_lead",return_value="study-123"),patch.object(subprocess,"run",side_effect=run):
            q.study(base,"fixture")
        self.assertEqual(modes,["disk","auto","auto","disk"])
        self.assertFalse(q.policy(base))
        self.assertTrue(any(r.get("mfe_evidence")=="study-123" for r in q.history(base,"study")))

    def test_real_study_loop_rejects_failed_final_run_and_adopts_only_valid_abba(self):
        base = self.base
        source = base/"versions"/REV
        for name in ("athena","tests","docs/athena-library"):
            (source/name).mkdir(parents=True)
        (source/"athena-install").touch()
        env = {"ATHENA_QUALIFICATION_TMPFS":"", "ATHENA_QUALIFICATION_WORKERS":""}
        with patch.object(workspace,"ROOT",source),patch.object(q,"live",return_value=True), \
                patch.object(q,"due",return_value=True),patch.object(q.qualification,"workers",return_value=8), \
                patch.dict(os.environ,env):
            for fail in (True,False):
                for path in self.history.glob("study-*.json"):
                    path.unlink()
                count = 0
                def run(args,**kwargs):
                    nonlocal count
                    mode = kwargs["env"]["ATHENA_QUALIFICATION_TMPFS"]
                    data = report(seconds=50 if mode=="auto" else 20,storage="ram" if mode=="auto" else "disk")
                    Path(kwargs["env"]["ATHENA_QUALIFICATION_REPORT"]).write_text(json.dumps(data))
                    count += 1
                    return subprocess.CompletedProcess(args,1 if fail and count==4 else 0)
                with patch.object(subprocess,"run",side_effect=run):
                    q.study(base,"fixture")
                self.assertEqual(count,4)
                self.assertEqual(bool(q.policy(base)),not fail)
                self.assertEqual(q.history(base,"study")[0]["decision"]["adopted"],not fail)

    def test_launcher_history_survives_failed_checks_and_never_enters_stage(self):
        app = runpy.run_path(str(Path(__file__).resolve().parents[1]/"athena-install"))
        root = self.base
        versions = root/".runtime"/"athena"/"versions"
        versions.mkdir(parents=True)
        stage = versions/"scratch"/REV
        stage.mkdir(parents=True)
        def run(args,**kwargs):
            env = kwargs["env"]
            path = Path(env["ATHENA_QUALIFICATION_REPORT"])
            self.assertFalse(path.is_relative_to(stage))
            self.assertEqual(env["ATHENA_QUALIFICATION_TMPFS"],"auto")
            path.write_text(json.dumps(report(passed=False)))
            raise subprocess.CalledProcessError(1,args)
        with patch.dict(app["qualify_stage"].__globals__,ENV={}), patch.object(subprocess,"run",side_effect=run):
            with self.assertRaises(subprocess.CalledProcessError):
                app["qualify_stage"](root,versions,stage,["athena.qualification"])
        self.assertFalse(q.history(versions.parent,"install")[0]["passed"])
        self.assertFalse(list(stage.iterdir()))

    def test_scheduler_independent_of_director_and_update_lock(self):
        base = self.base
        with closing(ledger.initialize(base)) as db:
            ledger.control(db,{"mode":"running"})
        sched = maintenance.Scheduler(base)
        with patch.object(workspace,"ROOT",base/"versions"/REV), patch.object(maintenance.subprocess,"Popen") as spawn:
            sched.qualification_tick()
            self.assertEqual(spawn.call_args.args[0][-2:],["athena.qualification_study",sched.session])
            sched.qualification_due=0
            spawn.return_value.poll.return_value=None
            sched.qualification_tick()
            spawn.assert_called_once()
            spawn.return_value.poll.return_value=0
            with workspace.exclusive(base,"updater"):
                sched.qualification_tick()
            spawn.assert_called_once()
