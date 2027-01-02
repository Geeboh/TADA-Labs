"""Durable ATHENA-RESEARCH frontier and META reservoir policy.

The grammar expands via new representations, workload structures and bounded
counterexamples. A persistent cursor supplies exploration even when every
prior question has a measured answer. Evidence-directed leads get a share.
"""
import json
import math
import time

from . import discovery as d, instrument, research, resilience, workspace as w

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
CREATE TABLE IF NOT EXISTS discovery_merit(
    group_key TEXT PRIMARY KEY, label TEXT NOT NULL, n INTEGER NOT NULL,
    signed_sum REAL NOT NULL, wins INTEGER NOT NULL, losses INTEGER NOT NULL, tradeoffs INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS discovery_merit_sources(
    job TEXT PRIMARY KEY REFERENCES research_jobs(id), condition TEXT UNIQUE NOT NULL,
    group_key TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS discovery_merit_group ON discovery_merit_sources(group_key);
CREATE TABLE IF NOT EXISTS discovery_merit_cursor(id INTEGER PRIMARY KEY CHECK(id=1), pos INTEGER NOT NULL);
INSERT OR IGNORE INTO discovery_merit_cursor VALUES(1,0);
CREATE TABLE IF NOT EXISTS discovery_dispatch_credit(
    revision TEXT PRIMARY KEY, credit REAL NOT NULL DEFAULT 0);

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


def _grammar_batch(db,recipes):
    """Bounded exact deduplication and insertion, in durable cursor order."""
    from . import work_queue as q
    candidates={}
    for p in recipes:
        if p is not None and d.semantic(p["a"])!=d.semantic(p["b"]):
            candidates.setdefault(signature(p),p)
    return _insert_grammar(db,candidates)


def _insert_grammar(db,candidates):
    from . import work_queue as q
    if not candidates:
        return 0
    known={row[0] for row in db.execute("""SELECT signature FROM discovery_questions
        WHERE signature IN (SELECT value FROM json_each(?))""",(json.dumps(list(candidates)),))}
    fresh=[(key,p) for key,p in candidates.items() if key not in known]
    if not fresh:
        return 0
    ids=q.add_grammar(db,[p for _,p in fresh])
    rows=[(key,PROFILE,json.dumps(p,sort_keys=True),job,"Independent grammar exploration","[]",time.time())
          for (key,p),job in zip(fresh,ids)]
    db.execute("INSERT INTO discovery_questions VALUES "+",".join(["(?,?,?,?,?,?,?)"]*len(rows)),
               [v for row in rows for v in row])
    return len(rows)


def prepare_grammar(db, limit):
    """Speculate on the durable cursor without reserving or consuming it.

    Only contiguous prefix candidates may be used, and only after matching
    the cursor in the writer transaction. A lost/racing preparation is free
    to discard. Never persist a cursor beyond examined candidates.
    """
    row=db.execute("SELECT position FROM discovery_cursor WHERE profile=?",(PROFILE,)).fetchone()
    position=int(row[0]) if row else 0
    items=[]
    for i in range(max(0,min(1024,limit))):
        p,exhausted=systematic(position+i)
        if exhausted:
            break
        key=signature(p) if p is not None and d.semantic(p["a"])!=d.semantic(p["b"]) else None
        items.append((key,p))
    return position,items


def _prepared_batch(db, items):
    candidates={}
    for key,p in items:
        if key is not None:
            candidates.setdefault(key,p)
    return _insert_grammar(db,candidates)


def _parents(db, rows):
    ids=list(dict.fromkeys(r["parent"] for r in rows if r["parent"]))
    if not ids:
        return {}
    return {r["id"]:dict(r) for r in db.execute(
        "SELECT id,depth FROM research_jobs WHERE id IN ("+",".join("?" for _ in ids)+")",
        ids)}


@instrument.measured("Discovery lead batch")
def _consume_leads(db, leads):
    """Consume a chosen ordered page in the same serializable transaction.

    The lead selection remains authoritative inside this transaction. Batch
    recheck canonical signatures; delete exactly the selected signatures even
    for known or semantically identical proposals (same as scalar _add).
    """
    from . import work_queue as q
    added=0
    for offset in range(0,len(leads),64):
        page=leads[offset:offset+64]
        parents=_parents(db,page)
        candidates={}
        for lead in page:
            p=json.loads(lead["recipe"])
            if p is not None and d.semantic(p["a"])!=d.semantic(p["b"]):
                candidates.setdefault(signature(p),(p,lead))
        if candidates:
            known={r[0] for r in db.execute("SELECT signature FROM discovery_questions WHERE signature IN ("+",".join("?" for _ in candidates)+")",
                                           list(candidates))}
            fresh=[(key,p,lead) for key,(p,lead) in candidates.items() if key not in known]
            if fresh:
                ids=q.add_discoveries(db,[(p,parents[lead["parent"]] if lead["parent"] else None) for _,p,lead in fresh])
                rows=[(key,PROFILE,json.dumps(p,sort_keys=True),job,lead["motive"],
                       json.dumps(json.loads(lead["sources"])),time.time()) for (key,p,lead),job in zip(fresh,ids)]
                db.execute("INSERT INTO discovery_questions VALUES "+",".join(["(?,?,?,?,?,?,?)"]*len(rows)),
                           [v for row in rows for v in row])
                added+=len(rows)
        db.execute("DELETE FROM discovery_leads WHERE signature IN ("+",".join("?" for _ in page)+")",
                   [r["signature"] for r in page])
    return added


def _lead(db,p,motive,sources,parent):
    _leads(db,[(p,motive,sources,parent)])


def _leads(db,proposals):
    # Preserve first-seen order and keep SQL parameter counts bounded even
    # when multiple results are derived in the same transaction.
    batch=[]
    for proposal in proposals:
        batch.append(proposal)
        if len(batch)>=128:
            _lead_batch(db,batch)
            batch=[]
    if batch:
        _lead_batch(db,batch)


def _lead_batch(db,proposals):
    """Keep all provenance but only the first unasked lead per signature.

    A single discovery result can spawn multiple proposals. Issue bounded
    set-based queries within its existing writer transaction on both ledgers.
    """
    links=[]
    leads={}
    for p,motive,sources,parent in proposals:
        if p is None:
            continue
        key=signature(p)
        payload=json.dumps(sources)
        if sources:
            links.append((key,d.digest([motive,sources]),motive,payload))
        leads.setdefault(key,(key,json.dumps(p,sort_keys=True),motive,payload,parent))
    if not leads:
        return
    if links:
        db.execute("INSERT OR IGNORE INTO discovery_links VALUES "+
                   ",".join(["(?,?,?,?)"]*len(links)),[v for row in links for v in row])
    known=db.execute("SELECT signature FROM discovery_questions WHERE signature IN ("+
                     ",".join("?" for _ in leads)+")",tuple(leads))
    for key, in known:
        leads.pop(key)
    if leads:
        db.execute("INSERT OR IGNORE INTO discovery_leads VALUES "+
                   ",".join(["(?,?,?,?,?)"]*len(leads)),[v for row in leads.values() for v in row])


def merit_pair(p):
    # Matched block sizes permit replication over differing block scales;
    # unequal block sizes retain the exact two burdens as part of the group.
    return tuple(d.digest(d.semantic(p[k])[1:] if p["a"][0]==p["b"][0]
                          else d.semantic(p[k])) for k in ("a","b"))


def merit_group(p, *, pair=None, objective=None):
    """Orientation-independent family/objective/representation pair."""
    a,b=merit_pair(p) if pair is None else pair
    return d.digest([PROFILE,p["family"],p["objective"] if objective is None else objective,
                     *sorted((a,b))]), 1 if a<b else -1


def _merit_values(job,control,candidate):
    p=job["params"]
    if (set(control)!=set(d.OBJECTIVES) or set(candidate)!=set(d.OBJECTIVES)
            or any(type(v) is not int or not 0<=v<1<<24 for v in (*control.values(),*candidate.values()))):
        return
    condition=signature(p)
    group,direction=merit_group(p)
    metric=p["objective"]
    a,b=control[metric],candidate[metric]
    signed=direction*(a-b)/max(1,a,b)
    winner,loser=(candidate,control) if b<a else (control,candidate)
    tradeoffs=int(any(winner[k]>loser[k] for k in d.OBJECTIVES if k!=metric)) if a!=b else 0
    label=p["family"]+" · "+metric+" · "+" + ".join(p["a"][1] or ["identity"])+" vs "+" + ".join(p["b"][1] or ["identity"])
    return condition,group,label,signed,int(signed>0),int(signed<0),tradeoffs


def _scale_proposals(job,control,candidate,signed):
    # Independently vary input extent and stress, retaining exact recipe and
    # evidence identity. Never create a paid or previously denied deep dive.
    p=job["params"]
    metric=p["objective"]
    a,b=control[metric],candidate[metric]
    if a!=b and abs(signed)>=.05:
        size=p["size"]
        for extent in (size*2,size//2):
            if extent in d.SIZES and max(p["a"][0],p["b"][0])<=extent:
                child=d.recipe(p["family"],extent,p["stress"],metric,p["a"],p["b"])
                yield child,"Scale independently measured effect",[dict(source(job),values=[a,b])],job["id"]


def record_merit(db,job,control,candidate,*,proposals=None):
    """Only called for replay-checked stored synthetic measurements."""
    values=_merit_values(job,control,candidate)
    if values is None:
        return
    condition,group,label,signed,wins,losses,tradeoffs=values
    if not db.execute("INSERT OR IGNORE INTO discovery_merit_sources VALUES(?,?,?)",(job["id"],condition,group)).rowcount:
        return
    db.execute("""INSERT INTO discovery_merit VALUES(?,?,1,?,?,?,?)
        ON CONFLICT(group_key) DO UPDATE SET n=discovery_merit.n+1,signed_sum=discovery_merit.signed_sum+excluded.signed_sum,
        wins=discovery_merit.wins+excluded.wins,losses=discovery_merit.losses+excluded.losses,tradeoffs=discovery_merit.tradeoffs+excluded.tradeoffs""",
        (group,label,signed,wins,losses,tradeoffs))
    for proposal in _scale_proposals(job,control,candidate,signed):
        if proposals is None:
            _lead(db,*proposal)
        else:
            proposals.append(proposal)


@instrument.measured("Batch discovery merit")
def _record_merit_many(db,observations):
    """Batch native source membership and aggregate writes, retaining receipt order.

    Scientific writers retain SERIALIZABLE isolation. Lock existing aggregates
    in deterministic order; a concurrent insert/update is retried as a whole.
    Do not reassociate floating sums or change first-seen labels/provenance.
    """
    result={}
    prepared=[(job,control,candidate,_merit_values(job,control,candidate))
              for job,control,candidate in observations]
    prepared=[item for item in prepared if item[-1] is not None]
    if not prepared:
        return result
    sources=[(job["id"],values[0],values[1]) for job,_,_,values in prepared]
    if len({row[0] for row in sources})!=len(sources):
        raise ValueError("Repeated merit source in native batch")
    inserted={row[0] for row in db.execute("INSERT INTO discovery_merit_sources(job,condition,group_key) VALUES "+
        ",".join(["(?,?,?)"]*len(sources))+" ON CONFLICT DO NOTHING RETURNING job",
        [v for row in sources for v in row])}
    accepted=[item for item in prepared if item[0]["id"] in inserted]
    if not accepted:
        return result
    groups=sorted({item[-1][1] for item in accepted})
    totals={row[0]:list(row[1:]) for row in db.execute(
        "SELECT group_key,label,n,signed_sum,wins,losses,tradeoffs FROM discovery_merit WHERE group_key IN ("+
        ",".join("?" for _ in groups)+") ORDER BY group_key FOR UPDATE",groups)}
    for job,control,candidate,(_,group,label,signed,wins,losses,tradeoffs) in accepted:
        total=totals.setdefault(group,[label,0,0.0,0,0,0])
        # Same IEEE-754 operation order as the scalar accumulator.
        total[1]+=1
        total[2]+=signed
        total[3]+=wins
        total[4]+=losses
        total[5]+=tradeoffs
        result[job["id"]]=list(_scale_proposals(job,control,candidate,signed))
    db.execute("INSERT INTO discovery_merit(group_key,label,n,signed_sum,wins,losses,tradeoffs) VALUES "+
        ",".join(["(?,?,?,?,?,?,?)"]*len(groups))+""" ON CONFLICT(group_key) DO UPDATE SET
        n=excluded.n,signed_sum=excluded.signed_sum,wins=excluded.wins,losses=excluded.losses,tradeoffs=excluded.tradeoffs""",
        [v for group in groups for v in (group,*totals[group])])
    return result


# This score is a bounded screening heuristic, not scientific confidence.
# Replication raises a score; contradictory directions and tradeoffs lower it.
MERIT_SCORE="abs(m.signed_sum)/(m.n+2.0)*(1.0-0.5*m.tradeoffs/m.n)"


def backfill_merit(db):
    """Recover retained discovery evidence without an unbounded history scan."""
    pos=db.execute("SELECT pos FROM discovery_merit_cursor WHERE id=1").fetchone()[0]
    # Job identity uniquely determines the report. Treat its equality as a
    # verification filter, including in history_step. As a second join key
    # PostgreSQL assumes independent selectivity and hash-scans both histories
    # before LIMIT. A missing or mismatched report still fails verification.
    sql="""SELECT m.rowid seq,m.control,m.candidate,j.* FROM discovery_measurements m
           JOIN research_jobs j ON j.id=m.job WHERE j.state='done' AND COALESCE(j.report=m.report,false)"""
    if getattr(db,"concurrent",False):
        sql="""SELECT m.rowid seq,m.control,m.candidate,j.* FROM discovery_measurements m
            JOIN LATERAL (SELECT * FROM research_jobs WHERE id=m.job AND state='done'
                AND report=m.report LIMIT 1) j ON true WHERE true"""
    rows=db.execute(sql+" AND m.rowid>? ORDER BY m.rowid LIMIT 128",(pos,)).fetchall()
    # The first pass also picks up the latest observations immediately.
    recent=db.execute(sql+" ORDER BY m.rowid DESC LIMIT 128").fetchall() if pos==0 else []
    from . import work_queue as q
    observations=[(q.unpack(row),json.loads(row["control"]),json.loads(row["candidate"]))
                  for row in recent+rows]
    if getattr(db,"concurrent",False):
        # Recent-first and keyset passes can overlap at startup. Keep the
        # first occurrence; the canonical source uniqueness already made
        # subsequent occurrences no-ops in the scalar path.
        seen=set()
        distinct=[]
        for observation in observations:
            key=observation[0]["id"]
            if key not in seen:
                seen.add(key)
                distinct.append(observation)
        for offset in range(0,len(distinct),16):
            part=distinct[offset:offset+16]
            proposals=_record_merit_many(db,part)
            _leads(db,[proposal for job,_,_ in part for proposal in proposals.get(job["id"],())])
    else:
        for observation in observations:
            record_merit(db,*observation)
    if rows:
        db.execute("UPDATE discovery_merit_cursor SET pos=? WHERE id=1",(rows[-1]["seq"],))


def _secondary(job,control,candidate):
    """The signature deduplicates objectives, so learn from measured secondary costs too."""
    p=d.validate(job["params"])
    if (set(control)!=set(d.OBJECTIVES) or set(candidate)!=set(d.OBJECTIVES)
            or any(type(v) is not int or not 0<v<1<<24 for v in (*control.values(),*candidate.values()))):
        return
    def effect(k):
        return abs(control[k]-candidate[k])/max(control[k],candidate[k])
    metrics=[k for k in d.OBJECTIVES if k!=p["objective"] and effect(k)>=.2]
    if not metrics:
        return
    # Budget two leads from the strongest unexamined cost; the ordinary
    # exploration share still runs and the signature prevents re-running aliases.
    metric=max(metrics,key=lambda k:(effect(k),k))
    receipt=dict(source(job),values=[control[metric],candidate[metric]],objective=metric)
    for stress in (p["stress"]-1,p["stress"]+1):
        if 0<=stress<=7:
            yield (d.recipe(p["family"],p["size"],stress,metric,p["a"],p["b"]),
                   "Challenge substantial secondary objective", [receipt],job["id"])


@instrument.measured("Discovery frontier history")
@resilience.transaction
def history_step(db):
    """Durable bounded learning independently of queue demand, including history."""
    from . import work_queue as q
    with db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT mode FROM director").fetchone()[0]!="running":
            return
        if db.execute("SELECT paused FROM labs WHERE lab='FRA-01'").fetchone()[0]:
            return
        backfill_merit(db)
        mine_context(db)
        name="secondary-objectives-v1"
        db.execute("INSERT OR IGNORE INTO discovery_scan(name) VALUES(?)",(name,))
        cursor=db.execute("SELECT cursor FROM discovery_scan WHERE name=?",(name,)).fetchone()[0]
        sql="""SELECT m.rowid seq,m.control,m.candidate,j.* FROM discovery_measurements m
            JOIN research_jobs j ON j.id=m.job WHERE j.state='done' AND COALESCE(j.report=m.report,false)"""
        if getattr(db,"concurrent",False):
            sql="""SELECT m.rowid seq,m.control,m.candidate,j.* FROM discovery_measurements m
                JOIN LATERAL (SELECT * FROM research_jobs WHERE id=m.job AND state='done'
                    AND report=m.report LIMIT 1) j ON true WHERE true"""
        rows=db.execute(sql+" AND m.rowid>? ORDER BY m.rowid LIMIT 32",(cursor,)).fetchall()
        _leads(db,(proposal for row in rows for proposal in
                   _secondary(q.unpack(row),json.loads(row["control"]),json.loads(row["candidate"]))))
        if rows:
            db.execute("UPDATE discovery_scan SET cursor=? WHERE name=?",(rows[-1]["seq"],name))


def prepare_learning(job,row,decision):
    """Pure proposal work, performed by independent result workers."""
    shared=dict(job,report=row["id"])
    proposals=list(_secondary(shared,row["arms"][0]["values"],row["arms"][1]["values"]))
    receipt=dict(source(job),report=row["id"],values=decision["values"])
    proposals.extend((candidate,motive,[receipt],job["id"])
                     for motive,candidate in d.proposals(job["params"],decision,row["arms"]))
    return proposals


def learn(db,job,row,decision,*,planned=None,accumulate=None):
    """Called inside the same transaction as verified result acceptance."""
    if job["topic"]!=d.TOPIC:
        return
    db.execute("INSERT INTO discovery_measurements VALUES(?,?,?,?)",
               (job["id"],row["id"],json.dumps(row["arms"][0]["values"]),json.dumps(row["arms"][1]["values"])))
    proposals=[]
    record_merit(db,dict(job,report=row["id"]),row["arms"][0]["values"],row["arms"][1]["values"],proposals=proposals)
    proposals.extend(prepare_learning(job,row,decision) if planned is None else planned)
    if accumulate is None:
        _leads(db,proposals)
    else:
        accumulate.extend(proposals)


def learn_many(db,observations):
    """A verified, homogeneous transaction: batch the independent inserts.

    Merit updates are still in original receipt order; contributions remain
    idempotent and lead provenance is first-seen for each signature.
    """
    rows=[(job["id"],row["id"],json.dumps(row["arms"][0]["values"]),
           json.dumps(row["arms"][1]["values"])) for job,row,_ in observations]
    db.execute("INSERT INTO discovery_measurements VALUES "+
               ",".join(["(?,?,?,?)"]*len(rows)),[v for row in rows for v in row])
    proposals=[]
    native=getattr(db,"concurrent",False)
    merit=_record_merit_many(db,[(dict(job,report=row["id"]),row["arms"][0]["values"],
                                  row["arms"][1]["values"]) for job,row,_ in observations]) if native else {}
    for job,row,planned in observations:
        if native:
            proposals.extend(merit.get(job["id"],()))
        else:
            record_merit(db,dict(job,report=row["id"]),row["arms"][0]["values"],
                         row["arms"][1]["values"],proposals=proposals)
        proposals.extend(prepare_learning(job,row,row["decision"]) if planned is None else planned)
    _leads(db,proposals)


def learn_original(db,job,values,report):
    """Map actual measured atlas/legacy results to transferable synthetic tests."""
    _leads(db, _original_proposals(job,values,report))


def _original_proposals(job,values,report):
    topic=job["topic"]
    if topic==d.TOPIC or not report or not values or any(v is None for v in values):
        return
    # Only named and relevant approaches are mapped. An observed cost direction
    # guides a question, never proves a transfer across scientific contracts.
    hints={
        "RAD-14":("terrain","zigzag"),"BIT-06":("imagery","planes"),
        "URO-41":("periodic","delta"),"URO-61":("terrain","delta"),
        "URO-95":("multichannel","delta"),"URO-134":("terrain","planes"),
        "URO-13":("periodic","xor"),"URO-20":("multichannel","xor"),
        "BIT-11":("sparse","xor"),"URO-116":("terrain","delta"),
        "BIT-02":("periodic","delta"),"BIT-03":("sparse","planes"),"BIT-13":("terrain","delta"),
        "RAD-02":("terrain","zigzag"),"RAD-09":("imagery","reverse"),
        "URO-01":("multichannel","delta"),"URO-03":("imagery","delta"),
        "URO-82":("sparse","xor"),"URO-101":("terrain","delta"),"URO-124":("multichannel","planes"),
        "compressed-count":("sparse","xor"),"adaptive-blocks":("imagery","planes"),
        "fused-pass":("terrain","delta"),"parity-recovery":("periodic","xor"),
        # Fresh grammar questions, not proof of format/payload equivalence.
        "POLYMORPH-formats":("multichannel","planes"),
        "POLYMORPH-no-overlap":("noise","planes"),
        "POLYMORPH-selective":("multichannel","delta"),
        "POLYMORPH-progressive":("periodic","planes"),
        "POLYMORPH-degradation":("sparse","xor"),
        "POLYMORPH-describe":("terrain","delta"),
        "POLYMORPH-discovery":("periodic","delta"),
        "POLYMORPH-integrity":("sparse","xor"),
        "POLYMORPH-portability":("multichannel","planes"),
    }
    if topic not in hints:
        return
    family,op=hints[topic]
    if topic.startswith("POLYMORPH-"):
        motive=("Reconsider adverse POLYMORPH result" if values[1]>=values[0]
                else "Challenge POLYMORPH representation lead")
    else:
        motive="Reconsider adverse atlas result" if values[1]>=values[0] else "Transfer measured atlas result"
    receipt=dict(source(job),report=report,values=values)
    for metric in d.OBJECTIVES:
        yield (d.recipe(family,512,2 if values[1]>=values[0] else 6,metric,
                        [128,[op]],[64,[op,"planes" if op!="planes" else "delta"]]),
               motive,[receipt],job["id"])


def _scan(db,name,sql,args):
    """Rolling keyset sweep; bounded per refill and revisits old rows."""
    db.execute("INSERT OR IGNORE INTO discovery_scan(name) VALUES(?)",(name,))
    cursor=db.execute("SELECT cursor FROM discovery_scan WHERE name=?",(name,)).fetchone()[0]
    rows=db.execute(sql,(cursor,*args)).fetchall()
    db.execute("UPDATE discovery_scan SET cursor=? WHERE name=?",(rows[-1]["seq"] if rows else 0,name))
    return rows


@instrument.measured("Cross-lab historical mining")
def _cross_labs(db):
    """Mine bounded verified legacy results for an independently testable lead.

    Scope is explicit: equivalent outcome polarity alone is not correlation.
    Require the same question in two different receiving labs, with contrary
    outcomes. Select a synthetic family and challenge the shared assumption.
    """
    labs=("LAB-001","FRA-01","LAB-003")
    # Retrieve only the fields used by validation and provenance. Retain
    # the backend's planner: a forced rowid scan regresses sparse histories.
    instrument.stage("Cross-lab history selection")
    rows=_scan(db,"trials","""SELECT rowid seq,id,lab,number,revision,result,digest FROM trials
                 WHERE rowid>? AND state='done' AND review!='rejected'
                 AND lab IN (?,?,?) ORDER BY rowid LIMIT 64""",labs)
    instrument.stage("Cross-lab evidence and peers")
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


# Named cross-evidence hypotheses. These are fresh grammar experiments,
# not proof that either source algorithm transfers. Preserve both receipts.
GEOMETRY_RELATIONS = (
    (("URO-41","AMG-dimensions","AMG-folding"),"periodic","delta","Bs"),
    (("URO-61","AMG-seams","AMG-invariance"),"imagery","delta","Bs"),
    (("URO-95","URO-134","AMG-access"),"multichannel","planes","touched"),
    (("RAD-14","BIT-06"),"terrain","zigzag","Bs"),
    (("URO-13","URO-20","BIT-11","AMG-resilience"),"sparse","xor","unrecovered"),
    (("URO-116","AMG-folding"),"multichannel","delta","Bs"),
    (("AMG-certainty","AMG-access"),"periodic","planes","touched"),
)

def cross_geometry(db):
    # At most one latest verified root receipt per named topic in this
    # installed revision; no scan of the historical ledger in the writer.
    topics=dict.fromkeys(t for group,*_ in GEOMETRY_RELATIONS for t in group)
    sources={}
    for t in topics:
        row=db.execute("""SELECT * FROM research_jobs WHERE revision=? AND topic=?
                        AND kind='phase' AND depth=0 AND state='done' AND report IS NOT NULL
                        ORDER BY finished DESC LIMIT 1""",(w.ROOT.name,t)).fetchone()
        if row and row["a"] is not None and row["b"] is not None:
            sources[t]=dict(row)
    for group,family,op,metric in GEOMETRY_RELATIONS:
        if not all(t in sources for t in group):
            continue
        rows=[sources[t] for t in group]
        adverse=any(r["b"]>=r["a"] for r in rows)
        p=d.recipe(family,1024,2 if adverse else 6,metric,[128,[op]],
                   [64,[op,"planes" if op!="planes" else "delta"]])
        # Do not imply a storage, fault or query benefit from the source
        # results. Test a new compound representation under its own oracle.
        _lead(db,p,"AMG cross-evidence: "+"/".join(group)+(" (adverse included)" if adverse else ""),
              [source(r) for r in rows],rows[0]["id"])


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


@instrument.measured("Discovery lead ranking")
def ranked_leads(db, budget):
    """Exact priority over active leads, not over historical source members.

    Group membership is maintained transactionally on qualified native
    catalogs. At most 16 groups need candidate probes on the fast path. A
    sparse or tied frontier falls back to an exact join of *pending leads*
    with aggregate merit, never repeated probes of historical members.
    """
    if budget<=0:
        return []
    # Explicit portable columns: the native derived column isn't evidence.
    fields="l.signature,l.recipe,l.motive,l.sources,l.parent"
    if not getattr(db,"merit_projection",False):
        # The native legacy path is intentionally lead-driven. Avoid forcing
        # historical member → lead nested probes on installations not yet
        # upgraded; portable SQLite keeps its equivalent exact join.
        source=("JOIN LATERAL (SELECT group_key FROM discovery_merit_sources "
                "WHERE job=l.parent LIMIT 1) s ON true" if getattr(db,"performance_indexes",False)
                else "JOIN discovery_merit_sources s ON s.job=l.parent")
        return db.execute("SELECT "+fields+","+MERIT_SCORE+" score FROM discovery_leads l "+
            source+" JOIN discovery_merit m ON m.group_key=s.group_key ORDER BY score DESC,l.rowid LIMIT ?",
            (budget,)).fetchall()
    # Try a bounded merit-ordered page first. Dense active frontiers can
    # prove the top 17 with a small index walk, without enumerating groups.
    from . import pg_counts
    groups=db.execute("WITH candidates AS MATERIALIZED (SELECT m.group_key,"+MERIT_SCORE+""" score
        FROM discovery_merit m ORDER BY score DESC,m.group_key LIMIT 64)
        SELECT c.group_key,c.score FROM candidates c
        JOIN LATERAL (SELECT 1 FROM discovery_leads l WHERE l.athena_group=c.group_key
                      AND l.athena_group IS NOT NULL LIMIT 1) active ON true
        ORDER BY c.score DESC,c.group_key LIMIT 17""").fetchall()
    if len(groups)<17 and pg_counts.available(db):
        groups=db.execute("WITH active AS MATERIALIZED ("+pg_counts.active_groups_sql(db)+
            """) SELECT m.group_key,m.score FROM active a
            JOIN LATERAL (SELECT group_key,"""+MERIT_SCORE+""" score FROM discovery_merit m
                WHERE m.group_key=a.group_key LIMIT 1) m ON true
            ORDER BY m.score DESC,m.group_key LIMIT 17""").fetchall()
    elif len(groups)<17:
        # Sparse frontier: enumerate a small active group registry using the
        # partial membership index. Jump to the next group, not each lead.
        # At the bounded cutoff choose the exact score-first path instead.
        active=db.execute("""WITH RECURSIVE active(group_key,depth) AS (
            (SELECT athena_group,1 FROM discovery_leads WHERE athena_group IS NOT NULL
             ORDER BY athena_group LIMIT 1)
            UNION ALL
            SELECT next_group.group_key,a.depth+1 FROM active a
            JOIN LATERAL (SELECT athena_group group_key FROM discovery_leads
                WHERE athena_group IS NOT NULL AND athena_group>a.group_key
                ORDER BY athena_group LIMIT 1) next_group ON true
            WHERE a.depth<65)
            SELECT group_key FROM active""").fetchall()
        if not active:
            return []
        if len(active)<65:
            # The active registry is complete inside the caller's snapshot.
            groups=db.execute("SELECT m.group_key,"+MERIT_SCORE+""" score FROM discovery_merit m
                WHERE m.group_key IN ("""+",".join("?" for _ in active)+""")
                ORDER BY score DESC,m.group_key LIMIT 17""",[row[0] for row in active]).fetchall()
        else:
            groups=db.execute("SELECT m.group_key,"+MERIT_SCORE+""" score FROM discovery_merit m
                JOIN LATERAL (SELECT 1 FROM discovery_leads l WHERE l.athena_group=m.group_key
                              AND l.athena_group IS NOT NULL LIMIT 1) active ON true
                ORDER BY score DESC,m.group_key LIMIT 17""").fetchall()
    if not groups:
        return []
    page=groups[:16]
    # Per-group top K uses the partial (group,rowid) index. Do not fetch
    # recipes for the rest of the group only to discard them during sorting.
    rows=db.execute("SELECT "+fields+",g.score FROM (VALUES "+
        ",".join(["(?::text,?::double precision)"]*len(page))+""") g(group_key,score)
        JOIN LATERAL (SELECT * FROM discovery_leads WHERE athena_group=g.group_key
                      AND athena_group IS NOT NULL ORDER BY rowid LIMIT ?) l ON true
        ORDER BY g.score DESC,l.rowid LIMIT ?""",
        [v for row in page for v in (row["group_key"],row["score"])]+[budget,budget]).fetchall()
    if len(groups)<=16 or (len(rows)==budget and groups[-1]["score"]<rows[-1]["score"]):
        return rows
    return db.execute("""WITH ranked AS MATERIALIZED (SELECT l.signature,l.rowid,"""+MERIT_SCORE+"""
        score FROM discovery_leads l JOIN discovery_merit m ON m.group_key=l.athena_group
        WHERE l.athena_group IS NOT NULL ORDER BY score DESC,l.rowid LIMIT ?)
        SELECT """+fields+""",r.score FROM ranked r
        JOIN LATERAL (SELECT * FROM discovery_leads WHERE signature=r.signature LIMIT 1) l ON true
        ORDER BY r.score DESC,r.rowid""",(budget,)).fetchall()


def meta(db,slots,queued):
    """A throughput-sensitive queue budget, recomputed as evidence arrives."""
    # Four waves initially. Grow the buffer for rapid completions since the
    # previous minute; bound only resident pending work, not lifetime novelty.
    recent=db.execute("""SELECT count(*) FROM research_jobs WHERE topic=? AND state='done'
                  AND finished>=?""",(d.TOPIC,time.time()-60)).fetchone()[0]
    return min(8*slots,max(4*slots,recent+slots))


@instrument.measured("Historical context mining")
def mine_context(db):
    # History has its own bounded maintenance turn; do not make replenishing
    # an empty ready queue wait for cross-lab or historical scans.
    from . import work_queue as q
    # Reconsider historical measured atlas results, including adverse
    # results from previous revisions. The ledger commits these only after
    # verification. Source identity is retained; each new contract is tested.
    instrument.stage("Historical original selection")
    rows=_scan(db,"original","""SELECT rowid seq,* FROM research_jobs WHERE rowid>?
                  AND topic<>? AND kind='phase' AND state='done' AND report IS NOT NULL
                  ORDER BY rowid LIMIT 128""",(d.TOPIC,))
    def proposals():
        for row in rows:
            old_result=q.unpack(row)
            yield from _original_proposals(old_result,[old_result["a"],old_result["b"]],old_result["report"])
    # Same enclosing transaction, cursor and first-seen order; retain every
    # source link but amortise lead inserts across the whole bounded turn.
    instrument.stage("Historical original derivation")
    _leads(db,proposals())
    _cross_labs(db)
    instrument.stage("Cross-geometry evidence")
    cross_geometry(db)


@resilience.transaction
def refill(db,slots,pins,*,history=True,watermark=None,chunk=None,target_hint=None,recover=True,recovery_state=None,prepared=None):
    from . import work_queue as q
    if recovery_state is not None:
        recovery_state["pending"]=recover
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
        if queued>=(2*slots if watermark is None else watermark):
            return 0
        target=meta(db,slots,queued) if target_hint is None else min(8*slots,max(4*slots,target_hint))
        if chunk is not None:
            target=min(target,queued+chunk)
        before=queued
        if queued>=target:
            return 0
        db.execute("INSERT OR IGNORE INTO discovery_cursor(profile) VALUES(?)",(PROFILE,))
        position=int(db.execute("SELECT position FROM discovery_cursor WHERE profile=?",(PROFILE,)).fetchone()[0])
        # Preserve unexplored hypotheses across runtime replacement. Verified
        # old results remain linked; do not blindly replay them each build.
        if not recover:
            old=[]
        elif getattr(db,"performance_indexes",False):
            old=db.execute("""WITH eligible AS MATERIALIZED (SELECT id,parent FROM research_jobs
                WHERE revision<>? AND (state='queued' OR (state='failed' AND report IS NULL)))
                SELECT d.signature,d.recipe,j.parent FROM eligible j JOIN LATERAL
                (SELECT signature,recipe,created,rowid FROM discovery_questions
                 WHERE job=j.id AND profile=? OFFSET 0) d ON true
                ORDER BY d.created,d.rowid LIMIT ?""",(w.ROOT.name,PROFILE,target-queued)).fetchall()
        else:
            old=db.execute("""SELECT d.signature,d.recipe,j.parent FROM discovery_questions d
                           JOIN research_jobs j ON j.id=d.job WHERE d.profile=? AND j.revision<>?
                           AND (j.state='queued' OR (j.state='failed' AND j.report IS NULL))
                           ORDER BY d.created,d.rowid LIMIT ?""",(PROFILE,w.ROOT.name,target-queued)).fetchall()
        if recovery_state is not None and recover:
            recovery_state["pending"]=len(old)>=target-queued
        if getattr(db,"concurrent",False):
            for offset in range(0,len(old),64):
                page=old[offset:offset+64]
                parents=_parents(db,page)
                jobs=q.add_discoveries(db,[(json.loads(item["recipe"]),parents[item["parent"]] if item["parent"] else None)
                                           for item in page])
                changed=db.execute("UPDATE discovery_questions d SET job=v.job FROM (VALUES "+
                    ",".join(["(?::text,?::text)"]*len(page))+") v(signature,job) WHERE d.signature=v.signature",
                    [v for item,job in zip(page,jobs) for v in (item["signature"],job)])
                if changed.rowcount!=len(page):
                    raise ValueError("Native recovery batch changed before reservation")
                queued+=len(page)
        else:
            for item in old:
                parent=dict(db.execute("SELECT * FROM research_jobs WHERE id=?",(item["parent"],)).fetchone()) if item["parent"] else None
                new=q.add(db,d.TOPIC,json.loads(item["recipe"]),parent)
                db.execute("UPDATE discovery_questions SET job=? WHERE signature=?",(new,item["signature"]))
                queued+=1
        if history:
            mine_context(db)
            backfill_merit(db)
        # Reserve at least half of each replenishment for independent grammar
        # exploration, even if a successful lineage has a large backlog.
        budget=max(0,(target-queued)//2)
        # Preserve FIFO passage for unscored, negative and counterexample
        # leads; spend the other portion on measured promise.
        ranked=ranked_leads(db,budget)
        strength=ranked[0]["score"] if ranked else 0
        priority=min(len(ranked),max(0,int(budget*min(.75,strength*3))))
        leads=list(ranked[:priority])
        ids=[row["signature"] for row in leads]
        leads+=db.execute("""SELECT signature,recipe,motive,sources,parent FROM discovery_leads WHERE signature NOT IN
                      (SELECT value FROM json_each(?)) ORDER BY rowid LIMIT ?""",
                      (json.dumps(ids),budget-len(leads))).fetchall()
        if getattr(db,"concurrent",False):
            queued+=_consume_leads(db,leads)
        else:
            for lead in leads:
                parent=dict(db.execute("SELECT * FROM research_jobs WHERE id=?",(lead["parent"],)).fetchone()) if lead["parent"] else None
                queued+=_add(db,json.loads(lead["recipe"]),lead["motive"],json.loads(lead["sources"]),parent)
                db.execute("DELETE FROM discovery_leads WHERE signature=?",(lead["signature"],))
        added=0
        exhausted=False
        # Bound each writer transaction; next loop resumes the durable cursor.
        attempts=0
        prepared_items=prepared[1] if prepared is not None and prepared[0]==position else ()
        while queued<target and attempts<16*slots and not exhausted:
            size=min(64,target-queued,16*slots-attempts)
            items=prepared_items[attempts:attempts+size]
            if items:
                position+=len(items)
                attempts+=len(items)
                fresh=_prepared_batch(db,items)
                queued+=fresh
                added+=fresh
                continue
            recipes=[]
            # Never advance past the number of hypotheses still needed.
            # Duplicates are consumed, just as in the scalar loop.
            for _ in range(min(64,target-queued,16*slots-attempts)):
                p,exhausted=systematic(position)
                if exhausted:
                    break
                position+=1
                attempts+=1
                recipes.append(p)
            fresh=_grammar_batch(db,recipes)
            queued+=fresh
            added+=fresh
        db.execute("UPDATE discovery_cursor SET position=?,target=?,status=? WHERE profile=?",
                   (str(position),target,"Grammar exhausted; reviewing evidence leads" if exhausted else
                    "Replenishing" if queued<target else "Reservoir ready",PROFILE))
        return queued-before


def status(db):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='discovery_cursor'").fetchone():
        return {}
    row=db.execute("SELECT position,target,status FROM discovery_cursor WHERE profile=?",(PROFILE,)).fetchone()
    if not row:
        return {}
    from . import pg_counts
    generated,leads=pg_counts.discoveries(db,PROFILE)
    return dict(row,generated=generated,leads=leads,
                promising=[dict(r) for r in db.execute("SELECT label,n,wins,losses,tradeoffs,"+MERIT_SCORE+
                  " score FROM discovery_merit m WHERE n>=1 ORDER BY score DESC,group_key LIMIT 8")]
                if db.execute("SELECT 1 FROM sqlite_master WHERE name='discovery_merit'").fetchone() else [])


def library_selection(db):
    """Only distinct repeated substantial directional observations are candidates."""
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='discovery_merit'").fetchone():
        return []
    return [tuple(row) for row in db.execute("""SELECT group_key,n,signed_sum,wins,losses,tradeoffs
        FROM discovery_merit m WHERE n>=2 AND abs(signed_sum)/n>=.2
        ORDER BY """+MERIT_SCORE+" DESC,group_key LIMIT 24")]


def library_findings(db):
    """Local preliminary study findings; remeasure representative witnesses.

    Never put these into the accepted trial register. The separate public
    edition independently sanitizes and recomputes witnesses. The
    score/threshold selects reading material, not universal mathematical laws.
    """
    from . import work_queue as q
    findings=[]
    for group,n,total,wins,losses,tradeoffs in library_selection(db):
        if len(findings)>=8:
            break
        samples=[]
        seen=set()
        # Independently reconstruct a bounded set of recent, distinct inputs.
        rows=db.execute("""SELECT j.*,m.control,m.candidate,s.condition FROM discovery_merit_sources s
            JOIN research_jobs j ON j.id=s.job JOIN discovery_measurements m ON m.job=s.job
            WHERE s.group_key=? AND j.state='done' AND COALESCE(j.report=m.report,false)
            ORDER BY j.finished DESC,j.id LIMIT 8""",(group,)).fetchall()
        for row in rows:
            try:
                job=q.unpack(row)
                p=d.validate(job["params"])
                condition=signature(p)
                if condition!=row["condition"] or condition in seen:
                    continue
                a,b=json.loads(row["control"]),json.loads(row["candidate"])
                expected_a,ok_a,_=d.measure(p,"A")
                expected_b,ok_b,_=d.measure(p,"B")
                if not (ok_a and ok_b and a==expected_a and b==expected_b and merit_group(p)[0]==group):
                    continue
                x,y=a[p["objective"]],b[p["objective"]]
                direction=merit_group(p)[1]*(x-y)/max(1,x,y)
                seen.add(condition)
                samples.append(dict(id=job["id"],report=job["report"],revision=job["revision"],
                    family=p["family"],objective=p["objective"],size=p["size"],stress=p["stress"],
                    a=p["a"],b=p["b"],control=a,candidate=b,agrees=direction*total>0))
            except (ValueError,KeyError,TypeError,OverflowError,ArithmeticError,IndexError,RecursionError):
                continue
        agreeing=[s for s in samples if s["agrees"] and
                  abs(s["control"][s["objective"]]-s["candidate"][s["objective"]])/
                  max(1,s["control"][s["objective"]],s["candidate"][s["objective"]])>=.2]
        if len(agreeing)<2:
            continue
        sample=agreeing[0]
        metric=sample["objective"]
        winner=sample["b"] if sample["candidate"][metric]<sample["control"][metric] else sample["a"]
        loser=sample["a"] if winner==sample["b"] else sample["b"]
        def name(spec):
            return " + ".join({"xor":"XOR","planes":"bit-plane transformation"}.get(op,op) for op in spec[1]) or "identity"
        title=sample["family"].capitalize()+" "+name(winner)+" versus "+name(loser)
        findings.append(dict(id=group,title=title,page="q-"+group[:20]+".html",status="Preliminary synthetic study",
            objective=metric,n=n,agreement=wins if total>0 else losses,counterexamples=losses if total>0 else wins,
            observed_tradeoffs=tradeoffs,mean_directional_effect=abs(total)/n,
            samples=samples))
    return findings
