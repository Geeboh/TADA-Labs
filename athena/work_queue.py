"""Director-owned research claims. Trials keep their existing replay format.

One SQLite writer allocates both kinds of work against the same slot budget.
The queue stores small, bounded receipts. Raw arm reports remain private files.
"""
import hashlib
import json
import time

from . import trial_review, execution

from . import next_phase as phase, resilience, workspace as w, discovery, discovery_frontier

SCHEMA = """
CREATE TABLE IF NOT EXISTS research_jobs(
    id TEXT PRIMARY KEY, revision TEXT NOT NULL, kind TEXT NOT NULL,
    topic TEXT NOT NULL, programme TEXT NOT NULL, title TEXT NOT NULL, metric TEXT NOT NULL,
    question TEXT NOT NULL, recipe TEXT NOT NULL, parent TEXT REFERENCES research_jobs(id),
    depth INTEGER NOT NULL, atlas INTEGER NOT NULL, owner TEXT, state TEXT NOT NULL DEFAULT 'queued',
    attempts INTEGER DEFAULT 0, stamp INTEGER UNIQUE, lab_pin TEXT, started REAL, finished REAL,
    step INTEGER DEFAULT 0, reason TEXT DEFAULT '', a REAL, b REAL, report TEXT,
    UNIQUE(revision,kind,topic,recipe));
CREATE INDEX IF NOT EXISTS research_queued ON research_jobs(revision,kind) WHERE state='queued';
CREATE INDEX IF NOT EXISTS research_order ON research_jobs(revision,state,kind,depth);
CREATE INDEX IF NOT EXISTS research_mining ON research_jobs(kind,state,finished DESC);
CREATE INDEX IF NOT EXISTS research_rate ON research_jobs(topic,state,finished DESC);
CREATE INDEX IF NOT EXISTS research_active ON research_jobs(state) WHERE state='running';
CREATE INDEX IF NOT EXISTS research_results ON research_jobs(revision,finished DESC);
CREATE TABLE IF NOT EXISTS research_supervision(
    revision TEXT PRIMARY KEY, sample TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS research_state(
    revision TEXT PRIMARY KEY, peak INTEGER NOT NULL DEFAULT 0, hold TEXT DEFAULT '');
""" + discovery_frontier.SCHEMA
ATTEMPTS = 3


