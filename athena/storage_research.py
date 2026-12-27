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


def probe(root, topic, arm, *, historical=HISTORICAL, new=NEW):
    """Two competing writers and a concurrent historical reader, deterministic inputs.

    Each arm owns a fresh directory. WAL and FULL sync are retained across
    settings. Every inserted row and every historical query result must match
    an independently generated reference. No copied research ledger is used.
    """
    if topic not in NAMES or NAMES[topic][3] is None or arm not in ("A", "B"):
        raise ValueError("Unknown storage research arm")
    if historical < 16 or new < 2 or new % 2:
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
        barrier = threading.Barrier(3, timeout=5)
        mutex = threading.Lock()
        reading = threading.Event()
        writing = threading.Event()
        write_start = [None]
        end = setup_end + LIMIT - 2
        physical_before = _io()
        cpu_before = time.process_time()

        def writer(offset):
            records = expected[historical+offset:historical+new:2]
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

        with ThreadPoolExecutor(3) as pool:
            first,second,reads = pool.submit(writer,0),pool.submit(writer,1),pool.submit(reader)
            writes = [job.result() for job in (first,second)]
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
        return dict(elapsed=elapsed,setup_seconds=setup_end-setup_start,cpu_seconds=cpu,writer_seconds=max(r[3] for r in writes)-write_start[0],rows=new,retries=sum(r[0] for r in writes),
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
    if ([a.get("arm") for a in arms] != ["A","B","B","A"] or not arms[0].get("digest")
            or any(a.get("digest")!=arms[0]["digest"] or a.get("rows")!=arms[0].get("rows")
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
            and type(r.get("time")) in (int,float) and math.isfinite(r["time"])]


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
    return dict(agenda=agenda,studies=list(reversed(studies[:24])),progress=progress)


def due(base,now=None):
    now = time.time() if now is None else now
    records = _records(base)
    if records and now-records[0]["time"]<DAY:
        return None
    times = {topic[0]:max((r["time"] for r in records if r["topic"]==topic[0]),default=0)
             for topic in TOPICS if topic[3] is not None}
    return min(times,key=times.get)


def run(base,session):
    if not qualification_study.live(base,session) or not (topic:=due(base)):
        return
    parent = w.private(base,"storage-research")
    started = time.time_ns()
    arms = []
    decision = dict(supported=False,reason="Interrupted or failed probe")
    try:
        with tempfile.TemporaryDirectory(dir=parent,prefix="probe-") as temp:
            for step,arm in enumerate("ABBA",1):
                if not qualification_study.live(base,session):
                    break
                maintenance.write(parent,"progress.json",json.dumps(dict(topic=topic,time=time.time(),step=step,total=4)))
                try:
                    arms.append(dict(arm=arm,**bounded_probe(Path(temp)/str(step),topic,arm)))
                except (OSError,ValueError,TimeoutError,EOFError,RuntimeError) as exc:
                    decision = dict(supported=False,reason="Probe deferred: "+type(exc).__name__)
                    break
            if len(arms)==4:
                decision = compare(topic,arms)
    finally:
        maintenance.write(parent,f"study-{started}.json",json.dumps(dict(time=time.time(),revision=w.ROOT.name,
                          topic=topic,sqlite_version=sqlite3.sqlite_version,decision=decision,arms=arms),allow_nan=False))
        (parent/"progress.json").unlink(missing_ok=True)


def main(session):
    base = w.home()
    os.nice(10)
    # Do not overlap the separate installer research study, without blocking
    # either the director or updater.
    try:
        with w.exclusive(base,"storage-research"),w.exclusive(base,"qualification-study"):
            run(base,session)
    except (OSError,RuntimeError,ValueError) as exc:
        print("Storage research deferred",type(exc).__name__,flush=True)


if __name__=="__main__":
    main(sys.argv[1])
