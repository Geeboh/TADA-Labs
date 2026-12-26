"""Induce data-only detectors of exact relationships in recorded measurements.

A detector projects two independent observables, applies a short difference
stencil, then tests a relation *within* each series. Coefficients of individual
lines are learned per series. No generator, prose, or stored verdict is run.
"""
from fractions import Fraction
from itertools import combinations, product
from math import comb
from random import Random

from . import fieldwork, methods, research, science


FEATURES = {
    "suffix": {
        "edits": "edited samples",
        "partial": "samples in the partial row (edits modulo width)",
        "widths": "sum of strip bit widths",
        "weighted": "sum of strip bit widths weighted by strip height",
        "peak": "largest strip bit width",
        "tail": "final strip bit width",
        "changed": "strips whose bit width differs from the unedited frame",
    },
    "layout": {
        "rows": "rows per frame",
        "count": "number of frames",
        "largest": "largest frame in bytes",
        "total": "sum of frame lengths in bytes",
        "last": "final frame in bytes",
    },
    "transfer": {
        "raw": "identity control bytes", "left": "left predictor bytes",
        "up": "upper predictor bytes", "best": "smallest of the three control costs in bytes",
    },
}
TARGETS = {
    "suffix": {"bytes": "complete frame bytes"},
    "layout": {key: label + " in bytes" for key, label in fieldwork.OBJECTIVES.items()},
    "transfer": {"bytes": "learned predictor bytes", "control": "suffix edit bytes",
                 "intervention": "ranked edit bytes"},
}
SCOPE = {
    "suffix": "one suffix sweep, indexed by edit count",
    "layout": "one fixture at a time, ordered by rows per frame",
    "transfer": "the clean and noisy recipient frames for one predictor",
}
TESTS = {
    "order": ("Same ordering", "sign(Yᵢ − Yⱼ) = sign(Xᵢ − Xⱼ)",
              "A lower X identifies a lower Y, including agreement on ties."),
    "reverse": ("Opposite ordering", "sign(Yᵢ − Yⱼ) = −sign(Xᵢ − Xⱼ)",
                "Larger X identifies lower Y, with the same ties."),
    "line": ("Constant rate", "Yᵢ = aXᵢ + b, a ≠ 0",
             "Two distinct X values and their costs suffice to interpolate the other measured points."),
    "minimum": ("Shared minima", "argmin X = argmin Y",
                "Checking the smallest X values singles out exactly the smallest Y values."),
    "maximum": ("Shared peaks", "argmax X = argmax Y",
                "The largest X values locate all and only the peaks in Y."),
}
# Difference order, lag in index units or one full row, optional absolute value.
STENCILS = {
    "level": (0, False, False), "change": (1, False, False),
    "magnitude": (1, False, True), "curvature": (2, False, False),
    "row": (1, True, False), "row-magnitude": (1, True, True),
    "row-curvature": (2, True, False),
}


def _legal(source, x, y, transform, test):
    return (source in FEATURES and x in FEATURES[source] and y in TARGETS[source]
            and test in TESTS and transform in STENCILS
            and (source == "suffix" or not STENCILS[transform][1])
            and (source != "transfer" or (transform == "level" and test in ("order", "reverse")))
            and (source != "layout" or transform == "level" or
                 (transform in ("change", "magnitude") and test in ("order", "reverse"))))


def describe(method):
    keys = {"source", "x", "y", "transform", "test"}
    if (type(method) is not dict or method.keys() != keys
            or not all(type(v) is str and len(v) <= 20 for v in method.values())
            or not _legal(**method)):
        raise ValueError("invalid relationship detector")
    s, t = method["source"], method["transform"]
    x, y = FEATURES[s][method["x"]], TARGETS[s][method["y"]]
    title, formula, implication = TESTS[method["test"]]
    order, row, absolute = STENCILS[t]
    lag = "a full row of edits" if row else "one index step"
    operation = ("levels" if not order else ("absolute " if absolute else "") +
                 ("second differences" if order == 2 else "differences") + " over " + lag)
    return dict(title=f"{title} for {x} and {y} · {operation}", formula=formula,
                implication=implication, variables=f"X and Y are {operation} of {x} and {y}, respectively.",
                boundary=f"Synthetic data only, {SCOPE[s]}. Use every available point with all required "
                         "neighbours. The relationship applies within each series and can fail on new inputs.")


def _int(value, low=0, high=1_000_000):
    if type(value) is not int or not low <= value <= high:
        raise ValueError("invalid measurement")
    return value


