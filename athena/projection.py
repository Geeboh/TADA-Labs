"""Native projection lanes. The director alone owns the in-memory window."""
from contextlib import closing
from hashlib import sha256
import sqlite3
import time

from . import execution, frontier, ledger, meta, resilience, result_journal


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

    def work(self,batch,defer):
        with closing(ledger.connect(self.base,timeout=1)) as db:
            db.admission_seconds=1
            return result_journal.project_many(self.journal,db,[entry for _,entry in batch],
                                               self.engine,defer_analysis=defer)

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
