"""Local database research: synthetic, durable probes, never live ledger tuning."""
from contextlib import closing, nullcontext
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import math
import multiprocessing
import os
from pathlib import Path
import sqlite3
import resource
import re
import shutil
import subprocess
import statistics
import sys
import tempfile
import threading
import time

from . import maintenance, qualification_study, workspace as w

DAY = 86400
LIMIT = 40
HISTORICAL = 4096
NEW = 128
SPRINT = ("writers", "batch", "wal", "index", "cache", "derived")
CAMPAIGN = "sqlite-contention-v1"
COOLDOWN = 300
BURST_WINDOW = 6*3600
BURST_LIMIT = 3
SPRINT_HISTORICAL = 25000
SPRINT_NEW = 256
SPRINT_WRITERS = 4
PROCESS_CAP = 384 << 20
FIXTURE_BUDGET = 128 << 20
TOPICS = (
    ("batch", "Durable write batching", "Amortize commit cost without losing evidence", "elapsed"),
    ("writers", "Writer admission", "Serialize write admission while retaining concurrent research and readers", "elapsed"),
    ("wal", "WAL and checkpoint tuning", "Compare checkpoint frequency, WAL growth and read/write latency", "elapsed"),
    ("cache", "Page-cache tuning", "Test larger page caches against the same historical queries", "reader_p95_ms"),
    ("index", "Index and query plans", "Test a covering index for recurring historical predicates", "reader_p95_ms"),
    ("derived", "Separate derived analytics", "Compare a historical snapshot with querying the operational database", "reader_p95_ms"),
    ("postgresql", "PostgreSQL concurrent writers", "Qualify a server-backed journal under the same evidence and recovery gates", None),
    ("duckdb", "DuckDB historical analytics", "Qualify a separate analytics adapter and verify equivalent results", None),
)
NAMES = {topic[0]: topic for topic in TOPICS}


def _fixture(i):
    text = sha256(str(i).encode()).hexdigest() * 8
    return i, i % 16, i % 101, text


def _fingerprint(rows):
    digest = sha256()
    for row in rows:
        digest.update(json.dumps(list(row), separators=(",", ":")).encode()+b"\n")
    return digest.hexdigest()


def _connection(path, checkpoint, cache):
    db = sqlite3.connect(path, timeout=.005)
    db.execute("PRAGMA synchronous=FULL")
    db.execute(f"PRAGMA wal_autocheckpoint={checkpoint}")
    db.execute(f"PRAGMA cache_size={cache}")
    if db.execute("PRAGMA synchronous").fetchone()[0] != 2:
        db.close()
        raise RuntimeError("Durable probe settings unavailable")
    return db


def _io():
    try:
        return int(next(line.split()[1] for line in Path("/proc/self/io").read_text().splitlines()
                        if line.startswith("write_bytes:")))
    except (OSError, StopIteration, ValueError, IndexError):
        return None


def _wal_size(path):
    try:
        return Path(str(path)+"-wal").stat().st_size
    except FileNotFoundError:
        return 0


