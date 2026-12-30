"""Bounded, rebuildable META knowledge synthesis, not a decision ledger.

Use the authoritative ledger read-only. A scan is a rolling census, not a
transactional snapshot; late updates/rejections are reconciled on the next
pass. No derived statistic grants approval or modifies an experiment.
"""
from contextlib import closing, ExitStack
from hashlib import sha256
import json
import math
import sqlite3
import time

from . import instrument, knowledge_synthesis as synthesis
from . import discovery as d, discovery_frontier as frontier, ledger, maintenance, meta, research, resilience

FILE = "knowledge-learning-v1.json"
SOURCES = ("trials", "research_jobs", "cross_checks")
MAX_GROUPS = 512
MAX_FORECASTS = 128
MAX_BYTES = 4 << 20

DEPARTMENTS = (
    "Retrospective intelligence", "Counterfactual analysis", "Negative knowledge",
    "Mathematical synthesis", "Cross-domain intelligence", "Contradiction resolution",
    "Emergent discovery", "Knowledge compression", "Predictive intelligence",
    "Research economics", "Knowledge transfer", "Meta-learning",
)


def blank(cycle=0):
    return dict(source=0, cursor=0, upper=None, counts={}, groups={}, elapsed=0.0,
                started=time.time(),cycle=cycle,synthesis=synthesis.blank())


def load(base):
    raw = maintenance.read(base, FILE)
    if not raw:
        return dict(version=1, scan=blank(), previous=None, forecasts={}, scores={},
                    cycles=0, forecast_cursor=0)
    if len(raw) > MAX_BYTES:
        raise ValueError("Oversize learning cache")
    state = json.loads(raw)
    if state.get("version") != 1:
        raise ValueError("Unknown learning cache contract")
    # Legacy in-flight census has already skipped some records. Do not
    # mislabel this pass as complete synthesis coverage.
    if "synthesis" not in state["scan"]:
        state["scan"]["synthesis"] = dict(synthesis.blank(), partial=True)
    return state


def count(scan, key, n=1):
    scan["counts"][key] = scan["counts"].get(key, 0) + n


def group(scan, key, label):
    groups = scan["groups"]
    if key not in groups:
        # Keep a deterministic, rotating hash-priority sample rather than
        # always favouring the earliest row IDs. The final retained groups
        # have complete observations for this pass.
        rank=d.digest([scan["cycle"],key])
        if len(groups) >= MAX_GROUPS:
            # Recompute the cutoff only after eviction, rather than scanning
            # all 512 groups for each rejected candidate.
            worst=scan.get("rank_cutoff")
            if worst not in groups:
                worst=max(groups,key=lambda k:groups[k]["rank"])
                scan["rank_cutoff"]=worst
            if rank>=groups[worst]["rank"]:
                count(scan, "ungrouped")
                return None
            count(scan,"ungrouped",groups.pop(worst)["n"])
            scan.pop("rank_cutoff",None)
        groups[key] = dict(label=label,rank=rank,n=0, wins=0, losses=0, ties=0,
                           tradeoffs=0, magnitude=0.0, families={}, examples={})
    return groups[key]


def ordinary(scan, row):
    count(scan, "trial_" + row["state"])
    if row["state"] != "done":
        return
    count(scan, "review_" + str(row["review"]))
    try:
        raw = row["result"]
        result = json.loads(raw)
        if (not isinstance(row["lab"],str) or type(row["number"]) is not int
                or row["id"] != f'{row["lab"]}-{row["number"]:05d}'
                or result["lab"] != row["lab"] or result["case"] != row["number"]
                or type(result["case"]) is not int or result["outcome"] not in meta.LABELS
                or not (sha256(raw.encode()).hexdigest() == row["digest"]
                        or research.digest(result) == row["digest"])):
            raise ValueError("Invalid trial identity")
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
        count(scan, "trial_unrecoverable")
        return
    count(scan, "trial_digest_checked")
    if row["review"] == "rejected":
        return
    count(scan, "trial_" + result["outcome"].lower())
    synthesis.observe(scan, row["id"], row["lab"], row["review"],
                      result.get("question"), result["outcome"], result.get("input_sha256"))
    # A negative outcome is evidence about a tested hypothesis, not proof of
    # a general limitation. Pending observations remain explicitly unaccepted.


