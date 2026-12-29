"""Read-only ATHENA-META studies. Historical associations can nominate a live test.

The unit is a pair of trials in a known protocol. A change in verdict helps
locate a boundary but need not be useful, novel, or causal. A positive result
is NOT the objective. The director independently controls live experiments.
"""
from collections import defaultdict
from hashlib import sha256
import json
import math
from typing import NamedTuple

from . import fieldwork, research, science

DEFINITIVE = ("Positive", "Negative")
LABELS = DEFINITIVE + ("Mixed", "Inconclusive")
BASES = science.LABS
INV = tuple("INV-" + name for name in BASES)
TARGET = "A follow-up changes a positive verdict to negative, or vice versa, within the same protocol."
BOUNDARY = ("Historical associations only. Each model uses disjoint input pairs and the latest third "
            "for validation. A reversal can expose a boundary. It does not prove a discovery or a "
            "scheduling benefit. Qualified choices can enter a separate live comparison.")


class Trial(NamedTuple):
    id: str
    lab: str
    case: int
    parent: str
    started: float
    finished: float
    outcome: str
    highlighted: bool
    protocol: str


def protocol(lab, number):
    """Allow only compatible hypotheses. A layout objective pair is its own protocol."""
    if type(number) is not int or not 0 <= number < science.COUNT + 63 * 128:
        return ""
    if number < science.COUNT:
        return "Single edit" if lab in BASES else ""
    if lab in BASES:
        return "Suffix sweep"
    if lab in INV:
        return "Row alignment"
    return lab if fieldwork.valid(lab) else ""


def _time(t):
    return isinstance(t, (float, int)) and math.isfinite(t) and t >= 0


def decode_packet(raw):
    if isinstance(raw, str):
        try:
            result = json.loads(raw)
            if isinstance(result, dict):
                return result
        except (ValueError, TypeError, RecursionError):
            pass
    return {}


def packet_valid(lab, n, raw, digest, result):
    """Validate immutable packet fields, separately from current row metadata."""
    if not digest or not isinstance(raw, str):
        return False
    try:
        return (result.get("lab") == lab and type(result.get("case")) is int
                and result["case"] == n and result.get("outcome") in LABELS
                and (sha256(raw.encode()).hexdigest() == digest or research.digest(result) == digest))
    except (ValueError, TypeError, RecursionError):
        return False


def observed(key, lab, n, parent, start, end, state, highlight, attempts, outcome, valid):
    """Apply current snapshot metadata; cached packet validity alone grants no authority."""
    if type(n) is not int or key != f"{lab}-{n:05d}":
        return
    kind = protocol(lab, n)
    if state == "queued":
        if kind and not attempts:
            return Trial(key, lab, n, parent, None, None, None, False, kind)
    elif state == "done" and _time(end) and valid:
        return Trial(key, lab, n, parent, start, end, outcome, bool(highlight), kind)


def observation(key, lab, n, parent, start, end, state, raw, digest, highlight, attempts, result):
    """Shared evidence gate for a streamed packet, independent of history counts."""
    valid = state == "done" and _time(end) and type(n) is int and key == f"{lab}-{n:05d}" and packet_valid(lab,n,raw,digest,result)
    return observed(key,lab,n,parent,start,end,state,highlight,attempts,result.get("outcome"),valid)


def _records(db):
    """Check identity before using even pending observations. Never expose the payload."""
    rows = getattr(db,"stream",db.execute)("""SELECT t.id,t.lab,t.number,t.parent,t.started,t.finished,
            t.state,t.result,t.digest,h.trial IS NOT NULL,t.attempts
        FROM trials t LEFT JOIN highlights h ON h.trial=t.id
        WHERE t.state IN ('done','queued') AND t.review IN ('pending','accepted')""")
    for row in rows:
        record = observation(*row, decode_packet(row[7]))
        if record:
            yield record


def _move(parent, child):
    if not child.protocol or child.protocol != parent.protocol or parent.outcome not in DEFINITIVE:
        return
    if child.outcome is not None and child.outcome not in DEFINITIVE:
        return
    if parent.lab != child.lab:
        if parent.case != child.case:
            return
        move = "change predictor"
    else:
        w, s = research.dimensions(child.case)
        old_w, old_s = research.dimensions(parent.case)
        if (w, s) == (old_w, old_s):
            return
        move = "vary step" if w == old_w else "vary width" if s == old_s else "vary both factors"
    return parent.outcome + " → " + move


