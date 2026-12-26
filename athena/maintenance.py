"""Managed software updates. Only the local launcher can opt out or pin a version."""
from contextlib import closing
import json
from pathlib import Path
import runpy
import secrets
import sqlite3
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlsplit

from . import updates, workspace as w

INTERVAL = 15 * 60


def enabled(base):
    marker = base / "updates.off"
    return not (marker.is_symlink() or marker.exists())


def write(base, name, text):
    with tempfile.TemporaryDirectory(dir=base) as tmp:
        stage = Path(tmp) / "record"
        stage.write_text(text + "\n", encoding="ascii")
        stage.replace(base / name)


def read(base, name):
    path = base / name
    if path.is_symlink():
        raise ValueError("linked update state")
    return path.read_text(encoding="ascii").strip() if path.is_file() else ""


def status(base):
    data = json.loads(read(base, "updates.json") or "{}")
    return dict(data, enabled=enabled(base), interval_seconds=INTERVAL)


def report(base, result, revision=None):
    data = dict(checked=int(time.time()), result=result, revision=revision)
    write(base, "updates.json", json.dumps(data))
    print("ATHENA software update", result, revision or "", flush=True)


def running(base):
    with closing(sqlite3.connect((base / "director.db").as_uri() + "?mode=ro", uri=True)) as db:
        return db.execute("SELECT mode FROM director WHERE id=1").fetchone() == ("running",)


class Scheduler:
    """Spawn a separate supervisor so it can outlive the dashboard being replaced."""
    def __init__(self, base):
        self.base = base
        self.session = secrets.token_hex(16)
        self.child = None
        self.due = time.monotonic() + 30
        write(base, "dashboard.session", self.session)

    def tick(self):
        now = time.monotonic()
        if now < self.due or (self.child and self.child.poll() is None):
            return
        self.due = now + INTERVAL
        try:
            if (w.ROOT.parent != self.base / "versions" or not enabled(self.base)
                    or not running(self.base) or (self.base / "shutdown").exists()):
                return
            self.child = subprocess.Popen(
                [sys.executable, "-B", "-S", "-m", "athena.maintenance", self.session],
                cwd=w.ROOT, stdin=subprocess.DEVNULL, start_new_session=True)
        except (OSError, sqlite3.Error) as exc:
            print("Update check deferred", type(exc).__name__, flush=True)

    def close(self):
        # Never wait for the supervisor here. It may be waiting for our lock.
        (self.base / "dashboard.session").unlink(missing_ok=True)


def upgrade(base, session):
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
                and w.active(base) and running(base))

    if not eligible():
        return
    root = base.parent.parent
    sha = updates.candidate(root, w.ROOT.name)
    if not sha:
        report(base, "No eligible update")
        return
    if read(base, "updates.failed") == sha:
        report(base, "Waiting for a newer build after failed startup", sha)
        return
    report(base, "Testing", sha)
    target = app["materialize"](root, versions, sha)
    app["compatible"](base, target)
    subprocess.run([sys.executable, "-B", "-S", "-m", "athena", "doctor", "--read-only"],
                   cwd=target.parent, check=True, timeout=600)
    # An operator can stop, opt out or replace the session throughout staging.
    with w.exclusive(base, "installation"):
        if not eligible() or w.git(root, "rev-parse", updates.REMOTE) != sha:
            report(base, "Session or revision changed during checks", sha)
            return
        endpoint = read(base, "dashboard.url")
        address = urlsplit(endpoint).hostname
        if not address or endpoint != f"http://{address}:8789/":
            raise ValueError("unexpected managed endpoint")
        mode = "local" if address == "127.0.0.1" else address
        if app["selected_address"](target.parent, mode) != address or not eligible():
            return
        report(base, "Draining workers", sha)
        app["drain"](base, address, managed=True)
        (base / "shutdown").unlink(missing_ok=True)
        try:
            app["switch"](link, target)
            app["launch"](target.parent, base, address, supervised=True)
        except Exception:
            # Restore service before recording diagnostics, even on a full disk.
            if link.resolve() != current:
                app["switch"](link, current)
            app["launch"](current.parent, base, address, supervised=True)
            write(base, "updates.failed", sha)
            report(base, "Startup failed, previous version restored", sha)
            return
        app["switch"](versions / "previous", current)
        report(base, "Installed and resumed", sha)


def main(session):
    base = w.home()
    with w.exclusive(base, "updater"):
        try:
            upgrade(base, session)
        except (OSError, RuntimeError, ValueError, sqlite3.Error, subprocess.SubprocessError) as exc:
            report(base, "Update deferred · " + type(exc).__name__)


if __name__ == "__main__":
    main(sys.argv[1])
