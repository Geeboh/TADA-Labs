"""Select a few measured effects for reading, without changing scientific review."""
from itertools import combinations

from . import fieldwork, methods, research, science, synthesis


SCHEMA = """
CREATE TABLE IF NOT EXISTS highlights (
    trial TEXT PRIMARY KEY REFERENCES trials(id) ON DELETE CASCADE,
    family TEXT, lab TEXT, number INTEGER, score INTEGER, review TEXT);
CREATE INDEX IF NOT EXISTS highlights_family ON highlights(family, number, lab);
CREATE TRIGGER IF NOT EXISTS highlight_review AFTER UPDATE OF review ON trials
BEGIN UPDATE highlights SET review=NEW.review WHERE trial=NEW.id; END;
CREATE TRIGGER IF NOT EXISTS highlight_invalidate
AFTER UPDATE OF state,lab,number,digest,result ON trials
BEGIN DELETE FROM highlights WHERE trial=OLD.id; END;
"""


def _effect(high, low):
    """Relative gap in whole percentage points, ignoring sub-eight-byte changes."""
    if type(high) is not int or type(low) is not int or low < 1 or high - low < 8:
        return 0
    return 100 * (high - low) // high


def _layout(result, rows):
    a, b = fieldwork.PAIRS[result["lab"]]
    witnesses = {}
    for x, y in combinations(rows, 2):
        fixture = x["fixture"]
        if fixture != y["fixture"] or fixture not in science.LABS:
            continue
        if (x[a]-y[a]) * (x[b]-y[b]) >= 0:
            continue
        gap = min(_effect(max(x[k], y[k]), min(x[k], y[k])) for k in (a, b))
        witnesses[fixture] = max(gap, witnesses.get(fixture, 0))
    # A strong reversal must recur on at least two different synthetic families.
    return result["lab"], sorted([0, 0, *witnesses.values()], reverse=True)[1]


def _finding(result):
    lab, number, rows = result["lab"], result["case"], result["measurements"]
    if fieldwork.valid(lab) and result["outcome"] == "Negative":
        return _layout(result, rows)
    if lab in science.LABS and number > methods.OFFSET:
        # Beating identity alone is routine. Demand a win over the strongest
        # control on both the original frame and its disturbed counterpart.
        if len(rows) == 2 and result["outcome"] == "Positive":
            gap = min(_effect(min(r["raw"], r["left"], r["up"]), r["bytes"]) for r in rows)
            if gap >= 20:
                return "predictor-" + synthesis.signature(result["program"]), gap
        return
    if lab.removeprefix("INV-") not in science.LABS:
        return
    if number < science.COUNT:
        before, after = rows
        if before["raw"] == after["raw"] <= after["bytes"]:
            return "one-edit-loss", _effect(before["raw"], before["bytes"])
    elif result["outcome"] == "Negative":
        sizes = {r["outliers"]: r["bytes"] for r in rows}
        if lab.startswith("INV-"):
            k = result["misses"][0]
            return "row-restore", _effect(sizes[k], sizes[0])
        k = result["decreases"][0]
        return "more-edits-smaller", _effect(sizes[k-1], sizes[k])


def observe(db, identity, result):
    """Called inside the trial transaction or the shared historical backfill."""
    try:
        finding = _finding(result)
        if not finding or finding[1] < 20:
            return
        family, score = finding
        digest = research.digest(result)
    except (KeyError, TypeError, ValueError, AttributeError, IndexError):
        # Missing historical measurements do not justify a story.
        return
    db.execute("""INSERT OR REPLACE INTO highlights
        SELECT id,?,lab,number,?,review FROM trials
        WHERE id=? AND state='done' AND lab=? AND number=? AND digest=?""",
        (family, score, identity, result["lab"], result["case"], digest))


def selected(db, limit=12, *, review="pending"):
    """One representative per finding. Repeated matched results improve rank."""
    if type(limit) is not int or limit < 0 or review not in ("pending", "accepted", None):
        raise ValueError("invalid highlights selection")
    rows = db.execute("""WITH eligible AS (
            SELECT * FROM highlights WHERE review IN ('accepted','pending')
        ), matched AS (
            SELECT family,number,count(DISTINCT lab) labs FROM eligible GROUP BY family,number
        ), ranked AS (
            SELECT trial,review,score+5*(labs-1) priority,
                row_number() OVER (PARTITION BY family ORDER BY review='accepted' DESC,
                    score+5*(labs-1) DESC,trial) position
            FROM eligible JOIN matched USING(family,number)
        )
        SELECT trial FROM ranked WHERE position=1 AND (? IS NULL OR review=?)
        ORDER BY priority DESC,trial LIMIT ?""", (review, review, limit))
    return [row[0] for row in rows]
