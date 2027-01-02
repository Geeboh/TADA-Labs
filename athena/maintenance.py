"""Managed software updates. Only the local launcher can opt out or pin a version."""
from contextlib import closing
import errno
import json
import os
import stat
from pathlib import Path
import runpy
import re
import secrets
import sqlite3
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlsplit

from . import updates, workspace as w

INTERVAL = 15 * 60
QUALIFICATION_MODE_POLL = 30


def enabled(base):
    marker = base / "updates.off"
    return not (marker.is_symlink() or marker.exists())


def write(base, name, text):
    with tempfile.TemporaryDirectory(dir=base) as tmp:
        stage = Path(tmp) / "record"
        stage.write_text(text + "\n", encoding="ascii")
        stage.replace(base / name)


def read(base, name):
    # Atomically open the record rather than stat then reopen a disappearing
    # session/endpoint. An open descriptor remains valid across withdrawal.
    try:
        fd = os.open(base / name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return ""
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise ValueError("linked update state") from exc
        raise
    with os.fdopen(fd, "r", encoding="ascii") as stream:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError("non-regular update state")
        return stream.read().strip()


def status(base):
    data = json.loads(read(base, "updates.json") or "{}")
    return dict(data, enabled=enabled(base), interval_seconds=INTERVAL)


def report(base, result, revision=None, timings=None):
    data = dict(checked=int(time.time()), result=result, revision=revision)
    if timings is not None:
        data["timings"] = timings
    write(base, "updates.json", json.dumps(data))
    print("ATHENA software update", result, revision or "", flush=True)


def failure_code(error):
    """Retain the native conflict code without logging queries or credentials."""
    detail = type(error).__name__
    cause = error
    for _ in range(6):
        code = getattr(cause, "sqlstate", None)
        if isinstance(code, str) and re.fullmatch("[0-9A-Z]{5}", code):
            return detail + " SQLSTATE " + code
        cause = cause.__cause__ or cause.__context__
        if cause is None:
            break
    return detail


def running(base):
    from . import ledger
    with closing(ledger.connect(base,read_only=True,timeout=.25,statement_timeout=2)) as db:
        return db.execute("SELECT mode FROM director WHERE id=1").fetchone()[0] == "running"


class Scheduler:
    """Spawn a separate supervisor so it can outlive the dashboard being replaced."""
    def __init__(self, base):
        self.base = base
        self.session = secrets.token_hex(16)
        self.child = self.engineer = self.qualifier = self.deep_diver = None
        self.study_due = self.urgent_due = self.qualification_due = self.deep_dive_due = 0
        self.due = time.monotonic() + 30
        write(base, "dashboard.session", self.session)

    def engineering_tick(self):
        now = time.monotonic()
        if now < self.study_due or (self.engineer and self.engineer.poll() is None):
            return
        self.study_due = now+60
        if (w.ROOT.parent != self.base/"versions" or not enabled(self.base)
                or (self.base/"shutdown").exists() or not running(self.base)):
            return
        self.engineer = subprocess.Popen(
            [sys.executable,"-B","-S","-m","athena.engineering",self.session],
            cwd=w.ROOT,stdin=subprocess.DEVNULL,start_new_session=True)

    def qualification_tick(self):
        now = time.monotonic()
        if now < self.qualification_due or (self.qualifier and self.qualifier.poll() is None):
            return
        self.qualification_due = now+1800
        from . import qualification_study
        if qualification_study.live(self.base,self.session):
            self.qualifier = subprocess.Popen(
                [sys.executable,"-B","-S","-m","athena.qualification_study",self.session],
                cwd=w.ROOT,stdin=subprocess.DEVNULL,start_new_session=True)

    def deep_dive_tick(self):
        now=time.monotonic()
        if now<self.deep_dive_due or (self.deep_diver and self.deep_diver.poll() is None):
            return
        self.deep_dive_due=now+60
        from . import deep_dive
        if deep_dive.live(self.base,self.session):
            self.deep_diver=subprocess.Popen(
                [sys.executable,"-B","-S","-m","athena.deep_dive",self.session],
                cwd=w.ROOT,stdin=subprocess.DEVNULL,start_new_session=True)

    def tick(self):
        now = time.monotonic()
        urgent = now>=self.urgent_due and (self.base/"engineering.update").is_file()
        if (now < self.due and not urgent) or (self.child and self.child.poll() is None):
            return
        self.due = now + INTERVAL
        self.urgent_due = now+90
        try:
            if (w.ROOT.parent != self.base / "versions" or not enabled(self.base)
                    or not running(self.base) or (self.base / "shutdown").exists()):
                return
            self.child = subprocess.Popen(
                [sys.executable, "-B", "-S", "-m", "athena.maintenance", self.session],
                cwd=w.ROOT, stdin=subprocess.DEVNULL, start_new_session=True)
        except (OSError, sqlite3.Error) as exc:
            print("Update check deferred during eligibility or launch", failure_code(exc), flush=True)

    def close(self):
        # Never wait for the supervisor here. It may be waiting for our lock.
        (self.base / "dashboard.session").unlink(missing_ok=True)


def upgrade(base, session, *, progress=None):
    versions = base / "versions"
    current = w.ROOT / "athena-install"
    if w.ROOT.parent != versions or not updates.SHA.fullmatch(w.ROOT.name):
        raise ValueError("updates require an installed runtime")
    app = runpy.run_path(str(current))
    link = app["LINK"]

    def eligible():
        return (session and session == read(base, "dashboard.session")
                and link.is_symlink() and link.resolve() == current
                and enabled(base) and not (base / "shutdown").exists()
                and running(base))

    mode_due=0
    def qualification_cancel(*,force=False):
        nonlocal mode_due
        # The session/opt-out/stop predicates cancel work, not authorize it.
        # A nonblocking installation-lock probe also lets a manual lifecycle
        # owner preempt the automatic scan without waiting on the inner lease.
        if not session or session != read(base,"dashboard.session"):
            return "dashboard session withdrawn"
        if not link.is_symlink() or link.resolve()!=current:
            return "selected release changed"
        if not enabled(base):
            return "automatic updates disabled"
        if (base/"shutdown").exists():
            return "dashboard shutdown requested"
        try:
            with w.exclusive(base,"installation"):
                pass
        except RuntimeError:
            return "operator lifecycle operation owns installation"
        # A native Session includes authority/catalog qualification, so
        # never open one for every 2s cheap cancellation poll. Dashboard
        # session withdrawal is immediate; the mode-only fallback is bounded.
        now=time.monotonic()
        if force or now>=mode_due:
            if not running(base):
                return "director no longer running"
            mode_due=time.monotonic()+QUALIFICATION_MODE_POLL
        return None

    if not eligible():
        return
    root = base.parent.parent
    from . import engineering
    timings = {}
    start = time.monotonic()
    def phase(name,previous=None,revision=None):
        nonlocal start
        now = time.monotonic()
        if previous:
            timings[previous] = round(now-start,2)
        if progress is not None:
            progress.update(stage=name, revision=revision, began=now, timings=timings)
        report(base,name,revision,timings)
        start = now

    phase("Checking release")
    rollback = engineering.rollback_request(base,w.ROOT.name)
    if rollback:
        sha = rollback["base"]
        previous = versions/"previous"
        if (not previous.is_symlink() or previous.resolve()!=versions/sha/"athena-install"
                or w.git(root,"show","-s","--format=%P",w.ROOT.name)!=rollback["parent"]
                or w.git(root,"diff","--no-renames","--name-only",sha,w.ROOT.name)!=rollback["path"]):
            raise ValueError("Unexpected previous release")
    else:
        sha = updates.candidate(root, w.ROOT.name)
        if not sha:
            phase("No eligible update","Fetch and CI")
            return
        if read(base, "updates.failed") == sha or engineering.quarantined(root,base,sha):
            phase("Waiting for a newer build after failed startup or regression","Fetch and CI",sha)
            return
    if (reason:=qualification_cancel(force=True)):
        report(base,"Update cancelled · "+reason,sha)
        return
    phase("Testing previous release" if rollback else "Testing","Fetch and CI",sha)
    if rollback:
        target = app["materialize"](root, versions, sha)
        candidate_app = None
    else:
        target, candidate_app = app["stage_candidate"](root, versions, sha)
    phase("Checking ledger and branches","Staging and tests",sha)
    app["compatible"](base,target)
    if candidate_app is None:
        candidate_app = runpy.run_path(str(target))
    candidate_app["compatible"](base,target)
    if (reason:=qualification_cancel(force=True)):
        report(base,"Update cancelled · "+reason,sha)
        return
    if candidate_app.get("DOCTOR_CANCELLATION")==1:
        try:
            candidate_app["candidate_doctor"](base,target,cancel=qualification_cancel)
        except candidate_app["DoctorCancelled"] as exc:
            report(base,"Update cancelled · "+str(exc),sha)
            return
    else:
        # Legacy rollback targets retain their existing qualification and
        # post-check eligibility gate. They do not claim prompt cancellation.
        candidate_app["candidate_doctor"](base,target)
    # An operator can stop, opt out or replace the session throughout staging.
    with w.exclusive(base, "installation"):
        if not eligible() or (not rollback and w.git(root, "rev-parse", updates.REMOTE) != sha):
            report(base, "Session or revision changed during checks", sha)
            return
        endpoint = read(base, "dashboard.url")
        address = urlsplit(endpoint).hostname
        if not address or endpoint != f"http://{address}:8789/":
            raise ValueError("unexpected managed endpoint")
        mode = "local" if address == "127.0.0.1" else address
        if (app if rollback else candidate_app)["selected_address"](target.parent, mode) != address or not eligible():
            return
        if rollback and engineering.rollback_request(base,w.ROOT.name)!=rollback:
            return
        phase("Draining workers","Compatibility and doctor",sha)
        (app if rollback else candidate_app)["drain"](base, address, managed=True)
        (base / "shutdown").unlink(missing_ok=True)
        recovery=candidate_app.get("switch_with_recovery",app.get("switch_with_recovery"))
        try:
            # Current runtime owns the authoritative compatibility boundary;
            # older rollback candidates may not know about newer backends.
            app["compatible"](base,target)
            candidate_app["compatible"](base,target)
            phase("Starting verified release","Drain",sha)
            write(base,"engineering.activation",json.dumps(dict(revision=sha,time=time.time())))
            # Current code owns the receipts; candidate helper can also
            # drive a pinned legacy runtime during a forward handoff.
            if recovery is not None:
                recovery(base,link,target,current,app["guarded_switch"])
            else:
                app["guarded_switch"](base,link,target)
            candidate_app["launch"](target.parent, base, address, supervised=True)
        except Exception:
            # Restore service before recording diagnostics, even on a full disk.
            if link.resolve() != current:
                if recovery is not None:
                    recovery(base,link,current,target,app["guarded_switch"])
                else:
                    app["guarded_switch"](base,link,current)
            app["launch"](current.parent, base, address, supervised=True)
            write(base, "updates.failed", sha)
            if not rollback:
                (base/"engineering.update").unlink(missing_ok=True)
                repair = engineering.revision_record(base,sha,"merged")
                if repair and repair["base"]==w.ROOT.name:
                    write(base,"engineering.quarantine",json.dumps(repair))
            report(base, "Startup failed, previous version restored", sha)
            return
        if rollback:
            write(base,"updates.failed",w.ROOT.name)
            write(base,"engineering.quarantine",json.dumps(rollback))
        else:
            app["switch"](versions / "previous", current)
        (base/"engineering.update").unlink(missing_ok=True)
        phase("Rolled back and resumed" if rollback else "Installed and resumed","Restart",sha)


def main(session):
    base = w.home()
    with w.exclusive(base, "updater"):
        progress = dict(stage="Checking session", revision=None, began=time.monotonic(), timings={})
        try:
            upgrade(base, session, progress=progress)
        except (OSError, RuntimeError, ValueError, sqlite3.Error, subprocess.SubprocessError) as exc:
            stage = progress["stage"]
            progress["timings"][stage] = round(time.monotonic()-progress["began"], 2)
            report(base, "Update deferred · " + stage + " · " + failure_code(exc),
                   progress["revision"], progress["timings"])


if __name__ == "__main__":
    main(sys.argv[1])