def verified(row, cache=None, telemetry=None):
    """Replay both synthetic arms, with exact framing/recovery cost accounting."""
    try:
        if row["topic"] != d.TOPIC or row["state"] != "done" or not row["report"] or row["measurement_report"] != row["report"]:
            return
        p = d.validate(json.loads(row["recipe"]))
        a, b = json.loads(row["control"]), json.loads(row["candidate"])
        fp=cache.fingerprint(row) if cache is not None else None
        if cache is not None and cache.hit(row,fp):
            if telemetry is not None:
                count(telemetry,"study_proof_reused")
            # The successful prior replay returned integer-valued metrics;
            # preserve those exact result types even for equal numeric JSON.
            return p, {k:int(a[k]) for k in d.OBJECTIVES}, {k:int(b[k]) for k in d.OBJECTIVES}
        x, ok1, digest1 = d.measure(p, "A")
        y, ok2, digest2 = d.measure(p, "B")
        if ok1 and ok2 and digest1 == digest2 and a == x and b == y:
            if cache is not None:
                cache.save(row,fp)
            if telemetry is not None:
                count(telemetry,"study_replayed")
            return p, x, y
    except (ValueError, TypeError, KeyError, OverflowError, ArithmeticError, IndexError, RecursionError):
        return


def structural(scan, row, cache=None):
    count(scan, "study_" + row["state"])
    if row["state"] != "done":
        return
    if row["topic"] != d.TOPIC:
        count(scan, "other_report_reference" if row["report"] else "study_missing_report")
        return
    result = verified(row,cache,scan)
    if result is None:
        count(scan, "study_unrecoverable")
        return
    p, a, b = result
    if row["condition"] != frontier.signature(p):
        count(scan,"study_not_distinct")
        return
    # Each replay tests the exact frame-loss equation, not a universal theorem.
    count(scan, "frame_loss_equation_holds", int(a["unrecovered"] == p["a"][0] and b["unrecovered"] == p["b"][0]))
    pair=frontier.merit_pair(p)
    ordered=sorted(pair)
    def name(spec):
        text=" + ".join(spec[1]) or "identity"
        return text if p["a"][0]==p["b"][0] else f"{spec[0]} B {text}"
    for metric in d.OBJECTIVES:
        key, sign = frontier.merit_group(p,pair=pair,objective=metric)
        # Across families: the same exact pair and objective, including
        # distinct block burdens. The family remains visible in each result.
        cross = d.digest([d.PROFILE,metric,ordered])
        label=metric+" · "+" / ".join(name(p[k]) for k in (("a","b") if sign==1 else ("b","a")))
        g = group(scan, key, p["family"]+" · "+label)
        h = group(scan, cross, "Cross-family · "+label)
        value = sign * (a[metric]-b[metric])/max(1,a[metric],b[metric])
        winner, loser = (b,a) if b[metric]<a[metric] else (a,b)
        tradeoff = bool(value and any(winner[m]>loser[m] for m in d.OBJECTIVES if m!=metric))
        direction = "wins" if value>0 else "losses" if value<0 else "ties"
        for entry in (g,h):
            if entry is None:
                continue
            entry["objective"]=metric
            entry["n"] += 1
            entry[direction] += 1
            entry["tradeoffs"] += int(tradeoff)
            entry["magnitude"] += value
            fam = entry["families"].setdefault(p["family"], [0,0,0])
            fam[("wins","losses","ties").index(direction)] += 1
            entry["examples"].setdefault(direction,row["id"])
            if entry is h:
                entry.setdefault("family_examples", {}).setdefault(p["family"], row["id"])


