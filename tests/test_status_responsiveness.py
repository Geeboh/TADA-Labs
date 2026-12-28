"""Read-side isolation, including stale results and post-control invalidation."""
import threading
import time
import unittest

from athena.web import StatusSnapshot


class StatusSnapshotTests(unittest.TestCase):
    def test_single_flight_and_control_invalidates_inflight(self):
        entered=threading.Event()
        release=threading.Event()
        calls=[]
        def read():
            calls.append(len(calls))
            entered.set()
            release.wait(5)
            return {"mode":"running" if len(calls)==1 else "paused"}
        cache=StatusSnapshot(read)
        self.addCleanup(cache.close)
        self.addCleanup(release.set)
        first=threading.Thread(target=cache.get)
        first.start()
        self.assertTrue(entered.wait(2))
        # No second database read even when multiple HTTP clients poll.
        before=time.monotonic()
        self.assertIsNone(cache.get())
        self.assertLess(time.monotonic()-before,3)
        self.assertEqual(len(calls),1)
        cache.invalidate()
        pending=cache.pending
        release.set()
        self.assertTrue(pending.wait(3))
        first.join(3)
        self.assertFalse(first.is_alive())
        self.assertIsNone(cache.sample)
        self.assertEqual(cache.get()["mode"],"paused")
        self.assertFalse(cache.get()["snapshot_stale"])

    def test_failed_refresh_never_relabels_an_old_snapshot(self):
        calls=[]
        def read():
            calls.append(1)
            if len(calls)>1:
                raise RuntimeError("fixture")
            return {"mode":"running"}
        cache=StatusSnapshot(read)
        self.addCleanup(cache.close)
        self.assertFalse(cache.get()["snapshot_stale"])
        with cache.lock:
            cache.sample=(time.monotonic()-3,cache.sample[1],time.monotonic()-3)
        self.assertTrue(cache.get()["snapshot_stale"])

    def test_completed_slow_sample_is_reusable_before_age_limit(self):
        cache=StatusSnapshot(lambda:{"mode":"running"})
        self.addCleanup(cache.close)
        with cache.lock:
            cache.sample=(time.monotonic()-4,{"mode":"paused"},time.monotonic())
        sample=cache.get()
        self.assertEqual(sample["mode"],"paused")
        self.assertFalse(sample["snapshot_stale"])
