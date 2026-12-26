"""Calibrate reservations from completed trials in chronological order.

The fixed target is one slot for short work (<250 ms), two for medium work
(250 to <1,000 ms), four for work lasting at least one second. These latency
bands are scheduling heuristics. They do not measure CPU demand or throughput.
Charge three points per missing slot, to discourage excessive concurrency,
and one per excess slot. Static one-slot work stays fixed. Other reservations
can move at most one tier from both the static and the current reservation.
"""
from collections import Counter, defaultdict
from math import isfinite


def _loss(cost, histogram):
    return sum(count * max(3 * (target - cost), cost - target)
               for target, count in histogram.items())


def evaluate(rows: list[dict], current: dict) -> dict:
    """Fit on the first two thirds. Use the last third only to accept or veto the proposal."""
    split = len(rows) * 2 // 3
    train, later = defaultdict(Counter), defaultdict(Counter)
    weights, identities = {}, set()
    targets = {str(i): dict(count=0, before=0, after=0) for i in (1, 2, 4)}
    report = dict(policy=current.copy(), improved=False, train=split, heldout=len(rows)-split,
                  before=0, after=0, candidate=current.copy(), classes={}, targets=targets)
    for i, row in enumerate(rows):
        weight, ms = row["weight"], row["elapsed_ms"]
        if (type(weight) is not int or weight not in (1, 2, 4) or type(ms) not in (int, float)
                or not isfinite(ms) or ms <= 0 or row["id"] in identities):
            return dict(report, reason="Invalid or duplicate observation. Retain current reservations.")
        identities.add(row["id"])
        key = f"{row['lab']}/{weight}"
        weights[key] = weight
        bucket = train if i < split else later
        bucket[key][1 if ms < 250 else 2 if ms < 1000 else 4] += 1

    eligible = False
    for key, weight in sorted(weights.items()):
        old = current.get(key, weight)
        if weight == 1 or train[key].total() < 4 or later[key].total() < 2:
            continue
        eligible = True
        choices = [v for v in (1, 2, 4) if max(old, weight) <= 2*v and v <= 2*min(old, weight)]
        # Prefer the incumbent on equal loss, then the more conservative reservation.
        best = min(choices, key=lambda v: (_loss(v, train[key]), v != old, -v))
        if best != old:
            report["candidate"][key] = best

    for key, weight in sorted(weights.items()):
        old, new = current.get(key, weight), report["candidate"].get(key, weight)
        before, after = _loss(old, later[key]), _loss(new, later[key])
        report["classes"][key] = dict(train=train[key].total(), heldout=later[key].total(),
                                      before=before, after=after)
        report["before"] += before
        report["after"] += after
        for target, count in later[key].items():
            group = targets[str(target)]
            group["count"] += count
            group["before"] += _loss(old, {target: count})
            group["after"] += _loss(new, {target: count})

    if not eligible:
        reason = "Need four training trials and two later trials in one adjustable class."
    elif any(g["after"] > g["before"] for group in (report["classes"], targets) for g in group.values()):
        reason = "A held-out class regressed. Retain the entire current policy."
    elif report["after"] >= report["before"]:
        reason = "No strict held-out improvement. Retain current reservations."
    else:
        reason = "Held-out loss fell without a regression in any workload or latency class."
        report.update(policy=report["candidate"].copy(), improved=True)
    return dict(report, reason=reason)
