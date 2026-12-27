"""Bounded next-phase research. No live data, schema changes or automatic adoption."""
import hashlib
import json
import math
import os
import resource
import subprocess
import sys
import time
import zlib

from . import maintenance, memory_research, qualification_study as q, workspace as w
from .deep_dive import _save_json

TOPICS = {
    "exact-reuse": ("CE", "Eliminate repeated exact computation", "compute", "STD-KTR-01: ATHENA, TADA"),
    "range-union": ("CE", "Eliminate overlapping reads", "touched", "TADA storage and query execution"),
    "fused-pass": ("CE", "Fuse compatible numerical passes", "touched", "TADA numerical terrain"),
    "compressed-count": ("CE", "Compute on run-length representation", "touched", "FRA-01, TESSERA"),
    "applicability": ("UKR", "Reject incompatible knowledge reuse", "compute", "All projects; receiving qualification required"),
    "adaptive-blocks": ("ASI", "Adaptive raw/compressed independent blocks", "Bs", "LAB-004, TADA archives"),
    "indexed-access": ("ASI", "Read only independently addressable blocks", "touched", "LAB-004, TADA archives"),
    "parity-recovery": ("ER", "Recover any single missing block", "Bs", "SISYPHUS, TADA recovery"),
    "local-recovery": ("ER", "Eliminate unrelated recovery work", "touched", "SISYPHUS, PHOENIX"),
}
PROTOCOL = "next-phase-1"
COSTS = ("Bs", "Bt", "Bio", "Tcpu", "Twall", "M", "E", "R")


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(",",":")).encode()).hexdigest()


def fixture():
    return [bytes([i])*4096 if i%2==0 else hashlib.shake_256(str(i).encode()).digest(4096)
            for i in range(32)]


