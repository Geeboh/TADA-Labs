import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from athena import advisory


def record(case, lab="LAB-001", review="pending"):
    return {"id": f"{lab}/{case}", "case": case, "lab": lab, "review": review,
            "result": {"question": "Does it scale?", "outcome": "negative",
                       "finding": "More overhead", "boundary": "Tiny blocks",
                       "transfer": "Check headers", "internal": "private"}}


class AdvisoryTests(unittest.TestCase):
    def test_plan_selects_only_pending_reviews_for_this_lab(self):
        rows = [record(0, review="accepted"), record(1, "FRA-01"), record(2)]
        result = advisory.plan("LAB-001", rows, 4)
        self.assertEqual(len(result["tasks"]), 1)
        self.assertEqual(result["tasks"][0]["role"], "reader")
        self.assertIn("case 2", result["tasks"][0]["title"])
        for lab, workers in (("LAB-001", 5), ("LAB-002", 2)):
            with self.assertRaises(ValueError):
                advisory.plan(lab, rows, workers)

    def test_preview_uses_temporary_json_and_preserves_hold(self):
        plan = advisory.plan("LAB-001", [record(1)], 1)

        def inspect(argv, cwd, seconds):
            self.assertEqual(argv[:2], ["node", str(script)])
            self.assertEqual(argv[3:], ["10", "2000"])
            self.assertEqual(json.loads(Path(argv[2]).read_text()), plan)
            return '{"status":"hold","selected":[],"deferred":[]}'

        with advisory._workspace() as root:
            script = Path(root) / "src" / "preview.js"
            script.parent.mkdir()
            script.touch()
            with patch.object(advisory, "_run", side_effect=inspect) as run:
                self.assertEqual(advisory.preview(Path(root), plan, 10, 2000)["status"], "hold")
                self.assertFalse(Path(run.call_args.args[1]).exists())

    @patch.object(advisory, "_run", return_value="A test\x00")
    def test_suggestion_is_tool_free_and_minimises_input(self, run):
        rows = [record(i) for i in range(5)] + [record(6, "FRA-01")]
        self.assertEqual(advisory.suggest("LAB-001", rows, "local/model", 60, 0.1), "A test")
        argv, cwd, seconds, prompt = run.call_args.args
        self.assertIn("--no-tools", argv)
        self.assertIn("--no-context-files", argv)
        self.assertEqual(argv[-4:], ["--model", "local/model", "--max-cost", "0.1"])
        self.assertEqual(seconds, 60)
        self.assertFalse(Path(cwd).exists())
        self.assertNotIn("private", prompt)
        self.assertEqual([r["case"] for r in json.loads(prompt.splitlines()[-1])], [1, 2, 3, 4])
        for model, cost in (("--yolo", 1), ("local/model", float("nan"))):
            with self.assertRaises(ValueError):
                advisory.suggest("LAB-001", rows, model, 60, cost)
        run.assert_called_once()

    def test_finite_child_fails_closed(self):
        with advisory._workspace() as cwd:
            self.assertEqual(advisory._run([sys.executable, "-c", "print(input())"], cwd, 5, "ok"), "ok")
            for code, expected in (("import time; time.sleep(10)", "timed out"),
                                   ("print('a' * 70000)", "exceeded"),
                                   ("raise SystemExit(3)", "exit 3")):
                with self.assertRaisesRegex(RuntimeError, expected):
                    advisory._run([sys.executable, "-c", code], cwd, 0.5)
