"""Derive compact mathematical statements from measured witnesses, never from lab prose."""
from itertools import combinations
import json

from . import documentation, extraction, fieldwork, methods, research, science, synthesis, discovery_frontier

SCHEMA = """
CREATE TABLE IF NOT EXISTS rule_scan(id INTEGER PRIMARY KEY, pos INTEGER);
INSERT OR IGNORE INTO rule_scan VALUES(1,0);
CREATE TABLE IF NOT EXISTS rule_evidence(
    trial TEXT REFERENCES trials(id) ON DELETE CASCADE, rule TEXT, formula TEXT,
    measurement TEXT, effect INTEGER, digest TEXT, PRIMARY KEY(trial,rule));
CREATE INDEX IF NOT EXISTS by_rule ON rule_evidence(rule,effect DESC);
CREATE TRIGGER IF NOT EXISTS rule_invalidate AFTER UPDATE OF state,number,lab,result,digest ON trials
BEGIN DELETE FROM rule_evidence WHERE trial=OLD.id; END;
"""

TIERS = {
    "Ordinary": "Accounting identities checked against recorded measurements.",
    "Notable": "A measured predictor, boundary effect or empirical relationship. Check how often it fails.",
    "Surprising": "A measured counterexample to an expectation, within the tested conditions.",
    "Groundbreaking": "ATHENA’s local benchmark. The same learned rule must cut the strongest control’s size "
                     "by at least half on both clean and noisy frames in all three predictor labs, with independent "
                     "acceptance in each. This does not establish global novelty.",
}


def _predictor(program):
    """Render only validated byte operations. Drop redundant, idempotent operations."""
    synthesis.validate(program)
    stack = []
    for op in program:
        if op in synthesis.INPUTS:
            stack.append(op)
            continue
        b, a = stack.pop(), stack.pop()
        if a == b and op in ("max", "min", "avg"):
            stack.append(a)
        elif op in ("add", "sub"):
            symbol = "+" if op == "add" else "−"
            stack.append(f"({a} {symbol} {b}) mod 256")
        else:
            stack.append(f"{op}({a}, {b})")
    return "P = " + stack[0]


def _gap(x, y):
    return 100 * abs(x - y) // max(1, x, y)


