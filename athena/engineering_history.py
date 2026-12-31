"""Engineering hypotheses from operational lessons and observed service time only."""
from collections import Counter, defaultdict
from contextlib import closing
from hashlib import sha256
import json
import math
import sqlite3
from statistics import median
import time

from . import reflection

WINDOW = 900
SHARED = {"Database contention", "HTTP disconnect", "Performance"}


def identity(lab, kind):
    """One investigation per shared implementation, even if the worst affected lab changes."""
    scope = "*" if kind in SHARED else lab
    return sha256((scope+"\0"+kind).encode()).hexdigest()[:20]


def _service(base, now):
    from .intelligence import readonly
    covered = defaultdict(set)
    retry = dict(transactions=0, retries=0, conflicts=0, affected=0, latest=None, p95_ms=None)
    tails, disconnects = [], []
    try:
        with closing(readonly(base, "instrument.db")) as db:
            for stamp, raw, departments in db.execute("""
                SELECT time,sample,departments
                FROM measurements WHERE time BETWEEN ? AND ?""",
                (now - 7*86400, now)):
                try:
                    sample=json.loads(raw)
                    tx,retries,busy,tail=(sample.get(k) for k in ("transactions","retries","contention","p95"))
                except (ValueError,TypeError,AttributeError):
                    continue
                covered[int(stamp//WINDOW)].add(int(stamp//60))
                if isinstance(departments,str) and '"HTTP disconnect"' in departments:
                    parts = json.loads(departments)
                    for part in parts if isinstance(parts,list) else ():
                        if isinstance(part,dict) and part.get("name")=="HTTP disconnect" and part.get("errors"):
                            disconnects.append(stamp)
                            break
                if stamp <= now-WINDOW or not all(type(x) is int and x >= 0 for x in (tx,retries,busy)):
                    continue
                retry["transactions"] += tx
                retry["retries"] += retries
                retry["conflicts"] += busy
                if retries and busy:
                    retry["affected"] += 1
                    retry["latest"] = max(stamp,retry["latest"] or 0)
                    if isinstance(tail,(float,int)) and math.isfinite(tail):
                        tails.append(tail)
    except (sqlite3.Error, OSError, ValueError):
        return {}, []
    retry.update(disconnects=len(disconnects),
                 windows=len({int(t//WINDOW) for t in disconnects}),
                 last_disconnect=max(disconnects,default=None))
    if tails:
        retry["p95_ms"] = median(tails)
    return retry, sorted(t for t, minutes in covered.items() if len(minutes)>=10 and t<int(now//WINDOW))


def _forecast(windows, incidents, now):
    """Predict a new episode in the next UTC quarter-hour given the preceding quarter-hour."""
    counts = Counter(int(t//WINDOW) for t in incidents)
    series = [dict(time=k*WINDOW, episodes=counts[k]) for k in windows]
    pairs = [(int(counts[i]>0), int(counts[j]>0)) for i,j in zip(windows,windows[1:]) if j==i+1]
    result = dict(series=series, pairs=len(pairs), risk=None, baseline=None, loss=None, base_loss=None,
                  held=0, start=None, reason="Collecting consecutive observed intervals.")
    if len(pairs) < 36:
        return result
    cut = len(pairs)*2//3
    train, held = pairs[:cut],pairs[cut:]
    def rate(values):
        return (1+sum(values))/(2+len(values))
    states = [[y for x,y in train if x==s] for s in (0,1)]
    if min(map(len,states)) < 6 or len({y for _,y in held}) < 2:
        result.update(reason="Need both failure and quiet periods in the comparison.")
        return result
    prob = list(map(rate,states))
    base = rate([y for _,y in train])
    loss = sum((prob[x]-y)**2 for x,y in held)/len(held)
    base_loss = sum((base-y)**2 for _,y in held)/len(held)
    result.update(loss=loss,base_loss=base_loss,held=len(held),baseline=base)
    current = int(now//WINDOW)
    if base_loss-loss < .01:
        result.update(reason="The previous interval did not improve the forecast enough.")
    elif windows[-1] != current-1:
        result.update(reason="Insufficient coverage in the preceding interval.")
    else:
        result.update(risk=prob[int(counts[current-1]>0)],start=current*WINDOW,
                      reason="Estimated risk of a new episode in the indicated UTC interval.")
    return result


def _lessons(db, now):
    # A rolling gap prevents a retry storm straddling a UTC boundary becoming two incidents.
    last, first, coincidences = {}, {}, {}
    episodes = []
    for stamp,lab,kind in db.execute("""SELECT time,lab,kind FROM lessons
            WHERE time BETWEEN ? AND ? ORDER BY time,rowid""", (now-7*86400-60,now)):
        key = lab,kind
        before = last.get(key)
        last[key] = stamp
        if (before is not None and stamp-before<=60) or stamp < now-7*86400:
            continue
        episodes.append(stamp)
        if kind not in first or stamp-first[kind][0] > 120:
            first[kind] = stamp,set()
        start, labs = first[kind]
        labs.add(lab)
        if len(labs)>1:
            coincidences[kind,start] = labs
    correlated = {}
    for (kind,start),labs in coincidences.items():
        row = correlated.setdefault(kind,dict(kind=kind,groups=0,labs=set(),latest=start))
        row["groups"] += 1
        row["latest"] = start
        row["labs"].update(labs)
    for row in correlated.values():
        row["labs"] = sorted(row["labs"])
    return episodes, correlated


def _strategies(records):
    groups = defaultdict(Counter)
    for r in records:
        if r.get("strategy"):
            groups[r["kind"],r["strategy"]][r["stage"]] += 1
    rows = []
    for (kind,name),counts in sorted(groups.items()):
        wins, losses = counts["verified"], counts["rolled back"]
        rows.append(dict(kind=kind,strategy=name,attempts=sum(counts.values()),verified=wins,
                         reverted=losses,deferred=counts["deferred"],
                         rate=wins/(wins+losses) if wins+losses else None))
    return rows


def analyze(base, records, now=None):
    """Read a consistent lesson snapshot. Missing telemetry never suppresses incident triage."""
    from .intelligence import readonly
    now = time.time() if now is None else now
    with closing(readonly(base)) as db:
        problems = reflection.priorities(db,now)
        episodes, shared = _lessons(db,now)
        weights = {}
        for problem in problems:
            if problem["kind"]=="Timeout":
                from .engineering_forge import timeout_weights
                candidates = timeout_weights(db,problem["lab"],now)
                if candidates:
                    weights[problem["lab"]] = candidates[0]
    telemetry, windows = _service(base,now)
    prediction = _forecast(windows,episodes,now)
    strategies = _strategies(records)
    if telemetry.get("disconnects",0):
        problems.append(dict(kind="HTTP disconnect",lab="Dashboard",episodes=telemetry["windows"],
                             open=0,returns=0,occurrences=telemetry["disconnects"],
                             latest=telemetry["last_disconnect"],score=35+10*min(10,telemetry["windows"])))
    if telemetry.get("affected",0):
        problems.append(dict(kind="Performance",lab="SQLite",episodes=1,open=0,returns=0,
                             occurrences=telemetry["affected"],latest=telemetry["latest"],
                             score=55+min(20,telemetry["affected"])))
    # Controlled database comparisons are evidence for investigation, not
    # permission to deploy a tuning setting or change the scientific store.
    from . import memory_research, storage_research, next_phase
    technical = storage_research.dashboard(base)
    findings = []
    seen_topics = set()
    for r in reversed(technical["studies"]):
        topic=r["topic"]
        if topic in seen_topics or not 0<=now-r["time"]<=7*86400 or len(r.get("arms",[]))!=4:
            continue
        seen_topics.add(topic)
        decision=storage_research.compare(topic,r["arms"])
        if decision.get("supported") and r.get("decision",{}).get("supported"):
            findings.append(dict(topic=topic,time=r["time"],decision=decision,mode=r.get("mode","daily"),
                                 evidence_id=r.get("id"),historical=r["arms"][0].get("historical")))
    memory_findings = memory_research.evidence(base,now)
    phase_findings=next_phase.evidence(base)
    signals = {}
    for problem in problems:
        lab,kind = problem["lab"],problem["kind"]
        key = identity(lab,kind)
        peers = shared.get(kind,{})
        previous = [r for r in records if r["key"]==key]
        failures = [r for r in previous if r["stage"] in ("rolled back","deferred")]
        returned = [r for r in previous if r["stage"]=="verified" and r["updated"]<problem["latest"]]
        recurrence = bool(returned)
        affected = peers.get("labs",[]) if lab in peers.get("labs",[]) else []
        eligible = problem["episodes"]>=2 or problem["score"]>=55 or bool(affected) or recurrence
        if kind=="HTTP disconnect":
            eligible = problem["episodes"]>=2 and problem["occurrences"]>=3
        if kind=="Performance":
            eligible = problem["occurrences"]>=3
        if kind=="Timeout" and lab in weights:
            eligible = True
        applicable = list(findings) if kind in ("Database contention","Performance") else []
        if kind=="Database contention" or (kind=="Performance" and lab=="SQLite"):
            applicable += [r for r in phase_findings if r["programme"]=="DATA"]
        if lab in ("Installer","Qualification","ATHENA-ENGINEERING") and kind in ("Timeout","Performance"):
            applicable += memory_findings
        if kind in ("Timeout","Performance") and lab in ("Extraction","Documentation","Relationship extraction","ATHENA-RESEARCH"):
            applicable += [r for r in phase_findings if r["topic"] in ("exact-reuse","range-union","fused-pass","CE-04","CE-05","CE-06")]
        score = problem["score"] + 20*min(5,len(failures)) + 35*recurrence + min(20,5*len(applicable))
        if affected:
            score += 15*min(4,peers["groups"])
        level = 3 if (score>=135 or len(failures)>=2) else 2 if (
            score>=80 or failures or recurrence or affected or problem["episodes"]>=2) else 1
        # Transport, operator pauses and interrupted reviews say nothing about a design.
        rejected = [c["strategy"] for r in previous for c in r.get("candidates",[]) if c.get("rejected")]
        avoided = list(dict.fromkeys([r["strategy"] for r in failures+returned if r.get("strategy")
                                     and (r["stage"]!="deferred" or r.get("strategy_failed"))] + rejected))
        successful = [s for s in strategies if s["kind"]==kind and s["verified"] and s["strategy"] not in avoided]
        successful.sort(key=lambda s:(-s["rate"],-s["verified"]))
        hypothesis = {
            "Database contention": "Replay competing writers at the shared transaction boundary.",
            "Performance": "Compare retry cost for the same lock schedule and transaction mix.",
            "Timeout": "Check contention across independent timed-out trials on the same workload.",
            "HTTP disconnect": "Check disconnect handling across all response paths.",
        }.get(kind,"Trace the failing operation and reproduce its symptom without live evidence.")
        if affected:
            hypothesis += " Test a shared cause across the affected departments."
        if applicable:
            hypothesis += " Compare matching ATHENA-RESEARCH synthetic findings before proposing a repair."
        if any(r.get("programme")=="MFE" for r in applicable):
            hypothesis += " Preserve durability and independently qualify STD-MFE-01 resource changes."
        if key in signals and signals[key]["score"]>=score:
            signals[key]["latest"] = max(signals[key]["latest"],problem["latest"])
            continue
        signals[key] = dict(eligible=eligible,key=key,lab=lab,kind=kind,score=score,level=level,episodes=problem["episodes"],
                           latest=max(problem["latest"],signals.get(key,{}).get("latest",0)),
                           returns=problem["returns"],open=problem["open"],occurrences=problem["occurrences"],
                           peers=affected,attempts=len(previous),avoided=avoided,
                           preferred=[s["strategy"] for s in successful],hypothesis=hypothesis,
                           research_evidence=applicable)
        if kind=="Timeout" and lab in weights:
            signals[key]["workload_weight"] = weights[lab]
    ordered = sorted(signals.values(),key=lambda r:(-r["score"],-r["latest"]))
    return dict(agenda=[r for r in ordered if r["eligible"]],signals=ordered,
                telemetry=telemetry,forecast=prediction,strategies=strategies,research_evidence=findings+memory_findings+phase_findings,
                correlations=sorted(shared.values(),key=lambda r:(-r["groups"],r["kind"])))