STUDY_SQL = """SELECT j.rowid AS seq,j.id,j.state,j.topic,j.recipe,j.report,j.started,j.finished,
      m.report AS measurement_report,m.control,m.candidate,s.condition
      FROM research_jobs j LEFT JOIN discovery_measurements m ON m.job=j.id
      LEFT JOIN discovery_merit_sources s ON s.job=j.id"""


# PK lookups after the bounded rowid seek. Without the lateral boundary,
# PostgreSQL can hash/scan both complete evidence tables for a small batch.
NATIVE_STUDY_SQL = """SELECT j.rowid AS seq,j.id,j.state,j.topic,j.recipe,j.report,j.started,j.finished,
      m.report AS measurement_report,m.control,m.candidate,s.condition
      FROM research_jobs j LEFT JOIN LATERAL (
          SELECT report,control,candidate FROM discovery_measurements WHERE job=j.id LIMIT 1) m ON true
      LEFT JOIN LATERAL (
          SELECT condition FROM discovery_merit_sources WHERE job=j.id LIMIT 1) s ON true"""


def study_batch(state,budget):
    # Per-row cost varies from cheap references/proof hits to full replays.
    # Adapt only to measured work; the scheduler budget is still a hard cap.
    prior=state.get("study_batch",8)
    if type(prior) is not int or not 1<=prior<=64:
        prior=8
    return min(budget,prior)


def transfer(scan, row):
    count(scan,"transfer_links")
    synthesis.transfer(scan, row)
    if row["target_state"] == "done":
        count(scan,"transfer_completed")
        if row["target_review"] == "accepted":
            count(scan,"transfer_accepted")


def scan_step(db, state, budget, *, base=None, cache=None, telemetry=None):
    scan = state["scan"]
    source = SOURCES[scan["source"]]
    if telemetry is not None:
        telemetry["packet_path"]="source" if source=="trials" else None
    latest=db.execute("SELECT coalesce(max(rowid),0) FROM "+source).fetchone()[0]
    if scan["upper"] is None:
        scan["upper"] = latest
    if telemetry is not None:
        telemetry.update(source=source, source_upper=scan["upper"], source_latest=latest,
                         source_cursor=scan["cursor"])
    sql = {
        "trials": "SELECT rowid AS seq,id,lab,number,state,review,result,digest FROM trials",
        "research_jobs": STUDY_SQL,
        "cross_checks": """SELECT c.rowid AS seq,c.source,c.target,c.sender,c.recipient,t.state AS target_state,t.review AS target_review
            FROM cross_checks c LEFT JOIN trials t ON t.id=c.target"""
    }[source]
    alias = {"trials":"", "research_jobs":"j.", "cross_checks":"c."}[source]
    native=getattr(db,"concurrent",False)
    if native and source=="research_jobs":
        sql=NATIVE_STUDY_SQL
    elif native and source=="cross_checks":
        sql="""SELECT c.rowid AS seq,c.source,c.target,c.sender,c.recipient,t.state AS target_state,t.review AS target_review
            FROM cross_checks c LEFT JOIN LATERAL (
                SELECT state,review FROM trials WHERE id=c.target LIMIT 1) t ON true"""
    size = study_batch(state,budget) if source=="research_jobs" else budget
    if source=="trials" and base is not None and budget>16:
        from . import analytics
        batch=analytics.learning_batch(base,db,scan["cursor"],scan["upper"],size)
        if batch is not None:
            if telemetry is not None:
                telemetry["packet_path"]="projection"
                telemetry["packet_hits"]=sum(row[-1] for row in batch)
            for seq,key,lab,number,status,review,summary,reused in batch:
                count(scan,"trial_"+status)
                if status=="done":
                    count(scan,"review_"+str(review))
                    if (not isinstance(lab,str) or type(number) is not int or summary is None
                            or not summary[1] or key!=f"{lab}-{number:05d}"):
                        count(scan,"trial_unrecoverable")
                    else:
                        count(scan,"trial_digest_checked")
                        if review!="rejected":
                            count(scan,"trial_"+summary[0][1].lower())
                            synthesis.observe(scan,key,lab,review,*summary[0][:3])
                    if reused:
                        count(scan,"trial_summary_reused")
                scan["cursor"]=seq
            return _advance(scan,state,len(batch),size)
    sql+=f" WHERE {alias}rowid>? AND {alias}rowid<=? ORDER BY {alias}rowid LIMIT ?"
    args=(scan["cursor"],scan["upper"],size)
    fetch_start=time.monotonic()
    # Studies hold only bounded metadata/measurement rows, not raw trial
    # evidence. End the native statement before doing CPU replays.
    rows = (db.execute(sql,args).fetchall() if source=="research_jobs" else
            getattr(db,"stream",db.execute)(sql,args))
    fetch_seconds=time.monotonic()-fetch_start
    n=0
    replay_start=time.monotonic()
    before={k:scan["counts"].get(k,0) for k in ("study_replayed","study_proof_reused")}
    for row in rows:
        if source=="research_jobs":
            structural(scan,row,cache)
        else:
            (ordinary if source=="trials" else transfer)(scan,row)
        scan["cursor"] = row["seq"]
        n+=1
        # A slow replay is indivisible, but never start an entire extra
        # batch after the time slice expires. Resume from the exact cursor.
        if source=="research_jobs" and time.monotonic()-replay_start>=2 and n<len(rows):
            size=n
            break
    if source=="research_jobs":
        elapsed=time.monotonic()-replay_start
        if n:
            target=max(1,min(64,int(n*1.5/max(.001,elapsed+fetch_seconds))))
            state["study_batch"]=max(1,min(64,target,max(2,study_batch(state,64)*2)))
        if telemetry is not None:
            telemetry.update(batch_rows=n,fetch_seconds=fetch_seconds,replay_seconds=elapsed,
                             study_replayed=scan["counts"].get("study_replayed",0)-before["study_replayed"],
                             study_proof_reused=scan["counts"].get("study_proof_reused",0)-before["study_proof_reused"])
    return _advance(scan,state,n,size)


