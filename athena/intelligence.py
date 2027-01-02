"""Private observer, isolated from scientific writes. Only the director can apply a choice."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import os
import re
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import traceback

from . import experiment, instrument, maintenance, pages, reflection, research, resilience, workspace as w

LAB = "ATHENA-META"
PERIOD = 10
WORKER = Path(__file__).with_name("intelligence_worker.py")
MIB = 1024 ** 2
CACHE = "intelligence.json"


def readonly(base, name="director.db"):
    if name=="director.db":
        from . import ledger
        db=ledger.connect(base,read_only=True,timeout=.25)
        db.execute("BEGIN")
        return db
    from . import backend, history_native, history_authority
    if backend.name(base)=="postgresql":
        db=history_native.HistorySession(base,read_only=True,timeout=.25)
        try:
            db.raw.execute("BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY")
        except BaseException:
            db.close()
            raise
        return db
    if history_authority.read(base)["phase"]!="legacy":
        raise ValueError("Legacy history is not authoritative")
    path = base / name
    if path.is_symlink():
        raise ValueError("Linked state")
    db = sqlite3.connect(path.absolute().as_uri()+"?mode=ro", uri=True, timeout=.25)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA query_only=ON")
    db.execute("BEGIN")
    return db


def _load(base):
    try:
        data = json.loads(maintenance.read(base, CACHE) or "{}")
        if isinstance(data, dict) and data.get("format") == 1:
            return data
    except (OSError, ValueError, RecursionError):
        pass
    return {}


def directions(history, old, now, generation):
    """A dormant branch must stay empty across observations. Preserve transitions."""
    state = old.get("directions", {})
    log = old.get("closures", [])
    counts = old.get("counts", {})
    for item in history["directions"]:
        lab = item["lab"]
        if lab == "METHODS":
            continue
        row = state.setdefault(lab, {})
        total = counts.setdefault(lab, {"Dead end": 0, "Revived": 0})
        def mark(kind, detail):
            log.insert(0, dict(lab=lab, trial=item["terminal"], time=now, kind=kind, detail=detail))
            total[kind] = total.get(kind, 0)+1
        progress = item["queued"] or item["running"] or item["done"] > row.get("done", item["done"])
        if progress and row.get("closed"):
            mark("Revived", "New work appeared after the direction ran out of follow-ups.")
            row.clear()
        if not item["enabled"] or item["paused"] or item["blocked"] or item["failed"] or progress:
            row.pop("since", None)
        elif now-row.setdefault("since", now) >= 60 and not row.get("closed"):
            mark("Dead end", "Enabled branch ran out of queued and running follow-ups for at least a minute.")
            row.update(closed=True, method=generation)
        if row.get("closed") and generation > row.get("method", 0):
            mark("Reconsidered", "A new detector is revisiting the evidence.")
            row["method"] = generation
        row["done"] = item["done"]
    for lab in history["labs"]:
        tally = counts.get(lab["lab"], {})
        lab.update(dead_ends=tally.get("Dead end", 0), revived=tally.get("Revived", 0))
    history["totals"].update(dead_ends=sum(x["Dead end"] for x in counts.values()),
                             revived=sum(x["Revived"] for x in counts.values()))
    history["closures"] = log[:48]
    return dict(closures=log[:256], counts=counts, directions=state, since=old.get("since", now))


def analyze(base, previous, *, progress=lambda *args: None):
    """Run only in the disposable worker. Tie every recommendation to one consistent snapshot."""
    from . import deep_dive, institution, meta, phase_knowledge, next_phase
    now = time.time()
    institutional=previous.get("institutional",{})
    refresh=(not isinstance(institutional,dict) or not isinstance(institutional.get("generated"),(int,float))
             or not 0<=now-institutional["generated"]<300)
    if refresh:
        # Git observations and worktree checks can be slow. Do not hold a
        # SQLite read transaction while inspecting immutable Git objects.
        progress("source inventory")
        captured=phase_knowledge._read_sources(w.ROOT)
        progress("branch pins")
        pins=next_phase.inspect_pins(base)
        progress("technical evidence")
        institutional=dict(generated=now,pins=pins,evidence=next_phase.evidence(base,
            {k:v["pin"] if v["status"]=="Pinned" else None for k,v in pins.items()}))
    progress("historical decisions")
    tracked_questions=deep_dive.tracked_questions(base)
    progress("read snapshot")
    with closing(readonly(base)) as db:
        epoch = experiment.epoch(db)
        observations, analytics_metrics = [], {}
        history = institution.report(db, tracked_questions=tracked_questions,
                                     observations=observations, progress=progress,
                                     analytics_base=base if hasattr(db,"stream") else None,
                                     analytics_metrics=analytics_metrics)
        progress("direction transitions")
        generation = db.execute("SELECT coalesce(max(generation),0) FROM extraction_methods").fetchone()[0]
        transitions = directions(history, previous.get("tracked", {}), now, generation)
        history["notes"].append("Dead ends and revivals count observed queue transitions only, since META began tracking.")
        history["tracked_since"] = transitions["since"]
        progress("policy evaluation")
        study = meta.study(db, dict(previous.get("meta", {}), _closures=transitions["closures"]),
                           observations=observations)
        del observations
        progress("prospective comparison")
        comparison, admissions = experiment.report(db, study)
        closed = [d["lab"] for d in history["directions"]
                  if transitions["directions"].get(d["lab"],{}).get("closed") and d["enabled"]
                  and not (d["paused"] or d["blocked"] or d["failed"] or d["queued"] or d["running"])]
        progress("counterexample search")
        reopen = experiment.revisit(db, closed)
        moves = previous.get("decisions", [])
        signature = (comparison["run"], comparison["state"])
        if not moves or (moves[0]["run"], moves[0]["state"]) != signature:
            moves.insert(0, dict(run=signature[0], state=signature[1], time=now, reason=comparison["reason"]))
        comparison["previous"] = moves[1:13]
        # Source reconciliation and method sampling are coalesced in the existing
        # disposable low-priority observer, not on HTTP requests or the director.
        if refresh:
            progress("institutional inventory")
            institutional["inventory"]=phase_knowledge.inventory(base,db,captured=captured)
            progress("method sample")
            institutional["methods"]=phase_knowledge.method_sample(db)
        progress("scorecard")
        productivity=phase_knowledge.scorecard(history,institutional.get("evidence",[]),methods=institutional.get("methods"),observation_time=now)
        return dict(format=1, generated=now, history=history, meta=study, tracked=transitions,
                    experiment=comparison, decisions=moves[:24], admissions=admissions, epoch=epoch, reopen=reopen,
                    institutional=institutional,productivity=productivity,analytics=analytics_metrics)


def _health(db, base):
    mode, slots = db.execute("SELECT mode,slots FROM director").fetchone()
    active = w.active(base)
    state = ("Paused" if mode == "paused" else "Draining" if mode == "stopped" and active else
             "Stopped" if mode == "stopped" else "Running" if active else "Interrupted")
    from . import pg_counts
    counts = pg_counts.trial_state_totals(db)
    used = db.execute("SELECT coalesce(sum(allocated),0) FROM trials WHERE state='running'").fetchone()[0]
    from . import work_queue, trial_review
    technical = work_queue.summary(db,details=False)
    review = trial_review.status(db,director_active=active)
    used += technical.get("slots",0)+review["running"]
    counts["running"] = counts.get("running",0)+review["running"]
    for key in ("queued","running","done","failed"):
        counts[key] = counts.get(key,0)+technical.get(key,0)
    lessons = reflection.report(db)
    version = db.execute("SELECT max(version) FROM policies").fetchone()[0]
    runs = [dict(r) for r in db.execute("""SELECT time,trigger,decision,reason,version
                FROM improvements ORDER BY rowid DESC LIMIT 10""")]
    for run in runs:
        if run["decision"] == "blocked":
            run["reason"] = "Study blocked. See the private service log."
    try:
        update = maintenance.status(base)
    except (OSError, ValueError):
        update = dict(result="Unavailable")
    try:
        branch = w.assigned_branch(base, LAB)
    except (OSError, ValueError):
        branch = "Unverified"
    sample_row=db.execute("SELECT sample FROM research_supervision WHERE revision=?",(w.ROOT.name,)).fetchone() if work_queue.available(db) else None
    sample=json.loads(sample_row[0]) if sample_row else {}
    fresh=0<=time.time()-sample.get("time",0)<20
    from . import backend
    return dict(active=active, mode=mode, state=state, slots=slots,backend=backend.name(base),
                busy=sample.get("worker_slots",used) if active and fresh else 0,
                workers=sample.get("worker_count",counts.get("running",0)) if active and fresh else 0,
                execution_sample_fresh=bool(active and fresh),
                projection_slots=sample.get("awaiting_commit_slots",0) if active and fresh else None,
                durable_claim_slots=sample.get("durable_claim_slots",used) if active and fresh else None,
                discovery=technical.get("discovery",{}), meta_review=review,
                outstanding=0 if active else counts.get("running",0),
                failed=counts.get("failed",0), queued=counts.get("queued",0), done=counts.get("done",0),
                incidents=lessons["incidents"], recovered=lessons["recovered"], open=lessons["open"],
                latest=[{k:r[k] for k in ("time","kind","lab","status")} for r in lessons["lessons"]],
                repairs=reflection.priorities(db), publication=pages.status(db,base), updates=update,
                version=w.ROOT.name if w.ROOT.parent.name=="versions" else "Development checkout",
                branch=branch, improvements=dict(version=version,runs=runs))


def _metrics(base):
    cpu = sum(os.times()[:4])
    try:
        rss = int(Path("/proc/self/statm").read_text().split()[1])*os.sysconf("SC_PAGE_SIZE")/MIB
        io = dict(x.split(": ") for x in Path("/proc/self/io").read_text().splitlines())
        return cpu, round(rss,2), int(io["read_bytes"]), int(io["write_bytes"])
    except (OSError, KeyError, ValueError, IndexError):
        return cpu, None, None, None


def _store(base, sample, departments, events, scan):
    from . import backend, history_native, history_authority
    if backend.name(base)=="postgresql":
        return history_native.store(base,sample,departments,events,scan)
    if history_authority.read(base)["phase"]!="legacy":
        raise ValueError("Legacy history is not authoritative")
    path = base/"instrument.db"
    if path.is_symlink():
        raise ValueError("Linked telemetry")
    now = sample["time"]
    with closing(sqlite3.connect(path,timeout=1)) as db, db:
        if db.execute("PRAGMA journal_mode").fetchone()[0]!="wal":
            db.execute("PRAGMA journal_mode=WAL")
        db.executescript("""
            CREATE TABLE IF NOT EXISTS measurements(time REAL, sample TEXT, departments TEXT);
            CREATE TABLE IF NOT EXISTS notices(time REAL, kind TEXT, detail TEXT);
            CREATE TABLE IF NOT EXISTS scans(time REAL, ms REAL, cpuMs REAL, bytes INTEGER);
            CREATE TABLE IF NOT EXISTS daily(time INTEGER PRIMARY KEY, jobs INTEGER, retries INTEGER,
                                           errors INTEGER, transactions INTEGER, samples INTEGER);
        """)
        db.execute("INSERT INTO measurements VALUES(?,?,?)",(now,json.dumps(sample),json.dumps(departments)))
        db.execute("""INSERT INTO daily VALUES(?,?,?,?,?,1) ON CONFLICT(time) DO UPDATE SET
            jobs=jobs+excluded.jobs,retries=retries+excluded.retries,errors=errors+excluded.errors,
            transactions=transactions+excluded.transactions,samples=samples+1""",
            (int(now//86400)*86400,sample["jobs"],sample["retries"],sample["errors"],sample["transactions"]))
        db.executemany("INSERT INTO notices VALUES(?,?,?)", events)
        if scan:
            db.execute("INSERT INTO scans VALUES(?,?,?,?)",scan)
        for table,n in (("measurements",8640),("notices",2048),("scans",2048),("daily",3660)):
            db.execute(f"DELETE FROM {table} WHERE rowid <= (SELECT rowid FROM {table} ORDER BY rowid DESC LIMIT 1 OFFSET {n})")


def dashboard(base):
    from . import engineering, qualification_study, research_department, knowledge_learning, operation_telemetry, performance_cycle
    saved = _load(base)
    with closing(readonly(base)) as db:
        health = _health(db,base)
    data = dict(samples=[],departments=[],scans=[],events=[],daily=[],period=PERIOD,admissions=saved.get("admissions",[]))
    try:
        with closing(readonly(base, "instrument.db")) as db:
            rows = db.execute("SELECT sample, departments FROM measurements ORDER BY rowid DESC LIMIT 180").fetchall()
            data["samples"] = [json.loads(x[0]) for x in reversed(rows)]
            if rows:
                data["period"] = data["samples"][-1]["period"]
                data["departments"] = json.loads(rows[0][1])
            data["events"] = [dict(r) for r in db.execute("SELECT * FROM notices ORDER BY rowid DESC LIMIT 30")]
            data["daily"] = [dict(r) for r in db.execute("SELECT * FROM daily ORDER BY time DESC LIMIT 90")][::-1]
            data["scans"] = [dict(r) for r in db.execute("SELECT * FROM scans ORDER BY rowid DESC LIMIT 60")][::-1]
    except (OSError, sqlite3.Error, ValueError, KeyError):
        pass
    data["operations"] = operation_telemetry.history(base)
    data["performance_cycle"] = performance_cycle.observations(data["operations"])
    data["performance_cycle"]["department_priorities"] = performance_cycle.department_priorities(data["departments"])
    sample = data["samples"][-1] if data["samples"] else {}
    stale = time.time()-sample.get("time",0) > 3*data["period"]+10
    health["metaStatus"] = (health["state"] if health["state"] != "Running" else
                            "Awaiting heartbeat" if stale else sample.get("status", "Starting"))
    return dict(generated=saved.get("generated"),history=saved.get("history",{}),meta=saved.get("meta",{}),
                analysis_stages_ms=saved.get("analysis_stages_ms",{}), analytics=saved.get("analytics",{}),
                experiment=saved.get("experiment",{}),institutional=saved.get("institutional",{}).get("inventory",{}),
                productivity=saved.get("productivity",{}),learning=knowledge_learning.dashboard(base),health=health,telemetry=data,engineering=engineering.dashboard(base),
                qualification=qualification_study.dashboard(base),research_department=research_department.dashboard(base,saved.get("institutional",{}).get("pins")))


def prepare(base):
    tree, revision = w.prepare(base, LAB)
    pin = maintenance.read(base, "meta.revision")
    if pin and pin != revision:
        raise ValueError("META branch changed")
    if not pin:
        maintenance.write(base,"meta.revision",revision)
    return tree, revision


def _last_stage(stderr):
    """Accept only the worker's fixed diagnostic format. Never include raw packets."""
    for line in reversed((stderr or b"").splitlines()):
        if re.fullmatch(rb"META stage [a-z ]{1,48}(?: [0-9]{1,18} rows)? at [0-9]{1,12}ms", line):
            return line.decode("ascii")
    return "META worker startup"


