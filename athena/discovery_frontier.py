"""Durable ATHENA-RESEARCH frontier and META reservoir policy.

The grammar expands via new representations, workload structures and bounded
counterexamples. A persistent cursor supplies exploration even when every
prior question has a measured answer. Evidence-directed leads get a share.
"""
import json
import time

from . import discovery as d, research, resilience, workspace as w

SCHEMA = """
CREATE TABLE IF NOT EXISTS discovery_cursor(
    profile TEXT PRIMARY KEY, position TEXT NOT NULL DEFAULT '0',
    target INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS discovery_questions(
    signature TEXT PRIMARY KEY, profile TEXT NOT NULL, recipe TEXT NOT NULL,
    job TEXT NOT NULL REFERENCES research_jobs(id), motive TEXT NOT NULL,
    sources TEXT NOT NULL, created REAL NOT NULL);
CREATE INDEX IF NOT EXISTS discovery_job ON discovery_questions(job);
CREATE INDEX IF NOT EXISTS discovery_profile ON discovery_questions(profile);
CREATE TABLE IF NOT EXISTS discovery_measurements(
    job TEXT PRIMARY KEY REFERENCES research_jobs(id),
    report TEXT NOT NULL, control TEXT NOT NULL, candidate TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS discovery_links(
    signature TEXT NOT NULL, identity TEXT NOT NULL, motive TEXT NOT NULL, sources TEXT NOT NULL,
    PRIMARY KEY(signature,identity));
CREATE TABLE IF NOT EXISTS discovery_scan(
    name TEXT PRIMARY KEY, cursor INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS discovery_leads(
    signature TEXT PRIMARY KEY, recipe TEXT NOT NULL, motive TEXT NOT NULL,
    sources TEXT NOT NULL, parent TEXT REFERENCES research_jobs(id));
"""
# No lifetime cap: this is a per-refill work budget, and systematic exploration
# stops only after all grammar combinations under the wire/domain limits.
PROFILE=d.PROFILE


def signature(p):
    # One experiment measures all objectives. Reversing arms, cancelling
    # primitives and relabeling the objective do not create new evidence.
    a,b=sorted((d.semantic(p["a"]),d.semantic(p["b"])))
    return d.digest([PROFILE,p["family"],p["size"],p["stress"],a,b])


def source(job):
    return dict(id=job["id"],topic=job["topic"],revision=job["revision"],
                report=job.get("report"),values=[job.get("a"),job.get("b")])


def _add(db,p,motive,sources,parent=None):
    from . import work_queue as q
    if p is None:
        return False
    if d.semantic(p["a"])==d.semantic(p["b"]):
        return False
    key=signature(p)
    if db.execute("SELECT 1 FROM discovery_questions WHERE signature=?",(key,)).fetchone():
        return False
    job=q.add(db,d.TOPIC,p,parent)
    db.execute("INSERT INTO discovery_questions VALUES(?,?,?,?,?,?,?)",
               (key,PROFILE,json.dumps(p,sort_keys=True),job,motive,json.dumps(sources),time.time()))
    return True


def _lead(db,p,motive,sources,parent):
    if p is None:
        return
    key=signature(p)
    if sources:
        db.execute("INSERT OR IGNORE INTO discovery_links VALUES(?,?,?,?)",
                   (key,d.digest([motive,sources]),motive,json.dumps(sources)))
    if not db.execute("SELECT 1 FROM discovery_questions WHERE signature=?",(key,)).fetchone():
        db.execute("INSERT OR IGNORE INTO discovery_leads VALUES(?,?,?,?,?)",
                   (key,json.dumps(p,sort_keys=True),motive,json.dumps(sources),parent))


def learn(db,job,row,decision):
    """Called inside the same transaction as verified result acceptance."""
    if job["topic"]!=d.TOPIC:
        return
    p=job["params"]
    db.execute("INSERT INTO discovery_measurements VALUES(?,?,?,?)",
               (job["id"],row["id"],json.dumps(row["arms"][0]["values"]),json.dumps(row["arms"][1]["values"])))
    receipt=dict(source(job),report=row["id"] if row else job.get("report"),values=decision["values"])
    for motive,candidate in d.proposals(p,decision,row["arms"]):
        _lead(db,candidate,motive,[receipt],job["id"])


