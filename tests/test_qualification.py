"""Rehearse the installer with synthetic suites and in-memory Git responses."""
from contextlib import redirect_stdout
from hashlib import sha1
from io import StringIO
import os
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

    def run_checks(self, modules, suite_timeout=600):
        tests = self.root/"tests"
        tests.mkdir()
        for name, source in modules.items():
            (tests/f"test_{name}.py").write_text(source)
        # The isolated interpreter discovers only the tiny synthetic suite above.
        program = """import runpy
import sys
q = runpy.run_path(sys.argv[1])
q['qualify'].__globals__['workers'] = lambda count: min(count, 2)
q['qualify'](suite_timeout=float(sys.argv[2]))
"""
        return subprocess.run([sys.executable,"-I","-B","-S","-c",program,qualification.__file__,str(suite_timeout)],
                              cwd=self.root, text=True, capture_output=True, timeout=20,
                              env=dict(os.environ,TMPDIR=str(self.root)))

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
        left,right = [(self.root/f).read_text().split(" ",1) for f in ("left","right")]
        self.assertNotEqual(left[0],right[0])
        self.assertNotEqual(left[1],right[1])
        for _,folder in (left,right):
            self.assertTrue(Path(folder).is_relative_to(self.root))
            self.assertFalse(Path(folder).exists())

    def test_failed_suite_raises_and_preserves_diagnostic(self):
        result = self.run_checks({"broken":"""import unittest
class Example(unittest.TestCase):
    def test_failure(self):
        self.fail('intentional regression')
"""})
        self.assertNotEqual(result.returncode,0)
        self.assertIn("intentional regression",result.stderr)
        self.assertIn("Installation stopped in test_broken",result.stderr)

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
                        "athena/qualification.py":b"# mock suite", "docs/athena-library/sample":b"x\n\x00\x81\n"}
        self.link = self.root/"current"
        self.previous = self.root/"prior"
        self.previous.write_text("kept")
        self.link.symlink_to(self.previous)

    def exercise(self, corrupt=lambda batch:batch, fail=False):
        listing, ids, batch = [],[],bytearray()
        for name,data in self.content.items():
            oid = sha1(b"blob "+str(len(data)).encode()+b"\0"+data).hexdigest()
            ids.append(oid)
            listing.append(f"100644 blob {oid}\t{name}")
            batch.extend(f"{oid} blob {len(data)}\n".encode()+data+b"\n")
        def git(root,*args):
            self.assertEqual(root,self.root)
            return {"rev-parse":REVISION,"ls-tree":"\n".join(listing)}[args[0]]
        def run(args,**kwargs):
            self.assertTrue(kwargs["check"])
            if args[0]=="git":
                self.assertEqual(args,["git","cat-file","--batch"])
                self.assertEqual(kwargs["input"],("\n".join(ids)+"\n").encode())
                return subprocess.CompletedProcess(args,0,stdout=corrupt(bytes(batch)))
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

    def test_previous_release_uses_unittest_discovery(self):
        del self.content["athena/qualification.py"]
        self.assertTrue(self.exercise().is_file())

    def test_reject_wrong_object_partial_output_and_failed_suite(self):
        for corrupt in (lambda b:b[:-1], lambda b:b+b"extra",lambda b:b"x"+b[1:],
                        lambda b:b.replace(b" blob ",b" tree ",1)):
            with self.subTest(corrupt=corrupt),self.assertRaises(ValueError):
                self.exercise(corrupt)
            self.assertEqual(list(self.versions.iterdir()),[])
        with self.assertRaises(subprocess.CalledProcessError):
            self.exercise(fail=True)
        self.assertEqual(list(self.versions.iterdir()),[])
        self.assertEqual(self.link.resolve(),self.previous)
        self.assertEqual(self.previous.read_text(),"kept")