def _run(base, tree, revision, stop=None):
    if tree and w.check_tree(tree, LAB) != revision:
        raise ValueError("META revision changed")
    old = _load(base)
    payload = {key:old[key] for key in ("meta","tracked","decisions","institutional") if key in old}
    from . import backend
    limit=120
    if backend.name(base)=="postgresql":
        # Large historical packet scans are intentionally isolated and low
        # priority. Use a bounded size-derived time allowance, retaining the
        # worker's address-space limit and rapid stop polling.
        with closing(readonly(base)) as db:
            mib=db.database_size()
        limit=min(1800,max(120,120+mib*.5))
    start = time.monotonic()
    # Drain both pipes without making a managed update wait for a corpus pass.
    with subprocess.Popen([sys.executable,"-I","-B","-S",str(WORKER),str(base.absolute())],
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
            env={"LC_ALL":"C.UTF-8","MALLOC_ARENA_MAX":"2"},cwd=tree or base) as process:
        message = json.dumps(payload).encode()
        try:
            while True:
                if stop and stop.is_set():
                    raise InterruptedError("Observer stopping")
                try:
                    output, errors = process.communicate(input=message, timeout=.4)
                    break
                except subprocess.TimeoutExpired as poll:
                    message = None
                    if time.monotonic()-start >= limit:
                        raise TimeoutError(f"META analysis exceeded its {limit:.0f}s corpus budget. "
                                           f"Last progress: {_last_stage(poll.stderr)}") from None
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate()
        if process.returncode:
            raise RuntimeError(errors.decode("utf8","replace") or "No analysis returned")
    if tree and w.check_tree(tree, LAB) != revision:
        raise ValueError("META revision changed")
    report = json.loads(output)
    for name, ms in report.get("analysis_stages_ms", {}).items():
        instrument.emit("META "+name, ms/1000)
    return report, (time.time(),round((time.monotonic()-start)*1000),report["cpuMs"],len(output))


