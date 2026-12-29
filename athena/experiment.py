"""Prospective test of the historical ranking. Only a choice of existing jobs."""
from math import comb
import json
import secrets
import time

from . import extraction, research, science

N = 128
SCHEMA = """
CREATE TABLE IF NOT EXISTS meta_choices (
    seq INTEGER PRIMARY KEY, stamp REAL, run INTEGER, arm TEXT, lab TEXT,
    trial TEXT UNIQUE, other TEXT UNIQUE, parent TEXT, source TEXT, digest TEXT,
    study TEXT, strategy TEXT);
CREATE INDEX IF NOT EXISTS meta_round ON meta_choices(run);
CREATE TABLE IF NOT EXISTS meta_witness (
    choice INTEGER PRIMARY KEY REFERENCES meta_choices(seq), protocol TEXT NOT NULL,
    action TEXT NOT NULL, snapshot TEXT NOT NULL);
CREATE TRIGGER IF NOT EXISTS meta_witness_no_update BEFORE UPDATE ON meta_witness
BEGIN SELECT raise(ABORT,'immutable META comparison'); END;
CREATE TRIGGER IF NOT EXISTS meta_witness_no_delete BEFORE DELETE ON meta_witness
BEGIN SELECT raise(ABORT,'immutable META comparison'); END;
CREATE TABLE IF NOT EXISTS meta_epoch (id INTEGER PRIMARY KEY, changes INTEGER);
INSERT OR IGNORE INTO meta_epoch VALUES(1,0);
CREATE TRIGGER IF NOT EXISTS meta_invalidate AFTER UPDATE OF state,digest,review,result,parent,lab,number,finished ON trials
WHEN OLD.state='done' AND (OLD.digest IS NOT NEW.digest OR OLD.result IS NOT NEW.result
    OR OLD.state IS NOT NEW.state OR OLD.review IS NOT NEW.review OR OLD.parent IS NOT NEW.parent
    OR OLD.lab IS NOT NEW.lab OR OLD.number IS NOT NEW.number OR OLD.finished IS NOT NEW.finished)
BEGIN UPDATE meta_epoch SET changes=changes+1; END;
CREATE TRIGGER IF NOT EXISTS meta_remove AFTER DELETE ON trials WHEN OLD.state='done'
BEGIN UPDATE meta_epoch SET changes=changes+1; END;
CREATE TABLE IF NOT EXISTS meta_revivals(
    method TEXT, lab TEXT, source TEXT, target TEXT, stamp REAL, PRIMARY KEY(method,lab));
"""


def epoch(db):
    return db.execute("SELECT changes FROM meta_epoch").fetchone()[0]


def _outcome(row):
    if not row or row["state"] != "done" or row["review"] == "rejected":
        return None
    try:
        result = json.loads(row["result"])
        if (result["lab"] == row["lab"] and result["case"] == row["number"]
                and research.digest(result) == row["digest"]):
            return result["outcome"]
    except (KeyError, TypeError, ValueError):
        pass


def _eligible(db, row, protocol):
    from . import meta
    if (row["state"] != "queued" or not row["parent"] or row["attempts"] or meta.protocol(row["lab"], row["number"]) != protocol
            or db.execute("SELECT 1 FROM meta_choices WHERE trial=? OR other=?", (row["id"],)*2).fetchone()):
        return
    p = db.execute("SELECT * FROM trials WHERE id=?", (row["parent"],)).fetchone()
    if p and p["finished"] and p["finished"] < time.time() and meta.protocol(p["lab"], p["number"]) == protocol:
        source = _outcome(p)
        if source in ("Negative", "Positive"):
            parent = meta.Trial(p["id"], p["lab"], p["number"], None, None, p["finished"],
                                source, False, protocol)
            child = meta.Trial(row["id"], row["lab"], row["number"], p["id"], None, None,
                               None, False, protocol)
            move = meta._move(parent, child)
            if move:
                return source, p["digest"], move


def _policies(study):
    """Copy just the action and its historical evidence. No executable policy."""
    fields = ("lab", "protocol", "action", "train", "held", "preferred", "rate", "baseline",
              "loss", "baseline_loss", "probability", "prior", "first", "last")
    return {(p["lab"], p["protocol"], p["action"]): {k: p.get(k) for k in fields}
            for p in study.get("policies", ()) if p.get("active") is True}


