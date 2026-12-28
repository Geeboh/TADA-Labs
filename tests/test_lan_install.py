"""Managed LAN launch, update and drain. Never touch the actual user launcher."""
from contextlib import redirect_stdout
import fcntl
from io import StringIO
from pathlib import Path
import runpy
import subprocess
import tempfile
from threading import Thread
import time
import unittest
from unittest.mock import Mock, patch


class LanInstallerTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.state = self.root / ".runtime/athena"
        self.version = self.state / "versions" / ("a" * 40)
        self.version.mkdir(parents=True)
        self.app = runpy.run_path(str(Path(__file__).resolve().parents[1] / "athena-install"))
        self.variables = self.app["main"].__globals__
        self.link = self.root / "bin/athena"
        self.link.parent.mkdir()
        self.target = self.version / "athena-install"
        self.target.touch()
        self.link.symlink_to(self.target)
        self.enterContext(patch.dict(self.variables, {
            "HERE": self.version,
            "LINK": self.link,
            "git": Mock(return_value="worktree " + str(self.root)),
            "check": Mock(), "check_origin": Mock(),
        }))

    def test_launch_uses_and_prints_selected_host(self):
        def fake(command, **options):
            self.assertEqual(command[-2:], ["--lan", "10.20.30.4"])
            self.assertEqual(options["cwd"], self.version)
            options["stdout"].write(b"LAN enabled\nhttp://10.20.30.4:8789/\n")
            options["stdout"].flush()
            return Mock(poll=lambda: None)
        out = StringIO()
        with patch.object(subprocess, "Popen", side_effect=fake), redirect_stdout(out):
            self.app["launch"](self.version, self.state, "10.20.30.4")
        self.assertIn("http://10.20.30.4:8789/", out.getvalue())
        self.assertNotIn("127.0.0.1", out.getvalue())

    def test_install_persists_auto_then_specific_then_local(self):
        resolve = Mock(side_effect=lambda version, mode: {
            "auto": "10.20.30.4", "10.20.30.5": "10.20.30.5", "local": "127.0.0.1"}[mode])
        launch = Mock()
        with (patch.dict(self.variables, {"selected_address": resolve, "launch": launch,
                                        "materialize": Mock(return_value=self.target)}),
              patch.object(subprocess, "run"), redirect_stdout(StringIO())):
            for args, expected in ((["install", "--start", "--lan"], "10.20.30.4"),
                                   (["launch"], "10.20.30.4"),
                                   (["launch", "--lan", "10.20.30.5"], "10.20.30.5"),
                                   (["update", "--start"], "10.20.30.5"),
                                   (["launch", "--local"], "127.0.0.1"),
                                   (["launch"], "127.0.0.1")):
                self.app["main"](args)
                launch.assert_called_with(self.version, self.state, expected)
        self.assertEqual((self.state / "dashboard.network").read_text().strip(), "local")

    def test_preflight_failure_leaves_existing_session_alone(self):
        with (self.state / "dashboard.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            with self.assertRaisesRegex(ValueError, "no LAN mode"):
                self.app["main"](["launch", "--lan"])
        self.assertFalse((self.state / "shutdown").exists())
        self.assertFalse((self.state / "dashboard.network").exists())

    def test_software_updates_default_on_and_live_opt_out_survives_launch(self):
        disabled = self.state / "updates.off"
        with patch.dict(self.variables, {"launch": Mock()}), redirect_stdout(StringIO()):
            self.app["main"](["launch"])
            self.assertFalse(disabled.exists())
            with (self.state / "dashboard.lock").open("a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                self.app["main"](["launch", "--no-auto-update"])
                self.assertTrue(disabled.exists())
                self.assertFalse((self.state / "shutdown").exists())
            self.app["main"](["launch"])
            self.assertTrue(disabled.exists())
            self.app["main"](["launch", "--auto-update"])
            self.assertFalse(disabled.exists())

    def test_bootstrap_preserves_lan_and_drains_existing_dashboard(self):
        (self.state / "dashboard.network").write_text("10.20.30.5")
        launch, drain = Mock(), Mock()
        with (patch.dict(self.variables, {"selected_address": lambda version, mode: mode,
                                        "launch": launch, "drain": drain,
                                        "materialize": Mock(return_value=self.target)}),
              patch.object(subprocess, "run"), redirect_stdout(StringIO()),
              (self.state / "dashboard.lock").open("a") as lock):
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.app["main"](["install", "--start"])
            drain.assert_called_once_with(self.state, "10.20.30.5")
            launch.assert_called_once_with(self.version, self.state, "10.20.30.5")
            self.app["main"](["update", "--start", "--revision", self.version.name])
            self.assertTrue((self.state / "updates.off").exists())

    def test_manual_update_doctor_is_read_only_for_an_existing_ledger(self):
        from athena import ledger
        with (patch.dict(self.variables, {"selected_address": lambda version, mode: "127.0.0.1",
                                        "launch": Mock(), "materialize": Mock(return_value=self.target)}),
              patch.object(subprocess, "run") as run, redirect_stdout(StringIO())):
            self.app["main"](["update", "--start"])
            self.assertEqual(run.call_args.args[0][-1:], ["doctor"])
            ledger.initialize(self.state).close()
            self.app["main"](["update", "--start"])
            self.assertEqual(run.call_args.args[0][-2:], ["doctor", "--read-only"])
            self.assertTrue(run.call_args.kwargs["check"])
            self.assertEqual(run.call_args.kwargs["cwd"], self.target.parent)

    def test_explicit_change_drains_managed_dashboard(self):
        marker = self.state / "shutdown"
        with (self.state / "dashboard.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)

            def finish():
                limit = time.monotonic() + 5
                while not marker.exists() and time.monotonic() < limit:
                    time.sleep(.01)
                fcntl.flock(lock, fcntl.LOCK_UN)

            thread = Thread(target=finish)
            thread.start()
            with redirect_stdout(StringIO()):
                self.app["drain"](self.state, "127.0.0.1")
            thread.join()
            self.assertTrue(marker.exists())
