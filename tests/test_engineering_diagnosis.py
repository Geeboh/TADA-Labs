"""Replay redacted trace sites with separate design and challenge fixtures."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from athena import engineering_diagnosis as diagnosis, engineering_release as release


class DiagnosisTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory()))
        self.item = dict(lab="Private department", level=3)
        self.prompts = []

    def ask(self, prompt):
        self.assertNotIn("Private", prompt)
        self.assertNotIn(str(self.base), prompt)
        self.prompts.append(prompt)
        return dict(case=json.loads(prompt.splitlines()[1])[0])

    def record(self, path, mode):
        module, func = diagnosis._TARGETS[path]
        args, _ = diagnosis._fixture(path, mode, 2)
        try:
            getattr(module, func)(*args)
        except diagnosis._ERRORS as exc:
            exc.args = ("Private argument and exception text",)
            diagnosis.capture(self.base, self.item["lab"], exc)
        else:
            # A formerly broken site is expected to stop reproducing after its
            # engineering commit. The suite also runs on every proposed revision.
            self.assertFalse(list(diagnosis._variants(path)))
            return False
        data = diagnosis.report(self.base,self.item)
        self.assertNotIn("Private",json.dumps(data))
        self.assertEqual(data["frames"][-1]["function"],func)
        return True

    def test_original_line_reproduced_then_distinct_held_out_witness_required(self):
        for path, mode in (("athena/instrument.py","missing"),("athena/calibration.py","id"),
                           ("athena/performance.py","missing-failures")):
            if not self.record(path,mode):
                continue
            candidates = diagnosis.develop(self.base,self.item,self.ask)
            self.assertGreaterEqual(len({c["source"] for c in candidates}),2)
            for candidate in candidates:
                self.assertTrue(candidate["qualified"])
                self.assertTrue(diagnosis.validate(path,candidate["source"]))
                only_train = lambda p: {"case":candidate["witness"]["case"]}
                self.assertFalse(diagnosis.verify(self.base,self.item,candidate,only_train)["passed"])
                proof = diagnosis.verify(self.base,self.item,candidate,self.ask)
                self.assertTrue(proof["passed"])
                self.assertNotEqual(proof["challenge"],candidate["witness"]["case"])
                self.assertEqual(proof["controls"],24)
                self.assertFalse(diagnosis.verify(self.base,self.item,dict(candidate,witness={}),self.ask)["passed"])

    def test_untrusted_code_and_unrelated_paths_do_not_reach_execution(self):
        self.assertFalse(diagnosis.validate("athena/updates.py","pass"))
        for path in diagnosis._TARGETS:
            for _, source in diagnosis._variants(path):
                self.assertFalse(diagnosis.validate(path,source+"\nprint('outside grammar')"))
                with self.assertRaises(StopIteration):
                    diagnosis._replay(path,source+"\nraise RuntimeError")
                with (patch.object(release.w,"git",side_effect=[path,"100644 blob checked"]),
                      patch.object(release.subprocess,"check_output",return_value=source.encode())):
                    self.assertTrue(release._scope(self.base,"a"*40,"b"*40))
                with (patch.object(release.w,"git",side_effect=[path,"100644 blob checked"]),
                      patch.object(release.subprocess,"check_output",return_value=(source+"\npass").encode())):
                    self.assertFalse(release._scope(self.base,"a"*40,"b"*40))

    def test_diagnosis_fails_closed_without_matching_trace_or_valid_design(self):
        self.assertFalse(diagnosis.develop(self.base,self.item,self.ask))
        if self.record("athena/calibration.py","overflow"):
            self.assertFalse(diagnosis.develop(self.base,self.item,lambda _: {"case": "os.system('x')"}))
            with patch.object(diagnosis.time,"time",return_value=10**12):
                self.assertFalse(diagnosis.develop(self.base,self.item,self.ask))
        diagnosis.capture(self.base,self.item["lab"],RuntimeError("Private"))
        self.assertFalse(diagnosis.develop(self.base,self.item,self.ask))
        self.assertFalse(self.prompts)
