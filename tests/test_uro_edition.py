"""Cross-check the portable source edition and its links when present."""
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys
import unittest

from athena import phase_atlas as atlas, phase_knowledge as knowledge, uro_operations


class OfflineUro(unittest.TestCase):
    def test_same_inputs_for_joint_selector(self):
        topics = ("URO-121","URO-123","URO-124")
        blocks = [uro_operations._fixtures(k) for k in topics]
        self.assertTrue(all(group==blocks[0] for group in blocks))
        costs = [uro_operations.evaluate(k,"B")["details"] for k in topics]
        saved = min(sum(r["stored_bytes"] for r in group.values()) for group in costs)
        combined = sum(min(group[k]["stored_bytes"] for group in costs) for k in blocks[0])
        self.assertEqual(saved-combined,5)
        self.assertGreater(combined+len(blocks[0]),saved)

    def test_full_source_edition(self):
        root = Path(__file__).resolve().parents[1]
        if not (root/"docs/representation").exists() and not (root/".git").exists():
            # The managed installer deliberately stages no research book.
            return
        folder = root/"docs/representation/uro"
        for builder in ("build.py","build_uro.py"):
            subprocess.run([sys.executable,"-B","-S",str(folder.parent/builder),"--check"],
                           check=True,stdout=subprocess.PIPE,timeout=15)
        register = json.loads((folder/"register.json").read_bytes())
        self.assertEqual(register["evidence_sha256"],sha256((folder/"evidence.json").read_bytes()).hexdigest())
        rows = register["directions"]
        self.assertEqual([r["id"] for r in rows],[f"URO-{i:02}" for i in range(1,141)])
        self.assertEqual({r["id"] for r in rows if r["stage"]=="Pilot"},set(atlas.URO_IDS))
        key = ("main","docs/URO-REGISTER.md")
        parsed = knowledge.inventory(None,captured=({key:dict(path=key[1])},{key:(root/key[1]).read_bytes()}))
        self.assertCountEqual([r["id"] for r in parsed["directions"]],[r["id"] for r in rows])
        for path in folder.glob("*.html"):
            text = path.read_text()
            for link in re.findall(r'href="([^"]+)"',text):
                self.assertTrue((folder/link).is_file(),link)
            if path.stem!="index":
                self.assertIn('id="limit"',text)
                self.assertGreater(text.count('<option '),1)
