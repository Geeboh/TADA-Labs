"""Process-local observations; never evidence, admission or ownership."""
from threading import Lock
import time

from . import instrument


class Operations:
    """A single director publishes immutable small observations.

    The HTTP side takes the lock only to copy references; no I/O under it.
    All timestamps for freshness are monotonic and local to this process.
    """
    def __init__(self):
        self.lock = Lock()
        self.stage = "Idle"
        self.since = time.monotonic()
        self.started = self.since
        self.state = "idle"
        self.sample = None
        self.pressure = False
        self.bad = self.good = 0

    def mark(self, stage, state="starting"):
        now = time.monotonic()
        with self.lock:
            previous, elapsed = self.stage, now-self.since
            if self.state != "starting" and state == "starting":
                self.started = now
                self.sample = None
            self.stage, self.since, self.state = stage, now, state
            if state != "ready":
                self.sample = None
                self.pressure=False
                self.bad=self.good=0
        if previous != stage:
            instrument.emit_stage("Startup · "+previous, elapsed)

    def publish(self, sample):
        # Only the current director can call this. Keep no historical payload.
        execution = sample.get("execution") or {}
        if execution.get("version") != 1:
            return
        workers = execution.get("workers", [])
        observed = dict(slots=sum(w["cost"] for w in workers), workers=len(workers))
        with self.lock:
            if self.state == "ready":
                self.sample = (time.monotonic(), observed)

    def observe_settings(self, cfg):
        # A transient failed sample is not enough to pace background work.
        # The sample is advisory and lasts only until the process exits.
        slow=(cfg is None or cfg["snapshot_stale"] or cfg["snapshot_read_seconds"]>.25)
        with self.lock:
            if self.state!="ready":
                return
            if slow:
                self.bad+=1
                self.good=0
                if self.bad>=3: self.pressure=True
            else:
                self.good+=1
                self.bad=0
                if self.good>=3: self.pressure=False

    def snapshot(self):
        now = time.monotonic()
        with self.lock:
            sample = self.sample
            state, stage, since, started = self.state, self.stage, self.since, self.started
            pressure=self.pressure
        result = dict(state=state, stage=stage, stage_seconds=round(max(0,now-since),1),
                      startup_seconds=round(max(0,now-started),1), execution=None, settings_pressure=pressure)
        if sample and 0 <= now-sample[0] < 20:
            result["execution"] = dict(sample[1], age_seconds=round(now-sample[0],1))
        return result