def probe(topic, arm):
    if topic not in TOPICS or arm not in "AB" or len(arm)!=1:
        raise ValueError("Unknown comparison")
    b = arm=="B"
    blocks=fixture()
    source=digest([x.hex() for x in blocks])
    start=time.perf_counter()
    cpu=time.process_time()
    cost=dict.fromkeys(COSTS)
    work=dict(compute=0,touched=0)
    checks=True
    if topic=="exact-reuse":
        cache={}
        result=[]
        for i in list(range(32))*8:
            data=blocks[i]
            # Context is deliberately versioned: identical bytes alone do not qualify.
            key=(source,i,"immutable-fixture","sha256-v1","exact","schema-1")
            if not b or key not in cache:
                cache[key]=hashlib.sha256(data).hexdigest()
                work["compute"]+=1
            result.append(cache[key])
        key0=next(iter(cache))
        checks=all(tuple(value if j==k else x for j,x in enumerate(key0)) not in cache
                   for k,value in ((0,"other"),(1,-1),(2,"changed"),(3,"v2"),(4,"lossy"),(5,"schema-2")))
    elif topic=="applicability":
        cache={}
        result=[]
        # Same nominal data with changed schema, transform, parameters or fidelity
        # must never hit a reusable result from the earlier context.
        contexts=[("v1","exact",0),("v2","exact",0),("v2","exact",1),("v2","rounded",1)]
        for version,fidelity,parameter in contexts:
            for i in [0,1,0,1]*8:
                key=(source,i,version,fidelity,parameter)
                if not b or key not in cache:
                    cache[key]=hashlib.sha256(blocks[i]+repr(key[2:]).encode()).hexdigest()
                    work["compute"]+=1
                result.append(cache[key])
        checks=len(cache)==8 and len(set(cache.values()))==8 and (source,0,"v3","exact",0) not in cache
    elif topic=="range-union":
        data=b"".join(blocks); ranges=[(i,i+8192) for i in range(0,32768,1024)]
        if b:
            lo=min(x for x,y in ranges); hi=max(y for x,y in ranges)
            chunk=data[lo:hi]; work["touched"]=len(chunk)
            result=[chunk[x-lo:y-lo].hex() for x,y in ranges]
        else:
            result=[data[x:y].hex() for x,y in ranges]
            work["touched"]=sum(y-x for x,y in ranges)
    elif topic=="fused-pass":
        data=b"".join(blocks)
        if b:
            total=squares=zeros=0
            for x in data:
                total+=x; squares+=x*x; zeros+=x==0
            result=[total,squares,zeros]; work["touched"]=len(data)
        else:
            result=[sum(data),sum(x*x for x in data),data.count(0)]
            work["touched"]=3*len(data)
    elif topic=="compressed-count":
        runs=[(i%256,1+i%1000) for i in range(128)]
        if b:
            result=[sum(n for v,n in runs if v%2==0),sum(v*n for v,n in runs)]
            work["touched"]=len(runs)
        else:
            expanded=[v for v,n in runs for _ in range(n)]
            result=[sum(v%2==0 for v in expanded),sum(expanded)]
            work["touched"]=len(expanded)
        source=digest(runs)
    elif topic=="adaptive-blocks":
        encoded=[]
        for x in blocks:
            y=zlib.compress(x)
            encoded.append((0,x) if b and len(x)<=len(y) else (1,y))
        result=[(zlib.decompress(x) if flag else x).hex() for flag,x in encoded]
        cost["Bs"]=sum(5+len(x) for _,x in encoded)
        checks=result==[x.hex() for x in blocks]
    elif topic=="indexed-access":
        encoded=[zlib.compress(x) for x in blocks]
        selected=[1,8,17]
        indices=selected if b else list(range(len(blocks)))
        decoded={i:zlib.decompress(encoded[i]) for i in indices}
        result=[decoded[i].hex() for i in selected]
        work["touched"]=sum(len(encoded[i]) for i in indices)
        cost["Bs"]=sum(8+len(x) for x in encoded)
    else:
        # Explicit fault model: exactly one identified erased block; no
        # guarantee for corruption or simultaneous erasures.
        parity=0
        integers=[int.from_bytes(x,"big") for x in blocks]
        for x in integers:
            parity^=x
        result=[]
        if topic=="parity-recovery":
            for missing in range(len(blocks)):
                if b:
                    value=parity
                    for i,x in enumerate(integers):
                        if i!=missing:
                            value^=x
                    recovered=value.to_bytes(4096,"big")
                else:
                    recovered=blocks[missing]
                result.append(recovered.hex())
            cost["Bs"]=(len(blocks)+(1 if b else len(blocks)))*4096
        else:
            # Both arms store identical independently addressable replicas.
            for i in range(len(blocks)):
                recovered=blocks[i] if b else b"".join(blocks)[i*4096:(i+1)*4096]
                work["touched"]+=4096 if b else len(blocks)*4096
                result.append(recovered.hex())
            cost["Bs"]=2*len(blocks)*4096
        # Admit only the declared fault model, never infer broader protection.
        def admissible(indices):
            return len(indices)==1 and 0<=indices[0]<len(blocks)
        checks=result==[x.hex() for x in blocks] and not admissible([0,1]) and not admissible([-1])
        cost["R"]=len(result)/len(blocks)
    cost.update(Tcpu=time.process_time()-cpu,Twall=time.perf_counter()-start,
                M=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss*1024)
    return dict(protocol=PROTOCOL,arm=arm,source=source,output=digest(result),checks=checks,cost=cost,work=work)


