"""Non-blocking process counters. One consumer, no SQL or filesystem in producers."""
from collections import defaultdict, deque
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
import math
import time


_start = time.monotonic()
_pulse = None
_buffer = deque(maxlen=8192)
_lost = 0


def heartbeat():
    global _pulse
    _pulse = time.monotonic()


def emit(name, seconds, *, error=False, retries=0, busy=False, job=False, http=False, sql=False):
    global _lost
    if len(_buffer) == _buffer.maxlen:
        _lost += 1
    _buffer.append((name, seconds*1000, error, retries, busy, job, http, sql))


def measured(name, *, http=False):
    def decorate(fn):
        @wraps(fn)
        def measure(*args, **kwargs):
            start, failed = time.perf_counter(), True
            try:
                result = fn(*args, **kwargs)
                failed = False
                return result
            finally:
                emit(name, time.perf_counter()-start, error=failed, http=http)
        return measure
    return decorate


def _p95(data):
    return round(sorted(data)[math.ceil(.95*len(data))-1], 3) if data else None


def drain():
    global _lost
    now = time.monotonic()
    values = defaultdict(list)
    failed = defaultdict(int)
    sql, http = [], []
    errors = retries = busy = jobs = 0
    for _ in range(len(_buffer)):
        name, ms, fault, attempts, contested, job, request, tx = _buffer.popleft()
        values[name].append(ms)
        failed[name] += fault
        errors += fault
        retries += attempts
        busy += contested
        jobs += job
        if request:
            http.append(ms)
        if tx:
            sql.append(ms)
    dropped, _lost = _lost, 0
    departments = [dict(name=k, calls=len(v), errors=failed[k], ms=round(sum(v)/len(v), 3), p95=_p95(v))
                   for k,v in values.items()]
    return dict(transactions=len(sql), retries=retries, contention=busy, errors=errors, dropped=dropped,
                jobs=jobs, requests=len(http), httpMs=round(sum(http)/len(http),3) if http else None,
                p95=_p95(sql), lag=round(now-_pulse, 2) if _pulse else None,
                uptime=int(now-_start)), departments


# Context-local, so simultaneous projectors cannot overwrite each other's stage.
# The active callback receives only names supplied by installed code.

_stage_callback = ContextVar("athena_stage", default=None)


@contextmanager
def stages(callback):
    token = _stage_callback.set(callback)
    try:
        yield
    finally:
        _stage_callback.reset(token)


def stage(name):
    callback = _stage_callback.get()
    if callback is not None:
        callback(name)
