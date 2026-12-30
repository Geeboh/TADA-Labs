"""Parallel, fail-closed installer checks. Always run in a fresh Linux interpreter."""
from collections import defaultdict
import math
from multiprocessing.connection import wait
from pathlib import Path
import json
import multiprocessing
import os
import resource
import re
import signal
import sys
import tempfile
import time
import unittest

if __package__:
    from .terminal_progress import View
else:
    import runpy
    View=runpy.run_path(str(Path(__file__).with_name("terminal_progress.py")))["View"]


# Explicit case allowlist. Audited cases use private temporary trees, instance
# fixtures and mocked Git operations. A new case or shared fixture disables
# splitting for its whole module until independently reviewed.
_SPLIT = {
    "test_managed_storage.EnvironmentLifecycle": {
        "test_owned_venv_idempotent_and_installer_selects_it",
        "test_inherited_acl_cannot_make_managed_generation_group_writable",
        "test_legacy_group_writable_environment_is_retained_but_never_selected",
        "test_copied_template_group_write_removed_only_before_publication",
        "test_fresh_generation_never_chmods_external_or_hardlinked_artifact",
        "test_new_generation_permission_drift_fails_before_execution",
        "test_external_link_and_acl_removal_failure_fail_closed",
        "test_failed_new_generation_never_published",
        "test_backup_exact_and_private_and_tamper_detected",
        "test_pending_source_never_provisions_or_cuts_over",
        "test_provisioning_receipt_private_and_reused",
        "test_cli_setup_drains_and_verifies_before_launch_and_redacts_dsn",
        "test_service_checks_do_not_modify_responsive_or_unsupported_cluster",
    },
    "test_managed_storage.ManagedPostgres": {
        "test_managed_environment_provision_and_migrate",
    },
    "test_relationship_lab.RelationshipTests": {
        "test_fixture_cache_retains_exact_synthetic_evidence_and_engine_identity",
        "test_search_and_full_retroactive_pass_per_admission_resume_and_late_completion",
        "test_replacement_or_rejection_revokes_evidence_and_affected_admissions",
        "test_cannot_qualify_on_replayed_or_changing_evidence",
        "test_admission_includes_completions_during_qualification",
        "test_no_evidence_or_progress_committed_on_interrupted_scan",
        "test_pause_during_scan_does_not_skip_work_or_hold_a_write_lock",
        "test_flat_inputs_decline_replay_and_cooldown",
        "test_preexisting_ledger_index_backfill_and_repeated_startup",
        "test_only_new_conditions_count_towards_promotion",
        "test_side_lab_uses_git_writer_recovers_from_blocked_setup_and_checks_pin",
    },
    "test_engineering_forge.DevelopmentTests": {
        "test_installed_policy_matches_renderer_for_all_future_designs",
        "test_no_untrusted_source_or_cross_policy_edits",
        "test_competing_candidates_and_disjoint_challenges",
        "test_escalation_can_improve_a_previous_qualified_repair",
        "test_model_can_prioritise_a_strategy_and_resource_limit_escalates",
        "test_repaired_baseline_preserved_and_cannot_recommend_a_noop",
        "test_real_transaction_retries_whole_operation_and_restores_timeout",
        "test_timeout_needs_distinct_recent_overlapping_evidence_and_respects_limits",
    },
}
# Initial scheduling hints from the slow host's progress log. Later installs
# replace these estimates with actual per-test wall durations.
_COST = {
    "test_competing_candidates_and_disjoint_challenges": 85,
    "test_only_new_conditions_count_towards_promotion": 28,
    "test_search_and_full_retroactive_pass_per_admission_resume_and_late_completion": 20,
    "test_cannot_qualify_on_replayed_or_changing_evidence": 12,
    "test_no_evidence_or_progress_committed_on_interrupted_scan": 10,
}
# Real-filesystem ACL qualification deliberately bypasses RAM scratch. A
# fast cached observation is not a bound on the next host's sync latency.
_ACL_CASE = ("test_managed_storage.EnvironmentLifecycle."
             "test_inherited_acl_cannot_make_managed_generation_group_writable")
_ACL_COST_FLOOR = 80
_MEMORY_PER_WORKER = 192 << 20
_ENV = ("ATHENA_QUALIFICATION_REPORT", "ATHENA_QUALIFICATION_HISTORY",
        "ATHENA_QUALIFICATION_WORKERS", "ATHENA_QUALIFICATION_TMPFS")


