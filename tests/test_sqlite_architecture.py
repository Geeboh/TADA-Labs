"""Architecture inventory: a new SQLite connection requires explicit review.

The allowlist is deliberately a source/caller inventory, NOT proof that a
listed site is safe. Native dynamic tests separately prohibit SQLite opens
on operational readers and writers.
"""
import ast
from collections import Counter
from pathlib import Path
import unittest


ROOT=Path(__file__).resolve().parents[1]
# Connection sites retained only for explicit portable fixtures, conversion,
# diagnostic recovery, legacy proof import or schema verification.
ALLOWED=Counter({
    ("storage_transition.py","read_only"):1,
    ("storage_transition.py","snapshot_locked"):1,
    ("postgres_ledger.py","canonical_schema"):1,
    ("phase_database.py","connection"):1,
    ("engineering_verify.py","_locks"):2,
    ("storage_backends.py","transaction"):1,
    ("history_transfer.py","copy_source"):1,
    ("history_native.py","_export_locked"):1,
    ("journal_benchmark.py","connection"):1,
    ("proof_journal.py","open_journal"):1,
    ("intelligence.py","readonly"):1,
    ("intelligence.py","_store"):1,
    ("evidence_conversion.py","archive"):1,
    ("operational_storage.py","export_sqlite"):1,
    ("ledger.py","connect"):1,
    ("storage_research.py","_connection"):1,
    ("storage_research.py","probe"):1,
    ("engineering.py","journal"):1,
    ("director.py","checkpoint"):1,
    ("athena-install","compatible"):1,
    ("athena-install","drain_status"):1,
})


class SQLiteArchitecture(unittest.TestCase):
    def test_no_new_connection_sites(self):
        found=Counter()
        for path in [*(ROOT/"athena").rglob("*.py"),ROOT/"athena-install"]:
            tree=ast.parse(path.read_text(),filename=str(path))
            modules={"sqlite3"}
            direct=set()
            for node in ast.walk(tree):
                if isinstance(node,ast.Import):
                    modules.update(a.asname or a.name for a in node.names if a.name=="sqlite3")
                if isinstance(node,ast.ImportFrom) and node.module=="sqlite3":
                    direct.update(a.asname or a.name for a in node.names if a.name in ("connect","Connection","*"))
            functions=[n for n in ast.walk(tree) if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef))]
            for node in ast.walk(tree):
                if not isinstance(node,ast.Call):
                    continue
                f=node.func
                matched=(isinstance(f,ast.Attribute) and isinstance(f.value,ast.Name) and f.value.id in modules and f.attr in ("connect","Connection"))
                matched|=isinstance(f,ast.Name) and f.id in direct
                if matched:
                    parents=[n for n in functions if n.lineno<=node.lineno<=n.end_lineno]
                    owner=min(parents,key=lambda n:n.end_lineno-n.lineno).name if parents else "<module>"
                    found[(path.name,owner)]+=1
        self.assertEqual(found,ALLOWED,"SQLite connection inventory changed; classify and qualify the architecture")
