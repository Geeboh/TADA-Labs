"""Build competing operational functions from a closed set of source expressions.

All names, operators and literals come from this installed module. The model can
prioritise a search. It cannot provide syntax, an import, a path or a command.
"""
import errno
import json
from pathlib import Path
from types import SimpleNamespace

SQL = ("Database contention", "Performance")
_BACKOFF = {
    "original": "(50, 100, 200, 400, 800)",
    "staged": "(15, 35, 70, 135, 270, 505, 870)",
    "linear": "tuple(30 + 80 * i for i in range(7))",
    "geometric": "tuple(min(950, 20 * 2 ** i) for i in range(7))",
    "hybrid": "(10, 25, 55, 110, 260, 530, 880) if busy_ms < 100 else (15, 40, 120, 280, 540, 900)",
    "plateau": "(25, 65, 145, 275, 470, 470, 470)",
    "late-budget": ("(15, 35, 70, 135, 250, 480, 850, 860) if busy_ms < 100 "
                    "else (15, 35, 70, 135, 250, 910, 1010)"),
}
_PRESSURE = {
    "original": "demand",
    "reserve-third": "(cap + 2) // 3",
    "reserve-half": "(cap + 1) // 2",
    "double": "2 * demand",
    "solo": "cap",
    "tiered": "(cap + 1) // 2 if demand == 1 else cap",
}
_DISCONNECT = {
    "original": "False",
    "errno-set": "error.errno in (errno.ENOTCONN, errno.ETIMEDOUT, errno.ESHUTDOWN)",
    "errno-map": "{errno.ENOTCONN: True, errno.ETIMEDOUT: True, errno.ESHUTDOWN: True}.get(error.errno, False)",
    "errno-match": "error.errno == errno.ENOTCONN or error.errno in (errno.ESHUTDOWN, errno.ETIMEDOUT)",
}
STRATEGIES = {**{kind: tuple(_BACKOFF)[1:] for kind in SQL},
              "Timeout": tuple(_PRESSURE)[1:], "HTTP disconnect": tuple(_DISCONNECT)[1:]}
DIAGNOSIS = {
    "Database contention": "Test whether writers outlive the shared transaction retry budget.",
    "Performance": "Measure excess wait after brief writer conflicts across all transaction callers.",
    "Timeout": "Model contention from overlapping trials in the same repeatedly timing-out workload.",
    "HTTP disconnect": "Reproduce unclassified client socket shutdown errors in the server error handler.",
}


def render(retry="original", extra=0, timeout="original", http="original"):
    """Produce an entire, canonical source file from an allowlisted design."""
    if (type(extra) is not int or extra not in (0, 60, 120, 180)
            or (extra and retry == "original") or retry not in _BACKOFF
            or timeout not in _PRESSURE or http not in _DISCONNECT):
        raise ValueError("unknown operational design")
    # Use names from the trusted vocabulary even for the metadata.
    retry, timeout, http = (next(key for key in choices if key == value) for choices, value in
                            ((_BACKOFF, retry), (_PRESSURE, timeout), (_DISCONNECT, http)))
    design = json.dumps([retry, extra, timeout, http])
    if extra and retry == "late-budget":
        schedule = (f"schedule = {_BACKOFF[retry]}\n"
                    f"    return schedule[:-1] + (schedule[-1] + {extra},)")
    elif extra:
        schedule = (f"schedule = {_BACKOFF[retry]}\n"
                    f"    return tuple(delay + ({extra} if index >= 4 else 0) for index, delay in enumerate(schedule))")
    else:
        schedule = f"return {_BACKOFF[retry]}"
    errors = "return False" if http == "original" else (
        "if not isinstance(error, OSError):\n        return False\n    return " + _DISCONNECT[http])
    reserve = "return demand" if timeout == "original" else (
        f"proposed = {_PRESSURE[timeout]}\n    return max(demand, min(proposed, cap, slots // 2))")
    return f'''"""Operational policies. Generated and verified by ATHENA-ENGINEERING."""
DESIGN = {design}
import errno


def delays(busy_ms):
    """Backoff in milliseconds only after a complete transaction rolls back."""
    {schedule}


def disconnected(error):
    if isinstance(error, (BrokenPipeError, ConnectionResetError, ConnectionAbortedError)):
        return True
    {errors}


def reserve(demand, cap, slots):
    """First attempts in a workload with recent repeated overlapping timeouts."""
    {reserve}
'''


def installed():
    return Path(__file__).with_name("operating_policy.py").read_text(encoding="utf8")


def _design(source):
    if type(source) is not str or len(source) > 2048:
        raise ValueError("invalid operational source")
    design = json.loads(source.splitlines()[1].removeprefix("DESIGN = "))
    if type(design) is not list or len(design) != 4 or render(*design) != source:
        raise ValueError("noncanonical operational source")
    return design


def _change(old, kind, name, extra):
    retry, previous, timeout, http = old
    if kind in SQL:
        retry, previous = name, extra
    elif kind == "Timeout":
        timeout = name
    elif kind == "HTTP disconnect":
        http = name
    return render(retry, previous, timeout, http)


