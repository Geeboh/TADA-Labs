"""Independent FULL/WAL recovery and publication-isolation DATA witnesses.

Only private disposable databases, not production tuning or a ledger migration.
Reported VM steps are counts of progress callbacks at a fixed 100-step interval;
commit counts do not represent physical I/O.
"""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import resource
import select
import sqlite3
import subprocess
import sys
import tempfile
import time

TOPICS = {
    "data-journal-isolation": ("DATA", "Partitioned journals: denied publications under a held SQLite write lock", "compute", "ATHENA-RESEARCH / LAB-004: journal-first publication"),
    "data-batch-recovery": ("DATA", "Durable batching: process-death replay", "compute", "ATHENA-ENGINEERING: transaction batching"),
    "data-index-recovery": ("DATA", "Covering index: process-death replay", "compute", "ATHENA-ENGINEERING: historical reader"),
}
HISTORY = 25000
ADDED = 64


def signature(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(",",":")).encode()).hexdigest()


def record(i):
    return i,i%16,i%101,hashlib.sha256(str(i).encode()).hexdigest()


def connection(path):
    db=sqlite3.connect(path,timeout=5)
    db.execute("PRAGMA synchronous=FULL")
    return db


def writer(path, batch):
    with closing(connection(path)) as db:
        for first in range(HISTORY,HISTORY+ADDED,batch):
            with db:
                db.execute("BEGIN IMMEDIATE")
                db.executemany("INSERT INTO evidence VALUES(?,?,?,?)",
                    [record(i) for i in range(first,min(first+batch,HISTORY+ADDED))])
        db.execute("BEGIN IMMEDIATE")
        db.execute("INSERT INTO evidence VALUES(?,?,?,?)",record(HISTORY+ADDED))
        print("committed-prefix-and-uncommitted-tail",flush=True)
        time.sleep(60)


def journal_isolation(arm):
    """Small deterministic witness, safe to run in the unified worker pool.

    The 48-producer timing benchmark is deliberately separate to avoid
    oversubscribing the configured research slots.
    """
    from athena.result_journal import Journal
    rows = [record(i) for i in range(8)]
    start, cpu = time.perf_counter(), time.process_time()
    with tempfile.TemporaryDirectory(prefix="athena-journal-isolation-") as d:
        root = Path(d)
        path = root / "fixture.db"
        spool = Journal(root) if arm == "B" else None
        with closing(connection(path)) as holder, closing(connection(path)) as sink:
            if holder.execute("PRAGMA journal_mode=WAL").fetchone()[0] != "wal":
                raise ValueError("No WAL")
            with holder:
                holder.execute("CREATE TABLE evidence(id INTEGER PRIMARY KEY,lab INTEGER,score INTEGER,payload TEXT)")
            sink.execute("PRAGMA busy_timeout=0")
            holder.execute("BEGIN IMMEDIATE")
            denied, published = 0, []
            try:
                for row in rows:
                    if spool:
                        published.append(spool.append(str(row[0]), list(row)))
                    else:
                        try:
                            with sink:
                                sink.execute("INSERT INTO evidence VALUES(?,?,?,?)", row)
                        except sqlite3.OperationalError as exc:
                            if getattr(exc, "sqlite_errorcode", 0) & 255 not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                                raise
                            denied += 1
            finally:
                holder.rollback()
            if spool:
                for receipt in published:
                    item = spool.read(receipt)
                    with sink:
                        sink.execute("INSERT INTO evidence VALUES(?,?,?,?)", item["body"])
                    spool.retire(receipt, item)
            else:
                # No baseline publication was acknowledged while the lock
                # was held. Retry identical in-memory results after release.
                for row in rows:
                    with sink:
                        sink.execute("INSERT INTO evidence VALUES(?,?,?,?)", row)
            actual = sink.execute("SELECT * FROM evidence ORDER BY id").fetchall()
            integrity = sink.execute("PRAGMA integrity_check").fetchone()[0]
            checks = (actual == rows and integrity == "ok" and
                      (denied == 0 and len(published) == len(rows) and not list(spool.pending())
                       if spool else denied == len(rows)))
    return dict(protocol="next-phase-1", arm=arm, source=signature([rows,"held-write-lock","FULL/WAL"]),
                output=signature(actual), checks=checks,
                cost=dict(Bs=None,Bt=None,Bio=None,Tcpu=time.process_time()-cpu,Twall=time.perf_counter()-start,M=None,E=None,R=None),
                work=dict(compute=denied,touched=0),
                scope="Eight synthetic records; direct zero-timeout SQLite publication vs durable partitioned journal while a separate SQLite writer holds BEGIN IMMEDIATE; exact eventual FULL/WAL projection",
                limitations=["Compute metric counts denied publication attempts, not CPU operations or end-to-end latency",
                             "No live ledger, physical I/O, power failure, or 48-producer performance claim"],
                recovery=dict(committed=len(actual),published_under_lock=len(published),denied_under_lock=denied,
                              integrity=integrity))


