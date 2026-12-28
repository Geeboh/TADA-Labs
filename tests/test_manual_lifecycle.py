"""Exercise materialized installer artifacts in a disposable checkout.

Git object transport, OMP/doctor/qualification, and research execution are
fixture boundaries. The launcher, locks, version directories, SQLite ledger,
HTTP server/assets, startup subprocesses, and rollback are real.
"""
from contextlib import closing, redirect_stdout
import hashlib
from io import StringIO
from pathlib import Path
import runpy
import socket
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from athena import ledger

SOURCE = Path(__file__).resolve().parents[1]
OLD, NEW, EARLIER = "a" * 40, "b" * 40, "c" * 40

# Run the staged revision's real dashboard HTTP server, but do not create
# worktrees, run research, contact GitHub, or start paid OMP calls.
DASHBOARD_FIXTURE = """
import fcntl, signal, sys, time
from pathlib import Path
from athena import web
state = Path(sys.argv[1])
port = int(sys.argv[2])
behavior = sys.argv[3]
if behavior == 'exit':
    sys.exit(7)
if behavior == 'timeout':
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    print(f'http://127.0.0.1:{port}/', flush=True)
    time.sleep(60)
    sys.exit(8)
with (state/'dashboard.lock').open('a') as lock:
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    with web.server(state, port, lambda: None) as server:
        server.timeout = .05
        endpoint = web.url(server)
        (state/'dashboard.url').write_text(endpoint)
        print(endpoint, flush=True)
        try:
            while not (state/'shutdown').exists():
                server.handle_request()
        finally:
            (state/'dashboard.url').unlink(missing_ok=True)
"""


class ManualLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.base = self.root / ".runtime/athena"
        self.base.mkdir(parents=True)
        self.versions = self.base / "versions"
        self.link = self.root / "bin/athena"
        self.previous = self.versions / "previous"
        self.app = runpy.run_path(str(SOURCE / "athena-install"))
        self.scope = self.app["main"].__globals__
        self.stdout = self.enterContext(redirect_stdout(StringIO()))
        self.ref = OLD
        self.behavior = {}
        self.children = []
        self.addCleanup(self.stop_children)
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            self.port = listener.getsockname()[1]
        # Materialize actual versioned source bytes via a deterministic Git
        # object fixture; no real repository refs, commits or pushes are made.
        self.files = {"athena-install": (SOURCE / "athena-install").read_bytes()}
        for directory in ("athena", "docs/athena-library", "tests"):
            for file in (SOURCE / directory).rglob("*"):
                if file.is_file() and "__pycache__" not in file.parts:
                    self.files[file.relative_to(SOURCE).as_posix()] = file.read_bytes()
        self.blobs = {}
        self.entries = {}
        for revision in (OLD, NEW):
            files = self.files | {"docs/athena-library/lifecycle-fixture.txt": revision.encode()}
            entries = []
            for name, content in sorted(files.items()):
                sha = hashlib.sha1(f"blob {len(content)}\0".encode() + content).hexdigest()
                self.blobs[sha.encode()] = content
                entries.append(f"100644 blob {sha}\t{name}")
            self.entries[revision] = "\n".join(entries)
        self.qualification = Mock()
        self.enterContext(patch.dict(self.scope, {
            "HERE": self.root, "LINK": self.link, "DASHBOARD_PORT": self.port,
            "STARTUP_TIMEOUT": 5, "STARTUP_STOP_TIMEOUT": .3,
            "git": self.git, "check": Mock(), "qualify_stage": self.qualification,
        }))
        self.real_popen = subprocess.Popen
        self.enterContext(patch.object(subprocess, "run", side_effect=self.command))
        self.enterContext(patch.object(subprocess, "Popen", side_effect=self.spawn))
        self.evidence = self.base / "user-evidence.bin"

    def seed_user_state(self):
        with closing(ledger.initialize(self.base)) as db:
            ledger.control(db, {"slots": 3, "seconds": 60})
            ledger.control(db, {"topic": "terrain", "level": 3})
        self.evidence.write_bytes(b"persistent research evidence\x00\xff")

    def git(self, root, *args):
        if args[0] == "worktree":
            return "worktree " + str(self.root)
        if args[0] == "remote":
            return "https://github.com/Geeboh/TADA-Labs.git"
        if args[0] == "rev-parse":
            ref = args[-1].removesuffix("^{commit}")
            return self.ref if ref == "refs/remotes/origin/main" else ref
        if args[0] == "ls-tree":
            return self.entries[args[2]]
        raise AssertionError(args)

    def command(self, command, **kwargs):
        if command == ["git", "cat-file", "--batch"]:
            batch = b"".join(
                sha + b" blob " + str(len(self.blobs[sha])).encode() + b"\n" + self.blobs[sha] + b"\n"
                for sha in kwargs["input"].splitlines())
            return subprocess.CompletedProcess(command, 0, stdout=batch)
        if command[:3] == ["omp", "bash", "-c"]:
            return subprocess.CompletedProcess(command, 0)
        if command[-1] == "doctor":
            with closing(ledger.initialize(self.base)) as db:
                self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            return subprocess.CompletedProcess(command, 0)
        raise AssertionError(command)

    def spawn(self, command, **kwargs):
        self.assertIn("dashboard", command)
        revision = kwargs["cwd"].name
        child = self.real_popen(
            [sys.executable, "-B", "-S", "-c", DASHBOARD_FIXTURE,
             str(self.base), str(self.port), self.behavior.get(revision, "ready")], **kwargs)
        self.children.append((revision, child))
        return child

    def stop_children(self):
        (self.base / "shutdown").touch()
        for _, child in self.children:
            try:
                child.wait(timeout=3)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait(timeout=3)

    def snapshot(self):
        with closing(ledger.connect(self.base)) as db:
            return tuple(db.iterdump()), self.evidence.read_bytes()

    def successful(self, verb, revision):
        self.ref = revision
        self.app["main"]([verb, "--start", "--no-auto-update"])
        self.assertEqual(self.link.resolve(), self.versions / revision / "athena-install")
        self.assertTrue(self.app["dashboard_responds"]("127.0.0.1", 1))
        self.assertIsNone(self.children[-1][1].poll())

    def shutdown(self):
        self.app["main"](["shutdown"])
        self.children[-1][1].wait(timeout=5)

    def test_clean_repeat_upgrade_rollback_and_removal_keep_state(self):
        self.assertFalse((self.base / "director.db").exists())
        self.successful("install", OLD)
        self.seed_user_state()
        before = self.snapshot()
        self.assertFalse(self.previous.is_symlink())
        self.assertEqual((self.versions / OLD / "athena-install").read_bytes(),
                         self.files["athena-install"])
        self.successful("install", OLD)
        self.assertFalse(self.previous.is_symlink())
        self.successful("update", NEW)
        self.assertEqual(self.previous.resolve(), self.versions / OLD / "athena-install")
        self.assertEqual(self.snapshot(), before)
        self.shutdown()
        self.ref = OLD
        self.app["main"](["rollback"])
        self.assertEqual(self.link.resolve(), self.versions / OLD / "athena-install")
        self.assertEqual(self.previous.resolve(), self.versions / NEW / "athena-install")
        self.app["main"](["uninstall"])
        self.assertFalse(self.link.is_symlink())
        self.assertTrue((self.versions / OLD / "athena-install").is_file())
        self.assertTrue((self.versions / NEW / "athena-install").is_file())
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.qualification.call_count, 4)

    def failed_update(self, behavior, message):
        self.successful("install", OLD)
        self.seed_user_state()
        self.previous.symlink_to(self.versions / EARLIER / "athena-install")
        before = self.snapshot()
        self.ref = NEW
        self.behavior[NEW] = behavior
        self.stdout.truncate(0)
        self.stdout.seek(0)
        with self.assertRaisesRegex(RuntimeError, message):
            self.app["main"](["update", "--start", "--auto-update"])
        self.assertEqual(self.link.resolve(), self.versions / OLD / "athena-install")
        self.assertEqual(self.previous.readlink(), self.versions / EARLIER / "athena-install")
        self.assertTrue((self.base / "updates.off").exists())
        self.assertEqual((self.base / "updates.failed").read_text().strip(), NEW)
        self.assertEqual((self.base / "dashboard.network").read_text(), "local\n")
        self.assertNotIn("Installed ", self.stdout.getvalue())
        self.assertEqual(self.children[-2][0], NEW)
        self.assertIsNotNone(self.children[-2][1].poll())
        self.assertEqual(self.children[-1][0], OLD)
        self.assertTrue(self.app["dashboard_responds"]("127.0.0.1", 1))
        self.assertEqual(self.snapshot(), before)

    def test_failed_upgrade_exit_restores_service(self):
        self.failed_update("exit", "startup failed")

    def test_failed_upgrade_timeout_restores_service(self):
        self.failed_update("timeout", "Timed out")

    def test_failure_while_stopped_restores_link_without_starting_old_version(self):
        self.successful("install", OLD)
        self.shutdown()
        self.ref = NEW
        self.behavior[NEW] = "exit"
        before = len(self.children)
        with self.assertRaisesRegex(RuntimeError, "startup failed"):
            self.app["main"](["update", "--start"])
        self.assertEqual(len(self.children), before + 1)
        self.assertEqual(self.link.resolve(), self.versions / OLD / "athena-install")
        self.assertFalse(self.previous.is_symlink())
        self.assertTrue((self.base / "shutdown").exists())

    def test_recovery_failure_is_reported_without_reactivating_candidate(self):
        self.successful("install", OLD)
        self.ref = NEW
        self.behavior.update({OLD: "exit", NEW: "exit"})
        with self.assertRaisesRegex(RuntimeError, "Activation failed:.*recovery failed:"):
            self.app["main"](["update", "--start"])
        self.assertEqual(self.link.resolve(), self.versions / OLD / "athena-install")
        self.assertFalse(self.previous.is_symlink())
        self.assertTrue(all(child.poll() is not None for _, child in self.children))

    def failed_first_install(self, behavior, message):
        self.seed_user_state()
        before = self.snapshot()
        self.behavior[OLD] = behavior
        with self.assertRaisesRegex(RuntimeError, message):
            self.app["main"](["install", "--start", "--no-auto-update"])
        self.assertFalse(self.link.is_symlink())
        self.assertFalse(self.previous.is_symlink())
        self.assertFalse((self.base / "updates.off").exists())
        self.assertFalse((self.base / "dashboard.network").exists())
        self.assertIsNotNone(self.children[-1][1].poll())
        self.assertFalse(self.app["dashboard_responds"]("127.0.0.1", .2))
        self.assertEqual(self.snapshot(), before)

    def test_failed_first_install_exit_removes_launcher(self):
        self.failed_first_install("exit", "startup failed")

    def test_failed_first_install_timeout_removes_launcher(self):
        self.failed_first_install("timeout", "Timed out")
