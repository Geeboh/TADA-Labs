import hashlib
import inspect
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from athena import backend, cold_storage as cold, doctor_verify as v, performance_cycle as cycle, result_journal as j


class PerformanceCycle(unittest.TestCase):
    def test_compare_requires_matched_work_and_repeatability(self):
        runs = [dict(arm=arm, implementation=arm.lower()*64, workload="a"*64, environment="b"*64, output="c"*64,
                     rows=10, bytes=100, elapsed_seconds=seconds, cpu_seconds=seconds,
                     passed=True, failures=0, peak_bytes=10)
                for arm,seconds in zip("ABBA",(100,90,90,100))]
        self.assertTrue(cycle.compare(runs,peak_bytes_limit=20)["supported"])
        self.assertFalse(cycle.compare(runs,peak_bytes_limit=9)["supported"])
        for key,value in (("output","d"*64),("workload","e"*64),("rows",9),
                          ("environment","f"*64),("passed",False),("failures",1),
                          ("elapsed_seconds",98),("cpu_seconds",float("nan"))):
            changed=[dict(r) for r in runs]
            changed[2][key]=value
            self.assertFalse(cycle.compare(changed,peak_bytes_limit=20)["supported"], key)

    def test_observation_is_latest_per_operation_and_advisory(self):
        rows=[dict(started_at=1,phase="prepare receipts",stage_ms={"validation":2,"file sync":8}),
              dict(started_at=1,phase="prepare receipts",stage_ms={"validation":6,"file sync":14}),
              dict(started_at=1,phase="prepare trials",stage_ms={"validation":6,"file sync":14,"compression":2})]
        report=cycle.observations(rows)
        self.assertEqual(report["authority"],"advisory only")
        self.assertEqual(len(report["candidates"]),1)
        self.assertEqual(report["candidates"][0]["measured_share"],.636)
        self.assertEqual(cycle.observations([])["status"],"Awaiting measured profile")

    def test_department_priority_uses_total_observed_work_and_rejects_invalid(self):
        rows=[dict(name="rare",calls=1,ms=100,p95=100),
              dict(name="frequent",calls=100,ms=2,p95=3),
              dict(name="invalid",calls=1,ms=float("nan"),p95=1),
              dict(name="invalid count",calls=-1,ms=2,p95=2),
              dict(name="overflow",calls=16384,ms=10**1000,p95=1),
              dict(name="large",calls=16384,ms=10**308,p95=1)]
        self.assertEqual([row["name"] for row in cycle.department_priorities(rows)],["frequent","rare"])
        self.assertEqual(cycle.department_priorities(rows)[0]["estimated_elapsed_ms"],200)
        self.assertEqual(cycle.department_priorities(None),[])

    def test_return_only_changes_preserve_exact_old_validator_sources(self):
        for fn,expected in ((v.verify_trial,"1849ee2ded975c6681db2891d52f4b39d8d9d9ab437647213f0d4c403870e2cf"),
                            (v.verify_receipt,"e6e7c7a9b33f304ca2c758f25eb72dde2dba00a12e10a41db3429bd5ab51f3bb"),
                            (backend.verify_receipt_record,"a9749fb7cf53cc34df3dd75ff0c2dd41e4c9e0365010c0a2b8de0b1ab03f739d")):
            self.assertEqual(hashlib.sha256(v._proof_source(fn).encode()).hexdigest(),expected)
            future=inspect.getsource(fn)+"    # changed validator\n"
            with patch.object(v.inspect,"getsource",return_value=future):
                self.assertEqual(v._proof_source(fn),future)

    def test_fresh_receipt_exact_factor_and_corruption(self):
        for value in ({"unicode":"π", "nested":[1,True,None,{"x":"y"}]}, "a"*1024):
            body={"job":{"id":"fixture","attempts":0},"result":value}
            key=j.task_key("trial",body["job"])
            sha=j.digest(j.encode([1,key,body]))
            raw=j.encode(dict(version=1,key=key,body=body,sha256=sha))
            fields,payload=cold.make_record("receipts",key,[sha],raw.decode("ascii"))
            self.assertEqual(cold.reconstruct(fields,payload).encode("ascii"),raw)
            with self.assertRaises(ValueError):
                cold.make_record("receipts",key,["0"*64],raw.decode("ascii"))

    def test_warm_cache_hit_independent_of_cold_miss(self):
        with tempfile.TemporaryDirectory() as tmp:
            dir=Path(tmp)
            values=[b"warm", b"cold"]
            keys=[cold.digest(raw) for raw in values]
            for key,raw in zip(keys,values):
                p=dir/(key+".parquet"); p.write_bytes(raw); p.chmod(0o600)
            reader=SimpleNamespace(directory=dir,pending=None,offline=True)
            reader.manifests=lambda: {key:(len(raw),1,len(raw)) for key,raw in zip(keys,values)}
            entered,release,hit=threading.Event(),threading.Event(),threading.Event()
            failures=[]
            def check(file,**kwargs):
                if file==keys[1]:
                    entered.set()
                    if not release.wait(5): raise AssertionError("miss not released")
            reader.check_file=check
            class Duck:
                def execute(self,sql,args):
                    key=Path(args[0]).stem
                    return SimpleNamespace(fetchall=lambda:[(key,values[keys.index(key)])])
            reader.conn=lambda:Duck()
            def get(i):
                key=keys[i]
                return cold.Reader._object(reader,dict(file=key,object=key))
            self.assertEqual(get(0),values[0])
            def run(i):
                try:
                    if get(i)!=values[i]: raise AssertionError("wrong object")
                    if not i: hit.set()
                except BaseException as exc:
                    failures.append(exc)
            miss=threading.Thread(target=run,args=(1,))
            warm=threading.Thread(target=run,args=(0,))
            miss.start()
            try:
                self.assertTrue(entered.wait(2))
                warm.start()
                self.assertTrue(hit.wait(2),"warm hit blocked behind cold miss")
            finally:
                release.set()
                miss.join()
                if warm.ident is not None: warm.join()
            self.assertFalse(failures)
