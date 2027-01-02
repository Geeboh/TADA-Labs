"""Bounded, read-only performance samples. Never export arbitrary text."""
from contextlib import closing, suppress
import json
import fcntl
import math
import os
import re
from pathlib import Path
import shutil
import stat
import time

from . import backend, drain, environment, ledger, workspace

_LANES = ("study", "study-1", "study-2", "study-3", "trial", "special", "review-0", "review-1", "analysis", "analysis-1", "analysis-2", "analysis-3", "inbox")
_STAGES = (
    "executor queue", "connection", "verify session", "awaiting director",
    "Check journal segments", "Read receipt acknowledgments", "Verify journal evidence",
    "Link and sync evidence archive", "Wait for writer admission", "Apply ledger results",
    "Lock receipt claim", "Recheck receipt identity", "Derive trial follow-ups",
    "Derive study leads and merit", "Verify and apply trial", "Verify and apply study",
    "Verify and apply trial review", "Lock study claims", "Verify study claims",
    "Write study results", "Check archive references", "Commit ledger transaction",
    "Retire committed journal segments", "Journal batch complete",
    "Sync archive partitions", "Sync archive root", "Sync journal partitions", "Verify archived objects",
    "verify native inbox session", "commit native inbox", "coalesce native inbox", "idle",
    "Read native receipt objects", "Verify native receipt objects", "Commit scientific leads",
)
_SHUTDOWN = _STAGES + (
    "joining updater", "joining engineering", "joining qualification", "joining deep dive",
    "joining service loop", "closing scheduler and endpoint", "joining director",
    "closing HTTP server", "stop admission", "workers and receipts", "final edition",
    "edition join", "META observer", "publisher", "historical learning", "method planning",
    "scientific derivation", "projector pool", "knowledge exchange", "extraction", "editor",
    "worker pool", "worktree preparation", "final ledger event", "diagnostics",
    "library lock and connection", "library shortlist", "library extraction", "library studies",
    "library assembly", "library publication",
)
_FIELDS = (
    "slots", "used", "worker_slots", "worker_count", "queued", "projection_receipts",
    "analysis_receipts", "oldest_commit_wait_seconds", "oldest_analysis_wait_seconds",
    "awaiting_commit_slots", "durable_claim_slots", "analysis_slots", "review_backlog_headroom",
    "backlog_capacity", "sample_interval_seconds", "phase_eligible", "resource_slots", "review_slots",
    "nontechnical_slots", "idle_with_eligible_seconds", "projection_batch_limit", "storage_timing_deferred",
    "unexplained_seconds", "primary_claim_slots", "primary_claim_limit", "durable_admission_headroom", "split_budget",
    "reservoir_queued", "reservoir_watermark", "refill_seconds", "refill_added", "refill_active", "history_active", "refill_rate", "recovery_pending",
)


def existing_home():
    """Resolve the same canonical directory as workspace.home without creating it."""
    try:
        first = workspace.git(workspace.ROOT, "worktree", "list", "--porcelain", "-z").split("\0", 1)[0]
        root = Path(first.removeprefix("worktree ")).resolve(strict=True)
        base = root / ".runtime" / "athena"
        if base.resolve(strict=True) == base and base.is_dir():
            return base
    except Exception:
        pass
    return None


def _metrics(data, names):
    if not isinstance(data, dict):
        return {}
    result = {}
    for name in names:
        value = data.get(name)
        if type(value) is bool:
            result[name] = value
        elif type(value) in (int, float) and 0 <= value < 1e18 and math.isfinite(value):
            result[name] = round(value, 3)
    return result


