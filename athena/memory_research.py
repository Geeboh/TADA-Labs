"""STD-MFE-01: bounded, local memory-first experiments. No durable data migration."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256, shake_256
import json
import math
import mmap
import os
from pathlib import Path
import resource
import shutil
import subprocess
import sys
import tempfile
import time

from . import maintenance, qualification, qualification_study, workspace as w

DAY = 86400
SIZE = 4 << 20
CHUNK = 128 << 10
MEMORY_BUDGET = 64 << 20
PROCESS_CAP = 256 << 20
RESERVE = 512 << 20
ARM_SECONDS = 20
RAM = Path("/dev/shm")
TOPICS = (
    ("ram-fixtures", "RAM-backed disposable fixtures", "Compare identical temporary file writes, syncs and readback on disk and tmpfs.", "TADA-Labs, SPECTRE, PRISM"),
    ("zero-copy", "Copy avoidance", "Compare buffered file transfer and sendfile with identical output bytes.", "TADA, TADA-Labs, PRISM"),
    ("shared-fixtures", "Shared immutable fixtures", "Compare independent fixture reads with a shared read-only mapping and private task results.", "ATHENA, SPECTRE, VIGIL"),
    ("adaptive-placement", "Adaptive scratch placement", "Compare fixed disk with a resource- and evidence-gated RAM selection.", "ATHENA, TADA, TADA-Labs"),
)
NAMES = {row[0]:row for row in TOPICS}
BYTE_DIGEST = "1a1d5fc32e8aedd743377e4d0aaa77933330f7f65db408b09cf0726e7aec106a"
SHARED_DIGEST = "3b287456a43af4e13b534701a61a220c749e3653b3c2bfc472ae94c95405dd4e"


def memory_headroom():
    """Conservative visible host and cgroup headroom, including ancestor limits."""
    available = qualification.available_memory()
    if available is None:
        return None
    try:
        for line in Path("/proc/self/cgroup").read_text().splitlines():
            _, controllers, path = line.split(":", 2)
            if controllers not in ("", "memory") and "memory" not in controllers.split(","):
                continue
            root = Path("/sys/fs/cgroup") if not controllers else Path("/sys/fs/cgroup/memory")
            leaf = root / path.lstrip("/")
            # Namespace-root mount may already represent the process cgroup.
            if not leaf.is_dir():
                return None
            for folder in (leaf, *leaf.parents):
                if folder == root.parent:
                    break
                limit = folder/("memory.max" if not controllers else "memory.limit_in_bytes")
                current = folder/("memory.current" if not controllers else "memory.usage_in_bytes")
                for bound in (limit,folder/"memory.high") if not controllers else (limit,):
                    if bound.exists():
                        value=bound.read_text().strip()
                        if value!="max":
                            available=min(available,int(value)-int(current.read_text()))
        return max(0,available)
    except (OSError,ValueError):
        return None


def filesystem(path):
    """Return actual mounted filesystem type, using longest enclosing mount."""
    path = str(path.resolve(strict=True))
    mounts = []
    for line in Path("/proc/self/mountinfo").read_text().splitlines():
        before, after = line.split(" - ",1)
        mount = before.split()[4]
        # Kernel mountinfo escapes whitespace and backslashes.
        for escape, value in ((r"\040"," "), (r"\011","\t"), (r"\012","\n"), (r"\134","\\")):
            mount = mount.replace(escape,value)
        if path == mount or path.startswith(mount.rstrip("/")+"/"):
            mounts.append((len(mount),after.split()[0]))
    return max(mounts)[1] if mounts else None


def resources(folder):
    available = memory_headroom()
    if available is None or available < RESERVE + PROCESS_CAP + MEMORY_BUDGET:
        raise RuntimeError("Insufficient known memory headroom")
    if shutil.disk_usage(folder).free < RESERVE + MEMORY_BUDGET:
        raise RuntimeError("Insufficient scratch space")
    return available


def choose_scratch(disk, *, disposable, supported, required=MEMORY_BUDGET):
    """Never select volatile storage for authoritative/unknown classifications."""
    if disposable is not True:
        return disk,"Durability required"
    if supported is not True:
        return disk,"No qualified local comparison"
    if type(required) is not int or not 0 < required <= MEMORY_BUDGET:
        return disk,"Outside bounded memory budget"
    try:
        if (not RAM.is_symlink() and filesystem(RAM)=="tmpfs"
                and os.access(RAM,os.W_OK)
                and (available:=memory_headroom()) is not None and available >= RESERVE + PROCESS_CAP + required
                and shutil.disk_usage(RAM).free >= RESERVE + required):
            return RAM,"Measured benefit and resource headroom"
    except (OSError,ValueError):
        pass
    return disk,"RAM unavailable or insufficient headroom"


def _io():
    try:
        return int(next(line.split()[1] for line in Path("/proc/self/io").read_text().splitlines()
                        if line.startswith("write_bytes:")))
    except (OSError,ValueError,StopIteration):
        return None


def _digest_file(stream):
    stream.seek(0)
    digest=sha256()
    while block:=stream.read(CHUNK):
        digest.update(block)
    return digest.hexdigest()


def _fixture(stream, data):
    stream.write(data)
    stream.flush()
    os.fsync(stream.fileno())
    stream.seek(0)


def _file_work(folder,data):
    with tempfile.TemporaryFile(dir=folder) as target:
        for i in range(0,len(data),CHUNK):
            target.write(data[i:i+CHUNK])
            target.flush()
            os.fsync(target.fileno())
        return _digest_file(target)


def _copy_work(folder,data,candidate):
    with tempfile.TemporaryFile(dir=folder) as source,tempfile.TemporaryFile(dir=folder) as target:
        _fixture(source,data)
        if candidate:
            offset=0
            while offset<len(data):
                count=os.sendfile(target.fileno(),source.fileno(),offset,len(data)-offset)
                if not count:
                    raise RuntimeError("Incomplete sendfile")
                offset+=count
        else:
            shutil.copyfileobj(source,target,CHUNK)
            target.flush()
        os.fsync(target.fileno())
        if _digest_file(source)!=sha256(data).hexdigest():
            raise ValueError("Source fixture mutated")
        return _digest_file(target)


def _shared_work(folder,data,candidate,threads=1):
    # Identical immutable source and independent per-task result bytes. No
    # writable aliases, skipped comparisons or shared mutable test state.
    with tempfile.TemporaryFile(dir=folder) as source:
        _fixture(source,data)
        def task(index, buffer):
            start=index*CHUNK
            view=memoryview(buffer)
            try:
                return sha256(view[start:]).hexdigest()
            finally:
                view.release()
        if candidate:
            with mmap.mmap(source.fileno(),0,access=mmap.ACCESS_READ) as mapping:
                with ThreadPoolExecutor(threads) as pool:
                    results=list(pool.map(lambda i:task(i,mapping),range(4)))
        else:
            # pread returns an independent bytes buffer without shared offsets.
            with ThreadPoolExecutor(threads) as pool:
                results=list(pool.map(lambda i:task(i,os.pread(source.fileno(),len(data),0)),range(4)))
        if _digest_file(source)!=sha256(data).hexdigest():
            raise ValueError("Source fixture mutated")
        return sha256("".join(results).encode()).hexdigest()


def probe(folder,topic,arm,supported=False):
    if topic not in NAMES or arm not in ("A","B"):
        raise ValueError("Unknown study arm")
    # Parent and child independently enforce headroom; anonymous files are
    # automatically reclaimed after termination even on tmpfs.
    resources(folder)
    if filesystem(folder) in (None,"tmpfs","ramfs"):
        raise RuntimeError("Disk baseline is not distinguishable")
    target=folder
    if topic in ("ram-fixtures","adaptive-placement") and arm=="B":
        target,_=choose_scratch(folder,disposable=True,supported=topic=="ram-fixtures" or supported)
        if target==folder:
            raise RuntimeError("RAM candidate deferred by policy")
    resources(target)
    data=shake_256(b"STD-MFE-01 fixture v1").digest(SIZE)
    expected=sha256(data).hexdigest()
    if topic=="shared-fixtures":
        expected=sha256("".join(sha256(data[i*CHUNK:]).hexdigest() for i in range(4)).encode()).hexdigest()
    threads=max(1,qualification.workers(4)//2) if topic=="shared-fixtures" else 1
    before_io=_io()
    before_cpu=time.process_time()
    start=time.monotonic()
    if topic=="zero-copy":
        actual=_copy_work(target,data,arm=="B")
    elif topic=="shared-fixtures":
        actual=_shared_work(target,data,arm=="B",threads)
    else:
        actual=_file_work(target,data)
    elapsed=time.monotonic()-start
    cpu=time.process_time()-before_cpu
    after_io=_io()
    if actual!=expected or expected!=(SHARED_DIGEST if topic=="shared-fixtures" else BYTE_DIGEST):
        raise ValueError("Fixture equivalence failed")
    method=({"zero-copy":("buffered","sendfile"),"shared-fixtures":("private reads","read-only mapping")}
            .get(topic,("disk","ram")))[arm=="B"]
    return dict(arm=arm,method=method,filesystem=filesystem(target),bytes=SIZE,digest=actual,expected=expected,
                elapsed=elapsed,cpu_seconds=cpu,threads=threads,peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                physical_write_bytes=None if before_io is None or after_io is None else max(0,after_io-before_io))


def compare(topic, arms):
    incomplete=dict(supported=False,reason="Incomplete or non-equivalent comparison")
    if (topic not in NAMES or not isinstance(arms,list) or len(arms)!=4
            or any(not isinstance(a,dict) for a in arms) or [a.get("arm") for a in arms]!=list("ABBA")):
        return incomplete
    a,b,c,d=arms
    methods=({"zero-copy":("buffered","sendfile"),"shared-fixtures":("private reads","read-only mapping")}
             .get(topic,("disk","ram")))
    if [x.get("method") for x in arms]!=[methods[0],methods[1],methods[1],methods[0]]:
        return incomplete
    if topic in ("ram-fixtures","adaptive-placement"):
        if a.get("filesystem") in (None,"tmpfs","ramfs") or d.get("filesystem")!=a.get("filesystem") or b.get("filesystem")!="tmpfs" or c.get("filesystem")!="tmpfs":
            return incomplete
    elif a.get("filesystem") in (None,"tmpfs","ramfs") or any(x.get("filesystem")!=a.get("filesystem") for x in arms):
        return incomplete
    threads=a.get("threads")
    if type(threads) is not int or not 1<=threads<=2 or any(x.get("threads")!=threads for x in arms):
        return incomplete
    reference=SHARED_DIGEST if topic=="shared-fixtures" else BYTE_DIGEST
    if any(x.get("digest")!=reference or x.get("expected")!=reference or x.get("bytes")!=SIZE for x in arms):
        return incomplete
    for key in ("elapsed","cpu_seconds","peak_rss_kib"):
        if any(type(x.get(key)) not in (int,float) or not math.isfinite(x[key]) or x[key]<=0 for x in arms):
            return incomplete
    gains=[1-b["elapsed"]/a["elapsed"],1-c["elapsed"]/d["elapsed"]]
    # Faster wall time is not a win if bought with a material CPU or RSS penalty.
    cpu_ok=max(b["cpu_seconds"]/a["cpu_seconds"],c["cpu_seconds"]/d["cpu_seconds"])<=1.25
    rss_ok=max(b["peak_rss_kib"]-a["peak_rss_kib"],c["peak_rss_kib"]-d["peak_rss_kib"])<=MEMORY_BUDGET//1024
    supported=min(gains)>=.15 and cpu_ok and rss_ok
    return dict(supported=supported,gain=min(gains),baseline=(a["elapsed"]+d["elapsed"])/2,
                candidate=(b["elapsed"]+c["elapsed"])/2,cpu_ok=cpu_ok,rss_ok=rss_ok,
                reason="Repeatable local synthetic benefit; independent engineering qualification required" if supported else
                "Benefit not repeatable under elapsed, CPU and memory gates")


def records(base):
    folder=base/"memory-research"
    if folder.is_symlink() or not folder.is_dir():
        return []
    return [r for p in sorted(folder.glob("study-*.json"),reverse=True)[:64]
            if (r:=qualification_study.read_report(p)) and r.get("topic") in NAMES
            and type(r.get("time")) in (int,float) and math.isfinite(r["time"])
            and isinstance(r.get("decision"),dict) and isinstance(r.get("arms"),list)]


def due(base,now=None):
    now=time.time() if now is None else now
    history=records(base)
    if history and now-history[0]["time"]<DAY:
        return None
    return min(NAMES,key=lambda t:max((r["time"] for r in history if r["topic"]==t),default=0))


def evidence(base,now=None):
    """STD-KTR-01 candidates, not production approvals or automatic exports."""
    now=time.time() if now is None else now
    findings=[]
    seen=set()
    for r in records(base):
        topic=r["topic"]
        if topic in seen:
            continue
        seen.add(topic)
        if not (0<=now-r["time"]<=7*DAY and r.get("revision")==w.ROOT.name and
                isinstance(r.get("id"),str) and r.get("id").startswith("study-")):
            continue
        decision=compare(topic,r["arms"])
        if decision.get("supported"):
            findings.append(dict(programme="MFE",topic=topic,time=r["time"],revision=r["revision"],
                                 decision=decision,transfer=NAMES[topic][3],evidence_id=r["id"],
                                 standard="STD-MFE-01 / STD-KTR-01"))
    return findings


def dashboard(base):
    history=records(base)
    agenda=[]
    for key,title,hypothesis,targets in TOPICS:
        latest=next((r for r in history if r["topic"]==key),None)
        agenda.append(dict(id=key,title=title,hypothesis=hypothesis,targets=targets,latest=latest["time"] if latest else None,
                           status=("Further research" if latest["decision"].get("supported") else "Measured" if len(latest.get("arms",[]))==4 else "Deferred") if latest else "Queued",
                           reason=latest["decision"].get("reason","") if latest else "Awaiting controlled comparison"))
    parent=base/"memory-research"
    progress=qualification_study.read_report(parent/"progress.json") or {} if not parent.is_symlink() else {}
    if type(progress.get("time")) not in (float,int) or not 0<=time.time()-progress["time"]<ARM_SECONDS+10:
        progress={}
    return dict(agenda=agenda,studies=list(reversed(history[:24])),progress=progress,transfers=evidence(base))


def bounded_probe(folder,topic,arm,supported,lock):
    # The independent process guardian retains the shared qualification lock
    # if this scheduler dies. Only disposable file descriptors exist in RAM.
    result=subprocess.run([sys.executable,"-B","-S",str(Path(__file__).with_name("deep_dive_guard.py")),
                           str(time.monotonic()+ARM_SECONDS),sys.executable,"-B","-S","-m","athena.memory_research",
                           "--probe",str(folder),topic,arm,"yes" if supported else "no"],
                          cwd=w.ROOT,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                          start_new_session=True,pass_fds=(lock.fileno(),))
    if result.returncode:
        raise RuntimeError("Probe unavailable, interrupted or exceeded resource/time limits")
    answer=json.loads(result.stdout)
    if not isinstance(answer,dict):
        raise RuntimeError("Invalid probe response")
    if answer.get("ok") is False:
        raise RuntimeError(str(answer.get("reason","Probe deferred"))[:200])
    if answer.get("ok") is not True or not isinstance(answer.get("report"),dict):
        raise RuntimeError("Invalid probe response")
    return answer["report"]


def _save(folder,name,row):
    # Persist the research report independently of the volatile fixtures.
    from .deep_dive import _save_json
    _save_json(folder,name,row)


def run(base,session,lock,*,request=None):
    if not qualification_study.live(base,session) or not (topic:=due(base)):
        return
    parent=w.private(base,"memory-research")
    if request and request["topic"]!=topic:
        return
    stamp = request["stamp"] if request else time.time_ns()
    identity=f"study-{stamp}"
    arms=[]
    decision=dict(supported=False,reason="Probe interrupted or unavailable")
    supported=any(r["topic"]=="ram-fixtures" for r in evidence(base))
    try:
        if topic in ("ram-fixtures","adaptive-placement"):
            target,reason=choose_scratch(parent,disposable=True,supported=topic=="ram-fixtures" or supported)
            if target==parent:
                decision=dict(supported=False,reason=reason)
                return
        for i,arm in enumerate("ABBA",1):
            if not qualification_study.live(base,session):
                break
            maintenance.write(parent,"progress.json",json.dumps(dict(topic=topic,time=time.time(),step=i,total=4)))
            try:
                arms.append(bounded_probe(parent,topic,arm,supported,lock))
            except (OSError,ValueError,RuntimeError) as exc:
                decision=dict(supported=False,reason=str(exc)[:250])
                break
        if len(arms)==4:
            decision=compare(topic,arms)
    finally:
        _save(parent,identity+".json",dict(id=identity,time=time.time(),revision=w.ROOT.name,
              topic=topic,arms=arms,decision=decision,standard="STD-MFE-01",
              claim=request["id"] if request else None))
        (parent/"progress.json").unlink(missing_ok=True)


def main(session):
    base=w.home()
    os.nice(max(0,10-os.nice(0)))
    try:
        with w.exclusive(base,"memory-research"),w.exclusive(base,"qualification-study") as lock:
            run(base,session,lock)
    except (OSError,RuntimeError,ValueError) as exc:
        print("Memory-first research deferred",type(exc).__name__,flush=True)


if __name__=="__main__":
    if len(sys.argv)>1 and sys.argv[1]=="--probe":
        if len(sys.argv)!=6 or sys.argv[5] not in ("yes","no"):
            raise SystemExit("Invalid memory probe arguments")
        # Per-process address-space ceiling; do not alter host-wide limits.
        soft,hard=resource.getrlimit(resource.RLIMIT_AS)
        cap=PROCESS_CAP
        if soft!=resource.RLIM_INFINITY:
            cap=min(cap,soft)
        resource.setrlimit(resource.RLIMIT_AS,(cap,hard))
        try:
            report=probe(Path(sys.argv[2]),sys.argv[3],sys.argv[4],sys.argv[5]=="yes")
            result=dict(ok=True,report=report)
        except (OSError,ValueError,RuntimeError,MemoryError) as exc:
            result=dict(ok=False,reason=str(exc)[:200] if type(exc) in (ValueError,RuntimeError) else type(exc).__name__)
        print(json.dumps(result,allow_nan=False))
    else:
        main(sys.argv[1])
