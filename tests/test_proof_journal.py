from pathlib import Path
from tempfile import TemporaryDirectory
from contextlib import closing
import json
import os
import sqlite3
import unittest
from unittest.mock import patch
import time
from athena import proof_journal as j, doctor_verify as v

KEY=b"x"*32
AUTH="fixture"

def rewrite_proofs(directory,edit):
    for path in directory.glob("journal-*.proofs"):
        rows=[json.loads(line) for line in path.read_bytes().splitlines() if line.strip()]
        for row in rows:
            edit(row)
        path.write_bytes(b"".join(v.packed(row)+b"\n" for row in rows))

class ProofJournal(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory()))

    def open(self,**kwargs):
        return j.open_journal(self.root,KEY,AUTH,"proofs.db",**kwargs)

    def test_durable_reopen_tampering_and_namespace(self):
        with self.open() as cache:
            cache.save("trial",[("a","digest"),("b","other")])
            self.assertTrue(cache.hit("trial","a","digest"))
            self.assertFalse(cache.hit("trial","b","digest"))
        self.assertFalse((self.root/"proofs.db").exists())
        with self.open() as cache:
            self.assertTrue(cache.hit("trial","a","digest"))
        rewrite_proofs(self.root,lambda r:r.__setitem__(4,"0"*64) if r[1]=="a" else None)
        with self.open() as cache:
            self.assertFalse(cache.hit("trial","a","digest"))
            self.assertTrue(cache.hit("trial","b","other"))
        with j.open_journal(self.root,KEY,"different","proofs.db") as cache:
            self.assertFalse(cache.hit("trial","b","other"))

    def test_grouped_sync_and_orderly_cancel(self):
        with patch.object(j,"BATCH",100),patch.object(j,"INTERVAL",3600):
            with self.assertRaises(KeyboardInterrupt):
                with self.open() as cache:
                    for i in range(250):
                        cache.save("trial",[(str(i),"fp")])
                    self.assertEqual(cache.metrics["batches"],2)
                    raise KeyboardInterrupt
            with self.open() as cache:
                self.assertEqual(cache.count("trial"),250)
                self.assertTrue(cache.hit("trial","249","fp"))

    def test_torn_tail_and_sync_failure_fail_closed(self):
        with self.open() as cache:
            cache.save("trial",[("a","fp")])
        path=next(self.root.glob("*.proofs"))
        with path.open("ab") as f:
            f.write(b'["trial","broken"')
        with self.open() as cache:
            self.assertTrue(cache.hit("trial","a","fp"))
            self.assertFalse(cache.hit("trial","broken","fp"))
            cache.save("trial",[("b","fp")])
        with self.open() as cache:
            self.assertTrue(cache.hit("trial","b","fp"))
            cache.save("trial",[("c","fp")])
            with patch.object(j.os,"fsync",side_effect=OSError("fixture")):
                cache.flush()
            self.assertTrue(cache.disabled)
            self.assertFalse(cache.hit("trial","c","fp"))

    def test_legacy_import_read_only_and_no_reopen(self):
        path=self.root/"proofs.db"
        with closing(sqlite3.connect(path)) as db,db:
            db.execute("CREATE TABLE proofs(authority TEXT,kind TEXT,identity TEXT,fingerprint TEXT,checked INT,mac TEXT)")
            old=v.Proofs(db,KEY,AUTH)
            now=int(time.time())
            db.executemany("INSERT INTO proofs VALUES(?,?,?,?,?,?)",[
                (AUTH,"trial","good","fp",now,old.mac("trial","good","fp",now)),
                (AUTH,"trial","bad","fp",now,"0"*64),
                (AUTH,"trial","expired","fp",0,old.mac("trial","expired","fp",0))])
        path.chmod(0o600)
        before=path.read_bytes()
        with self.open() as cache:
            self.assertTrue(cache.hit("trial","good","fp"))
            self.assertFalse(cache.hit("trial","bad","fp"))
            self.assertFalse(cache.hit("trial","expired","fp"))
        self.assertEqual(path.read_bytes(),before)
        with patch.object(j.sqlite3,"connect",side_effect=AssertionError("SQLite reopened")):
            with self.open() as cache:
                self.assertTrue(cache.hit("trial","good","fp"))

    def test_compaction_capacity_and_namespace_retention(self):
        with patch.object(j,"BATCH",5),patch.object(j,"MAX_NAMESPACES",3):
            for cycle in range(10):
                with self.open(disk=4096) as cache:
                    cache.save("trial",[(str(i),"fp"+str(cycle)) for i in range(15)])
                self.assertFalse(cache.disabled)
            with self.open(disk=4096) as cache:
                self.assertTrue(cache.hit("trial","14","fp9"))
            for i in range(5):
                with j.open_journal(self.root,KEY,str(i),"unused.db",disk=4096) as cache:
                    cache.save("trial",[("a","fp")])
            self.assertEqual(len(list(self.root.glob("journal-*.proofs"))),3)

    def test_memo_does_not_reopen_or_trust_external_mutation(self):
        with self.open(remember=True) as cache:
            cache.save("trial",[("a","fp")])
        with self.open(remember=True) as cache:
            self.assertEqual(cache.metrics["loaded"],0)
            self.assertTrue(cache.hit("trial","a","fp"))
        rewrite_proofs(self.root,lambda row:row.__setitem__(4,"bad"))
        with self.open(remember=True) as cache:
            self.assertFalse(cache.hit("trial","a","fp"))

    def test_reopen_compaction_order_and_memory_recovery(self):
        with patch.object(j,"BATCH",5):
            with self.open(disk=4096) as cache:
                for cycle in range(8):
                    cache.save("trial",[(str(i),"fp"+str(cycle)) for i in range(15)])
            with self.open(memory=4096,disk=4096) as cache:
                self.assertTrue(cache.hit("trial","14","fp7"))
        # Abandoned temp file belongs to this private cache only.
        temp=self.root/".proof-compaction-abcd1234"
        temp.write_bytes(b"partial")
        temp.chmod(0o600)
        with self.open(disk=4096):
            self.assertFalse(temp.exists())
        with j.open_journal(self.root,KEY,"memo-growth","unused.db",remember=True,memory=65536) as cache:
            cache.save("trial",[(str(i),"fp") for i in range(60)])
        with j.open_journal(self.root,KEY,"memo-growth","unused.db",remember=True,memory=2048) as cache:
            self.assertLess(len(cache.index),60)
            self.assertEqual(cache.count("trial"),60)
        with j.open_journal(self.root,KEY,"memo-growth","unused.db",remember=True,memory=65536) as cache:
            self.assertEqual(cache.count("trial"),60)
            self.assertTrue(cache.hit("trial","0","fp"))

    def test_memory_eviction_and_unsafe_path(self):
        with self.open(memory=2048) as cache:
            cache.save("trial",[(str(i),"fp") for i in range(100)])
            self.assertLessEqual(cache.used,2048)
            self.assertLess(cache.count("trial"),100)
        path=next(self.root.glob("*.proofs"))
        path.chmod(0o644)
        with self.assertRaises(ValueError):
            with self.open():
                pass

    def test_observed_load_reports_completed_cache_bytes_not_idle_time(self):
        with self.open(memory=2048,profile=False) as cache:
            cache.save("trial",[(str(i),"fp") for i in range(100)])
        path=next(self.root.glob("*.proofs"))
        size=path.stat().st_size
        with patch.object(v,"report") as messages:
            with self.open(memory=2048) as cache:
                self.assertTrue(cache.hit("trial","0","fp"))
                self.assertEqual(cache.count("trial"),100)
            lines=[x.args[0] for x in messages.call_args_list]
            self.assertIn(f"Loading proof journal index: {size:,}/{size:,} bytes processed",lines)
        with patch.object(v,"report") as messages:
            with self.open(memory=2048,profile=False) as cache:
                self.assertTrue(cache.hit("trial","0","fp"))
            self.assertFalse(messages.called)
        clock=[0.]
        with patch.object(j.time,"monotonic",lambda:clock[0]),patch.object(v,"report") as messages:
            work=j._Work("fixture","bytes",enabled=True,total=2)
            clock[0]=200
            work.advance(0)
            self.assertEqual(messages.call_count,1)
            work.advance(1)
            self.assertEqual(messages.call_count,2)
            clock[0]=400
            work.advance(0)
            self.assertEqual(messages.call_count,2)
            work.advance(1)
            self.assertEqual(messages.call_count,3)

    def test_disk_index_exact_and_corrupt_routing_is_a_miss(self):
        from athena import proof_index
        with self.open(memory=2048) as cache:
            cache.save("trial",[(str(i),"fp") for i in range(100)])
        with self.open(memory=2048,remember=True) as cache:
            self.assertEqual(cache.count("trial"),100)
            self.assertTrue(all(cache.hit("trial",str(i),"fp") for i in range(100)))
            self.assertFalse(cache.hit("trial","0","other"))
            pos,_,length=cache.disk_index._probe(proof_index.key("trial","0"))
            os.pwrite(cache.disk_index.file.fileno(),proof_index.SLOT.pack(proof_index.key("trial","0"),2**64-1,length),pos)
            self.assertFalse(cache.hit("trial","0","fp"))
            self.assertTrue(cache.hit("trial","99","fp"))
        with self.open(memory=2048) as cache:
            self.assertTrue(cache.hit("trial","0","fp"))
            os.ftruncate(cache.disk_index.file.fileno(),0)
            self.assertFalse(cache.hit("trial","0","fp"))

if __name__=="__main__":
    unittest.main()
