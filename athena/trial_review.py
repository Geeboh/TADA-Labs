"""ATHENA-META's independent, digest-pinned trial review lane.

A machine receipt is not an owner's scientific/publication decision. Only the
director writes receipts; isolated workers read the ledger and reproduce evidence.
"""
from collections import Counter
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import resource
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from zlib import crc32

POLICY = "meta-trial-review-v1"
PROCESS_CAP = 256 << 20
SCHEMA = f"""
CREATE TABLE IF NOT EXISTS meta_trial_reviews(
    trial TEXT NOT NULL REFERENCES trials(id), digest TEXT NOT NULL, policy TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'queued', current INTEGER NOT NULL DEFAULT 1, attempts INTEGER NOT NULL DEFAULT 0,
    enqueued REAL, started REAL, finished REAL, reason TEXT NOT NULL DEFAULT '',
    PRIMARY KEY(trial,digest,policy));
CREATE INDEX IF NOT EXISTS meta_review_ready ON meta_trial_reviews(policy,current,state,enqueued,trial);
CREATE INDEX IF NOT EXISTS meta_review_rate ON meta_trial_reviews(policy,finished) WHERE state IN ('verified','escalated');
CREATE INDEX IF NOT EXISTS meta_review_running ON meta_trial_reviews(state) WHERE state='running';
CREATE TABLE IF NOT EXISTS meta_trial_review_events(
    sequence INTEGER PRIMARY KEY, trial TEXT NOT NULL, digest TEXT NOT NULL, policy TEXT NOT NULL,
    attempt INTEGER NOT NULL, state TEXT NOT NULL, current INTEGER NOT NULL, reason TEXT NOT NULL, time REAL NOT NULL);
CREATE TRIGGER IF NOT EXISTS meta_review_history AFTER UPDATE OF state,current ON meta_trial_reviews
WHEN NEW.state IN ('verified','escalated','superseded') AND (NEW.state<>OLD.state OR NEW.current<>OLD.current)
BEGIN
 INSERT INTO meta_trial_review_events(trial,digest,policy,attempt,state,current,reason,time)
 VALUES(NEW.trial,NEW.digest,NEW.policy,NEW.attempts,NEW.state,NEW.current,NEW.reason,
        CAST(strftime('%s','now') AS REAL));
END;
DROP TRIGGER IF EXISTS meta_review_insert;
DROP TRIGGER IF EXISTS meta_review_change;
CREATE TRIGGER meta_review_insert AFTER INSERT ON trials
WHEN NEW.state='done' AND NEW.review='pending' 
BEGIN
 INSERT OR IGNORE INTO meta_trial_reviews(trial,digest,policy,enqueued)
 VALUES(NEW.id,coalesce(NEW.digest,''),'{POLICY}',NEW.finished);
END;
CREATE TRIGGER meta_review_change AFTER UPDATE OF state,review,digest,result,lab,number,hypothesis,test,revision ON trials
BEGIN
 UPDATE meta_trial_reviews SET current=0 WHERE trial=NEW.id AND current=1
 AND (NEW.state<>'done' OR NEW.review<>'pending' OR digest IS NOT coalesce(NEW.digest,''));
 UPDATE meta_trial_reviews SET state='superseded',finished=NEW.finished,
 reason='Evidence or manual decision changed'
 WHERE trial=NEW.id AND state='queued'
 AND (NEW.state<>'done' OR NEW.review<>'pending' OR digest IS NOT coalesce(NEW.digest,''));
 UPDATE meta_trial_reviews SET state=CASE WHEN state='running' THEN state ELSE 'escalated' END,
 reason='Evidence or protocol changed without a new digest'
 WHERE trial=NEW.id AND digest=coalesce(NEW.digest,'') AND OLD.state='done' AND NEW.state='done'
 AND OLD.digest IS NEW.digest AND (OLD.result IS NOT NEW.result OR OLD.lab IS NOT NEW.lab
 OR OLD.number IS NOT NEW.number OR OLD.hypothesis IS NOT NEW.hypothesis OR OLD.test IS NOT NEW.test
 OR OLD.revision IS NOT NEW.revision) AND state IN ('running','verified');
 INSERT INTO meta_trial_reviews(trial,digest,policy,enqueued)
 SELECT NEW.id,coalesce(NEW.digest,''),'{POLICY}',NEW.finished
 WHERE NEW.state='done' AND NEW.review='pending'
 ON CONFLICT(trial,digest,policy) DO UPDATE SET current=1,
 state=CASE WHEN meta_trial_reviews.state='running' THEN 'running' ELSE 'queued' END,
 reason=CASE WHEN meta_trial_reviews.state='running' THEN 'Evidence reactivated during verification' ELSE 'Evidence reactivated' END,
 enqueued=excluded.enqueued,finished=NULL
 WHERE meta_trial_reviews.current=0;
END;
"""


