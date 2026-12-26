"""Exercise the managed update probe without Git writes or network access."""
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from athena import updates

OLD, NEW = "a" * 40, "b" * 40
ROOT = Path("/checkout")
ORIGIN = "https://github.com/Geeboh/TADA-Labs.git"
REPO = dict(id=1506504000, full_name="Geeboh/TADA-Labs")
RUN = dict(id=52014432757, workflow_id=465627782, repository=REPO, head_repository=REPO,
           path=".github/workflows/offline-lab-tests.yml", event="push", head_branch="main",
           head_sha=NEW, status="completed", conclusion="success")


class UpdatesTests(unittest.TestCase):
    def setUp(self):
        self.command = self.enterContext(patch.object(updates.w, "command"))
        self.open = self.enterContext(patch.object(updates, "urlopen"))
        self.response = self.open.return_value.__enter__.return_value
        self.response.status = 200
        self.response.url = ("https://api.github.com/repos/Geeboh/TADA-Labs/actions/workflows/"
                             f"offline-lab-tests.yml/runs?branch=main&event=push&head_sha={NEW}&per_page=1")
        self.response.read.return_value = json.dumps(dict(workflow_runs=[RUN])).encode()

    def probe(self, head=NEW, ancestor=OLD, changes="athena/web.py\0"):
        self.command.side_effect = [str(ROOT), ORIGIN, ORIGIN, "true", "true", "", head, ancestor, changes]
        return updates.candidate(ROOT / ".runtime/athena/versions" / OLD, OLD)

    def test_exact_successful_main_push_and_guarded_noninteractive_fetch(self):
        self.assertEqual(self.probe(changes="athena-install\0"), NEW)
        self.open.assert_called_once_with(self.response.url, timeout=15)
        calls = self.command.call_args_list
        self.assertEqual([call.args[-1] for call in calls[3:5]], ["bash.enabled", "bash.gitGuard"])
        fetch = calls[5].args
        self.assertEqual(fetch[0], ROOT)
        self.assertIn("GIT_TERMINAL_PROMPT=0", fetch)
        self.assertIn("SSH_ASKPASS_REQUIRE=never", fetch)
        self.assertEqual(fetch[-4:], ("omp", "bash", "-c", "git fetch --no-tags --no-recurse-submodules "
                                      "--no-write-fetch-head origin refs/heads/main:refs/remotes/origin/main"))
        self.assertEqual(calls[-1].args[-3:], ("--", "athena", "athena-install"))

    def test_no_ci_query_for_current_diverged_unrelated_or_pinned(self):
        self.assertIsNone(self.probe(head=OLD))
        self.assertIsNone(self.probe(ancestor="c" * 40))
        self.assertIsNone(self.probe(changes=""))
        for path in updates.PINNED:
            self.assertIsNone(self.probe(changes="athena/web.py\0" + path + "\0"))
        self.open.assert_not_called()

    def test_fail_closed_on_wrong_origin_or_disabled_guard(self):
        for results in ([str(ROOT), ORIGIN + ".elsewhere"], [str(ROOT), ORIGIN, ORIGIN, "true", "false"]):
            self.command.side_effect = results
            with self.assertRaises((ValueError, RuntimeError)):
                updates.candidate(ROOT, OLD)
        self.open.assert_not_called()

    def test_pending_missing_failed_or_wrong_run(self):
        for change in [dict(id=None), dict(path="other"), dict(workflow_id=1),
                       dict(event="pull_request"), dict(head_branch="dev"), dict(head_sha=OLD),
                       dict(repository={}), dict(head_repository=None),
                       dict(status="in_progress"), dict(conclusion="failure"), None]:
            with self.subTest(change=change):
                runs = [dict(RUN, **change)] if change else []
                self.response.read.return_value = json.dumps(dict(workflow_runs=runs)).encode()
                self.assertIsNone(self.probe())

    def test_invalid_input_and_unreachable_ci(self):
        with self.assertRaises(ValueError):
            updates.candidate(ROOT, "main")
        self.command.assert_not_called()
        self.open.side_effect = TimeoutError()
        with self.assertRaises(RuntimeError):
            self.probe()
