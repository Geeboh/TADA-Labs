"""Rehearse the installer with synthetic suites and in-memory Git responses."""
from contextlib import redirect_stdout
from hashlib import sha1
from io import StringIO
import os
import json
from types import SimpleNamespace
from pathlib import Path
import runpy
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from athena import qualification


ROOT = Path(__file__).resolve().parents[1]
REVISION = "a"*40


class QualificationTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()

    def run_checks(self, modules, suite_timeout=600, *, env=None, split=None, slots=2):
        tests = self.root/"tests"
        tests.mkdir()
        for name, source in modules.items():
            (tests/f"test_{name}.py").write_text(source)
        # The isolated interpreter discovers only the tiny synthetic suite above.
        program = """import runpy
import sys,json
q = runpy.run_path(sys.argv[1])
g = q['qualify'].__globals__
g['workers'] = lambda count: min(count,int(sys.argv[3]))
if sys.argv[4]:
    g['_SPLIT'] = json.loads(sys.argv[4])
q['qualify'](suite_timeout=float(sys.argv[2]))
"""
        return subprocess.run([sys.executable,"-I","-B","-S","-c",program,qualification.__file__,str(suite_timeout),str(slots),json.dumps(split) if split else ""],
                              cwd=self.root, text=True, capture_output=True, timeout=20,
                              env=dict(os.environ,TMPDIR=str(self.root),**(env or {})))

    def test_concurrent_suites_reach_barrier_and_report_exact_counts(self):
        # An overlap requirement avoids timing assertions on a busy CI host.
        module = """import os, tempfile, time, unittest
from pathlib import Path

class Example(unittest.TestCase):
    def test_overlap(self):
        Path('{name}').write_text(str(os.getpid())+' '+tempfile.gettempdir())
        deadline = time.monotonic()+8
        while not Path('{other}').exists():
            self.assertLess(time.monotonic(), deadline)
            time.sleep(.01)

    @unittest.skip("fixture")
    def test_skip(self):
        pass
"""
        result = self.run_checks({a:module.format(name=a,other=b) for a,b in (("left","right"),("right","left"))})
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertIn("4 checks across 2 suites",result.stdout)
        self.assertIn("2 passed · 2 skipped",result.stdout)
        self.assertIn("0 expected environmental skips · 0 unavailable coverage · 2 unclassified",result.stdout)
        left,right = [(self.root/f).read_text().split(" ",1) for f in ("left","right")]
        self.assertNotEqual(left[0],right[0])
        self.assertNotEqual(left[1],right[1])
        for _,folder in (left,right):
            self.assertTrue(Path(folder).is_relative_to(self.root))
            self.assertFalse(Path(folder).exists())

    def test_worker_does_not_inherit_parent_lifecycle_observations(self):
        env={"ATHENA_UI_STAGE":"2/5","ATHENA_UI_RECEIPTS":"1182053",
             "ATHENA_UI_LIFECYCLE":"1","ATHENA_UI_TIMINGS":"[3,600,10,20,30]",
             "ATHENA_UI_STAGE_STARTED":"100","ATHENA_UI_FUTURE":"fixture",
             "ATHENA_QUALIFICATION_HISTORY":str(self.root/"prior.json"),
             "ATHENA_QUALIFICATION_REPORT":str(self.root/"report.json"),
             "ATHENA_QUALIFICATION_WORKERS":"1",
             "ATHENA_QUALIFICATION_TMPFS":"disk",
             "ATHENA_ISOLATION_FIXTURE":"retained"}
        result=self.run_checks({"isolated":"""import os,subprocess,sys,unittest
class Example(unittest.TestCase):
    def test_environment(self):
        for name in os.environ:
            self.assertFalse(name.startswith(('ATHENA_UI_', 'ATHENA_QUALIFICATION_')),name)
        self.assertEqual(os.environ.get('ATHENA_ISOLATION_FIXTURE'),'retained')
        subprocess.run([sys.executable,'-c',
            "import os; assert not any(k.startswith('ATHENA_UI_') for k in os.environ)"],check=True)
"""},env=env)
        self.assertEqual(result.returncode,0,result.stderr)
        # The parent still owns its report and produces exact qualification.
        report=json.loads((self.root/"report.json").read_text())
        self.assertTrue(report["passed"])
        self.assertEqual(report["expected"],1)
        self.assertEqual(report["missing"],[])

    def test_skip_coverage_categories_are_not_passes(self):
        self.assertEqual(qualification.skip_coverage([
            {"outcome":"passed"}, {"outcome":"skipped", "skip_category":"PostgreSQL fixture unavailable"},
            {"outcome":"skipped", "skip_category":"expected hosted-runner environment"},
            {"outcome":"skipped"}]),
            {"PostgreSQL fixture unavailable":1,"expected hosted-runner environment":1,"unclassified skip":1})

    def test_failed_suite_raises_and_preserves_diagnostic(self):
        result = self.run_checks({"broken":"""import unittest
class Example(unittest.TestCase):
    def test_failure(self):
        self.fail('intentional regression')
"""})
        self.assertNotEqual(result.returncode,0)
        self.assertIn("intentional regression",result.stderr)
        self.assertIn("ATHENA · Failed check: test_broken.Example.test_failure",result.stderr)
        self.assertIn("Installation stopped in test_broken",result.stderr)

    def test_individual_cases_overlap_and_report_exact_identities(self):
        module = """import os, time, unittest
from pathlib import Path
class Example(unittest.TestCase):
    def rendezvous(self, name, other):
        self.assertNotIn('ATHENA_QUALIFICATION_REPORT',os.environ)
        Path(name).write_text(str(os.getpid()))
        deadline=time.monotonic()+8
        while not Path(other).exists():
            self.assertLess(time.monotonic(),deadline)
            time.sleep(.01)
    def test_left(self):
        self.rendezvous('left','right')
    def test_right(self):
        self.rendezvous('right','left')
"""
        report = self.root/"observed.json"
        result = self.run_checks({"audited":module},split={"test_audited.Example":["test_left","test_right"]},
                                 env={"ATHENA_QUALIFICATION_REPORT":str(report)})
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertNotEqual((self.root/"left").read_text(),(self.root/"right").read_text())
        data = json.loads(report.read_text())
        self.assertEqual(data["workers"],2)
        self.assertTrue(data["passed"])
        self.assertEqual(data["expected"],2)
        self.assertEqual(data["missing"],[])
        self.assertEqual({r["id"] for r in data["tests"]},{"test_audited.Example.test_left",
                                                          "test_audited.Example.test_right"})
        for row in data["tests"]:
            self.assertEqual(row["outcome"],"passed")
            self.assertGreaterEqual(row["wall"],0)
            self.assertGreaterEqual(row["cpu"],0)
            for key in ("read_bytes","write_bytes"):
                self.assertTrue(row[key] is None or row[key]>=0)

    def test_new_or_shared_fixture_cases_keep_module_together(self):
        class Fixture(unittest.TestCase):
            def test_a(self): pass
            def test_b(self): pass
        group = (Fixture("test_a"),Fixture("test_b"))
        prefix = group[0].id().rsplit(".",1)[0]
        with patch.object(qualification,"_SPLIT",{prefix:{"test_a"}}):
            groups,_ = qualification.group_cases(group)
            self.assertEqual(list(groups.values()),[list(group)])
        with patch.object(qualification,"_SPLIT",{prefix:{"test_a","test_b"}}):
            with patch.object(Fixture,"setUpClass",classmethod(lambda cls:None)):
                groups,_ = qualification.group_cases(group)
                self.assertEqual(list(groups.values()),[list(group)])

    def test_real_managed_storage_cases_split_and_acl_is_prioritised(self):
        import test_managed_storage
        cases=list(qualification.cases(unittest.defaultTestLoader.loadTestsFromModule(test_managed_storage)))
        groups,count=qualification.group_cases(cases)
        self.assertEqual(count,1)
        self.assertEqual(set(groups),{case.id() for case in cases})
        self.assertTrue(all(len(group)==1 for group in groups.values()))
        # A fast result on a prior filesystem must not demote the host ACL check.
        prior={case.id():.001 for case in cases}
        self.assertEqual(qualification.schedule(groups,prior)[-1],qualification._ACL_CASE)

    def test_prior_wall_timings_drive_longest_first_and_no_tests_are_cached(self):
        module = """import unittest
from pathlib import Path
class Example(unittest.TestCase):
    def test_a(self):
        with Path('order').open('a') as stream:
            stream.write('a')
    def test_b(self):
        with Path('order').open('a') as stream:
            stream.write('b')
"""
        report = self.root/"prior.json"
        report.write_text(json.dumps({"tests":[{"id":"test_ordered.Example.test_a","wall":10,"outcome":"passed"},
                                               {"id":"test_ordered.Example.test_b","wall":.1,"outcome":"passed"}]}))
        result = self.run_checks({"ordered":module},split={"test_ordered.Example":["test_a","test_b"]},slots=1,
                                 env={"ATHENA_QUALIFICATION_HISTORY":str(report)})
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual((self.root/"order").read_text(),"ab")
        report.write_text("bad json")
        with patch.dict(os.environ,ATHENA_QUALIFICATION_HISTORY=str(report)):
            self.assertEqual(qualification.history(),{})

    def test_failure_publishes_partial_telemetry(self):
        report = self.root/"failed.json"
        result = self.run_checks({"broken":"""import unittest
class Example(unittest.TestCase):
    def test_failure(self):
        self.fail('fixture rejected')
"""},env={"ATHENA_QUALIFICATION_REPORT":str(report)})
        self.assertNotEqual(result.returncode,0)
        data = json.loads(report.read_text())
        self.assertFalse(data["passed"])
        self.assertEqual(data["tests"][0]["outcome"],"failed")
        self.assertEqual(data["tests"][0]["id"],"test_broken.Example.test_failure")

    def test_ram_requires_authentic_mount_and_spare_capacity(self):
        with (patch.dict(os.environ,ATHENA_QUALIFICATION_TMPFS="auto"),
              patch.object(qualification,"available_memory",return_value=4<<30),
              patch.object(Path,"read_text",return_value="11 1 0:0 / /dev/shm rw - tmpfs tmpfs rw"),
              patch.object(os,"access",return_value=True),
              patch.object(os,"statvfs",return_value=SimpleNamespace(f_bavail=1<<30,f_frsize=1))):
            self.assertEqual(qualification.scratch_location(4),(None,"disk"))
            with patch.object(os,"statvfs",return_value=SimpleNamespace(f_bavail=2<<30,f_frsize=1)):
                self.assertEqual(qualification.scratch_location(4),("/dev/shm","ram"))
                with patch.object(Path,"read_text",return_value="11 1 0:0 / /dev/shm rw - ext4 disk rw"):
                    self.assertEqual(qualification.scratch_location(4),(None,"disk"))
        with patch.object(qualification,"available_memory",return_value=192<<20):
            self.assertEqual(qualification.memory_slots(3),4)

    def test_empty_discovery_fails_closed(self):
        result = self.run_checks({})
        self.assertNotEqual(result.returncode,0)
        self.assertIn("No installer checks",result.stderr)

    def test_hung_suite_reports_current_test_and_reaps_stubborn_workers(self):
        module = """import os, signal, tempfile, time, unittest
from pathlib import Path
class Example(unittest.TestCase):
    def test_hung(self):
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        Path(__name__).write_text(str(os.getpid())+" "+tempfile.gettempdir())
        time.sleep(30)
"""
        result = self.run_checks({"a":module,"b":module},suite_timeout=1)
        self.assertNotEqual(result.returncode,0)
        self.assertIn("Installation timed out",result.stderr)
        self.assertIn(".Example.test_hung",result.stderr)
        self.assertNotIn(" passed",result.stdout)
        for name in ("test_a","test_b"):
            pid, scratch = (self.root/name).read_text().split(" ",1)
            with self.assertRaises(ProcessLookupError):
                os.kill(int(pid),0)
            self.assertFalse(Path(scratch).exists())

    def test_quota_limits_and_missing_configuration(self):
        data = {"cpu.max":"250000 100000","memory.max":"max","meminfo":"MemAvailable: 800000 kB"}
        def read(path):
            if path.name not in data:
                raise FileNotFoundError
            return data[path.name]
        with patch.object(Path,"read_text",read), patch.object(os,"sched_getaffinity",return_value=set(range(8))):
            self.assertEqual(qualification.workers(12),2)
            data.update({"memory.max":str(500<<20),"memory.current":str(490<<20)})
            self.assertEqual(qualification.workers(12),1)
            data.clear()
            self.assertEqual(qualification.workers(3),3)
            self.assertEqual(qualification.workers(12),8)


class BatchStagingTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(redirect_stdout(StringIO()))
        self.stage = runpy.run_path(str(ROOT/"athena-install"))["materialize"]
        self.versions = self.root/"versions"
        self.versions.mkdir()
        self.content = {"athena-install":b"mock launcher","tests/test_director.py":b"# mock test",
                        "athena/qualification.py":b"# mock suite", "docs/athena-library/sample":b"x\n\x00\x81\n",
                        "docs/ATHENA-FURL-RESEARCH.md":b"pinned science",
                        "docs/representation/replay-engine-v1.zip":b"\x00\xff",
                        "docs/future-research.md":b"future source"}
        self.link = self.root/"current"
        self.previous = self.root/"prior"
        self.previous.write_text("kept")
        self.link.symlink_to(self.previous)

    def exercise(self, corrupt=lambda batch:batch, fail=False, preflight_failure=False):
        listing, ids, batch = [],[],bytearray()
        for name,data in self.content.items():
            oid = sha1(b"blob "+str(len(data)).encode()+b"\0"+data).hexdigest()
            ids.append(oid)
            listing.append(f"100644 blob {oid}\t{name}")
            batch.extend(f"{oid} blob {len(data)}\n".encode()+data+b"\n")
        def git(root,*args):
            self.assertEqual(root,self.root)
            if args[0]=="ls-tree":
                self.assertEqual(args,("ls-tree","-r","-z",REVISION,"--","athena","athena-install","docs","tests"))
            return {"rev-parse":REVISION,"ls-tree":"\0".join(listing)+"\0"}[args[0]]
        def run(args,**kwargs):
            self.assertTrue(kwargs["check"])
            if args[0]=="git":
                self.assertEqual(args,["git","cat-file","--batch"])
                self.assertEqual(kwargs["input"],("\n".join(ids)+"\n").encode())
                return subprocess.CompletedProcess(args,0,stdout=corrupt(bytes(batch)))
            if preflight_failure:
                self.assertEqual(args[:5],[sys.executable,"-E","-B","-S","-m"])
                self.assertEqual(args[5],"athena.storage_preflight")
                self.assertEqual(kwargs["timeout"],25)
                raise subprocess.CalledProcessError(1,args)
            self.assertEqual(args[:4],[sys.executable,"-B","-S","-m"])
            self.assertEqual(args[4],"athena.qualification" if "athena/qualification.py" in self.content else "unittest")
            self.assertEqual(kwargs["env"]["TMPDIR"],str(kwargs["cwd"]))
            self.assertFalse((self.versions/REVISION).exists())
            for name,data in self.content.items():
                self.assertEqual((kwargs["cwd"]/name).read_bytes(),data)
            if fail:
                raise subprocess.CalledProcessError(1,args)
            return subprocess.CompletedProcess(args,0)
        with patch.dict(self.stage.__globals__,git=git), patch.object(subprocess,"run",side_effect=run) as runner:
            output = self.stage(self.root,self.versions,"origin/main")
            self.assertEqual(runner.call_count,2)
            return output

    def test_one_batch_preserves_binary_and_full_checks_precede_installation(self):
        target = self.exercise()
        self.assertEqual(target,self.versions/REVISION/"athena-install")
        self.assertEqual(target.stat().st_mode & 0o777,0o700)
        self.assertEqual(self.link.resolve(),self.previous)

    def test_native_preflight_failure_precedes_qualification_and_publication(self):
        self.content["athena/storage_preflight.py"]=b"# native connectivity probe"
        (self.root/"ledger-backend.json").write_text("{}")
        with self.assertRaises(subprocess.CalledProcessError):
            self.exercise(preflight_failure=True)
        self.assertEqual(list(self.versions.iterdir()),[])
        self.assertEqual(self.link.resolve(),self.previous)

    def test_previous_release_uses_unittest_discovery(self):
        del self.content["athena/qualification.py"]
        self.assertTrue(self.exercise().is_file())

    def test_reject_wrong_object_partial_output_and_failed_suite(self):
        for corrupt in (lambda b:b[:-1], lambda b:b+b"extra",lambda b:b"x"+b[1:],
                        lambda b:b.replace(b" blob ",b" tree ",1),
                        lambda b:b.replace(b"mock launcher",b"fake launcher",1)):
            with self.subTest(corrupt=corrupt),self.assertRaises(ValueError):
                self.exercise(corrupt)
            self.assertEqual(list(self.versions.iterdir()),[])
        with self.assertRaises(subprocess.CalledProcessError):
            self.exercise(fail=True)
        self.assertEqual(list(self.versions.iterdir()),[])
        self.assertEqual(self.link.resolve(),self.previous)
        self.assertEqual(self.previous.read_text(),"kept")