def available(db):
    return bool(db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='meta_trial_reviews'").fetchone())


def seed(db):
    # No result decoding or alteration during migration; historical and new
    # records enter the same age-ordered durable queue.
    db.execute("UPDATE meta_trial_reviews SET current=0 WHERE policy<>? AND current=1",(POLICY,))
    db.execute("""INSERT OR IGNORE INTO meta_trial_reviews(trial,digest,policy,enqueued)
        SELECT id,coalesce(digest,''),?,finished FROM trials
        WHERE state='done' AND review='pending'""",(POLICY,))


def occupied(db):
    from . import execution
    return execution.reviews(db) if available(db) else 0


def recover(db):
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""UPDATE meta_trial_reviews SET state=CASE WHEN current=0 THEN 'superseded' WHEN attempts>=3 THEN 'escalated' ELSE 'queued' END,
            reason='Interrupted verification; independent review required after three attempts',
            finished=CASE WHEN attempts>=3 THEN ? ELSE NULL END WHERE state='running'""",(time.time(),))


def protected_share(slots):
    """Contention protection, not a partition or maximum."""
    return max(1, slots//4)


def capacity(base, slots, technical_active=0, *, ordinary_active=0, elastic=False):
    from . import memory_research as memory
    available_bytes = memory.memory_headroom()
    if available_bytes is None or shutil.disk_usage(base).free < 512 << 20:
        return 0
    # Reserve latent allocations even when their processes have not reached RSS.
    budget = available_bytes-memory.RESERVE-technical_active*(memory.PROCESS_CAP+memory.MEMORY_BUDGET)-ordinary_active*PROCESS_CAP
    return min(slots if elastic else protected_share(slots),max(0,budget//PROCESS_CAP))


def claim(db, ceiling, *, elastic=False):
    """One slot per independent process, recheck capacity and mode transactionally."""
    from . import work_queue, execution
    if ceiling<=occupied(db) or not db.execute(
            "SELECT 1 FROM meta_trial_reviews WHERE policy=? AND current=1 AND state='queued' LIMIT 1",(POLICY,)).fetchone():
        return []
    with db:
        db.execute("BEGIN IMMEDIATE")
        cfg = db.execute("SELECT * FROM director").fetchone()
        active = occupied(db)
        used = active + work_queue.occupied(db) + sum(execution.trial_usage(db).values())
        share = cfg["slots"] if elastic else protected_share(cfg["slots"])
        count = min(ceiling-active, share-active, cfg["slots"]-used,execution.remaining(db,cfg["slots"]))
        if cfg["mode"]!="running" or count<=0 or execution.studies(db,timed=True):
            return []
        # One snapshot, two ordered ranges. Undated legacy receipts come
        # first on both ledgers. Explicit ASC on the dated range matches
        # meta_review_ready without sorting the entire PostgreSQL backlog.
        # Bind by primary key, then check the dependent digest as a filter.
        ready = """SELECT q.trial,q.digest,q.attempts FROM meta_trial_reviews q
          CROSS JOIN trials t ON t.id=q.trial
          WHERE q.policy=? AND q.current=1 AND q.state='queued' AND t.state='done' AND t.review='pending'
          AND COALESCE(coalesce(t.digest,'')=q.digest,false)"""
        if getattr(db,"concurrent",False):
            ready=ready.replace("CROSS JOIN trials t ON t.id=q.trial",
                "JOIN LATERAL (SELECT state,review,digest FROM trials WHERE id=q.trial LIMIT 1) t ON true")
        rows = db.execute(ready+" AND q.enqueued IS NULL ORDER BY q.trial LIMIT ?",(POLICY,count)).fetchall()
        if len(rows)<count:
            rows+=db.execute(ready+" AND q.enqueued IS NOT NULL ORDER BY q.enqueued ASC,q.trial LIMIT ?",
                             (POLICY,count-len(rows))).fetchall()
        jobs = []
        for row in rows:
            db.execute("""UPDATE meta_trial_reviews SET state='running',attempts=attempts+1,started=?,reason=''
                WHERE trial=? AND digest=? AND policy=?""",(time.time(),row["trial"],row["digest"],POLICY))
            jobs.append(dict(review_task=True, id=row["trial"], digest=row["digest"], policy=POLICY,
                             attempt=row["attempts"]+1,cost=1,seconds=cfg["seconds"]))
        work_queue.record_peak(db,used+len(jobs))
        return jobs


def oracle(lab,n,step,edits):
    """Independent implementation of the documented byte frame specification.

    No calls to the producer's fixture, encoder, decoder or measurement code.
    Sequential byte packing, independently derived literals and inverse checks.
    """
    source = lab.removeprefix("INV-")
    mode = {"LAB-001":1,"FRA-01":2,"LAB-003":3}[source]
    base = bytes(r+c for r in range(n) for c in range(n)) if mode==3 else b""
    samples = []
    for r in range(n):
        for c in range(n):
            if mode==1:
                samples.append(r + (step if c%2 else 0))
            elif mode==2:
                previous = samples[-1] if c else 0
                samples.append((2*previous + previous//128 + step)%256 if c else r)
            else:
                samples.append(base[len(samples)]+step)
    for i in range(n*n-edits,n*n):
        samples[i]=(samples[i]+128)%256
    data=base+bytes(samples)
    packet=bytearray((mode,n))
    packet.extend(base if mode==3 else samples[::n])
    widths=[]
    for row in range(0,n,4):
        codes=[]
        for r in range(row,min(row+4,n)):
            for c in range(0 if mode==3 else 1,n):
                i=r*n+c
                previous=samples[i-1]
                guess=base[i] if mode==3 else (2*previous+previous//128)%256 if mode==2 else previous
                delta=(samples[i]-guess)%256
                code=2*delta if delta<128 else 511-2*delta
                # The independently specified inverse must restore the sample.
                signed=code//2 if code%2==0 else -(code//2)-1
                if (guess+signed)%256!=samples[i]:
                    raise ValueError("Independent inverse failed")
                codes.append(code)
        width=max(codes).bit_length()
        widths.append(width)
        packet.append(width)
        accumulator=bits=0
        for code in codes:
            accumulator |= code << bits
            bits += width
            while bits>=8:
                packet.append(accumulator&255)
                accumulator >>= 8
                bits -= 8
        if bits:
            packet.append(accumulator)
    packet.extend(crc32(packet).to_bytes(4,"little"))
    return dict(width=n,step=step,outliers=edits,raw=6+len(data),bytes=len(packet),
                bits_per_strip=widths,input_sha256=sha256(data).hexdigest(),packet_sha256=sha256(packet).hexdigest())


def independent(record):
    """Verify every measured arm and the conclusion against a separate oracle."""
    from . import research, science
    lab, case, result = record["lab"],record["case"],record["result"]
    n,step=research.dimensions(case)
    derived=lab.startswith("INV-")
    if case<science.COUNT:
        edits=[0,1]
    elif derived:
        boundaries=list(range(n,min(64,n*n)+1,n))
        edits=sorted({0}|{k+j for k in boundaries for j in (-1,0,1) if k+j<=min(64,n*n)})
    else:
        edits=list(range(min(64,n*n)+1))
    rows=[oracle(lab,n,step,k) for k in edits]
    if rows!=result["measurements"]:
        raise ValueError("Independent packet hashes, costs or measurements differ")
    if case<science.COUNT:
        saves=[r["raw"]-r["bytes"] for r in rows]
        outcome="Positive" if min(saves)>0 else "Mixed" if max(saves)>0 else "Negative" if min(saves)<0 else "Inconclusive"
        digest=sha256(b"".join(bytes.fromhex(r["input_sha256"]) for r in rows)).hexdigest()
    else:
        sizes={r["outliers"]:r["bytes"] for r in rows}
        drops=[k for k in (boundaries if derived else edits[1:]) if sizes[k]<sizes[k-1]]
        if result["decreases"]!=drops:
            raise ValueError("Independent counterexamples differ")
        misses=[k for k in boundaries if k not in drops or sizes[k]!=sizes[0]] if derived else drops
        if derived and result["misses"]!=misses:
            raise ValueError("Independent row restoration differs")
        outcome="Negative" if misses else "Positive"
        digest=research.digest([r["input_sha256"] for r in rows])
    if result["outcome"]!=outcome or result["input_sha256"]!=digest:
        raise ValueError("Independent verdict or input digest differs")


def verify(db, identity, digest):
    from . import director, ledger, research, science, highlights
    if not digest:
        return "escalated","Completed evidence digest missing"
    row=next(ledger.records(db,identity),None)
    if not row or row["digest"]!=digest or row["review"]!="pending":
        return "superseded","Evidence or manual decision changed"
    lab,case=row["lab"],row["case"]
    common=lab.removeprefix("INV-") in science.LABS and 0<=case<science.COUNT+63*128
    if not common:
        # Supported specialised replays are useful evidence, but not an
        # independent oracle for their scientific interpretation.
        director.replay(db,identity,allow_published=False)
        return "escalated","Specialised protocol replayed; independent scientific assessment required"
    # Release the WAL snapshot before CPU-bound independent reconstruction.
    db.rollback()
    if row["engine"]!=research.engine() or (row["hypothesis"],row["test"])!=research.protocol(lab,case):
        return "escalated","Pinned engine or documented protocol differs"
    independent(row)
    # Exact full record replay validates explanations, links, and decoder too.
    research.verify(lab,case,row["result"])
    finding=highlights._finding(row["result"])
    if finding and finding[1]>=20:
        return "escalated",f"Independently verified substantial finding ({finding[1]}% effect); scientific assessment required"
    if row["result"]["outcome"] in ("Mixed","Inconclusive"):
        return "escalated","Independently verified mixed or inconclusive evidence; interpretation required"
    return "verified","Independent fixture, frame hashes, inverse, costs, verdict and pinned full replay agree; synthetic scope only"


def perform(base, job):
    args=[sys.executable,"-I","-B",str(Path(__file__).resolve()),str(base),job["id"],job["digest"]]
    p=subprocess.run(args,capture_output=True,timeout=job["seconds"],check=False,env={"LC_ALL":"C.UTF-8"})
    if p.returncode:
        raise RuntimeError("Independent review worker failed")
    receipt=json.loads(p.stdout)
    if (not isinstance(receipt,list) or len(receipt)!=5 or receipt[:3]!=[job["id"],job["digest"],POLICY]
            or receipt[3] not in ("verified","escalated","superseded") or not isinstance(receipt[4],str) or len(receipt[4])>400):
        raise ValueError("Invalid review receipt")
    return receipt[3],receipt[4]


def complete(db, job, future):
    try:
        state,reason=future.result()
    except Exception as exc:
        state="escalated" if job["attempt"]>=3 else "queued"
        reason="Independent verification worker "+type(exc).__name__+"; "+("manual review required" if state=="escalated" else "retry queued")
    with db:
        db.execute("BEGIN IMMEDIATE")
        apply_result(db,job,state,reason)


def apply_result(db,job,state,reason):
    if state not in ("verified","escalated","superseded","queued") or not isinstance(reason,str) or len(reason)>400:
        raise ValueError("Invalid META receipt")
    matching=db.execute("SELECT 1 FROM trials WHERE id=? AND coalesce(digest,'')=? AND review='pending' AND state='done'",
                        (job["id"],job["digest"])).fetchone()
    held=db.execute("""SELECT reason,current FROM meta_trial_reviews WHERE trial=? AND digest=? AND policy=?
        AND state='running' AND attempts=?""",(job["id"],job["digest"],job["policy"],job["attempt"])).fetchone()
    if not held or not held["current"] or not matching:
        state,reason="superseded","Evidence or manual decision changed"
    elif held["reason"] in ("Evidence or protocol changed without a new digest","Evidence reactivated during verification"):
        state,reason="escalated",held["reason"]
    elif state=="superseded":
        state,reason="escalated","Evidence changed during verification; independent assessment required"
    db.execute("""UPDATE meta_trial_reviews SET state=?,reason=?,finished=?
        WHERE trial=? AND digest=? AND policy=? AND state='running' AND attempts=?""",
        (state,reason,time.time() if state!="queued" else None,job["id"],job["digest"],job["policy"],job["attempt"]))

def themes(db,lab=None):
    """Group current escalations without interpreting or changing individual decisions."""
    args=[POLICY]
    restriction=""
    if lab:
        restriction=" AND t.lab=?"
        args.append(lab)
    rows=db.execute("""SELECT t.lab,q.reason,count(*),min(q.enqueued)
        FROM meta_trial_reviews q JOIN trials t ON q.trial=t.id AND q.digest=coalesce(t.digest,'')
        WHERE q.policy=? AND q.current=1 AND q.state='escalated'
        AND t.state='done' AND t.review='pending'"""+restriction+" GROUP BY t.lab,q.reason",args)
    groups={}
    for lab,reason,count,oldest in rows:
        match=re.fullmatch(r"Independently verified substantial finding \((\d+)% effect\); scientific assessment required",reason)
        if match:
            kind="Substantial measured effect"
            effect=int(match[1])
        elif reason=="Independently verified mixed or inconclusive evidence; interpretation required":
            kind="Mixed or inconclusive evidence"
            effect=0
        elif reason=="Specialised protocol replayed; independent scientific assessment required":
            kind="Specialised protocol"
            effect=0
        else:
            kind="Evidence or verification issue"
            effect=0
        group=groups.setdefault((lab,kind),dict(lab=lab,theme=kind,count=0,max_reported_effect_percent=0,oldest=oldest))
        group["count"]+=count
        group["max_reported_effect_percent"]=max(group["max_reported_effect_percent"],effect)
        if oldest is not None and (group["oldest"] is None or oldest<group["oldest"]):
            group["oldest"]=oldest
    # Triage is advisory only: operational/evidence issues remain distinct from
    # scientifically promising observations and all individual authority remains.
    return sorted(groups.values(),key=lambda g:(-g["max_reported_effect_percent"],g["oldest"] is None,g["oldest"] or 0,g["lab"],g["theme"]))


def status(db, *, director_active=True):
    if not available(db):
        return dict(queued=0,running=0,verified=0,escalated=0,examples=[])
    rows=db.execute("SELECT state,count(*) FROM meta_trial_reviews WHERE policy=? AND current=1 GROUP BY state",(POLICY,))
    counts=Counter(dict(rows))
    examples=[dict(r) for r in db.execute("""SELECT q.trial AS id,q.reason,q.finished
        FROM meta_trial_reviews q
        WHERE q.policy=? AND q.current=1 AND q.state='escalated'
        ORDER BY q.enqueued,q.trial LIMIT 12""",(POLICY,))]
    active=[dict(r) for r in db.execute("""SELECT 'META-REVIEW:'||trial AS id,trial,started,attempts,
        'ATHENA-META' AS lab,1 AS cost,'running' AS state,'Independent trial verification' AS title
        FROM meta_trial_reviews WHERE state='running' ORDER BY started""")]
    oldest=db.execute("SELECT min(enqueued) FROM meta_trial_reviews WHERE policy=? AND current=1 AND state='queued'",(POLICY,)).fetchone()[0]
    recent=db.execute("""SELECT count(*) FROM meta_trial_reviews WHERE policy=? AND state IN ('verified','escalated')
        AND finished>=?""",(POLICY,time.time()-300)).fetchone()[0]
    cfg=db.execute("SELECT mode,slots FROM director").fetchone()
    ceiling=cfg["slots"]
    protected=protected_share(ceiling)
    used=len(active)+db.execute("SELECT count(*) FROM research_jobs WHERE state='running'").fetchone()[0]+db.execute(
        "SELECT coalesce(sum(allocated),0) FROM trials WHERE state='running'").fetchone()[0]
    from . import workspace
    sample=db.execute("SELECT sample FROM research_supervision WHERE revision=?",(workspace.ROOT.name,)).fetchone()
    sample=json.loads(sample[0]) if sample else {}
    fresh=director_active and 0<=time.time()-sample.get("time",0)<20
    waiting=set(sample.get("awaiting_commit_ids",[])) if fresh else set()
    for item in active:
        if item["id"] in waiting:
            item["blocking_reason"]="Awaiting durable result projection"
    live=sum(item["id"] not in waiting for item in active)
    if fresh:
        used=sample.get("worker_slots",used)
    if not counts["queued"]:
        hold="No queued META trials"
    elif cfg["mode"]!="running":
        hold="Director "+cfg["mode"]
    elif db.execute("SELECT 1 FROM research_jobs WHERE state='running' AND kind IN ('storage','memory') LIMIT 1").fetchone():
        hold="Timing comparison in progress"
    elif used>=ceiling:
        hold="Shared execution pool occupied"
    elif fresh and (sample.get("durable_admission_headroom")==0 or sample.get("durable_claim_slots",0)>=sample.get("backlog_capacity",float("inf"))):
        hold="Durable receipt or scientific derivation backlog at safety bound"
    else:
        hold="Awaiting unified admission, timing drain, heavy-trial reservation or measured headroom"
    return dict(queued=counts["queued"],running=live,awaiting_projection=len(active)-live,verified=counts["verified"],
                escalated=counts["escalated"],examples=examples,active=active,policy=POLICY,
                oldest_age_seconds=max(0,time.time()-oldest) if oldest is not None else None,
                completed_last_5_minutes=recent,ceiling=ceiling,protected_share=protected,
                borrowed_slots=max(0,live-protected),blocking_reason=hold)


if __name__!="__main__":
    from . import resilience
    claim=resilience.transaction(claim)
    complete=resilience.transaction(complete)
    recover=resilience.transaction(recover)


if __name__=="__main__":
    resource.setrlimit(resource.RLIMIT_AS,(PROCESS_CAP,PROCESS_CAP))
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
    # Use the canonical package module (not a duplicate policy implementation).
    from athena import trial_review
    from athena import ledger
    path,identity,digest=sys.argv[1:]
    with closing(ledger.connect(Path(path),read_only=True)) as db:
        db.execute("BEGIN")
        try:
            state,reason=trial_review.verify(db,identity,digest)
        except (ValueError,KeyError,TypeError,IndexError,OverflowError,RuntimeError) as exc:
            state,reason="escalated","Evidence could not be independently verified: "+type(exc).__name__
        print(json.dumps([identity,digest,POLICY,state,reason]))