def choose(db, trial, plan):
    """Inside the claim transaction after capacity checks. Preserve priority flags and retries."""
    from . import meta
    if (not plan or plan.get("epoch") != epoch(db) or time.time() >= plan.get("expires", 0)
            or type(plan.get("run")) is not int or plan["run"] < 1 or type(plan.get("adopted")) is not bool
            or not plan.get("study") or plan.get("fingerprint") != research.digest(plan["study"])):
        return trial
    lab = trial["lab"]
    candidates = meta.candidates(plan["study"], lab)
    if not candidates or trial["id"] in candidates:
        return trial
    protocol = meta.protocol(lab, trial["number"])
    if not protocol:
        return trial
    baseline = _eligible(db, trial, protocol)
    if not baseline:
        return trial
    group = plan["run"]
    rules = _policies(plan["study"])
    strategy = "Monitor" if plan["adopted"] else "Randomised"
    latest = db.execute("SELECT coalesce(max(run),0) FROM meta_choices").fetchone()[0]
    current, kind = db.execute("SELECT count(*),min(strategy) FROM meta_choices WHERE run=?", (group,)).fetchone()
    if group not in (latest, latest+1) or current >= N or (kind and kind != strategy):
        return trial
    if plan["adopted"]:
        # The observer performs all scoring outside the writer. Do not admit a
        # new action or continue after a failure between observation cycles.
        support = plan.get("support", ())
        if group <= 1 or not support or db.execute("""SELECT 1 FROM meta_choices c
                JOIN trials t ON t.id=c.trial WHERE c.run=? AND t.state='failed' LIMIT 1""",
                (group,)).fetchone():
            return trial
        tested = db.execute("""SELECT c.lab,w.protocol,w.action FROM meta_choices c
                JOIN meta_witness w ON w.choice=c.seq
                WHERE c.run=? AND c.strategy='Randomised' AND c.lab=? AND w.protocol=?
                GROUP BY c.lab,w.protocol,w.action HAVING count(DISTINCT c.arm)=2""",
                (group-1, lab, protocol))
        allowed = {tuple(row) for row in tested if list(row) in support}
        rules = {k: v for k, v in rules.items() if k in allowed}
    if not rules:
        return trial
    # Drive by at most 64 preselected IDs, checking at most eight source payloads.
    for pick in db.execute("""SELECT t.rowid,t.* FROM json_each(?) j CROSS JOIN trials t
               WHERE t.id=j.value AND t.lab=? AND t.state='queued' AND t.weight=? AND t.bonus=? AND t.id!=?
               AND t.attempts=0 AND NOT EXISTS (
                   SELECT 1 FROM meta_choices c WHERE c.trial=t.id OR c.other=t.id)
               ORDER BY j.key LIMIT 8""",
               (json.dumps(candidates[:64]), lab, trial["weight"], trial["bonus"], trial["id"])):
        proposed = _eligible(db, pick, protocol)
        if not proposed or (lab, protocol, proposed[2]) not in rules:
            continue
        witness = rules[lab, protocol, proposed[2]]
        # Randomise only after both choices are proven eligible. No double enrolment.
        arm = "B" if plan["adopted"] or secrets.randbelow(2) else "A"
        selected, other, (source, digest, _) = ((pick, trial, proposed) if arm == "B"
                                             else (trial, pick, baseline))
        pair = db.execute("""INSERT INTO meta_choices(stamp,run,arm,lab,trial,other,parent,source,digest,study,strategy)
                      VALUES(?,?,?,?,?,?,?,?,?,?,?)""", (time.time(), group, arm, lab, selected["id"],
                      other["id"], selected["parent"], source, digest, plan["fingerprint"],
                      strategy)).lastrowid
        snapshot = dict(rule=witness, baseline=trial["id"], candidate=pick["id"], arm=arm,
                        baselineParent=trial["parent"], baselineDigest=baseline[1], baselineAction=baseline[2],
                        parent=pick["parent"], digest=proposed[1], study=plan["fingerprint"])
        db.execute("INSERT INTO meta_witness VALUES(?,?,?,?)",
                   (pair, protocol, proposed[2], research.dump(snapshot)))
        return selected
    return trial


def _tail(a, b):
    """One-sided fixed-horizon Fisher comparison. Descriptive for adaptive queues."""
    na, nb = a["assigned"], b["assigned"]
    wins = a["hits"] + b["hits"]
    return sum(comb(nb, k)*comb(na, wins-k) for k in range(b["hits"], min(nb, wins)+1)) / comb(na+nb, wins)


