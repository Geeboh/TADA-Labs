"""Native projection lanes. The director alone owns the in-memory window."""
from contextlib import closing, suppress
from hashlib import sha256
import sqlite3
import sys
import time
import threading

ANALYSIS_MAX=16
ANALYSIS_LANES=("analysis","analysis-1","analysis-2","analysis-3")

def is_analysis(name):
    return name in ANALYSIS_LANES

def independent_tail(first,remaining):
    """Select a disjoint second lane without passing any conflicting predecessor."""
    keys=set()
    for _,entry in first:
        footprint=getattr(entry,"learning_keys",None)
        if not footprint or getattr(entry,"record",None) is None:
            return []
        keys.update(footprint)
    tail=[]
    payload=0
    for item in remaining:
        entry=item[1]
        footprint=getattr(entry,"learning_keys",None)
        if not footprint or getattr(entry,"record",None) is None:
            break  # Unknown predecessors may conflict with everything.
        if keys.intersection(footprint):
            keys.update(footprint)  # Preserve transitive predecessor ordering.
            continue
        amount=len(entry.record)
        if tail and (len(tail)>=ANALYSIS_MAX or payload+amount>16<<20):
            break
        payload+=amount
        tail.append(item)
    return tail


from . import execution, frontier, ledger, meta, resilience, result_journal, instrument, flow_events


def lane(job):
    if job.get("review_task"):
        return "review-"+str(sha256(job["id"].encode()).digest()[0]%2)
    if "kind" in job:
        return "study" if job["kind"]=="phase" else "special"
    return "special" if job["number"]>frontier.OFFSET else "trial"


class BatchTrace:
    """The worker writes stage changes; only the director samples progress."""
    def __init__(self, submitted):
        self.lock=threading.Lock()
        self.started=self.since=submitted
        self.stage="executor queue"
        self.times={}

    def mark(self,name):
        with self.lock:
            now=time.monotonic()
            if self.stage:
                self.times[self.stage]=self.times.get(self.stage,0)+now-self.since
            self.stage,self.since=name,now

    def sample(self):
        with self.lock:
            now=time.monotonic()
            return dict(stage=self.stage or "awaiting director",stage_seconds=round(now-self.since,3),
                        elapsed_seconds=round((now if self.stage else self.since)-self.started,3),
                        stage_ms={k:round(t*1000,2) for k,t in self.times.items()})


def _traced(trace,operation,*args):
    with instrument.stages(trace.mark):
        trace.mark("connection")
        try:
            return operation(*args)
        finally:
            trace.mark(None)


def _sqlstate(exc):
    cause=getattr(exc,"__cause__",None)
    return getattr(cause,"sqlstate",None) or "busy"


