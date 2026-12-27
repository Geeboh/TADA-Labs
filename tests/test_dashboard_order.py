"""Exercise the dashboard's live activity view and lab ordering without a browser or third-party DOM."""
from pathlib import Path
import shutil
import subprocess
import unittest


class DashboardOrder(unittest.TestCase):
    def test_live_transitions_preserve_rows_and_edits(self):
        node = shutil.which("node")
        if node is None:
            self.skipTest("Node.js is unavailable for the dashboard behaviour test")
        script = Path(__file__).resolve().with_name("dashboard_studies.cjs")
        result = subprocess.run([node, str(script)], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)
