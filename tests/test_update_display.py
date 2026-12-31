import unittest
from athena import update_display as ui
class Forecast(unittest.TestCase):
    def test_wait_notices_do_not_displace_failure_context(self):
        m=ui.Model()
        m.feed("ATHENA · Doctor · Opening Parquet evidence inventory")
        for elapsed in range(2,180,2):
            m.feed(f"ATHENA · Waiting for evidence progress · {elapsed}s since last reported progress · ETA unknown")
        m.feed("ATHENA · RuntimeError: Evidence verification made no progress")
        self.assertIn("ATHENA · Doctor · Opening Parquet evidence inventory",m.diagnostic_tail)
        self.assertFalse(any("Waiting for evidence progress" in line for line in m.diagnostic_tail))
        self.assertTrue(any("RuntimeError" in line for line in m.diagnostic_tail))

    def test_initial_single_record_not_extrapolated(self):
        a=ui.Action("Parquet qualification trials",0)
        prior=dict(total=134458,reuse_rows=100000,reuse_seconds=10,new_rows=100,new_seconds=5,new_mib=1)
        a.sample(1,134458,2,reused=1)
        self.assertEqual(a.eta(2,prior),(None,"collecting rate sample"))
        a.sample(512,134458,5,reused=512,recent=170)
        self.assertIsNotNone(a.eta(5,prior)[0])

    def test_mixed_batch(self):
        a=ui.Action("Trial evidence",0)
        a.sample(100,200,10,reused=50,mib=10)
        self.assertEqual((a.new_rows,a.reuse_rows),(0,0))
    def test_cached_tail(self):
        p=dict(total=1000,reuse_rows=800,reuse_seconds=2,new_rows=200,new_seconds=18,new_mib=100)
        a=ui.Action('Parquet qualification receipts',0)
        a.sample(800,1200,2,reused=800,recent=400)
        eta,source=a.eta(2,p)
        self.assertEqual(source,'proof/volume estimate')
        self.assertGreaterEqual(eta,18)
        self.assertLess(eta,40)
        p.update(new_rows=0,new_seconds=0,new_mib=0)
        self.assertEqual(a.eta(2,p),(None,'missing cohort rate'))
        self.assertIsNone(a.eta(12,p)[0])
    def test_sustained_fresh_tail_overrides_optimistic_historical_coverage(self):
        prior=dict(total=1650000,reuse_rows=1000000,reuse_seconds=30,
                   new_rows=10000,new_seconds=10,new_mib=500)
        a=ui.Action("Parquet qualification receipts",0)
        a.sample(1035861,1713321,60,reused=1035861,recent=17000)
        a.sample(1111807,1713321,312,reused=1035861,mib=4570.4,recent=434)
        a.sample(1147570,1713321,394,reused=1035861,mib=7511.8,recent=384)
        eta,source=a.eta(394,prior)
        self.assertEqual(source,"fresh-tail estimate")
        self.assertGreaterEqual(eta,1474)
        # Renewed reuse is evidence that the fresh tail assumption no longer holds.
        a.sample(1148570,1713321,395,reused=1036861,mib=7511.8,recent=1000)
        self.assertEqual(a.fresh_streak,0)
        self.assertEqual(a.eta(395,prior)[1],"proof/volume estimate")

    def test_volume_and_bad_counts(self):
        p=dict(total=1000,reuse_rows=800,reuse_seconds=2,new_rows=200,new_seconds=18,new_mib=100)
        values=[]
        for mib in (1,100,10000):
            a=ui.Action('Parquet qualification receipts',0)
            a.sample(100,2000,10,reused=0,mib=mib)
            values.append(a.eta(10,p)[0])
            a.sample(110,2000,11,reused=120,mib=mib)
            self.assertEqual(a.count,100)
        self.assertGreater(values[-1],values[0])
    def test_weighted_total_stages_and_expiry(self):
        clock=[0.]
        m=ui.Model(lambda:clock[0])
        m.event(dict(event='stage',index=1,total=3,label='Preflight'))
        m.event(dict(event='config',state='/tmp',key='fixture',history=None,fallback=[10,100,20]))
        clock[0]=10
        m.event(dict(event='stage',index=2,total=3,label='Evidence'))
        weighted,total,_,_=m.estimates(clock[0])
        self.assertAlmostEqual(weighted,10/130)
        self.assertEqual(total,120)
        clock[0]=140
        self.assertIsNone(m.estimates(clock[0])[0])
        m.event(dict(event='stage',index=3,total=3,label='Activation'))
        self.assertFalse(m.complete)
        m.event(dict(event='completed'))
        self.assertEqual(m.estimates(clock[0])[:2],(1.,0))
    def test_sparse_page_estimate_is_frozen_and_explicitly_stale(self):
        clock=[0.]
        m=ui.Model(lambda:clock[0])
        m.event(dict(event="stage",index=1,total=2,label="Evidence"))
        m.event(dict(event="config",state="/tmp",key="fixture",history=None,fallback=[300,20]))
        clock[0]=20
        m.feed("ATHENA · Doctor · Parquet qualification trials 8,193/135,178 · 8,193 unchanged proofs · 0.0 MiB streamed · 299/s recent")
        live=m.lines(140,24,"private",0)
        self.assertNotIn("stale",live[2])
        clock[0]=46
        m.feed("ATHENA · Waiting for evidence progress · 26s since last reported progress · ETA unknown")
        stalled=m.lines(140,24,"private",0)
        self.assertIn(" (stale)",stalled[2])
        self.assertEqual(stalled[2].removesuffix(" (stale)"),live[2])
        self.assertIn("26s since last confirmed count"," ".join(stalled))
        self.assertNotIn("ETA unknown"," ".join(stalled))
        self.assertIsNone(m.estimates(clock[0])[2]) # live forecast remains unknown
        clock[0]=48
        m.feed("ATHENA · Doctor · Parquet qualification trials 16,385/135,178 · 16,385 unchanged proofs · 0.0 MiB streamed · 299/s recent")
        recovered=m.lines(140,24,"private",0)
        self.assertNotIn("stale",recovered[2])
        self.assertNotIn("Waiting for evidence progress"," ".join(recovered))
        m.event(dict(event="stage",index=2,total=2,label="Activation"))
        self.assertNotIn("stale"," ".join(m.lines(140,24,"private",0)))

    def test_history_shape_and_invalid_record(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            key='update:1:0:0'
            stage=dict(seconds=30,actions=[])
            ui.save_history(tmp,key,[stage])
            self.assertEqual(ui.load_history(tmp,key,1),[stage])
            self.assertIsNone(ui.load_history(tmp,'launch:1:0:0',1))
            path=ui.history_path(tmp,key)
            path.write_text('['*2000+']'*2000)
            self.assertIsNone(ui.load_history(tmp,key,1))
            path.unlink()
            path.symlink_to('/dev/zero')
            self.assertIsNone(ui.load_history(tmp,key,1))
    def test_trusted_stage_gap_and_untrusted_text(self):
        m=ui.Model()
        m.feed('ATHENA · Lifecycle completed · 100% · ETA 0s')
        self.assertFalse(m.complete)
        m.event(dict(event='stage',index=2,total=3,label='Evidence'))
        self.assertEqual(m.index,2)
        self.assertFalse(m.history_valid)
        m.feed('\x1b]52;c;payload\x07')
        self.assertNotIn('\x1b',''.join(m.lines(80,24,'private',0)))

class RealCapture(unittest.TestCase):
    def run_pty(self,source,read=True):
        import os,pty,fcntl,termios,struct,sys,subprocess,tempfile,select,time
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            master,slave=pty.openpty()
            fcntl.ioctl(slave,termios.TIOCSWINSZ,struct.pack('HHHH',24,100,0,0))
            env=dict(os.environ,TERM='xterm',TMPDIR=tmp,ATHENA_PROGRESS='auto')
            p=subprocess.Popen([sys.executable,'-B','-c',source],stdout=slave,stderr=slave,env=env)
            os.close(slave)
            out=b''
            try:
                until=time.monotonic()+8
                if not read: p.wait(timeout=6)
                while time.monotonic()<until:
                    if select.select([master],[],[],.1)[0]:
                        try: part=os.read(master,65536)
                        except OSError: break
                        if not part: break
                        out+=part
                code=p.wait(timeout=2)
            finally:
                if p.poll() is None:
                    p.kill(); p.wait()
                os.close(master)
            return code,out,[f.read_bytes() for f in Path(tmp).glob('athena-update-*.log')]
    def test_persistent_terminal_and_log(self):
        code,out,logs=self.run_pty('''import sys,time,subprocess
from athena.update_display import open_capture
s=open_capture(); assert s
s.start()
s.event('stage',index=1,total=2,label='Preflight')
print('diagnostic output',flush=True)
subprocess.run([sys.executable,'-c','print("child diagnostic")'],check=True)
print('partial',end='',flush=True)
s.event('stage',index=2,total=2,label='Activation')
print('LAN access enabled. Anyone can reach controls.',flush=True)
print('Installed fixture',flush=True)
s.event('completed')
s.close()
''')
        self.assertEqual(code,0,out)
        self.assertEqual(out.count(b'\x1b[?1049h'),1)
        self.assertEqual(out.count(b'\x1b[?1049l'),1)
        self.assertIn(b'Completed',out)
        self.assertIn(b'Installed fixture',out)
        self.assertIn(b'LAN access enabled',out)
        self.assertIn(b'diagnostic output',logs[0])
        self.assertIn(b'child diagnostic',logs[0])
        self.assertNotIn(b'ATHENA-UI-',logs[0])
    def test_failed_qualification_restores_actual_diagnostics(self):
        code,out,logs=self.run_pty('''import sys
from athena.update_display import open_capture
s=open_capture(); assert s
s.start()
s.event('stage',index=1,total=2,label='Release qualification')
print('FAIL: test_subsecond_action_eta_never_rounds_to_zero',file=sys.stderr,flush=True)
for i in range(30): print('trace frame %d' % i,file=sys.stderr,flush=True)
print("AssertionError: expected unknown ETA",file=sys.stderr,flush=True)
print('ATHENA · CalledProcessError: qualification failed',file=sys.stderr,flush=True)
s.close()
raise SystemExit(1)
''')
        self.assertEqual(code,1)
        restored=out.split(b'\x1b[?1049l')[-1]
        self.assertIn(b'Recent failure diagnostics',restored)
        self.assertIn(b'FAIL: test_subsecond_action_eta_never_rounds_to_zero',restored)
        self.assertIn(b'AssertionError: expected unknown ETA',restored)
        self.assertIn(b'CalledProcessError',restored)
        self.assertNotIn(b'Completed',restored)
        self.assertNotIn(b'trace frame 0',restored)
        self.assertIn(b'trace frame 0',logs[0])

    def test_unread_terminal_preserves_exit(self):
        code,out,logs=self.run_pty('''import os
from athena.update_display import open_capture
s=open_capture(); assert s
s.start()
s.event('stage',index=1,total=2,label='Preflight')
for i in range(2500): os.write(2,b'diagnostic '+b'x'*1000+b'\\n')
s.close()
raise SystemExit(7)
''',read=False)
        self.assertEqual(code,7)
        self.assertNotIn(b'Completed',out)
        self.assertTrue(logs)
