"""STD-POC-01: bounded, advisory performance qualification.

The META observer reports where time went; matched experiments, not a
telemetry classification, establish a candidate's benefit. Neither can
admit changes or substitute for evidence and release qualification.
"""
import math
import re

STANDARD = "STD-POC-01"
MIN_GAIN = .05
_HEX = re.compile(r"[0-9a-f]{64}")


def number(value, *, positive=False):
    return (type(value) in (int, float) and math.isfinite(value)
            and (value > 0 if positive else value >= 0))


def compare(runs, *, peak_bytes_limit):
    """Compare two matched pairs; never qualify changed work/evidence.

    Input measurements describe entire runs including required setup/teardown.
    Peak limit is a predeclared bound, not inferred from the candidate.
    """
    def report(reason, **fields):
        return dict(standard=STANDARD, supported=False, reason=reason, **fields)
    if (not isinstance(runs, (tuple, list)) or len(runs) != 4
            or any(not isinstance(r, dict) for r in runs)
            or [r.get("arm") for r in runs] != ["A", "B", "B", "A"]):
        return report("Incomplete ABBA")
    if not number(peak_bytes_limit, positive=True):
        return report("Missing resource bound")
    identity = ("workload", "environment", "output", "rows", "bytes")
    signature = tuple(runs[0].get(k) for k in identity)
    if (not all(isinstance(v, str) and _HEX.fullmatch(v) for v in signature[:3])
            or any(type(v) is not int or v <= 0 for v in signature[3:])
            or any(tuple(r.get(k) for k in identity) != signature or any(type(r.get(k)) is not int for k in identity[3:]) for r in runs)):
        return report("Workload, environment or exact output differs")
    revisions=[r.get("implementation") for r in runs]
    if (not all(isinstance(v,str) and _HEX.fullmatch(v) for v in revisions)
            or revisions[0]!=revisions[3] or revisions[1]!=revisions[2] or revisions[0]==revisions[1]):
        return report("Missing or unstable implementation identity")
    if any(r.get("passed") is not True or type(r.get("failures")) is not int or r["failures"] != 0 for r in runs):
        return report("Failure or incomplete validation")
    if any(not number(r.get(k), positive=k != "cpu_seconds") for r in runs
           for k in ("elapsed_seconds", "cpu_seconds", "peak_bytes")):
        return report("Missing timing or resource measurements")
    if any(r["peak_bytes"] > peak_bytes_limit for r in runs):
        return report("Resource bound exceeded")
    a,b,c,d = (r["elapsed_seconds"] for r in runs)
    gain = min(1-b/a, 1-c/d)
    result = dict(min_elapsed_gain=round(gain, 6),
        baseline_seconds=(a+d)/2, candidate_seconds=(b+c)/2,
        baseline_cpu_seconds=(runs[0]["cpu_seconds"]+runs[3]["cpu_seconds"])/2,
        candidate_cpu_seconds=(runs[1]["cpu_seconds"]+runs[2]["cpu_seconds"])/2,
        peak_bytes=max(r["peak_bytes"] for r in runs),
        threshold=MIN_GAIN)
    # This is a fixture-level finding, never authority to deploy. A failed
    # repeat is inconclusive, not evidence that the whole system is optimal.
    if gain < MIN_GAIN:
        return report("Repeatable material elapsed-time gain not established", **result)
    return dict(standard=STANDARD, supported=True, reason="Both pairs met elapsed-time threshold",
                **result)


def observations(operations):
    """Use the existing bounded operation history; no new I/O or SQL."""
    latest = {}
    for row in operations:
        if not row.get("started_at") or not row.get("phase"):
            continue
        key = row["started_at"]
        latest[key] = row
    candidates = []
    for row in list(latest.values())[-24:]:
        stages = row.get("stage_ms", {})
        stages = {k:v for k,v in stages.items() if number(v, positive=True)}
        if not stages:
            continue
        stage, elapsed = max(stages.items(), key=lambda item: item[1])
        total = sum(stages.values())
        candidates.append(dict(last_phase=row["phase"], scope="whole operation", stage=stage,
                               measured_share=round(elapsed/total, 3),
                               rows=row.get("rows", 0),
                               bytes=row.get("bytes", 0),
                               state=row.get("state", "unknown")))
    return dict(standard=STANDARD, status="Profile available; comparison required" if candidates
                else "Awaiting measured profile", candidates=candidates,
                material_gain_threshold=MIN_GAIN, authority="advisory only")


def department_priorities(departments):
    """Rank the latest bounded observer interval by measured elapsed work.

    Nested and concurrent operations overlap: do not sum these estimates
    into host utilisation or treat them as demonstrated causal bottlenecks.
    No new sampling, database access, or automatic change authority.
    """
    ranked=[]
    for row in departments[:8192] if isinstance(departments,list) else ():
        if not isinstance(row,dict):
            continue
        name,calls,mean,p95=(row.get(k) for k in ("name","calls","ms","p95"))
        if (not isinstance(name,str) or not 0<len(name)<=128 or
                type(calls) is not int or not 0<calls<=16384 or
                type(mean) not in (int,float) or not 0<=mean<=1e15 or
                type(p95) not in (int,float) or not 0<=p95<=1e15):
            continue
        total=calls*mean
        if not math.isfinite(total):
            continue
        ranked.append(dict(name=name,calls=calls,estimated_elapsed_ms=round(total,3),p95_ms=p95))
    return sorted(ranked,key=lambda row:(-row["estimated_elapsed_ms"],-row["p95_ms"],row["name"]))[:12]
