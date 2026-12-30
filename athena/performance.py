"""Compare operational outcomes within a lab and workload, independently of research claims."""
from collections import defaultdict
from heapq import heappop, heappush
import json
from statistics import median

WINDOW = 8
SCHEMA = """
CREATE TABLE IF NOT EXISTS reservation_watch(
    workload TEXT PRIMARY KEY, activated REAL, prior INTEGER, baseline TEXT);
CREATE INDEX IF NOT EXISTS perf_workload ON trials(lab,weight,finished DESC,id DESC)
    WHERE finished>started AND allocated>0 AND state IN ('done','failed');
CREATE INDEX IF NOT EXISTS perf_retries ON prior_attempts(lab,finished DESC);
"""


def _recent(db, lab, weight):
    # Keep a quiet lab visible even when another runs thousands of tiny jobs.
    rows = db.execute("""SELECT id, started, finished, allocated, state='done' AS ok
        FROM trials WHERE lab=? AND weight=? AND finished>started AND allocated>0
        AND state IN ('done','failed') ORDER BY finished DESC NULLS FIRST,id DESC LIMIT ?""",
        (lab, weight, 2*WINDOW)).fetchall()
    retries="""SELECT p.trial AS id,p.started,p.finished,p.allocated,0 AS ok
        FROM (SELECT * FROM prior_attempts WHERE lab=? ORDER BY finished DESC,trial,attempt LIMIT ?) p
        JOIN trials t ON p.trial=t.id
        WHERE t.weight=? AND p.finished>p.started AND p.allocated>0
        ORDER BY p.finished DESC,p.trial,p.attempt LIMIT ?"""
    if getattr(db,"concurrent",False):
        retries=retries.replace("JOIN trials t ON p.trial=t.id",
            "JOIN LATERAL (SELECT weight FROM trials WHERE id=p.trial LIMIT 1) t ON true")
    rows += db.execute(retries, (lab, 6*WINDOW, weight, 2*WINDOW)).fetchall()
    return sorted(rows, key=lambda x: (x["finished"], x["id"]), reverse=True)[:2*WINDOW]


def _metrics(rows):
    # Count wall time covered by two workers once, and idle gaps zero times.
    busy, end, cost = 0, None, 0
    for row in sorted(rows, key=lambda x: x["started"]):
        a, b = row["started"], row["finished"]
        end = max(a, end) if end is not None else a
        busy += max(0, b-end)
        end = max(end, b)
        cost += (b-a)*row["allocated"]
    durations = sorted((r["finished"]-r["started"])*1000 for r in rows)
    n = sum(r["ok"] for r in rows)
    return dict(attempts=len(rows), completed=n, failures=len(rows)-n,
                per_minute=round(n*60/busy, 3), median_ms=round(median(durations), 3),
                p95_ms=round(durations[-1], 3),  # nearest rank for eight observations
                slot_seconds_per_completion=round(cost/n, 6) if n else None)


def _signal(old, new, weight, reserved):
    failures = new["failures"] - old["failures"]
    if failures >= 2:
        return "regression", f"Failed attempts rose from {old['failures']} to {new['failures']} of {WINDOW}."
    if (new["per_minute"] < old["per_minute"]*.8
            and new["median_ms"] > old["median_ms"]*1.25):
        return "regression", ("Slower trials. Completions per busy minute fell from "
                              f"{old['per_minute']:g} to {new['per_minute']:g}.")
    if new["failures"]:
        return "watch", "Review unsuccessful attempts before changing reservations."
    if weight > 1:
        target = 1 if new["median_ms"] < 250 else 2 if new["median_ms"] < 1000 else 4
        if target != reserved:
            step = reserved//2 if target < reserved else reserved*2
            if weight/2 <= step <= weight*2:
                return "opportunity", f"Replay {step} slots instead of {reserved} for this workload."
    if new["p95_ms"] > 1.5*old["p95_ms"]:
        return "watch", "Tail latency increased by more than half. Check for resource contention."
    return "steady", "No performance trigger."


def report(db, policy):
    # Each change keeps its own starting point, even after unrelated activations.
    watched = {key: (activated, json.loads(baseline)) for key, activated, baseline in db.execute(
        "SELECT workload,activated,baseline FROM reservation_watch")}
    classes = []
    for lab, in db.execute("SELECT lab FROM labs ORDER BY lab"):
        for weight in (1, 2, 4):
            rows = _recent(db, lab, weight)
            key = f"{lab}/{weight}"
            reserved = policy.get(key, weight)
            activated, baseline = watched.get(key, (0, None))
            post = [r for r in rows if r["started"] >= activated]
            compare = baseline is not None and len(post) >= WINDOW
            if compare:
                old, new = baseline, _metrics(post[:WINDOW])
            elif len(rows) == 2*WINDOW:
                old, new = _metrics(rows[WINDOW:]), _metrics(rows[:WINDOW])
            else:
                continue
            status, reason = _signal(old, new, weight, reserved)
            classes.append(dict(lab=lab, weight=weight, status=status, reason=reason,
                                before=old, after=new, post_activation=compare, latest=rows[0]["finished"]))
    order = ("regression", "opportunity", "watch", "steady")
    classes.sort(key=lambda x: order.index(x["status"]))
    n = sum(x["status"] in order[:2] for x in classes)
    summary = (f"{n} performance signals across {len(classes)} workloads." if classes
               else "Collecting two sets of eight timed attempts per workload.")
    return dict(window=WINDOW, summary=summary, classes=classes, opportunities=n)


def replay(rows, rules, slots, caps):
    """Simulate fixed-order admission using measured durations. No prediction of CPU speed."""
    used, ends, running = defaultdict(int), {}, []
    clock = occupied = total = 0
    for row in rows:
        lab, weight = row["lab"], row["weight"]
        cost = min(rules.get(f"{lab}/{weight}", weight), caps[lab], slots)
        while occupied + cost > slots or used[lab] + cost > caps[lab]:
            clock, finished, released = heappop(running)
            occupied -= released
            used[finished] -= released
        finish = clock + row["elapsed_ms"]
        heappush(running, (finish, lab, cost))
        ends[lab] = max(ends.get(lab, 0), finish)
        used[lab] += cost
        occupied += cost
        total += cost*row["elapsed_ms"]
    return dict(elapsed_ms=max(ends.values(), default=0), lab_finish_ms=ends, slot_ms=total)
