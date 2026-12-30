"""Terminal rendering is advisory; test actual PTY and plain protocol."""
import io
import os
import pty
import re
import select
import struct
import subprocess
import tempfile
import runpy
import sys
import termios
import fcntl
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from athena import terminal_progress as t

ROOT=Path(__file__).resolve().parents[1]


class TerminalProgressTests(unittest.TestCase):
    def setUp(self):
        # Also isolate direct unittest discovery, outside the forked runner.
        # Each historical/stage test below installs its own explicit fixture.
        self.enterContext(patch.dict(os.environ, {
            key: value for key,value in os.environ.items()
            if not key.startswith("ATHENA_UI_")
        },clear=True))

    def test_plain_mode_preserves_original_protocol(self):
        out=io.StringIO()
        v=t.View(out)
        line="ATHENA · Doctor · Parquet qualification receipts 1,024/2,048 · 1,000 unchanged proofs · 100/s avg · 200/s recent · 4.0 MiB streamed"
        v.feed(line)
        self.assertEqual(out.getvalue(),line+"\n")

    def test_action_total_and_eta_are_separate(self):
        out=io.StringIO()
        with patch.dict(os.environ,{"ATHENA_UI_STAGE":"2/4"}):
            v=t.View(out,enabled=True,width=100)
            v.feed("ATHENA · Doctor · Parquet qualification receipts 100/200 · 80 unchanged proofs · 5/s avg · 10/s recent · 4.0 MiB streamed")
            self.assertIn(" 50%",out.getvalue())
            self.assertIn(" 25%",out.getvalue()) # only stage 1/4 is confirmed
            self.assertIn("ETA 10s",out.getvalue())
            self.assertIn("unknown (~10s current action + later work)",out.getvalue())
            self.assertIn("unchanged proofs",out.getvalue())
            v.feed("ATHENA · Doctor · Parquet qualification receipts 200/200 · 80 unchanged proofs · 5/s avg · 10/s recent")
            self.assertEqual(v.receipt_total,200)
            self.assertEqual(v.rows,0)
            self.assertIn("\x1b[1A",out.getvalue())

    def test_stale_snapshot_estimate_never_authorizes_completion(self):
        out=io.StringIO()
        with patch.dict(os.environ,{"ATHENA_UI_STAGE":"4/4","ATHENA_UI_RECEIPTS":"100"}):
            clock=[0]
            v=t.View(out,enabled=True,width=100,clock=lambda:clock[0])
            clock[0]=2
            v.feed("ATHENA · Doctor · Drain · Receipt acknowledgements 25 checked · 2.0s")
            self.assertIn("25/~100",out.getvalue())
            clock[0]=4
            v.feed("ATHENA · Doctor · Drain · Receipt acknowledgements 101 checked · 4.0s")
            self.assertIn("ETA unknown",out.getvalue())
            self.assertNotIn("100%",out.getvalue())
            v.feed("ATHENA · Doctor · Drain · Verified drained authority · 4.1s")
            self.assertEqual(v.rows,0)
            v.update("Completed",1,1,finished=True)
            self.assertIn("100%",out.getvalue())
            self.assertIn("Total ETA: 0s",out.getvalue())

    def test_narrow_screen_preserves_counts_and_eta(self):
        out=io.StringIO()
        v=t.View(out,enabled=True,width=32)
        v.update("Long action name",123456,200000,recent=1000,detail="science")
        self.assertIn("123,456/200,000",out.getvalue())
        self.assertIn("ETA 01m 17s",out.getvalue())
        self.assertTrue(all(len(line)<=31 for line in out.getvalue().splitlines()))
        v.finish()

    def test_unknown_and_zero_totals(self):
        out=io.StringIO()
        v=t.View(out,enabled=True,width=100)
        v.update("Waiting",0,None)
        self.assertIn("--%",out.getvalue())
        self.assertIn("ETA unknown",out.getvalue())
        v.update("Empty",0,0)
        self.assertIn("100%",out.getvalue())
        self.assertEqual(v.rows,0)

    def test_display_error_is_not_an_operation_error(self):
        class Broken(io.StringIO):
            def write(self,text):
                raise OSError("terminal disappeared")
        v=t.View(Broken(),enabled=True,width=100)
        v.feed("ATHENA · Doctor · Trial evidence 10/20 · 5/s avg · 5/s recent")
        self.assertFalse(v.enabled)
        v.finish()
        v.feed("ATHENA · Doctor · final status")

    def test_oversized_progress_is_printed_without_parsing(self):
        out=io.StringIO()
        v=t.View(out,enabled=True,width=100)
        line="ATHENA · Doctor · Trial evidence "+"9"*5000+"/10 · 5/s recent"
        v.feed(line)
        self.assertEqual(out.getvalue(),line+"\n")
        self.assertTrue(v.enabled)

    def test_plain_override_even_with_tty(self):
        class Tty(io.StringIO):
            def isatty(self):
                return True
        with patch.dict(os.environ,{"TERM":"xterm","ATHENA_PROGRESS":"plain"}):
            self.assertFalse(t.View(Tty()).enabled)

    def test_resize_retires_previous_frame_without_cursor_up(self):
        out=io.StringIO()
        v=t.View(out,enabled=True,width=100)
        v.update("Action",1,10)
        before=len(out.getvalue())
        v.width=50
        v.update("Action",2,10)
        self.assertNotIn("\x1b[1A",out.getvalue()[before:])

    def test_total_is_confirmed_stages_not_action_counts(self):
        out=io.StringIO()
        totals=[]
        for index,label,count,total in (
                (1,"Preflight",0,None),
                (2,"Release qualification",790,790),
                (2,"Final candidate comparison",0,None),
                (3,"Parquet qualification trials",113520,113520),
                (3,"Parquet qualification receipts",0,1182053),
                (3,"Parquet qualification receipts",1182053,1182053),
                (4,"Dashboard drain",1,1),
                (5,"Receipt acknowledgements",100,100),
                (5,"Dashboard readiness",0,None)):
            with patch.dict(os.environ,{"ATHENA_UI_STAGE":f"{index}/5"}):
                v=t.View(out,enabled=True,width=120)
                before=len(out.getvalue())
                v.update(label,count,total,finished=label in ("Release qualification","Dashboard drain"))
                v.finish()
                data=out.getvalue()[before:]
                totals.append(int(re.search(r"Total  \[[^]]+\]\s+(\d+)%",data)[1]))
                self.assertNotIn("Total ETA: 0s",data)
        self.assertEqual(totals,[0,20,20,40,40,40,60,80,80])
        with patch.dict(os.environ,{"ATHENA_UI_STAGE":"5/5"}):
            t.View(out,enabled=True,width=120).update("Completed",1,1,finished=True)
        self.assertIn("5/5 stages confirmed",out.getvalue())

    def test_subsecond_action_eta_never_rounds_to_zero(self):
        out=io.StringIO()
        v=t.View(out,enabled=True,width=120)
        v.update("Qualification",789,790,recent=155)
        self.assertIn("ETA 1s",out.getvalue())
        self.assertIn("Total ETA: unknown",out.getvalue())

    def test_repeated_count_has_unknown_eta(self):
        out=io.StringIO()
        clock=[0]
        v=t.View(out,enabled=True,width=120,clock=lambda:clock[0])
        v.update("Qualification",10,100,recent=5)
        clock[0]=10
        before=len(out.getvalue())
        v.update("Qualification",10,100)
        self.assertIn("ETA unknown",out.getvalue()[before:])

    def test_missing_lifecycle_plan_never_claims_total_completion(self):
        out=io.StringIO()
        with patch.dict(os.environ,{"ATHENA_UI_STAGE":""}):
            t.View(out,enabled=True,width=120).update("Qualification",790,790,finished=True)
        self.assertIn("lifecycle plan unavailable",out.getvalue())
        self.assertIn("Total ETA: unknown",out.getvalue())

    def test_historical_eta_is_approximate_and_expires(self):
        env={"ATHENA_UI_STAGE":"2/4","ATHENA_UI_TIMINGS":"[3,20,30,10]",
             "ATHENA_UI_STAGE_STARTED":"100"}
        with patch.dict(os.environ,env):
            self.assertEqual(t.lifecycle_eta((2,4),None,105),55)
            self.assertEqual(t.lifecycle_eta((2,4),22,105),62)
            self.assertIsNone(t.lifecycle_eta((2,4),None,121))
        with patch.dict(os.environ,{"ATHENA_UI_TIMINGS":"[1,NaN,2,3]"}):
            self.assertIsNone(t.lifecycle_eta((2,4),None,105))

    def test_history_only_accepts_matching_shape_and_regular_bounded_record(self):
        app=runpy.run_path(str(ROOT/"athena-install"))
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp)
            app["store_timing"](base,"update:1:0:0",[1,2,3,4,5])
            self.assertEqual(app["timing_history"](base,"update:1:0:0",5),[1,2,3,4,5])
            self.assertIsNone(app["timing_history"](base,"install:1:0:0",5))
            self.assertIsNone(app["timing_history"](base,"update:1:0:0",4))
            history=base/app["UI_TIMING_RECORD"]
            history.write_text("x"*5000)
            self.assertIsNone(app["timing_history"](base,"update:1:0:0",5))
            history.write_text("["*1800+"]"*1800)
            self.assertIsNone(app["timing_history"](base,"update:1:0:0",5))
            history.unlink()
            history.symlink_to("/dev/zero")
            self.assertIsNone(app["timing_history"](base,"update:1:0:0",5))

    def test_saturated_stderr_pipe_drops_advisory_notices(self):
        script="""import fcntl,os,runpy
app=runpy.run_path('athena-install')
r,w=os.pipe()
os.dup2(w,2)
os.close(w)
fd=os.open('/proc/self/fd/2',os.O_WRONLY|os.O_NONBLOCK)
try:
    while True:
        os.write(fd,b'x'*4096)
except BlockingIOError:
    pass
finally:
    os.close(fd)
before=fcntl.fcntl(2,fcntl.F_GETFL)
app['ui_notice']('blocked terminal pulse',heartbeat=True)
app['ui_notice']('blocked stage notice')
assert fcntl.fcntl(2,fcntl.F_GETFL)==before
print('returned',flush=True)
os.close(r)
"""
        result=subprocess.run([sys.executable,"-B","-c",script],cwd=ROOT,
                              stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=5,check=True)
        self.assertEqual(result.stdout,b"returned\n")

    def test_real_lock_contention_reports_before_ownership(self):
        # Deterministic interleaving: another process owns installation.lock
        # before the candidate begins. No fake authority or elapsed timeout.
        script="""import runpy,sys
from pathlib import Path
app=runpy.run_path('athena-install')
scope=app['main'].__globals__
root=Path(sys.argv[1])
scope.update(HERE=root,LINK=root/'athena',UI_HEARTBEAT_SECONDS=.05,
             git=lambda cwd,*args: 'worktree '+str(root) if args[0]=='worktree' else 'https://github.com/Geeboh/TADA-Labs',
             check=lambda root: (_ for _ in ()).throw(RuntimeError('guard-fixture-stopped')))
app['main'](['update','--start'])
"""
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp)/".runtime/athena"
            base.mkdir(parents=True)
            with (base/"installation.lock").open("a") as lock:
                fcntl.flock(lock,fcntl.LOCK_EX)
                master,slave=pty.openpty()
                fcntl.ioctl(slave,termios.TIOCSWINSZ,struct.pack("HHHH",24,120,0,0))
                proc=subprocess.Popen([sys.executable,"-B","-c",script,tmp],cwd=ROOT,
                                      stdout=slave,stderr=slave,
                                      env=dict(os.environ,TERM="xterm",ATHENA_PROGRESS="auto"))
                os.close(slave)
                data=b""
                try:
                    limit=time.monotonic()+5
                    while time.monotonic()<limit and b"elapsed" not in data.split(b"Waiting for installation ownership")[-1]:
                        if select.select([master],[],[],.1)[0]:
                            try:
                                data+=os.read(master,8192)
                            except OSError:
                                break
                    self.assertIn(b"Update requested",data)
                    self.assertIn(b"Waiting for installation ownership",data)
                    self.assertIn(b"elapsed",data.split(b"Waiting for installation ownership")[-1])
                    self.assertIsNone(proc.poll())
                    self.assertFalse((Path(tmp)/"athena").exists())
                    self.assertNotIn(b"guard-fixture-stopped",data)
                    fcntl.flock(lock,fcntl.LOCK_UN)
                    limit=time.monotonic()+5
                    while time.monotonic()<limit:
                        if select.select([master],[],[],.1)[0]:
                            try:
                                data+=os.read(master,8192)
                            except OSError:
                                break
                        if proc.poll() is not None and not select.select([master],[],[],0)[0]:
                            break
                    self.assertNotEqual(proc.wait(timeout=2),0)
                    self.assertIn(b"guard-fixture-stopped",data)
                    self.assertNotIn("ATHENA · Completed".encode(),data)
                finally:
                    if proc.poll() is None:
                        proc.kill()
                        proc.wait()
                    os.close(master)

    def test_ui_heartbeat_does_not_extend_doctor_watchdog(self):
        app=runpy.run_path(str(ROOT/"athena-install"))
        scope=app["run_doctor"].__globals__
        output=io.StringIO()
        with patch.dict(os.environ,{"ATHENA_UI_LIFECYCLE":"1","ATHENA_PROGRESS":"plain"}), \
                patch.dict(scope,{"UI_HEARTBEAT_SECONDS":.01}), patch("sys.stderr",output):
            with self.assertRaisesRegex(RuntimeError,"made no progress"):
                app["run_doctor"]([sys.executable,"-c","import time; time.sleep(5)"],ROOT,stall_timeout=.3)
        self.assertIn("Waiting for evidence progress",output.getvalue())

    def test_real_pty_doctor_output_and_failure_remain_visible(self):
        # Real installer parent, child stderr pipe and shared terminal stdout.
        # Non-zero child exit remains failure, and raw result stays visible.
        script="""import runpy,sys
app=runpy.run_path('athena-install')
child="import sys,time; print('ATHENA · Doctor · Trial evidence 10/20 · 0 unchanged proofs · 5/s avg · 5/s recent',file=sys.stderr,flush=True);time.sleep(.12);print('RESULT-JSON',flush=True);print('TEST-ERROR',file=sys.stderr,flush=True);sys.exit(7)"
app['run_doctor']([sys.executable,'-u','-c',child],'.',stall_timeout=5)
"""
        master,slave=pty.openpty()
        fcntl.ioctl(slave,termios.TIOCSWINSZ,struct.pack("HHHH",24,100,0,0))
        try:
            env=dict(os.environ,TERM="xterm-256color",ATHENA_PROGRESS="auto")
            with subprocess.Popen([sys.executable,"-B","-c",script],cwd=ROOT,
                                  stdout=slave,stderr=slave,env=env) as proc:
                os.close(slave); slave=None
                chunks=[]
                deadline=time.monotonic()+10
                while time.monotonic()<deadline:
                    if select.select([master],[],[],.1)[0]:
                        try:
                            chunk=os.read(master,8192)
                        except OSError:
                            break
                        if not chunk:
                            break
                        chunks.append(chunk)
                    if proc.poll() is not None and not select.select([master],[],[],0)[0]:
                        break
                if proc.poll() is None:
                    proc.kill()
                self.assertNotEqual(proc.wait(timeout=2),0)
            data=b"".join(chunks).decode("utf8","replace")
            self.assertIn("Action",data)
            self.assertIn("Total",data)
            self.assertIn("ETA 2s",data)
            self.assertIn("RESULT-JSON",data)
            self.assertIn("TEST-ERROR",data)
            self.assertIn("CalledProcessError",data)
        finally:
            os.close(master)
            if slave is not None:
                os.close(slave)