def _advance(scan,state,n,size):
    if n<size or scan["cursor"]>=scan["upper"]:
        scan["source"]+=1
        scan["cursor"],scan["upper"]=0,None
        if scan["source"]==len(SOURCES):
            scan["finished"]=time.time()
            state["previous"]=scan
            state["cycles"]+=1
            state["scan"]=blank(state["cycles"])
    return n


def forecasts(db,state,cache=None):
    """Freeze forecasts for unstarted queued work; never score retrospective fits."""
    pending=state["forecasts"]
    scores=state["scores"]
    for key, f in list(pending.items())[:16]:
        row=db.execute(STUDY_SQL+" WHERE j.id=?",(key,)).fetchone()
        if row and row["state"] in ("queued","running") and time.time()-f["at"]<86400*30:
            # Rotate pending entries so a long-running job cannot block scoring.
            pending[key]=pending.pop(key)
            continue
        del pending[key]
        result=verified(row,cache) if row else None
        if (not result or not row["started"] or not row["finished"]
                or row["started"]<=f["at"] or row["finished"]<row["started"]
                or d.digest(result[0])!=f.get("recipe_digest")):
            scores["excluded"]=scores.get("excluded",0)+1
            continue
        p,a,b=result
        sign=frontier.merit_group(p)[1]
        x=sign*(a[p["objective"]]-b[p["objective"]])
        if x==0:
            scores["ties"]=scores.get("ties",0)+1
            continue
        y=int(x>0)
        scores["n"]=scores.get("n",0)+1
        scores["loss"]=scores.get("loss",0.0)+(f["p"]-y)**2
        scores["baseline"]=scores.get("baseline",0.0)+(.5-y)**2
        scores["correct"]=scores.get("correct",0)+int((f["p"]>.5)==bool(y))
    previous=state["previous"]
    if previous is None or len(pending)>=MAX_FORECASTS:
        return
    rows=db.execute("""SELECT rowid AS seq,id,recipe FROM research_jobs
        WHERE rowid>? AND topic=? AND state='queued' AND attempts=0 ORDER BY rowid LIMIT 32""",
        (state["forecast_cursor"],d.TOPIC)).fetchall()
    if not rows:
        state["forecast_cursor"]=0
    for row in rows:
        state["forecast_cursor"]=row["seq"]
        if row["id"] in pending or len(pending)>=MAX_FORECASTS:
            continue
        try:
            p=d.validate(json.loads(row["recipe"]))
        except (TypeError,ValueError,KeyError):
            continue
        g=previous["groups"].get(frontier.merit_group(p)[0])
        if not g or g["wins"]+g["losses"]<8 or db.execute("SELECT 1 FROM discovery_merit_sources WHERE condition=?",(frontier.signature(p),)).fetchone():
            continue
        probability=(g["wins"]+1)/(g["wins"]+g["losses"]+2)
        if abs(probability-.5)<.15:
            continue
        pending[row["id"]]=dict(at=time.time(),p=probability,recipe_digest=d.digest(p),
                                 training=g["wins"]+g["losses"],cycle=state["cycles"])


