"""Read-only, all-time statistics over the retained trial ledger."""
from collections import defaultdict
from datetime import UTC, datetime
from statistics import median

from .workspace import portfolio
from . import reflection, improvement, frontier, exchange, flow


def report(db, *, flow_index=None):
    """Read one consistent snapshot, including when called inside another transaction."""
    db.execute("SAVEPOINT history_snapshot")
    try:
        return _report(db, flow_index)
    except BaseException:
        # PostgreSQL aborts the transaction on a statement/cursor error.
        # Recover the report's own savepoint before releasing it.
        db.execute("ROLLBACK TO history_snapshot")
        raise
    finally:
        db.execute("RELEASE history_snapshot")


def _report(db, flow_index):
    """Attribute terminal work to its UTC finish day, and matched transfers to the sender."""
    def blank(lab, name):
        return dict(lab=lab, name=name, done=0, failed=0, accepted=0, negative=0,
                    mixed=0, distinct=0, transfers=0, slot_seconds=0.0, median_ms=None, peak=0)

    labs = {lab: blank(lab, entry["name"]) for lab, entry in portfolio(db).items()}
    overall = blank("ALL", "All laboratories")
    periods, routes = {}, {}
    pairs, spans, edges = defaultdict(set), defaultdict(list), defaultdict(list)
    started = db.execute("SELECT min(started) FROM (SELECT started FROM trials UNION ALL SELECT started FROM prior_attempts)").fetchone()[0]
    # A proposal alone is not a checked transfer. Both runs must have completed.
    rows = getattr(db,"stream",db.execute)("""
        SELECT t.lab,t.state,t.review,t.started,t.finished,t.allocated,
               json_extract(t.result,'$.question'),json_extract(t.result,'$.outcome'),
               CASE WHEN p.number=t.number AND p.state='done' THEN p.lab END,p.lab,t.parent,t.id
        FROM trials AS t LEFT JOIN trials AS p ON p.id=t.parent AND p.lab<>t.lab
        WHERE t.state IN ('done','failed')
        UNION ALL SELECT lab,'failed',NULL,started,finished,allocated,NULL,NULL,NULL,NULL,NULL,NULL
        FROM prior_attempts""")
    for lab, state, review, begin, end, slots, question, outcome, sender, origin, parent, job in rows:
        if origin:
            flow.add(routes, origin, lab, state, parent, job)
        stats = labs[lab]
        stats[state] += 1
        if state == "done":
            stats["accepted"] += review == "accepted"
            stats["negative"] += outcome == "Negative"
            stats["mixed"] += outcome == "Mixed"
            pairs[lab].add((question, outcome))
            if sender:
                labs[sender]["transfers"] += 1
        # A recovered failure can lack its finish time. Count it on its claim
        # date without imputing a duration or extending the overlap window.
        stamp = end if end is not None else begin
        if stamp is None:
            continue
        date = datetime.fromtimestamp(stamp, UTC).date().isoformat()
        day = periods.setdefault((date, lab), dict(date=date, lab=lab, done=0, failed=0,
                                                    negative=0, slot_seconds=0.0))
        day[state] += 1
        day["negative"] += state == "done" and outcome == "Negative"
        if begin is not None and end is not None and end >= begin:
            seconds = (end - begin) * slots
            stats["slot_seconds"] += seconds
            day["slot_seconds"] += seconds
            spans[lab].append((end - begin) * 1000)
            if end > begin:
                edges[lab].extend(((begin, 1), (end, -1)))
    overall["active_labs"] = sum(bool(row["done"] or row["failed"]) for row in labs.values())
    for field in ("done", "failed", "accepted", "negative", "mixed", "transfers", "slot_seconds"):
        overall[field] = sum(row[field] for row in labs.values())
    pairs["ALL"] = set().union(*pairs.values())
    spans["ALL"] = [value for values in spans.values() for value in values]
    edges["ALL"] = [edge for group in edges.values() for edge in group]
    for lab, stats in (labs | {"ALL": overall}).items():
        stats["distinct"] = len(pairs[lab])
        if spans[lab]:
            stats["median_ms"] = median(spans[lab])
        active = 0
        for _, delta in sorted(edges[lab]):  # Finish before start at a shared endpoint.
            active += delta
            stats["peak"] = max(stats["peak"], active)
    signals = db.execute("SELECT lab,reason,source,target,time FROM signals ORDER BY time DESC,source,target")
    complete = (flow_index or flow.DiscoveryIndex()).terminal(db, labs, routes)
    return dict(flow=dict(routes=list(routes.values()), complete=complete),
                exchange=exchange.report(db), methods=frontier.report(db), improvement=improvement.report(db), reflection=reflection.report(db), overall=overall, labs=list(labs.values()), periods=[periods[k] for k in sorted(periods)],
                signals=[dict(r) for r in signals], started=started)
