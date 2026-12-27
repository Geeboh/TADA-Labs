"""Parallel, fail-closed installer checks. Always run in a fresh Linux interpreter."""
from collections import defaultdict
from multiprocessing.connection import wait
from pathlib import Path
import json
import multiprocessing
import os
import signal
import sys
import tempfile
import time
import unittest


def workers(count):
    """One process per independent suite, within affinity, quota and available memory."""
    n = min(count, len(os.sched_getaffinity(0)))
    cg = Path("/sys/fs/cgroup")
    try:
        quota, period = (cg/"cpu.max").read_text().split()
        if quota != "max":
            n = min(n, int(quota)//int(period))
    except (OSError, ValueError, ZeroDivisionError):
        pass
    try:
        n = min(n, (int((cg/"memory.max").read_text())-int((cg/"memory.current").read_text()))//(192<<20))
    except (OSError, ValueError):
        pass
    try:
        available = next(line.split()[1] for line in Path("/proc/meminfo").read_text().splitlines()
                         if line.startswith("MemAvailable:"))
        n = min(n,int(available)//(192<<10))
    except (OSError, ValueError, StopIteration):
        pass
    return max(1,n)


def cases(suite):
    for item in suite:
        if isinstance(item,unittest.TestSuite):
            yield from cases(item)
        else:
            yield item


def run_module(group, scratch):
    # Module and class fixtures remain together. Mock patches stay in the child.
    os.setsid()
    os.nice(5)
    tempfile.tempdir = os.environ["TMPDIR"] = str(scratch)
    class Progress(unittest.TextTestResult):
        def startTest(self, test):
            super().startTest(test)
            (scratch/"current").write_text(test.id())
    with (scratch/"log").open("w") as log:
        os.dup2(log.fileno(),1)
        os.dup2(log.fileno(),2)
        result = unittest.TextTestRunner(stream=log,resultclass=Progress,verbosity=1).run(unittest.TestSuite(group))
        if result.testsRun != len(group) or not result.wasSuccessful():
            raise SystemExit(1)
        (scratch/"result").write_text(json.dumps([result.testsRun,len(result.skipped)]))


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


def qualify(*, suite_timeout=600):
    groups = defaultdict(list)
    for case in cases(unittest.defaultTestLoader.discover("tests")):
        groups[type(case).__module__].append(case)
    if not groups:
        raise RuntimeError("No installer checks discovered")
    count = sum(map(len,groups.values()))
    slots = workers(len(groups))
    print(f"ATHENA · {count} checks across {len(groups)} suites · {slots} parallel workers",flush=True)
    context = multiprocessing.get_context("fork")
    # Start long-running suites first so short ones can fill in around them.
    queue = sorted(groups,key=lambda k:(k in {"test_methods","test_relationship_lab","test_resilience",
                                               "test_publications","test_engineering_forge",
                                               "test_qualification"}, len(groups[k])))
    active = {}
    done = skipped = 0
    start = time.monotonic()
    report = start + 2
    with tempfile.TemporaryDirectory() as root:
        try:
            while queue or active:
                while queue and len(active)<slots:
                    name = queue.pop()
                    scratch = Path(tempfile.mkdtemp(dir=root))
                    process = context.Process(target=run_module,args=(groups[name],scratch))
                    process.start()
                    active[name] = (process,scratch,time.monotonic())
                for name,(process,scratch,started) in list(active.items()):
                    if process.is_alive():
                        if time.monotonic()-started >= suite_timeout:
                            raise RuntimeError(
                                f"Installation timed out after {suite_timeout}s in {_current(scratch,name)}")
                        continue
                    process.join()
                    if process.exitcode or not (scratch/"result").exists():
                        if (scratch/"log").is_file():
                            print((scratch/"log").read_text(errors="replace")[-5000:],file=sys.stderr)
                        raise RuntimeError(f"Installation stopped in {name}")
                    passed, omitted = json.loads((scratch/"result").read_text())
                    done += passed
                    skipped += omitted
                    del active[name]
                now = time.monotonic()
                if active and now >= report:
                    name = min(active,key=lambda k:active[k][2])
                    task = _current(active[name][1],name)
                    print(f"ATHENA · {done}/{count} checks in finished suites · {len(active)} active · "
                          f"{now-start:.1f}s · {task}",flush=True)
                    report = now+3
                if active:
                    time.sleep(.04)
        finally:
            _cancel(active)
    if done != count:
        raise RuntimeError("Incomplete installation checks")
    print(f"ATHENA · {done-skipped} passed · {skipped} skipped · {time.monotonic()-start:.1f}s",flush=True)


if __name__ == "__main__":
    qualify()