class Native:
    """Separate connections, bounded batches and independent conflict recovery."""
    def __init__(self,base,journal,engine,window,committed):
        self.base,self.journal,self.engine,self.window=base,journal,engine,window
        self.committed=committed
        self.tasks={}
        self.budgets={}
        self.retry={}
        self.last_fault={}
        self.completed={}
        self.conflicts={}
        self.sessions={}
        self.traces={}
        self.last_batch={}
        self.last_conflict={}
        self.next_warning={}
        self.slow_limit={}
        self.study_lanes=4
        self.analysis_lanes=2
        self.analysis_cooldown=0
        self.analysis_streak={}
        self.analysis_retry={}
        self.cooling={}
        self.reuse=False

    def __enter__(self):
        self.reuse=True
        return self

    def __exit__(self,*args):
        # Owner must exit after the worker executors have joined.
        self.reuse=False
        for db in self.sessions.values():
            db.close()
        self.sessions.clear()

    def connect(self,*,analytical=False):
        began=time.monotonic()
        db=ledger.connect(self.base,timeout=1)
        db.admission_seconds=1
        if analytical:
            from . import memory_research, pg_tuning
            try:
                pg_tuning.tune_analysis_session(db.raw,memory_research.memory_headroom(),
                    managed_local=pg_tuning.managed_local_connection(self.base,db.raw))
            except db.driver.Error as exc:
                db.close()
                db._sql_error(exc)
            except BaseException:
                db.close()
                raise
        instrument.emit("Projection connection setup",time.monotonic()-began)
        return db

    @staticmethod
    def verify_session(db):
        # Reuse only the connection, not a transaction or unchecked catalog.
        # The connection retains both local and server authority locks.
        began=time.monotonic()
        db.verify_write_session()
        instrument.emit("Projection session verification",time.monotonic()-began)

    def work(self,batch,defer):
        entries=[entry for _,entry in batch]
        if not self.reuse:
            with closing(self.connect(analytical=not defer)) as db:
                return result_journal.project_many(self.journal,db,entries,self.engine,defer_analysis=defer)
        key=threading.get_ident()
        db=self.sessions.get(key)
        try:
            if db is None:
                db=self.sessions[key]=self.connect(analytical=not defer)
            else:
                instrument.stage("verify session")
                self.verify_session(db)
            return result_journal.project_many(self.journal,db,entries,self.engine,defer_analysis=defer)
        except BaseException:
            self.sessions.pop(key,None)
            if db is not None:
                db.close()
            raise

    def poll(self,primary,analysis):
        now=time.monotonic()
        for name,(future,batch,began) in list(self.tasks.items()):
            if not future.done():
                if now-began>=5 and now>=self.next_warning.get(name,0):
                    trace=self.traces[name].sample()
                    with suppress(OSError):
                        print(f"ATHENA projection · {name} · {len(batch)} receipts · "
                              f"{trace['stage']} {trace['stage_seconds']:.1f}s · total {now-began:.1f}s",
                              file=sys.stderr,flush=True)
                    self.next_warning[name]=now+30
                continue
            del self.tasks[name]
            sample=self.traces.pop(name).sample()
            self.last_batch[name]=dict(sample,receipts=len(batch),success=False)
            self.next_warning.pop(name,None)
            budget=self.budgets[name]
            try:
                deferred=future.result()
            except sqlite3.OperationalError as exc:
                if not resilience.busy(exc):
                    raise
                self.conflicts[name]=self.conflicts.get(name,0)+1
                self.last_conflict[name]=_sqlstate(exc)
                budget.observe(now-began,0)
                self.retry[name]=now+.1
                if is_analysis(name):
                    streak=self.analysis_streak.get(name,0)+1
                    self.analysis_streak[name]=streak
                    delay=min(2,.25*2**min(3,streak-1))
                    self.analysis_cooldown=max(self.analysis_cooldown,now+delay)
                    self.analysis_retry.update({execution.identity(job):now+delay for job,_ in batch})
                if name.startswith("study"):
                    self.cooling.update({execution.identity(job):self.retry[name] for job,_ in batch})
                if now>=self.last_fault.get(name,0):
                    resilience.diagnostic(self.base,"Result projection "+name,exc)
                    self.last_fault[name]=now+30
                continue
            self.last_batch[name]["success"]=True
            if is_analysis(name):
                self.analysis_streak[name]=0
            # A large backlog must not immediately undo slow-batch feedback.
            # Use actual worker time; polling delay is independent of batch cost.
            elapsed=sample["elapsed_seconds"]-sample["stage_ms"].get("executor queue",0)/1000
            # Shrinking a sync-dominated batch to singletons would multiply
            # durability barriers. Adjust concurrency instead on this path.
            sync_ms=sum(v for k,v in sample["stage_ms"].items() if k.startswith(("Sync ","Link and sync")))
            if is_analysis(name) and elapsed>.5 and sync_ms<elapsed*500:
                # Aim for bounded subsecond writer turns; larger batches
                # amortise repeated receipt and catalog checks when healthy.
                self.slow_limit[name]=max(1,int(len(batch)*.4/elapsed))
            elif elapsed>1 and sync_ms<elapsed*500:
                self.slow_limit[name]=max(1,int(len(batch)/elapsed))
            elif elapsed<.5 and name in self.slow_limit:
                self.slow_limit[name]=min(32,2*self.slow_limit[name])
            self.completed[name]=self.completed.get(name,0)+len(batch)
            backlog=(len(self.window.analysis) if is_analysis(name) else
                     sum(lane(job)==name.split("-")[0] if name.startswith("study") else lane(job)==name
                         for job,_ in self.window.pending.values()))
            budget.observe(elapsed,len(batch),backlog)
            for job,entry in batch:
                if is_analysis(name):
                    del self.window.analysis[execution.identity(job)]
                    flow_events.tally(self.base,"derived")
                else:
                    if entry.path in deferred:
                        self.window.defer(job)
                    else:
                        self.window.retire(job)
                    self.committed(job)
        groups={}
        occupied={execution.identity(job) for name,(_,items,_) in self.tasks.items()
                  if not is_analysis(name) for job,_ in items}
        self.cooling={k:v for k,v in self.cooling.items() if now<v}
        occupied.update(self.cooling)
        for job,entry in self.window.batch(len(self.window.pending)):
            if execution.identity(job) not in occupied:
                groups.setdefault(lane(job),[]).append((job,entry))
        # Independent, row-locked primary study receipts may use idle
        # projector threads. Scientific work has its own bounded pool.
        # Schedule other lanes first so one busy study queue cannot monopolise
        # every turn. Never resubmit an in-flight receipt, even after SQL commit.
        studies=groups.pop("study",[])
        if studies:
            active=sum(not is_analysis(name) for name in self.tasks)
            ready=sum(name not in self.tasks and now>=self.retry.get(name,0) for name in groups)
            remaining=max(0,self.study_lanes-sum(k.startswith("study") for k in self.tasks))
            available=min(remaining,max(1,4-active-ready))
            names=[name for name in ("study","study-1","study-2","study-3")
                   if name not in self.tasks and now>=self.retry.get(name,0)]
            count=min(available,len(names),(len(studies)+7)//8)
            if count:
                width=(len(studies)+count-1)//count
                for i,name in enumerate(names[:count]):
                    groups[name]=studies[i*width:(i+1)*width]
        def bounded(name,items):
            budget=self.budgets.setdefault(name,meta.ProjectionBudget())
            size=min(budget.select(len(items)),self.slow_limit.get(name,32),ANALYSIS_MAX if is_analysis(name) else 32)
            batch=[]
            payload=0
            for item in items[:size]:
                amount=len(getattr(item[1],"record",None) or b"")
                if batch and payload+amount>16<<20:
                    break
                batch.append(item)
                payload+=amount
            return batch

        def submit(name,batch,pool):
            trace=self.traces[name]=BatchTrace(time.monotonic())
            self.tasks[name]=(pool.submit(_traced,trace,self.work,batch,not is_analysis(name)),batch,trace.started)

        for name,items in groups.items():
            if name not in self.tasks and now>=self.retry.get(name,0):
                submit(name,bounded(name,items),primary)
        # Refill idle scientific lanes without a cohort-wide barrier. The
        # in-flight footprints and every skipped predecessor are ordering
        # barriers; unknown/fallback work may only run in the ordered head.
        chosen=[item for name,(_,batch,_) in self.tasks.items() if is_analysis(name) for item in batch]
        assigned={execution.identity(job) for job,_ in chosen}
        remaining=[item for item in sorted(self.window.analysis.values(),key=lambda item:item[1].finished)
                   if execution.identity(item[0]) not in assigned]
        self.analysis_retry={k:v for k,v in self.analysis_retry.items() if now<v}
        # A retrying predecessor is a barrier, not a candidate for another
        # lane. Stop at the first so no conflicting receipt can overtake it.
        for i,(job,_) in enumerate(remaining):
            if execution.identity(job) in self.analysis_retry:
                remaining=remaining[:i]
                break
        if remaining and not chosen and now>=self.retry.get("analysis",0):
            chosen=bounded("analysis",remaining)
            submit("analysis",chosen,analysis)
            remaining=remaining[len(chosen):]
        if chosen and remaining and now>=self.analysis_cooldown:
            active=sum(is_analysis(name) for name in self.tasks)
            for name in ANALYSIS_LANES:
                if active>=self.analysis_lanes:
                    break
                if name in self.tasks or now<self.retry.get(name,0):
                    continue
                tail=independent_tail(chosen,remaining)
                if len(tail)<4:
                    break
                batch=bounded(name,tail)
                submit(name,batch,analysis)
                active+=1
                chosen=chosen+batch
                identities={execution.identity(job) for job,_ in batch}
                remaining=[item for item in remaining if execution.identity(item[0]) not in identities]
        self.window.inflight=tuple(item for name,(_,batch,_) in self.tasks.items()
                                   if not is_analysis(name) for item in batch)

    def status(self):
        now=time.monotonic()
        return {name:dict(batch_limit=min(self.slow_limit.get(name,32),budget.limit,
                                         ANALYSIS_MAX if is_analysis(name) else 32),
                          active=name in self.tasks,
                          batch=len(self.tasks[name][1]) if name in self.tasks else 0,
                          current=self.traces[name].sample() if name in self.traces else None,
                          last=self.last_batch.get(name),last_conflict=self.last_conflict.get(name),
                          retrying=now<self.retry.get(name,0),committed=self.completed.get(name,0),
                          conflicts=self.conflicts.get(name,0))
                for name,budget in self.budgets.items()}