def _source(result):
    if type(result) is dict:
        lab, case = result.get("lab"), result.get("case")
        if type(lab) is str and type(case) is int:
            if fieldwork.valid(lab):
                return "layout"
            if lab in science.LABS and case > methods.OFFSET:
                return "transfer"
            if lab.removeprefix("INV-") in science.LABS:
                return "suffix"


def cohort(result):
    """Group shared inputs regardless of base, derived, or field-lab identity."""
    record = _series(_source(result), result)
    return record and record[0]


def _series(source, result):
    """Return (input cohort, series) with points indexed by their actual positions."""
    if not source or source != _source(result):
        return
    try:
        lab, case, rows = result["lab"], _int(result["case"], 0, 2**63-1), result["measurements"]
        if type(lab) is not str or type(rows) is not list or not 2 <= len(rows) <= 65:
            return
        if source == "transfer":
            if len(rows) != 2:
                return
            stress = result["stress"]
            if type(stress) is not list or len(stress) != 2:
                return
            values = {}
            for i, (r, arm) in enumerate(zip(rows, stress)):
                if r["input_sha256"] != arm["input_sha256"]:
                    return
                cols = {k: _int(r[k], 1) for k in ("bytes", "raw", "up", "left")}
                cols["best"] = min(cols[k] for k in ("raw", "up", "left"))
                cols.update({k: _int(arm[k], 1) for k in ("control", "intervention")})
                values[i] = cols
            return (lab, case), {lab: values}
        n, step = research.dimensions(case)
        groups = {}
        if source == "layout":
            if len(rows) > 9:
                return
            for r in rows:
                fixture = r["fixture"]
                if fixture not in science.LABS:
                    return
                group = groups.setdefault(fixture, {})
                height = n * (2 if fixture == "LAB-003" else 1)
                size = _int(r["rows"], 1, height)
                lengths = r["lengths"]
                if (type(lengths) is not list or len(lengths) != (height+size-1)//size
                        or size in group or (_int(r["width"]), _int(r["step"])) != (n, step)):
                    return
                lengths = [_int(v, 1) for v in lengths]
                group[size] = dict(rows=size, count=len(lengths), largest=max(lengths),
                                   total=sum(lengths), last=lengths[-1],
                                   **{k: _int(r[k], 1) for k in fieldwork.OBJECTIVES})
            groups = {f: dict(enumerate(g[k] for k in sorted(g))) for f, g in groups.items()}
        else:
            values = {}
            base = next(r["bits_per_strip"] for r in rows if r["outliers"] == 0)
            if type(base) is not list or len(base) != (n+3)//4:
                return
            for r in rows:
                bits = r["bits_per_strip"]
                k = _int(r["outliers"], 0, min(64, n*n))
                if (type(bits) is not list or len(bits) != len(base) or k in values or
                        (_int(r["width"]), _int(r["step"])) != (n, step)):
                    return
                widths = [_int(v, 0, 8) for v in bits]
                values[k] = dict(edits=k, partial=k % n, widths=sum(widths), peak=max(widths),
                                 weighted=sum(w * min(4, n-4*i) for i, w in enumerate(widths)),
                                 tail=widths[-1], changed=sum(a != b for a, b in zip(widths, base)),
                                 bytes=_int(r["bytes"], 1))
            groups[lab] = values
        return (n, step), groups
    except (KeyError, TypeError, ValueError, IndexError, StopIteration):
        return None


def _project(method, width, group, reference=False):
    order, by_row, absolute = STENCILS[method["transform"]]
    lag = width if by_row else 1
    axes = method["x"], method["y"]
    if reference:
        # Direct binomial stencil rather than differencing intermediate arrays.
        data = {i: [sum((-1)**j * comb(order, j) * group[i-j*lag][key]
                        for j in range(order+1)) for key in axes]
                for i in group if all(i-j*lag in group for j in range(order+1))}
    else:
        data = {i: [row[k] for k in axes] for i, row in group.items()}
        for _ in range(order):
            data = {i: [x-u, y-v] for i, (x, y) in data.items() if i-lag in data
                    for u, v in [data[i-lag]]}
    return [[abs(v) for v in data[i]] if absolute else data[i] for i in sorted(data)]