def compare(topic, arms):
    rejected=lambda reason:dict(supported=False,reason=reason)
    try:
        if topic not in TOPICS or [a["arm"] for a in arms]!=list("ABBA"):
            return rejected("Incomplete matched comparison")
        for a in arms:
            if a.get("protocol")!=PROTOCOL or a["checks"] is not True or any(not isinstance(a[k],str) or len(a[k])!=64 for k in ("source","output")):
                return rejected("Integrity or applicability check failed")
            if set(a["cost"])!=set(COSTS) or set(a["work"])!={"compute","touched"}:
                return rejected("Invalid metrics")
            for v in list(a["cost"].values())+list(a["work"].values()):
                if v is not None and (type(v) not in (int,float) or not math.isfinite(v) or v<0):
                    return rejected("Invalid metrics")
        if len({(a["source"],a["output"]) for a in arms})!=1:
            return rejected("Output or fixture changed")
        metric=TOPICS[topic][2]
        values=[a["cost"].get(metric) if metric in COSTS else a["work"][metric] for a in arms]
        if any(type(v) not in (int,float) for v in values) or min(values[0],values[3])<=0:
            return rejected("No measurable baseline")
        gains=[1-values[1]/values[0],1-values[2]/values[3]]
        # Structural savings are not elapsed-time or whole-system savings.
        known=[k for k in COSTS if all(a["cost"][k] is not None for a in arms)]
        worse=[k for k in known if any((arms[j]["cost"][k]<arms[i]["cost"][k] if k=="R" else
                  arms[j]["cost"][k]>arms[i]["cost"][k]) for i,j in ((0,1),(3,2)))]
        return dict(supported=min(gains)>0,gain=min(gains),metric=metric,
                    reason="Repeatable structural saving; receiving qualification required" if min(gains)>0 else "No repeatable structural saving",
                    tradeoffs=worse,unknown=[k for k in COSTS if k not in known],
                    dominates_known=not worse and any(
                        all((arms[j]["cost"][k]>arms[i]["cost"][k] if k=="R" else
                             arms[j]["cost"][k]<arms[i]["cost"][k]) for i,j in ((0,1),(3,2)))
                        for k in known))
    except (KeyError,TypeError,ValueError,OverflowError,AttributeError):
        return rejected("Malformed comparison")


def history(base):
    folder=base/"next-phase-research"
    if not folder.is_dir() or folder.is_symlink():
        return []
    return [r for p in sorted(folder.glob("study-*.json"),reverse=True)[:128]
            if (r:=q.read_report(p)) and isinstance(r.get("topic"),str) and r["topic"] in TOPICS
            and type(r.get("time")) in (int,float) and math.isfinite(r["time"])
            and isinstance(r.get("decision"),dict) and isinstance(r.get("arms"),list)]


def pin(base):
    return q.read_report(base/"next-phase-research"/"lab-004.json") or {}


class Provisioner:
    def __init__(self):
        self.future=None
        self.retry=0

    def tick(self,base,setup):
        if self.future is not None:
            if not self.future.done():
                return
            future,self.future=self.future,None
            tree,revision=future.result()
            _save_json(w.private(base,"next-phase-research"),"lab-004.json",
                       dict(branch=w.assigned_branch(base,"LAB-004"),revision=revision))
            return
        if pin(base) or time.monotonic()<self.retry:
            return
        self.retry=time.monotonic()+300
        self.future=setup.submit(w.prepare,base,"LAB-004")


def checked_pin(base):
    p=pin(base)
    if not p or p.get("branch")!=w.assigned_branch(base,"LAB-004"):
        raise ValueError("LAB-004 awaiting valid branch assignment")
    if w.check_tree(base/"trees"/"LAB-004","LAB-004",w.ROOT)!=p.get("revision"):
        raise ValueError("LAB-004 revision changed")
    return p


def due(base, now=None):
    now=time.time() if now is None else now
    rows=history(base)
    if rows and now-rows[0]["time"]<300:
        return None
    for topic in TOPICS:
        if TOPICS[topic][0]=="ASI" and not pin(base):
            continue
        last=next((r for r in rows if r["topic"]==topic and r.get("revision")==w.ROOT.name),None)
        if last is None or now-last["time"]>=86400:
            return topic
    return None


def evidence(base):
    result=[]
    seen=set()
    for r in history(base):
        topic=r["topic"]
        if topic in seen or r.get("revision")!=w.ROOT.name or not 0<=time.time()-r["time"]<=7*86400:
            continue
        seen.add(topic)
        d=compare(topic,r.get("arms",[]))
        if not d["supported"] or not r.get("id") or r.get("decision")!=d:
            continue
        if TOPICS[topic][0]=="ASI":
            try:
                if r.get("lab_pin")!=checked_pin(base):
                    continue
            except (ValueError,OSError,RuntimeError,subprocess.SubprocessError):
                continue
        result.append(dict(programme=TOPICS[topic][0],topic=topic,time=r["time"],revision=r["revision"],
            evidence_id=r["id"],decision=d,transfer=TOPICS[topic][3],standard="STD-KTR-01",
            applicability=dict(domain="Deterministic synthetic fixture only",source=r["arms"][0]["source"],
                 fidelity="Exact output digest; declared fault model only",preconditions="Same input, semantics and implementation",
                 lab_pin=r.get("lab_pin"),status="Candidate; independent receiving validation required",
                 cost=r["arms"][1]["cost"])))
    return result


