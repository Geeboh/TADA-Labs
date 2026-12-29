"""Private shutdown diagnostics. Only the dashboard lock authorises handover.

A single dashboard process reports its threads' current work. The installer
writes a new random request ID into the existing shutdown marker. Old launchers
and signal-driven shutdown still work without an ID. Diagnostics never own a
ledger connection and cannot block release on a failed write.
"""
from contextlib import contextmanager
import json
import math
import os
import re
import stat
import tempfile
import threading
import time

_lock = threading.Lock()
_sessions = {}


@contextmanager
def session(base):
    # Entered only by a dashboard with its existing exclusive process lock.
    with _lock:
        _sessions[base] = dict(active={}, totals={})
    try:
        yield
    finally:
        with _lock:
            state = _sessions.pop(base)
            now = time.monotonic()
            for name in list(state["active"]):
                _finish(state, name, now)
            if state["totals"]:
                _store(base, state, now)
                # Keep completed stages available after activation without
                # writing receipts, queries, session IDs or exception strings.
                try:
                    print("ATHENA drain timings (seconds) · " +
                          json.dumps(state["totals"], sort_keys=True), flush=True)
                except OSError:
                    pass


def _request(base):
    with os.fdopen(os.open(base/"shutdown", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        if stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            token = stream.read(34).strip()
            if re.fullmatch(rb"[0-9a-f]{32}", token):
                return token.decode()
    return ""


def _store(base, state, now):
    try:
        payload = dict(request=_request(base), updated=now, active=state["active"], totals=state["totals"])
        with tempfile.TemporaryDirectory(dir=base) as directory:
            path = os.path.join(directory, "stages")
            with open(path, "w", encoding="ascii") as stream:
                json.dump(payload, stream, allow_nan=False)
            os.replace(path, base/"drain.json")
    except (OSError, ValueError):
        # Signal-only shutdown may have no marker, and telemetry is optional.
        pass


def _finish(state, name, now):
    before = state["active"].pop(name, None)
    if before:
        key = name + "/" + before["stage"]
        totals = state["totals"]
        if key in totals or len(totals) < 64:
            totals[key] = round(totals.get(key, 0) + now - before["since"], 3)


def report(base, component, stage, **metrics):
    """Publish bounded stage names and counts only. Do not include payloads."""
    if (not re.fullmatch(r"[a-z0-9_-]{1,32}", component)
            or not re.fullmatch(r"[a-zA-Z0-9 +/_().-]{1,96}", stage)):
        return
    with _lock:
        state = _sessions.get(base)
        if not state:
            return
        now = time.monotonic()
        active = state["active"]
        old = active.get(component)
        change = not old or old["stage"] != stage
        if change:
            _finish(state, component, now)
            if len(active) >= 20:
                return
        numbers = {key: round(value, 3) for key, value in list(metrics.items())[:16]
                   if re.fullmatch(r"[a-zA-Z0-9_]{1,32}", key)
                   and type(value) in (int, float) and 0 <= value < 1e18 and math.isfinite(value)}
        active[component] = dict(stage=stage, since=now if change else old["since"],
                                 sampled=now, values=numbers)
        # Worker threads update memory only. The main thread publishes on
        # dashboard transitions and every two seconds while joining services.
        if component != "dashboard":
            return
        snapshot = dict(active=active.copy(), totals=state["totals"].copy())
    _store(base, snapshot, now)


def clear(base, component):
    with _lock:
        state = _sessions.get(base)
        if state and component in state["active"]:
            _finish(state, component, time.monotonic())
