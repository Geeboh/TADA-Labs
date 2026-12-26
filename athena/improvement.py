"""A separate lab replays scheduler choices. Only bounded policy data can go live."""
from contextlib import closing
import json
import sqlite3
import time

from . import calibration, workspace as w
from .research import dump, digest

SCHEMA = """
CREATE TABLE IF NOT EXISTS policies (
    version INTEGER PRIMARY KEY, settings TEXT, time REAL, previous TEXT);
INSERT OR IGNORE INTO policies VALUES(0,'{}',0,'{}');
CREATE TABLE IF NOT EXISTS improvements (
    time REAL, trigger TEXT, decision TEXT, reason TEXT, version INTEGER, sample INTEGER,
    incidents INTEGER, evidence TEXT);
"""


def policy(db):
    version, data = db.execute("SELECT version,settings FROM policies ORDER BY version DESC LIMIT 1").fetchone()
    return version, json.loads(data)


def report(db):
    version, rules = policy(db)
    runs = [dict(x) for x in db.execute("""SELECT time,trigger,decision,reason,version
        FROM improvements ORDER BY rowid DESC LIMIT 12""")]
    return dict(branch=w.SIDE["branch"], active=bool(runs and runs[0]["decision"] == "running"),
                version=version, policy=rules, runs=runs)


def reserve(db, lab, weight):
    value = policy(db)[1].get(f"{lab}/{weight}", weight)
    if weight == 1 or value not in (1, 2, 4) or not weight/2 <= value <= weight*2:
        return weight
    return value


def due(db):
    previous = db.execute("SELECT * FROM improvements ORDER BY rowid DESC LIMIT 1").fetchone()
    if previous and previous["decision"] == "running":
        return None
    sample = db.execute("SELECT count(*) FROM trials WHERE state='done'").fetchone()[0]
    incidents = db.execute("SELECT coalesce(max(rowid),0) FROM lessons").fetchone()[0]
    prior = previous["incidents"] if previous else 0
    delta = sample - (previous["sample"] if previous else 0)
    queue = db.execute("SELECT count(*) FROM trials WHERE state='queued'").fetchone()[0]
    if previous and previous["decision"] == "blocked" and time.time()-previous["time"] < 60:
        return None
    if incidents > prior and db.execute("""SELECT 1 FROM lessons WHERE rowid>? AND status='open'
             AND kind IN ('Timeout','Integrity or identity','Interrupted')""", (prior,)).fetchone():
        trigger = "New unresolved operational incident"
    elif (queue >= 64 and delta >= 96) or (previous and previous["decision"] == "blocked"):
        trigger = f"Backlog of {queue} trials"
    else:
        return None
    with db:
        return db.execute("INSERT INTO improvements VALUES(?,?,'running','Replaying history',?,?,?,NULL)",
                          (time.time(), trigger, policy(db)[0], sample, incidents)).lastrowid


def assess(db, run_id, sha):
    version, current = policy(db)
    rows = [dict(x) for x in db.execute("""SELECT id,lab,number,weight,
          (finished-started)*1000 AS elapsed_ms FROM trials WHERE state='done'
          AND review!='rejected' AND finished>started ORDER BY finished DESC,id DESC LIMIT 384""")][::-1]
    verdict = calibration.evaluate(rows, current)
    verdict.update(revision=sha, inputs=digest(rows), sample=rows)
    decision, reason = "retained", verdict["reason"]
    candidate = verdict["policy"]
    # Operational failures take precedence over a better latency prediction.
    prior = db.execute("SELECT * FROM policies WHERE version=?", (version,)).fetchone()
    timed_out = db.execute("""SELECT count(*) FROM lessons WHERE kind='Timeout'
                              AND time>? AND status='open'""", (prior["time"],)).fetchone()[0]
    if timed_out:
        candidate = {}
        decision = "rolled back" if current else "retained"
        reason = "An unresolved timeout favours the original conservative reservations."
    elif verdict["improved"]:
        decision = "activated"
    with db:
        db.execute("BEGIN IMMEDIATE")
        if version != policy(db)[0]:
            raise ValueError("superseded policy")
        if candidate != current:
            version += 1
            db.execute("INSERT INTO policies VALUES(?,?,?,?)",
                       (version, dump(candidate), time.time(), dump(current)))
        db.execute("""UPDATE improvements SET decision=?,reason=?,version=?,evidence=? WHERE rowid=?""",
                   (decision, reason, version, dump(verdict), run_id))
        db.execute("INSERT INTO events VALUES(?,?)", (time.time(), f"Improvement lab · {decision} · {reason}"))


def study(base, run_id):
    """No director lock or research slots. Provision only through the single Git writer."""
    from .ledger import connect
    with closing(connect(base)) as db:
        try:
            tree, revision = w.prepare(base, "ATHENA")
            if w.check_tree(tree, "ATHENA") != revision:
                raise ValueError("side lab moved")
            assess(db, run_id, revision)
        except Exception as exc:
            # This boundary owns only the side study. The control plane keeps running.
            with db:
                db.execute("UPDATE improvements SET decision='blocked',reason=? WHERE rowid=?",
                           (str(exc)[:400], run_id))
