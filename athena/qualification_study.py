"""Local, permanent Engineering experiments on disposable installer fixtures.

No pass result is cached. A recommendation changes execution resources only.
Every future installer still runs every required check against the staged SHA.
"""
from functools import lru_cache
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

from . import maintenance, qualification, updates, workspace as w

DAY = 86400
LIMIT = 2**20


def read_report(path):
    try:
        if not path.is_file() or path.is_symlink():
            return None
        stat = path.stat()
        if stat.st_size > LIMIT:
            return None
        return _read_report(path,stat.st_ino,stat.st_mtime_ns,stat.st_size)
    except OSError:
        return None


@lru_cache(maxsize=64)
def _read_report(path,inode,mtime,size):
    try:
        data = json.loads(path.read_text())
        if not isinstance(data,dict):
            return None
        return data
    except (ValueError,OSError):
        return None


def history(base, prefix):
    path = base/"qualification-history"
    if path.is_symlink() or not path.is_dir():
        return []
    result = []
    for file in sorted(path.glob(prefix+"-*.json"),reverse=True)[:32]:
        report = read_report(file)
        if report is not None:
            try:
                stamp = int(file.stem.split("-")[1])/1e9
            except (ValueError,IndexError):
                continue
            result.append(dict(report,time=stamp))
    return result


def signature(report):
    if not report or report.get("passed") is not True:
        return None
    try:
        checks = sorted((t["id"],t["outcome"]) for t in report["tests"])
        if (len(checks)!=report["expected"] or not checks
                or len({row[0] for row in checks})!=len(checks)):
            return None
        return checks
    except (KeyError,TypeError,ValueError):
        return None


def compare(runs,axis="storage"):
    """ABBA, two matched pairs, same case identities and outcomes."""
    if len(runs)!=4 or [r["arm"] for r in runs]!=["A","B","B","A"] or any(r.get("exit")!=0 for r in runs):
        return dict(reason="Incomplete comparison",adopted=False)
    reports = [r["report"] for r in runs]
    tests = signature(reports[0])
    if not tests or any(signature(r)!=tests for r in reports):
        return dict(reason="Qualification outcome changed",adopted=False)
    if len({r.get("revision") for r in reports})!=1:
        return dict(reason="Revision changed",adopted=False)
    # Actual resource choices must be repeatable and distinct.
    a,b,c,d = [(r.get("workers"),r.get("storage")) for r in reports]
    if a!=d or b!=c or a==b or any(x is None for x in (*a,*b)):
        return dict(reason="Resource settings were not distinct and stable",adopted=False)
    if (axis=="storage" and a[0]!=b[0]) or (axis=="workers" and a[1]!=b[1]):
        return dict(reason="Multiple resource settings changed",adopted=False)
    values = [r.get("elapsed") for r in reports]
    if any(type(v) not in (int,float) or not math.isfinite(v) or v<=0 for v in values):
        return dict(reason="Invalid timing",adopted=False)
    gains = [1-values[1]/values[0],1-values[2]/values[3]]
    adopted = min(gains)>=.15
    return dict(adopted=adopted,reason="Both matched pairs improved by at least 15%" if adopted
                else "Improvement was not repeatable in both pairs",
                gain=min(gains),baseline=(values[0]+values[3])/2,candidate=(values[1]+values[2])/2,
                workers=b[0],storage=b[1])


def policy(base):
    data = read_report(base/"qualification-history"/"policy.json") or {}
    stamp = data.get("time")
    if type(stamp) not in (int,float) or not time.time()-7*DAY < stamp <= time.time():
        return {}
    return data


def dashboard(base):
    installs = history(base,"install")
    studies = history(base,"study")
    latest = installs[0] if installs else {}
    tests = latest.get("tests",[])
    if not isinstance(tests,list):
        tests = []
    slow = sorted((x for x in tests if isinstance(x,dict) and type(x.get("wall")) in (int,float)),
                  key=lambda x:x["wall"],reverse=True)[:15]
    series = [{k:r.get(k) for k in ("time","elapsed","workers","storage","revision","passed","expected")}
              for r in reversed(installs)]
    recent = [{k:r.get(k) for k in ("time","revision","decision","arms","mfe_evidence")} for r in studies[:8]]
    return dict(installs=series,slow=slow,studies=recent,
                progress=read_report(base/"qualification-history"/"progress.json") or {},
                policy=policy(base))


def active_update(base):
    # Test only. Do not hold the updater lock across a performance experiment.
    try:
        with w.exclusive(base,"updater"):
            return False
    except (OSError,RuntimeError):
        return True


def live(base,session):
    return (w.ROOT.parent==base/"versions" and updates.SHA.fullmatch(w.ROOT.name) and session and
            session==maintenance.read(base,"dashboard.session") and maintenance.enabled(base)
            and not (base/"shutdown").exists() and maintenance.running(base)
            and not active_update(base))


def due(base,version,now=None):
    now = time.time() if now is None else now
    studies = history(base,"study")
    if studies and now-studies[0]["time"]<DAY:
        return False
    installs = history(base,"install")
    latest = next((r for r in installs if r.get("revision")==version),None)
    # Initial observation even if an older launcher didn't collect telemetry.
    if latest is None:
        return not any(r.get("revision")==version and now-r["time"]<7*DAY for r in studies)
    elapsed = latest.get("elapsed")
    return ((type(elapsed) in (int,float) and elapsed>=30) or latest.get("passed") is False
            or not any(r.get("revision")==version for r in studies))