def evaluate(arms, run, deployed=False):
    a, b = arms
    if sum(x["assigned"] for x in arms) < N:
        return ("Monitoring" if deployed else "Collecting", "Waiting for eligible opportunities.", None)
    if any(x["assigned"] != x["completed"] + x["failed"] for x in arms):
        return "Pending", "Wait for all assigned jobs, including retries.", None
    if deployed:
        return "Recheck", "Limited deployment complete. Return to random comparison.", None
    if min(x["assigned"] for x in arms) < 32:
        return "Retained", "Too few assignments in one arm.", None
    p = _tail(a, b)
    if any(x["invalid"] for x in arms):
        return "Retained", "Evidence changed or timing unavailable.", p
    if (b["rate"] >= a["rate"] + .05 and p <= .05/(run*(run+1))
            and b["failed"]/b["assigned"] <= a["failed"]/a["assigned"]
            and b["slot_seconds"] / b["assigned"] <= 1.1 * a["slot_seconds"] / a["assigned"]
            and b["hits"] and (not a["hits"] or b["seconds_per_hit"] < a["seconds_per_hit"])):
        return "Adopted", "More reversals at lower slot cost per reversal. Limit deployment to one block.", p
    return "Retained", "The evidence or resource checks favour keeping the default.", p


def _block(db, run):
    arms = [dict(arm=k, name=label, assigned=0, completed=0, failed=0, hits=0, invalid=0,
                 rate=None, slot_seconds=0., seconds_per_hit=None) for k, label in (("A","Default"),("B","META"))]
    admissions = []
    deployed = False
    choices = db.execute("""SELECT c.*,w.protocol,w.action FROM meta_choices c
            LEFT JOIN meta_witness w ON w.choice=c.seq WHERE c.run=? ORDER BY c.seq""", (run,)).fetchall()
    trials, retries = {}, {}
    if choices:
        # One read per block, at most N pairs. Stream packets and only keep
        # validated outcomes and the fields needed for witness/cost checks.
        for row in getattr(db,"stream",db.execute)("""SELECT id,state,review,lab,number,result,digest,
                parent,started,finished,allocated FROM trials WHERE id IN (
                    SELECT trial FROM meta_choices WHERE run=?
                    UNION SELECT parent FROM meta_choices WHERE run=?)""", (run,run)):
            trials[row["id"]] = dict(state=row["state"], digest=row["digest"], parent=row["parent"],
                                     started=row["started"], finished=row["finished"],
                                     allocated=row["allocated"], outcome=_outcome(row))
        for prior in db.execute("""SELECT p.trial,p.started,p.finished,p.allocated FROM prior_attempts p
                JOIN meta_choices c ON c.trial=p.trial WHERE c.run=?""", (run,)):
            retries.setdefault(prior["trial"], []).append(prior)
    for c in choices:
        deployed = c["strategy"] == "Monitor"
        a = arms[int(c["arm"] == "B")]
        a["assigned"] += 1
        t = trials.get(c["trial"])
        p = trials.get(c["parent"])
        outcome = "Pending"
        if not t or t["state"] in ("done", "failed"):
            failed = not t or t["state"] == "failed"
            a["failed" if failed else "completed"] += 1
            result = t["outcome"] if t else None
            prior = retries.get(c["trial"], [])
            timings = prior + ([t] if t else [])
            measured = all(x["started"] and x["finished"] and x["finished"] > x["started"]
                           and x["allocated"] for x in timings)
            if measured:
                a["slot_seconds"] += sum((x["finished"]-x["started"])*x["allocated"] for x in timings)
            valid = (p and t and p["digest"] == c["digest"] and t["parent"] == c["parent"]
                     and p["outcome"] == c["source"] and (failed or result))
            if not valid or not measured:
                a["invalid"] += 1
            hit = bool(valid and result in ("Negative","Positive") and result != c["source"])
            a["hits"] += hit
            outcome = ("Failed" if failed else "Withdrawn" if not valid else "Reversal" if hit else "No reversal")
        admissions.append(dict(time=c["stamp"], lab=c["lab"], trial=c["trial"], arm=c["arm"],
                               kind=c["strategy"], outcome=outcome, study=c["study"],
                               protocol=c["protocol"], action=c["action"]))
    for a in arms:
        settled = a["completed"] + a["failed"]
        a["rate"] = a["hits"]/settled if settled else None
        a["seconds_per_hit"] = a["slot_seconds"]/a["hits"] if a["hits"] else None
    state, reason, p = evaluate(arms, run, deployed)
    return dict(run=run, arms=arms, state=state, reason=reason, p=p), admissions


def _support(admissions, study):
    # Require exposure in both randomised arms. Historical eligibility can
    # shrink this set, but never extend it with a new move or programme.
    exposed = [{(x["lab"],x["protocol"],x["action"]) for x in admissions
                if x["arm"] == arm and x["action"] and x["kind"] == "Randomised"}
               for arm in ("A", "B")]
    tested = exposed[0] & exposed[1]
    if study is not None:
        tested &= _policies(study).keys()
    return [list(key) for key in sorted(tested)]


