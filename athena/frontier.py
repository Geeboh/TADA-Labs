"""Commission one methods search at a time and pipeline its recipient checks."""
import json
import time

from . import resilience
from . import research, methods
from .methods import LAB, LABS, OFFSET

# Every admission must install all three checks, even for a paused recipient.
# Leave room to drain a temporarily unavailable lab without growing its queue forever.
HELD_LIMIT = 64

SCHEMA = """
CREATE TABLE IF NOT EXISTS method_rounds (
    number INTEGER PRIMARY KEY, trial TEXT UNIQUE REFERENCES trials,
    runtime TEXT NOT NULL, prior INTEGER NOT NULL, parents TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS method_probes (
    seq INTEGER PRIMARY KEY, number INTEGER REFERENCES method_rounds,
    kind TEXT NOT NULL, signature TEXT NOT NULL, UNIQUE(kind,signature));
CREATE INDEX IF NOT EXISTS method_trials ON trials(state,number);
"""


def _parents(db):
    """Prefer transferable rules, then recent ones. Keep rejected interpretations out."""
    rows = db.execute("""SELECT m.id,m.result,m.digest,
        sum(CASE WHEN c.review='rejected' OR c.state!='done' THEN 0
             WHEN json_extract(c.result,'$.outcome')='Positive' THEN 2
             WHEN json_extract(c.result,'$.outcome')='Mixed' THEN 1 ELSE 0 END) wins
        FROM (SELECT * FROM trials WHERE lab='METHODS' AND state='done'
              AND review!='rejected' AND json_extract(result,'$.decision')='admitted'
              ORDER BY number DESC LIMIT 24) m JOIN trials c ON c.parent=m.id
              AND c.number=m.number AND c.lab IN (?,?,?)
        GROUP BY m.id,m.result,m.digest,m.number ORDER BY wins DESC, m.number DESC LIMIT 6""", LABS)
    parents = []
    for row in rows:
        result = json.loads(row["result"])
        if research.digest(result) != row["digest"]:
            raise ValueError("invalid parent evidence")
        parents.append(dict(id=row["id"], program=result["program"],
                            expression=result["design"]["expression"], wins=row["wins"]))
    return parents


def _saturated(db):
    """More parameter combinations may remain after every legacy protocol has run."""
    # Coverage opens the search. Later searches depend on new probes and the
    # recipient backlog, not a fresh quota of unrelated parameter sweeps.
    count = db.execute("""SELECT count(*) FROM (SELECT 1 FROM trials
        WHERE state='done' AND number<? AND review!='rejected' AND lab NOT GLOB 'FIELD-*'
        LIMIT 96)""", (OFFSET,)).fetchone()[0]
    if count < 96:
        return False
    for lab in LABS:
        for name, start, end in ((lab, 0, research.s.COUNT), (lab, research.s.COUNT, OFFSET),
                                 ("INV-" + lab, research.s.COUNT, OFFSET)):
            if not db.execute("""SELECT 1 FROM trials WHERE lab=? AND state='done'
                    AND number>=? AND number<? AND review!='rejected' LIMIT 1""",
                    (name, start, end)).fetchone():
                return False
    return True


def _status(db, early=False):
    lab = db.execute("SELECT paused,blocked FROM labs WHERE lab=?", (LAB,)).fetchone()
    if lab["paused"] or lab["blocked"]:
        return "Methods lab paused" if lab["paused"] else "Methods lab blocked"
    if db.execute("SELECT 1 FROM trials WHERE lab=? AND state IN ('running','queued')", (LAB,)).fetchone():
        return "Method generation outstanding"
    recipients = db.execute("""SELECT lab,cap,enabled AND NOT paused AND blocked='' ready,
            (SELECT count(*) FROM trials t WHERE t.lab=l.lab AND number>?
                AND state IN ('running','queued')) pending
        FROM labs l WHERE lab IN (?,?,?)""", (OFFSET, *LABS)).fetchall()
    if not any(r["ready"] for r in recipients):
        return "Waiting for a recipient"
    for recipient in recipients:
        # An explicit early study still runs as a single complete round.
        if early and recipient["pending"]:
            return "Method recipient tests outstanding"
        limit = 2 * recipient["cap"] if recipient["ready"] else HELD_LIMIT
        if recipient["pending"] >= limit:
            return f"Waiting for {recipient['lab']} to clear recipient checks"
    outstanding = db.execute("""SELECT 1 FROM trials JOIN labs USING(lab)
        WHERE number<=? AND state IN ('running','queued')
            AND enabled AND NOT paused AND blocked='' LIMIT 1""", (OFFSET,)).fetchone()
    if not early:
        if outstanding and not _saturated(db):
            return "Existing research outstanding"
        if not db.execute("SELECT 1 FROM trials WHERE state='done' AND lab!=?", (LAB,)).fetchone():
            return "Waiting for completed research"
    # A measured decline has already added novel signatures to the replay
    # ledger. Only a failed worker or a search with no new probes needs backoff.
    last = db.execute("""SELECT state,finished,started,json_array_length(result,'$.measurements') tested
        FROM trials WHERE lab=? ORDER BY number DESC LIMIT 1""", (LAB,)).fetchone()
    if last and (last["state"] == "failed" or not last["tested"]):
        if time.time() - (last["finished"] or last["started"] or 0) < 60:
            return "Retry pending after failed or empty search"
    return "Methods covered" if outstanding and not early else "Ready to develop"


