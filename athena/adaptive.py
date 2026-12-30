"""ATHENA-META feedback for the director's existing execution window.

Observe in memory first. A single background reader samples slow periods.
Its observations are advisory. No persisted sample can control a later run.
"""
from contextlib import closing, contextmanager
import json
import os
import stat
import threading
import time

from . import diagnose, ledger, maintenance, projection

FILE="meta-slowdowns.json"
RETAIN=36
CAUSES=("observing","recovering","storage pressure","evidence I/O","database contention",
        "scientific derivation","executor queue","projection","admission delay","CPU pressure",
        "memory pressure","database I/O","director delay","native receipt intake","operational pressure")
IO_STAGES=("Check journal segments","Verify journal evidence","Link and sync evidence archive",
           "Retire committed journal segments","Sync archive partitions","Sync archive root",
           "Sync journal partitions","Verify archived objects")
FIELDS=("operational_pressure","at","oldest_seconds","pending","derivations","conflicts","committed","derived","stage_seconds",
        "blocked_sessions","database_io","active_sessions","slots","limit","study_lanes","analysis_lanes","analysis_active_lanes","analysis_new_conflicts","level",
        "primary_oldest_seconds","analysis_oldest_seconds","primary_pending_slots","analysis_pending_slots",
        "primary_limit","absolute_limit","projection_per_min","derivation_per_min","inbox_per_min",
        "memory_headroom_bytes","cgroup_mount_memory_limit_bytes","cgroup_mount_memory_current_bytes","cgroup_mount_cpu_limit",
        "io_full_avg10_pct","io_some_avg10_pct","cpu_some_avg10_pct","cpu_full_avg10_pct",
        "memory_some_avg10_pct","memory_full_avg10_pct","runtime_free_bytes","available_memory_bytes",
        "waits_unavailable","director_seconds","eligible_seconds","inbox_pending","inbox_committed","inbox_fallback","inbox_failed",
        "db_xact_commit","db_xact_rollback","db_blks_read","db_blks_hit","db_temp_files","db_temp_bytes",
        "db_deadlocks","db_blk_read_time","db_blk_write_time","db_reset_epoch",
        "cluster_wal_records","cluster_wal_fpi","cluster_wal_bytes","cluster_wal_buffers_full","cluster_wal_reset_epoch",
        "cluster_checkpoint_num_timed","cluster_checkpoint_num_requested","cluster_checkpoint_write_time",
        "cluster_checkpoint_sync_time","cluster_checkpoint_buffers_written","cluster_checkpoint_reset_epoch",
        "research_jobs_seq_tup_read","projected_receipts_seq_tup_read","meta_trial_reviews_seq_tup_read",
        "discovery_leads_seq_tup_read","discovery_measurements_seq_tup_read",
        "discovery_merit_seq_tup_read","discovery_merit_sources_seq_tup_read",
        "athena_perf_lead_parent_idx_scan","athena_perf_rank_group_idx_scan","athena_perf_recoverable_idx_tup_read",
        "athena_perf_merit_score_idx_scan","athena_perf_analysis_pending_idx_scan","athena_perf_discovery_recent_idx_scan","athena_perf_review_recent_idx_scan")


def _public(item):
    if not isinstance(item,dict):
        return {}
    row=diagnose._metrics(item,FIELDS)
    for key,allowed in (("cause",CAUSES),("lane",diagnose._LANES),("stage",diagnose._STAGES),("analysis_reason",("contention","primary pressure","host pressure","scientific debt","idle","observing","operational pressure"))):
        if item.get(key) in allowed:
            row[key]=item[key]
    return row