def probe(root, topic, arm, *, historical=HISTORICAL, new=NEW, writer_count=2):
    """Competing writers and a concurrent historical reader, deterministic inputs.

    Each arm owns a fresh directory. WAL and FULL sync are retained across
    settings. Every inserted row and every historical query result must match
    an independently generated reference. No copied research ledger is used.
    """
    if topic not in NAMES or NAMES[topic][3] is None or arm not in ("A", "B"):
        raise ValueError("Unknown storage research arm")
    if writer_count not in (2,4) or historical < 16 or new < writer_count or new % writer_count:
        raise ValueError("Invalid synthetic corpus")
    setup_start = time.monotonic()
    root.mkdir(mode=0o700)
    path = root/"probe.db"
    snapshot = root/"snapshot.db"
    batch = (16 if arm == "B" else 1) if topic == "batch" else 4
    checkpoint = 64 if topic == "wal" and arm == "B" else 1000
    cache = -8192 if topic == "cache" and arm == "B" else -2000
    index = topic == "index" and arm == "B"
    serialized = topic == "writers" and arm == "B"
    separate = topic == "derived" and arm == "B"
    expected = [_fixture(i) for i in range(historical+new)]
    query = "SELECT count(*),coalesce(sum(score),0) FROM evidence WHERE id<? AND lab=? AND score BETWEEN 20 AND 80"
    references = {lab: (len(items),sum(r[2] for r in items)) for lab in range(16)
                  for items in [[r for r in expected[:historical] if r[1]==lab and 20<=r[2]<=80]]}
    with closing(_connection(path, checkpoint, cache)) as keeper:
        if keeper.execute("PRAGMA journal_mode=WAL").fetchone()[0] != "wal":
            raise RuntimeError("WAL unavailable")
        with keeper:
            keeper.execute("CREATE TABLE evidence(id INTEGER PRIMARY KEY, lab INTEGER NOT NULL, score INTEGER NOT NULL, payload TEXT NOT NULL)")
            keeper.executemany("INSERT INTO evidence VALUES(?,?,?,?)", expected[:historical])
            if index:
                keeper.execute("CREATE INDEX historical_query ON evidence(lab,score,id)")
        keeper.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        if separate:
            with closing(sqlite3.connect(snapshot)) as copy:
                keeper.backup(copy)
        # Snapshot creation/setup is deliberately reported separately from the
        # repeated operational query and append window.
        setup_end = time.monotonic()
        barrier = threading.Barrier(writer_count+1, timeout=5)
        mutex = threading.Lock()
        reading = threading.Event()
        writing = threading.Event()
        write_start = [None]
        end = setup_end + LIMIT - 2
        physical_before = _io()
        cpu_before = time.process_time()

        def writer(offset):
            records = expected[historical+offset:historical+new:writer_count]
            retries = commits = peak = 0
            last_commit = None
            with closing(_connection(path, checkpoint, cache)) as db:
                barrier.wait()
                if not reading.wait(timeout=5):
                    raise TimeoutError("Historical reader did not start")
                for start in range(0,len(records),batch):
                    with (mutex if serialized else nullcontext()):
                        while True:
                            if time.monotonic() > end:
                                raise TimeoutError("Writer probe deadline")
                            try:
                                with db:
                                    db.execute("BEGIN IMMEDIATE")
                                    db.executemany("INSERT INTO evidence VALUES(?,?,?,?)",records[start:start+batch])
                                commits += 1
                                last_commit = time.monotonic()
                                writing.set()
                                break
                            except sqlite3.OperationalError as error:
                                if (getattr(error,"sqlite_errorcode",-1) & 255) not in (sqlite3.SQLITE_BUSY,sqlite3.SQLITE_LOCKED):
                                    raise
                                retries += 1
                                time.sleep(.002)
                    peak = max(peak,_wal_size(path))
            return retries,commits,peak,last_commit

        def reader():
            latencies = []
            with closing(_connection(snapshot if separate else path, checkpoint, cache)) as db:
                db.execute("PRAGMA query_only=ON")
                plan = " | ".join(item[3] for item in db.execute("EXPLAIN QUERY PLAN "+query,(historical,0)))
                barrier.wait()
                db.execute("BEGIN")
                if db.execute(query,(historical,0)).fetchone()!=references[0]:
                    raise ValueError("Initial historical query evidence changed")
                write_start[0] = time.monotonic()
                reading.set()
                if not writing.wait(timeout=5):
                    raise TimeoutError("No writer committed during the reader snapshot")
                for lab in range(16):
                    if time.monotonic() > end:
                        raise TimeoutError("Reader probe deadline")
                    start = time.monotonic()
                    result = db.execute(query,(historical,lab)).fetchone()
                    latencies.append((time.monotonic()-start)*1000)
                    if result != references[lab]:
                        raise ValueError("Historical query evidence changed")
            return latencies,plan

        with ThreadPoolExecutor(writer_count+1) as pool:
            jobs = [pool.submit(writer,offset) for offset in range(writer_count)]
            reads = pool.submit(reader)
            writes = [job.result() for job in jobs]
            latencies,plan = reads.result()
        elapsed = time.monotonic()-setup_end
        cpu = time.process_time()-cpu_before
        physical_after = _io()
        wal_bytes = max(_wal_size(path),*(r[2] for r in writes))
        frames = keeper.execute("PRAGMA wal_checkpoint(PASSIVE)").fetchone()
        actual = _fingerprint(keeper.execute("SELECT id,lab,score,payload FROM evidence ORDER BY id"))
        signature = _fingerprint(expected)
        if actual != signature or keeper.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("Durable probe evidence mismatch")
        return dict(elapsed=elapsed,setup_seconds=setup_end-setup_start,cpu_seconds=cpu,writer_seconds=max(r[3] for r in writes)-write_start[0],rows=new,historical=historical,writer_count=writer_count,retries=sum(r[0] for r in writes),
                    commits=sum(r[1] for r in writes),reader_p95_ms=sorted(latencies)[math.ceil(.95*len(latencies))-1],
                    wal_bytes=wal_bytes,checkpoint_frames=frames[2],
                    physical_write_bytes=None if physical_before is None or physical_after is None else max(0,physical_after-physical_before),
                    digest=signature,query_plan=plan,checkpoint=checkpoint,cache_kib=-cache,batch=batch,
                    serialized=serialized,separate=separate,index=index,journal_mode="wal",synchronous=2)