def validate(kind, source):
    """Permit one targeted change only, keeping all other installed repairs."""
    if kind not in STRATEGIES or type(source) is not str:
        return False
    before = installed()
    old = _design(before)
    return source != before and any(source == _change(old, kind, name, extra)
                                    for name in STRATEGIES[kind] for extra in (0, 60, 120, 180))


def policy(source):
    """Exercise only our trusted renderer's output. Never execute supplied source."""
    canonical = render(*_design(source))
    namespace = {}
    exec(compile(canonical, "<installed operational grammar>", "exec"), namespace)
    return SimpleNamespace(**{key: namespace[key] for key in ("delays", "reserve", "disconnected")})


def _score(kind, functions):
    if kind in SQL:
        # Time zero is the first failed write, immediately after rollback.
        # Use synthetic busy snapshots, where SQLite cannot wait in place.
        waits = functions.delays(0)
        released = (6, 11, 31, 57, 92, 116, 180, 240, 410, 870)
        if kind == "Database contention":
            released += (1570, 1780, 2010, 2150, 2400, 2500, 2700, 2850)
        total = 0
        for hold in released:
            elapsed = 0
            for delay in waits:
                elapsed += delay
                if elapsed >= hold:
                    break
            total += elapsed - hold if elapsed >= hold else 10000
        return total
    if kind == "HTTP disconnect":
        return sum(not functions.disconnected(OSError(code, "client shutdown"))
                   for code in (errno.ENOTCONN, errno.ETIMEDOUT, errno.ESHUTDOWN))
    # Synthetic timeouts if three or more workers share one constrained lab.
    # Penalise over-reservation as well as unsafe concurrency.
    return sum(100 * max(0, cap // functions.reserve(1, cap, slots)-2)
               + functions.reserve(1, cap, slots) for cap, slots in ((4,8), (6,10), (8,16)))


def develop(kind, level, suggestions=()):
    """Smaller scores are better. Discover critical cases on separate probes."""
    if kind not in STRATEGIES:
        return []
    level = min(3, max(1, int(level)))
    names = STRATEGIES[kind]
    order = list(dict.fromkeys([s for s in suggestions if type(s) is str and s in names]+list(names)))
    before = installed()
    baseline = _score(kind, policy(before))
    old = _design(before)
    result = []
    for name in order:
        variants = (0, 60, 120, 180)[:level+1] if kind in SQL else (0,)
        choices = []
        for extra in variants:
            source = _change(old, kind, name, extra)
            if source == before:
                continue
            score = _score(kind, policy(source))
            choices.append(dict(strategy=name, source=source, diagnosis=DIAGNOSIS[kind],
                                baseline=baseline, score=score, qualified=score < baseline,
                                variants=len(variants), fixture="Synthetic mechanism replay"))
        if choices:
            result.append(min(choices, key=lambda x: x["score"]))
        if level < 3 and len(result) >= level+2:
            break
    return sorted(result, key=lambda x: x["score"])


def timeout_weights(db, lab, now):
    """Require repeated observed contention, including attempts since retried.

    Restrict to the same inexpensive class and same lab. Prefer the latest
    matching timed attempt at or before each lesson. Bound the lookback so
    normal dispatch never traverses the complete trial history.
    """
    limits = db.execute("SELECT cap, slots FROM labs CROSS JOIN director WHERE lab=?", (lab,)).fetchone()
    if not limits or limits[0] < 3 or limits[1] < 4:
        return []
    # Timeout lessons precede the UPDATE marking the attempt finished by a few
    # milliseconds. Running attempts can supply overlap but cannot be victims.
    symptoms = db.execute("""SELECT 1 FROM lessons WHERE lab=? AND kind='Timeout'
                         AND time BETWEEN ? AND ? LIMIT 1 OFFSET 1""",(lab,now-900,now)).fetchone()
    if not symptoms:
        return []
    shared = db.execute("""WITH attempts AS MATERIALIZED (
        SELECT id AS trial,started,finished FROM trials WHERE lab=? AND state='running'
        UNION ALL
        SELECT * FROM (SELECT id,started,finished FROM trials WHERE lab=? AND finished>=?
                       ORDER BY finished DESC LIMIT 512)
        UNION ALL
        SELECT * FROM (SELECT trial,started,finished FROM prior_attempts WHERE lab=? AND finished>=?
                       ORDER BY finished DESC LIMIT 512)
        ), affected AS (
        SELECT DISTINCT a.trial FROM lessons l JOIN attempts a ON a.trial=l.trial
        JOIN trials t ON t.id=l.trial AND t.weight=1
        WHERE l.lab=? AND l.time BETWEEN ? AND ? AND l.kind='Timeout'
        AND l.time BETWEEN a.started AND a.finished
        AND EXISTS (SELECT 1 FROM attempts other WHERE other.trial!=a.trial AND
            other.started < a.finished AND (other.finished IS NULL OR other.finished>a.started))
        LIMIT 2)
        SELECT count(*) FROM affected""", (lab, lab, now-900, lab, now-900, lab, now-900, now)).fetchone()[0]
    return [1] if shared == 2 else []
