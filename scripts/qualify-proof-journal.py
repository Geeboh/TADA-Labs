"""Production cardinality proof checkpoint comparison; synthetic data only.

Counts and simulated per-commit latency are separate from physical I/O.
"""
import json
import sys
import tempfile
import time
import sqlite3
from contextlib import closing
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from athena import doctor_verify as v, proof_journal as j

COUNTS=(134458,1713321)
KEY=b"z"*32
AUTH="proof-scale"
def entries():
    for n in COUNTS:
        for start in range(0,n,512):
            yield str(n)+":"+str(start),"b"*64

def run():
    values=list(entries())
    expected=len(values)
    assert expected==sum((n+511)//512 for n in COUNTS)
    times=[]
    for arm in ("sqlite","journal","journal","sqlite"):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            t=time.monotonic()
            if arm=="sqlite":
                with closing(sqlite3.connect(root/"fixture.db")) as db:
                    db.execute("PRAGMA journal_mode=DELETE")
                    db.execute("PRAGMA synchronous=FULL")
                    db.execute("CREATE TABLE proofs(authority TEXT,kind TEXT,identity TEXT,fingerprint TEXT,checked INT,mac TEXT,PRIMARY KEY(authority,kind,identity)) WITHOUT ROWID")
                    cache=v.Proofs(db,KEY,AUTH)
                    syncs=0
                    for i in range(0,expected,16):
                        cache.save("partition",values[i:i+16])
                        syncs+=1
                        # Explicit injected latency per durable transaction.
                        time.sleep(.002)
                    assert all(cache.hit("partition",k,f) for k,f in values)
                    assert cache.count("partition")==expected
            else:
                with j.open_journal(root,KEY,AUTH,"unused.db",profile=False) as cache:
                    for i in range(0,expected,16):
                        cache.save("partition",values[i:i+16])
                assert not cache.disabled
                syncs=cache.metrics["batches"]
                # Same per-durable-batch injected latency, not a claim about
                # actual filesystem timings.
                time.sleep(.002*syncs)
                with j.open_journal(root,KEY,AUTH,"unused.db",profile=False) as cache:
                    assert all(cache.hit("partition",k,f) for k,f in values)
                    assert cache.count("partition")==expected
                assert not (root/"unused.db").exists()
                assert syncs<=2
            elapsed=time.monotonic()-t
            times.append(elapsed)
            print(json.dumps(dict(arm=arm,seconds=elapsed,source_rows=sum(COUNTS),
                authenticated_partitions=expected,durable_batches=syncs,injected_seconds=syncs*.002)),flush=True)
    assert times[1]<=times[0]*.95 and times[2]<=times[3]*.95,times
def constrained_hot():
    n=COUNTS[1]
    memory=64<<20
    fp="a"*64
    with tempfile.TemporaryDirectory() as d:
        root=Path(d)
        start=time.monotonic()
        with j.open_journal(root,KEY,AUTH,"unused.db",memory=memory,profile=False) as cache:
            for first in range(0,n,8192):
                cache.save("receipt",((str(i),fp) for i in range(first,min(n,first+8192))))
        assert not cache.disabled
        cold=time.monotonic()-start
        start=time.monotonic()
        with j.open_journal(root,KEY,AUTH,"unused.db",memory=memory,profile=False,remember=True) as cache:
            assert cache.count("receipt")==n
            hits=sum(cache.hit("receipt",str(i),fp) for i in range(n))
            assert hits==n,(hits,n)
            assert cache.used<=memory and cache.disk_index is not None
            scratch=cache.disk_index.capacity*28
            assert scratch<=512<<20
        warm=time.monotonic()-start
        with j.open_journal(root,KEY,AUTH,"unused.db",memory=memory,profile=False,remember=True) as cache:
            assert cache.metrics["loaded"]==0
            assert cache.hit("receipt","0",fp) and cache.hit("receipt",str(n-1),fp)
        print(json.dumps(dict(arm="constrained-hot",rows=n,hits=hits,cold_seconds=cold,warm_seconds=warm,memory_budget=memory,scratch_bytes=scratch)),flush=True)

if __name__=="__main__":
    run()
    constrained_hot()