def _child(conn, root, topic, arm):
    try:
        conn.send({"ok":True,"report":probe(root,topic,arm)})
    except Exception as exc:
        conn.send({"ok":False,"reason":type(exc).__name__})
    finally:
        conn.close()


def bounded_probe(root, topic, arm):
    """Hard per-arm deadline in a disposable process; no production connection."""
    ctx = multiprocessing.get_context("fork")
    reader,writer = ctx.Pipe(duplex=False)
    child = ctx.Process(target=_child,args=(writer,root,topic,arm))
    child.start()
    writer.close()
    try:
        if not reader.poll(LIMIT):
            raise TimeoutError("Storage arm timed out")
        result = reader.recv()
        child.join(2)
        if child.exitcode != 0 or not result["ok"]:
            raise RuntimeError(result.get("reason","Storage arm failed"))
        return result["report"]
    finally:
        reader.close()
        if child.is_alive():
            child.terminate()
            child.join(2)
            if child.is_alive():
                child.kill()
                child.join()


def compare(topic, arms):
    metric = NAMES[topic][3]
    if (not isinstance(arms,list) or not all(isinstance(a,dict) for a in arms)
            or [a.get("arm") for a in arms] != ["A","B","B","A"] or not arms[0].get("digest")
            or any(a.get("digest")!=arms[0]["digest"] or a.get("rows")!=arms[0].get("rows")
                   or a.get("historical")!=arms[0].get("historical") or a.get("writer_count")!=arms[0].get("writer_count")
                   or a.get("synchronous")!=2 or a.get("journal_mode")!="wal" for a in arms)):
        return dict(supported=False,reason="Incomplete comparison, unequal evidence or changed durability")
    try:
        values = [a[metric] for a in arms]
        if any(type(v) not in (int,float) or not math.isfinite(v) or v<=0 for v in values):
            raise ValueError
    except (KeyError,TypeError,ValueError):
        return dict(supported=False,reason="Invalid measured resource values")
    gains = [1-values[1]/values[0],1-values[2]/values[3]]
    # A faster aggregate or reader result cannot conceal a slower writer.
    durations = [a.get("writer_seconds") for a in arms]
    if any(type(v) not in (int,float) or not math.isfinite(v) or v<=0 for v in durations):
        return dict(supported=False,reason="Invalid write timing")
    write_ok = max(durations[1]/durations[0],durations[2]/durations[3])<=1.20
    supported = min(gains)>=.10 and write_ok
    return dict(supported=supported,reason="Repeatable synthetic improvement; qualifies for further engineering research only" if supported
                else "No repeatable improvement without a material concurrent throughput penalty",
                metric=metric,gain=min(gains),baseline=statistics.mean((values[0],values[3])),
                candidate=statistics.mean((values[1],values[2])))


def _records(base):
    parent = base/"storage-research"
    if parent.is_symlink() or not parent.is_dir():
        return []
    return [r for path in sorted(parent.glob("study-*.json"),reverse=True)[:64]
            if (r:=qualification_study.read_report(path)) and r.get("topic") in NAMES
            and type(r.get("time")) in (int,float) and math.isfinite(r["time"])
            and isinstance(r.get("decision",{}),dict) and isinstance(r.get("arms",[]),list)
            and all(isinstance(a,dict) for a in r.get("arms",[]))]