def _witnesses(result):
    lab, case, rows = result["lab"], result["case"], result["measurements"]
    if not rows or lab == methods.LAB:
        return
    if case > methods.OFFSET:
        if lab in science.LABS and len(rows) == 2:
            pairs = [(r["bytes"], min(r["raw"], r["left"], r["up"])) for r in rows]
            if all(x < y and _gap(x, y) >= 20 and y - x >= 8 for x, y in pairs):
                program = result["program"]
                yield ("predictor/" + synthesis.signature(program), _predictor(program),
                       "Clean and noisy frames · " + ", ".join(f"{x} B vs {y} B" for x, y in pairs),
                       min(_gap(x, y) for x, y in pairs))
        return
    width, step = research.dimensions(case)
    setting = f"{width} × {width} · step {step}"
    if fieldwork.valid(lab):
        a, b = fieldwork.PAIRS[lab]
        examples = {}
        for x, y in combinations(rows, 2):
            if x["fixture"] != y["fixture"] or (x[a]-y[a]) * (x[b]-y[b]) >= 0:
                continue
            if x[a] > y[a]:
                x, y = y, x
            score = min(_gap(x[a], y[a]), _gap(x[b], y[b]))
            witness = (f"{setting} · {x['fixture']} · {x['rows']} vs {y['rows']} rows per frame. "
                       f"A = {x[a]} vs {y[a]} B. B = {x[b]} vs {y[b]} B.")
            key = x["fixture"]
            if key in science.LABS:
                examples[key] = max(examples.get(key, (-1, "")), (score, witness))
        if examples:
            score, witness = max(examples.values())
            yield ("layout/" + lab, "A(x) < A(y)  ∧  B(x) > B(y)", witness, score)
        return
    source = lab.removeprefix("INV-")
    if source not in science.LABS:
        return
    # Test the predicted length independently against the full measured frame.
    literals = width * width if source == "LAB-003" else width
    columns = width if source == "LAB-003" else width - 1
    sizes = {}
    for row in rows:
        bits = row["bits_per_strip"]
        if (row["width"], row["step"], len(bits)) != (width, step, (width + 3)//4):
            return
        payload = sum((min(4, width-4*i) * columns * w + 7)//8 for i, w in enumerate(bits))
        if row["bytes"] != 6 + literals + len(bits) + payload:
            return
        sizes[row["outliers"]] = row["bytes"]
    base = sizes[0]
    yield ("packing", "C = 6 + L + Σᵢ (1 + ⌈Nᵢ wᵢ / 8⌉)",
           f"{setting} · {base} B before edits. The equation matched {len(sizes)} measured frames.", 0)
    raw = rows[0]["raw"]
    if 1 in sizes and base < raw <= sizes[1]:
        yield ("edit", "C(0) < R ≤ C(1)", f"{setting} · {base} → {sizes[1]} B against {raw} B raw.",
               _gap(raw, base))
    if width in sizes and width-1 in sizes and base == sizes[width] < sizes[width-1]:
        yield ("row", "C(n) = C(0) < C(n − 1)",
               f"{setting} · At {width-1} edits the frame used {sizes[width-1]} B. Completing the row restored {base} B.",
               _gap(sizes[width-1], base))
    drops = [(sizes[k-1]-size, k) for k, size in sizes.items() if k-1 in sizes and sizes[k-1] > size]
    if drops:
        delta, k = max(drops)
        yield ("decrease", "C(k + 1) < C(k)",
               f"{setting} · {k-1} → {k} edits, {sizes[k-1]} → {sizes[k]} B. Saved {delta} B.",
               _gap(sizes[k-1], sizes[k]))


def observe(db, identity, result, digest):
    # Only fixed mathematical templates and validated predictor operands enter this view.
    try:
        witnesses = list(_witnesses(result))
    except (TypeError, ValueError, KeyError, IndexError, ArithmeticError, AttributeError):
        return
    db.executemany("INSERT OR IGNORE INTO rule_evidence(trial,rule,formula,measurement,effect,digest) VALUES (?,?,?,?,?,?)",
                   [(identity, *entry, digest) for entry in witnesses])


def backfill(db):
    """Older campaigns retain their measurements. Scan a bounded batch per pass."""
    pos = db.execute("SELECT pos FROM rule_scan").fetchone()[0]
    rows = db.execute("""SELECT rowid,id,lab,number,state,digest,result FROM trials
            WHERE rowid>? AND state='done' AND digest IS NOT NULL AND review!='rejected'
            AND NOT EXISTS(SELECT 1 FROM rule_evidence e WHERE e.trial=trials.id)
            ORDER BY rowid LIMIT 64""", (pos,)).fetchall()
    for row in rows:
        result = json.loads(row["result"])
        if (research.digest(result) == row["digest"] and result.get("lab") == row["lab"]
                and result.get("case") == row["number"]):
            observe(db, row["id"], result, row["digest"])
    if len(rows) < 64:
        latest = db.execute("SELECT coalesce(max(rowid),0) FROM trials").fetchone()[0]
    else:
        latest = rows[-1]["rowid"]
    if latest > pos:
        db.execute("UPDATE rule_scan SET pos=? WHERE id=1", (latest,))


def _definition(key):
    kind, _, detail = key.partition("/")
    costs = "C(k) is the frame size in bytes after flipping the high bit of the last k target samples."
    if kind == "layout":
        a, b = fieldwork.PAIRS[detail]
        left, right = fieldwork.OBJECTIVES[a], fieldwork.OBJECTIVES[b]
        return ("Surprising", f"Opposing costs for {left} and {right}",
                f"A measures {left}. B measures {right}. Both are bytes for layouts x and y of the same input.",
                "Choosing the cheaper layout for one goal can make the other more expensive. Compare both before selecting a frame size.",
                "These are synthetic byte counts. They do not establish latency, energy use or the best layout for other inputs.")
    if kind == "predictor":
        return ("Notable", "A learned byte predictor beat all three controls",
                "P predicts one byte. L, U and D are left, upper and upper-left bytes. Missing neighbours are zero. "
                "avg rounds down. Each addition and subtraction wraps modulo 256.",
                "This predictor merits testing on independent data with the cost of transmitting the formula included.",
                "It beat raw, left and upper controls on the recorded clean and noisy frames. Benefits can reverse elsewhere.")
    return {
        "packing": ("Ordinary", "Each strip rounds up to a whole byte",
                    "C is frame bytes. L counts literal bytes. Strip i has Nᵢ residuals of width wᵢ bits, plus a one-byte width. The header and checksum add six bytes.",
                    "Count padding separately in every strip. Adding bits across strips before rounding can underestimate space.",
                    "This identity describes ATHENA’s fixed-width strip format, including its last partial strip."),
        "edit": ("Notable", "One changed sample can erase the saving", costs + " R is raw frame size.",
                 "Test a single outlier before relying on a predictor’s saving. One large residual can widen an entire strip.",
                 "These trials edit the last sample. They do not predict the cost of arbitrary corruption."),
        "row": ("Notable", "A complete row can restore the original size", costs + " n is the row width.",
                "Check edits on both sides of row boundaries. A whole row can preserve differences that a partial edit disturbed.",
                "The byte counts matched on these trials. Equal sizes do not imply identical data or a rule for every row."),
        "decrease": ("Surprising", "More edits can require fewer bytes", costs,
                     "The number of changes alone cannot predict packet cost. Test adjacent edits before assuming a monotonic trend.",
                     "This is an observed counterexample for contiguous suffixes. It does not say that adding edits usually saves space."),
    }[kind]


def report(db, base):
    groups = {tier: dict(name=tier, criterion=text, rules=[]) for tier, text in TIERS.items()}
    ids = set()
    marker = base / "library.selection"
    if marker.is_file() and not marker.is_symlink():
        ids = set(json.loads(marker.read_text()))
    stats = db.execute("""SELECT count(*),count(DISTINCT lab),max(finished)
                       FROM trials WHERE state='done' AND review!='rejected'""").fetchone()
    source = """ FROM rule_evidence e JOIN trials t ON t.id=e.trial AND t.digest=e.digest
                 WHERE t.state='done' AND t.review!='rejected' """
    for key, formula, count, accepted, labs, exceptional in db.execute(
            """SELECT rule,formula,count(*),sum(review='accepted'),group_concat(DISTINCT lab),
                      count(DISTINCT CASE WHEN review='accepted' AND effect>=50 THEN lab END)""" + source + " GROUP BY rule,formula ORDER BY rule"):
        tier, title, variables, implication, boundary = _definition(key)
        if key.startswith("predictor/") and exceptional == len(science.LABS):
            tier = "Groundbreaking"
        examples = []
        for identity, lab, review, measurement, question in db.execute(
                """SELECT t.id,lab,review,measurement,json_extract(result,'$.question')""" + source +
                """ AND rule=? AND formula=? ORDER BY review='accepted' DESC,effect DESC,finished DESC,id LIMIT 3""",
                (key, formula)):
            page = documentation.discovery_page(lab, question, identity) if identity in ids else None
            examples.append(dict(id=identity, lab=lab, review=review, measurement=measurement,
                                 page="/library/" + page if page else None))
        groups[tier]["rules"].append(dict(id=key, title=title, formula=formula, variables=variables,
            implication=implication, boundary=boundary, observations=count, accepted=accepted,
            labs=sorted(labs.split(",")), examples=examples))
    remaining = db.execute("""SELECT count(*) FROM trials t WHERE t.rowid>(SELECT pos FROM rule_scan)
        AND t.state='done' AND t.review!='rejected' AND t.digest IS NOT NULL
        AND NOT EXISTS (SELECT 1 FROM rule_evidence e WHERE e.trial=t.id)""").fetchone()[0]
    # Empirical comparisons are not foundational identities: label and
    # separate them within Notable, never promote to Groundbreaking.
    from . import explain
    for finding in discovery_frontier.library_findings(db):
        plain=dict(explain.study(finding))
        groups["Notable"]["rules"].append(dict(id="study/"+finding["id"],
            title=finding["title"],formula="Measured directional effect: "+format(finding["mean_directional_effect"],".1%"),
            variables=plain["What is it?"]+" "+plain["What does it do?"],
            implication=plain["Why does it matter?"]+" "+plain["What should happen next?"],
            boundary="Preliminary empirical relationship based on ledger aggregates and bounded representative remeasurement, not a mathematical identity or independent acceptance. "
                     +str(finding["counterexamples"])+" opposite-direction observations; "
                     +str(finding["observed_tradeoffs"])+" observed objective tradeoffs.",
            observations=finding["n"],accepted=0,labs=["ATHENA-RESEARCH"],examples=[
                dict(id=s["id"],lab="ATHENA-RESEARCH",review="Preliminary synthetic study",
                     measurement=str(s["control"])+" → "+str(s["candidate"]),matches=s["agrees"],
                     page="/library/"+finding["page"]) for s in finding["samples"][:3]]))
    lab = extraction.report(db, base, groups)
    return dict(extraction=lab, trials=stats[0], labs=stats[1], updated=stats[2], remaining=remaining, groups=list(groups.values()))
