from pathlib import Path
import runpy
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