@resilience.transaction
def nominate(db, template, source, motive, *, additional=(), expected=()):
    """A bounded, replayed suggestion through the existing frontier only."""
    with db:
        db.execute("BEGIN IMMEDIATE")
        if (db.execute("SELECT mode FROM director").fetchone()[0]!="running"
                or db.execute("SELECT paused FROM labs WHERE lab='FRA-01'").fetchone()[0]):
            return False
        row=db.execute("SELECT state,report FROM research_jobs WHERE id=?",(source["id"],)).fetchone()
        if not row or row["state"]!="done" or row["report"]!=source["report"]:
            return False
        # Composite nomination rechecks both exact snapshots inside the
        # existing admission transaction, not merely the report name.
        for identity, snapshot in expected:
            current=db.execute(STUDY_SQL+" WHERE j.id=?",(identity,)).fetchone()
            if not current or _study_snapshot(current)!=snapshot:
                return False
        key=frontier.signature(template)
        if (db.execute("SELECT 1 FROM discovery_questions WHERE signature=?",(key,)).fetchone()
                or db.execute("SELECT 1 FROM discovery_leads WHERE signature=?",(key,)).fetchone()):
            return False
        frontier._lead(db,template,motive,[source,*additional],source["id"])
        return True


def challenge(base,state,cache=None):
    previous=state["previous"]
    if previous is None:
        return
    # Round-robin over the finite summary, prioritising observed reversals.
    groups=sorted(previous["groups"].items(),key=lambda item:(not(item[1]["wins"] and item[1]["losses"]),item[0]))
    if not groups:
        return
    index=state.get("challenge_cursor",0)%len(groups)
    state["challenge_cursor"]=index+1
    _,g=groups[index]
    if g["n"]<8 or not (g["wins"] and g["losses"] or abs(g["magnitude"])/g["n"]>=.2):
        return
    identity=g["examples"].get("losses") or g["examples"].get("wins")
    with closing(ledger.connect(base,read_only=True,timeout=.15,statement_timeout=2)) as db:
        row=db.execute(STUDY_SQL+" WHERE j.id=?",(identity,)).fetchone()
        result=verified(row,cache) if row else None
        if not result:
            return
        p,a,b=result
        p=dict(p,objective=g["objective"])
        # Challenge an independent stress level or transfer the same pair
        # across a synthetic family; never a claim of compatibility.
        variants=[dict(p,stress=(p["stress"]+i)%8) for i in range(1,8)]
        variants.extend(dict(p,family=fam) for fam in d.FAMILIES if fam!=p["family"])
        target=next((x for x in variants if not db.execute("SELECT 1 FROM discovery_questions WHERE signature=?",(frontier.signature(x),)).fetchone()
                     and not db.execute("SELECT 1 FROM discovery_leads WHERE signature=?",(frontier.signature(x),)).fetchone()),None)
        source=dict(id=row["id"],report=row["report"],objective=p["objective"],control=a,candidate=b)
    if target:
        with closing(ledger.connect(base,timeout=.15)) as db:
            db.admission_seconds=.15
            if nominate(db,target,source,"META boundary and transfer hypothesis"):
                state["nominated"]=state.get("nominated",0)+1


