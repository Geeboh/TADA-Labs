"""SQLite is the recovery boundary. Outcomes and new assignments commit together."""
from collections import defaultdict
import json
import os
import sqlite3
import time
from typing import NamedTuple

from . import instrument
from . import execution
from . import research as r, interests, documentation, funding, trends, reflection, improvement, frontier, pages
from .science import LABS
from . import resilience, experiment, operating_policy
from . import trial_review, work_queue, maintenance, exchange, fieldwork, highlights, rules, extraction, flow
from .workspace import PORTFOLIO, active, assigned_branch, portfolio

ADAPTERS = tuple(k for k, v in PORTFOLIO.items() if v["mode"] in ("active", "eligible"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS prior_attempts (
    lab TEXT, trial TEXT, attempt INTEGER, started REAL, finished REAL, allocated INTEGER,
    PRIMARY KEY(trial, attempt));
CREATE TABLE IF NOT EXISTS signals (lab TEXT,reason TEXT,source TEXT,target TEXT,time REAL, PRIMARY KEY(source,target));
CREATE TABLE IF NOT EXISTS interests (topic TEXT PRIMARY KEY, level INTEGER);
CREATE TABLE IF NOT EXISTS director (
    id INTEGER PRIMARY KEY CHECK(id=1), mode TEXT, slots INTEGER, seconds INTEGER, engine TEXT);
CREATE TABLE IF NOT EXISTS labs (
    lab TEXT PRIMARY KEY, cap INTEGER, paused INTEGER DEFAULT 0, blocked TEXT DEFAULT '',
    revision TEXT DEFAULT '', last INTEGER DEFAULT 0, served INTEGER DEFAULT 0, enabled INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS trials (
    id TEXT PRIMARY KEY, lab TEXT REFERENCES labs, number INTEGER, parent TEXT REFERENCES trials,
    reason TEXT, hypothesis TEXT, test TEXT, weight INTEGER, priority INTEGER, bonus INTEGER DEFAULT 0, allocated INTEGER DEFAULT 0,
    state TEXT DEFAULT 'queued', attempts INTEGER DEFAULT 0, error TEXT DEFAULT '',
    revision TEXT, result TEXT, digest TEXT, review TEXT DEFAULT 'pending', review_note TEXT DEFAULT '',
    started REAL, finished REAL, UNIQUE(lab, number));
CREATE INDEX IF NOT EXISTS trial_active_slots ON trials(lab,allocated) WHERE state='running';
CREATE INDEX IF NOT EXISTS trial_accepted_review ON trials(finished,id) WHERE state='done' AND review='accepted';
CREATE INDEX IF NOT EXISTS trial_pending_review ON trials(finished,id) WHERE state='done' AND review='pending';
CREATE INDEX IF NOT EXISTS completed ON trials(lab, finished DESC, id DESC);
CREATE INDEX IF NOT EXISTS matched ON trials(number,lab);
CREATE INDEX IF NOT EXISTS ready ON trials(lab,state,priority);
CREATE INDEX IF NOT EXISTS children ON trials(parent);
CREATE TABLE IF NOT EXISTS editorial (id INTEGER PRIMARY KEY, generation INTEGER);
INSERT OR IGNORE INTO editorial VALUES(1,0);
CREATE TRIGGER IF NOT EXISTS new_results AFTER UPDATE OF result,review ON trials
BEGIN UPDATE editorial SET generation=generation+1; END;
CREATE TABLE IF NOT EXISTS events (time REAL, message TEXT);
CREATE TABLE IF NOT EXISTS projected_receipts (key TEXT PRIMARY KEY, sha256 TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS evidence_objects (key TEXT PRIMARY KEY REFERENCES projected_receipts(key), object_sha256 TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS receipt_objects (key TEXT PRIMARY KEY NOT NULL, sha256 TEXT NOT NULL, record TEXT NOT NULL);
"""


@instrument.measured("Ledger connection")
def connect(base, *, backend=None, dsn=None, schema=None, read_only=False, timeout=15, statement_timeout=None):
    """Select the persisted authority unless an isolated fixture requests a backend."""
    from . import backend as authority
    base=__import__("pathlib").Path(base)
    fd=authority.lock(base)
    try:
        cfg=authority.configuration(base)
        if cfg.get("phase","active")!="active":
            raise RuntimeError("Interrupted ledger authority transfer; resume storage migrate or rollback as indicated by storage status")
        if backend is None:
            backend=cfg["backend"]
            dsn=cfg.get("dsn")
            schema=cfg.get("schema")
        elif cfg["backend"]!="sqlite":
            raise ValueError("Explicit backend cannot bypass active authority")
        if backend=="postgresql":
            if not dsn or not schema: raise ValueError("PostgreSQL requires explicit configuration")
            authority.driver(base)
            from .postgres_ledger import Session
            db=Session(dsn,schema,read_only=read_only,timeout=timeout,
                       concurrent=cfg["backend"]=="postgresql",statement_timeout=statement_timeout,base=base)
            if cfg["backend"]=="postgresql" and (db.source_sha256!=cfg["source_sha256"] or db.authority_id!=cfg.get("authority_id")):
                db.close()
                raise ValueError("PostgreSQL source manifest differs from authority")
            try: db.own_authority(cfg.get("authority_id"))
            except BaseException:
                db.close()
                raise
        elif backend=="sqlite" and dsn is None and schema is None:
            path=base/"director.db"
            if path.is_symlink(): raise ValueError("Linked ledger")
            db=sqlite3.connect(path.absolute().as_uri()+"?mode=ro" if read_only else path,
                               uri=read_only,timeout=timeout,factory=resilience.LedgerConnection)
            db.row_factory=sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            if read_only: db.execute("PRAGMA query_only=ON")
        else:
            raise ValueError("Invalid ledger backend configuration")
        db.authority_fd=fd
        db.control_path=None if read_only else base/"control-admission.lock"
        return db
    except BaseException:
        os.close(fd)
        raise


def initialize(base):
    from . import backend
    db=connect(base)
    try:
        if backend.name(base)=="sqlite":
            db.execute("PRAGMA journal_mode=WAL")
            _initialize(db)
        else:
            # Native migration already creates the complete versioned schema.
            # A future schema revision needs an explicit native migration.
            db.verify_contract()
    except BaseException:
        db.close()
        raise
    return db


def _initialize(db):
    # executescript commits any pending transaction before running the script.
    # Start inside it so schema, seed rows and backfills have one durability boundary.
    slots = min(8, len(os.sched_getaffinity(0)))
    with db:
        db.executescript("BEGIN IMMEDIATE;\n" + SCHEMA + reflection.SCHEMA + improvement.SCHEMA
                         + work_queue.SCHEMA + frontier.SCHEMA + pages.SCHEMA + exchange.SCHEMA + highlights.SCHEMA
                         + rules.SCHEMA + extraction.SCHEMA + experiment.SCHEMA + trial_review.SCHEMA)
        db.execute("INSERT OR IGNORE INTO director VALUES(1,'stopped',?,60,?)", (slots, r.engine()))
        for lab in ADAPTERS:
            db.execute("INSERT OR IGNORE INTO labs(lab,cap,enabled) VALUES(?,4,?)", (lab, lab in LABS))
            if lab not in LABS:
                continue
            for i in (0, 1):
                propose(db, lab, i, None, "Seed a matched small-tile comparison.", 10)
        trial_review.seed(db)
        extraction.initialize(db)
        exchange.backfill(db)
        rules.backfill(db)


def settings(db):
    return db.execute("SELECT * FROM director").fetchone()


def event(db, text):
    db.execute("INSERT INTO events VALUES(?,?)", (time.time(), text))


def propose(db, lab, case, parent, reason, priority):
    if fieldwork.valid(lab) and db.execute("SELECT 1 FROM field_labs WHERE lab=?", (lab,)).fetchone():
        hypothesis, test = fieldwork.protocol(lab, case)
        return enqueue(db, lab, case, parent, reason, priority, hypothesis, test, 1)
    if lab not in ADAPTERS or lab == frontier.LAB:
        raise ValueError("unknown adapter")
    hypothesis, test = r.protocol(lab, case)
    return enqueue(db, lab, case, parent, reason, priority, hypothesis, test, r.weight(case))


def enqueue(db, lab, case, parent, reason, priority, hypothesis, test, weight):
    identity = f"{lab}-{case:05d}"
    inserted = db.execute("""
        INSERT INTO trials(id,lab,number,parent,reason,hypothesis,test,weight,priority)
        VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(lab,number) DO NOTHING""",
        (identity, lab, case, parent, reason, hypothesis, test, weight, priority))
    if inserted.rowcount:
        row = dict(id=identity,lab=lab,parent=parent,hypothesis=hypothesis,reason=reason)
        bonus = interests.score(interests.flags(db), row)
        if bonus:
            db.execute("UPDATE trials SET bonus=? WHERE id=?", (bonus, identity))
        return identity


def assign(db, identity, result):
    """Route measurements only, never prose or commands from an adviser."""
    children = []
    local = 0
    for lab, number, priority, reason in r.followups(result):
        same = lab == result["lab"]
        if same and local >= 2:
            continue
        new = propose(db, lab, number, identity, reason, priority)
        if new:
            children.append(new)
            local += same
    if result["lab"].startswith("INV-"):
        recipient = result["recipient"]
        if db.execute("SELECT enabled FROM labs WHERE lab=?", (recipient,)).fetchone()[0]:
            cross = propose(db, recipient, result["case"], identity, "Repeat row alignment across predictors.", 2)
            if cross:
                children.append(cross)
    return children


def incubate(db, source):
    """Spin up an isolated investigation only when observations support its question."""
    lab = "INV-" + source
    if db.execute("SELECT enabled FROM labs WHERE lab=?", (lab,)).fetchone()[0]:
        return
    # Prefer measured drops. A sustained absence is also worth challenging.
    rows = db.execute("""SELECT id,number,json_array_length(result,'$.decreases') AS falls
        FROM trials WHERE lab=? AND number>=? AND number<? AND state='done' AND review!='rejected'
        ORDER BY falls DESC,number LIMIT 12""", (source, r.s.COUNT, frontier.OFFSET)).fetchall()
    if len(rows) < 2:
        return
    strength = interests.match(interests.flags(db), source, PORTFOLIO[source]["name"],
                              PORTFOLIO[lab]["name"], *[x["id"] for x in rows])
    drops = sum(bool(x["falls"]) for x in rows)
    if min(5, len(rows)) + min(3, drops) + strength < 5:
        return
    reason = f"Row alignment in {source}. {drops}/{len(rows)} sweeps had drops. Interest +{strength}."
    db.execute("UPDATE labs SET enabled=1 WHERE lab=?", (lab,))
    for row in rows[:2]:
        propose(db, lab, row["number"], row["id"], reason, 10)
    event(db, f"Opened {lab} · {reason}")


@resilience.control_transaction
def control(db, change, *, dashboard=False):
    def integer(key, high):
        v = change[key]
        if type(v) is not int or not 1 <= v <= high:
            raise ValueError(f"{key} must be an integer in 1..{high}")
        return v
    if not isinstance(change, dict):
        raise ValueError("expected configuration object")
    with db:
        db.execute("BEGIN IMMEDIATE")
        if set(change) == {"mode"} and change["mode"] in ("running", "paused", "stopped"):
            db.execute("UPDATE director SET mode=?", (change["mode"],))
        elif set(change) == {"slots", "seconds"}:
            db.execute("UPDATE director SET slots=?,seconds=?", (integer("slots", 64), integer("seconds", 600)))
        elif set(change) == {"topic", "level"}:
            interests.set_flag(db, change["topic"], change["level"])
            for source in LABS:
                incubate(db, source)
        elif (set(change) == {"lab", "cap", "paused"} and isinstance(change["lab"], str)
              and db.execute("SELECT 1 FROM labs WHERE lab=?", (change["lab"],)).fetchone()
              and type(change["paused"]) is bool):
            db.execute("UPDATE labs SET cap=?,paused=? WHERE lab=?",
                       (integer("cap", 64), change["paused"], change["lab"]))
        else:
            raise ValueError("unsupported control")
        event(db, "Control " + r.dump(change))
        if dashboard:
            reflection.success(db, "Dashboard controls", "")


class Reservation(NamedTuple):
    lab: str
    slots: int


@resilience.transaction
@instrument.measured("Trial admission")
def claim(db, allowed, plan=None, *, report_wait=False):
    """Least recently served first. Reserve space for the next heavy trial as others drain."""
    with db:
        db.execute("BEGIN IMMEDIATE")
        cfg = settings(db)
        if cfg["mode"] != "running":
            return None
        used = execution.trial_usage(db)
        physical = sum(used.values()) + work_queue.occupied(db) + trial_review.occupied(db)
        free = min(cfg["slots"]-physical,execution.remaining(db,cfg["slots"],science=True))
        if free < 1:
            return None
        for spec in db.execute("""SELECT * FROM (SELECT *, (SELECT coalesce(max(bonus),0) FROM trials
                 WHERE trials.lab=labs.lab AND state='queued') AS boost
                 FROM labs WHERE enabled AND NOT paused AND blocked='') AS ranked ORDER BY last-boost, last, lab"""):
            lab = spec["lab"]
            if lab not in allowed:
                continue
            # Every fifth admission uses queue age, even if newer anomalies score higher.
            oldest = spec["served"] % 5 == 4
            retry = reflection.solo(db, lab)
            if retry and used.get(lab):
                continue
            trial = db.execute("""SELECT rowid,* FROM trials WHERE lab=? AND state='queued'
                                ORDER BY id=? DESC, CASE WHEN ? THEN 0 ELSE priority+bonus END DESC,rowid LIMIT 1""",
                               (lab, retry[0] if retry else "", oldest)).fetchone()
            if trial is None:
                continue
            demand = improvement.reserve(db, lab, trial["weight"])
            if (operating_policy.DESIGN[2] != "original" and not retry and not trial["attempts"]
                    and trial["weight"] == 1):
                from .engineering_forge import timeout_weights
                if timeout_weights(db, lab, time.time()):
                    demand = operating_policy.reserve(demand, spec["cap"], cfg["slots"])
            cost = min(spec["cap"] if retry else demand, spec["cap"], cfg["slots"])
            if used.get(lab, 0) + cost > spec["cap"]:
                continue
            if free < cost:
                return Reservation(lab,cost) if report_wait else None
            # Both alternatives must fit this exact reservation. Protect age and recovery turns.
            if plan and not retry and spec["served"] % 5 == 2 and not trial["attempts"]:
                db.execute("SAVEPOINT meta_choice")
                try:
                    before = db.total_changes
                    selected = experiment.choose(db, trial, plan)
                except Exception as error:
                    db.execute("ROLLBACK TO meta_choice")
                    event(db, f"META selection deferred · {type(error).__name__}")
                    if not db.execute("SELECT 1 FROM lessons WHERE lab='META selection' AND time>?",
                                      (time.time()-90,)).fetchone():
                        reflection.operational(db, "META selection", "Recheck the allocation plan and its supporting evidence.")
                else:
                    trial = selected
                    if db.total_changes > before:
                        reflection.success(db, "META selection", "")
                finally:
                    db.execute("RELEASE meta_choice")
            payload = {}
            if fieldwork.valid(lab):
                payload["field"] = db.execute("SELECT runtime FROM field_labs WHERE lab=?", (lab,)).fetchone()[0]
            elif trial["number"] > frontier.OFFSET:
                try:
                    payload["method"] = frontier.inputs(db, lab, trial["number"])
                except ValueError as exc:
                    db.execute("UPDATE labs SET blocked=? WHERE lab=?", (str(exc), lab))
                    reflection.incident(db, lab, trial["id"], exc)
                    event(db, f"{trial['id']} held · {exc}")
                    continue
            tier, _ = funding.award(db, lab)
            # An extra turn retains the previous service time once, never twice.
            period = {1: 5, 2: 3}.get(tier)
            extra = bool(period and (spec["served"] + 2) % period == 0)
            db.execute("""UPDATE labs SET served=served+1,
                         last=CASE WHEN ? THEN last ELSE (SELECT max(last)+1 FROM labs) END
                         WHERE lab=?""", (extra, lab))
            if trial["attempts"]:
                db.execute("""INSERT INTO prior_attempts SELECT lab,id,attempts,started,finished,allocated
                           FROM trials WHERE id=?""", (trial["id"],))
            db.execute("""UPDATE trials SET state='running',attempts=attempts+1,allocated=?,started=?,finished=NULL,revision=?,error=''
                       WHERE id=?""", (cost, time.time(), spec["revision"], trial["id"]))
            work_queue.record_peak(db, physical+cost)
            return dict(trial, revision=spec["revision"], seconds=cfg["seconds"], cost=cost, **payload)


def validate_result(db, job, result):
    if (not isinstance(result, dict) or not {"lab", "case", "outcome", "measurements", "question",
            "finding", "next", "recipient", "cases"}.issubset(result)
            or (job["lab"], job["number"]) != (result["lab"], result["case"])):
        raise ValueError("worker identity mismatch")
    generated = job["number"] > frontier.OFFSET
    derived = fieldwork.valid(job["lab"])
    if derived:
        if job.get("field") != fieldwork.engine():
            raise ValueError("field engine changed")
        fieldwork.verify(job["lab"], job["number"], result)
    elif generated:
        # Replay outside the write transaction. Only the director can commit results.
        frontier.check(db, job["lab"], job["number"], result)
    return generated, derived


def commit_result(db, job, result):
    """Durably record the validated scientific result, without deriving work."""
    digest = r.digest(result)
    updated = db.execute("""UPDATE trials SET state='done',result=?,digest=?,finished=?
                          WHERE id=? AND state='running'""",
                         (r.dump(result), digest, time.time(), job["id"]))
    if updated.rowcount != 1:
        raise ValueError("unclaimed result")


def analyze_result(db, job, result, validated):
    """Derive follow-ups and evidence from an already committed result."""
    generated, derived = validated
    digest = r.digest(result)
    reflection.success(db, job["lab"], job["id"])
    exchange.observe(db, job['id'], result)
    rules.observe(db, job["id"], result, digest)
    if derived:
        children = []
        for number in result["next"]:
            child = propose(db, job["lab"], number, job["id"], "Vary one layout condition.", 2)
            if child:
                children.append(child)
                break
    elif generated:
        children = frontier.incorporate(db, job, result)
    else:
        children = assign(db, job["id"], result)
        trends.reconsider(db, propose, job["id"], job["lab"], job["number"])
        if job["lab"] in LABS and job["number"] >= r.s.COUNT:
            incubate(db, job["lab"])
    event(db, f"{job['id']} · {result['outcome']} · " +
          ("assigned " + ", ".join(children) if children else "no new neighbours"))


def apply_result(db, job, result, validated):
    """Legacy/finite path: completion and scientific analysis remain atomic."""
    commit_result(db,job,result)
    analyze_result(db,job,result,validated)


@resilience.transaction
def finish(db, job, result):
    validated = validate_result(db, job, result)
    with db:
        db.execute("BEGIN IMMEDIATE")
        apply_result(db, job, result, validated)


@resilience.transaction
def fail(db, job, error):
    with db:
        db.execute("BEGIN IMMEDIATE")
        reflection.incident(db, job["lab"], job["id"], error)
        from subprocess import TimeoutExpired
        state = "queued" if isinstance(error, TimeoutExpired) and job["attempts"] < 1 else "failed"
        db.execute("UPDATE trials SET state=?,error=?,finished=? WHERE id=?",
                   (state, str(error)[:500], time.time(), job["id"]))
        event(db, f"{job['id']} failed · {str(error)[:300]}")
        return state


@resilience.transaction
def recover(db):
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("UPDATE improvements SET decision='interrupted',reason='Retained prior policy' WHERE decision='running'")
        for lab, identity in db.execute("SELECT lab,id FROM trials WHERE state='running'"):
            reflection.incident(db, lab, identity, InterruptedError())
        count = db.execute("""UPDATE trials SET state=CASE WHEN attempts>=3 THEN 'failed' ELSE 'queued' END,
                            error='interrupted before commit' WHERE state='running'""").rowcount
        if count:
            event(db, f"Recovered {count} interrupted claims. Held after three interruptions.")
        return count


def records(db, identity=None, *, shortlist=None, reviewed_only=False):
    links = defaultdict(list)
    selected = None if shortlist is None else r.dump(shortlist)
    if identity is not None and shortlist is not None and identity not in shortlist:
        return
    if identity is not None:
        child_rows = db.execute("SELECT parent,id FROM trials WHERE parent=? ORDER BY id",(identity,))
    elif reviewed_only:
        child_rows = db.execute("""SELECT t.parent,t.id FROM trials p
             CROSS JOIN trials t ON t.parent=p.id WHERE p.state='done' AND p.review='accepted'
             ORDER BY t.id""")
    else:
        child_rows = db.execute("""SELECT parent,id FROM trials WHERE parent IS NOT NULL
            AND (? IS NULL OR parent IN (SELECT value FROM json_each(?))) ORDER BY id""", (selected, selected))
    for row in child_rows:
        links[row["parent"]].append(row["id"])
    engine = settings(db)["engine"]
    fields = dict(db.execute("SELECT lab,runtime FROM field_labs")) if db.execute(
        "SELECT 1 FROM labs WHERE lab GLOB 'FIELD-*'").fetchone() else {}
    where, args = ("id=?", (identity,)) if identity is not None else ("(? IS NULL OR id IN (SELECT value FROM json_each(?)))",(selected, selected))
    if reviewed_only:
        where += " AND review='accepted'"
    for row in db.execute("""SELECT (SELECT runtime FROM method_rounds m WHERE m.number=t.number) runtime,
                           id,lab,number AS 'case',revision,digest,review,review_note,parent,
                           reason,hypothesis,test,result FROM trials t WHERE state='done'
                           AND """+where+" ORDER BY finished,id", args):
        result = json.loads(row["result"])
        if r.digest(result) != row["digest"] or (result["lab"], result["case"]) != (row["lab"], row["case"]):
            raise ValueError(f"invalid evidence for {row['id']}")
        record = dict(row, result=result, assigned=links[row["id"]])
        record["engine"] = record.pop("runtime") or fields.get(row["lab"], engine)
        yield record


@instrument.measured("Ledger status snapshot")
def status(db, base):
    cfg = settings(db)
    from . import backend
    response = dict(cfg, backend=backend.name(base), publication=pages.status(db, base), interests=interests.flags(db), active=active(base), labs=[], pending=0, accepted=0, rejected=0)
    response["health"] = ("active" if response["active"] else
                          "interrupted" if cfg["mode"] == "running" else "inactive")
    try:
        response["updates"] = maintenance.status(base)
    except (OSError, ValueError):
        response["updates"] = {"result": "Status unavailable"}
    response["research"] = work_queue.summary(db,director_active=response["active"])
    sample=response["research"].get("supervision") or {}
    waiting=set(sample.get("awaiting_commit_ids",[])) if response["active"] and 0<=time.time()-sample.get("time",0)<20 else set()
    # One narrow aggregation instead of a full state scan per laboratory.
    tallies=defaultdict(dict)
    reviews=defaultdict(int)
    from . import pg_counts
    for lab,state,review,count in pg_counts.trial_totals(db):
        tallies[lab][state]=tallies[lab].get(state,0)+count
        if state=="done":
            reviews[review]+=count
    for lab, entry in portfolio(db).items():
        info = dict(entry, lab=lab, cap=0, busy=0, cost=0, queued=0, done=0, failed=0, blocked="", running=[])
        if lab in ADAPTERS or fieldwork.valid(lab):
            spec = db.execute("SELECT * FROM labs WHERE lab=?", (lab,)).fetchone()
            info["funding"], info["allocation"] = funding.award(db, lab)
            info.update(cap=spec["cap"], blocked=spec["blocked"], revision=spec["revision"])
            try:
                info["branch"] = assigned_branch(base, lab)
            except (OSError, ValueError) as exc:
                info.update(branch="unverified", blocked=str(exc))
            if spec["enabled"]:
                info["mode"] = "active"
            if spec["paused"]:
                info["mode"] = "paused"
            counts = tallies[lab]
            for key in ("queued", "done", "failed"):
                info[key] = counts.get(key, 0)
            if info["queued"]:
                candidate = db.execute("""SELECT id,hypothesis,reason,parent,attempts,
                        (SELECT lab FROM trials AS source WHERE source.id=trials.parent) AS parent_lab
                        FROM trials WHERE lab=? AND state='queued' ORDER BY priority+bonus DESC,rowid LIMIT 1""",(lab,)).fetchone()
                info["next"] = dict(candidate) if candidate else None
                if info["next"]:
                    info["next"]["blocking_reason"] = (
                        "Director "+cfg["mode"] if cfg["mode"]!="running" else
                        "Lab disabled" if not spec["enabled"] else "Lab paused" if spec["paused"] else
                        spec["blocked"] or ("Awaiting verified worktree" if not spec["revision"] else
                        "Awaiting admission, lab cap, or heavy-trial reservation"))
            for row in db.execute("""SELECT id,reason,started,hypothesis,parent,attempts,allocated AS weight,
                    (SELECT lab FROM trials AS source WHERE source.id=trials.parent) AS parent_lab
                    FROM trials WHERE lab=? AND state='running'""", (lab,)):
                item=dict(row)
                if row["id"] in waiting:
                    item["blocking_reason"]="Awaiting durable result projection"
                info["running"].append(item)
                if row["id"] not in waiting:
                    info["busy"] += 1
                    info["cost"] += row["weight"]
            if info.get("next") and cfg["mode"]=="running" and spec["enabled"] and not spec["paused"] and not spec["blocked"] and spec["revision"]:
                if reflection.solo(db,lab) and info["busy"]:
                    info["next"]["blocking_reason"] = "Timeout recovery requires an isolated lab retry"
                elif info["cost"] >= info["cap"]:
                    info["next"]["blocking_reason"] = "Configured laboratory cap occupied"
                else:
                    info["next"]["blocking_reason"] = "Eligible: awaiting admission or heavy-trial reservation"
        response["labs"].append(info)
    response.update(reviews)
    oldest = db.execute("SELECT min(finished) FROM trials WHERE state='done' AND review='pending'").fetchone()[0]
    response["meta_review"] = trial_review.status(db,director_active=response["active"])
    response["review_queue"] = dict(pending=response["pending"],oldest_age_seconds=max(0,time.time()-oldest) if oldest is not None else None,
                                    authority="Independent review required; replay does not confer acceptance")
    response["events"] = [dict(x) for x in db.execute("SELECT * FROM events ORDER BY rowid DESC LIMIT 14")]
    response["recent"] = [dict(row, page="") for row in db.execute("""
        WITH latest AS MATERIALIZED (
            SELECT id FROM trials WHERE state='done' ORDER BY finished DESC,id DESC LIMIT 12)
        SELECT t.id,t.lab,t.reason,t.review,t.parent,t.hypothesis,t.started,t.finished,
        (SELECT lab FROM trials AS source WHERE source.id=t.parent) AS parent_lab,
        json_extract(t.result,'$.question') AS question,json_extract(t.result,'$.finding') AS finding,
        json_extract(t.result,'$.outcome') AS outcome FROM latest JOIN trials t ON t.id=latest.id
        ORDER BY t.finished DESC,t.id DESC""")]
    marker = base / "library.selection"
    featured = json.loads(marker.read_text()) if marker.is_file() and not marker.is_symlink() else None
    for item in response["recent"]:
        item["score"] = interests.score(response["interests"], item)
        if not featured or item["id"] not in featured:
            continue
        url = documentation.discovery_page(item["lab"], item["question"], item["id"])
        if (base / "library" / url.split("#")[0]).is_file():
            item["page"] = url
    response["flow"] = flow.live(db, response)
    response["observed_at"]=time.time()
    return response
