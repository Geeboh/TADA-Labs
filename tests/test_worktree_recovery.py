"""Offline provisioning tests. No Git writes or real OMP sessions."""
import json
from pathlib import Path
import shlex
import tempfile
import unittest
from unittest.mock import patch

from athena import workspace as w


LAB = "FRA-01"
SOURCE = "research/fra-01"
LOCAL = "refs/heads/" + SOURCE
REMOTE = "refs/remotes/origin/" + SOURCE
PIN = "a" * 40


class WorktreeRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.base = w.private(self.root, "state with spaces")
        self.tree = self.base / "trees" / LAB
        self.record = self.base / f"assignment-{LAB}.json"
        self.refs = [LOCAL, REMOTE]
        self.listing = f"worktree /tmp/occupied\0HEAD {PIN}\0branch {LOCAL}\0\0"
        self.source = self.head = PIN
        self.common = str(self.root / ".git")
        self.dirty = ""
        self.guarded = "true"
        self.calls = []
        self.enterContext(patch.object(w, "git", self.git))
        self.enterContext(patch.object(w, "command", self.omp))

    def git(self, cwd, *args):
        self.assertIn(cwd, (self.root, self.tree))
        if args == ("for-each-ref", "--format=%(refname)"):
            return "\n".join(self.refs)
        if args == ("worktree", "list", "--porcelain", "-z"):
            return self.listing
        if args == ("show-ref", "--verify", "--hash", LOCAL):
            self.assertEqual(cwd, self.root)
            return self.source
        if args == ("rev-parse", "--path-format=absolute", "--git-common-dir"):
            return self.common if cwd == self.tree else str(self.root / ".git")
        self.assertEqual(cwd, self.tree)
        if args == ("symbolic-ref", "HEAD"):
            return "refs/heads/" + self.branch
        if args == ("status", "--porcelain", "--untracked-files=normal"):
            return self.dirty
        if args == ("rev-parse", "HEAD"):
            return self.head
        self.fail(args)

    def omp(self, cwd, *args):
        self.assertEqual(cwd, self.root)
        if args[:3] == ("omp", "config", "get"):
            self.calls.append(args[3])
            return self.guarded if args[3] == "bash.gitGuard" else "true"
        self.assertEqual(args[:3], ("omp", "bash", "-c"))
        self.assertEqual(self.calls[-2:], ["bash.enabled", "bash.gitGuard"])
        command = shlex.split(args[3])
        self.calls.append(command)
        self.branch = command[5] if "-b" in command else command[-1]
        self.tree.mkdir()
        (self.tree / ".git").touch()

    def prepare(self):
        return w.prepare(self.base, LAB, self.root)

    def test_occupied_local_ref_pins_a_new_branch_and_restart_reuses_it(self):
        self.assertEqual(self.prepare(), (self.tree, PIN))
        branch = w.assigned_branch(self.base, LAB)
        self.assertRegex(branch, r"^athena/run-fra-01-[0-9a-f]{16}$")
        self.assertEqual(self.calls[-1], ["git", "worktree", "add", "--no-track", "-b",
                                          branch, str(self.tree), PIN])
        self.assertEqual(w.assigned_branch(self.base, "LAB-F01"), SOURCE)
        self.listing, self.source = "", "b" * 40
        self.assertEqual(self.prepare(), (self.tree, PIN))
        self.assertEqual(len(self.calls), 3)

    def test_stale_reservation_still_uses_local_commit_and_excludes_unowned_refs(self):
        self.listing = self.listing[:-1] + "prunable missing gitdir\0\0"
        suffix = "0" * 16
        self.refs.append("refs/heads/athena/run-fra-01-" + suffix)
        with patch.object(w.secrets, "token_hex", return_value=suffix), self.assertRaisesRegex(
                ValueError, "already reserved"):
            self.prepare()
        self.assertFalse(self.calls)
        self.assertFalse(self.record.exists())
        self.assertEqual(self.prepare(), (self.tree, PIN))
        self.assertNotEqual(self.branch, SOURCE)

    def test_exact_branch_field_only_and_normal_local_assignment(self):
        self.listing = f"worktree /path\nbranch {LOCAL}\0branch {LOCAL}-other\0\0"
        self.assertEqual(self.prepare(), (self.tree, PIN))
        self.assertEqual(self.calls[-1], ["git", "worktree", "add", str(self.tree), SOURCE])
        self.assertEqual(w.assigned_branch(self.base, LAB), SOURCE)
        self.assertFalse(self.record.exists())

    def test_missing_required_source_and_remote_provisioning(self):
        self.listing, self.refs = "", []
        with self.assertRaisesRegex(ValueError, "fetch origin"):
            self.prepare()
        self.refs.append(REMOTE)
        self.assertEqual(self.prepare(), (self.tree, PIN))
        self.assertEqual(self.calls[-1], ["git", "worktree", "add", "--no-track", "-b",
                                          SOURCE, str(self.tree), REMOTE])

    def test_gitguard_refusal_and_invalid_revision_do_not_reserve(self):
        self.guarded = "false"
        with self.assertRaisesRegex(RuntimeError, "gitGuard"):
            self.prepare()
        self.source = "--bad"
        with self.assertRaisesRegex(ValueError, "invalid local"):
            self.prepare()
        self.assertEqual(self.calls, ["bash.enabled", "bash.gitGuard"])
        self.assertFalse(self.record.exists())

    def test_interrupted_creation_preserves_pin_but_never_adopts_a_preexisting_ref(self):
        def interrupt(cwd, *args):
            if args[:3] == ("omp", "bash", "-c"):
                raise RuntimeError("interrupted")
            return self.omp(cwd, *args)

        with patch.object(w, "command", interrupt), self.assertRaisesRegex(RuntimeError, "interrupted"):
            self.prepare()
        reserved = w.assigned_branch(self.base, LAB)
        self.refs.append("refs/heads/" + reserved)
        with self.assertRaisesRegex(ValueError, "already reserved"):
            self.prepare()
        self.refs.pop()
        self.listing, self.source = "", "b" * 40
        self.assertEqual(self.prepare(), (self.tree, PIN))
        self.assertEqual(self.calls[-1][-3:], [reserved, str(self.tree), PIN])

    def test_workers_and_restart_reject_any_checkout_drift(self):
        self.prepare()
        for field, value, reason in (("head", "b" * 40, "revision changed"),
                                     ("branch", SOURCE, "branch changed"),
                                     ("branch", self.branch + "a", "branch changed"),
                                     ("common", "elsewhere", "different repository"),
                                     ("dirty", "?? outputs", "uncommitted")):
            with self.subTest(field=field), patch.object(self, field, value):
                with self.assertRaisesRegex(ValueError, reason):
                    w.check_tree(self.tree, LAB, self.root)
                with self.assertRaisesRegex(ValueError, reason):
                    self.prepare()
        self.record.unlink()
        with self.assertRaisesRegex(ValueError, "branch changed"):
            self.prepare()
        self.assertEqual(len(self.calls), 3)

    def test_corrupt_or_linked_assignments_cannot_redirect_checkout(self):
        self.prepare()
        data = json.loads(self.record.read_bytes())
        for change in (dict(branch="main"), dict(lab="LAB-001"), dict(source="main"),
                       dict(revision=10 ** 39), dict(revision="HEAD")):
            self.record.write_text(json.dumps(dict(data, **change)))
            with self.assertRaisesRegex(ValueError, "invalid branch assignment"):
                self.prepare()
        self.record.unlink()
        self.record.symlink_to(self.root / "missing")
        with self.assertRaisesRegex(ValueError, "cannot read"):
            self.prepare()
        self.assertFalse((self.root / "missing").exists())

    def test_linked_worktree_is_never_used(self):
        w.private(self.base, "trees")
        self.tree.symlink_to(self.root)
        with self.assertRaisesRegex(ValueError, "owned linked"):
            self.prepare()
        self.assertFalse(self.calls)