def report(db, study=None):
    run = db.execute("SELECT coalesce(max(run),1) FROM meta_choices").fetchone()[0]
    result, admissions = _block(db, run)
    advance = result["state"] in ("Retained", "Adopted", "Recheck")
    adopted = result["state"] == "Adopted"
    support = _support(admissions, study) if adopted else []
    if adopted and not support:
        result.update(state="Retained", reason="No tested move still qualifies in both arms.")
        adopted = False
    if admissions and admissions[-1]["kind"] == "Monitor" and run > 1:
        prior, tested = _block(db, run-1)
        support = _support(tested, study)
        a = prior["arms"][0]
        b = result["arms"][1]
        settled = b["completed"] + b["failed"]
        # Stop on withdrawn supporting evidence, failures or a recent loss of yield.
        if (not support or prior["state"] != "Adopted" or b["invalid"] or b["failed"] or
            (settled >= 16 and (b["rate"] < a["rate"] or
             b["slot_seconds"]/settled > 1.1 * a["slot_seconds"]/a["assigned"]))):
            result.update(state="Rolled back", reason="Supporting evidence, reliability or monitored efficiency deteriorated.")
            advance = True
        adopted = not advance
    result.update(nextRun=run+int(advance), adopted=adopted, target=N,
                  support=support if adopted else [],
                  endpoint="Opposite definitive outcome to the parent under the same protocol.",
                  boundary="One eligible turn in five. Both alternatives remain available to ordinary scheduling. "
                           "Fixed blocks of 128. The one-sided comparison is exploratory because queue choices interact.")
    return result, admissions[-24:][::-1]


def resume(db, plan):
    with db:
        db.execute("BEGIN IMMEDIATE")
        if (time.time() < plan["expires"] and plan["epoch"] == epoch(db)
                and db.execute("SELECT mode FROM director").fetchone()[0] == "running"):
            revival(db,plan["reopen"])


def revival(db, proposal):
    """Reopen at most one idle protocol per scan using a newly detected exception."""
    from . import ledger
    if not proposal:
        return
    lab, method, source, number = proposal
    if (db.execute("SELECT 1 FROM trials WHERE lab=? AND state!='done'", (lab,)).fetchone()
            or not db.execute("SELECT 1 FROM labs WHERE lab=? AND enabled AND NOT paused AND blocked=''", (lab,)).fetchone()
            or db.execute("SELECT 1 FROM meta_revivals WHERE lab=? AND method=?", (lab, method)).fetchone()
            or not db.execute("""SELECT 1 FROM extraction_evidence e JOIN extraction_sources s ON s.seq=e.seq
                JOIN trials t ON t.id=s.trial WHERE method=? AND matches=0 AND t.id=? AND t.lab=?
                AND t.state='done' AND t.review!='rejected'""", (method,source,lab)).fetchone()):
        return
    target = ledger.propose(db, lab, number, source, "Revisit a counterexample identified by ATHENA-META.", 3)
    if target:
        db.execute("INSERT INTO meta_revivals VALUES(?,?,?,?,?)", (method, lab, source, target, time.time()))
        ledger.event(db, f"META · {source} reopened {lab} with {target}")


def revisit(db, closed):
    engine = None
    for lab in closed:
        if lab.removeprefix("INV-") not in science.LABS:
            continue
        # Exhausted sweeps cannot produce a new neighbour. Avoid a full
        # counterexample search for every already-complete direction.
        occupied = {n for (n,) in db.execute("""SELECT number FROM trials WHERE lab=?
                     AND number>=? AND number<?""", (lab, science.COUNT, science.COUNT+63*128))
                    if type(n) is int}
        if len(occupied) == 63*128:
            continue
        if engine is None:
            engine = extraction.engine()
        rows = db.execute("""SELECT e.method,t.* FROM extraction_evidence e JOIN extraction_sources s ON s.seq=e.seq
            JOIN trials t ON t.id=s.trial JOIN extraction_methods m ON m.id=e.method
            JOIN extraction_rounds r ON r.generation=m.generation
            WHERE r.decision='admitted' AND r.engine=? AND t.lab=? AND matches=0 AND t.state='done' AND t.review!='rejected'
            AND t.number>=? AND t.number<? AND m.pos>=r.last_seq
            AND NOT EXISTS(SELECT 1 FROM meta_revivals v WHERE v.lab=t.lab AND v.method=e.method)
            ORDER BY e.seq DESC LIMIT 32""", (engine, lab, science.COUNT, science.COUNT+63*128))
        for t in rows:
            if not _outcome(t):
                continue
            w, step = research.dimensions(t["number"])
            for dw, ds in ((0,1),(0,-1),(1,0),(-1,0)):
                if 2 <= w+dw <= 64 and 0 <= step+ds <= 127:
                    n = research.sweep(w+dw, step+ds)
                    if n not in occupied:
                        return lab,t["method"],t["id"],n
