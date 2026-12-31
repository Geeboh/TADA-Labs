"""Portable exact-byte/partition tests; real PostgreSQL in test_doctor_verify."""
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from concurrent.futures import ThreadPoolExecutor
import sqlite3
import unittest
from unittest.mock import patch
from types import SimpleNamespace

from athena import cold_qualification as q, cold_storage as cold
from athena import doctor_verify as v, research


def trial(n):
    doc={"lab":"LAB-001","case":n,"values":[n]*128}
    raw=research.dump(doc)
    row=(n,f"trial-{n}","LAB-001",n,research.digest(doc),"stamp",len(raw.encode()),
         None,None,None,None,None,len(raw.encode()),sha256(raw.encode()).hexdigest())
    return row,raw


class Checkpoints(unittest.TestCase):
    def setUp(self):
        self.base=Path(self.enterContext(TemporaryDirectory()))
        self.conn=self.enterContext(closing(sqlite3.connect(self.base/"proofs")))
        self.conn.execute("""CREATE TABLE proofs(authority TEXT,kind TEXT,identity TEXT,
            fingerprint TEXT,checked INT,mac TEXT,PRIMARY KEY(authority,kind,identity))""")
        self.cache=v.Proofs(self.conn,b"x"*32,"fixture")
        self.progress=SimpleNamespace(count=0,reused=0,payload_bytes=0)
        def advance(count=1,reused=0,payload_bytes=0):
            self.progress.count+=count
            self.progress.reused+=reused
            self.progress.payload_bytes+=payload_bytes
        self.progress.advance=advance

    def test_parallel_hot_check_only_commits_complete_batch(self):
        rows=[trial(i) for i in range(1,5)]
        pending=[(row,*q.hot_fingerprint("context","trials",row)) for row,_ in rows]
        with ThreadPoolExecutor(max_workers=2) as pool,patch.object(q,"PARALLEL_BYTES",0):
            bad=[(row[0],raw if i!=2 else raw.replace("128","129")+"x") for i,(row,raw) in enumerate(rows)]
            with patch.object(cold,"_copy_payloads",return_value=iter(bad)):
                with self.assertRaises(ValueError):
                    q._verify_hot(None,"trials",self.cache,self.progress,pending,pool)
            self.assertEqual(self.cache.count("parquet-hot-trials"),0)
            bad=[(row[0],raw if i!=2 else raw.replace('"case":3','"case":4')) for i,(row,raw) in enumerate(rows)]
            with patch.object(cold,"_copy_payloads",return_value=iter(bad)):
                with self.assertRaisesRegex(ValueError,"bytes changed"):
                    q._verify_hot(None,"trials",self.cache,self.progress,pending,pool)
            self.assertEqual(self.cache.count("parquet-hot-trials"),0)
            with patch.object(cold,"_copy_payloads",return_value=iter((r[0],raw) for r,raw in rows)):
                q._verify_hot(None,"trials",self.cache,self.progress,pending,pool)
        self.assertEqual(self.cache.count("parquet-hot-trials"),4)
        self.assertEqual(self.progress.count,4)
        row=rows[0][0]
        identity,fp=q.hot_fingerprint("context","trials",row)
        self.assertTrue(self.cache.hit("parquet-hot-trials",identity,fp))
        changed=(*row[:13],"0"*64)
        self.assertFalse(self.cache.hit("parquet-hot-trials",identity,q.hot_fingerprint("context","trials",changed)[1]))

    def test_spawn_parallel_and_failed_worker_recheck(self):
        from concurrent.futures import ProcessPoolExecutor
        from concurrent.futures.process import BrokenProcessPool
        from multiprocessing import get_context
        rows=[trial(i) for i in range(1,5)]
        pending=[(row,*q.hot_fingerprint("ctx","trials",row)) for row,_ in rows]
        def copy(_db,_kind,_rows):
            yield from ((row[0],raw) for row,raw in rows)
        with patch.object(q,"PARALLEL_BYTES",0),patch.object(cold,"_copy_payloads",side_effect=copy):
            with ProcessPoolExecutor(2,mp_context=get_context("spawn")) as pool:
                q._verify_hot(None,"trials",self.cache,self.progress,pending,pool)
            self.assertEqual(self.progress.count,4)
            self.assertEqual(self.cache.count("parquet-hot-trials"),4)
            class Broken:
                def map(self,*args,**kwargs):
                    raise BrokenProcessPool("fixture worker death")
            pool=Broken()
            q._verify_hot(None,"trials",self.cache,self.progress,pending,pool)
            self.assertTrue(pool.athena_disabled)
            self.assertEqual(self.progress.count,8)

    def test_partition_scan_reuses_only_current_matching_root_and_hot_bytes(self):
        from hashlib import sha256
        rows=[trial(i) for i in range(1,6)]
        def page(start,limit):
            values=[]
            for row,raw in rows:
                if row[0]>start:
                    values.append(row[:13])
            return values[:limit]
        class Result:
            def __init__(self,data):self.data=data
            def fetchone(self):return self.data[0]
            def fetchall(self):return self.data
            def __iter__(self):return iter(self.data)
        class Raw:
            def execute(self,sql,args=()):
                if not args:
                    return Result([(len(rows),)])
                if sql.startswith("SELECT wanted.pos"):
                    return Result([(r[0],r[6],r[13]) for r,_ in rows if r[0] in args[0]])
                return Result(page(*args))
        db=SimpleNamespace(raw=Raw(),schema="athena_native_"+"a"*32,cold_payloads=False)
        copied=[]
        def copy(_db,_kind,batch):
            for row in batch:
                copied.append(row[0])
                yield row[0],dict((r[0],raw) for r,raw in rows)[row[0]]
        with patch.object(q,"PARTITION",2),patch.object(cold,"_copy_payloads",side_effect=copy):
            self.assertEqual(q._scan(db,None,self.cache,"ctx","inv","trials",None),(5,0))
            self.assertEqual(copied,[1,2,3,4,5])
            copied.clear()
            self.assertEqual(q._scan(db,None,self.cache,"ctx","inv","trials",None),(5,5))
            self.assertEqual(copied,[])
            # Recompute the actual source payload and metadata, changing
            # only one member of the middle partition.
            row,raw=rows[2]
            doc={"lab":"LAB-001","case":3,"values":[7]*128}
            raw=research.dump(doc)
            changed=(*row[:4],research.digest(doc),"changed-stamp",len(raw.encode()),
                     *row[7:12],len(raw.encode()),sha256(raw.encode()).hexdigest())
            rows[2]=(changed,raw)
            self.assertEqual(q._scan(db,None,self.cache,"ctx","inv","trials",None),(5,4))
            self.assertEqual(copied,[3])
            copied.clear()
            self.assertEqual(q._scan(db,None,self.cache,"ctx","inv","trials",None),(5,5))
            self.assertEqual(copied,[])

    def test_partition_checkpoint_binds_inventory_and_counts(self):
        fp=q.partition_fingerprint("ctx","inventory",8,20,5,"root")
        self.cache.save("partition",[("0",fp)])
        self.assertTrue(self.cache.hit("partition","0",fp))
        for args in (("ctx","different",8,20,5,"root"),("ctx","inventory",8,20,4,"root"),
                     ("ctx","inventory",8,20,5,"changed"),("new","inventory",8,20,5,"root")):
            self.assertFalse(self.cache.hit("partition","0",q.partition_fingerprint(*args)))
        with self.conn:
            self.conn.execute("UPDATE proofs SET mac='invalid'")
        self.assertFalse(self.cache.hit("partition","0",fp))

    def test_stale_reference_never_authorizes_partition_seal(self):
        reader=SimpleNamespace(validator="new",_object=lambda f:b"payload")
        ref={"validator":"old","id":"id","meta":[]}
        row,_=trial(1)
        with patch.object(cold,"_ref",return_value=("pointer",ref)), \
             patch.object(cold,"make_record") as validate, \
             patch.object(cold,"reconstruct",return_value="raw"):
            self.assertEqual(q._page(None,reader,self.cache,"ctx","trials",[row],self.progress,None),(1,False))
            self.assertEqual(validate.call_count,1)
        self.assertEqual(self.progress.reused,0)

    def test_current_acknowledgement_checked_before_hot_reuse(self):
        row=(1,"receipt","checksum","bad-ack",None,"stamp",10,None,None,None,None,None,10,"a"*64)
        with self.assertRaisesRegex(ValueError,"acknowledgement"):
            q.hot_fingerprint("ctx","receipts",row)

    def test_query_bound_current_hot_content_and_ordered_root(self):
        db=SimpleNamespace(schema="athena_native_0123456789abcdef0123456789abcdef",cold_payloads=False)
        sql=q.query(db,"receipts")
        self.assertNotIn("sha256",sql.rsplit("ORDER BY",1)[-1])
        self.assertNotIn("qualified_window",sql)
        self.assertIn("t.rowid>%s ORDER BY t.rowid LIMIT %s",sql)
        self.assertIn("pg_catalog.convert_to(record,'UTF8')",q.hot_query("receipts"))
        self.assertIn("unnest(%s::bigint[])",q.hot_query("receipts"))
        db.cold_payloads=True
        self.assertEqual(q.query(db,"receipts").count("AND t.cold_pointer IS NULL"),2)
        row,_=trial(1)
        self.assertNotEqual(q.root([row]),q.root([(*row[:-1],"f"*64)]))

    def test_archive_only_windows_do_no_hot_queries_and_group_seals(self):
        rows=[trial(i)[0][:13] for i in range(1,9)]
        rows=[(*r[:7],"pointer",*r[8:]) for r in rows]
        class Result:
            def __init__(self,values):self.values=values
            def fetchall(self):return self.values
            def fetchone(self):return self.values[0]
        class Raw:
            def execute(self,sql,args=()):
                if not args:return Result([(len(rows),)])
                if sql.startswith("SELECT wanted.pos"):raise AssertionError("archive hash query")
                return Result([r for r in rows if r[0]>args[0]][:args[1]])
        reader=SimpleNamespace(validator="current")
        db=SimpleNamespace(raw=Raw(),schema="athena_native_"+"a"*32,cold_payloads=True)
        store=self.cache.save
        sizes=[]
        def observe(kind,items):
            sizes.append(len(items));store(kind,items)
        with patch.object(q,"PARTITION",2),patch.object(q,"SEAL_BATCH",3), \
             patch.object(cold,"_ref",return_value=("pointer",{"validator":"current"})) as ref, \
             patch.object(self.cache,"save",side_effect=observe) as save:
            self.assertEqual(q._scan(db,reader,self.cache,"ctx","inv","trials",None),(8,8))
            self.assertEqual(sizes,[3,1])
            self.assertEqual(ref.call_count,8)
            self.assertEqual(q._scan(db,reader,self.cache,"ctx","inv","trials",None),(8,8))
            self.assertEqual(ref.call_count,8)

    def test_missing_duplicate_size_mismatch_hot_hash_rejected(self):
        row,_=trial(1)
        for data in ([],[(1,row[6]+1,row[13])],[(1,row[6],row[13])]*2,[(2,row[6],row[13])]):
            db=SimpleNamespace(raw=SimpleNamespace(execute=lambda *args:iter(data)))
            with self.assertRaises(ValueError):
                q._attach_hashes(db,"trials",[row[:13]],dict(hash_seconds=0.,hash_batches=0,hash_bytes=0))

    def test_exact_progress_only_source_aliases_preserve_proof_context(self):
        from athena import proof_compat
        reader=SimpleNamespace(db=SimpleNamespace(authority_id="a",cold_payloads=True),
                               validator="b",key=b"x"*32)
        old=["66c6c4153e6f5245428424d787d1fbd2b4ae9e7c8354471b5444c5e706f8e908",
             "cd8ced901fd4920c96339c0f0fb38e8f87e682beccaa9b4790bee32695dd6d80"]
        # A real cold admission policy change must invalidate partition seals.
        self.assertNotEqual(q.context(reader,"epoch"),q._fingerprint("parquet-qualification-v1",
            "a","epoch","b",True,sha256(reader.key).hexdigest(),old))
        self.assertEqual(proof_compat.source_digest(cold.__file__),sha256(Path(cold.__file__).read_bytes()).hexdigest())
        path=self.base/"cold_storage.py"
        changed=Path(cold.__file__).read_bytes()+b"\n# changed after review"
        path.write_bytes(changed)
        self.assertEqual(proof_compat.source_digest(path),sha256(changed).hexdigest())

    def test_read_only_archive_inventory_reports_only_completed_checks(self):
        clock=[0.]
        reader=cold.Reader.__new__(cold.Reader)
        reader.directory=self.base
        reader.pending=None
        reader.inventory={}
        for n in range(3):
            raw=bytes([n])*128
            digest=sha256(raw).hexdigest()
            path=self.base/(digest+".parquet")
            path.write_bytes(raw)
            path.chmod(0o600)
            reader.inventory[digest]=(len(raw),1,len(raw))
        reader.manifests=lambda **kw:reader.inventory
        original=reader.check_file
        def check(file,**kwargs):
            result=original(file,**kwargs)
            clock[0]+=3
            return result
        reader.check_file=check
        with patch.object(v,"report") as messages,patch.object(v.time,"monotonic",lambda:clock[0]):
            self.assertEqual(reader.check_inventory(full=True,observe=True),3)
            lines=[x.args[0] for x in messages.call_args_list]
            for n in range(4):
                self.assertTrue(any(f"Parquet startup segments {n}/3" in line for line in lines),lines)
            self.assertIn("Reading Parquet segment registry",lines)
        last=next(reversed(reader.inventory))
        (self.base/(last+".parquet")).write_bytes(b"x"*128)
        with patch.object(v,"report") as messages,patch.object(v.time,"monotonic",lambda:clock[0]):
            with self.assertRaisesRegex(ValueError,"segment hash differs"):
                reader.check_inventory(full=True,observe=True)
            self.assertFalse(any("Parquet startup segments 3/3" in x.args[0] for x in messages.call_args_list))

    def test_legacy_hot_namespace_only_for_exact_reviewed_contract(self):
        reader=SimpleNamespace(db=SimpleNamespace(authority_id="a",cold_payloads=True),
                               validator="b",key=b"x"*32)
        ctx=q.hot_context(reader,"epoch","new")
        self.assertNotEqual(ctx,"new")
        self.assertNotEqual(ctx,q.hot_context(reader,"other","new"))
        with patch.object(q,"hot_query",lambda kind:"changed"):
            self.assertEqual(q.hot_context(reader,"epoch","new"),"new")



if __name__=="__main__":
    unittest.main()
