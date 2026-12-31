"""Permanent side department. No engineering job acquires the director's write lock."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, suppress
import json
import os
from pathlib import Path
import secrets
import shutil
import sqlite3
import subprocess
import sys
import time
import traceback

from . import instrument
from . import engineering_diagnosis as diagnosis, engineering_history as history
from . import engineering_lab as lab, engineering_release as release
from . import intelligence, maintenance, updates, workspace as w

CACHE = "engineering.json"
DATABASE = "engineering.db"
PENDING = ("approved","published","merged","observing","rollback requested")
TERMINAL = ("verified","rolled back","deferred","held","superseded","inconclusive")
MIN_OBSERVATION = 900


def dashboard(base):
    try:
        data = json.loads(maintenance.read(base,CACHE) or "{}")
        if isinstance(data,dict) and data.get("updated"):
            if time.time()-data["updated"] > 900:
                data["status"] = "Last known state · engineering heartbeat overdue"
            return data
    except (ValueError, OSError, RecursionError):
        pass
    return dict(status="Waiting for a managed research session",phase="Standby")


def rollback_request(base,current):
    return revision_record(base,current,"rollback requested")


def revision_record(base,current,stage):
    from . import backend
    if backend.name(base)!="postgresql" and not (base/DATABASE).is_file():
        return
    selected=None
    with closing(intelligence.readonly(base,DATABASE)) as db:
        for row, in db.execute("SELECT record FROM jobs WHERE stage=? ORDER BY updated DESC,id",(stage,)):
            job = json.loads(row)
            if (job.get("merged")==current and updates.SHA.fullmatch(job["base"])
                    and job.get("approved")==job.get("head") and updates.SHA.fullmatch(job["head"])
                    and job["path"] in (lab.POLICY,*diagnosis._TARGETS)):
                runtime = job.get("runtime",job["base"])
                if updates.SHA.fullmatch(runtime):
                    candidate=dict(base=runtime,parent=job["base"],merged=current,path=job["path"])
                    if selected is not None and selected!=candidate:
                        raise ValueError("Conflicting engineering rollback authority")
                    selected=candidate
    return selected


def quarantined(root,base,sha):
    hold = json.loads(maintenance.read(base,"engineering.quarantine") or "{}")
    if not hold:
        return False
    if not updates.SHA.fullmatch(hold["merged"]) or hold["path"] not in (lab.POLICY,*diagnosis._TARGETS):
        raise ValueError("Invalid quarantine record")
    return (w.git(root,"rev-parse",sha+":"+hold["path"]) ==
            w.git(root,"rev-parse",hold["merged"]+":"+hold["path"]))


def journal(base):
    from . import backend, history_native, history_authority
    if backend.name(base)=="postgresql":
        return history_native.HistorySession(base)
    if history_authority.read(base)["phase"]!="legacy":
        raise ValueError("Legacy history is not authoritative")
    path = base/DATABASE
    if path.is_symlink():
        raise ValueError("Linked engineering history")
    db = sqlite3.connect(path,timeout=1)
    with db:
        db.execute("""CREATE TABLE IF NOT EXISTS jobs (
          id TEXT PRIMARY KEY, updated REAL, stage TEXT, record TEXT)""")
    return db


def records(db):
    return [json.loads(r[0]) for r in db.execute(
        "SELECT record FROM jobs ORDER BY updated DESC")]


def choose(analytics, prior, now):
    """One study at a time. Avoid repeatedly paying to investigate identical symptoms."""
    if sum(r["created"]>now-3600 for r in prior) >= 4:
        return
    for item in analytics["agenda"]:
        last = next((r for r in prior if r["key"]==item["key"]),None)
        if last:
            if last["stage"] not in TERMINAL:
                continue
            fresh = item["latest"] > last["updated"]
            retry = last["stage"]=="deferred" and last.get("retryable")
            if not fresh and not retry and last["stage"]!="rolled back" and (not item["open"] or last["stage"]=="verified"):
                continue
            delay = 300 if fresh else min(86400,900*2**min(6,last["attempt"]-1))
            if now-last["updated"] < delay:
                continue
        return item


def observe(base, record, now):
    """Only count exposure after the installed build began observation."""
    start = record["started"]
    kind = record["kind"]
    with closing(intelligence.readonly(base)) as db:
        faults = list(db.execute("""SELECT time,lab,kind FROM lessons WHERE time BETWEEN ? AND ? AND
            ((kind=? AND (lab=? OR ?)) OR lab='Director'
             OR (kind='Database contention' AND ?='Performance')) ORDER BY time""",
            (start,now,kind,record["lab"],kind in history.SHARED,kind)))
        trials = db.execute("""SELECT count(*) FROM trials WHERE state='done' AND started BETWEEN ? AND ?
                AND (lab=? OR ?)""",(start,now,record["lab"],kind!="Timeout")).fetchone()[0]
    readings = []
    try:
        with closing(intelligence.readonly(base,"instrument.db")) as db:
            for stamp,sample,parts in db.execute(
                    "SELECT time,sample,departments FROM measurements WHERE time BETWEEN ? AND ? ORDER BY time",(start,now)):
                sample = json.loads(sample)
                if stamp-sample["elapsed"] < start:
                    continue
                readings.append(sample)
                if kind=="HTTP disconnect" and any(
                        d["name"]=="HTTP disconnect" and d["errors"] for d in json.loads(parts)):
                    faults.append((stamp,"Dashboard",kind))
    except (sqlite3.Error,ValueError,OSError,KeyError):
        readings = []
    total = sum(x["transactions"] for x in readings)
    retries = sum(x["retries"] for x in readings)
    requests = sum(x["requests"] for x in readings)
    coverage = sum(x["elapsed"] for x in readings)
    elapsed = now-start
    metrics = dict(seconds=round(elapsed),trials=trials,transactions=total,retries=retries,
                   requests=requests,faults=len(faults),coverage=round(coverage))
    if len(faults)>=2 and max(x[0] for x in faults)-min(x[0] for x in faults)>60:
        return "rollback requested","Repeated incidents after activation.",metrics
    if elapsed>=MIN_OBSERVATION and coverage>=600:
        enough = requests>=32 if kind=="HTTP disconnect" else trials>=32
        if kind in ("Performance","Database contention"):
            enough = total>=500
            prior = record["before"]
            old_rate = prior.get("retries",0)/max(1,prior.get("transactions",0))
            if enough and old_rate and retries>=10 and retries/total>1.5*old_rate:
                return "rollback requested","Retry rate increased by more than half.",metrics
            if kind=="Performance":
                enough = enough and old_rate>0 and retries/total < old_rate
        if enough and not faults:
            return "verified","Exposure threshold passed without observed recurrence. Continue monitoring.",metrics
    if elapsed>=86400:
        return "inconclusive","Insufficient clean exposure to confirm recovery.",metrics
    return "observing","Watching for recurrence and performance loss.",metrics


class Department:
    def __init__(self,base,db,session):
        self.base,self.db,self.session = base,db,session
        self.root = base.parent.parent
        self.version = w.ROOT.name
        self.prior = records(db)
        self.analytics = history.analyze(base,self.prior)
        self.current = None

    def live(self):
        return (w.ROOT.parent==self.base/"versions" and updates.SHA.fullmatch(self.version)
                and self.session and self.session==maintenance.read(self.base,"dashboard.session")
                and maintenance.running(self.base) and maintenance.enabled(self.base)
                and not (self.base/"shutdown").exists() and shutil.disk_usage(self.base).free>=1024**3)

    def display(self, status="Monitoring research",phase="Watching"):
        visible = [{k:v for k,v in r.items() if k not in ("proof","before")}
                   for r in self.prior[:64]]
        data = dict(self.analytics,records=visible,updated=time.time(),status=status,phase=phase)
        maintenance.write(self.base,CACHE,json.dumps(data,allow_nan=False,separators=(",",":")))

    def mark(self,r,stage,detail,**values):
        now = time.time()
        if r.get("stage")!=stage or r.get("detail")!=detail:
            r["events"].append(dict(time=now,stage=stage,detail=detail))
        r.update(values,stage=stage,detail=detail,updated=now)
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO jobs VALUES(?,?,?,?)",
                            (r["id"],now,stage,json.dumps(r,allow_nan=False)))
        self.display(detail,stage)

    @instrument.measured("Engineering investigation")
    def investigate(self,item):
        r = self.current = dict(id=secrets.token_hex(8),base=self.version,key=item["key"],
            lab=item["lab"],kind=item["kind"],level=item["level"],attempt=item["attempts"]+1,
            created=time.time(),strategy_failed=False,before=self.analytics["telemetry"],pr=0,events=[],candidates=[])
        # After local recovery, a new candidate must replace exactly the
        # quarantined file on the remote tip while using the healthy baseline.
        hold = json.loads(maintenance.read(self.base,"engineering.quarantine") or "{}")
        if hold and hold["base"]==self.version and updates.SHA.fullmatch(hold["merged"]):
            r.update(runtime=self.version,base=hold["merged"])
        self.prior.insert(0,r)
        self.mark(r,"diagnosing",item["hypothesis"])
        trace = diagnosis.report(self.base,item)
        if trace.get("frames"):
            frame = trace["frames"][-1]
            self.mark(r,"diagnosing",f'{trace["error"]} in {frame["path"]} · {frame["function"]} line {frame["line"]}')
        self.mark(r,"reproducing","Comparing independent implementation strategies on isolated fixtures.")
        options = lab.propose(self.base,item)
        r["candidates"] = [{k:c.get(k) for k in ("strategy","diagnosis","score","baseline","qualified","variants")}
                            for c in options]
        if item.get("designers"):
            self.mark(r,"reproducing",f'{item["responses"]} of {item["designers"]} OMP design sessions returned valid choices.')
        if len({c["source"] for c in options})<2:
            return self.mark(r,"deferred","No supported reproduction with competing source designs. Retain the incident.")
        eligible = []
        for index,c in enumerate(options):
            if not c["qualified"] or c["strategy"] in item["avoided"]:
                r["candidates"][index]["reason"] = "No improvement or a previous unsuccessful approach."
                continue
            eligible.append((index,c))
        finalists = []
        if eligible:
            slots = min(len(eligible),item["level"])
            self.mark(r,"testing",f"Independent probes for {len(eligible)} designs with {slots} workers.")
            # Each probe owns its own fixtures. Preserve the ranked order of replies.
            with ThreadPoolExecutor(slots) as pool:
                checks = [(i,c,pool.submit(lab.independent,self.base,item,c)) for i,c in eligible]
                for index,c,future in checks:
                    proof = future.result()
                    r["candidates"][index].update(passed=proof["passed"],reason=proof["reason"])
                    if proof["passed"]:
                        finalists.append((index,c,proof))
        if not finalists:
            return self.mark(r,"deferred","No candidate passed the independent probes.")
        for index,c,proof in finalists:
            if not self.live():
                return self.mark(r,"deferred","Research session changed before staging.",retryable=True)
            if r.get("runtime") and c.get("path",lab.POLICY)!=hold["path"]:
                return self.mark(r,"deferred","First replace the quarantined implementation.")
            r.update(index=index,strategy=c["strategy"],path=c.get("path",lab.POLICY),proof=proof)
            self.mark(r,"building","Preparing an isolated branch for "+r["strategy"]+".")
            tree,head,branch = lab.build(self.base,r,c["source"])
            self.mark(r,"qualifying","Running the entire offline installer suite.",head=head,branch=branch)
            try:
                lab.suite(self.base,tree,head)
            except subprocess.CalledProcessError:
                r["candidates"][index].update(passed=False,rejected=True,reason="Regression suite failed.")
                self.mark(r,"rejected","Offline suite failed. Retain baseline.")
                lab.clean(self.base,r)
                continue
            self.mark(r,"reviewing","Fresh OMP session reviewing the exact committed change.")
            if not self.live():
                lab.clean(self.base,r)
                return self.mark(r,"deferred","Session ended before source review.",retryable=True)
            try:
                approved = lab.review(self.base,tree,r)
            except (RuntimeError,OSError,ValueError):
                lab.clean(self.base,r)
                return self.mark(r,"deferred","Independent OMP review unavailable. Publication withheld.",retryable=True)
            if not approved:
                r["candidates"][index].update(passed=False,rejected=True,reason="Reviewer withheld approval.")
                self.mark(r,"rejected","Independent review withheld approval.")
                lab.clean(self.base,r)
                continue
            self.mark(r,"approved","Independent source review passed.",approved=head)
            return self.publish(r)
        self.mark(r,"deferred","All finalists failed regression tests or source review.",strategy_failed=True)

    @instrument.measured("Engineering publication")
    def publish(self,r):
        if not self.live():
            return
        if self.version!=r.get("runtime",r["base"]):
            return self.mark(r,"superseded","Runtime changed before publication.")
        tree = lab.location(self.base,r)
        source = lab.blob(tree,r["head"],r["path"]).decode("utf8")
        if not lab.validate(r["kind"],r["path"],source):
            return self.mark(r,"held","Committed change is outside the approved repair language.")
        outcome = release.advance(self.root,tree,r["base"],r["head"],r["branch"],r["pr"],r["approved"])
        self.mark(r,**outcome)
        if outcome["stage"]=="held":
            lab.clean(self.base,r)
        if outcome["stage"]=="merged":
            maintenance.write(self.base,"engineering.update",r["merged"])
            lab.clean(self.base,r)

    def follow(self,r):
        if r["stage"] in ("approved","published"):
            if time.time()>=r.get("retry",0):
                self.publish(r)
            return
        if r["stage"]=="rollback requested" and self.version==r.get("runtime",r["base"]):
            return self.mark(r,"rolled back","Previous release restored. Reopen with a different strategy.")
        if r["stage"]=="merged" and self.version==r.get("runtime",r["base"]):
            if maintenance.read(self.base,"updates.failed")==r["merged"]:
                return self.mark(r,"rolled back","Managed startup failed. Previous release restored.")
            if time.time()-r["updated"]>86400:
                return self.mark(r,"held","Merged release did not activate within a day. Check CI and updater.")
            self.display("Awaiting successful main checks and activation.","merged")
            return
        if r["merged"]!=self.version:
            return self.mark(r,"superseded","A different revision is active. No attribution or rollback.")
        if r["stage"]=="merged":
            activation = json.loads(maintenance.read(self.base,"engineering.activation") or "{}")
            start = time.time()
            if activation.get("revision")==self.version and r["created"]<=activation["time"]<=start:
                start = activation["time"]
            return self.mark(r,"observing","Measuring exposure on the installed revision.",started=start)
        if r["stage"]=="observing":
            stage,detail,measurements = observe(self.base,r,time.time())
            self.mark(r,stage,detail,observation=measurements)
        if r["stage"]=="rollback requested":
            maintenance.write(self.base,"engineering.update",self.version)

    def tick(self):
        if not self.live():
            return
        now = time.time()
        for r in self.prior:
            if r["stage"] not in PENDING+TERMINAL:
                self.cleanup(r)
                self.mark(r,"deferred","Interrupted investigation. Preserve evidence and reassess.",
                          retryable=True,strategy_failed=False)
        order = ("rollback requested","observing","merged","approved","published")
        for r in sorted((j for j in self.prior if j["stage"] in PENDING),
                        key=lambda job:order.index(job["stage"])):
            if r["stage"] in PENDING:
                self.current = r
                try:
                    self.follow(r)
                except (OSError,RuntimeError,ValueError,subprocess.SubprocessError) as exc:
                    self.failed(exc)
                if (r["stage"] not in ("approved","published") or now-r["created"]<1800
                        or self.version!=r.get("runtime",r["base"])):
                    return
        item = choose(self.analytics,self.prior,now)
        if item:
            self.investigate(item)
        else:
            self.display()

    def cleanup(self,r):
        if r.get("head") and "index" in r:
            with suppress(OSError,RuntimeError,ValueError,subprocess.SubprocessError):
                lab.clean(self.base,r)

    def failed(self,exc):
        traceback.print_exc()
        detail = f"Engineering deferred · {type(exc).__name__}. See the private service log."
        if self.current:
            r = self.current
            if r["stage"] not in PENDING+TERMINAL:
                self.cleanup(r)
                self.mark(r,"deferred",detail,retryable=True)
            else:
                self.mark(r,r["stage"],detail,retry=time.time()+300)
        else:
            self.display(detail,"deferred")


def main(session):
    base = w.home()
    os.nice(10)
    with w.exclusive(base,"engineering"),closing(journal(base)) as db:
        dept = Department(base,db,session)
        try:
            dept.tick()
        except Exception as exc:
            dept.failed(exc)


if __name__=="__main__":
    main(sys.argv[1])
