"""Opt-in offline rehearsal. Run PYTHONPATH=. python3 -B -S tests/stress_engineering.py.

Git, model responses, the remote release and activation use fixtures. Exercise
real competing designs, holdouts, a candidate unit suite, persistent state,
parallel research, publication rendering and post-install recurrence detection.
"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import difflib
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event
import time
from unittest.mock import patch

from athena import advisory, engineering, engineering_forge as forge, engineering_lab as lab
from athena import engineering_release as release, intelligence, ledger, maintenance, pages, workspace
import stress_intelligence as load

HEAD, MERGED = "b"*40, "c"*40
SESSION = "disposable"
ROOT = Path(__file__).resolve().parents[1]


def symptoms(db, ages):
    with db:
        db.executemany("""INSERT INTO lessons VALUES(?,'Director','','Database contention',
                       'fixture only','open',NULL)""", [(time.time()-age,) for age in ages])


class Offline:
    """No Git state, model credentials or remote services are required."""
    def __init__(self, base):
        self.base = base
        self.started, self.publishing, self.overlap = Event(), Event(), Event()
        self.designers = self.reviewers = self.releases = 0
        self.denied = []

    def audit(self, name, args):
        if ((name=="socket.connect" and args[1][0]!="127.0.0.1")
                or (name=="subprocess.Popen" and args[0]!=sys.executable)):
            self.denied.append(name)
            raise AssertionError("Non-local transport in offline rehearsal")

    def local_send(self, db, base):
        self.publishing.set()
        assert self.started.wait(15)
        return load.local_send(db,base)

    def model(self, args, folder, seconds, prompt):
        assert args[0]=="omp" and "--no-tools" in args and "--no-session" in args
        if "verdict" in prompt:
            assert HEAD in prompt and "Holdout improved" in prompt
            self.reviewers += 1
            return json.dumps(dict(head=HEAD,verdict="approve",risks=[],
                rationale="Offline fixture simulating independent review for a synthetic release."))
        self.designers += 1
        if self.designers == 1:
            # Fast engineering and slow publication can otherwise consume the
            # entire initial queue before the engineering observation starts.
            # Enqueue real fresh work *inside* the design window; require a
            # real committed result before the simulated model returns.
            with closing(ledger.connect(self.base)) as db:
                with db:
                    keys=[ledger.propose(db,"LAB-001",load.research.sweep(64,k),None,
                                         "Engineering overlap witness",100) for k in range(112,128)]
                keys=[k for k in keys if k]
                assert keys,"No fresh overlap witness cases"
                until=time.monotonic()+20
                while time.monotonic()<until:
                    if any(db.execute("SELECT state FROM trials WHERE id=?",(k,)).fetchone()[0]=="done" for k in keys):
                        self.overlap.set()
                        break
                    time.sleep(.05)
                assert self.overlap.is_set(),"No witness completed while engineering active"
        return json.dumps(dict(strategies=["linear","staged"]))

    def build(self, base, record, source):
        assert forge.validate(record["kind"],source)
        self.source = source
        tree = lab.location(base,record)
        shutil.copytree(ROOT/"athena",tree/"athena")
        (tree/lab.POLICY).write_text(source)
        (tree/"tests").mkdir()
        shutil.copy2(ROOT/"tests/test_engineering_forge.py",tree/"tests")
        return tree,HEAD,lab.branch_for(record)

    def suite(self, base, tree, head):
        assert head==HEAD and (tree/lab.POLICY).read_text()==self.source
        subprocess.run([sys.executable,"-B","-S","-m","unittest","discover","-s","tests"],
                       cwd=tree,check=True,timeout=35,env={"TMPDIR":str(base),"LC_ALL":"C.UTF-8"})

    def git(self, tree, *args):
        if args[0]=="diff":
            return "".join(difflib.unified_diff(forge.installed().splitlines(True),
                                               self.source.splitlines(True)))
        if args[0]=="show" and args[1]==load.PIN+":"+lab.POLICY:
            return forge.installed().strip()
        raise AssertionError("Unplanned Git call")

    def blob(self, tree, head, path):
        assert head==HEAD and path==lab.POLICY
        data = (tree/path).read_bytes()
        assert data==self.source.encode()
        return data

    def publish(self, root, tree, base, head, branch, pr, approved):
        assert base==load.PIN and head==approved==HEAD and self.reviewers==1
        assert (tree/lab.POLICY).read_text()==self.source
        self.releases += 1
        return dict(stage="merged",detail="Offline merge fixture",pr=1,merged=MERGED)


def investigation(base, offline):
    assert offline.publishing.wait(20)
    with closing(ledger.connect(base)) as db:
        count = "SELECT count(*) FROM trials WHERE state='done'"
        start = db.execute(count).fetchone()[0]
        offline.started.set()
        with closing(engineering.journal(base)) as journal:
            dept = engineering.Department(base,journal,SESSION)
            dept.tick()
            job, = engineering.records(journal)
            assert job["stage"]=="merged" and job["level"]==3, job
            assert job["proof"]["before"]["missed"] > job["proof"]["after"]["missed"]
            assert len(job["candidates"])>=3 and offline.designers==3 and offline.releases==1
            assert maintenance.read(base,"engineering.update")==MERGED
            assert "testing" in [e["stage"] for e in job["events"]]
            during = db.execute(count).fetchone()[0]-start
            assert during>0, "No independent science progress during engineering"

        # Restart the journal reader between transitions. Simulate a 90-second
        # observation window to avoid adding a minute to a quick rehearsal.
        with patch.object(workspace,"ROOT",base/"versions"/MERGED):
            with closing(engineering.journal(base)) as journal:
                dept = engineering.Department(base,journal,SESSION)
                dept.tick()
                job, = engineering.records(journal)
                assert job["stage"]=="observing"
                dept.mark(job,"observing",job["detail"],started=time.time()-90)
            symptoms(db,(78,2))
            with closing(engineering.journal(base)) as journal:
                engineering.Department(base,journal,SESSION).tick()
                job, = engineering.records(journal)
                assert job["stage"]=="rollback requested" and job["observation"]["faults"]>=2
            assert engineering.rollback_request(base,MERGED)==dict(base=load.PIN,parent=load.PIN,merged=MERGED,path=lab.POLICY)
            assert not engineering.rollback_request(base,load.PIN)
            assert intelligence.dashboard(base)["engineering"]["phase"]=="rollback requested"
        with closing(engineering.journal(base)) as journal:
            engineering.Department(base,journal,SESSION).tick()
            job, = engineering.records(journal)
            assert job["stage"]=="rolled back"
            next_item = engineering.Department(base,journal,SESSION).analytics["agenda"][0]
            assert job["strategy"] in next_item["avoided"]
        print(json.dumps(dict(during=during,strategy=job["strategy"],proof=job["proof"],
                              stages=[e["stage"] for e in job["events"]])))


def run(base):
    offline = Offline(base)
    sys.addaudithook(offline.audit)
    maintenance.write(base,"dashboard.session",SESSION)
    with (closing(ledger.initialize(base)) as db,
          patch.dict(os.environ,ATHENA_PAGES="off"),
          patch.object(workspace,"ROOT",base/"versions"/load.PIN),
          patch.object(workspace,"prepare",return_value=(base,load.PIN)),
          patch.object(workspace,"check_tree",return_value=load.PIN),
          patch.object(workspace,"git",side_effect=offline.git),
          patch.object(workspace,"command",side_effect=AssertionError("Offline only")) as command,
          patch.object(pages,"send",side_effect=offline.local_send),
          patch.object(advisory,"_run",side_effect=offline.model),
          patch.object(lab,"build",side_effect=offline.build),
          patch.object(lab,"suite",side_effect=offline.suite),
          patch.object(lab,"blob",side_effect=offline.blob),
          patch.object(lab,"clean"),
          patch.object(release,"advance",side_effect=offline.publish)):
        load.seed(base,db)
        symptoms(db,(630,510,390,270,150))
        completed = "SELECT id,digest FROM trials WHERE state='done'"
        revisions = "SELECT lab,revision FROM labs WHERE revision!=''"
        history,pins = dict(db.execute(completed)),dict(db.execute(revisions))
        assert len(history)==load.HISTORY and pins
        with ThreadPoolExecutor(1) as pool:
            pending = pool.submit(investigation,base,offline)
            load.activity(base,db,until_complete=offline.overlap.is_set)
            pending.result(timeout=50)
        after = dict(db.execute(completed))
        assert len(after)>len(history) and history.items()<=after.items()
        for key, result in db.execute("SELECT id,result FROM trials WHERE state='done'"):
            assert sha256(result.encode()).hexdigest()==after[key]
        assert pins.items()<=dict(db.execute(revisions)).items()
        assert db.execute("PRAGMA integrity_check").fetchone()[0]=="ok"
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
        assert not offline.denied
        command.assert_not_called()
        print("PASS",len(history),"retained,",len(after)-len(history),"new, rollback request verified")


if __name__=="__main__":
    if sys.argv[1:]==["--child"]:
        with TemporaryDirectory() as tmp:
            run(Path(tmp))
    else:
        with TemporaryDirectory() as tmp:
            subprocess.run([sys.executable,"-B","-S",__file__,"--child"],timeout=160,
                           check=True,env=dict(os.environ,TMPDIR=tmp))