def check_runtime(db):
    runtime = methods.engine()
    if db.execute("SELECT 1 FROM method_rounds WHERE runtime!=?", (runtime,)).fetchone():
        raise ValueError("restore the recorded method engine")
    return runtime


@resilience.transaction
def commission(db, early=False):
    """Freeze search inputs atomically, including any current transfer scores."""
    from . import ledger
    with db:
        db.execute("BEGIN IMMEDIATE")
        if not early and ledger.settings(db)["mode"] != "running":
            return
        if ledger.settings(db)["engine"] != research.engine():
            raise ValueError("restore the recorded research engine")
        runtime = check_runtime(db)
        status = _status(db, early)
        if status not in ("Ready to develop", "Methods covered"):
            if early:
                raise ValueError(status)
            return
        number = db.execute("SELECT coalesce(max(number),?)+1 FROM method_rounds", (OFFSET,)).fetchone()[0]
        prior = db.execute("SELECT coalesce(max(seq),0) FROM method_probes").fetchone()[0]
        parents = _parents(db)
        db.execute("UPDATE labs SET enabled=1 WHERE lab=?", (LAB,))
        why = "Early methods study." if early else "No runnable built-in cases remain."
        if status == "Methods covered":
            why = "All built-in protocols have evidence. Continue the remaining cases in parallel."
        identity = ledger.enqueue(db, LAB, number, parents[0]["id"] if parents else None, why, 10,
            methods.QUESTION, "Require novel behaviour, independent exact decoding, a held-out "
            "saving and a verified matched intervention.", 2)
        db.execute("INSERT INTO method_rounds VALUES(?,?,?,?,?)",
                   (number, identity, runtime, prior, research.dump(parents)))
        ledger.event(db, f"{identity} · {why} Developing new methods")
        return identity


def inputs(db, lab, number):
    row = db.execute("""SELECT m.*,t.result,t.digest,t.state FROM method_rounds m
        JOIN trials t ON t.id=m.trial WHERE m.number=?""", (number,)).fetchone()
    if not row or row["runtime"] != methods.engine():
        raise ValueError("restore the recorded method engine")
    if lab == LAB:
        data = dict(engine=row["runtime"], parents=json.loads(row["parents"]), seen=[], designs=[])
        for kind, signature in db.execute(
                "SELECT kind,signature FROM method_probes WHERE seq<=? ORDER BY seq", (row["prior"],)):
            data[kind].append(signature)
        return data
    if lab not in LABS or row["state"] != "done":
        raise ValueError("missing method admission")
    result = json.loads(row["result"])
    if (research.digest(result) != row["digest"] or result["decision"] != "admitted"
            or result["case"] != number):
        raise ValueError("invalid method admission")
    return dict(engine=row["runtime"], digest=row["digest"], program=result["program"],
                expression=result["design"]["expression"])


def check(db, lab, number, result):
    methods.verify(lab, number, inputs(db, lab, number), result)


def incorporate(db, job, result):
    """Inside the same transaction as the checked evidence. No partial installations."""
    from . import ledger
    if job["lab"] != LAB:
        return []
    number = job["number"]
    keys = [("seen", item["signature"]) for item in result["measurements"]]
    if result["design"]:
        keys.append(("designs", result["design"]["signature"]))
    for kind, key in keys:
        if not db.execute("INSERT OR IGNORE INTO method_probes VALUES(NULL,?,?,?)",
                          (number, kind, key)).rowcount:
            raise ValueError("method already tested")
    if result["decision"] != "admitted":
        return []
    children = []
    for lab in LABS:
        child = ledger.enqueue(db, lab, number, job["id"],
            f"Test generation {number-OFFSET} from {job['id']} on new synthetic frames.", 8,
            f"Predictor {' '.join(result['program'])} saves bytes before and after noise.",
            "Compare complete frames to identity zlib. Verify both decoders and compare "
            "ranked high-bit edits against an equal number of suffix edits.", 1)
        if not child:
            raise ValueError("duplicate recipient trial")
        children.append(child)
    return children


def report(db):
    rows = db.execute("""SELECT m.number,t.state,t.error,t.finished,t.result,t.reason,
           (SELECT count(*) FROM trials WHERE parent=t.id AND lab!='METHODS' AND state='done') n
           FROM method_rounds m JOIN trials t ON m.trial=t.id ORDER BY m.number DESC LIMIT 12""")
    recent = []
    for row in rows:
        result = json.loads(row["result"] or "{}")
        recent.append(dict(generation=row["number"]-OFFSET, decision=result.get("decision", row["state"]),
            finished=row["finished"], trials=row["n"], reason=result.get("reason", row["error"] or row["reason"]),
            program=result.get("program"), expression=(result.get("design") or {}).get("expression"),
            tested=len(result.get("measurements", []))))
    counts = dict(db.execute("""SELECT json_extract(result,'$.decision') d,count(*)
        FROM trials WHERE lab=? AND state='done' GROUP BY d""", (LAB,)))
    total = db.execute("SELECT count(*) FROM trials WHERE state='done' AND number>? AND lab!=?",
                       (OFFSET, LAB)).fetchone()[0]
    return dict(status=_status(db), admitted=counts.get("admitted", 0), declined=counts.get("declined", 0),
                trials=total, recent=recent)