def _trend(group, rows):
    """Two consecutive, equally sized windows. Do not split timestamp ties."""
    rows = sorted((r for r in rows if r.outcome in DEFINITIVE), key=lambda r: (r.finished, r.id))
    size = min(32, len(rows) // 2)
    if size < 8 or rows[-size-1].finished == rows[-size].finished:
        return
    def rate(window):
        return sum(r.outcome == "Negative" for r in window) / size
    return dict(lab=group[0], protocol=group[1], signal="Share of negative verdicts",
                earlier=rate(rows[-2*size:-size]), recent=rate(rows[-size:]),
                n=size, sample=rows[-1].id)


def _test(group, pairs):
    """Select once on early data. Score the same predictions against a constant-rate model.

    Matching across predictors refers to the same input coordinates. Within
    a recipient and protocol, no width/step may appear in two pairs, even
    as a parent. Hence siblings, chains and reciprocal transfers cannot
    inflate validation support. Keep different objective pairs separate.
    """
    used, dataset = set(), []
    for child, parent, action in sorted(pairs, key=lambda p: (p[0].finished, p[0].id)):
        coords = {child.case, parent.case}
        if used.isdisjoint(coords):
            used.update(coords)
            dataset.append((child.finished, action, child.outcome != parent.outcome, child.id))
    cut = len(dataset)*2//3
    while cut and dataset[cut-1][0] == dataset[cut][0]:
        cut -= 1
    train, held = dataset[:cut], dataset[cut:]
    report = dict(lab=group[0], protocol=group[1], action="Collect more pairs",
                  train=len(train), held=len(held), rate=None, baseline=None,
                  loss=None, baseline_loss=None, active=False,
                  reason="Need 24 earlier and 12 later pairs with distinct inputs.")
    if len(train) < 24 or len(held) < 12:
        return report

    # Laplace smoothing keeps isolated successes/failures away from certainty.
    def probability(values):
        return (1 + sum(values)) / (len(values) + 2)

    by_action = defaultdict(list)
    for _, move, changed, _ in train:
        by_action[move].append(changed)
    choices = [(probability(values), move) for move, values in by_action.items()
               if 8 <= len(values) <= len(train)-8]
    if not choices:
        report["reason"] = "Need at least eight earlier examples each for a move and alternatives."
        return report
    prob, best = max(choices)
    base = probability([v for _, _, v, _ in train])
    other = probability([v for _, move, v, _ in train if move != best])
    preferred = [v for _, move, v, _ in held if move == best]
    rest = [v for _, move, v, _ in held if move != best]
    loss = sum(((prob if move == best else other)-v)**2 for _, move, v, _ in held) / len(held)
    baseline_loss = sum((base-v)**2 for _, _, v, _ in held) / len(held)
    rate = sum(preferred) / len(preferred) if preferred else None
    baseline = sum(bool(v) for _, _, v, _ in held) / len(held)
    report.update(action=best, rate=rate, baseline=baseline, preferred=len(preferred),
                  loss=loss, baseline_loss=baseline_loss, probability=prob, prior=base,
                  first=held[0][3], last=held[-1][3])
    if min(len(preferred), len(rest)) < 6:
        reason = "Need six held-out tests each for the proposed move and alternatives."
    elif prob <= base or rate < baseline + .1:
        reason = "The move needs a ten percentage point advantage on later pairs."
    elif baseline_loss - loss < .01:
        reason = "The forecast did not improve held-out Brier loss by at least 0.01."
    else:
        report["active"] = True
        reason = "Qualified for a prospective test against the existing queue."
    report["reason"] = reason
    return report


def _crossovers(done, queue):
    """Seek a third predictor to test a disagreement at exactly the same input.

    Only already-queued experiments are named here. This is a hypothesis for
    the normal queue, and never a reason to bypass the live trial gate.
    """
    waiting = {(q.protocol, q.case) for q in queue if q.protocol in ("Suffix sweep", "Row alignment")}
    matched = defaultdict(dict)
    for r in done.values():
        pair = (r.protocol, r.case)
        if pair in waiting and r.outcome in DEFINITIVE:
            matched[pair][r.outcome] = max(r.id, matched[pair].get(r.outcome, r.id))
    shown = set()
    for q in sorted(queue, key=lambda r: r.id):
        sample = matched.get((q.protocol, q.case), {})
        if q.lab in shown or len(sample) < 2:
            continue
        shown.add(q.lab)
        w, step = research.dimensions(q.case)
        yield dict(lab=q.lab, trial=q.id, source=sample["Negative"], active=False,
                   title=f"Which predictor does {q.lab} agree with at width {w}, step {step}?",
                   reason=f"{q.protocol} · {sample['Negative']} was negative and "
                          f"{sample['Positive']} was positive. Compare the same condition.")


def _effects(done, children, closures):
    """Describe scientific pathways separately from dated operational decisions."""
    groups = defaultdict(set)
    for trial in done.values():
        groups[trial.outcome].add(trial.id)
    after = {}
    for item in closures:
        if not isinstance(item, dict) or item.get("kind") not in ("Dead end", "Revived", "Reconsidered"):
            continue
        trial = done.get(item.get("trial"))
        if trial and trial.lab == item.get("lab") and _time(item.get("time")):
            groups[item["kind"]].add(trial.id)
            key = item["kind"], trial.id
            after[key] = max(after.get(key,0),item["time"])
    for label, ids in sorted(groups.items()):
        rows = [[child for child in children.get(key, ()) if child.finished > after.get((label,key),-1)]
                for key in ids]
        yield dict(outcome=label, n=len(rows), continued=sum(bool(r) for r in rows),
                   crossed=sum(any(c.lab != done[c.parent].lab for c in r) for r in rows),
                   salvaged=sum(any(c.highlighted for c in r) for r in rows))


def study(db, previous, *, observations=None):
    """Analyse the current snapshot from scratch. A stale policy confers no authority."""
    previous = previous if isinstance(previous, dict) else {}
    done, queue = {}, []
    for r in _records(db) if observations is None else observations:
        if r.outcome is None:
            queue.append(r)
        else:
            done[r.id] = r
    groups, children, pairs = defaultdict(list), defaultdict(list), defaultdict(list)
    for child in done.values():
        group = (child.lab, child.protocol)
        if child.protocol:
            groups[group].append(child)
        parent = done.get(child.parent)
        if not parent or parent.finished >= child.finished:
            continue
        if child.started is not None and (not _time(child.started) or
                child.started < parent.finished or child.started > child.finished):
            continue
        children[parent.id].append(child)
        action = _move(parent, child)
        if action:
            pairs[group].append((child, parent, action))

    trends = [item for group, rows in groups.items() if (item := _trend(group, rows))]
    trends.sort(key=lambda r: (-abs(r["recent"]-r["earlier"]), r["lab"], r["protocol"]))
    fits = {g: _test(g, pairs[g]) for g in sorted(groups)}
    active = {(lab, kind, p["action"]) for (lab, kind), p in fits.items() if p["active"]}
    prior = {(p["lab"], p["protocol"], p["action"]) for p in previous.get("policies", ())
             if isinstance(p, dict) and p.get("active") and all(isinstance(p.get(k), str)
             for k in ("lab", "protocol", "action"))}
    if prior - active:
        decision, reason = "Rolled back", "Withdrew previously qualified moves that no longer pass."
    elif active - prior:
        decision, reason = "Qualified for A/B", "New moves passed retrospective checks and may enter live testing."
    elif active:
        decision, reason = "Retained", "The same moves still qualify for live comparison."
    else:
        decision, reason = "Observing", "No move has qualified. Keep the current queue order."

    ideas, forecasts, choices = {}, {}, defaultdict(list)
    for child in sorted(queue, key=lambda r: r.id):
        parent = done.get(child.parent)
        if not parent or not (action := _move(parent, child)):
            continue
        lab, kind = child.lab, child.protocol
        key = (lab, kind)
        fit = fits.get(key)
        qualified = (lab, kind, action) in active
        if qualified:
            choices[lab].append((fit["probability"], child.id))
            forecasts.setdefault(key, dict(lab=lab, trial=child.id, event="Change of verdict",
                probability=fit["probability"], baseline=fit["prior"], held=fit["held"],
                loss=fit["loss"], baseline_loss=fit["baseline_loss"]))
        if key not in ideas or (qualified and not ideas[key]["active"]):
            width, step = research.dimensions(child.case)
            ideas[key] = dict(lab=lab, source=parent.id, trial=child.id, active=qualified,
                title=f"Will the verdict change at width {width}, step {step}?",
                reason=f"{kind} · {action}. " + ("Test the historical advantage prospectively."
                    if qualified else "Collect evidence under the ordinary queue order."))
    crossovers = []
    for idea in _crossovers(done, queue):
        record = ideas.get((idea["lab"], done[idea["source"]].protocol))
        if record and record["trial"] == idea["trial"]:
            record["reason"] += " " + idea["reason"]
        else:
            crossovers.append(idea)
    return dict(decision=decision, reason=reason, target=TARGET, boundary=BOUNDARY,
                eligible=sum(len(rows) for rows in pairs.values()), policies=list(fits.values()),
                trends=trends, outcomes=list(_effects(done, children, previous.get("_closures", ()))),
                ideas=sorted(ideas.values(), key=lambda x: (not x["active"], x["trial"])) + crossovers,
                forecasts=list(forecasts.values()),
                candidates={lab: [t for _, t in sorted(rows, key=lambda e: (-e[0], e[1]))[:64]]
                            for lab, rows in choices.items()})


def candidates(report, lab):
    """Hints only. The director rechecks membership, age, limits and live eligibility."""
    if not isinstance(report, dict) or not isinstance(report.get("candidates"), dict):
        return []
    result = []
    items = report["candidates"].get(lab)
    if not isinstance(items, list):
        return []
    for identity in items[:64]:
        if isinstance(identity, str) and identity.startswith(lab + "-"):
            number = identity[len(lab)+1:]
            if len(number) == 5 and number.isascii() and number.isdigit() and protocol(lab, int(number)):
                result.append(identity)
    return result


def bonus(report, lab):
    return next(iter(candidates(report, lab)), "")


class Throughput:
    """Control timing-study duty using measured cohort time, not queue length.

    Timing studies need a quiet technical pool. After a timing study, credit
    structural research with four times its measured wall duration before
    another isolation window, if eligible structural work exists. Credit
    is consumed while structural claims occupy the pool, including draining
    and receipt commitment; empty or stopped time does not count. The first timing window still
    requires the established wave of admissions.
    """
    def __init__(self):
        self.credit = 0.0
        self.last = None
        self.phase_active = False
        self.timing_started = None

    def observe(self, now, phase_active):
        if self.last is not None and self.phase_active:
            self.credit = max(0.0, self.credit - max(0.0, now-self.last))
        self.last, self.phase_active = now, phase_active

    def start_timing(self, now):
        self.timing_started = now

    def finish_timing(self, now):
        if self.timing_started is not None:
            self.credit = 4 * max(0.0, now-self.timing_started)
            self.timing_started = None

    def timing_due(self, admitted, wave, eligible):
        return not eligible or (admitted >= wave and self.credit <= 0)


class ProjectionBudget:
    """Adapt to receipt pressure, not absolute latency alone."""
    def __init__(self):
        self.limit=8
        self.contested=False

    def select(self,ready):
        if not self.contested and ready>=8:
            self.limit=max(self.limit,min(32,ready//2))
        return min(ready,self.limit)

    def observe(self, elapsed, committed, backlog=0):
        self.contested=not committed
        if not committed:
            self.limit=max(1,self.limit//2)
        elif backlog>=8:
            # A slow successful commit still amortises its writer acquisition.
            self.limit=max(4,min(32,max(self.limit,backlog//2)))
        elif elapsed>.15:
            self.limit=max(1,self.limit//2)
        elif elapsed<.05 and committed>=self.limit:
            self.limit=min(32,self.limit*2)
