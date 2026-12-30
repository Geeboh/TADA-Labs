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
_stage_buffer = deque(maxlen=8192)
_stage_lost = 0
_query_buffer = deque(maxlen=4096)
_query_lost = 0


def heartbeat():
    global _pulse
    _pulse = time.monotonic()


def emit(name, seconds, *, error=False, retries=0, busy=False, job=False, http=False, sql=False):
    global _lost
    if len(_buffer) == _buffer.maxlen:
        _lost += 1
    _buffer.append((name, seconds*1000, error, retries, busy, job, http, sql))


def emit_stage(name, seconds, *, error=False):
    """Separate bounded detail buffer: stage traffic cannot evict core counters."""
    global _stage_lost
    if len(_stage_buffer) == _stage_buffer.maxlen:
        _stage_lost += 1
    _stage_buffer.append((name,seconds*1000,error))


def emit_query(site, seconds, *, error=False):
    """Slow ledger calls only, fixed installed call-site, no SQL or binds."""
    global _query_lost
    if len(_query_buffer)==_query_buffer.maxlen:
        _query_lost+=1
    _query_buffer.append((site,seconds*1000,error))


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


def _percentile(data, q):
    return round(sorted(data)[math.ceil(q*len(data))-1], 3) if data else None


def _p95(data):
    return round(sorted(data)[math.ceil(.95*len(data))-1], 3) if data else None


def drain():
    global _lost, _stage_lost, _query_lost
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
    for _ in range(len(_stage_buffer)):
        name, ms, fault = _stage_buffer.popleft()
        values[name].append(ms)
        failed[name] += fault
    stage_dropped, _stage_lost = _stage_lost, 0
    queries=defaultdict(list)
    query_errors=defaultdict(int)
    for _ in range(len(_query_buffer)):
        name,ms,error=_query_buffer.popleft()
        queries[name].append(ms)
        query_errors[name]+=error
    query_dropped,_query_lost=_query_lost,0
    # Top 32 by interval total, not lifetime cumulative time. Names are
    # bounded installed call sites; never export SQL or caller-supplied data.
    query_sites=[dict(site=k,calls=len(v),errors=query_errors[k],total_ms=round(sum(v),3),p95=_p95(v))
                 for k,v in sorted(queries.items(),key=lambda pair:sum(pair[1]),reverse=True)[:32]]
    departments = [dict(name=k, calls=len(v), errors=failed[k], ms=round(sum(v)/len(v), 3), p95=_p95(v),p99=_percentile(v,.99))
                   for k,v in values.items()]
    return dict(transactions=len(sql), retries=retries, contention=busy, errors=errors, dropped=dropped, stage_dropped=stage_dropped,
                jobs=jobs, requests=len(http), httpMs=round(sum(http)/len(http),3) if http else None,
                httpP95=_p95(http),httpP99=_percentile(http,.99),
                slow_query_sites=query_sites,slow_query_dropped=query_dropped,slow_query_threshold_ms=2,
                p95=_p95(sql), lag=round(now-_pulse, 2) if _pulse else None,
                uptime=int(now-_start)), departments


# Context-local, so simultaneous projectors cannot overwrite each other's stage.
# The active callback receives only names supplied by installed code.

_stage_callback = ContextVar("athena_stage", default=None)
_stage_timing = ContextVar("athena_stage_timing", default=None)


@contextmanager
def stages(callback):
    token = _stage_callback.set(callback)
    timing = _stage_timing.set(None)
    failed = True
    try:
        yield
        failed = False
    finally:
        active = _stage_timing.get()
        if active is not None:
            emit_stage("Stage · "+active[0], time.perf_counter()-active[1], error=failed)
        _stage_timing.reset(timing)
        _stage_callback.reset(token)


def stage(name):
    callback = _stage_callback.get()
    if callback is not None:
        now = time.perf_counter()
        active = _stage_timing.get()
        if active is not None and name == active[0]:
            callback(name)
            return
        if active is not None:
            emit_stage("Stage · "+active[0], now-active[1])
        _stage_timing.set((name, now))
        callback(name)