def learn_original(db,job,values,report):
    """Map actual measured atlas/legacy results to transferable synthetic tests."""
    topic=job["topic"]
    if topic==d.TOPIC or not report or not values or any(v is None for v in values):
        return
    # Only named and relevant approaches are mapped. An observed cost direction
    # guides a question, never proves a transfer across scientific contracts.
    hints={
        "BIT-02":("periodic","delta"),"BIT-03":("sparse","planes"),"BIT-13":("terrain","delta"),
        "RAD-02":("terrain","zigzag"),"RAD-09":("imagery","reverse"),
        "URO-01":("multichannel","delta"),"URO-03":("imagery","delta"),
        "URO-82":("sparse","xor"),"URO-101":("terrain","delta"),"URO-124":("multichannel","planes"),
        "compressed-count":("sparse","xor"),"adaptive-blocks":("imagery","planes"),
        "fused-pass":("terrain","delta"),"parity-recovery":("periodic","xor"),
    }
    if topic not in hints:
        return
    family,op=hints[topic]
    motive="Reconsider adverse atlas result" if values[1]>=values[0] else "Transfer measured atlas result"
    receipt=dict(source(job),report=report,values=values)
    for metric in d.OBJECTIVES:
        p=d.recipe(family,512,2 if values[1]>=values[0] else 6,metric,[128,[op]],[64,[op,"planes" if op!="planes" else "delta"]])
        _lead(db,p,motive,[receipt],job["id"])


def _scan(db,name,sql,args):
    """Rolling keyset sweep; bounded per refill and revisits old rows."""
    db.execute("INSERT OR IGNORE INTO discovery_scan(name) VALUES(?)",(name,))
    cursor=db.execute("SELECT cursor FROM discovery_scan WHERE name=?",(name,)).fetchone()[0]
    rows=db.execute(sql,(cursor,*args)).fetchall()
    db.execute("UPDATE discovery_scan SET cursor=? WHERE name=?",(rows[-1]["seq"] if rows else 0,name))
    return rows