def probe(topic,arm):
    if topic not in TOPICS or arm not in ("A","B"):
        raise ValueError("Unknown DATA qualification arm")
    if topic=="data-journal-isolation":
        return journal_isolation(arm)
    start=time.perf_counter(); cpu=time.process_time()
    child_start=resource.getrusage(resource.RUSAGE_CHILDREN)
    batch=16 if topic=="data-batch-recovery" and arm=="B" else 1
    index=topic=="data-index-recovery" and arm=="B"
    expected=[record(i) for i in range(HISTORY+ADDED)]
    with tempfile.TemporaryDirectory(prefix="athena-data-replay-") as d:
        path=Path(d)/"fixture.db"
        with closing(connection(path)) as db:
            if db.execute("PRAGMA journal_mode=WAL").fetchone()[0]!="wal":
                raise ValueError("No WAL")
            with db:
                db.execute("CREATE TABLE evidence(id INTEGER PRIMARY KEY,lab INTEGER,score INTEGER,payload TEXT)")
                db.executemany("INSERT INTO evidence VALUES(?,?,?,?)",expected[:HISTORY])
                if index:
                    db.execute("CREATE INDEX by_lab_score ON evidence(lab,score,id)")
            with subprocess.Popen([sys.executable,"-B","-S",__file__,"--writer",str(path),str(batch)],
                                  stdout=subprocess.PIPE,stderr=subprocess.PIPE) as child:
                try:
                    ready=select.select([child.stdout],[],[],8)[0]
                    if not ready or child.stdout.readline().strip()!=b"committed-prefix-and-uncommitted-tail":
                        raise RuntimeError("Writer did not reach interruption witness")
                    # Parent reader can observe committed prefix but not the active tail.
                    before=db.execute("SELECT count(*) FROM evidence").fetchone()[0]
                finally:
                    child.kill()
                    child.communicate(timeout=5)
        # Fresh connection after writer death, independent oracle and persistent index.
        with closing(connection(path)) as db:
            actual=db.execute("SELECT * FROM evidence ORDER BY id").fetchall()
            steps=[0]
            def tick():
                steps[0]+=1
                return 0
            query="SELECT count(*),coalesce(sum(score),0) FROM evidence WHERE id<? AND lab=? AND score BETWEEN 20 AND 80"
            plan=db.execute("EXPLAIN QUERY PLAN "+query,(HISTORY,0)).fetchall()
            db.set_progress_handler(tick,100)
            observed=[db.execute(query,(HISTORY,i)).fetchone() for i in range(16)]
            db.set_progress_handler(None,0)
            integrity=db.execute("PRAGMA integrity_check").fetchone()[0]
            sync=db.execute("PRAGMA synchronous").fetchone()[0]
            journal=db.execute("PRAGMA journal_mode").fetchone()[0]
        ref=[(len(values),sum(values)) for lab in range(16)
             for values in [[r[2] for r in expected[:HISTORY] if r[1]==lab and 20<=r[2]<=80]]]
        checks=(before==len(expected) and actual==expected and observed==ref and integrity=="ok"
                and sync==2 and journal=="wal" and (not index or "COVERING INDEX" in str(plan)))
        # File sizes in the isolated fixture, not storage-device or fsync telemetry.
        size=sum(p.stat().st_size for p in Path(d).iterdir() if p.is_file())
    child_end=resource.getrusage(resource.RUSAGE_CHILDREN)
    child_cpu=child_end.ru_utime+child_end.ru_stime-child_start.ru_utime-child_start.ru_stime
    cost=dict(Bs=size,Bt=None,Bio=None,Tcpu=time.process_time()-cpu+max(0,child_cpu),Twall=time.perf_counter()-start,
              M=None,E=None,R=None)
    return dict(protocol="next-phase-1",arm=arm,source=signature([expected,record(HISTORY+ADDED),query,HISTORY,list(range(16)),2,"wal"]),output=signature([actual,observed]),
                checks=checks,cost=cost,work=dict(compute=(ADDED+batch-1)//batch if topic=="data-batch-recovery" else steps[0],touched=0),
                scope="25,000 synthetic historical rows; FULL/WAL; 64 committed inserts and one killed uncommitted insert",
                limitations=["Process death, not power failure","Batch commit count or 100-VM-step callbacks; neither is physical I/O",
                             "Existing concurrent DATA campaign provides separate timing and contention evidence; process-tree peak memory unmeasured"],
                recovery=dict(committed=len(expected),uncommitted_tail_rejected=actual==expected,integrity=integrity))


if __name__=="__main__" and len(sys.argv)==4 and sys.argv[1]=="--writer":
    writer(Path(sys.argv[2]),int(sys.argv[3]))