def _director_active(base):
    # Probe the existing director lock only; never create a file or block.
    try:
        fd=os.open(base/"director.lock",os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        try:
            info=os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid():
                return None
            try:
                fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:
                return True
            return False
        finally:
            os.close(fd)
    except FileNotFoundError:
        return False
    except OSError:
        return None


def _supervision(db):
    # Read a single existing sample by primary key, never a status rebuild or
    # the potentially very large research, evidence and journal tables.
    row = db.execute("""SELECT CASE WHEN length(sample)<=131072 THEN sample END
                        FROM research_supervision WHERE revision=?""", (workspace.ROOT.name,)).fetchone()
    if not row:
        return {"status": "missing"}
    if row[0] is None:
        return {"status": "oversize"}
    data = json.loads(row[0])
    result = _metrics(data, _FIELDS)
    stamp = _metrics(data, ("time",)).get("time")
    if stamp and time.time() >= stamp:
        result["age_seconds"] = round(time.time()-stamp, 3)
    result["status"]="recent" if result.get("age_seconds",float("inf"))<20 else "stale" if stamp else "unconfirmed"
    if isinstance(data.get("tuning"), dict):
        from . import adaptive
        result["tuning"] = adaptive._public(data["tuning"])
    if isinstance(data.get("native_inbox"),dict):
        inbox=data["native_inbox"]
        result["native_inbox"]=_metrics(inbox,("submitted","committed","fallback","failed","batches",
                                               "stage_seconds","pending","oldest_seconds","retrying","verification_ms","commit_ms","largest_batch","coalesce_ms","mean_batch","mean_turn_ms"))
        result["native_inbox"]["stage"]=inbox.get("stage") if inbox.get("stage") in _STAGES else "other"
    rates=(data.get("execution") or {}).get("rates")
    if isinstance(rates,dict):
        from .operations import KINDS
        result["observed_rates"]={**_metrics(rates,("window_seconds",)),
                                  "counts":_metrics(rates.get("counts"),KINDS),
                                  "per_minute":_metrics(rates.get("per_minute"),KINDS)}
    lanes = result["projection_lanes"] = {}
    for name in _LANES:
        raw = data.get("projection_lanes", {}).get(name)
        if not isinstance(raw, dict):
            continue
        lane = lanes[name] = _metrics(raw, ("active", "batch_limit", "batch", "retrying", "committed", "conflicts"))
        if raw.get("last_conflict") in ("busy", "55P03", "40001", "40P01"):
            lane["last_conflict"] = raw["last_conflict"]
        for key in ("current", "last"):
            part = raw.get(key)
            if isinstance(part, dict):
                trace = lane[key] = _metrics(part, ("stage_seconds", "elapsed_seconds", "receipts", "success"))
                trace["stage"] = part["stage"] if part.get("stage") in _STAGES else "other"
                trace["stage_ms"] = _metrics(part.get("stage_ms"), _STAGES)
    return result


def _waits(db):
    # Session.own_authority holds this exact bigint advisory lock for the
    # session lifetime. Match both halves and the database, excluding our
    # own observer. Group on the server and never fetch queries or identities.
    rows = db.raw.execute("""
        WITH scope AS (SELECT pg_catalog.hashtextextended(%s, 2) AS key)
        SELECT a.state, a.wait_event_type, count(*),
               max(extract(epoch FROM (statement_timestamp()-a.xact_start)))::float8
          FROM pg_catalog.pg_stat_activity a
          JOIN pg_catalog.pg_locks l ON a.pid=l.pid AND a.datid=l.database
          CROSS JOIN scope s
         WHERE a.datname=current_database() AND a.pid<>pg_backend_pid()
           AND l.locktype='advisory' AND l.granted AND l.objsubid=1 AND l.mode IN ('ShareLock','ExclusiveLock')
           AND l.classid::bigint=((s.key >> 32) & 4294967295)
           AND l.objid::bigint=(s.key & 4294967295)
         GROUP BY 1,2 ORDER BY 1,2 LIMIT 64""", (db.schema,))
    out = []
    for state, wait, count, age in rows:
        if state not in ("active", "idle", "idle in transaction", "idle in transaction (aborted)"):
            state = "unknown"
        if wait not in ("Lock", "LWLock", "IO", "IPC", "Timeout", "Client", "Activity", "BufferPin", None):
            wait = "other"
        out.append(dict(state=state, wait=wait, sessions=count,
                        **_metrics({"oldest_transaction_seconds": age}, ("oldest_transaction_seconds",))))
    return out


def _shutdown(base):
    request = drain._request(base)
    if not request:
        return None
    with os.fdopen(os.open(base/"drain.json", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > 32768:
            return None
        data = json.loads(stream.read(32768))
    now = time.monotonic()
    if data.get("request") != request or not 0 <= now-data["updated"] <= 10:
        return None
    active = {}
    for name in ("dashboard", "director", "projection", *_LANES):
        item = data["active"].get(name)
        if isinstance(item, dict):
            stage = item["stage"] if item.get("stage") in _SHUTDOWN else "other"
            elapsed = _metrics({"seconds": now-item["since"], "sample_age": now-item["sampled"]},
                               ("seconds", "sample_age"))
            values = _metrics(item.get("values"), ("trials", "studies", "reviews", "pending", "derivations",
                                                   "oldest_s", "batch", "seconds", "stage_s", "conflicts"))
            active[name] = dict(stage=stage, values=values, **elapsed)
    return active or None


def _host(base, previous):
    result = {"logical_cpus": os.cpu_count()}
    with suppress(OSError, AttributeError):
        result["load_1m"] = round(os.getloadavg()[0], 2)
    if base:
        with suppress(OSError):
            result["runtime_free_bytes"] = shutil.disk_usage(base).free
    with suppress(OSError, ValueError, IndexError):
        with open("/proc/meminfo") as stream:
            for line in stream:
                if line.startswith("MemAvailable:"):
                    result["available_memory_bytes"] = int(line.split()[1])*1024
                    break
    for resource in ("cpu", "io", "memory"):
        with suppress(OSError, ValueError, IndexError):
            with open("/proc/pressure/"+resource) as stream:
                for line in stream:
                    parts = line.split()
                    if parts[0] in ("some", "full"):
                        key = resource+"_"+parts[0]+"_avg10_pct"
                        result.update(_metrics({key: float(parts[1].split("=")[1])}, (key,)))
    from .memory_research import memory_headroom
    headroom=memory_headroom()
    if headroom is not None:
        result["memory_headroom_bytes"]=headroom
    # /proc reports host memory on many containers. The local cgroup mount
    # may expose a much lower budget. No filesystem paths are exported.
    for name,key in (("memory.max","cgroup_mount_memory_limit_bytes"),("memory.current","cgroup_mount_memory_current_bytes")):
        with suppress(OSError,ValueError):
            token=(Path("/sys/fs/cgroup")/name).read_text().strip()
            if token!="max":
                result.update(_metrics({key:int(token)},(key,)))
    with suppress(OSError,ValueError):
        quota,period=Path("/sys/fs/cgroup/cpu.max").read_text().split()
        if quota!="max" and int(period)>0:
            result.update(_metrics({"cgroup_mount_cpu_limit":int(quota)/int(period)},("cgroup_mount_cpu_limit",)))
    counters = None
    with suppress(OSError, ValueError, IndexError):
        with open("/proc/stat") as stream:
            ticks = list(map(int, stream.readline().split()[1:9]))
        counters = sum(ticks), ticks[3], ticks[4]
        if previous and counters[0] > previous[0]:
            total, idle, wait = (max(0, a-b) for a,b in zip(counters, previous))
            result["cpu_busy_pct"] = round(100*max(0, total-idle-wait)/total, 2)
            result["cpu_iowait_pct"] = round(100*min(wait, total)/total, 2)
    return result, counters


def _postgres(sample, db):
    if hasattr(db, "raw"):
        try:
            rows = _waits(db)
            sample["postgres_waits"] = rows
            sample["blocked_sessions"] = sum(row["sessions"] for row in rows if row["wait"] == "Lock")
        except Exception:
            sample["waits_unavailable"] = True
        from . import pg_tuning
        # Shared counters have a distinct scope from authority-specific waits.
        sample["postgres_performance"] = pg_tuning.sample(db.raw)
        sample["postgres_performance"]["storage_features"] = {
            name: bool(getattr(db,name,False)) for name in
            ("status_projection","throughput_indexes","receipt_queue","merit_projection","cold_payloads")}
        from .pg_indexes import INDEXES, SCORE_INDEX
        observed=sample["postgres_performance"].get("performance_index_counters")
        if observed is not None:
            sample["postgres_performance"]["missing_performance_indexes"] = sorted(
                ({item[0] for item in INDEXES}|{SCORE_INDEX}) - set(observed))
        sample["postgres_performance"]["recommendations"]=pg_tuning.recommendations(
            sample["postgres_performance"],sample["host"])
        sample["postgres_performance"]["qualification_plan"]=pg_tuning.qualification_plan(
            sample["postgres_performance"],sample["host"])


def capture(base, db):
    """On-demand sample for the supervisor's dedicated, bounded read session."""
    sample = {"host": _host(base, None)[0]}
    _postgres(sample, db)
    return sample



# Restarts and rolling census boundaries invalidate naïve counter deltas.
# Only numeric, fixed-schema evidence/learning metrics leave this observer.
_LEARNING_COUNTS=("trial_done","trial_digest_checked","trial_unrecoverable",
    "trial_summary_reused","trial_negative","study_done","study_replayed",
    "study_proof_reused","study_unrecoverable","study_missing_report",
    "frame_loss_equation_holds","transfer_links","transfer_completed","transfer_accepted",
    "ungrouped","review_accepted","review_rejected")


def _learning(base):
    from . import knowledge_learning as learning
    try:
        with os.fdopen(os.open(base/learning.FILE,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),"rb") as f:
            info=os.fstat(f.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size>learning.MAX_BYTES:
                return {"status":"unavailable"}
            raw=f.read(learning.MAX_BYTES+1)
        if len(raw)>learning.MAX_BYTES:
            return {"status":"unavailable"}
        state=json.loads(raw)
        if state.get("version")!=1:
            return {"status":"unavailable"}
        scan=state["scan"]
        step=state.get("last_step") or {}
        result={"status":"available",**_metrics(state,("cycles","nominated")),
                "scan":_metrics(scan,("cycle","source","cursor","upper","elapsed")),
                "scan_counts":_metrics(scan.get("counts"),_LEARNING_COUNTS),
                "last_step":_metrics(step,("at","rows","budget","seconds","study_replayed","study_proof_reused",
                    "batch_rows","fetch_seconds","replay_seconds","scan_seconds","forecast_seconds",
                    "load_seconds","connect_seconds","proof_open_seconds","proof_close_seconds","challenge_seconds"))}
        stamp=_metrics(step,("at",)).get("at")
        if stamp is not None and 0<=time.time()-stamp:
            result["step_age_seconds"]=round(time.time()-stamp,3)
        previous=state.get("previous")
        if isinstance(previous,dict):
            result["last_complete_counts"]=_metrics(previous.get("counts"),_LEARNING_COUNTS)
        scores=_metrics(state.get("scores"),("n","loss","baseline","correct","excluded","ties"))
        n=scores.get("n",0)
        result["forecast"]=_metrics(scores,("n","excluded","ties"))
        if n and all(k in scores for k in ("loss","baseline","correct")):
            result["forecast"].update(brier=round(scores["loss"]/n,6),
                baseline_brier=round(scores["baseline"]/n,6),
                accuracy=round(scores["correct"]/n,6))
        return result
    except (OSError,ValueError,KeyError,TypeError,AttributeError,RecursionError):
        return {"status":"unavailable"}



def _observer_intervals(base, since):
    """Export bounded existing observer samples, not query text or events."""
    from . import backend, intelligence
    path=base/"instrument.db"
    if backend.name(base)!="postgresql" and (path.is_symlink() or not path.is_file()):
        return []
    out=[]
    with closing(intelligence.readonly(base,"instrument.db")) as db:
        rows=db.execute("SELECT sample,departments FROM measurements WHERE time>=? ORDER BY rowid DESC LIMIT 24",
                        (since,)).fetchall()
    for raw,parts in reversed(rows):
        if len(raw)>128<<10 or len(parts)>256<<10:
            continue
        sample=json.loads(raw)
        data=_metrics(sample,("time","period","requests","httpMs","httpP95","httpP99",
                              "slow_query_threshold_ms","slow_query_dropped","stage_dropped"))
        sites=[]
        for site in sample.get("slow_query_sites",[])[:32]:
            name=site.get("site")
            if isinstance(name,str) and re.fullmatch(r"athena\.[a-z_]+:[0-9]{1,6}",name):
                sites.append(dict(site=name,**_metrics(site,("calls","errors","total_ms","p95"))))
        data["slow_query_sites"]=sites
        data["stages"]=[dict(name=row["name"],**_metrics(row,("calls","errors","ms","p95","p99")))
                        for row in json.loads(parts) if row.get("name") in
                        ("HTTP operations","Learning state serialization","Learning state publication",
                         "Historical learning","Discovery lead batch","Discovery reservoir refill",
                         "Reservoir speculative grammar","Research admission","Historical learning scheduler",
                         "Receipt decode and validate","Receipt insert","Receipt exact readback","Receipt durable commit",
                         "Batch discovery merit","Durable receipt reconciliation","Canonical receipt drain proof",
                         "Native receipt recovery lookup","Discovery frontier history","Historical context mining",
                         "Cross-lab historical mining")]
        out.append(data)
    return out


def _assessment(samples):
    fresh=[x for x in samples if x.get("supervision",{}).get("status")=="fresh"]
    out={"fresh_scheduler_samples":len(fresh),"samples":len(samples),
         "execution_observed":bool(fresh)}
    if fresh:
        last=fresh[-1]["supervision"]
        out["latest_fresh_rates"]=last.get("observed_rates",{})
        out["latest_fresh_worker_slots"]=last.get("worker_slots")
        out["latest_fresh_queued_studies"]=last.get("queued")
    if len(samples)>1:
        a,b=samples[0].get("learning",{}),samples[-1].get("learning",{})
        elapsed=samples[-1]["elapsed_seconds"]-samples[0]["elapsed_seconds"]
        if a.get("status")==b.get("status")=="available" and elapsed>0:
            out["learning_interval_seconds"]=round(elapsed,3)
            if "cycles" in a and "cycles" in b and b["cycles"]>=a["cycles"]:
                out["learning_passes_completed"]=b["cycles"]-a["cycles"]
            # Compare counters only within a single uninterrupted census.
            x,y=a.get("scan",{}),b.get("scan",{})
            if ("cycle" in x and x.get("cycle")==y.get("cycle") and
                    "cursor" in x and "cursor" in y and "source" in x and
                    (x["source"],x["cursor"])<=(y.get("source",-1),y["cursor"])):
                c,d=a.get("scan_counts",{}),b.get("scan_counts",{})
                out["learning_count_deltas"]={k:d.get(k,0)-c.get(k,0) for k in _LEARNING_COUNTS
                    if k in d and d[k]>=c.get(k,0)}
            first=a.get("last_step",{}).get("at")
            last=b.get("last_step",{}).get("at")
            if first is not None and last is not None:
                out["learning_step_advanced"]=last>first
    return out

def series(base, seconds=30):
    """No installation, control, queue, or status paths. Release between reads."""
    samples = []
    start = time.monotonic()
    previous = None
    qualified = None
    for offset in [*range(0, seconds, 5), seconds]:
        if offset:
            time.sleep(max(0, start+offset-time.monotonic()))
        host, previous = _host(base, previous)
        sample = dict(elapsed_seconds=round(time.monotonic()-start, 3), host=host, backend="unavailable")
        samples.append(sample)
        if base is None:
            continue
        if offset==0 or offset==seconds:
            sample["learning"]=_learning(base)
        with suppress(Exception):
            active = _shutdown(base)
            if active:
                sample["drain"] = active
        began = time.monotonic()
        try:
            if not (base/"ledger-authority.lock").is_file():
                continue
            sample["backend"] = backend.name(base)
            if sample["backend"] == "postgresql" and qualified is None:
                # Do not repeat a failed environment check on every sample.
                qualified = False
                env = environment.read_ready(base, True)
                if env:
                    environment.qualify(env, True)
                elif workspace.ROOT.parent.name == "versions":
                    raise RuntimeError("Managed environment unavailable")
                qualified = True
            if sample["backend"] == "postgresql" and not qualified:
                sample["ledger"] = "unavailable"
                continue
            with closing(ledger.connect(base, read_only=True, timeout=.15, statement_timeout=.5)) as db:
                sample["open_ms"] = round((time.monotonic()-began)*1000, 2)
                sample["supervision"] = {"status": "unavailable"}
                with suppress(Exception):
                    sample["supervision"] = _supervision(db)
                    active=_director_active(base)
                    sample["supervision"]["director_active"]=active
                    if sample["supervision"].get("status")=="recent":
                        sample["supervision"]["status"]=("fresh" if active is True and
                            "worker_slots" in sample["supervision"] and "worker_count" in sample["supervision"]
                            else "inactive" if active is False else "unconfirmed")
                if offset==0 and getattr(db,"parquet_ready",False):
                    with suppress(Exception):
                        from . import cold_storage
                        tier=cold_storage.tier_status(base,db)
                        sample["archive_tier"]={k:tier[k] for k in ("external","filesystem","free_bytes","cold_payloads")}
                _postgres(sample, db)
        except Exception:
            # Driver messages may contain DSNs, schema names or SQL.
            sample["ledger"] = "unavailable"
        finally:
            sample["read_ms"] = round((time.monotonic()-began)*1000, 2)
    result = dict(format=1, samples=samples, assessment=_assessment(samples))
    if base:
        with suppress(Exception):
            result["observer_intervals"]=_observer_intervals(base,time.time()-seconds-5)
    revision=workspace.ROOT.name
    if not re.fullmatch(r"[0-9a-f]{40}",revision):
        with suppress(Exception):
            revision=workspace.git(workspace.ROOT,"rev-parse","HEAD").strip()
    if re.fullmatch(r"[0-9a-f]{40}",revision):
        result["build"]=revision
    if base:
        with suppress(Exception):
            # Read one bounded saved observer report per export; never launch
            # analysis or expose arbitrary report text/credentials.
            path=base/"intelligence.json"
            if not path.is_symlink() and path.is_file() and path.stat().st_size<=16<<20:
                saved=json.loads(path.read_text(encoding="ascii"))
                raw=saved.get("analytics",{})
                mode=raw.get("mode")
                if mode in ("duckdb","degraded","source"):
                    result["analytics"]={"mode":mode,
                        **_metrics(raw,("hits","misses","payload_bytes","metadata_rows")),
                        **_metrics({"age_seconds":max(0,time.time()-saved["generated"])},("age_seconds",))}
    if base:
        with suppress(Exception):
            from . import adaptive, operation_telemetry, performance_cycle
            result["recent"] = adaptive.history(base)
            result["operations"] = operation_telemetry.history(base)
            result["performance_cycle"] = performance_cycle.observations(result["operations"])
    return result
