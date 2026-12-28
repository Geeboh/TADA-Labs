"""Native projection lanes. The director alone owns the in-memory window."""
from contextlib import closing
from hashlib import sha256
import sqlite3
import time
import threading

from . import execution, frontier, ledger, meta, resilience, result_journal, instrument


def lane(job):
    if job.get("review_task"):
        return "review-"+str(sha256(job["id"].encode()).digest()[0]%2)
    if "kind" in job:
        return "study" if job["kind"]=="phase" else "special"
    return "special" if job["number"]>frontier.OFFSET else "trial"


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

    def connect(self):
        began=time.monotonic()
        db=ledger.connect(self.base,timeout=1)
        db.admission_seconds=1
        instrument.emit("Projection connection setup",time.monotonic()-began)
        return db

    @staticmethod
    def verify_session(db):
        # Reuse only the connection, not a transaction or unchecked catalog.
        # The connection retains both local and server authority locks.
        began=time.monotonic()
        if db.in_transaction:
            raise ValueError("Projection session retained a transaction")
        current=db.raw.execute("SELECT source_sha256,contract_sha256,catalog_sha256,authority_id FROM athena_native_manifest").fetchall()
        if current!=[(db.source_sha256,db.contract_sha256,db.catalog_sha256,db.authority_id)]:
            raise ValueError("Native projection manifest changed")
        if db.raw.execute("SHOW fsync").fetchone()[0]!="on" or db.raw.execute("SHOW synchronous_commit").fetchone()[0]!="on":
            raise ValueError("Native durability setting changed")
        db.verify_contract()
        instrument.emit("Projection session verification",time.monotonic()-began)

    def work(self,batch,defer):
        entries=[entry for _,entry in batch]
        if not self.reuse:
            with closing(self.connect()) as db:
                return result_journal.project_many(self.journal,db,entries,self.engine,defer_analysis=defer)
        key=threading.get_ident()
        db=self.sessions.get(key)
        try:
            if db is None:
                db=self.sessions[key]=self.connect()
            else:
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
                continue
            del self.tasks[name]
            budget=self.budgets[name]
            try:
                deferred=future.result()
            except sqlite3.OperationalError as exc:
                if not resilience.busy(exc):
                    raise
                self.conflicts[name]=self.conflicts.get(name,0)+1
                budget.observe(now-began,0)
                self.retry[name]=now+.1
                if now>=self.last_fault.get(name,0):
                    resilience.diagnostic(self.base,"Result projection "+name,exc)
                    self.last_fault[name]=now+30
                continue
            self.completed[name]=self.completed.get(name,0)+len(batch)
            backlog=(len(self.window.analysis) if name=="analysis" else
                     sum(lane(job)==name for job,_ in self.window.pending.values()))
            budget.observe(now-began,len(batch),backlog)
            for job,entry in batch:
                if name=="analysis":
                    del self.window.analysis[execution.identity(job)]
                else:
                    if entry.path in deferred:
                        self.window.defer(job)
                    else:
                        self.window.retire(job)
                    self.committed(job)
        groups={}
        for job,entry in self.window.batch(len(self.window.pending)):
            groups.setdefault(lane(job),[]).append((job,entry))
        # Only one scientific derivation writer: shared scientific state is
        # deliberately not sharded and must remain transactionally consistent.
        if self.window.analysis:
            groups["analysis"]=sorted(self.window.analysis.values(),key=lambda item:item[1].finished)
        for name,items in groups.items():
            if name in self.tasks or now<self.retry.get(name,0):
                continue
            budget=self.budgets.setdefault(name,meta.ProjectionBudget())
            size=min(4,budget.select(len(items))) if name=="analysis" else budget.select(len(items))
            batch=items[:size]
            pool=analysis if name=="analysis" else primary
            self.tasks[name]=(pool.submit(self.work,batch,name!="analysis"),batch,now)
        self.window.inflight=tuple(item for name,(_,batch,_) in self.tasks.items()
                                   if name!="analysis" for item in batch)

    def status(self):
        now=time.monotonic()
        return {name:dict(batch_limit=min(4,budget.limit) if name=="analysis" else budget.limit,active=name in self.tasks,
                          retrying=now<self.retry.get(name,0),committed=self.completed.get(name,0),
                          conflicts=self.conflicts.get(name,0))
                for name,budget in self.budgets.items()}
