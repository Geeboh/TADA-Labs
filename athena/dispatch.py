"""Dispatch structural and timed comparisons from the director's worker pool."""
from contextlib import ExitStack, closing
from queue import SimpleQueue
from threading import Event
import json
import math
import shutil
import time

from . import execution
from . import memory_research as memory, next_phase as phase, research_worker, resilience, flow_events, result_journal, instrument
from . import storage_research as storage, timed_studies, work_queue as queue, workspace as w, discovery_frontier, meta, reflection, trial_review


def capacity(base,review_slots=0,*,envelope=False):
    """Budget every potential fresh arm, its scratch space and the reserve."""
    available = memory.memory_headroom()
    if available is None:
        return (0,0,False) if envelope else 0
    disk=(shutil.disk_usage(base).free-memory.RESERVE)//memory.MEMORY_BUDGET
    unit=memory.PROCESS_CAP+memory.MEMORY_BUDGET
    with_reviews=max(0,min((available-memory.RESERVE-review_slots*trial_review.PROCESS_CAP)//unit,disk))
    without_reviews=max(0,min((available-memory.RESERVE)//unit,disk))
    return (with_reviews,without_reviews,disk>=1) if envelope else with_reviews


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
        self.display_steps = {}
        self.hold = ""
        self.previous = None
        self.lock = None
        self.admitted = self.next_check = 0
        self.throughput = meta.Throughput()
        self.pins = {}
        self.resource_slots = None
        self.next_sample = 0
        self.low_since = None
        self.unexplained_since = None
        self.alerted = False
        self.admission_observed = False
        self.storage_deferred = False
        self.next_storage_probe = 0
        self.review_drain = False
        self.review_reclaim = False
        self.journal = None
        self.last_sample_at = None
        self.projection = None
        self.native_projector = None
        self.maintenance_pool = None
        self.refill_task = None
        self.refill_seconds = 0.0
        self.refill_added = 0
        self.refill_turns = 0
        self.refill_rate = 0.0
        self.refill_rate_at = time.monotonic()
        self.recovery_pending = True
        self.next_reservoir_probe = 0
        self.reservoir_queued = None
        self.reservoir_watermark = 0
        self.history_task = None
        self.history_census = Event()
        self.history_turns = 0
        self.history_sample = None
        self.next_history = 0
        self.publication_active = False
        self.tuning = {}

    def recover(self, db):
        for job in queue.running(db):
            module = research_worker if job["kind"]=="phase" else timed_studies
            current = job["revision"]==w.ROOT.name
            row = module.recover(self.base,job) if current else None
            self.record(db,job,row,"Interrupted comparison" if current else "Previous runtime retired",
                        retry=current)
        if self.session:
            queue.seed(db)
            self.alerted = bool(db.execute("""SELECT 1 FROM lessons WHERE lab='Research admission'
                        AND kind='Throughput starvation' AND status='open' LIMIT 1""").fetchone())
            saved = db.execute("SELECT sample FROM research_supervision WHERE revision=?",(w.ROOT.name,)).fetchone()
            if saved:
                # No elapsed credit accrues across downtime. The persisted
                # sample is advisory and can never authorize a worker.
                try:
                    credit = float(json.loads(saved[0])["timing_credit_seconds"])
                    if 0 <= credit < float("inf"):
                        self.throughput.credit = credit
                except (ValueError,TypeError,KeyError):
                    pass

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
            self.throughput.finish_timing(time.monotonic())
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
            self.display_steps[job["id"],job["stamp"]]=step
            flow_events.emit(self.base,"step",job,step=step)

    @instrument.measured("Study result collection")
    def flush(self, db, running):
        if not self.session:
            return
        self.throughput.observe(time.monotonic(), any(j.get("kind")=="phase" for j in running.values()))
        if self.lock and not any("kind" in job for job in running.values()):
            self.close()
            self.lock = None
        self._collect_steps()
        if self.journal and self.pending:
            # Every transition has been emitted. Do not contend for a claim
            # already handed to the durable result projector.
            active={(j["id"],j["stamp"]) for j in running.values() if "kind" in j}
            self.pending[:]=[item for item in self.pending if item[1:] in active]
        active_steps={(j["id"],j.get("stamp")) for j in running.values() if "kind" in j}
        self.display_steps={key:value for key,value in self.display_steps.items() if key in active_steps}
        now = time.monotonic()
        sample = None
        if now >= self.next_sample:
            finished=[(f,j) for f,j in running.items() if f.done()]
            done_set={f for f,_ in finished}
            executing=[j for f,j in running.items() if f not in done_set]
            observed_at=time.time()
            roster=flow_events.execution_sample(self.base,executing,self.display_steps)
            if getattr(self,"operations",None) is not None:
                self.operations.publish({"execution":roster})
            cfg = db.execute("SELECT mode,slots FROM director").fetchone()
            used=sum(j["cost"] for j in executing)
            nontechnical=sum(j["cost"] for j in executing if "kind" not in j)
            phase_eligible = queue.eligible_phase(db,self.pins)
            queued = db.execute("SELECT count(*) FROM research_jobs WHERE revision=? AND state='queued'",
                                (w.ROOT.name,)).fetchone()[0]
            low = cfg["mode"]=="running" and queued and used < cfg["slots"] and phase_eligible
            self.low_since = (self.low_since if self.low_since is not None else now) if low else None
            window=getattr(db,"execution_window",None)
            projected_wait=list(window.pending.values()) if window is not None else []
            pending_slots=sum(j["cost"] for j,_ in projected_wait)+sum(j["cost"] for _,j in finished)
            analysis_wait=list(window.analysis.values()) if window is not None else []
            receipts=[entry for _,entry in projected_wait]
            waiting_ids=[("META-REVIEW:"+j["id"] if j.get("review_task") else j["id"])
                         for j in [j for j,_ in projected_wait]+[j for _,j in finished]]
            headroom=execution.remaining(db,cfg["slots"]) if window is not None else cfg["slots"]-used
            backlog_full=window is not None and headroom==0
            hold="Durable receipt backlog at safety bound; projecting before further admission" if backlog_full else self.hold
            if backlog_full and window.split_budget:
                total=sum(j["cost"] for j in running.values())+sum(j["cost"] for j,_ in projected_wait+analysis_wait)
                hold=("Combined durable safety bound; awaiting projection or derivation"
                      if total>=3*cfg["slots"] else "Primary receipt pacing bound; awaiting projection")
            elif backlog_full and self.tuning.get("level"):
                hold="META pacing new work while durable results drain"
            sample = dict(execution=roster,
                          receipt_pipeline=bool(self.journal), deferred_derivation=bool(self.native_projector),
                          tuning=self.tuning,native_inbox=self.journal.direct_status() if self.journal else None,
                          projection_batch_limit=self.projection.limit if self.projection and not self.native_projector else None,
                          projection_lanes=self.native_projector.status() if self.native_projector else {},
                          oldest_commit_wait_seconds=round(max((now-r.finished for r in receipts),default=0),3),
                          time=observed_at,used=used,slots=cfg["slots"],queued=queued,
                          worker_slots=used, worker_count=len(executing),
                          worker_ids=[("META-REVIEW:"+j["id"] if j.get("review_task") else j["id"]) for j in executing],
                          awaiting_commit_slots=pending_slots, awaiting_commit_ids=waiting_ids,
                          durable_claim_slots=sum(j["cost"] for j in running.values())+sum(j["cost"] for j,_ in projected_wait)+sum(j["cost"] for j,_ in analysis_wait),
                          projection_receipts=len(receipts), analysis_receipts=len(analysis_wait),
                          analysis_slots=sum(j["cost"] for j,_ in analysis_wait),
                          review_backlog_headroom=window.review_headroom if window is not None else 0,
                          oldest_analysis_wait_seconds=round(max((now-r.finished for _,r in analysis_wait),default=0),3),
                          backlog_capacity=3*cfg["slots"] if window is not None else cfg["slots"],
                          split_budget=bool(window and window.split_budget),
                          primary_claim_slots=sum(j["cost"] for j in running.values())+sum(j["cost"] for j,_ in projected_wait),
                          primary_claim_limit=getattr(window,"soft_limit",3*cfg["slots"]) if window is not None else cfg["slots"],
                          durable_admission_headroom=headroom,
                          sample_interval_seconds=round(now-self.last_sample_at,3) if self.last_sample_at is not None else None,
                          phase_eligible=phase_eligible, resource_slots=self.resource_slots,
                          review_slots=sum(j["cost"] for j in executing if j.get("review_task")), nontechnical_slots=nontechnical,
                          pinned=sorted(k for k,v in self.pins.items() if v),
                          timing_credit_seconds=round(self.throughput.credit,1),
                          idle_with_eligible_seconds=round(now-self.low_since,1) if low else 0,
                          hold=hold, storage_timing_deferred=self.storage_deferred,
                          reservoir_queued=self.reservoir_queued,reservoir_watermark=self.reservoir_watermark,
                          refill_seconds=round(self.refill_seconds,3),refill_added=self.refill_added,
                          refill_active=self.refill_task is not None,history_active=self.history_task is not None,
                          refill_rate=round(self.refill_rate,2),recovery_pending=self.recovery_pending)
            unexplained = low and not hold and self.resource_slots is not None and self.resource_slots >= cfg["slots"]-nontechnical
            self.unexplained_since = (self.unexplained_since if self.unexplained_since is not None else now) if unexplained else None
            if cfg["mode"]!="running":
                self.admission_observed = False
            if (cfg["mode"]=="running" and not unexplained and self.alerted
                    and (self.admission_observed or used>=cfg["slots"])):
                # A pause alone is not recovery. End the unexplained incident
                # only on a running observation with full/no eligible work
                # or a reported admission constraint.
                with db:
                    db.execute("""UPDATE lessons SET status='recovered',resolved=?
                        WHERE lab='Research admission' AND kind='Throughput starvation' AND status='open'""",
                               (time.time(),))
                self.alerted = False
            if unexplained and now-self.unexplained_since >= 30 and not self.alerted:
                with db:
                    reflection.operational(db,"Research admission","Sustained free slots with queue-eligible technical work and no reported hold. Inspect dispatch and result commit latency.",kind="Throughput starvation")
                self.alerted = True
            sample["unexplained_seconds"] = round(now-self.unexplained_since,1) if unexplained else 0
            self.last_sample_at = now
            self.next_sample = now+5
        if self.pending or self.hold != self.previous or sample is not None:
            queue.progress(db,self.pending,self.hold,sample=sample)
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
                future = (workers.submit(result_journal.perform_study,self.journal,"phase",*args,self.session)
                          if self.journal else workers.submit(research_worker.perform,*args))
                self.admitted += 1
            else:
                future = (workers.submit(result_journal.perform_study,self.journal,job["kind"],*args,self.session)
                          if self.journal else workers.submit(timed_studies.perform,*args,self.session))
                self.admitted = 0
                self.throughput.start_timing(time.monotonic())
            running[future] = job
            self.throughput.observe(time.monotonic(), any(j.get("kind")=="phase" for j in running.values()))
            flow_events.emit(self.base,"start",job)

    def _storage_ready(self, db, now, *, force=False):
        """After an idle resource refusal, wait for a measured safe envelope.

        A previously untested timing request may drain once, since the active
        cohort itself consumes resources. Once refused while drained, do not
        repeatedly drain the cohort until the conservative check succeeds.
        """
        if not force and now < self.next_storage_probe:
            return not self.storage_deferred
        self.next_storage_probe = now+5
        row = db.execute("""SELECT recipe FROM research_jobs WHERE revision=?
               AND state='queued' AND kind='storage' ORDER BY rowid LIMIT 1""",(w.ROOT.name,)).fetchone()
        if not row:
            self.storage_deferred = False
            return False
        try:
            storage.sprint_resources(self.base,smaller=json.loads(row[0])["mode"]=="daily")
        except (OSError,RuntimeError,ValueError):
            self.storage_deferred = True
            return False
        self.storage_deferred = False
        return True

    @instrument.measured("Discovery reservoir refill")
    def refill(self,slots,pins,watermark=None):
        from . import ledger
        began=time.monotonic()
        state={"pending":self.recovery_pending}
        with closing(ledger.connect(self.base,timeout=.15)) as db:
            db.admission_seconds=.15
            target=None if watermark is None else min(8*slots,max(4*slots,watermark+slots))
            native=getattr(db,"concurrent",False)
            chunk=2*slots
            prepared=None
            if native:
                # Bound preparation and authoritative queue depth separately.
                # At high observed consumption replenish more than two waves;
                # smaller turns remain cheap when the frontier is slow.
                chunk=min(4*slots,max(chunk,int(self.refill_rate/60*(2+self.refill_seconds))))
                if not self.recovery_pending:
                    start=time.perf_counter()
                    prepared=discovery_frontier.prepare_grammar(db,min(chunk,256))
                    instrument.emit_stage("Reservoir speculative grammar",time.perf_counter()-start)
            added=discovery_frontier.refill(db,slots,pins,history=False,
                    watermark=watermark,chunk=chunk,target_hint=target,
                    recover=self.recovery_pending,recovery_state=state,prepared=prepared)
        return added or 0,time.monotonic()-began,state["pending"]

    def collect_refill(self):
        if self.refill_task is not None and self.refill_task.done():
            task,self.refill_task=self.refill_task,None
            try:
                result=task.result()
                if result is None:
                    # A cancelled/deferred refill has no measured result.
                    # Allow the next history turn and retry without inventing elapsed work.
                    self.refill_turns+=1
                    self.refill_added=0
                    return
                added,elapsed=result[:2]
                if len(result)>2:
                    self.recovery_pending=result[2]
                self.refill_added=added
                self.refill_turns+=1
                # A decaying high-water estimate prevents a single fast batch
                # from immediately erasing observed slow replenishment.
                self.refill_seconds=max(elapsed,.8*self.refill_seconds)
            except Exception as exc:
                self.refill_turns+=1
                self.refill_added=0
                resilience.diagnostic(self.base,"Discovery reservoir",exc)

    def reservoir_threshold(self,slots):
        now=time.monotonic()
        rate=max(0,self.tuning.get("projection_per_min",0))
        self.refill_rate=max(rate,self.refill_rate*math.exp(-max(0,now-self.refill_rate_at)/30))
        self.refill_rate_at=now
        rate=self.refill_rate
        predicted=int(rate/60*(10+2*self.refill_seconds))
        # Leave room below the throughput-sensitive target for a useful slice.
        target=min(8*slots,max(4*slots,int(rate)+slots))
        return min(target-slots,max(2*slots,slots+predicted))

    def history_writer_pending(self):
        return self.history_task is not None and not self.history_census.is_set()

    def maybe_refill(self,slots,pins,timing_due=False):
        if (self.maintenance_pool is None or self.refill_task is not None or self.history_writer_pending()
                or self.review_drain or timing_due or self.reservoir_queued is None
                or self.reservoir_queued>=self.reservoir_watermark):
            return
        if (self.history_task is None and (self.refill_turns>=4 or (self.refill_turns and not self.refill_added))
                and time.monotonic()>=self.next_history):
            return  # Allow the due bounded historical-learning turn.
        self.refill_task=self.maintenance_pool.submit(self.refill,slots,pins,self.reservoir_watermark)

    def reservoir_tick(self,db,running,slots):
        """Maintain ready work even when every execution slot is occupied."""
        self.collect_refill()
        now=time.monotonic()
        if (not self.session or self.maintenance_pool is None or self.refill_task is not None
                or self.history_writer_pending() or self.review_drain
                or any(j.get("kind") in ("storage","memory") for j in running.values())
                or now<self.next_reservoir_probe):
            return
        self.next_reservoir_probe=now+1
        if not phase.q.live(self.base,self.session):
            return
        pins={k:phase.pin(self.base,k) for k in ("LAB-004","LAB-005")}
        self.reservoir_queued=queue.eligible_count(db,pins)
        self.reservoir_watermark=self.reservoir_threshold(slots)
        if self.reservoir_queued>=self.reservoir_watermark:
            return
        pending=dict(db.execute("""SELECT kind,count(*) FROM research_jobs
            WHERE revision=? AND state='queued' GROUP BY kind""",(w.ROOT.name,)))
        timing_waiting=bool(pending.get("memory") or (pending.get("storage") and
            (not self.storage_deferred or self._storage_ready(db,now))))
        self.maybe_refill(slots,pins,timing_waiting and self.throughput.timing_due(
            self.admitted,self.WAVE,bool(self.reservoir_queued)))

    @instrument.measured("Historical learning scheduler")
    def learn_history(self, learning_budget=16, *, census_only=False):
        from . import ledger
        with closing(ledger.connect(self.base,timeout=.15)) as db:
            db.admission_seconds=.15
            native=getattr(db,"concurrent",False)
            discovery_frontier.history_step(db)
        # Refill may overlap the PostgreSQL census only after the frontier
        # transaction closes, and only on census/forecast-only turns.
        # Larger turns may nominate new work, and retain writer exclusion.
        # SQLite keeps its single-writer exclusion on every turn.
        if native and (learning_budget<=16 or census_only):
            self.history_census.set()
        from . import knowledge_learning
        if census_only:
            return knowledge_learning.step(self.base,learning_budget,census_only=True)
        return knowledge_learning.step(self.base,learning_budget)

    def history_tick(self,pool,mode,running,slots=64,debt=0):
        self.collect_refill()
        if self.history_task is not None and self.history_task.done():
            task,self.history_task=self.history_task,None
            try:
                self.history_sample=task.result()
            except Exception as exc:
                self.history_sample=None
                resilience.diagnostic(self.base,"Historical scientific learning",exc)
        if (mode!="running" or self.history_task is not None or self.refill_task is not None
                or self.review_drain or any(j.get("kind") in ("storage","memory") for j in running.values())
                or (self.reservoir_queued is not None and self.reservoir_queued<self.reservoir_watermark
                    and self.refill_turns<4 and (self.refill_turns==0 or self.refill_added>0))
                or time.monotonic()<self.next_history):
            return
        # Historical work uses its own executor; keep the bounded pacing to
        # avoid contention with the transactional scientific writer.
        self.next_history=time.monotonic()+5*(1+max(self.tuning.get("level",0),min(4,debt//max(1,slots))))
        from . import knowledge_learning
        self.refill_turns=0
        self.history_census.clear()
        limit=knowledge_learning.budget(slots,sum(j.get("cost",1) for j in running.values()),debt,
                                        self.history_sample,self.tuning.get("level",0))
        # Keep a nomination turn in every four eligible native rounds.
        # Other turns have no scientific write after frontier maintenance,
        # so a larger read-only census need not suspend replenishment.
        if self.native_projector is not None and not debt:
            self.history_turns+=1
            self.history_task=pool.submit(self.learn_history,limit,census_only=self.history_turns%4!=0)
        else:
            self.history_task=pool.submit(self.learn_history,limit)

    @instrument.measured("Research admission")
    def fill(self, db, workers, running, slots, *, share=False):
        if not share:
            self.review_reclaim = False
        if not self.session:
            return
        if self.journal and not result_journal.admission_ready(self.base):
            self.hold="Result journal disk reserve: waiting for free space"
            return
        active = [j for j in running.values() if "kind" in j]
        review_active = any(j.get("review_task") for j in running.values())
        free = slots-sum(j["cost"] for j in running.values())
        if any(j["kind"]!="phase" for j in active):
            self.admission_observed = True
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
            self.admission_observed = True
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
        self.pins = pins
        # Replenish before dispatch, including when all original topics have
        # exhausted their finite parameter grids. Scale with usable capacity.
        # Avoid a write transaction just to discover a healthy reservoir.
        # The refill itself rechecks its threshold and the current control mode.
        queued_phase = queue.eligible_count(db,pins)
        self.reservoir_queued=queued_phase
        self.reservoir_watermark=self.reservoir_threshold(slots)
        self.collect_refill()
        if queued_phase < 2*slots and self.maintenance_pool is None:
            discovery_frontier.refill(db,slots,pins,history=False)
        pending = dict(db.execute("""SELECT kind,count(*) FROM research_jobs WHERE
                        revision=? AND state='queued' GROUP BY kind""",(w.ROOT.name,)))
        # Never replenish indefinitely in front of a due timing request.
        # A previously refused storage request only wins when its envelope
        # becomes available again; otherwise structural work may continue.
        timing_waiting=bool(self.maintenance_pool is not None and (pending.get("memory") or (pending.get("storage") and
            (not self.storage_deferred or self._storage_ready(db,now)))))
        timing_due=timing_waiting and self.throughput.timing_due(self.admitted,self.WAVE,bool(queued_phase))
        self.maybe_refill(slots,pins,timing_due)
        if not pending:
            self.review_drain=False
            if self.refill_task is not None:
                self.hold="Discovery reservoir replenishing in background"
                return
            self.admission_observed = True
            self.hold = "" if active else "Current comparisons complete. Awaiting new questions or scheduled rechecks."
            return
        self.resource_slots, without_reviews, scratch_ready = capacity(self.base,trial_review.occupied(db),envelope=True)
        if self.journal:
            disk=max(0,(shutil.disk_usage(self.base).free-result_journal.RESERVE-result_journal.MAX_RECORD)//memory.MEMORY_BUDGET)
            self.resource_slots=min(self.resource_slots,disk)
            without_reviews=min(without_reviews,disk)
            scratch_ready=scratch_ready and disk>0
        self.admission_observed = True
        allowed = min(free,self.resource_slots-len(active))
        # Reviews may have reserved RAM that an eligible scientific cohort
        # needs now. Do not refill borrowed review slots until it can admit.
        # A disk-only ceiling is not a reason to prevent memory-only reviews.
        if review_active and allowed<free and queue.eligible_phase(db,pins):
            self.review_reclaim = (without_reviews>self.resource_slots or
                (self.resource_slots==0 and scratch_ready))
            # Even the no-latent-reservation estimate includes resident review
            # RSS. If both memory floors are zero but scratch is sufficient,
            # let reviews drain before asking science to retry.
        if allowed<=0:
            timing_waiting = pending.get("memory") or (pending.get("storage") and not self.storage_deferred)
            self.review_drain = bool(review_active and timing_waiting and
                self.throughput.timing_due(self.admitted,self.WAVE,queue.eligible_phase(db,pins)))
            self.hold = "Waiting for known memory and scratch space above the reserve"
            return
        if not self._acquire():
            self.review_reclaim = True
            return
        self.hold = ""
        timed = [row[0] for row in db.execute("""SELECT kind FROM research_jobs
            WHERE revision=? AND state='queued' AND kind IN ('storage','memory')
            GROUP BY kind ORDER BY min(rowid)""",(w.ROOT.name,))]
        eligible = queue.eligible_phase(db,pins)
        if "storage" in timed and self.storage_deferred and (active or review_active) and not self._storage_ready(db,now):
            timed.remove("storage")
        if eligible and (not timed or not self.throughput.timing_due(self.admitted,self.WAVE,eligible)):
            self.review_drain = False
            jobs = queue.claim(db,allowed,pins)
            if jobs:
                if allowed < free:
                    self.hold = "Technical resource ceiling: known memory and scratch space above the reserve"
                self._submit(workers,running,jobs)
                return
        if pending.get("phase") and not eligible:
            blocked = []
            if db.execute("SELECT paused FROM labs WHERE lab='FRA-01'").fetchone()[0]:
                blocked.append("FRA-01 is paused")
            for owner,pin in pins.items():
                if not pin and db.execute("""SELECT 1 FROM research_jobs WHERE revision=? AND
                        state='queued' AND owner=? LIMIT 1""",(w.ROOT.name,owner)).fetchone():
                    blocked.append(owner+" needs a verified worktree")
            self.hold = " · ".join(blocked)
        window=getattr(db,"execution_window",None)
        if timed and self.publication_active:
            self.review_drain=True
            self.hold="Timing isolation: waiting for public edition to finish"
            return
        if timed and (self.refill_task is not None or self.history_task is not None or (window is not None and (window.pending or window.analysis))):
            self.review_drain=True
            self.hold="Timing isolation: draining durable receipts before timing"
            return
        if active or (review_active and timed):
            self.review_drain = bool(timed)
            if timed:
                self.hold = "Finishing active comparisons and META reviews before an isolated timing study"
            return
        self.review_drain = False
        for kind in timed:
            if kind=="storage" and not self._storage_ready(db,now,force=True):
                self.hold = "Timing study awaiting memory and disk-backed scratch space"
                continue
            jobs = queue.claim(db,1,{},kind=kind)
            if jobs:
                self.hold = "Timing comparison in progress. Other lab trials can continue."
                self._submit(workers,running,jobs)
                return
        self.admitted = 0
        if eligible:
            # A due but resource-deferred timing request must not waste this
            # entire dispatch turn or repeatedly drain the technical pool.
            jobs = queue.claim(db,allowed,pins)
            if jobs:
                self.hold = "" if allowed==free else "Technical resource ceiling: known memory and scratch space above the reserve"
                self._submit(workers,running,jobs)