def campaign(base, records):
    parent = base/"storage-research"
    saved = qualification_study.read_report(parent/"campaign.json") if not parent.is_symlink() else None
    attempted = set()
    if saved and saved.get("campaign")==CAMPAIGN and isinstance(saved.get("attempted"),list):
        attempted.update(t for t in saved["attempted"] if t in SPRINT)
    attempted.update(r["topic"] for r in records if r.get("campaign")==CAMPAIGN)
    return [t for t in SPRINT if t in attempted]


def pressure(base, now):
    """Bounded read-only signals. Unknown is distinct from no contention."""
    result = dict(samples=None,episodes=None)
    for name in ("instrument.db","director.db"):
        path = base/name
        try:
            from . import ledger
            connection=(ledger.connect(base,read_only=True,timeout=.05) if name=="director.db" else
                        sqlite3.connect(path.as_uri()+"?mode=ro",uri=True,timeout=.05))
            with closing(connection) as db:
                db.execute("PRAGMA query_only=ON")
                if name=="instrument.db":
                    rows = db.execute("SELECT time,sample FROM measurements ORDER BY rowid DESC LIMIT 120")
                    result["samples"] = sum(1 for stamp,sample in rows
                        if now-900<=stamp<=now and
                        (data:=json.loads(sample)).get("contention",0)>0 and data.get("retries",0)>0)
                else:
                    rows = db.execute("SELECT time,lab,kind FROM lessons ORDER BY rowid DESC LIMIT 256")
                    last = {}
                    count = 0
                    for stamp,lab,kind in sorted(tuple(r) for r in rows):
                        if kind=="Database contention" and now-3600<=stamp<=now:
                            if stamp-last.get(lab,-1e20)>60:
                                count+=1
                            last[lab]=stamp
                    result["episodes"]=count
        except (sqlite3.Error,OSError,ValueError,TypeError,AttributeError):
            pass
    return result


def plan(base, now=None):
    now=time.time() if now is None else now
    records=_records(base)
    attempted=campaign(base,records)
    latest=max((r["time"] for r in records),default=0)
    status=dict(attempted=attempted,total=len(SPRINT),mode="daily",topic=None,
                reason="Ordinary daily research",next_at=None,pressure=None)
    burst_next=None
    remaining=[t for t in SPRINT if t not in attempted]
    if remaining:
        status.update(mode="sprint",topic=remaining[0],reason="Initial accelerated contention investigation")
    else:
        signals=pressure(base,now)
        status["pressure"]=signals
        recent=[r for r in records if r.get("mode")=="contention" and 0<=now-r["time"]<BURST_WINDOW]
        if not due(base,now) and ((signals["samples"] or 0)>=3 or (signals["episodes"] or 0)>=2):
            if len(recent)<BURST_LIMIT:
                priority=SPRINT[:3]
                topic=min(priority,key=lambda t:max((r["time"] for r in records if r["topic"]==t),default=0))
                status.update(mode="contention",topic=topic,reason="Recurring operational contention")
            else:
                status["reason"]="Accelerated research budget reached; ordinary rotation continues"
                burst_next=min(r["time"] for r in recent)+BURST_WINDOW
    if status["mode"]=="daily":
        status["topic"]=due(base,now)
        daily_latest=max((r["time"] for r in records if r.get("mode","daily")=="daily"),default=0)
        status["next_at"]=daily_latest+DAY if daily_latest else now
        if burst_next is not None:
            status["next_at"]=min(status["next_at"],burst_next)
    if status["mode"]=="contention" and records and now-latest<COOLDOWN and status["topic"]:
        status.update(topic=None,next_at=latest+COOLDOWN,reason=status["reason"]+" · cooldown")
    return status


class ResourceDeferred(RuntimeError):
    pass


def sprint_resources(folder, *, smaller=False):
    from . import memory_research as memory
    available=memory.memory_headroom()
    reserve=memory.RESERVE+(256<<20)+(64<<20) if smaller else memory.RESERVE+PROCESS_CAP+FIXTURE_BUDGET
    if available is None or available<reserve:
        raise ResourceDeferred("Insufficient known memory headroom")
    if shutil.disk_usage(folder).free < ((512<<20)+(64<<20) if smaller else (1<<30)+FIXTURE_BUDGET):
        raise ResourceDeferred("Insufficient disposable disk headroom")
    if memory.filesystem(folder) in (None,"tmpfs","ramfs"):
        raise ResourceDeferred("Durable disk-backed comparison unavailable")


