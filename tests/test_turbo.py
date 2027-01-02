"""Historical lead and exact receipt regression at the changed boundaries."""
from contextlib import closing
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from athena import discovery_frontier as f, ledger, research, result_journal as j, workspace


def original_turn_parity(test, db):
    """Run the former scalar and new batched turn on the same authority."""
    ledger.control(db,{"mode":"running"})
    with db:
        for n in range(260):
            topic=("URO-41","BIT-06","unknown")[n%3]
            db.execute("""INSERT INTO research_jobs(id,revision,kind,topic,programme,title,metric,question,recipe,
                depth,atlas,state,a,b,report) VALUES(?,?,?,?,?,?,?,?,?,0,1,'done',?,?,?)""",
                (f"turbo-{n}",workspace.ROOT.name,"phase",topic,"test","test","Bs","test",
                 json.dumps({"case":n}),n%3,2,f"report-{n}"))
    def state():
        return {table:[tuple(row) for row in db.execute("SELECT * FROM "+table+" ORDER BY rowid")]
                for table in ("discovery_links","discovery_leads","discovery_scan")}
    from athena import work_queue as q
    expected=None
    for fast in (False,True):
        with test.assertRaisesRegex(RuntimeError,"rollback fixture"):
            with db:
                db.execute("BEGIN IMMEDIATE")
                for _ in range(3):
                    if fast:
                        f.mine_context(db)
                    else:
                        for row in f._scan(db,"original","""SELECT rowid seq,* FROM research_jobs WHERE rowid>?
                            AND topic<>? AND kind='phase' AND state='done' AND report IS NOT NULL
                            ORDER BY rowid LIMIT 128""",(f.d.TOPIC,)):
                            job=q.unpack(row)
                            f.learn_original(db,job,[job["a"],job["b"]],job["report"])
                        f._cross_labs(db)
                        f.cross_geometry(db)
                current=state()
                if expected is None:
                    expected=current
                    test.assertGreater(len(current["discovery_links"]),128)
                else:
                    test.assertEqual(current,expected)
                raise RuntimeError("rollback fixture")
    test.assertEqual(state()["discovery_links"],[])
    test.assertEqual(state()["discovery_scan"],[])


class Turbo(unittest.TestCase):
    def test_original_batch_parity_and_transactional_rollback(self):
        with tempfile.TemporaryDirectory() as tmp, closing(ledger.initialize(Path(tmp))) as db:
            original_turn_parity(self,db)

    def test_direct_bytes_checked_before_acknowledgment(self):
        # Exercise the same projector using the real local transactional
        # compatibility ledger, including canonical bytes, no native server.
        with tempfile.TemporaryDirectory() as tmp, closing(ledger.initialize(Path(tmp))) as db:
            base=Path(tmp)
            journal=j.Journal(base)
            ledger.control(db,{"mode":"running"})
            with db:
                db.execute("UPDATE labs SET revision=?",("a"*40,))
            job=ledger.claim(db,{"LAB-001"})
            result=research.investigate(job["lab"],job["number"])
            body=dict(job=job,engine=research.engine(),runtime=workspace.ROOT.name,result=result)
            key=j.task_key("trial",job)
            checksum=j.digest(j.encode([1,key,body]))
            raw=j.encode(dict(version=1,key=key,body=body,sha256=checksum))
            entry=j.Prepared(journal.path(key),checksum,j.validate(db,"trial",job,result),time.monotonic(),raw)
            with db:
                db.execute("INSERT INTO receipt_objects VALUES(?,?,?)",(key,checksum,raw.decode()+" "))
            with self.assertRaisesRegex(j.JournalError,"missing or changed"):
                j.project_many(journal,db,[entry],research.engine())
            self.assertEqual(db.execute("SELECT count(*) FROM projected_receipts").fetchone()[0],0)
            self.assertEqual(db.execute("SELECT state FROM trials WHERE id=?",(job["id"],)).fetchone()[0],"running")
            with db:
                db.execute("UPDATE receipt_objects SET record=? WHERE key=?",(raw.decode(),key))
            j.project_many(journal,db,[entry],research.engine(),defer_analysis=True)
            self.assertEqual(j.replay(journal,db,research.engine()),1)
            self.assertEqual(j.replay(journal,db,research.engine()),0)
            self.assertEqual(tuple(db.execute("SELECT state,digest FROM trials WHERE id=?",(job["id"],)).fetchone()),
                             ("done",research.digest(result)))