def available(db):
    # Read-only tools and doctor can open an earlier ledger before migration.
    return bool(db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='research_jobs'").fetchone())


def occupied(db):
    return execution.studies(db)


def record_peak(db, total):
    db.execute("UPDATE research_state SET peak=? WHERE revision=? AND peak<?", (total,w.ROOT.name,total))


def _job_values(topic,params,parent=None,*,kind="phase",spec=None):
    depth = parent["depth"] + 1 if parent else 0
    recipe = json.dumps(params, sort_keys=True, separators=(",",":"), allow_nan=False)
    if len(recipe)>2048:
        raise ValueError("Oversize experiment recipe")
    if topic==discovery.TOPIC:
        programme,title,metric,question = "DISCOVERY","Autonomous hypothesis",params["objective"],discovery.question(params)
        owner=None
    elif kind=="phase":
        programme,title,metric,_ = phase.TOPICS[topic]
        owner = phase.owner_lab(topic)
        question = title
        if topic in phase.phase_polymorph.TOPICS:
            question += " · "+", ".join(phase.phase_polymorph.original_ids(topic))+" · STD-KTR-01: "+phase.TOPICS[topic][3]
        if params:
            from .investigations import describe
            question = describe(topic,params)
    else:
        programme,title,metric,question = spec
        owner = None
    revision = w.ROOT.name
    identity = hashlib.sha256(json.dumps([revision,kind,topic,recipe]).encode()).hexdigest()
    job_id = "R-"+identity[:24]
    return (job_id,revision,kind,topic,programme,title,metric,question,recipe,
            parent["id"] if parent else None,depth,int(topic in phase.phase_atlas.TOPICS or topic==discovery.TOPIC),owner)


_INSERT_JOB="""INSERT INTO research_jobs(id,revision,kind,topic,programme,title,metric,question,
        recipe,parent,depth,atlas,owner) VALUES """
_JOB_CONFLICT=" ON CONFLICT(revision,kind,topic,recipe) DO NOTHING"


def add(db, topic, params, parent=None, *, kind="phase", spec=None):
    row=_job_values(topic,params,parent,kind=kind,spec=spec)
    db.execute(_INSERT_JOB+"(?,?,?,?,?,?,?,?,?,?,?,?,?)"+_JOB_CONFLICT,row)
    return row[0]


def add_discoveries(db, recipes):
    """Identical job identities, including lineage, at most 832 bind values."""
    if not 1<=len(recipes)<=64:
        raise ValueError("Invalid discovery batch")
    rows=[_job_values(discovery.TOPIC,p,parent) for p,parent in recipes]
    db.execute(_INSERT_JOB+",".join(["(?,?,?,?,?,?,?,?,?,?,?,?,?)"]*len(rows))+_JOB_CONFLICT,
               [v for row in rows for v in row])
    return [row[0] for row in rows]

def add_grammar(db,recipes):
    return add_discoveries(db, [(p,None) for p in recipes])


@resilience.transaction
def seed(db):
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("INSERT OR IGNORE INTO research_state(revision) VALUES(?)",(w.ROOT.name,))
        # Finite first wave, not a permanent admission override. Existing
        # merit credit, lab pinning, FIFO and exploration quotas are unchanged.
        first = (list(phase.phase_database.TOPICS) + list(phase.phase_geometry.TOPICS)
                 + list(phase.phase_geometry.PRIORITY))
        for topic in dict.fromkeys(first+list(phase.TOPICS)):
            add(db,topic,{})


def unpack(row):
    job = dict(row)
    job["params"] = json.loads(job.pop("recipe"))
    job["lab_pin"] = json.loads(job["lab_pin"]) if job["lab_pin"] else None
    return job


def running(db):
    return [unpack(row) for row in db.execute("SELECT * FROM research_jobs WHERE state='running'")]


def eligible_count(db,pins, *, existence=False):
    # Same eligibility predicate as claim; count only current unpaused work.
    select = "1" if existence else "count(*)"
    limit = " LIMIT 1" if existence else ""
    row = db.execute("SELECT "+select+""" FROM research_jobs WHERE revision=? AND state='queued'
          AND kind='phase' AND (atlas=0 OR NOT (SELECT paused FROM labs WHERE lab='FRA-01'))
          AND (owner IS NULL OR (owner='LAB-004' AND ?) OR (owner='LAB-005' AND ?))"""+limit,
          (w.ROOT.name,bool(pins.get("LAB-004")),bool(pins.get("LAB-005")))).fetchone()
    return row[0] if row else 0


def eligible_phase(db,pins):
    return bool(eligible_count(db,pins,existence=True))


def ranked_claim_sql(eligible,native):
    # PG must not hash the full merit history for every small admission.
    # The unique source job lookup is exactly equivalent.
    score=discovery_frontier.MERIT_SCORE
    if native:
        return """SELECT j.*,p.merit_score FROM research_jobs j JOIN LATERAL
            (SELECT """+score+""" AS merit_score FROM discovery_merit_sources s
             JOIN discovery_merit m ON m.group_key=s.group_key
             WHERE s.job=j.parent AND m.signed_sum<>0 LIMIT 1) p ON true WHERE """+eligible+"""
             AND j.topic=? ORDER BY p.merit_score DESC,j.rowid LIMIT ?"""
    return "SELECT j.*,"+score+""" AS merit_score FROM research_jobs j
        JOIN discovery_merit_sources s ON s.job=j.parent
        JOIN discovery_merit m ON m.group_key=s.group_key WHERE """+eligible+"""
        AND j.topic=? AND m.signed_sum<>0 ORDER BY merit_score DESC,j.rowid LIMIT ?"""


@resilience.transaction
def claim(db, capacity, pins, *, kind="phase"):
    """Reserve a batch in one transaction, rechecking live mode, pause and slot limits."""
    with db:
        db.execute("BEGIN IMMEDIATE")
        cfg = db.execute("SELECT * FROM director").fetchone()
        if cfg["mode"] != "running" or capacity <= 0:
            return []
        trial_slots = sum(execution.trial_usage(db).values())
        used = trial_slots + occupied(db) + trial_review.occupied(db)
        count = min(capacity,cfg["slots"]-used,execution.remaining(db,cfg["slots"],science=kind=="phase"))
        if count < 1:
            return []
        paused = db.execute("SELECT paused FROM labs WHERE lab='FRA-01'").fetchone()[0]
        jobs = []
        eligible = """j.revision=? AND j.state='queued' AND j.kind=? AND (j.atlas=0 OR ?=0)
             AND (j.owner IS NULL OR (j.owner='LAB-004' AND ?) OR (j.owner='LAB-005' AND ?))"""
        args=(w.ROOT.name,kind,paused,bool(pins.get("LAB-004")),bool(pins.get("LAB-005")))
        # Accumulate fractional priority credit across small admissions.
        # At most half of admissions over time can jump the FIFO, even if
        # most replacement opportunities are individual slots.
        candidates=[]
        if kind=="phase":
            ranked=db.execute(ranked_claim_sql(eligible,getattr(db,"concurrent",False)),
                              (*args,discovery.TOPIC,count)).fetchall()
            if ranked:
                db.execute("INSERT OR IGNORE INTO discovery_dispatch_credit(revision) VALUES(?)",(w.ROOT.name,))
                credit=db.execute("SELECT credit FROM discovery_dispatch_credit WHERE revision=?",(w.ROOT.name,)).fetchone()[0]
                credit+=count*.5*min(1,ranked[0]["merit_score"]*4)
                share=min(len(ranked),count,int(credit))
                candidates=list(ranked[:share])
                db.execute("UPDATE discovery_dispatch_credit SET credit=? WHERE revision=?",
                           (min(0.999999,credit-share),w.ROOT.name))
        candidates+=db.execute("SELECT j.* FROM research_jobs j WHERE "+eligible+
            " AND j.id NOT IN (SELECT value FROM json_each(?)) ORDER BY j.rowid LIMIT ?",
            (*args,json.dumps([row["id"] for row in candidates]),count-len(candidates))).fetchall()
        if not candidates:
            return []
        # Wall time can move backwards. Keep durable report filenames unique.
        stamp = max(time.time_ns(),db.execute("SELECT coalesce(max(stamp),0)+1 FROM research_jobs").fetchone()[0])
        for row in candidates:
            job = unpack(row)
            job.update(started=time.time(),stamp=stamp,attempts=row["attempts"]+1,
                       state="running",cost=1,seconds=cfg["seconds"],lab_pin=pins.get(row["owner"]))
            if not getattr(db,"concurrent",False):
                db.execute("""UPDATE research_jobs SET state='running',attempts=?,stamp=?,started=?,
                              lab_pin=?,step=0,reason='',finished=NULL WHERE id=?""",
                           (job["attempts"],stamp,job["started"],json.dumps(job["lab_pin"]),job["id"]))
            jobs.append(job)
            stamp+=1
        if getattr(db,"concurrent",False):
            # Canonical claims are still reserved in the serializable
            # admission transaction. Preserve unique stamps and input order.
            for offset in range(0,len(jobs),64):
                batch=jobs[offset:offset+64]
                result=db.execute("""UPDATE research_jobs j SET state='running',attempts=v.attempts,
                    stamp=v.stamp,started=v.started,lab_pin=v.lab_pin,step=0,reason='',finished=NULL
                    FROM (VALUES """+",".join(["(?::text,?::bigint,?::bigint,?::double precision,?::text)"]*len(batch))+""")
                    v(id,attempts,stamp,started,lab_pin) WHERE j.id=v.id AND j.state='queued'""",
                    [v for job in batch for v in (job["id"],job["attempts"],job["stamp"],job["started"],json.dumps(job["lab_pin"]))])
                if result.rowcount!=len(batch):
                    raise ValueError("Native claim batch changed before reservation")
        record_peak(db,used+len(jobs))
        return jobs


def outcome(job, row):
    """Revalidate the exact comparison before generating or crediting descendants."""
    from . import investigations
    arms = row["arms"]
    if (row.get("parent")!=job["parent"] or row.get("depth")!=job["depth"]
            or row.get("lab_pin")!=job["lab_pin"] or row.get("claim")!=job["id"] or row.get("params")!=job["params"]
            or row.get("topic")!=job["topic"] or row.get("revision")!=job["revision"]
            or row.get("attempt")!=job["attempts"] or row.get("id")!=f'study-{job["stamp"]}'):
        raise ValueError("Research claim mismatch")
    decision = discovery.compare(job["params"],arms) if job["topic"]==discovery.TOPIC else (investigations.compare(job["topic"],job["params"],arms) if job["params"]
                else phase.compare(job["topic"],arms))
    if "gain" not in decision or decision!=row["decision"]:
        raise ValueError("Invalid comparison")
    metric = job["metric"]
    values = [a["cost"].get(metric,a["work"].get(metric)) for a in arms[:2]]
    children = []
    if job["atlas"] and job["topic"]!=discovery.TOPIC:
        children = investigations.children(job["topic"],job["params"],decision,arms)
    return values,decision["reason"],children


@resilience.transaction
def finish(db, job, values, reason, children, report=None, *, failed=False, retry=False, evidence=None):
    """One commit links each measured outcome to its novel children, losses included."""
    with db:
        db.execute("BEGIN IMMEDIATE")
        return apply_result(db,job,values,reason,children,report,failed=failed,retry=retry,evidence=evidence)


def commit_result(db, job, values, reason, report=None, *, failed=False, retry=False):
    """Commit a comparison without scientific derivations."""
    state = "queued" if retry and job["attempts"]<ATTEMPTS else "failed" if failed else "done"
    updated = db.execute("""UPDATE research_jobs SET state=?, finished=?,reason=?,a=?,b=?,
           step=CASE WHEN ?='done' THEN 4 ELSE step END,report=?
           WHERE id=? AND state='running' AND stamp=? AND revision=?""",
           (state,time.time(),reason[:300],*(values or [None,None]),state,report,job["id"],job["stamp"],job["revision"]))
    if updated.rowcount!=1:
        raise ValueError("Duplicate or stale research receipt")
    return state


def analyze_result(db,job,values,children,report,evidence,*,planned=None,accumulate=None):
    """Derive new comparisons and merit after the measured result is durable."""
    for params in children:
        add(db,job["topic"],params,job)
    if evidence and job["topic"]==discovery.TOPIC:
        discovery_frontier.learn(db,job,evidence,evidence["decision"],planned=planned,accumulate=accumulate)
    elif job["kind"]=="phase":
        discovery_frontier.learn_original(db,job,values,report)


def apply_result(db, job, values, reason, children, report=None, *, failed=False, retry=False, evidence=None):
    """Legacy/finite path: completion and derivations remain atomic."""
    state=commit_result(db,job,values,reason,report,failed=failed,retry=retry)
    if state=="done":
        analyze_result(db,job,values,children,report,evidence)
    return state

@resilience.transaction
def progress(db, changes, hold, *, sample=None):
    # Every transition already went to the event stream. Persist only the
    # last progress value for each attempt in this flush, preserving order
    # across retries and avoiding repeated writes against projector locks.
    latest={(identity,stamp):step for step,identity,stamp in changes}
    with db:
        if latest and getattr(db,"concurrent",False):
            # Match the projector's lock order even across chunk boundaries.
            # UPDATE ... FROM alone leaves the row order up to the query plan.
            items=sorted(latest.items())
            for start in range(0,len(items),64):
                chunk=items[start:start+64]
                values=",".join(["(?::text,?::bigint,?::bigint)"]*len(chunk))
                db.execute("WITH changes(id,stamp,step) AS (VALUES "+values+
                           """), locked AS (
                           SELECT j.id,j.stamp,v.step FROM research_jobs j
                           JOIN changes v ON j.id=v.id AND j.stamp=v.stamp
                           WHERE j.state='running' AND j.step IS DISTINCT FROM v.step
                           ORDER BY j.id COLLATE "C" FOR UPDATE OF j)
                           UPDATE research_jobs AS j SET step=v.step FROM locked v
                           WHERE j.id=v.id AND j.stamp=v.stamp AND j.state='running'""",
                           [v for (identity,stamp),step in chunk for v in (identity,stamp,step)])
        else:
            db.executemany("UPDATE research_jobs SET step=? WHERE id=? AND state='running' AND stamp=?",
                           [(step,identity,stamp) for (identity,stamp),step in latest.items()])
        db.execute("UPDATE research_state SET hold=? WHERE revision=? AND hold<>?",(hold,w.ROOT.name,hold))
        if sample is not None:
            db.execute("INSERT OR REPLACE INTO research_supervision VALUES(?,?)",
                       (w.ROOT.name,json.dumps(sample,allow_nan=False)))


def display(row):
    job=unpack(row)
    job.pop("lab_pin",None)
    a,b=job.pop("a"),job.pop("b")
    job.update(total=4,cost=int(job["state"]=="running"),values=[a,b] if a is not None else None)
    return job


def _discovery_details(db, items):
    """Batch only the preview's discovery lookups, even with a large ledger."""
    jobs=[job for job in items if job["topic"]==discovery.TOPIC]
    ids=list(dict.fromkeys(job["id"] for job in jobs))
    leads, measurements={}, {}
    # Respect SQLite's variable limit and avoid any unbounded IN clause on
    # a recovered ledger with unexpectedly many active claims.
    for i in range(0,len(ids),256):
        chunk=ids[i:i+256]
        placeholders=",".join("?" for _ in chunk)
        for identity,motive,sources in db.execute(
                "SELECT job,motive,sources FROM discovery_questions WHERE job IN ("+
                placeholders+") ORDER BY rowid",chunk):
            # Historical aliases can name one job. Select its first retained
            # question consistently across both engines, without duplicating it.
            if identity not in leads:
                leads[identity]=(motive,json.loads(sources))
        for identity,control,candidate in db.execute(
                "SELECT job,control,candidate FROM discovery_measurements WHERE job IN ("+
                placeholders+")",chunk):
            measurements[identity]=[json.loads(control),json.loads(candidate)]
    for job in jobs:
        if job["id"] in leads:
            job["motive"],job["sources"]=leads[job["id"]]
        if job["id"] in measurements:
            job["objectives"]=measurements[job["id"]]


def summary(db, *, details=True, director_active=True):
    revision = w.ROOT.name
    if not available(db):
        return {}
    state = db.execute("SELECT peak,hold FROM research_state WHERE revision=?",(revision,)).fetchone()
    if not state:
        return {}
    data=dict(state, revision=revision, queued=0,running=0,done=0,failed=0,followups=0,
              atlas_queued=0,atlas_running=0)
    # Partition the existing state aggregate, not the bounded upcoming list.
    # Keep the revision/state index's grouping order: no second scan or sort
    # of the growing research history. Owners come from the current registry.
    owners = sorted({phase.owner_lab(topic) for topic in phase.TOPICS} - {None}) if details else []
    from . import pg_counts
    lanes = {}
    for status,count,children,atlas,*parts in pg_counts.research_totals(db,revision,owners,details):
        data[status]=count
        data["followups"]+=children
        if status in ("queued","running"):
            data["atlas_"+status]=atlas
        if details:
            # Discovery shares the FRA admission gate but is institutional research.
            for lane,n in zip(("FRA-01",*owners,"ATHENA-RESEARCH"),(*parts,count-sum(parts))):
                if n:
                    lanes.setdefault(lane,dict(queued=0,running=0,done=0,failed=0))[status]=n
    if details:
        data["lanes"]=lanes
    data["slots"]=data["running"]
    data["discovery"]=discovery_frontier.status(db)
    if not details:
        return data
    def items(where):
        return [display(row) for row in db.execute("SELECT * FROM research_jobs WHERE revision=? AND "+where,(revision,))]
    # A stale sample must not masquerade as current admission state.
    sample = None
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='research_supervision'").fetchone():
        row = db.execute("SELECT sample FROM research_supervision WHERE revision=?",(revision,)).fetchone()
        if row:
            sample = json.loads(row[0])
    data["supervision"] = sample
    data["active"]=items("state='running' ORDER BY started")
    data["upcoming"]=items("state='queued' ORDER BY rowid LIMIT 64")
    mode, slots = db.execute("SELECT mode,slots FROM director").fetchone()
    used = data["running"] + trial_review.occupied(db) + db.execute("SELECT coalesce(sum(allocated),0) FROM trials WHERE state='running'").fetchone()[0]
    paused = db.execute("SELECT paused FROM labs WHERE lab='FRA-01'").fetchone()[0]
    fresh = director_active and sample and 0 <= time.time()-sample["time"] < 20
    if fresh:
        used=sample.get("worker_slots",used)
        waiting=set(sample.get("awaiting_commit_ids",[]))
        for item in data["active"]:
            if item["id"] not in waiting:
                continue
            lane=("FRA-01" if item["atlas"] and item["topic"]!=discovery.TOPIC else
                  item["owner"] if item["owner"] and item["topic"]!=discovery.TOPIC else "ATHENA-RESEARCH")
            if lane in lanes:
                lanes[lane]["running"]-=1
            data["running"]-=1
            data["slots"]-=1
            if item["atlas"]:
                data["atlas_running"]-=1
            data["awaiting_projection"]=data.get("awaiting_projection",0)+1
    for job in data["active"]:
        job["blocking_reason"] = ("Awaiting durable result projection" if fresh and job["id"] in sample.get("awaiting_commit_ids",[])
                                  else "Executing or awaiting worker completion")
    for job in data["upcoming"]:
        if mode != "running":
            reason = "Director "+mode
        elif paused and job["atlas"]:
            reason = "FRA-01 paused"
        elif fresh and job["owner"] and job["owner"] not in sample["pinned"]:
            reason = job["owner"]+" needs a verified worktree"
        elif job["kind"]=="storage" and fresh and sample.get("storage_timing_deferred"):
            reason = "Timing study awaiting measured memory and disk-backed scratch headroom"
        elif used >= slots:
            reason = "Configured slots occupied"
        elif job["kind"] != "phase" and any(j["kind"]=="phase" for j in data["active"]):
            reason = "Timing isolation: waiting for structural cohort and measured duty budget"
        elif fresh and sample.get("hold"):
            reason = sample["hold"]
        elif fresh and sample.get("awaiting_commit_slots",0):
            reason = "Completed workers awaiting durable result projection"
        elif not fresh:
            reason = "Admission sample unavailable or stale"
        else:
            reason = "Eligible: awaiting director admission"
        job["blocking_reason"] = reason
    data["recent"]=items("state IN ('done','failed') ORDER BY finished DESC LIMIT 32")
    data["topics"]=items("kind='phase' AND depth=0 AND topic<>'DISCOVERY' ORDER BY rowid")
    _discovery_details(db, data["active"]+data["upcoming"]+data["recent"])
    return data


@resilience.transaction
def refresh(db):
    """Recheck each root daily. Preserve raw evidence and deduplicate all descendants."""
    with db:
        db.execute("""UPDATE research_jobs SET state='queued',attempts=0,step=0,reason='Daily recheck',
                      started=NULL,finished=NULL,a=NULL,b=NULL,report=NULL
                      WHERE revision=? AND kind='phase' AND depth=0 AND topic<>'DISCOVERY' AND state IN ('done','failed')
                      AND finished <= ?
                      AND NOT EXISTS (SELECT 1 FROM projected_receipts p WHERE
                          p.key LIKE 'analysis-pending:%' AND p.key LIKE 'analysis-pending:study:%')""",(w.ROOT.name,time.time()-86400))