def _test(test, points):
    """None for insufficient variation. A flat axis against a varying one can refute."""
    if len(points) < 2:
        return
    xs, ys = zip(*points)
    if len(set(xs)) == len(set(ys)) == 1:
        return
    if test in ("minimum", "maximum"):
        if len(points) < 3:
            return
        pick = min if test == "minimum" else max
        x0, y0 = pick(xs), pick(ys)
        return all((x == x0) == (y == y0) for x, y in points)
    if test == "line":
        if len(set(xs)) < 3:
            # Two points determine a line without testing it. A repeated
            # abscissa with conflicting costs can still disprove the claim.
            if len(set(xs)) != len(set(ys)) or len(set(zip(xs, ys))) > len(set(xs)):
                return False
            return
        x0, y0 = min(points)
        x1, y1 = max(points)
        return y1 != y0 and all((y-y0)*(x1-x0) == (x-x0)*(y1-y0) for x, y in points)
    ordered = sorted(points)
    return all((y == b if x == a else y < b if test == "order" else y > b)
               for (x, y), (a, b) in zip(ordered, ordered[1:]))


def _reference(test, points):
    """Independent predicate using all pairs, a rational slope or extremum indices."""
    if len({tuple(p) for p in points}) < 2:
        return
    if test in ("minimum", "maximum"):
        if len(points) < 3:
            return
        sign = 1 if test == "minimum" else -1

        def indices(axis):
            return {i for i, p in enumerate(points) if all(sign*(p[axis]-q[axis]) <= 0 for q in points)}
        return indices(0) == indices(1)
    if test == "line":
        if len({p[0] for p in points}) < 3:
            if any((x == u) != (y == v) for (x, y), (u, v) in combinations(points, 2)):
                return False
            return
        x0, y0 = points[0]
        x1, y1 = next(p for p in points if p[0] != x0)
        rate = Fraction(y1-y0, x1-x0)
        return bool(rate) and all(y == y0 + rate*(x-x0) for x, y in points)
    sign = 1 if test == "order" else -1
    return all((a == x and b == y) or sign*(a-x)*(b-y) > 0
               for (a, b), (x, y) in combinations(points, 2))


def _observe(method, record, check=False):
    cohort, groups = record
    test = method["test"]
    witness = None
    for fixture, group in groups.items():
        points = _project(method, cohort[0], group)
        matches = _test(test, points)
        if check and (points != _project(method, cohort[0], group, True)
                      or matches is not _reference(test, points)):
            raise ValueError("independent relationship check disagreed")
        if matches is None:
            continue
        if check and matches:
            # Exchange peak and trough observations while preserving both marginals.
            altered = [p.copy() for p in points]
            low = min(altered, key=lambda p: p[1])
            high = max(altered, key=lambda p: p[1])
            low[1], high[1] = high[1], low[1]
            if _test(test, altered) is not False or _reference(test, altered) is not False:
                raise ValueError("detector did not reject the negative control")
        if witness is None or not matches:
            witness = fixture, points, matches
        if not matches:
            break
    return witness


def evaluate(recipes, result):
    """Scan one trial against already validated recipes. Parse each series once."""
    source = _source(result)
    record = _series(source, result)
    if record:
        for identity, method in recipes:
            if method["source"] == source:
                hit = _observe(method, record)
                if hit:
                    yield identity, hit[2]


def apply(method, result):
    definition = describe(method)
    record = _series(method["source"], result)
    hit = record and _observe(method, record)
    if not hit:
        return
    fixture, points, matches = hit
    order, _, absolute = STENCILS[method["transform"]]
    prefix = ("|Δ|" if absolute else "Δ²" if order == 2 else "Δ") if order else ""
    axes = [prefix + name for name in (FEATURES[method["source"]][method["x"]],
                                       TARGETS[method["source"]][method["y"]])]
    first, last = min(points), max(points)
    examples = [first, last]
    if not matches:
        # Keep an explicit failure visible even for non-monotonic interior points.
        if method["test"] == "line" and first[0] != last[0] and first[1] != last[1]:
            mid = next(p for p in points if (p[1]-first[1])*(last[0]-first[0])
                       != (p[0]-first[0])*(last[1]-first[1]))
            examples.insert(1, mid)
        elif method["test"] in ("order", "reverse"):
            ordered = sorted(points)
            examples = next(pair for pair in zip(ordered, ordered[1:]) if _test(method["test"], pair) is False)
        elif method["test"] in ("minimum", "maximum"):
            pick = min if method["test"] == "minimum" else max
            x0, y0 = map(pick, zip(*points))
            first = next(p for p in points if (p[0] == x0) != (p[1] == y0))
            second = next(p for p in points if (p[1] == y0 if first[0] == x0 else p[0] == x0))
            examples = [first, second]
    elif method["test"] == "line":
        rate = Fraction(last[1]-first[1], last[0]-first[0])
        definition["formula"] = f"Y = ({rate})X + ({first[1]-rate*first[0]})"
    label = "Matched" if matches else "Counterexample to"
    pairs = ", ".join(f"({x}, {y})" for x, y in examples)
    measurement = (f"{fixture} · {label} {definition['formula']} over {len(points)} points. "
                   f"(X, Y) {pairs}.")
    return dict(matches=matches, measurement=measurement, points=points, axes=axes)