def available_memory():
    limits = []
    cg = Path("/sys/fs/cgroup")
    try:
        limits.append(int((cg/"memory.max").read_text())-int((cg/"memory.current").read_text()))
    except (OSError, ValueError):
        try:
            limits.append(int((cg/"memory/memory.limit_in_bytes").read_text())-
                          int((cg/"memory/memory.usage_in_bytes").read_text()))
        except (OSError, ValueError):
            pass
    try:
        kb = next(line.split()[1] for line in Path("/proc/meminfo").read_text().splitlines()
                  if line.startswith("MemAvailable:"))
        limits.append(int(kb) << 10)
    except (OSError, ValueError, StopIteration):
        pass
    return max(0,min(limits)) if limits else None


def memory_slots(active=0):
    available = available_memory()
    return active + available//_MEMORY_PER_WORKER if available is not None else None


def workers(count):
    """One process per independent job, within affinity, quota and available memory."""
    n = min(count, len(os.sched_getaffinity(0)))
    cg = Path("/sys/fs/cgroup")
    try:
        quota, period = (cg/"cpu.max").read_text().split()
        if quota != "max":
            n = min(n, int(quota)//int(period))
    except (OSError, ValueError, ZeroDivisionError):
        try:
            quota = int((cg/"cpu/cpu.cfs_quota_us").read_text())
            period = int((cg/"cpu/cpu.cfs_period_us").read_text())
            if quota > 0:
                n = min(n, quota//period)
        except (OSError, ValueError, ZeroDivisionError):
            pass
    configured = os.environ.get("ATHENA_QUALIFICATION_WORKERS", "")
    if configured:
        limit = int(configured)
        if not 1 <= limit <= 4096:
            raise ValueError("ATHENA_QUALIFICATION_WORKERS must be between 1 and 4096")
        n = min(n,limit)
    headroom = memory_slots()
    if headroom is not None:
        n = min(n,headroom)
    return max(1,n)


def scratch_location(slots):
    """Only disposable test trees may use RAM, never a live ledger or runtime."""
    default = "auto" if re.fullmatch("[0-9a-f]{40}",Path.cwd().name) else "disk"
    mode = os.environ.get("ATHENA_QUALIFICATION_TMPFS",default)
    if mode not in ("disk","auto","ram"):
        raise ValueError("ATHENA_QUALIFICATION_TMPFS must be disk, auto or ram")
    if mode == "disk":
        return None,"disk"
    ram = Path("/dev/shm")
    try:
        mounted = any(line.split(" - ", 1)[0].split()[4] == str(ram)
                      and line.split(" - ",1)[1].split()[0] == "tmpfs"
                      for line in Path("/proc/self/mountinfo").read_text().splitlines())
        space = os.statvfs(ram)
        # Engineering requires at least 1 GiB free. Reserve extra space
        # for concurrent fixtures, and leave ample memory for worker processes.
        reserve = (1 << 30) + slots * (32 << 20)
        available = available_memory()
        if (mounted and not ram.is_symlink() and os.access(ram,os.W_OK)
                and space.f_bavail * space.f_frsize >= reserve
                and available is not None and available >= reserve + slots*_MEMORY_PER_WORKER):
            return str(ram),"ram"
    except (OSError,ValueError,IndexError):
        pass
    print("ATHENA · RAM fixtures unavailable or too small; using staged disk fixtures",flush=True)
    return None,"disk"


def group_cases(discovered):
    modules = defaultdict(list)
    for case in discovered:
        modules[type(case).__module__].append(case)
    groups = {}
    for module,group in modules.items():
        if all(case.id().rsplit(".",1)[0] in _SPLIT
               and case.id().rsplit(".",1)[1] in _SPLIT[case.id().rsplit(".",1)[0]]
               and getattr(type(case).setUpClass,"__func__",None) is unittest.TestCase.setUpClass.__func__
               and getattr(type(case).tearDownClass,"__func__",None) is unittest.TestCase.tearDownClass.__func__
               for case in group):
            mod = sys.modules.get(module)
            if mod and not any(hasattr(mod,name) for name in ("setUpModule","tearDownModule")):
                groups.update((case.id(),[case]) for case in group)
                continue
        groups[module] = group
    return groups,len(modules)


def history():
    value = os.environ.get("ATHENA_QUALIFICATION_HISTORY")
    if not value:
        return {}
    try:
        with open(value,encoding="utf8") as stream:
            data = json.loads(stream.read(2_000_001))
        if not isinstance(data,dict):
            return {}
        return {row["id"]:row["wall"] for row in data.get("tests",[])
                if isinstance(row,dict) and isinstance(row.get("id"),str)
                and row.get("outcome") in ("passed","failed","error")
                and type(row.get("wall")) in (int,float)
                and math.isfinite(row["wall"]) and 0 <= row["wall"] <= 1800}
    except (OSError,ValueError,TypeError,KeyError,OverflowError,RecursionError):
        return {}


def schedule(groups, observations):
    def cost(case):
        if case.id() == _ACL_CASE:
            return max(_ACL_COST_FLOOR,observations.get(case.id(),0))
        if case.id() in observations:
            return max(.001,observations[case.id()])
        return _COST.get(case.id().rsplit(".",1)[-1],.5)
    return sorted(groups,key=lambda key:(sum(cost(c) for c in groups[key]),key))


def cases(suite):
    for item in suite:
        if isinstance(item,unittest.TestSuite):
            yield from cases(item)
        else:
            yield item


def counters():
    # Process CPU and reaped child CPU. Kernel I/O counters include cache
    # effects; unavailable counters remain unknown rather than zero.
    cpu = 0.0
    for who in (resource.RUSAGE_SELF,resource.RUSAGE_CHILDREN):
        usage = resource.getrusage(who)
        cpu += usage.ru_utime+usage.ru_stime
    io = {}
    try:
        io = {k:int(v) for k,v in (line.split(":",1) for line in
                Path("/proc/self/io").read_text().splitlines())}
    except (OSError,ValueError):
        pass
    return time.monotonic(),cpu,io


# Only known, explicit reasons receive a category. Unknown reasons remain
# unclassified; no reason is allowed to turn a skipped test into a pass.
_SKIP_CATEGORIES = {
    "Hosted runner LAN only": "expected hosted-runner environment",
    "dedicated PostgreSQL fixture required": "PostgreSQL fixture unavailable",
    "dedicated PostgreSQL required": "PostgreSQL fixture unavailable",
    "optional DuckDB integration": "DuckDB coverage unavailable",
    "Node.js is unavailable for the dashboard behaviour test": "Node.js coverage unavailable",
    "Node.js is unavailable for dashboard behavior test": "Node.js coverage unavailable",
    "Filesystem does not support POSIX ACLs": "POSIX ACL coverage unavailable",
    "Insufficient host memory for bounded real fixture comparison": "memory fixture unavailable",
}


def skip_coverage(metrics):
    categories={}
    for row in metrics:
        if row["outcome"]=="skipped":
            category=row.get("skip_category","unclassified skip")
            categories[category]=categories.get(category,0)+1
    return categories


def run_module(group, scratch):
    os.setsid()
    signal.signal(signal.SIGTERM,signal.SIG_DFL)
    os.nice(5)
    tempfile.tempdir = os.environ["TMPDIR"] = str(scratch)
    # The parent renderer retains the live lifecycle/timing metadata. Test
    # processes and their descendants must not inherit it: otherwise tests
    # depend on a real installation's history, stages and receipt counters.
    # Clear the entire private UI namespace so future UI settings are isolated.
    for name in tuple(os.environ):
        if name in _ENV or name.startswith("ATHENA_UI_"):
            os.environ.pop(name,None)

    class Progress(unittest.TextTestResult):
        skipped_cases = 0

        def startTest(self, test):
            super().startTest(test)
            (scratch/"current").write_text(test.id())
            self.begin = counters()

        def stopTest(self,test):
            end = counters()
            start = self.begin
            outcome = "passed"
            skip_category = None
            if any(t is test or getattr(t,"test_case",None) is test for t,_ in self.errors):
                outcome = "error"
            elif any(t is test or getattr(t,"test_case",None) is test for t,_ in self.failures):
                outcome = "failed"
            elif any(t is test for t,_ in self.skipped):
                outcome = "skipped"
                self.skipped_cases += 1
                reason=next(reason for t,reason in self.skipped if t is test)
                skip_category=_SKIP_CATEGORIES.get(reason,"unclassified skip")
            elif any(t is test for t,_ in self.expectedFailures):
                outcome = "expected failure"
            elif test in self.unexpectedSuccesses:
                outcome = "unexpected success"
            def delta(key):
                if key in start[2] and key in end[2]:
                    return max(0,end[2][key]-start[2][key])
                return None
            row = dict(id=test.id(),wall=max(0,end[0]-start[0]),cpu=max(0,end[1]-start[1]),
                       read_bytes=delta("read_bytes"),write_bytes=delta("write_bytes"),
                       read_chars=delta("rchar"),write_chars=delta("wchar"),outcome=outcome)
            # A fixed set of optional phase observations from the real ACL
            # fixture, not input to qualification or the watchdog.
            if test.id() == _ACL_CASE:
                phases = getattr(test,"qualification_phases",{})
                row["phases"] = {k:v for k,v in phases.items()
                                 if k in ("acl_probe","fresh_environment","reuse_environment","fsync","fsync_calls")
                                 and type(v) in (int,float) and math.isfinite(v) and v>=0}
            if skip_category is not None:
                row["skip_category"]=skip_category
            with (scratch/"metrics").open("a") as stream:
                stream.write(json.dumps(row,allow_nan=False)+"\n")
            super().stopTest(test)

    with (scratch/"log").open("w") as log:
        os.dup2(log.fileno(),1)
        os.dup2(log.fileno(),2)
        result = unittest.TextTestRunner(stream=log,resultclass=Progress,verbosity=1).run(unittest.TestSuite(group))
        if result.testsRun != len(group) or not result.wasSuccessful():
            raise SystemExit(1)
        (scratch/"result").write_text(json.dumps([result.testsRun,result.skipped_cases]))


def _current(scratch, name):
    path = scratch/"current"
    return (path.read_text() or name) if path.exists() else name


def _cancel(active):
    # Give all suites a shared grace period. Include test subprocesses that
    # might otherwise outlive their worker and keep the installer waiting.
    running = [p for p,_,_ in active.values() if p.is_alive()]
    for process in running:
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            # Cancellation may race the new worker's setsid().
            process.kill()
    # Wait without reaping leaders until every group has been signalled.
    # Otherwise a recycled PID could identify an unrelated process group.
    pending = {p.sentinel for p in running}
    deadline = time.monotonic()+1
    while pending and time.monotonic() < deadline:
        pending.difference_update(wait(pending,timeout=max(0,deadline-time.monotonic())))
    for process in running:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    deadline = time.monotonic()+1
    for process in running:
        process.join(timeout=max(0,deadline-time.monotonic()))


def _read_metrics(scratch):
    result = []
    try:
        for line in (scratch/"metrics").read_text().splitlines():
            try:
                result.append(json.loads(line))
            except ValueError:
                pass
    except OSError:
        pass
    return result


def _report(summary):
    name = os.environ.get("ATHENA_QUALIFICATION_REPORT")
    if not name:
        return
    try:
        path = Path(name).absolute()
        if path.is_symlink():
            raise ValueError("qualification report is linked")
        with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
            file = Path(tmp)/"report"
            file.write_text(json.dumps(summary,allow_nan=False)+"\n",encoding="utf8")
            file.replace(path)
    except (OSError,ValueError,TypeError) as exc:
        # Telemetry is observational and must not bypass or block any check.
        print("ATHENA · Could not store qualification metrics:",type(exc).__name__,file=sys.stderr)


def qualify(*, suite_timeout=600):
    active = {}
    metrics = []
    peak = count = done = skipped = 0
    expected_ids = []
    storage = "disk"
    start = time.monotonic()
    preparation = 0.0
    passed = False
    failure = None
    view=View()
    try:
        print("ATHENA · Preparing release qualification · ETA unknown",flush=True)
        groups,module_count = group_cases(cases(unittest.defaultTestLoader.discover("tests")))
        if not groups:
            raise RuntimeError("No installer checks discovered")
        count = sum(map(len,groups.values()))
        expected_ids = [c.id() for group in groups.values() for c in group]
        slots = workers(len(groups))
        location,storage = scratch_location(slots)
        print(f"ATHENA · {count} checks across {module_count} suites · {len(groups)} jobs · "
              f"{slots} parallel workers · {storage} fixtures",flush=True)
        if view.enabled:
            view.update("Release qualification",0,count)
        context = multiprocessing.get_context("fork")
        queue = schedule(groups, history())
        report = time.monotonic() + 2
        sample_due = 0
        dynamic = slots
        with tempfile.TemporaryDirectory(prefix="athena-qualification-",dir=location) as root:
            # Only the audited relationship class has this pure fixture seed.
            # Its immutable results are copied on write by forked test workers.
            if any(key.startswith("test_relationship_lab.RelationshipTests.") for key in groups):
                seed = getattr(sys.modules["test_relationship_lab"],"qualification_seed",None)
                if seed:
                    stamp = time.monotonic()
                    seed()
                    preparation = time.monotonic()-stamp
            try:
                while queue or active:
                    now = time.monotonic()
                    # Finish cleanup before the outer 1800-second installer watchdog.
                    if now-start >= 1700:
                        raise RuntimeError("Installation qualification exceeded total time budget")
                    if now >= sample_due:
                        headroom = memory_slots(len(active))
                        dynamic = max(1,min(slots,headroom)) if headroom is not None else slots
                        sample_due = now+1
                    while queue and len(active)<dynamic:
                        name = queue.pop()
                        scratch = Path(tempfile.mkdtemp(dir=root))
                        process = context.Process(target=run_module,args=(groups[name],scratch))
                        process.start()
                        active[name] = (process,scratch,time.monotonic())
                        peak = max(peak,len(active))
                    ready = set(wait([p.sentinel for p,_,_ in active.values()],timeout=.04)) if active else set()
                    for name,(process,scratch,started) in list(active.items()):
                        if process.sentinel not in ready:
                            if time.monotonic()-started >= suite_timeout:
                                raise RuntimeError(
                                    f"Installation timed out after {suite_timeout}s in {_current(scratch,name)}")
                            continue
                        process.join()
                        del active[name]
                        rows=_read_metrics(scratch)
                        metrics.extend(rows)
                        for row in rows:
                            if row.get("id")==_ACL_CASE and row.get("phases"):
                                phases=row["phases"]
                                detail=" · ".join(f"{key}={value:.3f}s" if key!="fsync_calls" else
                                                  f"{key}={value:.0f}" for key,value in phases.items())
                                print(f"ATHENA · Real filesystem ACL qualification · {detail}",flush=True)
                        if process.exitcode or not (scratch/"result").exists():
                            view.finish()
                            # Preserve an actionable identity even if the
                            # bounded traceback tail omits the unittest header.
                            failed=[row["id"] for row in rows
                                    if isinstance(row,dict) and isinstance(row.get("id"),str)
                                    and row.get("outcome") in ("failed","error","unexpected success")]
                            for test_id in failed[:4]:
                                print(f"ATHENA · Failed check: {test_id}",file=sys.stderr,flush=True)
                            if not failed:
                                print(f"ATHENA · Failed check: {_current(scratch,name)}",file=sys.stderr,flush=True)
                            if (scratch/"log").is_file():
                                print((scratch/"log").read_text(errors="replace")[-5000:],file=sys.stderr)
                            raise RuntimeError(f"Installation stopped in {name}")
                        checked, omitted = json.loads((scratch/"result").read_text())
                        done += checked
                        skipped += omitted
                    now = time.monotonic()
                    if active and now >= report:
                        name = min(active,key=lambda k:active[k][2])
                        task = _current(active[name][1],name)
                        in_progress = sum(len(_read_metrics(s)) for _,s,_ in active.values())
                        if view.enabled:
                            view.update("Release qualification",done+in_progress,count,
                                        detail=f"{len(active)} active · {task}")
                        else:
                            print(f"ATHENA · {done+in_progress}/{count} checks completed · {len(active)} active · "
                                  f"{now-start:.1f}s · {task}",flush=True)
                        report = now+3
            finally:
                _cancel(active)
                for _,scratch,_ in active.values():
                    metrics.extend(_read_metrics(scratch))
        if done != count or sorted(r["id"] for r in metrics) != sorted(expected_ids):
            raise RuntimeError("Incomplete installation checks")
        passed = True
        if view.enabled:
            view.update("Release qualification",done,count,finished=True)
        print(f"ATHENA · {done-skipped} passed · {skipped} skipped · {time.monotonic()-start:.1f}s",flush=True)
        categories=skip_coverage(metrics)
        expected=categories.get("expected hosted-runner environment",0)
        unknown=categories.get("unclassified skip",0)
        print(f"ATHENA · Qualification coverage · {expected} expected environmental skips · "
              f"{skipped-expected-unknown} unavailable coverage · {unknown} unclassified",flush=True)
        for category,n in sorted(categories.items()):
            print(f"ATHENA · Qualification skip · {n} {category}",flush=True)
    except BaseException as exc:
        failure = type(exc).__name__
        raise
    finally:
        view.finish()
        _report(dict(schema=1,revision=Path.cwd().name,elapsed=time.monotonic()-start,
                     preparation=preparation,workers=peak,storage=storage,tests=metrics,
                     expected=count,passed=passed,failure=failure,skip_coverage=skip_coverage(metrics),
                     missing=sorted(set(expected_ids)-{r["id"] for r in metrics})))


def _terminated(_signum,_frame):
    raise SystemExit("Installation qualification interrupted")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM,_terminated)
    qualify()