def history(base):
    # Advisory file only. Never export arbitrary strings, even after corruption.
    try:
        fd=os.open(base/FILE,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        with os.fdopen(fd,"rb") as stream:
            info=os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_size>65536:
                return []
            data=json.loads(stream.read(65536))
        return [_public(item) for item in data[-RETAIN:]] if isinstance(data,list) else []
    except (OSError,ValueError,RecursionError):
        return []


def classify(row):
    if row.get("operational_pressure"):
        return "operational pressure"
    if row.get("conflicts") or row.get("blocked_sessions"):
        return "database contention"
    if row.get("database_io"):
        return "database I/O"
    if row.get("stage") in IO_STAGES and row["stage_seconds"]>=1:
        return "storage pressure" if row.get("io_full_avg10_pct",0)>=10 else "evidence I/O"
    if row.get("lane")=="inbox" and row.get("stage_seconds",0)>=2:
        return "native receipt intake"
    if row.get("stage")=="executor queue" and row["stage_seconds"]>=1:
        return "executor queue"
    if row["director_seconds"]>=5 and not row.get("stage"):
        return "director delay"
    if row.get("lane") in projection.ANALYSIS_LANES or row["derivations"]>row["pending"]:
        return "scientific derivation"
    if row.get("memory_full_avg10_pct",0)>=5:
        return "memory pressure"
    if row.get("cpu_some_avg10_pct",0)>=30:
        return "CPU pressure"
    if row["director_seconds"]>=5:
        return "director delay"
    return "projection" if row["oldest_seconds"]>=5 else "admission delay"


def _capture(base, row):
    try:
        with closing(ledger.connect(base,read_only=True,timeout=.15,statement_timeout=.5)) as db:
            sample=diagnose.capture(base,db)
    except Exception:
        sample=diagnose.capture(base,None)
        sample["waits_unavailable"]=True
    row.update(sample["host"])
    if "postgres_waits" in sample:
        waits=sample["postgres_waits"]
        row.update(blocked_sessions=sample["blocked_sessions"],
                   database_io=sum(r["sessions"] for r in waits if r["wait"]=="IO"),
                   active_sessions=sum(r["sessions"] for r in waits if r["state"]=="active"))
    pg=sample.get("postgres_performance",{})
    for prefix, section in (("db_","database_counters"),("cluster_","cluster_wal_counters")):
        row.update({prefix+key:value for key,value in pg.get(section,{}).items()})
    row.update({"cluster_checkpoint_"+key:value for key,value in pg.get("cluster_checkpoint_counters",{}).items()})
    for name in ("research_jobs","projected_receipts","meta_trial_reviews","discovery_leads","discovery_measurements","discovery_merit","discovery_merit_sources"):
        count=pg.get("table_counters",{}).get(name,{}).get("seq_tup_read")
        if count is not None:
            row[name+"_seq_tup_read"]=count
    for index,field in (("athena_perf_lead_parent","idx_scan"),("athena_perf_rank_group","idx_scan"),
                        ("athena_perf_recoverable","idx_tup_read"),("athena_perf_merit_score","idx_scan"),
                        ("athena_perf_analysis_pending","idx_scan"),("athena_perf_discovery_recent","idx_scan"),
                        ("athena_perf_review_recent","idx_scan")):
        value=pg.get("performance_index_counters",{}).get(index,{}).get(field)
        if value is not None:
            row[index+"_"+field]=value
    if "cluster_reset_epoch" in row:
        row["cluster_wal_reset_epoch"]=row.pop("cluster_reset_epoch")
    if sample.get("waits_unavailable"):
        row["waits_unavailable"]=True
    if row["cause"]!="recovering":
        row["cause"]=classify(row)
    result=_public(row)
    try:
        maintenance.write(base,FILE,json.dumps((history(base)+[result])[-RETAIN:],allow_nan=False))
    except OSError:
        pass
    return result


class Supervisor:
    """Back off after two slow observations, restore after healthy observations.

    Limits are in slots, never claims. Restrict *future* admission only, and
    always allow at least one full-size cohort once prior debt has fallen.
    """
    def __init__(self,base):
        self.base=base
        self.probe=None
        self.next=0
        self.previous=None
        self.conflicts=0
        self.level=self.bad=self.good=0
        self.cause="observing"
        self.last={}
        self.observation=None
        self.watch_task=None
        self.rate_sample=None
        self.analysis_conflicts=0
        self.analysis_good=self.analysis_idle=0

    @contextmanager
    def watchdog(self,pool):
        """Sample the director even if it is stuck inside one blocking call."""
        stop=threading.Event()
        def watch():
            while not stop.wait(1):
                observation=self.observation
                if observation is None:
                    continue
                stamp,row=observation
                gap=time.monotonic()-stamp
                if gap<5 or (self.watch_task and not self.watch_task.done()):
                    continue
                captured=dict(row,at=time.time(),director_seconds=gap,stage_seconds=0,conflicts=0,cause="director delay")
                captured["stage"]=captured["lane"]=None
                try:
                    self.watch_task=pool.submit(_capture,self.base,captured)
                except RuntimeError:
                    return
                if stop.wait(5):
                    return
        thread=threading.Thread(target=watch,name="athena-slowdown-watch")
        thread.start()
        try:
            yield
        finally:
            stop.set()
            thread.join()

    def adjust(self,slow,cause):
        if slow:
            self.good=0
            self.bad+=1
            if self.bad>=2:
                self.level=min(4,self.level+1)
                self.bad=0
        else:
            self.bad=0
            self.good+=1
            if self.good>=2:
                self.level=max(0,self.level-1)
                self.good=0
        self.cause=cause if slow else "recovering" if self.level else "observing"

    def tick(self,pool,service,slots,comparisons):
        now=time.monotonic()
        gap=now-self.previous if self.previous is not None else 0
        self.previous=now
        window=service.window
        if self.probe and self.probe.done():
            try:
                self.last=self.probe.result()
            except Exception:
                self.last={}
            self.probe=None
        if now<self.next and gap<5 and slots==getattr(self,"slots",None):
            if self.observation:
                self.observation=(now,self.observation[1])
            return
        self.next=now+2
        self.slots=slots
        lanes=service.status()
        stages=[(v["current"]["stage_seconds"],k,v["current"]["stage"])
                for k,v in lanes.items() if v["current"]]
        slowest=max(stages,default=(0,None,None))
        primary_slowest=max((stage for stage in stages if stage[1] not in projection.ANALYSIS_LANES),default=(0,None,None))
        inbox=service.journal.direct_status() if service.journal is not None else None
        if inbox and inbox["pending"]:
            stage=(inbox["oldest_seconds"],"inbox",inbox["stage"])
            if stage[0]>slowest[0]:
                slowest=stage
            if stage[0]>primary_slowest[0]:
                primary_slowest=stage
        conflicts=sum(v["conflicts"] for v in lanes.values())
        primary_age=max((now-e.finished for _,e in window.pending.values()),default=0)
        analysis_age=max((now-e.finished for _,e in window.analysis.values()),default=0)
        age=max(primary_age,analysis_age)
        eligible=now-comparisons.unexplained_since if comparisons.unexplained_since is not None else 0
        row=dict(at=time.time(),pending=len(window.pending),derivations=len(window.analysis),
                 oldest_seconds=age,primary_oldest_seconds=primary_age,analysis_oldest_seconds=analysis_age,
                 primary_pending_slots=sum(j["cost"] for j,_ in window.pending.values()),
                 analysis_pending_slots=sum(j["cost"] for j,_ in window.analysis.values()),
                 stage_seconds=slowest[0],lane=slowest[1],stage=slowest[2],
                 director_seconds=gap,eligible_seconds=eligible,slots=slots,
                 committed=sum(v["committed"] for k,v in lanes.items() if k not in projection.ANALYSIS_LANES),
                 derived=sum(service.completed.get(k,0) for k in projection.ANALYSIS_LANES),conflicts=conflicts-self.conflicts)
        if inbox:
            row.update(inbox_pending=inbox["pending"],inbox_committed=inbox["committed"],
                       inbox_fallback=inbox["fallback"],inbox_failed=inbox["failed"])
        counters=(row["committed"],row["derived"],row.get("inbox_committed",0))
        if self.rate_sample is not None:
            stamp,previous_counts=self.rate_sample
            if now>stamp:
                for key,value,prior in zip(("projection_per_min","derivation_per_min","inbox_per_min"),counters,previous_counts):
                    if value>=prior:
                        row[key]=(value-prior)*60/(now-stamp)
        self.rate_sample=(now,counters)
        self.conflicts=conflicts
        ops=getattr(comparisons,"operations",None)
        operational_pressure=bool(ops and ops.snapshot()["settings_pressure"])
        row["operational_pressure"]=int(operational_pressure)
        self.observation=(now,dict(row))
        slow=operational_pressure or age>=5 or slowest[0]>=2 or row["conflicts"]>0 or eligible>=10 or gap>=5
        # A stall without receipt debt is diagnostic only. Reducing admission
        # cannot resolve an empty, held or qualification-limited queue.
        previous=self.level
        # Downstream analysis is independently bounded by the absolute
        # window. Its normal queue age is not evidence of intake congestion.
        # Only pressure on the *primary* path can shrink its pacing budget.
        if window.split_budget:
            primary_stalled=primary_age>=5 or primary_slowest[0]>=2
            # Short serialization retries are expected; don't penalise primary
            # intake solely for the scientific writer's retries or normal lag.
            congested=primary_stalled
        else:
            congested=slow and (age>=5 or slowest[0]>=2 or row["conflicts"]>0)
        congested=congested or operational_pressure
        cause_row=row
        if window.split_budget and congested:
            cause_row=dict(row,stage_seconds=primary_slowest[0],lane=primary_slowest[1],stage=primary_slowest[2],
                           oldest_seconds=primary_age,derivations=0)
        self.adjust(congested,classify(cause_row))
        if slow and not congested:
            self.cause=classify(row)
        # Require corroboration on the current path. A stale host sample alone
        # cannot hold down the scheduler or change the operator's settings.
        if (congested and not operational_pressure and -.001<=row["at"]-self.last.get("at",0)<=10
                and self.last.get("stage")==cause_row["stage"]
                and (self.last.get("lane")==cause_row["lane"] or cause_row["stage"] in IO_STAGES)):
            self.cause=self.last["cause"]
        window.soft_limit=max(slots,3*slots-(slots*self.level+1)//2)
        service.study_lanes=max(1,4-self.level) if self.cause in (
            "database contention","database I/O","storage pressure","memory pressure","CPU pressure","operational pressure") else 4
        # Separate feedback from primary intake. Grow only under recurring
        # scientific debt with no new conflicts; back off on observed contention,
        # slow primary intake, or corroborated host pressure.
        analysis_conflicts=sum(v["conflicts"] for k,v in lanes.items() if projection.is_analysis(k))
        new_conflicts=analysis_conflicts>self.analysis_conflicts
        self.analysis_conflicts=analysis_conflicts
        fresh=0<=row["at"]-self.last.get("at",0)<=10
        pressure=fresh and (self.last.get("io_full_avg10_pct",0)>=20 or
                            self.last.get("memory_full_avg10_pct",0)>=5 or
                            self.last.get("cpu_some_avg10_pct",0)>=30)
        cap=min(len(projection.ANALYSIS_LANES),max(1,slots//8))
        analysis_reason="observing"
        if new_conflicts or congested or pressure:
            analysis_reason="operational pressure" if operational_pressure else "contention" if new_conflicts else "primary pressure" if congested else "host pressure"
            service.analysis_lanes=max(1,service.analysis_lanes-1)
            self.analysis_good=self.analysis_idle=0
        elif len(window.analysis)>=max(8,slots//2) and analysis_age>=2:
            analysis_reason="scientific debt"
            self.analysis_good+=1
            self.analysis_idle=0
            if self.analysis_good>=2:
                service.analysis_lanes+=1
                self.analysis_good=0
        else:
            self.analysis_good=0
            self.analysis_idle+=1
            if self.analysis_idle>=3:
                analysis_reason="idle"
                service.analysis_lanes=max(1,service.analysis_lanes-1)
                self.analysis_idle=0
        service.analysis_lanes=min(cap,service.analysis_lanes)
        row.update(analysis_lanes=service.analysis_lanes,analysis_reason=analysis_reason,
                   analysis_active_lanes=sum(projection.is_analysis(k) and v["active"] for k,v in lanes.items()),
                   analysis_new_conflicts=new_conflicts,limit=window.soft_limit,primary_limit=window.soft_limit,absolute_limit=3*slots,
                   level=self.level,study_lanes=service.study_lanes,cause=self.cause)
        comparisons.tuning=dict(cause=self.cause,level=self.level,limit=window.soft_limit,
                                study_lanes=service.study_lanes,analysis_lanes=service.analysis_lanes,last=self.last,
                                analysis_reason=analysis_reason,analysis_active_lanes=row["analysis_active_lanes"],
                                analysis_new_conflicts=new_conflicts,
                                **{k:row[k] for k in ("primary_limit","absolute_limit","primary_oldest_seconds",
                                     "analysis_oldest_seconds","projection_per_min","derivation_per_min","inbox_per_min") if k in row})
        self.observation=(now,dict(row))
        if (slow or previous) and not self.probe:
            if not slow:
                row["cause"]="recovering"
            self.probe=pool.submit(_capture,self.base,row)
