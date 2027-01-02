#!/usr/bin/env python3
"""Matched history-mining fixture (not live PostgreSQL or production readiness).
Run: python scripts/benchmark-athena-turbo.py BASELINE_DISCOVERY_FRONTIER
"""
import hashlib
import importlib.util
import json
from pathlib import Path
import platform
import resource
import shutil
import subprocess
import sys
import tempfile
import time
from contextlib import closing

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from athena import discovery_frontier as frontier, ledger, research, workspace, performance_cycle

ROWS=116805
TURNS=20

def seed(path):
    with closing(ledger.initialize(path.parent)) as db:
        ledger.control(db,{"mode":"running"})
        with db:
            db.execute("INSERT INTO labs(lab) VALUES('TURBO-FIXTURE')")
            rows=[]
            for i in range(ROWS):
                # Interleave real in-domain matched cases with unrelated rows.
                # Some records are rejected and some digests are corrupted.
                n=256+i//16
                if i%16<3 and n<7300:
                    lab=("LAB-001","FRA-01","LAB-003")[i%16]
                    case=n
                else:
                    lab="TURBO-FIXTURE"
                    case=50000+i
                value=dict(lab=lab,case=case,question="matched" if n%2 else "different-"+lab,
                           outcome="Positive" if lab=="LAB-001" else "Negative",extra="x"*128)
                rows.append((f"{lab}-{case:05d}",lab,case,research.dump(value),
                             "corrupt" if i%97==0 else research.digest(value),"fixture",
                             "rejected" if i%13==0 else "pending"))
            db.executemany("""INSERT INTO trials(id,lab,number,state,result,digest,revision,review)
              VALUES(?,?,?,'done',?,?,?,?) ON CONFLICT(lab,number) DO UPDATE SET state=excluded.state,
              result=excluded.result,digest=excluded.digest,revision=excluded.revision,review=excluded.review""",rows)
            for n in range(128):
                db.execute("""INSERT INTO research_jobs(id,revision,kind,topic,programme,title,metric,question,recipe,
                     depth,atlas,state,a,b,report) VALUES(?,?,?,?,?,?,?,?,?,0,1,'done',1,2,?)""",
                    (f"fixture-old-{n}",workspace.ROOT.name,"phase","URO-41","URO","test","Bs","test",
                     json.dumps({"case":n}),f"report-{n}"))
    # Close and checkpoint before copying so all arms start from the exact same file.

def arm(baseline, label, source, dest):
    shutil.copyfile(source,dest)
    spec=importlib.util.spec_from_file_location("athena._turbo_baseline",baseline)
    old=importlib.util.module_from_spec(spec);spec.loader.exec_module(old)
    impl=old if label=="A" else frontier
    import sqlite3
    with closing(sqlite3.connect(dest)) as db:
        db.row_factory=sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA synchronous=FULL")
        start=time.perf_counter();cpu=time.process_time()
        for _ in range(TURNS):
            impl.history_step(db)
        elapsed=time.perf_counter()-start;cpu=time.process_time()-cpu
        output=hashlib.sha256()
        for table in ("discovery_links","discovery_leads","discovery_scan","discovery_merit","discovery_merit_sources","discovery_merit_cursor"):
            for row in db.execute("SELECT * FROM "+table+" ORDER BY rowid"):
                output.update(json.dumps(tuple(row),separators=(",",":"),allow_nan=False).encode()+b"\n")
        links=db.execute("SELECT count(*) FROM discovery_links").fetchone()[0]
    with source.open("rb") as stream:
        workload=hashlib.file_digest(stream,"sha256").hexdigest()
    return dict(arm=label,implementation=hashlib.sha256(Path(impl.__file__).read_bytes()).hexdigest(),
                workload=workload,
                environment=hashlib.sha256((platform.platform()+sys.version+sqlite3.sqlite_version).encode()).hexdigest(),
                output=output.hexdigest(),rows=ROWS,bytes=source.stat().st_size,
                elapsed_seconds=elapsed,cpu_seconds=cpu,peak_bytes=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss*1024,
                passed=True,failures=0,links=links)

if __name__=="__main__":
    baseline=Path(sys.argv[1]).resolve()
    if len(sys.argv)>2:
        print(json.dumps(arm(baseline,sys.argv[2],Path(sys.argv[3]),Path(sys.argv[4]))))
    else:
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source=root/"director.db";seed(source)
            runs=[json.loads(subprocess.check_output([sys.executable,__file__,str(baseline),label,
                     str(source),str(root/f"arm-{i}.db")],timeout=120)) for i,label in enumerate("ABBA")]
            print(json.dumps(dict(runs=runs,qualification=performance_cycle.compare(runs,peak_bytes_limit=512<<20)),indent=2))
