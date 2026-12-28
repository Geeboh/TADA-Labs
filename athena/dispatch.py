"""Dispatch structural and timed comparisons from the director's worker pool."""
from contextlib import ExitStack
from queue import SimpleQueue
import json
import shutil
import time

from . import memory_research as memory, next_phase as phase, research_worker, resilience, flow_events
from . import storage_research as storage, timed_studies, work_queue as queue, workspace as w, discovery_frontier


def capacity(base):
    """Budget every potential fresh arm, its scratch space and the reserve."""
    available = memory.memory_headroom()
    if available is None:
        return 0
    return max(0, min((available-memory.RESERVE)//(memory.PROCESS_CAP+memory.MEMORY_BUDGET),
                      (shutil.disk_usage(base).free-memory.RESERVE)//memory.MEMORY_BUDGET))


class SubmissionError(RuntimeError):
    """Drain the pool and recover any claims without a known future."""


class Research(ExitStack):
    # Periodically yield to due latency comparisons even with a deep frontier.
    WAVE = 192

    def __init__(self, base, session):
        super().__init__()
        self.base, self.session = base, session
        self.steps = SimpleQueue()
        self.pending = []
        self.hold = ""
        self.previous = None
        self.lock = None
        self.admitted = self.next_check = 0

    def recover(self, db):
        for job in queue.running(db):
            module = research_worker if job["kind"]=="phase" else timed_studies
            current = job["revision"]==w.ROOT.name
            row = module.recover(self.base,job) if current else None
            self.record(db,job,row,"Interrupted comparison" if current else "Previous runtime retired",
                        retry=current)
        if self.session:
            queue.seed(db)

    def record(self, db, job, row, reason, *, retry=False):
        if row:
            try:
                outcome = queue.outcome if job["kind"]=="phase" else timed_studies.outcome
                values,reason,children = outcome(job,row)
            except (KeyError,TypeError,ValueError,OverflowError,RuntimeError):
                reason = "Incomplete or inconsistent comparison"
                # A recorded timed attempt has already advanced its own rotation.
                if job["kind"]!="phase":
                    retry = False
            else:
                return queue.finish(db,job,values,reason,children,row["id"],evidence=row)
        return queue.finish(db,job,None,reason,[],failed=True,retry=retry)

    def complete(self, db, job, future):
        if job["kind"]!="phase":
            self.next_check = 0
        error = future.exception()
        # Keep private exception details out of the network-facing ledger.
        # A fast comparison can run all four arms between ledger flushes.
        self._collect_steps()
        state = self.record(db,job,None if error else future.result(),
                            "Worker failed · "+type(error).__name__ if error else "Comparison interrupted or deferred",
                            retry=True)
        flow_events.emit(self.base,"retry" if state=="queued" else state,job)

    def _collect_steps(self):
        while not self.steps.empty():
            step, job = self.steps.get()
            self.pending.append((step,job["id"],job["stamp"]))
            flow_events.emit(self.base,"step",job,step=step)

    def flush(self, db, running):
        if not self.session:
            return
        if self.lock and not any("kind" in job for job in running.values()):
            self.close()
            self.lock = None
        self._collect_steps()
        if self.pending or self.hold != self.previous:
            queue.progress(db,self.pending,self.hold)
            self.pending.clear()
            self.previous = self.hold

    def _acquire(self):
        if self.lock is None:
            try:
                self.enter_context(w.exclusive(self.base,"next-phase-research"))
                self.lock = self.enter_context(w.exclusive(self.base,"qualification-study"))
            except (OSError,RuntimeError):
                self.close()
                self.hold = "Waiting for the existing study or qualification run to finish"
                return False
        return True

    def _submit(self, workers, running, jobs):
        try:
            self._start(workers,running,jobs)
        except Exception as exc:
            raise SubmissionError("Claimed research batch could not start") from exc

    def _start(self, workers, running, jobs):
        for job in jobs:
            def progress(step, job=job):
                self.steps.put((step,job))
            args = (self.base,job,self.lock,progress)
            if job["kind"]=="phase":
                future = workers.submit(research_worker.perform,*args)
                self.admitted += 1
            else:
                future = workers.submit(timed_studies.perform,*args,self.session)
                self.admitted = 0
            running[future] = job
            flow_events.emit(self.base,"start",job)

    def fill(self, db, workers, running, slots, *, share=False):
        if not self.session:
            return
        active = [j for j in running.values() if "kind" in j]
        free = slots-sum(j["cost"] for j in running.values())
        if any(j["kind"]!="phase" for j in active):
            self.hold = "Timing comparison in progress. Other lab trials can continue."
            return
        if share:
            # Give normal trials a turn first once research holds half the pool.
            free = min(free, max(1,slots//2)-len(active))
        if free<=0:
            if not share:
                self.hold = ""
            return
        if not phase.q.live(self.base,self.session):
            self.hold = "Waiting for the managed session and update check"
            return
        now = time.monotonic()
        if now>=self.next_check:
            self.next_check = now+15
            queue.refresh(db)
            try:
                timed_studies.enqueue(db,self.base)
            except (OSError,ValueError,TypeError,KeyError,RuntimeError) as exc:
                resilience.incident(self.base,"Timing agenda",exc)
        pins = {k:phase.pin(self.base,k) for k in ("LAB-004","LAB-005")}
        # Replenish before dispatch, including when all original topics have
        # exhausted their finite parameter grids. Scale with usable capacity.
        discovery_frontier.refill(db,slots,pins)
        pending = dict(db.execute("""SELECT kind,count(*) FROM research_jobs WHERE
                        revision=? AND state='queued' GROUP BY kind""",(w.ROOT.name,)))
        if not pending:
            self.hold = "" if active else "Current comparisons complete. Awaiting new questions or scheduled rechecks."
            return
        allowed = min(free,capacity(self.base)-len(active))
        if allowed<=0:
            self.hold = "Waiting for known memory and scratch space above the reserve"
            return
        if not self._acquire():
            return
        self.hold = ""
        timed = [kind for kind in timed_studies.KINDS if pending.get(kind)]
        if pending.get("phase") and (not timed or self.admitted < self.WAVE):
            jobs = queue.claim(db,allowed,pins)
            if jobs:
                self._submit(workers,running,jobs)
                return
            blocked = []
            if db.execute("SELECT paused FROM labs WHERE lab='FRA-01'").fetchone()[0]:
                blocked.append("FRA-01 is paused")
            for owner,pin in pins.items():
                if not pin and db.execute("""SELECT 1 FROM research_jobs WHERE revision=? AND
                        state='queued' AND owner=? LIMIT 1""",(w.ROOT.name,owner)).fetchone():
                    blocked.append(owner+" needs a verified worktree")
            self.hold = " · ".join(blocked)
        if active:
            if timed:
                self.hold = "Finishing active comparisons before an isolated timing study"
            return
        for kind in timed:
            if kind=="storage":
                row = db.execute("""SELECT recipe FROM research_jobs WHERE revision=?
                          AND state='queued' AND kind='storage'""",(w.ROOT.name,)).fetchone()
                try:
                    storage.sprint_resources(self.base,smaller=json.loads(row[0])["mode"]=="daily")
                except (OSError,RuntimeError,ValueError):
                    self.hold = "Timing study awaiting memory and disk-backed scratch space"
                    continue
            jobs = queue.claim(db,1,{},kind=kind)
            if jobs:
                self._submit(workers,running,jobs)
                return
        self.admitted = 0
