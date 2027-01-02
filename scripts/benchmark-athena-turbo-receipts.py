#!/usr/bin/env python3
"""ABBA receipt recovery kernel, real durable local fixture, not a PostgreSQL benchmark."""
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
from athena import ledger, research, result_journal as journal, performance_cycle, workspace

def seed(base):
    with closing(ledger.initialize(base)) as db:
        ledger.control(db,{"mode":"running"})
        ledger.control(db,{"slots":64,"seconds":60})
        with db:
            db.execute("UPDATE labs SET revision=?,cap=64",("a"*40,))
            for case in range(32):
                ledger.propose(db,"LAB-001",case,None,"Recovery fixture",10)
        for _ in range(16):
            job=ledger.claim(db,{"LAB-001"})
            if job is None:
                raise RuntimeError("Receipt fixture claim failed")
            result=research.investigate(job["lab"],job["number"])
            result["fixture_padding"]="p"*(512<<10)
            body=dict(job=job,engine=research.engine(),runtime=workspace.ROOT.name,result=result)
            key=journal.task_key("trial",job)
            checksum=journal.digest(journal.encode([1,key,body]))
            raw=journal.encode(dict(version=1,key=key,body=body,sha256=checksum))
            with db:
                db.execute("INSERT INTO receipt_objects VALUES(?,?,?)",(key,checksum,raw.decode("ascii")))

def arm(baseline,label,source,base):
    base.mkdir()
    shutil.copyfile(source,base/"director.db")
    spec=importlib.util.spec_from_file_location("athena._turbo_receipt_baseline",baseline)
    old=importlib.util.module_from_spec(spec);spec.loader.exec_module(old)
    impl=old if label=="A" else journal
    with closing(ledger.connect(base)) as db:
        spool=impl.Journal(base)
        start=time.perf_counter();cpu=time.process_time()
        count=impl.replay(spool,db,research.engine())
        elapsed=time.perf_counter()-start;cpu=time.process_time()-cpu
        if count!=16 or impl.replay(spool,db,research.engine())!=0:
            raise RuntimeError("Receipt count or idempotence differs")
        output=hashlib.sha256()
        for sql in ("SELECT key,sha256,record FROM receipt_objects ORDER BY key",
                    "SELECT key,sha256 FROM projected_receipts ORDER BY key",
                    "SELECT id,state,digest,result FROM trials WHERE state='done' ORDER BY id"):
            for row in db.execute(sql):
                output.update(journal.encode(tuple(row)))
    with source.open("rb") as stream:
        workload=hashlib.file_digest(stream,"sha256").hexdigest()
    return dict(arm=label,implementation=hashlib.sha256(Path(impl.__file__).read_bytes()).hexdigest(),
                workload=workload,environment=hashlib.sha256((platform.platform()+sys.version).encode()).hexdigest(),
                output=output.hexdigest(),rows=count,bytes=source.stat().st_size,
                elapsed_seconds=elapsed,cpu_seconds=cpu,peak_bytes=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss*1024,
                passed=True,failures=0)

if __name__=="__main__":
    baseline=Path(sys.argv[1]).resolve()
    if len(sys.argv)>2:
        print(json.dumps(arm(baseline,sys.argv[2],Path(sys.argv[3]),Path(sys.argv[4]))))
    else:
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);base=root/"seed";base.mkdir();seed(base);source=base/"director.db"
            runs=[json.loads(subprocess.check_output([sys.executable,__file__,str(baseline),label,
                     str(source),str(root/f"arm-{i}")],timeout=120)) for i,label in enumerate("ABBA")]
            print(json.dumps(dict(runs=runs,qualification=performance_cycle.compare(runs,peak_bytes_limit=512<<20)),indent=2))
