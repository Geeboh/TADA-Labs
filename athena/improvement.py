"""A separate lab replays scheduler choices. Only bounded policy data can go live."""
from contextlib import closing
import json
import time

from . import resilience, instrument, reflection
from . import calibration, performance, workspace as w
from .research import dump, digest

SCHEMA = performance.SCHEMA + """
CREATE TABLE IF NOT EXISTS repair_reviews(
    lab TEXT, kind TEXT, episode INTEGER, time REAL, run INTEGER, score INTEGER,
    PRIMARY KEY(lab,kind));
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
                version=version, policy=rules, runs=runs, performance=performance.report(db, rules))


def reserve(db, lab, weight):
    value = policy(db)[1].get(f"{lab}/{weight}", weight)
    if weight == 1 or value not in (1, 2, 4) or not weight/2 <= value <= weight*2:
        return weight
    return value


@resilience.transaction
def due(db):
    previous = db.execute("SELECT time,decision,incidents,sample FROM improvements ORDER BY rowid DESC LIMIT 1").fetchone()
    if previous and previous["decision"] == "running":
        return None
    sample = db.execute("SELECT count(*) FROM trials WHERE state='done'").fetchone()[0]
    incidents = db.execute("SELECT coalesce(max(rowid),0) FROM lessons").fetchone()[0]
    prior = (previous["incidents"] or 0) if previous else 0
    delta = sample - ((previous["sample"] or 0) if previous else 0)
    queue = db.execute("SELECT count(*) FROM trials WHERE state='queued'").fetchone()[0]
    if previous and previous["decision"] == "blocked" and time.time()-previous["time"] < 60:
        return None
    repair = None
    urgent = False
    if incidents:
        for issue in reflection.priorities(db):
            if issue["episodes"] < 2 and issue["score"] < 55:
                if (issue["open"] and issue["episode"] > prior and issue["kind"] in
                        ("Timeout","Integrity or identity","Interrupted","Database contention","Department error")):
                    urgent = True
                continue
            reviewed = db.execute("SELECT episode,time FROM repair_reviews WHERE lab=? AND kind=?",
                                  (issue["lab"],issue["kind"])).fetchone()
            if (not reviewed or reviewed[0] < issue["episode"] or
                (issue["open"] and time.time()-reviewed[1]>=3600) or
                (previous and previous["decision"] == "blocked")):
                repair = issue
                break
    if repair:
        trigger = (f"Repair priority {repair['score']} · {repair['lab']} · {repair['kind']} · "
                   f"{repair['episodes']} episodes, {repair['open']} open")
    elif urgent:
        trigger = "New unresolved operational incident"
    elif (queue >= 64 and delta >= 96) or (previous and previous["decision"] == "blocked"):
        trigger = f"Backlog of {queue} trials"
    elif delta + incidents - prior >= performance.WINDOW:
        signals = performance.report(db, policy(db)[1])
        # Leave the shared setup thread time for publications after a rejected fit.
        last_study = (previous["time"] or 0) if previous else 0
        cooling = previous and previous["decision"] == "retained" and time.time()-last_study < 60
        top = next((c for c in signals["classes"] if c["latest"] > last_study and
                    (c["status"] == "regression" or (c["status"] == "opportunity" and not cooling))), None)
        if top is None:
            return None
        trigger = f"Performance {top['status']} · {top['lab']}/{top['weight']} · {top['reason']}"
    else:
        return None
    with db:
        run = db.execute("INSERT INTO improvements VALUES(?,?,'running','Replaying history',?,?,?,NULL)",
                          (time.time(), trigger, policy(db)[0], sample, incidents)).lastrowid
        if repair:
            db.execute("INSERT OR REPLACE INTO repair_reviews VALUES(?,?,?,?,?,?)",
                       (repair["lab"],repair["kind"],repair["episode"],time.time(),run,repair["score"]))
        return run


@resilience.transaction
def assess(db, run_id, sha):
    version, current = policy(db)
    # Never re-activate a rolled-back change on the same observations.
    cutoff = db.execute("""SELECT max(p.time) FROM policies p JOIN improvements i
        ON i.version=p.version WHERE i.decision='rolled back'""").fetchone()[0]
    rows = [dict(x) for x in db.execute("""SELECT id,lab,number,weight,started,
          (finished-started)*1000 AS elapsed_ms FROM trials WHERE state='done'
          AND review!='rejected' AND finished>started AND (? IS NULL OR started>=?)
          ORDER BY finished DESC,id DESC LIMIT 384""", (cutoff, cutoff))][::-1]
    verdict = calibration.evaluate(rows, current)
    verdict.update(revision=sha, inputs=digest(rows), sample=rows)
    focus = db.execute("SELECT lab,kind,score FROM repair_reviews WHERE run=?", (run_id,)).fetchone()
    if focus:
        verdict["repair"] = dict(focus)
        verdict["priorities"] = reflection.priorities(db)[:8]
    decision, reason = "retained", verdict["reason"]
    candidate = verdict["policy"]
    with db:
        db.execute("BEGIN IMMEDIATE")
        if version != policy(db)[0]:
            raise ValueError("superseded policy")
        # Recheck under the activation lock. An incident can outlive a policy.
        timeout = db.execute("""SELECT 1 FROM lessons WHERE kind='Timeout'
                                AND status='open' LIMIT 1""").fetchone()
        metrics = verdict["performance"] = performance.report(db, current)
        regression = next((c for c in metrics["classes"]
                           if c["post_activation"] and c["status"] == "regression"), None)
        if timeout:
            candidate = {}
            db.execute("DELETE FROM reservation_watch")
            decision = "rolled back" if current else "retained"
            reason = "An unresolved timeout favours the original conservative reservations."
        elif regression:
            key = f"{regression['lab']}/{regression['weight']}"
            prior = db.execute("SELECT prior FROM reservation_watch WHERE workload=?", (key,)).fetchone()[0]
            candidate = current.copy()
            if prior is None:
                candidate.pop(key, None)
            else:
                candidate[key] = prior
            db.execute("DELETE FROM reservation_watch WHERE workload=?", (key,))
            decision = "rolled back"
            reason = f"{regression['lab']}/{regression['weight']} · {regression['reason']}"
        elif focus and focus["kind"] in ("Database contention","Department error","Integrity or identity"):
            # Faulty service timings cannot safely justify more concurrent work.
            candidate = current
            reason = f"Retain reservations during {focus['lab']} recovery. Recheck incident recurrence before tuning."
        elif verdict["improved"]:
            held = sorted(rows[verdict["train"]:], key=lambda r: (r["started"], r["id"]))
            slots = db.execute("SELECT slots FROM director").fetchone()[0]
            caps = dict(db.execute("SELECT lab,cap FROM labs"))
            before, after = (performance.replay(held, rules, slots, caps)
                             for rules in (current, candidate))
            verdict["replay"] = dict(before=before, after=after, slots=slots, caps=caps)
            changed = {key for key in candidate if candidate[key] != current.get(key, int(key.rsplit("/", 1)[1]))}
            observed = {f"{c['lab']}/{c['weight']}": c for c in metrics["classes"]}
            watched = {r[0] for r in db.execute("SELECT workload FROM reservation_watch")}
            # An unrelated performance signal can trigger a replay for a sparse class.
            # Never change a class without a full, healthy, comparable baseline.
            if changed - observed.keys() or any(not observed[key]["post_activation"] for key in changed & watched):
                candidate = current
                reason = "Wait for a complete performance baseline in every changed workload."
            elif any(observed[key]["after"]["failures"] for key in changed):
                candidate = current
                reason = "Recent failed attempts in a changed workload. Keep current reservations."
            elif any(t > before["lab_finish_ms"][lab] for lab, t in after["lab_finish_ms"].items()):
                candidate = current
                reason = "Replay delayed a lab. Keep current reservations."
            elif after["elapsed_ms"] >= before["elapsed_ms"] and after["slot_ms"] >= before["slot_ms"]:
                candidate = current
                reason = "Replay saved neither time nor slot capacity. Keep current reservations."
            else:
                decision = "activated"
                reason = (f"Held-out replay changed elapsed time from {before['elapsed_ms']:.1f} to "
                          f"{after['elapsed_ms']:.1f} ms and slot cost from {before['slot_ms']:.1f} "
                          f"to {after['slot_ms']:.1f} slot-ms. Monitor live outcomes.")
        if candidate != current:
            version += 1
            activated = time.time()
            if decision == "activated":
                for key in changed:
                    db.execute("INSERT OR REPLACE INTO reservation_watch VALUES(?,?,?,?)",
                               (key, activated, current.get(key), dump(observed[key]["after"])))
            db.execute("INSERT INTO policies VALUES(?,?,?,?)",
                       (version, dump(candidate), activated, dump(current)))
        db.execute("""UPDATE improvements SET decision=?,reason=?,version=?,evidence=? WHERE rowid=?""",
                   (decision, reason, version, dump(verdict), run_id))
        reflection.success(db, "Improvement", "")
        db.execute("INSERT INTO events VALUES(?,?)", (time.time(), f"Improvement lab · {decision} · {reason}"))


@instrument.measured("Policy improvement")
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
                reflection.operational(db, "Improvement", "Recheck side lab provisioning and policy replay before activation.")
                db.execute("UPDATE improvements SET decision='blocked',reason=? WHERE rowid=?",
                           (str(exc)[:400], run_id))
