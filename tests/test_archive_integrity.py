"""Authenticated immutable admission and independent physical scrub boundaries."""
from dataclasses import replace
from hashlib import sha256
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from athena import archive_integrity as a


class ArchiveIntegrity(unittest.TestCase):
    def setUp(self):
        self.base=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.directory=self.base/"archive"
        self.directory.mkdir(mode=0o700)
        self.inventory={}
        self.add(b"a"*1024)
        self.add(b"b"*2048)
        self.archive=a.Archive(self.base,self.directory,"authority",b"k"*32,self.inventory)
        self.archive.create()

    def add(self, data):
        digest=sha256(data).hexdigest()
        path=self.directory/(digest+".parquet")
        path.write_bytes(data)
        path.chmod(0o600)
        self.inventory[digest]=(len(data),1,len(data))
        return digest,path

    def simulated_seal(self):
        # Fixtures exercise the policy, not a claim of actual kernel support.
        # Native ioctl/enforcement is separately mandatory in CI.
        self.enterContext(patch.object(a,"probe",return_value=True))
        self.enterContext(patch.object(a,"enable",return_value=True))
        self.enterContext(patch.object(a,"flags",return_value=a._IMMUTABLE))

    def test_sealed_update_and_startup_reuse_no_byte_reads(self):
        self.simulated_seal()
        first=self.archive.scan(seal=True)
        self.assertEqual((first.sealed,first.reused,first.bytes_read),(2,0,3072))
        for _ in range(2):
            with patch.object(a,"file_digest",side_effect=AssertionError("unexpected archive read")):
                result=self.archive.scan()
            self.assertEqual((result.reused,result.bytes_read),(2,0))
        result=self.archive.scan(full=True)
        self.assertEqual((result.reused,result.bytes_read),(0,3072))

    def test_unsealed_or_unapproved_never_trusts_stat_or_old_receipt(self):
        with patch.object(a,"flags",return_value=a._IMMUTABLE):
            self.assertEqual(self.archive.scan().bytes_read,3072)
            self.assertEqual(self.archive.scan().reused,0)
        self.simulated_seal()
        self.archive.scan(seal=True)
        with patch.object(a,"flags",return_value=0):
            self.assertEqual(self.archive.scan().bytes_read,3072)

    def test_new_segment_requires_actual_hash_only_for_new_bytes(self):
        self.simulated_seal()
        self.archive.scan(seal=True)
        self.add(b"c"*512)
        reopened=a.Archive(self.base,self.directory,"authority",b"k"*32,self.inventory)
        result=reopened.scan()
        self.assertEqual((result.reused,result.bytes_read),(2,512))

    def test_modified_same_size_with_restored_mtime_never_reuses(self):
        self.simulated_seal()
        self.archive.scan(seal=True)
        file=next(iter(self.inventory))
        path=self.directory/(file+".parquet")
        st=path.stat()
        path.write_bytes(b"x"*st.st_size)
        os.utime(path,ns=(st.st_atime_ns,st.st_mtime_ns))
        with self.assertRaisesRegex(ValueError,"segment hash differs"):
            self.archive.scan()
        # Failed verification durably invalidated previous receipts.
        self.assertNotEqual(self.archive.generation(),"")
        with self.assertRaisesRegex(ValueError,"segment hash differs"):
            self.archive.scan()

    def test_bad_receipt_and_expired_receipt_force_actual_hashes(self):
        self.simulated_seal()
        self.archive.scan(seal=True)
        self.archive.write("receipt",{"generation":"","entries":{file:[list(info),["incorrect"],0] for file,info in self.inventory.items()}})
        self.assertEqual(self.archive.scan().bytes_read,3072)
        self.archive.write("receipt",{"generation":"","entries":{file:[list(info),["incorrect"],int(time.time())] for file,info in self.inventory.items()}})
        self.assertEqual(self.archive.scan().bytes_read,3072)
        (self.archive.state/"receipt").write_bytes(b"tampered")
        self.assertEqual(self.archive.scan().bytes_read,3072)
        with patch.object(a.time,"time",return_value=time.time()+a.MAX_AGE+5):
            self.assertEqual(self.archive.scan().bytes_read,3072)

    def test_concurrent_failure_generation_invalidates_even_unchanged_receipts(self):
        self.simulated_seal()
        admitted=self.archive.scan(seal=True)
        concurrent=a.Archive(self.base,self.directory,"authority",b"k"*32,self.inventory)
        concurrent.fail()
        with self.assertRaisesRegex(ValueError,"failure reported"):
            self.archive.poll(admitted,lambda:False)
        self.assertEqual(self.archive.scan().bytes_read,3072)

    def test_failure_during_scrub_blocks_success_and_recovery_rehashes(self):
        self.simulated_seal()
        self.archive.scan(seal=True)
        digest=a.file_digest
        def fail_during(stream,name):
            self.archive.fail()
            return digest(stream,name)
        with patch.object(a,"file_digest",side_effect=fail_during):
            with self.assertRaisesRegex(ValueError,"failure reported during verification"):
                self.archive.scan(full=True)
        self.assertEqual(self.archive.scan().bytes_read,3072)

    def test_busy_store_falls_back_and_cancel_cannot_publish_completion(self):
        self.simulated_seal()
        self.archive.scan(seal=True)
        with self.archive.lock():
            self.assertEqual(self.archive.scan().bytes_read,3072)
        calls=iter((False,True))
        with self.assertRaises(InterruptedError):
            self.archive.scan(full=True,cancel=lambda:next(calls))
        self.assertEqual(self.archive.scan().bytes_read,3072)

    def test_busy_fallback_still_fences_concurrent_failure(self):
        self.simulated_seal()
        self.archive.scan(seal=True)
        with self.archive.lock():
            admitted=self.archive.scan()
        self.assertEqual(admitted.generation,"")
        self.archive.fail()
        with self.assertRaisesRegex(ValueError,"failure reported"):
            self.archive.poll(admitted,lambda:False)

    def test_failure_during_successful_receipt_publication_blocks_admission(self):
        self.simulated_seal()
        write=self.archive.write
        def interleave(name,value):
            write(name,value)
            if name=="receipt" and value["entries"]:
                self.archive.fail()
        with patch.object(self.archive,"write",side_effect=interleave):
            with self.assertRaisesRegex(ValueError,"failure reported"):
                self.archive.scan(seal=True)
        self.assertEqual(self.archive.scan().bytes_read,3072)

    def test_monitor_real_process_reports_failure_and_closes(self):
        # Real child, real HMAC marker, no PostgreSQL needed for a health check.
        import subprocess
        from athena import cold_storage
        (self.directory/"key").write_bytes(self.archive.key)
        (self.directory/"key").chmod(0o600)
        admitted=self.archive.scan()
        with a.Monitor(self.archive) as monitor:
            monitor.tick(admitted)
            monitor.child.wait(timeout=5)
            self.assertEqual(monitor.tick(admitted),admitted)
            self.archive.fail()
            monitor.due=0
            monitor.tick(admitted)
            monitor.child.wait(timeout=5)
            with self.assertRaisesRegex(RuntimeError,"Independent archive integrity check failed"):
                monitor.tick(admitted)
        self.assertIsNone(monitor.child)

    def test_generation_health_is_not_blocked_by_full_scrub(self):
        import subprocess,sys
        (self.directory/"key").write_bytes(self.archive.key)
        (self.directory/"key").chmod(0o600)
        admitted=self.archive.scan()
        with a.Monitor(self.archive) as monitor:
            monitor.scrub_child=subprocess.Popen([sys.executable,"-c","import time; time.sleep(60)"],
                stdout=subprocess.PIPE,start_new_session=True)
            self.archive.fail()
            monitor.tick(admitted)
            monitor.child.wait(timeout=5)
            with self.assertRaisesRegex(RuntimeError,"Independent archive integrity check failed"):
                monitor.tick(admitted)
        self.assertIsNone(monitor.scrub_child)

    def test_failed_atomic_failure_record_poisons_running_admission(self):
        self.simulated_seal()
        admitted=self.archive.scan(seal=True)
        with patch.object(self.archive,"write",side_effect=a.StoreUnavailable("fixture no space")):
            with self.assertRaises(a.StoreUnavailable):
                self.archive.fail()
        with self.assertRaisesRegex(ValueError,"failure marker is invalid"):
            self.archive.poll(admitted,lambda:False)

    def test_monitor_close_is_bounded_when_child_does_not_exit(self):
        import subprocess
        from unittest.mock import Mock
        monitor=a.Monitor(self.archive)
        child=Mock()
        child.poll.return_value=None
        child.wait.side_effect=subprocess.TimeoutExpired("fixture",.5)
        monitor.child=child
        monitor.close()
        child.terminate.assert_called_once()
        child.kill.assert_called_once()
        self.assertIsNone(monitor.child)

    def test_due_scrub_bypasses_proofs_without_resetting_on_restarts(self):
        self.simulated_seal()
        admitted=self.archive.scan(seal=True)
        again=self.archive.scan()
        self.assertAlmostEqual(again.next_scrub,admitted.next_scrub,delta=2)
        overdue=replace(again,next_scrub=time.monotonic()-1)
        self.assertEqual(self.archive.poll(overdue,lambda:False).bytes_read,3072)

    def test_reseal_failure_revokes_previous_policy(self):
        self.simulated_seal()
        self.archive.scan(seal=True)
        self.assertTrue(self.archive.enabled())
        with patch.object(a,"probe",return_value=False):
            with self.assertRaisesRegex(RuntimeError,"cannot enforce"):
                self.archive.scan(seal=True)
        self.assertFalse(self.archive.enabled())
        self.assertEqual(self.archive.scan().bytes_read,3072)

    def test_kernel_or_archive_placement_change_requires_requalification(self):
        self.simulated_seal()
        self.archive.scan(seal=True)
        token=self.archive.policy_token()
        with patch.object(self.archive,"policy_token",return_value=[*token,"changed"]):
            self.assertFalse(self.archive.enabled())
            self.assertEqual(self.archive.scan().bytes_read,3072)

    def test_no_capability_leaves_strict_fallback(self):
        with patch.object(a,"probe",return_value=False):
            with self.assertRaisesRegex(RuntimeError,"cannot enforce"):
                self.archive.scan(seal=True)
        self.assertFalse(self.archive.enabled())
        self.assertEqual(self.archive.scan().bytes_read,3072)

    def test_native_enforcement_when_required(self):
        if os.environ.get("ATHENA_REQUIRE_IMMUTABLE")!="1":
            # Still exercise actual filesystem fallback without privileged mutation.
            self.assertEqual(self.archive.scan().bytes_read,3072)
            return
        self.assertTrue(a.probe(self.directory))
        files=list(self.directory.glob("*.parquet"))
        try:
            first=self.archive.scan(seal=True)
            self.assertEqual(first.sealed,2)
            self.assertEqual(self.archive.scan().bytes_read,0)
            for path in files:
                with self.assertRaises(PermissionError):
                    os.open(path,os.O_WRONLY|os.O_TRUNC)
            self.assertEqual(self.archive.scan(full=True).bytes_read,3072)
        finally:
            # Test-owned fixture only. Never clear real archive flags.
            for path in files:
                with path.open("rb") as f:
                    value=a.flags(f.fileno())
                    if value is not None and value&a._IMMUTABLE:
                        a.set_flags(f.fileno(),value&~a._IMMUTABLE)


if __name__=="__main__":
    unittest.main()
