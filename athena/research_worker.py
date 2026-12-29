"""One claimed technical comparison, guarded and isolated from peer trials."""
import json
import math
import os
import subprocess
import sys
import tempfile
import time

from . import next_phase as phase, workspace as w, discovery
from .deep_dive import _save_json


def _target(base, job):
    stamp = job["stamp"]
    if type(stamp) is not int or stamp <= 0:
        raise ValueError("Invalid research attempt stamp")
    folder = "research-followups" if job["params"] else "next-phase-research"
    return base / folder / f"study-{stamp}.json"


def _claim(job):
    return dict(claim=job["id"], topic=job["topic"], params=job["params"],
                revision=job["revision"], lab_pin=job.get("lab_pin"),
                parent=job.get("parent"), depth=job.get("depth", 0),
                attempt=job.get("attempts", 1))


def _implementation(base, job):
    topic, pin = job["topic"], job.get("lab_pin")
    if job["revision"] != w.ROOT.name or topic not in phase.TOPICS and topic!=discovery.TOPIC:
        raise RuntimeError("Research revision or question changed")
    lab = None if topic==discovery.TOPIC else phase.owner_lab(topic)
    if lab:
        if not pin or phase.checked_pin(base, lab) != pin:
            raise RuntimeError(f"{lab} pin changed")
        if topic in phase.LEGACY_TOPICS:
            return base/"trees"/lab, pin["revision"]
    elif pin is not None:
        raise RuntimeError("Unexpected laboratory pin")
    return w.ROOT, w.ROOT.name


def _compare(job, arms):
    if job["topic"]==discovery.TOPIC:
        return discovery.compare(job["params"],arms)
    if job["params"]:
        from . import investigations
        return investigations.compare(job["topic"], job["params"], arms)
    return phase.compare(job["topic"], arms)


def recover(base, job):
    """Reconcile a completed report if its ledger commit was interrupted."""
    try:
        path = _target(base, job)
        if path.parent.is_symlink():
            return None
        row = phase.q.read_report(path)
        if (not row or row.get("id") != path.stem
                or any(row.get(k) != v for k, v in _claim(job).items())
                or row.get("checksum") != phase.digest({k:v for k,v in row.items() if k!="checksum"})
                or not isinstance(row.get("arms"), list)
                or type(row.get("time")) not in (int, float) or not math.isfinite(row["time"])
                or row.get("implementation_revision") != _implementation(base, job)[1]):
            return None
        decision = _compare(job, row["arms"])
        if "gain" in decision and decision == row.get("decision"):
            return row
    except (ValueError, RuntimeError, OSError, KeyError, TypeError, OverflowError, subprocess.SubprocessError):
        pass
    return None


def _probe(job, cwd, scratch, arm, lock, deadline):
    params = job["params"]
    args = (["athena.investigations", job["topic"], json.dumps(params, allow_nan=False), arm]
            if params else ["athena.next_phase", "--probe", job["topic"], arm])
    if job["topic"]==discovery.TOPIC:
        args=["athena.discovery",json.dumps(params,allow_nan=False),arm]
    now = time.monotonic()
    if now >= deadline:
        raise RuntimeError("Study deadline reached")
    # The guardian retains the cohort's exclusion lock until its child process
    # group has been reaped, including if the director exits unexpectedly.
    cmd = [sys.executable, "-B", "-S", str(w.ROOT/"athena/deep_dive_guard.py"),
           str(min(now + 20, deadline)), sys.executable, "-B", "-S", "-m", *args]
    with subprocess.Popen(cmd, cwd=cwd, env={**os.environ, "TMPDIR":scratch},
                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, start_new_session=True,
                          pass_fds=(lock.fileno(),)) as guard:
        output, _ = guard.communicate()
    if guard.returncode or len(output) > 65536:
        raise RuntimeError(f"Bounded arm {arm} failed or timed out")
    try:
        report = json.loads(output)
        # Reject non-finite values in nested details before retaining a report.
        json.dumps(report, allow_nan=False)
    except (ValueError, RecursionError) as exc:
        raise RuntimeError("Malformed arm report") from exc
    if (not isinstance(report, dict) or report.get("protocol") != phase.PROTOCOL
            or report.get("arm") != arm or report.get("topic", job["topic"]) != job["topic"]):
        raise RuntimeError("Probe identity or protocol mismatch")
    return report


def retain_report(base, job, row):
    """Recover a report file when the direct receipt handoff itself fails."""
    path = _target(base, job)
    folder = w.private(base, path.parent.name)
    # A retained historical report is immutable across handoff retries.
    if path.exists() or path.is_symlink():
        if recover(base, job) != row:
            raise RuntimeError("Attempt already recorded without a matching complete result")
        return
    _save_json(folder, path.name, row)


def perform(base, job, lock, progress, *, retain_success=True):
    """Execute a comparison; a direct receipt handoff may replace its duplicate file."""
    path = _target(base, job)
    folder = w.private(base, path.parent.name)
    if path.exists() or path.is_symlink():
        previous = recover(base, job)
        if previous:
            return previous
        raise RuntimeError("Attempt already recorded without a matching complete result")
    row = dict(_claim(job), id=path.stem, arms=[], replay_leads=[], implementation_revision=None,
               decision=dict(supported=False, reason="Interrupted study"))
    try:
        deadline = time.monotonic() + job["seconds"]
        with tempfile.TemporaryDirectory(dir=folder, prefix="probe-") as scratch:
            for step, arm in enumerate("ABBA", 1):
                cwd, revision = _implementation(base, job)
                row["implementation_revision"] = revision
                progress(step)
                report = _probe(job, cwd, scratch, arm, lock, deadline)
                row["arms"].append(report)
                if step == 1 and not job["params"]:
                    # Only a matching question can supply an applicable lead.
                    # Avoid checking unrelated labs' worktrees in every worker.
                    pins = {"LAB-004":None, "LAB-005":None}
                    lab = phase.owner_lab(job["topic"])
                    if lab:
                        pins[lab] = job["lab_pin"]
                    context = phase.phase_knowledge.replay_context(
                        job["topic"], report, revision, row["lab_pin"])
                    leads = phase.phase_knowledge.matching_leads(
                        (item["contract"] for item in phase.evidence(base, pins)), context)
                    row["replay_leads"] = [item["discovery_id"] for item in leads]
            _implementation(base, job)
            decision = _compare(job, row["arms"])
            if "gain" not in decision:
                raise RuntimeError(decision["reason"])
        row["decision"] = decision
    except Exception as exc:
        reason = str(exc)[:200] if isinstance(exc, RuntimeError) else type(exc).__name__
        row["decision"] = dict(supported=False, reason=reason)
        raise RuntimeError(reason) from exc
    finally:
        row["time"] = time.time()
        row["checksum"] = phase.digest(row)
        # Root reports retain their existing publication/transfer filename.
        # Incomplete reports are always retained for recovery and diagnostics.
        # Only a caller with a durable native receipt handoff can omit the
        # duplicate success file for a parameterized descendant.
        if retain_success or not job["params"] or "gain" not in row["decision"]:
            _save_json(folder, path.name, row)
    return row