def cleanup_sprint_fixtures(parent):
    # Only under both research locks: a guardian retains the shared lock
    # until the independently supervised process group has been reaped.
    for path in parent.glob("sprint-probe-*"):
        if (re.fullmatch(r"sprint-probe-[a-z0-9_]{8}",path.name) and not path.is_symlink()
                and path.is_dir() and path.stat().st_uid==os.getuid()):
            shutil.rmtree(path)


def sprint_probe(root,topic,arm,lock):
    result=subprocess.run([sys.executable,"-B","-S",str(Path(__file__).with_name("deep_dive_guard.py")),
            str(time.monotonic()+LIMIT),sys.executable,"-B","-S","-m","athena.storage_research",
            "--sprint-probe",str(root),topic,arm],cwd=w.ROOT,stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,start_new_session=True,pass_fds=(lock.fileno(),))
    if result.returncode:
        raise RuntimeError("Bounded storage arm interrupted or timed out")
    answer=json.loads(result.stdout)
    if isinstance(answer,dict) and answer.get("deferred") is True:
        raise ResourceDeferred(str(answer.get("reason","Insufficient resources"))[:160])
    if not isinstance(answer,dict) or answer.get("ok") is not True:
        raise RuntimeError(str(answer.get("reason","Invalid probe response"))[:160] if isinstance(answer,dict)
                           else "Invalid probe response")
    report=answer.get("report")
    if not isinstance(report,dict):
        raise ValueError("Malformed sprint workload response")
    if (report.get("historical"),report.get("rows"),report.get("writer_count"))!=(SPRINT_HISTORICAL,SPRINT_NEW,SPRINT_WRITERS):
        raise ValueError("Unexpected sprint workload")
    return report


def dashboard(base):
    studies = _records(base)
    parent = base/"storage-research"
    progress = qualification_study.read_report(parent/"progress.json") or {} if not parent.is_symlink() else {}
    if (type(progress.get("time")) not in (int,float) or not 0 <= time.time()-progress["time"] < 180):
        progress = {}
    agenda = []
    for key,title,hypothesis,metric in TOPICS:
        latest = next((r for r in studies if r.get("topic")==key),None)
        if metric is None:
            state = "Adapter research queued"
            reason = "Requires isolated adapter, test fixtures and backend qualification before execution; no service assumed"
        elif (progress.get("topic")==key and type(progress.get("time")) in (int,float)
              and time.time()-progress["time"]<180):
            state = "Running"
            reason = "Disposable concurrent probe"
        elif latest:
            decision = latest.get("decision",{})
            state = ("Further research" if decision.get("supported") else
                     "Measured" if len(latest.get("arms",[]))==4 else "Deferred")
            reason = decision.get("reason","")
        else:
            state = "Queued"
            reason = "Awaiting controlled synthetic comparison"
        agenda.append(dict(id=key,title=title,hypothesis=hypothesis,status=state,
                           latest=latest.get("time") if latest else None,reason=reason))
    schedule = qualification_study.read_report(parent/"schedule.json") or {} if not parent.is_symlink() else {}
    schedule = dict(schedule,attempted=campaign(base,studies),total=len(SPRINT))
    return dict(agenda=agenda,studies=list(reversed(studies[:24])),progress=progress,sprint=schedule)


def due(base,now=None):
    now = time.time() if now is None else now
    records = _records(base)
    if any(r.get("mode","daily")=="daily" and now-r["time"]<DAY for r in records):
        return None
    times = {topic[0]:max((r["time"] for r in records if r["topic"]==topic[0]),default=0)
             for topic in TOPICS if topic[3] is not None}
    return min(times,key=times.get)


