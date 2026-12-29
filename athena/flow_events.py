"""Short-lived dashboard telemetry. The ledger owns occupancy and evidence.

A dashboard attached to a different process has no in-process event stream.
No journal, SQL operation or worker process is needed for this projection.
"""
from collections import deque
from . import operations
from contextlib import contextmanager
import secrets
from threading import Lock
import time

CAPACITY = 1024
HORIZON = 6.0
_lock = Lock()
_active = {}
_last = None


class _Stream:
    def __init__(self):
        # Public cursor identity, independent of dashboard and updater secrets.
        self.session = secrets.token_hex(8)
        self.seq = 0
        self.events = deque(maxlen=CAPACITY)
        self.services = {}
        self.rates = operations.Rates()
        self.intake = set()


@contextmanager
def recording(base):
    """One stream per owned director run, with one final drain retained."""
    global _last
    stream = _Stream()
    with _lock:
        _active[base] = stream
    try:
        yield
    finally:
        with _lock:
            if _active.get(base) is stream:
                del _active[base]
                _last = (base, stream)


def emit(base, event, job, *, step=None):
    """Publish only public identifiers and counts, never a job or a raw result."""
    with _lock:
        stream = _active.get(base)
        if stream is None:
            return
        lab = ("ATHENA-META" if job.get("review_task") else "ATHENA-RESEARCH" if job.get("topic")=="DISCOVERY" else
               job.get("lab") or job.get("owner") or "ATHENA-RESEARCH")
        if job.get("atlas") and job.get("topic") != "DISCOVERY":
            lab = "FRA-01"
        stream.seq += 1
        item = dict(seq=stream.seq, time=time.time(), event=event, lab=lab,
                    id=operations.public_id(job), slots=job.get("cost", 0))
        if step is not None:
            item["step"] = step
        for field in ("topic", "parent"):
            if job.get(field):
                item[field] = job[field]
        stream.events.append((time.monotonic(), item))


def services(base, **states):
    """Report observed background work separately from the slot pool."""
    with _lock:
        stream = _active.get(base)
        if stream is not None:
            stream.services = states


def snapshot(base):
    """Non-consuming ordered window. first > previous last + 1 signals loss."""
    with _lock:
        stream = _active.get(base)
        active = stream is not None
        if not active and _last and _last[0] == base:
            stream = _last[1]
        if stream is None:
            return dict(session=None, active=False, first=1, last=0, events=[], services={})
        last = stream.seq
        recent = list(stream.events)
        states = stream.services.copy() if active else {}
    cutoff = time.monotonic() - HORIZON
    events = [item.copy() for stamp, item in recent if stamp >= cutoff]
    return dict(session=stream.session, active=active, last=last,
                first=events[0]["seq"] if events else last+1, events=events, services=states)

def tally(base, kind, count=1):
    with _lock:
        stream=_active.get(base)
        if stream is not None:
            stream.rates.add(kind,count)


@contextmanager
def intake(base, job):
    """The active receipt stage is a subset of occupied worker slots."""
    key=operations.public_id(job)
    with _lock:
        stream=_active.get(base)
        if stream is not None:
            stream.intake.add(key)
            stream.rates.add("verification_offered" if job.get("review_task") else "offered")
    try:
        yield
    finally:
        with _lock:
            if stream is not None:
                stream.intake.discard(key)


def execution_sample(base, jobs, steps):
    with _lock:
        stream=_active.get(base)
        intake=set(stream.intake) if stream else set()
        rates=stream.rates.sample() if stream else None
        session=stream.session if stream else None
    return dict(version=1,session=session,workers=[
        operations.worker(j, steps.get((j["id"],j.get("stamp")),0),
                          operations.public_id(j) in intake) for j in jobs],
        rates=rates)