def _cross_labs(db):
    """Mine bounded verified legacy results for an independently testable lead.

    Scope is explicit: equivalent outcome polarity alone is not correlation.
    Require the same question in two different receiving labs, with contrary
    outcomes. Select a synthetic family and challenge the shared assumption.
    """
    labs=("LAB-001","FRA-01","LAB-003")
    rows=_scan(db,"trials","""SELECT rowid seq,* FROM trials WHERE rowid>? AND
                 state='done' AND review!='rejected' AND lab IN (?,?,?) ORDER BY rowid LIMIT 64""",labs)
    families={"LAB-001":"terrain","FRA-01":"periodic","LAB-003":"multichannel"}
    def checked(row):
        r=json.loads(row["result"])
        if research.digest(r)!=row["digest"] or r["lab"]!=row["lab"] or r["case"]!=row["number"]:
            return None
        if r.get("outcome") not in ("Positive","Negative"):
            return None
        return r
    for row in rows:
        try:
            r=checked(row)
            if not r:
                continue
            for peer in db.execute("""SELECT * FROM trials WHERE number=? AND lab IN (?,?,?)
                     AND lab<>? AND state='done' AND review!='rejected'""",(row["number"],*labs,row["lab"])):
                other=checked(peer)
                if not other or other["question"]!=r["question"] or other["outcome"]==r["outcome"]:
                    continue
                sources=[dict(id=x["id"],lab=x["lab"],revision=x["revision"],digest=x["digest"],
                              outcome=y["outcome"]) for x,y in ((row,r),(peer,other))]
                for lab in (row["lab"],peer["lab"]):
                    width,step=research.dimensions(row["number"])
                    p=d.recipe(families[lab],512,min(7,abs(step)//16),"Bs",[64 if width<16 else 128,[]],[128,["delta","planes"]])
                    _lead(db,p,"Cross-lab disagreement on matched question",sources,None)
        except (KeyError,TypeError,ValueError):
            continue


def systematic(position):
    """Mixed-radix enumeration across independent representation hypotheses.

    Shorter operation sequences are exhausted before longer ones. Rotation
    through all families and objectives prevents one family monopolising work.
    The byte count in the frame, not a generation limit, bounds program length.
    """
    # Sum integer powers without materializing combinations.
    family=d.FAMILIES[position%len(d.FAMILIES)]
    position//=len(d.FAMILIES)
    objective=d.OBJECTIVES[position%len(d.OBJECTIVES)]
    position//=len(d.OBJECTIVES)
    size=d.SIZES[position%len(d.SIZES)]
    position//=len(d.SIZES)
    stress=position%8
    position//=8
    j=position%len(d.BLOCKS)
    position//=len(d.BLOCKS)
    # Inapplicable sizes are skipped, not silently reduced to repeat tests.
    block=d.BLOCKS[j]
    length=1
    n=len(d.OPS)
    while position>=n**length:
        position-=n**length
        length+=1
        if length>=min(max(d.BLOCKS)-d.HEADER.size,256):
            return None,True
    if block>size or length>=min(block-d.HEADER.size,256):
        return None,False
    ops=[]
    for _ in range(length):
        ops.append(d.OPS[position%n])
        position//=n
    control=[min(size,block*2),[]] if objective!="Bs" else [block,[]]
    return d.recipe(family,size,stress,objective,control,[block,ops]),False


def meta(db,slots,queued):
    """A throughput-sensitive queue budget, recomputed as evidence arrives."""
    # Four waves initially. Grow the buffer for rapid completions since the
    # previous minute; bound only resident pending work, not lifetime novelty.
    recent=db.execute("""SELECT count(*) FROM research_jobs WHERE topic=? AND state='done'
                  AND finished>=?""",(d.TOPIC,time.time()-60)).fetchone()[0]
    return min(8*slots,max(4*slots,recent+slots))


@resilience.transaction
def refill(db,slots,pins):
    from . import work_queue as q
    with db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT mode FROM director").fetchone()[0]!="running":
            return
        if db.execute("SELECT paused FROM labs WHERE lab='FRA-01'").fetchone()[0]:
            return
        # Count runnable work, not held laboratory pins.
        queued=db.execute("""SELECT count(*) FROM research_jobs WHERE revision=? AND state='queued'
                         AND kind='phase' AND (owner IS NULL OR (owner='LAB-004' AND ?) OR (owner='LAB-005' AND ?))""",
                         (w.ROOT.name,bool(pins.get("LAB-004")),bool(pins.get("LAB-005")))).fetchone()[0]
        if queued>=2*slots:
            return
        target=meta(db,slots,queued)
        db.execute("INSERT OR IGNORE INTO discovery_cursor(profile) VALUES(?)",(PROFILE,))
        position=int(db.execute("SELECT position FROM discovery_cursor WHERE profile=?",(PROFILE,)).fetchone()[0])
        # Preserve unexplored hypotheses across runtime replacement. Verified
        # old results remain linked; do not blindly replay them each build.
        old=db.execute("""SELECT d.signature,d.recipe,j.parent FROM discovery_questions d
                       JOIN research_jobs j ON j.id=d.job WHERE d.profile=? AND j.revision<>?
                       AND (j.state='queued' OR (j.state='failed' AND j.report IS NULL))
                       ORDER BY d.created LIMIT ?""",(PROFILE,w.ROOT.name,target-queued)).fetchall()
        for item in old:
            parent=dict(db.execute("SELECT * FROM research_jobs WHERE id=?",(item["parent"],)).fetchone()) if item["parent"] else None
            new=q.add(db,d.TOPIC,json.loads(item["recipe"]),parent)
            db.execute("UPDATE discovery_questions SET job=? WHERE signature=?",(new,item["signature"]))
            queued+=1
        # Reconsider historical measured atlas results, including adverse
        # results from previous revisions. The ledger commits these only after
        # verification. Source identity is retained; each new contract is tested.
        for old_result in _scan(db,"original","""SELECT rowid seq,* FROM research_jobs WHERE rowid>?
                      AND topic<>? AND kind='phase' AND state='done' AND report IS NOT NULL
                      ORDER BY rowid LIMIT 128""",(d.TOPIC,)):
            old_result=q.unpack(old_result)
            learn_original(db,old_result,[old_result["a"],old_result["b"]],old_result["report"])
        _cross_labs(db)
        # Reserve at least half of each replenishment for independent grammar
        # exploration, even if a successful lineage has a large backlog.
        leads=db.execute("SELECT * FROM discovery_leads ORDER BY rowid LIMIT ?",(max(0,(target-queued)//2),)).fetchall()
        for lead in leads:
            parent=dict(db.execute("SELECT * FROM research_jobs WHERE id=?",(lead["parent"],)).fetchone()) if lead["parent"] else None
            queued+=_add(db,json.loads(lead["recipe"]),lead["motive"],json.loads(lead["sources"]),parent)
            db.execute("DELETE FROM discovery_leads WHERE signature=?",(lead["signature"],))
        added=0
        exhausted=False
        # Bound each writer transaction; next loop resumes the durable cursor.
        for _ in range(16*slots):
            if queued>=target:
                break
            p,exhausted=systematic(position)
            if exhausted:
                break
            position+=1
            if _add(db,p,"Independent grammar exploration",[]):
                queued+=1
                added+=1
        db.execute("UPDATE discovery_cursor SET position=?,target=?,status=? WHERE profile=?",
                   (str(position),target,"Grammar exhausted; reviewing evidence leads" if exhausted else
                    "Replenishing" if queued<target else "Reservoir ready",PROFILE))


def status(db):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='discovery_cursor'").fetchone():
        return {}
    row=db.execute("SELECT position,target,status FROM discovery_cursor WHERE profile=?",(PROFILE,)).fetchone()
    if not row:
        return {}
    return dict(row,generated=db.execute("SELECT count(*) FROM discovery_questions WHERE profile=?",(PROFILE,)).fetchone()[0],
                leads=db.execute("SELECT count(*) FROM discovery_leads").fetchone()[0])