def dashboard(base):
    rows=history(base)
    agenda=[]
    lab=pin(base)
    branch_status="Awaiting branch"
    if lab:
        try:
            checked_pin(base)
            branch_status="Pinned"
        except (ValueError,OSError,RuntimeError,subprocess.SubprocessError):
            branch_status="Blocked: branch integrity check failed"
    for topic,(programme,title,metric,_) in TOPICS.items():
        last=next((r for r in rows if r["topic"]==topic),{})
        agenda.append(dict(topic=topic,programme=programme,title=title,metric=metric,
                           status=branch_status if programme=="ASI" and branch_status!="Pinned" else
                           "Studied" if last else "Queued",latest=last.get("time"),reason=last.get("decision",{}).get("reason")))
    progress=q.read_report(base/"next-phase-research"/"progress.json") or {}
    stamp=progress.get("time")
    if type(stamp) not in (int,float) or not 0<=time.time()-stamp<=120:
        progress={}
    return dict(agenda=agenda,studies=rows[:16],transfers=evidence(base),lab_pin=lab,branch_status=branch_status,progress=progress)


def run(base,session,lock):
    if not q.live(base,session) or not (topic:=due(base)):
        return
    folder=w.private(base,"next-phase-research")
    memory_research.resources(folder)
    identity=f"study-{time.time_ns()}"
    arms=[]; lab_pin=None
    decision=dict(supported=False,reason="Interrupted or unavailable")
    try:
        if TOPICS[topic][0]=="ASI":
            lab_pin=checked_pin(base)
        cwd=base/"trees"/"LAB-004" if lab_pin else w.ROOT
        for i,arm in enumerate("ABBA",1):
            if not q.live(base,session):
                break
            if lab_pin and checked_pin(base)!=lab_pin:
                raise ValueError("LAB-004 pin changed")
            maintenance.write(folder,"progress.json",json.dumps(dict(topic=topic,time=time.time(),step=i,total=4)))
            result=subprocess.run([sys.executable,"-B","-S",str(w.ROOT/"athena/deep_dive_guard.py"),
                str(time.monotonic()+20),sys.executable,"-B","-S","-m","athena.next_phase","--probe",topic,arm],
                cwd=cwd,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                start_new_session=True,pass_fds=(lock.fileno(),))
            if result.returncode:
                raise RuntimeError("Bounded probe failed")
            report=json.loads(result.stdout)
            if not isinstance(report,dict) or report.get("protocol")!=PROTOCOL:
                raise ValueError("Pinned probe protocol incompatible; reconciliation required")
            arms.append(report)
        if q.live(base,session) and (not lab_pin or checked_pin(base)==lab_pin):
            decision=compare(topic,arms)
    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError) as exc:
        decision=dict(supported=False,reason=str(exc)[:200])
    finally:
        _save_json(folder,identity+".json",dict(id=identity,time=time.time(),revision=w.ROOT.name,
                   topic=topic,arms=arms,decision=decision,lab_pin=lab_pin))
        (folder/"progress.json").unlink(missing_ok=True)


def main(session):
    base=w.home()
    try:
        with w.exclusive(base,"next-phase-research"),w.exclusive(base,"qualification-study") as lock:
            run(base,session,lock)
    except (OSError,RuntimeError,ValueError) as exc:
        print("Next-phase research deferred",type(exc).__name__,flush=True)


if __name__=="__main__":
    if len(sys.argv)==4 and sys.argv[1]=="--probe":
        soft,hard=resource.getrlimit(resource.RLIMIT_AS)
        cap=256*1024*1024
        resource.setrlimit(resource.RLIMIT_AS,(min(cap,soft) if soft!=resource.RLIM_INFINITY else cap,hard))
        print(json.dumps(probe(*sys.argv[2:]),allow_nan=False))
    else:
        main(sys.argv[1])
