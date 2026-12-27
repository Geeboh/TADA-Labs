"""Resource arbitration in exact synthetic workloads. Unknown costs remain null."""
import hashlib
import json
import resource
import time

TOPICS = {
    "ra-precomputation": ("RA","Precomputation break-even and resource substitution","compute","ATHENA, FRA-01"),
    "ra-shared-intermediates": ("RA","Share immutable intermediate results versus repeated computation","touched","ATHENA, TADA"),
}


def probe(topic,arm):
    if topic not in TOPICS or arm not in ("A","B"):
        raise ValueError("Unknown resource study")
    b=arm=="B"; start=time.perf_counter(); cpu=time.process_time()
    values=list(range(256)); queries=[(i*19)%256 for i in range(4096)]
    def compute(x):
        return sum((x*j+3)%257 for j in range(1,65))
    if topic=="ra-precomputation":
        table=[compute(i) for i in values] if b else None
        answer=[table[i] if table is not None else compute(i) for i in queries]
        work=dict(compute=len(values) if b else len(queries),touched=0)
        # Persistent representation not created; only hypothetical payload is not a stored measurement.
        size=None
        checks=answer==[sum((x*j+3)%257 for j in range(1,65)) for x in queries]
        source=[topic,values,queries]
        scope="256 integer inputs; 4,096 repeated queries; includes lookup table construction"
    else:
        data=bytes(range(256))*128
        views=[(i,i+4096) for i in range(0,8192,256)]
        block=memoryview(data)
        answer=[sum(block[x:y] if b else data[x:y]) for x,y in views]
        work=dict(compute=len(views),touched=0 if b else sum(y-x for x,y in views))
        size=None
        checks=answer==[sum(data[x:y]) for x,y in views]
        source=[topic,data.hex(),views]
        scope="Immutable 32 KiB byte source; count explicit slice copy bytes only; both arms read the bytes"
    digest=lambda value:hashlib.sha256(json.dumps(value,separators=(",",":")).encode()).hexdigest()
    return dict(protocol="next-phase-1",arm=arm,source=digest(source),output=digest(answer),
        checks=checks,cost=dict(Bs=size,Bt=None,Bio=None,Tcpu=time.process_time()-cpu,Twall=time.perf_counter()-start,
        M=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss*1024,E=None,R=None),work=work,scope=scope,
        limitations=["Not a production speed claim","No measured energy or physical data movement","Oracle work included in timings"])
