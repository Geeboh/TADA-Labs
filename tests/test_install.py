from pathlib import Path
import runpy
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch


class InstallerTests(unittest.TestCase):
    def setUp(self):
        self.app = runpy.run_path(str(Path(__file__).resolve().parents[1] / "athena-install"))
        self.scope = self.app["main"].__globals__

    def test_unrelated_checkout_is_untouched(self):
        with TemporaryDirectory() as tmp:
            for url in ("git@github.com:Other/TADA-Labs.git", "https://githubXcom/Geeboh/TADA-Labs"):
                with self.subTest(url=url), patch.dict(self.scope, {
                    "git": lambda _, *args: "worktree " + tmp if args[0] == "worktree" else url,
                    "HERE": Path(tmp),
                }):
                    with self.assertRaisesRegex(ValueError, "Geeboh/TADA-Labs"):
                        self.app["main"](["install", "--start"])
                    self.assertFalse((Path(tmp) / ".runtime").exists())

    def test_recognise_public_and_ssh_origins(self):
        for url in ("https://github.com/Geeboh/TADA-Labs.git", "git@github.com:Geeboh/TADA-Labs",
                    "ssh://git@github.com/Geeboh/TADA-Labs.git"):
            with self.subTest(url=url), patch.dict(self.scope, {"git": lambda *_: url}):
                self.app["check_origin"](Path.cwd())

    def test_pre_field_rollback_blocked_even_before_checkout(self):
        with TemporaryDirectory() as tmp:
            state = Path(tmp)
            (state / "athena").mkdir()
            (state / "athena/frontier.py").touch()
            db = sqlite3.connect(state / "director.db")
            db.executescript("CREATE TABLE field_labs(lab); INSERT INTO field_labs VALUES('FIELD-ACCESS-STORAGE');")
            db.close()
            with self.assertRaisesRegex(ValueError, "field experiments"):
                self.app["compatible"](state, state / "athena-install")

    def test_pre_methods_rollback_cannot_misread_new_trials(self):
        with TemporaryDirectory() as tmp:
            state = Path(tmp)
            launcher = state / "athena-install"
            db = sqlite3.connect(state / "director.db")
            db.executescript("CREATE TABLE method_rounds(number INTEGER); INSERT INTO method_rounds VALUES(1);")
            db.close()
            with self.assertRaisesRegex(ValueError, "generated methods"):
                self.app["compatible"](state, launcher)

    def test_missing_authority_marker_refuses_legacy_runtime(self):
        with TemporaryDirectory() as tmp:
            state=Path(tmp)
            (state/"ledger-native-history").touch()
            with self.assertRaisesRegex(ValueError,"Missing native ledger authority"):
                self.app["compatible"](state,state/"athena-install")
            self.assertFalse((state/"director.db").exists())
