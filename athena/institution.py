"""Reconstruct research history from a read-only, consistent director snapshot.

Everything here describes *recorded activity*. In particular, a terminal vertex
in the current graph says nothing about whether a topic has been abandoned.
"""
from bisect import bisect_right
from collections import Counter, defaultdict, deque
from math import ceil
import re
from statistics import median

from . import fieldwork, methods, meta, science, workspace


_METRICS = ("ideas topics hypotheses labs done positive negative mixed inconclusive "
            "other rejected accepted failed findings rules transfers leaves slot_seconds timed").split()
_FINGERPRINT = re.compile("[0-9a-f]{64}")
_RESULTS = {"Positive": "positive", "Negative": "negative", "Mixed": "mixed",
            "Inconclusive": "inconclusive"}
# Use the same UTC boundaries in the institutional and per-programme charts.
_STEPS = (60, 300, 900, 3600, 10800, 21600, 43200, 86400, 604800, 2592000, 31536000)


def _bins(db):
    first, last = db.execute("""SELECT min(finished),max(finished) FROM trials
        WHERE state IN ('done','failed') AND finished BETWEEN 0 AND 253402300799""").fetchone()
    if first is None:
        return range(0), 60
    step = next((n for n in _STEPS if last // n - first // n < 96), 3153600000)
    return range(int(first // step)*step, (int(last // step)+1)*step, step), step


class _Activity:
    def __init__(self):
        self.counts = Counter(dict.fromkeys(_METRICS, 0))
        self.counts.update(dict.fromkeys(("queued", "running", "salvaged", "undated",
                                          "repeated_conditions", "unknown_conditions",
                                          "programmes", "untimed", "unallocated"), 0))
        self.distinct = defaultdict(set)
        self.seconds = []
        self.series = defaultdict(Counter)
        self.latest = self.terminal = None

    def tally(self, data, bucket, firsts, fingerprint, seconds):
        self.counts.update(data)
        if bucket is not None:
            self.series[bucket].update(data)
        if seconds is not None:
            self.seconds.append(seconds)
        if data.get("done"):
            if fingerprint is None:
                self.counts["unknown_conditions"] += 1
            elif fingerprint in self.distinct["inputs"]:
                self.counts["repeated_conditions"] += 1
            else:
                self.distinct["inputs"].add(fingerprint)
            for key, value in firsts:
                if value and value not in self.distinct[key]:
                    self.distinct[key].add(value)
                    self.counts[key] += 1
                    if bucket is not None and key in _METRICS:
                        self.series[bucket][key] += 1

    def output(self, bins):
        timed = sorted(self.seconds)
        data = dict(self.counts, unique_conditions=len(self.distinct["inputs"]),
                    p50=median(timed) if timed else None,
                    p95=timed[ceil(.95*len(timed))-1] if timed else None,
                    dead_ends=None, revived=None)
        data["latency"] = []
        start = 0
        for upper in (.01, .1, .5, 1, 5, 10, 30, 60, None):
            stop = bisect_right(timed, upper) if upper else len(timed)
            data["latency"].append(dict(upper=upper, count=stop-start))
            start = stop
        timeline = []
        if self.series:
            for stamp in bins:
                row = self.series[stamp]
                timeline.append(dict(time=stamp, **{k: row[k] for k in _METRICS}))
        return data, timeline


def _methods(db, admitted):
    # Sequence IDs can have holes after corrections. A cursor of 500 is
    # therefore not proof of 500 scanned observations.
    searches, tested, withdrawn = db.execute("""SELECT count(*),coalesce(sum(tested),0),
        count(*) FILTER (WHERE decision='withdrawn') FROM extraction_rounds""").fetchone()
    matches, counterexamples = db.execute("""SELECT count(*) FILTER (WHERE matches=1),
        count(*) FILTER (WHERE matches=0) FROM extraction_evidence""").fetchone()
    # Count source ranks once across all detector positions, including gaps.
    detectors, scanned, sources = db.execute("""
        WITH positions AS (
            SELECT seq AS pos, 1 AS source_count, 0 AS detector_count FROM extraction_sources
            UNION ALL SELECT pos, 0, 1 FROM extraction_methods
        ), coverage AS (
            SELECT detector_count, sum(source_count) OVER (ORDER BY pos
                RANGE BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS covered FROM positions
        )
        SELECT coalesce(sum(detector_count),0), coalesce(sum(detector_count*covered),0),
               coalesce(max(covered),0) FROM coverage""").fetchone()
    return dict(rounds=db.execute("SELECT count(*) FROM method_rounds").fetchone()[0],
                admitted=admitted, detectors=detectors, searches=searches, tested=tested, withdrawn=withdrawn,
                matches=matches, counterexamples=counterexamples, scanned=scanned,
                remaining=sources*detectors-scanned, skipped=scanned-matches-counterexamples)


# The packet stream is intentionally unordered. Sorting payloads on disk,
# parsing a large TOAST value five times as JSONB, then reading it again in
# the policy pass are all unnecessary. The ordered history join is narrow.
_PACKETS = """SELECT id,lab,number,parent,started,finished,state,result,digest,attempts,review
    FROM trials WHERE state IN ('done','queued')"""
_TRIALS = """
SELECT t.id,t.lab,t.number,t.parent,t.state,t.review,t.started,t.finished,t.allocated,t.hypothesis,
       p.lab,p.number,coalesce(c.n,0)
FROM trials t LEFT JOIN trials p ON p.id=t.parent AND p.state='done'
LEFT JOIN (SELECT parent,count(*) AS n FROM trials WHERE parent IS NOT NULL GROUP BY parent) c
    ON c.parent=t.id
ORDER BY CASE WHEN t.finished BETWEEN 0 AND 253402300799 THEN t.finished ELSE 253402300800 END,t.id
"""


def _narrow_stream(db, statement):
    """Amortize PostgreSQL fetches for metadata, never large packet payloads."""
    if hasattr(db,"stream"):
        return db.stream(statement, fetch_rows=128)
    return db.execute(statement)


def _packets(db, observations, highlights, progress):
    fields = {}
    for i, row in enumerate(getattr(db,"stream",db.execute)(_PACKETS), 1):
        identity, lab, case, parent, start, end, state, raw, digest, attempts, review = row
        result = meta.decode_packet(raw)
        if state == "done":
            fields[identity] = tuple(result.get(k) if isinstance(result.get(k),str) else None
                                     for k in ("question","outcome","input_sha256","decision"))
        if observations is not None and review in ("pending","accepted"):
            record = meta.observation(identity, lab, case, parent, start, end, state, raw, digest,
                                      identity in highlights, attempts, result)
            if record:
                observations.append(record)
        if i % 4096 == 0:
            progress("packet verification", i)
    return fields


def _edge(source, target):
    return dict(source=source, target=target, sent=0, done=0, failed=0, positive=0, negative=0,
                matched=0, checks=0, findings=0, rejected=0, examples=[])


def _topic(lab, question):
    return dict(lab=lab, question=question[:300], done=0, positive=0, negative=0, leaves=0,
                families=set(), example=None, sweep=0)


def _report(db, tracked_questions, observations, progress, analytics_base, analytics_metrics):
    progress("history indexes")
    bins, interval = _bins(db)
    specs = workspace.portfolio(db)
    states = {lab: dict(enabled=bool(enabled), paused=bool(paused), blocked=bool(blocked))
              for lab, enabled, paused, blocked in db.execute("SELECT lab,enabled,paused,blocked FROM labs")}
    total = _Activity()
    stats = {lab: _Activity() for lab in states}
    links, topics = {}, {}
    lineage, terminal = deque(maxlen=48), deque(maxlen=24)
    rules = defaultdict(list)
    for trial, rule in _narrow_stream(db,"""SELECT e.trial,e.rule FROM rule_evidence e
            JOIN trials t ON t.id=e.trial AND e.digest=t.digest
            WHERE t.state='done' AND t.review!='rejected'"""):
        rules[trial].append(rule)
    highlights, useful = {}, set()
    for identity, family, parent in db.execute("""SELECT t.id,h.family,t.parent FROM highlights h
            JOIN trials t ON t.id=h.trial WHERE t.state='done' AND t.review!='rejected'"""):
        highlights[identity] = family
        if parent:
            useful.add(parent)
    checks = {row[0] for row in db.execute("SELECT target FROM cross_checks")}
    incoming, outgoing = Counter(), Counter()
    admitted = 0
    oldest_pending=None
    progress("packet verification")
    if analytics_base is not None:
        from . import analytics
        fields = analytics.packets(analytics_base,db,observations,highlights,progress,
                                   analytics_metrics,_packets)
    else:
        fields = _packets(db, observations, highlights, progress)
    progress("lineage aggregation")
    for (identity, lab, number, parent, state, review, start, end, slots, hypothesis,
         sender, source_case, children) in _narrow_stream(db,_TRIALS):
        item = stats[lab]
        done = state == "done"
        question, outcome, fingerprint, decision = fields.pop(identity, (None,)*4)
        if not isinstance(question, str):
            question = ""
        if not isinstance(fingerprint, str) or not _FINGERPRINT.fullmatch(fingerprint):
            fingerprint = None
        category = _RESULTS.get(outcome, "other") if isinstance(outcome, str) else "other"
        family = highlights.get(identity)
        cross = sender and sender != lab
        if cross:
            key = sender, lab
            if key not in links:
                links[key] = _edge(sender, lab)
            edge = links[key]
            incoming[lab] += 1
            outgoing[sender] += 1
            edge["sent"] += 1
            edge["checks"] += identity in checks
            edge["failed"] += state == "failed"
            if done:
                edge["done"] += 1
                edge["matched"] += source_case == number
                edge["rejected"] += review == "rejected"
                edge["positive"] += category == "positive"
                edge["negative"] += category == "negative"
                edge["findings"] += bool(family)
                edge["examples"] = [dict(source=parent, target=identity)] + edge["examples"][:2]
        if state in ("queued", "running"):
            item.counts[state] += 1
            total.counts[state] += 1
            continue
        if state not in ("done", "failed"):
            continue
        if not isinstance(end, (int, float)) or not 0 <= end <= 253402300799:
            end = None
        bucket = int(end // interval)*interval if end is not None else None
        seconds = None
        data = {state: 1}
        if end is None:
            data["undated"] = 1
        if end is not None and isinstance(start, (float, int)) and 0 <= start <= end:
            seconds = end-start
            data["timed"] = 1
            if isinstance(slots, int) and slots > 0:
                data["slot_seconds"] = seconds*slots
            else:
                data["unallocated"] = 1
        else:
            data["untimed"] = 1
        firsts = []
        if done:
            if review not in ("accepted","rejected") and end is not None:
                oldest_pending=end if oldest_pending is None else min(oldest_pending,end)
            data[category] = 1
            if review in ("rejected", "accepted"):
                data[review] = 1
            if not parent:
                data["ideas"] = 1
            if not children:
                data["leaves"] = 1
            if cross:
                data["transfers"] = 1
            if category == "negative" and identity in useful and review != "rejected":
                data["salvaged"] = 1
            admitted += lab == methods.LAB and decision == "admitted" and review != "rejected"
            firsts = [("topics", question), ("labs", lab), ("hypotheses", hypothesis),
                      ("programmes", specs.get(lab, {}).get("programme")), ("findings", family)]
            firsts.extend(("rules", rule) for rule in rules.get(identity, ()))
            if question:
                key = lab, question
                if key not in topics:
                    topics[key] = _topic(*key)
                topic = topics[key]
                topic["done"] += 1
                topic["positive"] += category == "positive"
                topic["negative"] += category == "negative"
                topic["leaves"] += not children
                if family:
                    topic["families"].add(family)
                topic["example"] = identity
                topic["sweep"] += (isinstance(number, int) and science.COUNT <= number < science.COUNT+63*128
                                   and review != "rejected")
            if end is not None:
                item.latest, item.terminal = end, identity
                example = dict(id=identity, lab=lab, outcome=category.capitalize(),
                               question=question[:300], time=end)
                lineage.append(dict(example, parent=parent, children=children))
                if not children:
                    terminal.append(example)
        for group in (total, item):
            group.tally(data, bucket, firsts, fingerprint, seconds)

    totals, series = total.output(bins)
    totals["oldest_pending_finished"]=oldest_pending
    labs, directions = [], []
    for lab, item in stats.items():
        data, timeline = item.output(bins)
        data["fields"] = int(fieldwork.valid(lab))
        spec = specs.get(lab, {})
        labs.append(dict(data, lab=lab, name=spec.get("name", lab), programme=spec.get("programme", ""),
                         inbound=incoming[lab], outbound=outgoing[lab], series=timeline, **states[lab]))
        if data["done"]:
            directions.append(dict(lab=lab, latest=item.latest, terminal=item.terminal, **states[lab],
                                   **{k: data[k] for k in ("done", "failed", "queued", "running")}))
    totals["fields"] = sum(x["fields"] for x in labs)
    for topic in topics.values():
        lab = stats[topic["lab"]]
        topic["findings"] = len(topic.pop("families"))
        topic["dormant"] = not (lab.counts["queued"] or lab.counts["running"])
        topic["exhausted"] = topic.pop("sweep") == 63*128
    progress("detector coverage")
    return dict(totals=totals, labs=labs, directions=directions, interval=interval, series=series,
                links=sorted(links.values(), key=lambda x: (-x["sent"], x["source"], x["target"])),
                topics=sorted(topics.values(), key=lambda x: (-x["done"], x["lab"], x["question"]))[:64],
                decision_questions=sorted(tracked_questions),
                decision_topics=sorted((t for t in topics.values() if t["question"] in tracked_questions),
                                       key=lambda t: (t["question"], t["lab"])),
                lineage=list(reversed(lineage)), terminal=list(reversed(terminal)),
                methods=_methods(db, admitted), notes=[
                    "Ideas use completed root trials as a proxy. Original idea creation dates were not recorded.",
                    "Topics and hypotheses count distinct text. Findings are editorial families. Rules count indexed rule IDs.",
                    "Bins use UTC finish times. First appearances use the earliest dated completion. Undated trials count only in totals.",
                    "Outcomes include rejected trials. Current highlights and rule witnesses exclude rejections. Reviews are shown at trial time.",
                    "A transfer is a completed child in another lab. Matched cases share a number. Formal cross-checks are a subset.",
                    "Leaves have no assigned child today. Salvage counts unrejected negative parents with a highlighted child.",
                    "Elapsed times use final attempts on completed and failed trials. Slot cost needs a recorded allocation.",
                    "Repeated input fingerprints include intentional replications. They do not prove wasted work.",
                ])


def report(db, *, tracked_questions=(), observations=None, progress=lambda *args: None,
           analytics_base=None, analytics_metrics=None):
    """One consistent snapshot, also inside an existing read-only transaction."""
    db.execute("SAVEPOINT institutional_history")
    try:
        return _report(db, frozenset(tracked_questions), observations, progress, analytics_base,
                       analytics_metrics if analytics_metrics is not None else {})
    except BaseException:
        # PostgreSQL aborts the transaction on a statement/cursor error.
        # Recover the report's own savepoint before releasing it.
        db.execute("ROLLBACK TO institutional_history")
        raise
    finally:
        db.execute("RELEASE institutional_history")