def _study_snapshot(row):
    return tuple(row[key] for key in ("state","topic","recipe","report","measurement_report",
                                     "control","candidate","condition"))


def composite_challenge(base,state,cache=None):
    """One bounded composite hypothesis per eligible nomination turn.

    Use two different replayed conditions/families with measured source
    methods; no independent-review claim. The existing frontier performs
    admission/deduplication and the result receives its normal qualification.
    """
    previous=state["previous"]
    if previous is None:
        return
    indexed={}
    for g in previous["groups"].values():
        for family,identity in g.get("family_examples",{}).items():
            indexed.setdefault(family,set()).add(identity)
    if len(indexed)<2:
        return
    families=sorted(indexed)
    turn=state.get("composite_cursor",0)
    state["composite_cursor"]=turn+1
    first=families[turn%len(families)]
    second=families[(turn%len(families)+1+turn//len(families)%(len(families)-1))%len(families)]
    identities=[sorted(indexed[f])[turn//len(families)%len(indexed[f])] for f in (first,second)]
    if len(set(identities))!=2:
        return
    snapshots=[]
    sources=[]
    recipes=[]
    with closing(ledger.connect(base,read_only=True,timeout=.15,statement_timeout=2)) as db:
        for identity in identities:
            row=db.execute(STUDY_SQL+" WHERE j.id=?",(identity,)).fetchone()
            replay=verified(row,cache) if row else None
            if not replay:
                return
            p,a,b=replay
            if row["condition"]!=frontier.signature(p):
                return
            sources.append(dict(id=identity,report=row["report"],objective=p["objective"],
                                family=p["family"],control=a,candidate=b))
            snapshots.append((identity,_study_snapshot(row)))
            recipes.append(p)
    if recipes[0]["family"]==recipes[1]["family"]:
        return
    # Select a nonempty source arm (not necessarily the winning arm).
    # Test composition against the first source arm, including costs.
    p,q=recipes
    left=max((p["a"],p["b"]),key=lambda a:len(a[1]))
    right=max((q["a"],q["b"]),key=lambda a:len(a[1]))
    if not left[1] or not right[1] or left[1]==right[1]:
        return
    try:
        target=d.recipe(p["family"],p["size"],(p["stress"]+1+turn%7)%8,p["objective"],
                        left,[left[0],left[1]+right[1]])
    except ValueError:
        return
    if target is None or d.semantic(target["a"])==d.semantic(target["b"]):
        return
    with closing(ledger.connect(base,timeout=.15)) as db:
        db.admission_seconds=.15
        if nominate(db,target,sources[0],"STD-KSE-01: test composition of replayed cross-family methods",
                    additional=sources[1:],expected=snapshots):
            state["composite_nominated"]=state.get("composite_nominated",0)+1



def budget(slots, occupied, debt, last=None, pressure=0):
    """Scale the existing executor's packet allocation, not scientific slots.

    Grow only on observed cheap full scan packets with sequence debt. Shrink
    on slow packets or operational pressure. Studies retain their own much
    smaller per-replay batch cap and time slice.
    """
    if debt:
        return 16
    base=max(16,min(512,32+8*max(0,slots-occupied)))
    if pressure:
        return min(base,32)
    if not last or last.get("source")!="trials":
        return base
    prior=last.get("budget",base)
    seconds=last.get("scan_seconds",0)
    remaining=last.get("source_latest",0)-last.get("source_cursor",0)
    if seconds>.5:
        return max(16,min(base,prior//2))
    if 0<seconds<.25 and last.get("rows",0)>=prior and remaining>2*prior:
        return min(512,max(base,2*prior))
    return base


def packet_path(state, available):
    """Learn local cost; prefer the source when cache opening costs more.

    Probe the alternative every 32 eligible batches so a changing corpus,
    storage device or contention regime can reverse the decision. No extra
    experiment or database scan is launched just to obtain measurements.
    """
    strategy=state.setdefault("packet_strategy",{})
    tick=strategy["batches"]=strategy.get("batches",0)+1
    if not available or tick<strategy.get("retry_after",0):
        return False
    raw,projected=(strategy.get(key) for key in ("source_seconds_per_row","projection_seconds_per_row"))
    def valid(value):
        return type(value) in (float,int) and math.isfinite(value) and value>=0
    if not valid(raw):
        return False
    if not valid(projected):
        return True
    # Include a small hysteresis favouring the simpler path.
    preferred=projected<.9*raw
    return not preferred if tick%32==0 else preferred


def packet_cost(state, requested, telemetry, rows, seconds):
    if rows<=0 or telemetry.get("packet_path") not in ("projection","source"):
        return
    strategy=state.setdefault("packet_strategy",{})
    actual=telemetry["packet_path"]
    if requested and actual=="source":
        # Don't bias the source baseline with failed cache-open overhead.
        strategy["retry_after"]=strategy.get("batches",0)+16
        return
    key=actual+"_seconds_per_row"
    sample=seconds/rows
    previous=strategy.get(key)
    strategy[key]=(.75*previous+.25*sample if type(previous) in (float,int)
                   and math.isfinite(previous) and previous>=0 else sample)
    strategy["last_path"]=actual


@instrument.measured("Historical learning")
def step(base, limit, *, census_only=False):
    start=time.monotonic()
    state=load(base)
    telemetry={"load_seconds":time.monotonic()-start}
    current=state["scan"]
    # Recompute from the census at each step; persisted state never supplies
    # an ordering cutoff.
    current.pop("rank_cutoff",None)
    with ExitStack() as stack:
        cache=None
        connection_start=time.monotonic()
        with closing(ledger.connect(base,read_only=True,timeout=.15,statement_timeout=2)) as db:
            telemetry["connect_seconds"]=time.monotonic()-connection_start
            if db.execute("SELECT mode FROM director").fetchone()[0]!="running":
                return
            forecast_due=(limit>16 or (state["previous"] is not None and
                          time.time()-state.get("forecast_at",0)>=30))
            if SOURCES[current["source"]]=="research_jobs" or (forecast_due and state["previous"] is not None):
                from . import learning_proofs
                cache_start=time.monotonic()
                try:
                    cache=stack.enter_context(learning_proofs.open_cache(base,db,verified))
                except (OSError,ValueError,sqlite3.Error):
                    pass
                finally:
                    telemetry["proof_open_seconds"]=time.monotonic()-cache_start
            source=SOURCES[current["source"]]
            requested=False
            if source=="trials" and limit>16 and getattr(db,"concurrent",False):
                from . import analytics
                requested=packet_path(state,(base/analytics.NAME/"packets.duckdb").is_file())
            scan_start=time.monotonic()
            n=scan_step(db,state,limit,base=base if requested else None,cache=cache,telemetry=telemetry)
            telemetry["scan_seconds"]=time.monotonic()-scan_start
            if source=="trials" and limit>16 and getattr(db,"concurrent",False):
                packet_cost(state,requested,telemetry,n,time.monotonic()-scan_start)
        # Forecast scoring is outside the census transaction. Every use
        # still checks current inputs against the authenticated proof.
        if forecast_due and (state["previous"] is not None or state["forecasts"]):
            forecast_start=time.monotonic()
            with closing(ledger.connect(base,read_only=True,timeout=.15,statement_timeout=2)) as db:
                forecasts(db,state,cache)
            state["forecast_at"]=time.time()
            telemetry["forecast_seconds"]=time.monotonic()-forecast_start
        if limit>16 and not census_only:
            challenge_start=time.monotonic()
            if state.get("synthesis_turn",0)%2:
                composite_challenge(base,state,cache)
            else:
                challenge(base,state,cache)
            state["synthesis_turn"]=state.get("synthesis_turn",0)+1
            telemetry["challenge_seconds"]=time.monotonic()-challenge_start
        close_start=time.monotonic()
    telemetry["proof_close_seconds"]=time.monotonic()-close_start
    current.pop("rank_cutoff",None)
    current["elapsed"]+=time.monotonic()-start
    state["last_step"]=dict(at=time.time(),rows=n,budget=limit,seconds=time.monotonic()-start,**telemetry)
    # Persist timing of this publication through the bounded process observer
    # instead of rewriting the state file a second time to record its own cost.
    save_start=time.monotonic()
    payload=json.dumps(state,sort_keys=False,allow_nan=False,separators=(",",":"))
    instrument.emit_stage("Learning state serialization",time.monotonic()-save_start)
    write_start=time.monotonic()
    try:
        if len(payload.encode("ascii")) + 1 > MAX_BYTES:
            raise ValueError("Learning cache exceeds bounded publication size")
        maintenance.write(base,FILE,payload)
    finally:
        instrument.emit_stage("Learning state publication",time.monotonic()-write_start)
    return state["last_step"]


def dashboard(base):
    try:
        state=load(base)
        previous=state["previous"]
        scan=previous or state["scan"]
        c=scan["counts"]
        groups=list(scan["groups"].values())
        within=[g for g in groups if not g["label"].startswith("Cross-family")]
        cross=[g for g in groups if g["label"].startswith("Cross-family") and len(g["families"])>1]
        contradictions=[g for g in within if g["wins"] and g["losses"]]
        candidates=[g for g in within if g["n"]>=8 and abs(g["magnitude"])/g["n"]>=.2]
        s=state["scores"]
        n=s.get("n",0)
        rows=[
            ("Retrospective intelligence",sum(v for k,v in c.items() if k.startswith(("trial_done","study_done"))),"completed records examined"),
            ("Counterfactual analysis",c.get("study_replayed",0)+c.get("study_proof_reused",0),"paired synthetic interventions verified or authenticated from prior replay"),
            ("Negative knowledge",c.get("trial_negative",0),"non-rejected validated negative trials"),
            ("Mathematical synthesis",c.get("frame_loss_equation_holds",0),"exact frame-loss equation checks in its declared model"),
            ("Cross-domain intelligence",len(cross),"same representation/objective groups spanning synthetic families"),
            ("Contradiction resolution",len(contradictions),"opposing measured directions requiring boundary tests"),
            ("Emergent discovery",len(candidates),"repeated substantial candidate groups, not discoveries"),
            ("Knowledge compression",len(within),"bounded empirical summaries, linked to examples"),
            ("Predictive intelligence",n,"settled prospective non-tie forecasts"),
            ("Research economics",round(scan["elapsed"],2),"seconds of maintenance work in displayed scan; not avoided compute"),
            ("Knowledge transfer",c.get("transfer_completed",0),"existing cross-lab links whose target completed"),
            ("Meta-learning",state["cycles"],"completed reconciliation passes; predictive scoring below"),
        ]
        return dict(cycles=state["cycles"],nominated=state.get("nominated",0),complete=previous is not None,counts=c,progress={k:state["scan"][k] for k in ("source","cursor","upper")},
                    source=SOURCES[state["scan"]["source"]],last_step=state.get("last_step"),packet_strategy=state.get("packet_strategy",{}),departments=rows,
                    candidates=sorted(candidates,key=lambda g:abs(g["magnitude"])/g["n"],reverse=True)[:8],
                    contradictions=contradictions[:8],cross_domain=cross[:8],
                    forecast=dict(n=n,pending=len(state["forecasts"]),excluded=s.get("excluded",0),ties=s.get("ties",0),
                                  brier=s["loss"]/n if n else None,baseline=s["baseline"]/n if n else None,
                                  accuracy=s["correct"]/n if n else None,
                                  qualified=n>=32 and s["loss"]<s["baseline"]),
                    synthesis=synthesis.dashboard(state),
                    boundary="Rolling census; validated packet summaries and exact replay proofs are not independent review. Structural replay is synthetic only. Forecast comparison is advisory, not scheduler authority. Group capacity is bounded; omissions are counted.")
    except (OSError,ValueError,KeyError,TypeError,IndexError):
        return dict(error="Learning cache unavailable; no authority data changed")