def _identity(method, records):
    # Compare the actual shapes seen by the predicate, ignoring labels and scaling.
    # This collapses aliases like 'tail' and 'peak' on single-strip training inputs.
    shapes = []
    for cohort, groups in records:
        for group in groups.values():
            points = _project(method, cohort[0], group)
            for axis in zip(*points):
                ranks = {v: i for i, v in enumerate(sorted(set(axis)))}
                shapes.append(tuple(ranks[v] for v in axis))
    return method["source"], method["test"], tuple(shapes)


def invent(generation, training, parents, seen):
    """Screen fresh combinations and single-operation mutations on development data."""
    if type(generation) is not int or generation < 1 or len(training) > 48:
        raise ValueError("invalid extractor search budget")
    rng = Random(f"extract/{generation}")
    records = {s: [record for r in training if (record := _series(s, r))] for s in FEATURES}
    excluded = set()
    parents = parents[:16]
    for parent in parents:
        describe(parent)
        excluded.add(_identity(parent, records[parent["source"]]))
    pool = []
    for s, data in records.items():
        if len(data) < 3:
            continue
        for x, y, t, test in product(FEATURES[s], TARGETS[s], STENCILS, TESTS):
            if not _legal(s, x, y, t, test):
                continue
            method = dict(source=s, x=x, y=y, transform=t, test=test)
            if research.digest(method) in seen:
                continue
            inherited = any(sum(parent[k] != v for k, v in method.items()) == 1 for parent in parents)
            pool.append((inherited, rng.random(), method))
    # Always leave room for fresh starts even in a long-running campaign.
    pool.sort(key=lambda row: row[1])
    finalists = []
    for inherited, tie, method in pool[:128] + [row for row in pool[128:] if row[0]][:32]:
        hits, misses = set(), 0
        for record in records[method["source"]]:
            hit = _observe(method, record)
            if hit:
                if hit[2]:
                    hits.add(record[0])
                else:
                    misses += 1
        if len(hits) >= 3:
            finalists.append((misses, -len(hits), not inherited, tie, method))
    chosen = []
    for *_, method in sorted(finalists):
        signature = _identity(method, records[method["source"]])
        if signature not in excluded:
            excluded.add(signature)
            chosen.append(method)
        if len(chosen) == 8:
            break
    return chosen


def verify(method, training, heldout):
    """Challenge a frozen method without tuning it on the withheld cases."""
    describe(method)
    stats = dict(training=0, heldout=0, controls=0, checks=0)

    def decline(reason, **details):
        return dict(passed=False, reason=reason, **stats, **details)

    if len(training) > 48 or len(heldout) > 24:
        return decline("Too many cases for one bounded verification.")
    used, used_inputs = set(), set()
    for split, results, minimum in (("training", training, 3), ("heldout", heldout, 2)):
        supported, cohorts, inputs = set(), set(), set()
        for result in results:
            record = _series(method["source"], result)
            if not record:
                if _source(result) == method["source"]:
                    return decline("Malformed measurement series.")
                continue
            cohort = record[0]
            # Check both aliases of a generated case and replayed input
            # digests. Sparse and dense sweeps may share only a few frames.
            hashes = {r["input_sha256"] for r in [result, *result["measurements"]]
                      if type(r.get("input_sha256")) is str and len(r["input_sha256"]) == 64}
            if cohort in used or not used_inputs.isdisjoint(hashes):
                return decline("Development and held-out inputs overlap.")
            inputs.update(hashes)
            cohorts.add(cohort)
            try:
                hit = _observe(method, record, check=True)
            except ValueError as error:
                return decline(str(error))
            if not hit:
                continue
            stats["checks"] += 1
            if not hit[2]:
                example = apply(method, result)
                return decline(f"Counterexample in {split} data.",
                               counterexample=dict(lab=result["lab"], case=result["case"], **example))
            stats["controls"] += 1
            supported.add(cohort)
            stats[split] = len(supported)
        if len(supported) < minimum:
            return decline(f"Need {minimum} distinct informative cases in {split} data.")
        used.update(cohorts)
        used_inputs.update(inputs)
    return dict(passed=True, reason="Independent calculations agreed and every swapped-cost control failed.",
                **stats)