def run(base,session,lock=None,*,request=None):
    if not qualification_study.live(base,session):
        return
    parent = w.private(base,"storage-research")
    if lock is not None:
        cleanup_sprint_fixtures(parent)
        (parent/"progress.json").unlink(missing_ok=True)
    selection=plan(base)
    topic=selection["topic"]
    if request and (topic,selection["mode"])!=(request["topic"],request["params"]["mode"]):
        return
    accelerated=selection["mode"]!="daily"
    if accelerated and topic:
        try:
            if lock is None:
                raise RuntimeError("Shared qualification guard required")
            sprint_resources(parent)
        except (OSError,RuntimeError,ValueError) as exc:
            selection.update(reason="Deferred: "+str(exc)[:160],topic=None)
            topic=None
            # A known smaller safe resource envelope may still permit the
            # ordinary daily comparison without consuming a sprint attempt.
            if not request and lock is not None and (ordinary:=due(base)):
                try:
                    sprint_resources(parent,smaller=True)
                    topic=ordinary
                    accelerated=False
                    selection.update(topic=topic,mode="daily",reason=selection["reason"]+"; smaller daily comparison")
                except (OSError,RuntimeError,ValueError):
                    pass
    maintenance.write(parent,"schedule.json",json.dumps(dict(selection,time=time.time())))
    if not topic:
        return
    started = request["stamp"] if request else time.time_ns()
    arms = []
    attempted=False
    decision = dict(supported=False,reason="Interrupted or failed probe")
    try:
        with tempfile.TemporaryDirectory(dir=parent,prefix="sprint-probe-" if accelerated else "probe-") as temp:
            for step,arm in enumerate("ABBA",1):
                if not qualification_study.live(base,session):
                    break
                maintenance.write(parent,"progress.json",json.dumps(dict(topic=topic,time=time.time(),step=step,total=4)))
                try:
                    root=Path(temp)/str(step)
                    attempted=True
                    report=sprint_probe(root,topic,arm,lock) if accelerated else bounded_probe(root,topic,arm)
                    arms.append(dict(arm=arm,**report))
                except ResourceDeferred as exc:
                    attempted=bool(arms)
                    decision=dict(supported=False,reason="Deferred: "+str(exc)[:160])
                    break
                except (OSError,ValueError,TimeoutError,EOFError,RuntimeError) as exc:
                    decision = dict(supported=False,reason="Probe deferred: "+type(exc).__name__)
                    break
            if len(arms)==4:
                decision = compare(topic,arms)
    finally:
        from .deep_dive import _save_json
        row=dict(id=f"study-{started}",time=time.time(),revision=w.ROOT.name,topic=topic,
                 mode=selection["mode"],sqlite_version=sqlite3.sqlite_version,decision=decision,arms=arms)
        if request:
            row["claim"]=request["id"]
        if selection["mode"]=="sprint":
            row["campaign"]=CAMPAIGN
        if attempted:
            _save_json(parent,row["id"]+".json",row)
            if row.get("campaign")==CAMPAIGN:
                _save_json(parent,"campaign.json",dict(campaign=CAMPAIGN,attempted=campaign(base,_records(base))))
        maintenance.write(parent,"schedule.json",json.dumps(dict(selection,time=time.time(),topic=None,
                           reason=decision["reason"],next_at=row["time"]+{"sprint":0,"contention":COOLDOWN,"daily":DAY}[selection["mode"]] if attempted else None)))
        (parent/"progress.json").unlink(missing_ok=True)


def main(session):
    base = w.home()
    os.nice(max(0,10-os.nice(0)))
    # Do not overlap the separate installer research study, without blocking
    # either the director or updater.
    try:
        with w.exclusive(base,"storage-research"),w.exclusive(base,"qualification-study") as lock:
            run(base,session,lock)
    except (OSError,RuntimeError,ValueError) as exc:
        print("Storage research deferred",type(exc).__name__,flush=True)


if __name__=="__main__":
    if len(sys.argv)==5 and sys.argv[1]=="--sprint-probe":
        try:
            soft,hard=resource.getrlimit(resource.RLIMIT_AS)
            cap=PROCESS_CAP if soft==resource.RLIM_INFINITY else min(PROCESS_CAP,soft)
            resource.setrlimit(resource.RLIMIT_AS,(cap,hard))
            root=Path(sys.argv[2])
            sprint_resources(root.parent)
            data=dict(ok=True,report=probe(root,sys.argv[3],sys.argv[4],
                    historical=SPRINT_HISTORICAL,new=SPRINT_NEW,writer_count=SPRINT_WRITERS))
        except ResourceDeferred as exc:
            data=dict(ok=False,deferred=True,reason=str(exc)[:160])
        except Exception as exc:
            data=dict(ok=False,reason=type(exc).__name__+": "+str(exc)[:160])
        print(json.dumps(data,allow_nan=False),flush=True)
    else:
        main(sys.argv[1])