def mfe_lead(base,revision,pinned_storage):
    """Supported synthetic MFE evidence may prioritize an actual slow disk installer.
    It never changes policy, bypasses the daily cooldown, or qualifies a release.
    """
    if pinned_storage:
        return None
    install=next((r for r in history(base,"install") if r.get("revision")==revision),None)
    if (not install or install.get("storage")!="disk" or not signature(install)
            or type(install.get("elapsed")) not in (int,float) or not math.isfinite(install["elapsed"])
            or install["elapsed"]<30):
        return None
    from . import memory_research
    used={r.get("mfe_evidence") for r in history(base,"study")}
    return next((r["evidence_id"] for r in memory_research.evidence(base)
                 if r["revision"]==revision and r["topic"] in ("ram-fixtures","adaptive-placement")
                 and r["evidence_id"] not in used),None)


def study(base,session):
    if not live(base,session) or not due(base,w.ROOT.name):
        return
    parent = w.private(base,"qualification-history")
    start = time.time_ns()
    revision = w.ROOT.name
    # Reserve at least half the estimated capacity for independent science.
    cap = max(1,qualification.workers(1024)//2)
    previous = policy(base)
    pinned_storage = os.environ.get("ATHENA_QUALIFICATION_TMPFS")
    tmpfs = pinned_storage or previous.get("tmpfs","auto")
    if tmpfs not in ("auto","disk","ram"):
        tmpfs = "auto"
    configured = previous.get("workers")
    if type(configured) is int and configured>0:
        cap = min(cap,configured)
    # Alternate between storage strategies, then vary worker count in the
    # next daily study if storage already has a qualified recommendation.
    last = history(base,"study")
    storage_study = not pinned_storage and (not last or last[0].get("axis")!="storage")
    axis = "storage" if storage_study else "workers"
    options = {"A":(cap,tmpfs),"B":(cap,"disk" if tmpfs!="disk" else "auto")}
    lead=mfe_lead(base,revision,pinned_storage)
    if lead:
        # Real complete installer comparison remains the only adoption gate.
        axis="storage"
        options={"A":(cap,"disk"),"B":(cap,"auto")}
    if axis=="workers":
        options["B"] = (max(1,cap//2),tmpfs)
    runs = []
    decision = dict(adopted=False,reason="Interrupted or failed qualification")
    try:
        with tempfile.TemporaryDirectory(dir=parent) as temp:
            scratch = Path(temp)
            stage = scratch/revision
            stage.mkdir()
            for name in ("athena","tests","docs/athena-library"):
                shutil.copytree(w.ROOT/name,stage/name,symlinks=True,ignore=shutil.ignore_patterns("__pycache__",".runtime"))
            shutil.copy2(w.ROOT/"athena-install",stage/"athena-install")
            if any(p.is_symlink() for p in stage.rglob("*")):
                raise ValueError("Unexpected linked qualification input")
            for index,arm in enumerate("ABBA"):
                if not live(base,session):
                    break
                workers,storage = options[arm]
                maintenance.write(parent,"progress.json",json.dumps(dict(revision=revision,
                    time=time.time(),arm=arm,step=index+1,total=4,workers=workers,storage=storage)))
                report = scratch/f"report-{index}.json"
                env = dict(os.environ,TMPDIR=str(scratch),ATHENA_QUALIFICATION_REPORT=str(report),
                           ATHENA_QUALIFICATION_WORKERS=str(workers),ATHENA_QUALIFICATION_TMPFS=storage)
                env.pop("ATHENA_QUALIFICATION_HISTORY",None)
                result = subprocess.run([sys.executable,"-B","-S","-m","athena.qualification"],cwd=stage,
                                        env=env,timeout=1800,check=False)
                data = read_report(report)
                if data is not None:
                    runs.append(dict(arm=arm,report=data,exit=result.returncode))
                if result.returncode or not signature(data) or data.get("revision")!=revision:
                    break
            decision = compare(runs,axis) if all(r["report"].get("revision")==revision for r in runs) else dict(adopted=False,reason="Wrong revision in trial report")
            # Only a live session can install a resource recommendation.
            if decision["adopted"] and live(base,session):
                count,storage = options["B"]
                maintenance.write(parent,"policy.json",json.dumps(dict(time=time.time(),
                    workers=decision["workers"] if axis=="workers" else previous.get("workers"),
                    tmpfs=storage,revision=revision,gain=decision["gain"])))
            elif decision["adopted"]:
                decision = dict(adopted=False,reason="Session ended before adoption")
    finally:
        arms = [dict(arm=r["arm"],**{k:r["report"].get(k) for k in ("elapsed","storage","workers")})
                for r in runs]
        maintenance.write(parent,f"study-{start}.json",json.dumps(dict(
            revision=revision,axis=axis,decision=decision,arms=arms, reports=runs,mfe_evidence=lead)))
        (parent/"progress.json").unlink(missing_ok=True)


def main(session):
    base = w.home()
    os.nice(10)
    try:
        with w.exclusive(base,"qualification-study"):
            study(base,session)
    except (OSError,RuntimeError,ValueError,subprocess.SubprocessError) as exc:
        print("Qualification research deferred",type(exc).__name__,flush=True)


if __name__=="__main__":
    main(sys.argv[1])
