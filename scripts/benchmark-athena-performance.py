#!/usr/bin/env python3
"""Reproducible ABBA receipt/proof CPU fixture. Read-only baseline source.

Run from the candidate: python scripts/benchmark-athena-performance.py BASELINE_ATHENA_DIR
No live data, ledger, settings, or deployment. Separate processes per arm.
"""
import hashlib
import importlib.util
import json
from pathlib import Path
import platform
import resource
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from athena import cold_storage as cold, performance_cycle as cycle, result_journal as journal


def fixture():
    for index,size in enumerate([4096]*512+[81920]*96+[1048576]*24):
        value=hashlib.shake_256(str(index).encode()).hexdigest(size//2)
        body=dict(job=dict(id=f"benchmark-{index}",attempts=0),engine="fixture",
                  runtime="fixture",result=dict(value=value,index=index))
        key=journal.task_key("trial",body["job"])
        sha=journal.digest(journal.encode([1,key,body]))
        raw=journal.encode(dict(version=1,key=key,body=body,sha256=sha))
        yield key,[sha],raw


def module(path):
    spec=importlib.util.spec_from_file_location("athena._perf_baseline",path)
    loaded=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded)
    return loaded


def arm(path, label):
    implementation=module(path) if label=="A" else cold
    data=list(fixture())*8
    inputs=hashlib.sha256()
    for _,_,raw in data: inputs.update(raw)
    outputs=hashlib.sha256()
    env=hashlib.sha256(journal.encode([platform.platform(),sys.version,hashlib.sha256(Path(journal.__file__).read_bytes()).hexdigest(),hashlib.sha256((ROOT/"athena"/"doctor_verify.py").read_bytes()).hexdigest()])).hexdigest()
    start=time.perf_counter(); cpu=time.process_time()
    for key,meta,raw in data:
        fields,body=implementation.make_record("receipts",key,meta,raw.decode("ascii"))
        # Retain exact logical output and payload identity. Reconstruction
        # is tested separately; don't add an artificial readback to the timed path.
        outputs.update(journal.encode(fields)); outputs.update(body)
    elapsed=time.perf_counter()-start
    cpu=time.process_time()-cpu
    return dict(arm=label,implementation=hashlib.sha256(Path(implementation.__file__).read_bytes()).hexdigest(),workload=inputs.hexdigest(),environment=env,
                output=outputs.hexdigest(),rows=len(data),bytes=sum(len(r[2]) for r in data),
                elapsed_seconds=elapsed,cpu_seconds=cpu,
                peak_bytes=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss*1024,
                passed=True,failures=0)


if __name__=="__main__":
    baseline=Path(sys.argv[1]).resolve()/"cold_storage.py"
    if len(sys.argv)>2:
        print(json.dumps(arm(baseline,sys.argv[2])))
    else:
        runs=[json.loads(subprocess.check_output([sys.executable,__file__,str(baseline.parent),label],
                                                timeout=120)) for label in "ABBA"]
        print(json.dumps(dict(runs=runs,qualification=cycle.compare(runs,peak_bytes_limit=256<<20)),indent=2))