class Observer:
    """Coalesce expensive analyses. The director only polls setup and reads immutable plans."""
    def __init__(self,base,enabled=True):
        self.base = base
        self.enabled = enabled
        self.stop = threading.Event()
        self.plan = self.pending = self.prepared = None
        self.status = "Waiting for the META worktree"
        self.retry = self.tick_at = self.next = 0
        self.mode = "starting"
        self.thread = None
        self.period = PERIOD
        self.prior = {}
        self.pressure = 0
        self.last_fault = {}
        self.recovered = {}
        self.generation = 0
        self.pending_sample = None

    def fault(self, name, exc):
        # Only a discrete failure becomes an operational lesson. Keep sample data separate.
        if time.monotonic() >= self.last_fault.get(name,0):
            self.last_fault[name] = time.monotonic()+90
            resilience.incident(self.base,name,exc)
        else:
            traceback.print_exc()

    def __enter__(self):
        if self.enabled:
            try:
                t = threading.Thread(target=self.collect,name="athena-observer",daemon=True)
                t.start()
                self.thread = t
            except Exception:
                traceback.print_exc()
        return self

    def __exit__(self,*args):
        self.stop.set()
        if self.thread:
            self.thread.join(timeout=2)

    def tick(self,setup,mode):
        instrument.heartbeat()
        if mode != self.mode:
            self.generation += 1
            self.plan = None
            self.next = 0
        self.mode = mode
        if mode != "running" or time.monotonic() < self.tick_at:
            return
        self.tick_at = time.monotonic()+1
        if self.prepared or time.monotonic() < self.retry:
            return
        if not self.pending:
            if shutil.disk_usage(self.base).free >= 512*MIB:
                self.pending = setup.submit(prepare,self.base)
        elif self.pending.done():
            task, self.pending = self.pending, None
            try:
                self.prepared = task.result()
                self.next = 0
                self.status = "Ready"
                self.recovered["META setup"] = time.time()
            except Exception as exc:
                self.retry = time.monotonic()+120
                self.status = "Setup deferred · "+type(exc).__name__
                self.fault("META setup",exc)

    def sample(self, scan=None):
        if self.pending_sample is not None:
            _store(self.base,*self.pending_sample)
            self.pending_sample=None
        start = time.thread_time()
        now = time.time()
        elapsed = max(.01,time.monotonic()-self.last)
        self.last = time.monotonic()
        cpu, rss, read, written = _metrics(self.base)
        prior, self.metrics = self.metrics, (cpu,rss,read,written)
        def io(value,i):
            return round((value-prior[i])/MIB/elapsed,4) if value is not None and prior[i] is not None else None
        def size(name):
            try:
                return round((self.base/name).stat().st_size/MIB,3)
            except OSError:
                return 0
        with closing(readonly(self.base)) as db:
            native=hasattr(db,"verify_contract")
            database_size=db.database_size() if native else size("director.db")
            used, slots = db.execute("""SELECT (SELECT coalesce(sum(allocated),0) FROM trials
                                        WHERE state='running'),slots FROM director""").fetchone()
            # Include technical claims from the same unified slot pool.
            from . import work_queue, trial_review
            if work_queue.available(db):
                used += work_queue.occupied(db)
            used += trial_review.occupied(db)
            durable=used
            status_row=db.execute("SELECT sample FROM research_supervision WHERE revision=?",(w.ROOT.name,)).fetchone() if work_queue.available(db) else None
            supervision=json.loads(status_row[0]) if status_row else {}
            fresh=0<=now-supervision.get("time",0)<20
            used=supervision.get("worker_slots") if fresh else None
            event = dict(publication=db.execute("SELECT status FROM publication").fetchone()[0],
                         director=self.mode, meta=self.status)
        try:
            event["updater"] = maintenance.status(self.base).get("result","Waiting")
        except (OSError,ValueError):
            pass
        sample, parts = instrument.drain()
        events = [(now,k,v) for k,v in event.items() if self.prior.get(k)!=v]
        self.prior = event
        if sample["retries"] or sample["errors"]:
            events.append((now,"Operations",f"{sample['retries']} retries · {sample['errors']} errors"))
        # Back off under repeated lock pressure. Recover gradually with clean intervals.
        self.pressure = min(4,self.pressure+1) if sample["contention"] else max(0,self.pressure-1)
        self.period = PERIOD * (1+self.pressure)
        sample.update(time=now,period=self.period,elapsed=elapsed,status=self.status,
                      cpu=round(100*(cpu-prior[0])/elapsed,2),rss=rss,db=database_size,
                      backend="postgresql" if native else "sqlite",wal=None if native else size("director.db-wal"),free=round(shutil.disk_usage(self.base).free/1024**3,3),
                      ioRead=io(read,2),ioWrite=io(written,3),used=used,slots=slots,durableClaims=durable,
                      projectionSlots=supervision.get("awaiting_commit_slots") if fresh else None,
                      throughput=round(sample["jobs"]*60/elapsed,2),
                      overhead=round((time.thread_time()-start)*1000,3))
        self.pending_sample=(sample,parts,events,scan)
        _store(self.base,*self.pending_sample)
        self.pending_sample=None

    def accept(self,task):
        self.plan = None
        self.next = time.monotonic()+120
        try:
            data,scan = task.result()
            if self.stop.is_set() or self.mode != "running" or task.generation != self.generation:
                self.next = 0
                return
            period = max(60,scan[1]*.025,scan[2]*.05)*(1+self.pressure)
            self.next = time.monotonic()+period
            data["revision"] = task.pin
            maintenance.write(self.base,CACHE,json.dumps(data,allow_nan=False,separators=(",",":")))
            if self.prepared and self.prepared[1] == task.pin:
                study = data["meta"]
                ab = data["experiment"]
                self.plan = dict(expires=time.time()+min(900,2*period),epoch=data["epoch"],study=study,
                                 fingerprint=research.digest(study),run=ab["nextRun"],adopted=ab["adopted"],
                                 support=ab.get("support",[]), reopen=data["reopen"])
                self.status = "Monitoring"
                self.recovered["META analysis"] = time.time()
            elif self.prepared:
                self.next = 0
            return scan
        except Exception as exc:
            self.status = "Analysis deferred · "+type(exc).__name__
            self.fault("META analysis",exc)
            self.prepared = None
            self.retry = self.next

    def collect(self):
        self.last = time.monotonic()
        self.metrics = _metrics(self.base)
        sample_at = 0
        task = None
        with ThreadPoolExecutor(1,thread_name_prefix="meta-study") as pool:
            while not self.stop.wait(.5):
                try:
                    if shutil.disk_usage(self.base).free < 512*MIB:
                        self.plan = None
                        continue
                    if self.mode != "running":
                        self.plan = None
                    scan = None
                    if task and task.done():
                        scan = self.accept(task)
                        task = None
                    now = time.monotonic()
                    if now >= sample_at or scan:
                        sample_at = now+self.period
                        try:
                            self.sample(scan)
                            self.recovered["META telemetry"] = time.time()
                        except Exception as exc:
                            self.fault("META telemetry",exc)
                    if self.mode == "running" and task is None and now >= self.next:
                        tree, pin = self.prepared or (None,None)
                        if pin:
                            self.status = "Testing research directions"
                        generation = self.generation
                        task = pool.submit(_run,self.base,tree,pin,self.stop)
                        task.generation = generation
                        task.pin = pin
                    self.recovered["META observation"] = time.time()
                except Exception as exc:
                    self.plan = None
                    self.fault("META observation",exc)
                    self.stop.wait(30)
