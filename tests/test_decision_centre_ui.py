"""Run decision rendering and bulk-action regression in an isolated Node VM."""
from pathlib import Path
import shutil
import subprocess
import unittest


class DecisionCentreUI(unittest.TestCase):
    def test_review_before_approval_and_individually_checked_bulk_actions(self):
        node=shutil.which("node")
        if node is None:
            self.skipTest("Node.js is unavailable for dashboard behavior test")
        script=Path(__file__).with_name("decision_centre_ui.cjs")
        result=subprocess.run([node,str(script)],capture_output=True,text=True,timeout=10)
        self.assertEqual(result.returncode,0,result.stderr or result.stdout)
