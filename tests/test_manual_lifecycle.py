"""Exercise materialized installer artifacts in a disposable checkout.

Git object transport, OMP/doctor/qualification, and research execution are
fixture boundaries. The launcher, locks, version directories, SQLite ledger,
HTTP server/assets, startup subprocesses, and rollback are real.
"""
from contextlib import closing, redirect_stdout
import fcntl
import hashlib
import json
from io import StringIO
from pathlib import Path
import runpy
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

from athena import ledger
from athena import __main__ as cli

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


class HistoryLaunchBoundary(unittest.TestCase):
    def test_startup_failure_returns_history_or_fails_closed(self):
        scope=runpy.run_path(str(SOURCE/"athena-install"))["launch"].__globals__
        with tempfile.TemporaryDirectory() as temp:
            state=Path(temp)
            (state/"ledger-backend.json").touch()
            (state/"operational-history-ever").touch()
            transfer=Mock()
            startup=Mock(side_effect=ValueError("startup failed"))
            with patch.dict(scope,dict(history_capable=lambda _:True,launch_history=transfer,
                                       _launch_dashboard=startup)):
                with self.assertRaisesRegex(ValueError,"startup failed"):
                    scope["launch"](SOURCE,state,"127.0.0.1")
                self.assertEqual([call.args[-1] for call in transfer.call_args_list],[True,False])
                transfer.reset_mock()
                transfer.side_effect=[None,ValueError("export failed")]
                with self.assertRaises(scope["HistoryRecoveryRequired"]):
                    scope["launch"](SOURCE,state,"127.0.0.1")
                self.assertEqual([call.args[-1] for call in transfer.call_args_list],[True,False])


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
        self.doctor_commands = []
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
        self.real_launch = self.scope["launch"]
        self.enterContext(patch.dict(self.scope, {
            "HERE": self.root, "LINK": self.link, "DASHBOARD_PORT": self.port,
            "launch": self.fixture_launch, "STARTUP_STOP_TIMEOUT": .3,
            "git": self.git, "check": Mock(), "qualify_stage": self.qualification,
            "runtime_python": lambda *a,**k:sys.executable,
            # This fixture exercises legacy SQLite lifecycle and a fake HTTP
            # service, not native-history admission. Dedicated history tests
            # exercise the real cutover and the production launcher fence.
            "history_capable": lambda version: False,
            "load_installer": lambda path:self.scope,
            "run_doctor": lambda command,root: subprocess.run(command,cwd=root,check=True,timeout=600),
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
            entries = self.entries[args[3] if args[1:3] == ("-r","-z") else args[2] if args[1] == "-r" else args[1]]
            if args[-2:] == ("--","athena-install"):
                return next(line for line in entries.splitlines() if line.endswith("\tathena-install"))
            return "\0".join(entries.splitlines())+"\0" if "-z" in args else entries
        raise AssertionError(args)

    def command(self, command, **kwargs):
        if command == ["git", "cat-file", "--batch"]:
            batch = b"".join(
                sha + b" blob " + str(len(self.blobs[sha])).encode() + b"\n" + self.blobs[sha] + b"\n"
                for sha in kwargs["input"].splitlines())
            return subprocess.CompletedProcess(command, 0, stdout=batch)
        if command[:3] == ["omp", "bash", "-c"]:
            return subprocess.CompletedProcess(command, 0)
        if "doctor" in command:
            self.doctor_commands.append(command)
            connection = (sqlite3.connect((self.base / "director.db").as_uri()+"?mode=ro", uri=True)
                          if command[-1] == "--read-only" else ledger.initialize(self.base))
            with closing(connection) as db:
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

    def fixture_launch(self, version, state, address, **kwargs):
        # Ordinary startups (including recovery) use the actual production
        # budget. Only a deliberately non-serving child gets a short timeout.
        behavior = self.behavior.get(version.name, "ready")
        overrides = {"STARTUP_TIMEOUT": 5} if behavior == "timeout" else {}
        with patch.dict(self.scope, overrides):
            try:
                return self.real_launch(version, state, address, **kwargs)
            except RuntimeError as exc:
                # Qualification deletes disposable directories even on error;
                # retain bounded fixture output in the test traceback.
                if behavior == "ready":
                    try:
                        with (state / "dashboard.log").open("rb") as stream:
                            stream.seek(0, 2)
                            stream.seek(max(0, stream.tell() - 8192))
                            exc.add_note("Dashboard fixture log tail:\n" +
                                         stream.read().decode(errors="replace"))
                    except OSError as log_error:
                        exc.add_note(f"Dashboard fixture log unavailable: {log_error}")
                raise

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

    def test_archive_conversion_failure_never_selects_candidate(self):
        self.successful("install", OLD)
        self.seed_user_state()
        before = self.snapshot()
        self.ref = NEW
        events = []
        def command(args, **kwargs):
            if args[-1] == "stop":
                events.append("stop")
                return subprocess.CompletedProcess(args, 0)
            if args[-1] == "cold-prepare":
                events.append("convert")
                self.assertEqual(kwargs["cwd"].name, NEW)
                self.assertTrue(self.app["running_dashboard"](self.base) is False)
                raise subprocess.CalledProcessError(1,args)
            if "doctor" in args:
                events.append("doctor")
            return self.command(args, **kwargs)
        with patch.object(subprocess, "run", side_effect=command):
            with self.assertRaises(subprocess.CalledProcessError):
                self.app["main"](["update","--archive","--start","--no-auto-update"])
        self.assertEqual(events, ["stop","convert"])
        self.assertEqual(self.link.resolve(),self.versions/OLD/"athena-install")
        self.assertEqual(self.snapshot(),before)
        self.assertFalse(self.previous.is_symlink())

    def test_manual_handoff_uses_candidate_staging_doctor_drain_and_activation(self):
        self.successful("install", OLD)
        self.seed_user_state()
        before = self.snapshot()
        self.ref = NEW
        candidate = dict(self.scope)
        for key in ("materialize","candidate_doctor","drain","activate"):
            candidate[key] = Mock(wraps=self.scope[key])
        # An old launcher's entry points would fail the update; the exact
        # selected candidate must supply all four. Existing authority checks
        # and the old recovery launcher remain available.
        with patch.dict(self.scope,{
                "load_installer": Mock(return_value=candidate),
                "materialize": Mock(side_effect=AssertionError("obsolete materialize")),
                "candidate_doctor": Mock(side_effect=AssertionError("obsolete doctor")),
                "drain": Mock(side_effect=AssertionError("obsolete drain")),
                "activate": Mock(side_effect=AssertionError("obsolete activate")),
                "guarded_switch": Mock(wraps=self.scope["guarded_switch"]),
        }):
            self.successful("update",NEW)
            self.assertEqual(self.scope["load_installer"].call_count,2)
            self.scope["guarded_switch"].assert_called_once_with(
                self.base,self.link,self.versions/NEW/"athena-install",
                authority_version=self.versions/OLD)
        candidate["materialize"].assert_called_once_with(self.root,self.versions,NEW)
        candidate["candidate_doctor"].assert_called_once()
        candidate["drain"].assert_called_once()
        candidate["activate"].assert_called_once()
        self.assertTrue(callable(candidate["activate"].call_args.kwargs["switch_guard"]))
        self.assertIs(candidate["activate"].call_args.kwargs["recovery_launch"],self.scope["launch"])
        self.assertEqual(self.snapshot(),before)

    def test_lifecycle_completion_after_installation_ownership_released(self):
        events=[]
        class Display:
            enabled=True
            def update(display,label,count,total,**kwargs):
                if label=="Completed":
                    with (self.base/"installation.lock").open("a") as witness:
                        fcntl.flock(witness,fcntl.LOCK_EX|fcntl.LOCK_NB)
                    events.append("released")
            def finish(display):
                pass
        with patch.dict(self.scope,{"terminal_view":lambda *args:Display()}):
            self.successful("install",OLD)
        self.assertEqual(events,["released"])
        timing=json.loads((self.base/"terminal-timing-v1.json").read_text())
        self.assertEqual(len(timing["seconds"]),5)

    def test_exact_separate_bootstrap_runs_new_materializer(self):
        # The production loader executes a separately sourced, exact Git
        # blob. Its materializer emits a distinct policy witness and returns
        # the same source at the immutable commit path.
        source = b"""INSTALLER_HANDOFF = 1
from pathlib import Path
def materialize(root, versions, ref):
    path = versions/ref/'athena-install'
    path.parent.mkdir()
    path.write_bytes(Path(__file__).read_bytes())
    (versions/'candidate-policy').write_text('candidate qualification')
    return path
"""
        oid=hashlib.sha1(f"blob {len(source)}\0".encode()+source).hexdigest()
        self.blobs[oid.encode()]=source
        self.entries[NEW]=f"100755 blob {oid}\tathena-install"
        self.versions.mkdir()
        with patch.dict(self.scope,{"load_installer":runpy.run_path,
                                   "materialize":Mock(side_effect=AssertionError("old qualifier"))}):
            target,app=self.app["stage_candidate"](self.root,self.versions,NEW)
            self.scope["materialize"].assert_not_called()
        self.assertEqual(target,self.versions/NEW/"athena-install")
        self.assertEqual(target.read_bytes(),source)
        self.assertEqual(app["INSTALLER_HANDOFF"],1)
        self.assertEqual((self.versions/"candidate-policy").read_text(),"candidate qualification")

    def test_candidate_blob_mismatch_fails_before_execution(self):
        self.ref=NEW
        original=self.command
        def tampered(args,**kw):
            result=original(args,**kw)
            if args==["git","cat-file","--batch"]:
                body=result.stdout
                result.stdout=body[:-2]+bytes([body[-2]^1])+body[-1:]
            return result
        with patch.object(subprocess,"run",side_effect=tampered), \
                patch.dict(self.scope,{"load_installer":Mock(side_effect=AssertionError("unverified execution"))}):
            with self.assertRaisesRegex(ValueError,"blob differs from Git"):
                self.app["main"](["install","--start"])
            self.scope["load_installer"].assert_not_called()
        self.assertFalse(self.link.exists())

    def test_missing_handoff_contract_refuses_unpinned_candidate(self):
        self.ref = NEW
        with patch.dict(self.scope,{"load_installer":Mock(return_value={})}):
            with self.assertRaisesRegex(ValueError,"handoff contract"):
                self.app["main"](["install"])
        self.assertFalse(self.link.exists())
        self.qualification.assert_not_called()

    def test_live_writer_does_not_block_read_only_doctor_or_upgrade(self):
        self.successful("install", OLD)
        self.assertEqual(self.doctor_commands[-1][-1], "doctor")
        self.seed_user_state()
        with closing(ledger.connect(self.base)) as writer:
            writer.execute("BEGIN IMMEDIATE")
            # Run the real candidate CLI read-only doctor under the writer.
            with patch.object(cli.workspace, "home", return_value=self.base), \
                    patch.object(cli.workspace, "guard"), \
                    patch.object(sys, "argv", ["athena", "doctor", "--read-only"]), \
                    patch.object(ledger, "initialize", side_effect=AssertionError("unexpected schema write")):
                cli.main()
            self.successful("update", NEW)
            self.assertEqual(self.doctor_commands[-1][-2:], ["doctor", "--read-only"])
            writer.rollback()

    def test_read_only_doctor_on_additive_legacy_schema(self):
        self.seed_user_state()
        with closing(ledger.connect(self.base)) as db:
            with db:
                db.execute("DROP TABLE method_rounds")
                db.execute("DROP TABLE field_labs")
        with patch.object(cli.workspace, "home", return_value=self.base), \
                patch.object(cli.workspace, "guard"), \
                patch.object(sys, "argv", ["athena", "doctor", "--read-only"]):
            cli.main()
        with closing(ledger.connect(self.base)) as db:
            self.assertIsNone(db.execute("SELECT 1 FROM sqlite_master WHERE name='method_rounds'").fetchone())

    def test_legacy_doctor_requires_explicit_offline_transition(self):
        self.seed_user_state()
        legacy = self.root / "legacy"
        (legacy / "athena").mkdir(parents=True)
        (legacy / "athena/__main__.py").write_text("# no read-only option")
        target = legacy / "athena-install"
        with self.assertRaisesRegex(ValueError, "explicit offline"):
            self.app["candidate_doctor"](self.base, target)
        with (self.base / "director.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            with self.assertRaisesRegex(ValueError, "independent director"):
                self.app["candidate_doctor"](self.base, target, explicit_legacy=True)
        self.app["candidate_doctor"](self.base, target, explicit_legacy=True)
        self.assertEqual(self.doctor_commands[-1][-1], "doctor")

    def test_bootstrap_receipt_guard_imports_pinned_authority_not_checkout(self):
        self.seed_user_state()
        (self.base/"ledger-backend.json").write_text("{}")
        former=self.versions/OLD
        former.mkdir(parents=True)
        with patch.dict(self.scope,{"run_doctor": Mock()}):
            command=self.scope["run_doctor"]
            self.app["require_drained_journal"](self.base,authority_version=former)
        self.assertEqual(command.call_args.args[1],former)
        self.assertIn("storage_transition.assert_receipts_drained",command.call_args.args[0][-2])
        self.assertIn("statement_timeout=120",command.call_args.args[0][-2])
        self.assertTrue(command.call_args.kwargs["progress_protocol"])
        self.assertNotEqual(command.call_args.args[1],self.scope["HERE"])

    def test_guarded_switch_refuses_active_director_and_pending_receipt(self):
        from athena import workspace
        self.seed_user_state()
        self.link.parent.mkdir(parents=True,exist_ok=True)
        target=self.versions/NEW/"athena-install"
        with workspace.exclusive(self.base):
            with self.assertRaisesRegex(RuntimeError,"Director still active"):
                self.app["guarded_switch"](self.base,self.link,target)
        receipt=self.base/"result-journal-v1"/"00"/("a"*64+".json")
        receipt.parent.mkdir(parents=True)
        receipt.write_text("retained")
        with self.assertRaisesRegex(RuntimeError,"Pending result journal"):
            self.app["guarded_switch"](self.base,self.link,target)
        self.assertFalse(self.link.is_symlink())
        self.assertTrue(receipt.exists())

    def test_drain_waits_for_socket_owner_after_url_withdrawal(self):
        """Missing/stale URL is not a license to bind before the old owner exits."""
        for endpoint in ("", f"http://127.0.0.1:{self.port}/"):
            with self.subTest(endpoint=endpoint), socket.socket() as listener:
                listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                listener.bind(("127.0.0.2", self.port))
                listener.listen()
                record = self.base / "dashboard.url"
                if endpoint:
                    record.write_text(endpoint)
                else:
                    record.unlink(missing_ok=True)
                (self.base / "dashboard.session").write_text("a"*32)
                requested = threading.Event()
                errors = []
                original = self.scope["request_shutdown"]
                def signal_request(state):
                    nonce = original(state)
                    requested.set()
                    return nonce
                def run():
                    try:
                        self.app["drain"](self.base, "127.0.0.2")
                    except BaseException as exc:
                        errors.append(exc)
                lock = (self.base / "dashboard.lock").open("a")
                fcntl.flock(lock, fcntl.LOCK_EX)
                with patch.dict(self.scope, {"request_shutdown": signal_request,
                                             "MANAGED_DRAIN_TIMEOUT": 3}):
                    thread = threading.Thread(target=run)
                    thread.start()
                    try:
                        self.assertTrue(requested.wait(2), errors)
                        self.assertTrue(thread.is_alive())
                    finally:
                        listener.close()
                        lock.close()
                        thread.join(5)
                    self.assertFalse(thread.is_alive())
                    self.assertEqual(errors, [])
                # The actual replacement server may now bind, not before.
                with socket.socket() as replacement:
                    replacement.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                    replacement.bind(("127.0.0.2", self.port))

    def test_shutdown_waits_for_dashboard_ownership_even_without_url(self):
        requested = threading.Event()
        lock = (self.base / "dashboard.lock").open("a")
        fcntl.flock(lock, fcntl.LOCK_EX)
        original = self.scope["request_shutdown"]
        errors = []
        def request(state):
            nonce = original(state)
            requested.set()
            return nonce
        def run():
            try:
                self.app["main"](["shutdown"])
            except BaseException as exc:
                errors.append(exc)
        with patch.dict(self.scope, {"request_shutdown": request, "FOREGROUND_DRAIN_TIMEOUT": 3}):
            thread = threading.Thread(target=run)
            thread.start()
            try:
                self.assertTrue(requested.wait(2), errors)
                self.assertTrue(thread.is_alive())
                self.assertTrue((self.base/"shutdown").exists())
                from athena import workspace
                with self.assertRaisesRegex(RuntimeError, "installation already active"):
                    with workspace.exclusive(self.base, "installation"):
                        self.fail("shutdown released installation ownership early")
            finally:
                lock.close()
                thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertEqual(errors, [])
        self.assertTrue((self.base/"shutdown").exists())
        self.assertIn("Dashboard stopped safely", self.stdout.getvalue())

    def test_foreground_dashboard_admission_serializes_with_installer(self):
        from athena import workspace
        with workspace.exclusive(self.base, "installation"):
            with self.assertRaisesRegex(RuntimeError, "installation already active"):
                with workspace.dashboard_owner(self.base):
                    self.fail("foreground started during installation")
            from athena import director
            with self.assertRaisesRegex(RuntimeError, "installation already active"):
                director.run(self.base, limit=0)
            self.assertFalse((self.base/"director.db").exists())
            # Managed child is launched by the parent holding installation.
            with workspace.dashboard_owner(self.base, managed=True):
                with self.assertRaisesRegex(RuntimeError, "dashboard already active"):
                    with workspace.exclusive(self.base, "dashboard"):
                        self.fail("dashboard ownership was not exclusive")
        with workspace.dashboard_owner(self.base):
            with workspace.exclusive(self.base, "installation"):
                with self.assertRaisesRegex(RuntimeError, "Dashboard still active"):
                    self.app["guarded_switch"](self.base, self.link,
                                               self.versions/NEW/"athena-install")
        self.assertFalse(self.link.is_symlink())

    def test_suspended_installed_invocation_cannot_admit_after_pin_changes(self):
        from athena import workspace
        former = self.base/"versions"/OLD
        current = self.base/"versions"/NEW
        launcher = self.root/".local/bin/athena"
        launcher.parent.mkdir(parents=True)
        launcher.symlink_to(current/"athena-install")
        with patch.object(workspace, "ROOT", former), patch.object(Path, "home", return_value=self.root):
            with self.assertRaisesRegex(RuntimeError, "no longer selected"):
                with workspace.dashboard_owner(self.base):
                    self.fail("stale runtime won dashboard admission")
            with self.assertRaisesRegex(RuntimeError, "no longer selected"):
                with workspace.admitted_owner(self.base, "director"):
                    self.fail("stale runtime won director admission")
        with patch.object(workspace, "ROOT", current), patch.object(Path, "home", return_value=self.root):
            with workspace.dashboard_owner(self.base):
                pass

    def test_drain_already_requested_uses_long_bound_after_session_withdrawal(self):
        from types import SimpleNamespace
        self.app["request_shutdown"](self.base)
        lock = (self.base/"dashboard.lock").open("a")
        fcntl.flock(lock, fcntl.LOCK_EX)
        clock = [0.]
        sleeps = []
        def sleep(_):
            sleeps.append(clock[0])
            # Retain ownership beyond the foreground deadline, then release.
            if len(sleeps)==1:
                clock[0] = 100.
            elif len(sleeps)==2:
                lock.close()
        try:
            with patch.dict(self.scope, {"time": SimpleNamespace(monotonic=lambda:clock[0], sleep=sleep),
                                         "drain_stages":lambda *args:"", "drain_status":lambda *args:"waiting"}):
                self.app["drain"](self.base,"127.0.0.1")
            self.assertEqual(sleeps,[0.,100.])
        finally:
            lock.close()

    def test_advisory_state_reads_fail_closed_without_check_then_open(self):
        from athena import maintenance
        for read in (self.app["read_record"], maintenance.read):
            path = self.base / "advisory"
            self.assertEqual(read(self.base, "advisory"), "")
            path.write_text("ready")
            self.assertEqual(read(self.base, "advisory"), "ready")
            path.unlink()
            self.assertEqual(read(self.base, "advisory"), "")
            path.symlink_to("absent")
            with self.assertRaises(ValueError):
                read(self.base, "advisory")
            path.unlink()

    def test_failed_preflight_does_not_drain_or_activate(self):
        self.successful("install", OLD)
        self.ref = NEW
        original = self.command
        def command(args, **kw):
            if args[-1] == "--read-only":
                raise subprocess.CalledProcessError(1, args)
            return original(args, **kw)
        with patch.object(subprocess, "run", side_effect=command):
            with self.assertRaises(subprocess.CalledProcessError):
                self.app["main"](["update", "--start"])
        self.assertEqual(self.link.resolve(), self.versions / OLD / "athena-install")
        self.assertFalse((self.base / "shutdown").exists())
        self.assertIsNone(self.children[-1][1].poll())

    def test_managed_drain_progress_waits_beyond_foreground_limit(self):
        self.seed_user_state()
        (self.base / "dashboard.session").write_text("a"*32)
        lock = (self.base / "dashboard.lock").open("a")
        fcntl.flock(lock, fcntl.LOCK_EX)
        def release():
            time.sleep(.45)
            lock.close()
        thread = threading.Thread(target=release)
        thread.start()
        try:
            with patch.dict(self.scope, {"FOREGROUND_DRAIN_TIMEOUT": .1,
                                         "MANAGED_DRAIN_TIMEOUT": 3,
                                         "DRAIN_PROGRESS_SECONDS": .1}):
                self.app["drain"](self.base, "127.0.0.1")
        finally:
            thread.join()
        out = self.stdout.getvalue()
        self.assertIn("Draining ·", out)
        self.assertIn("no running ledger claims", out)
        self.assertIn("Dashboard drained", out)
        self.assertTrue((self.base / "shutdown").exists())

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
