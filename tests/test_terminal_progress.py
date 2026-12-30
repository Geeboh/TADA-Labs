"""Terminal rendering is advisory; test actual PTY and plain protocol."""
import io
import os
import pty
import re
import select
import struct
import subprocess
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
            self.assertIn(" 43%",out.getvalue()) # stage 2/4, half of second half
            self.assertIn("ETA 10s",out.getvalue())
            self.assertIn("~10s + unmeasured later work",out.getvalue())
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
