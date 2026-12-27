"""Sealed holdout probes independent of the design search and its scores."""
from contextlib import closing
import errno
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from . import engineering_forge as forge


def _locks(policy, scratch):
    """Real SQLite conflicts with a virtual clock for deterministic lock release.

    Each contender rolls back its complete transaction on a busy error. The
    blocker releases only after accumulated sleeps exceed the fixture hold.
    """
    delays = policy.delays(0)
    with TemporaryDirectory(dir=scratch) as root:
        path = Path(root)/"probe.db"
        with closing(sqlite3.connect(path, timeout=0)) as writer, closing(sqlite3.connect(path, timeout=0)) as peer:
            writer.execute("CREATE TABLE evidence(id INTEGER PRIMARY KEY)")
            missed = late = committed = 0
            for hold in (0, 3, 12, 24, 39, 84, 129, 187, 326, 620, 936, 1531, 1610, 1775, 1870, 1960, 2300, 2485, 2590, 2750):
                peer.execute("BEGIN IMMEDIATE")
                elapsed = 0
                for i in range(len(delays)+1):
                    if elapsed >= hold:
                        peer.rollback()
                    try:
                        with writer:
                            writer.execute("INSERT INTO evidence VALUES(?)", (hold,))
                    except sqlite3.OperationalError as error:
                        if error.sqlite_errorcode != sqlite3.SQLITE_BUSY or writer.in_transaction:
                            raise
                        if i == len(delays):
                            missed += 1
                            break
                        elapsed += delays[i]
                    else:
                        if elapsed < hold:
                            raise ValueError("lock simulation failed")
                        committed += 1
                        if hold < 1000:
                            late += elapsed-hold
                        break
                peer.rollback()
            if (writer.execute("SELECT count(*) FROM evidence").fetchone()[0] != committed
                    or writer.execute("PRAGMA integrity_check").fetchone()[0] != "ok"):
                raise ValueError("contention ledger mismatch")
            return dict(missed=missed, committed=committed, short_overshoot_ms=late)


def _budget(policy, busy):
    delays = policy.delays(busy)
    if not (5 <= len(delays) <= 8 and all(type(t) is int and 10 <= t <= 1200 for t in delays)):
        raise ValueError("unbounded retry curve")
    return sum(delays)+(1+len(delays))*busy


def _capacity(policy):
    losses = excess = 0
    for slots in range(4, 65):
        for cap in range(3, slots+1):
            demand = policy.reserve(1, cap, slots)
            if type(demand) is not int or not 1 <= demand <= min(cap,slots//2):
                raise ValueError("capacity violation")
            # Unrelated work retains at least half of all slots per admission.
            simultaneous = cap // demand
            losses += simultaneous > 2
            excess += simultaneous < 2
    return dict(overloaded=losses, underused=excess)


def _network(policy):
    for error in (BrokenPipeError(), ConnectionResetError(), ConnectionAbortedError()):
        if not policy.disconnected(error):
            raise ValueError("disconnect regression")
    for error in (OSError(errno.EIO, "io"), sqlite3.OperationalError(), TimeoutError(),
                  OSError(errno.ENOSPC, "disk"), OSError(errno.EBADF, "fd"), ValueError()):
        if policy.disconnected(error):
            raise ValueError("unexpected error suppression")
    return dict(unclassified=sum(not policy.disconnected(OSError(n, "closed"))
                                 for n in (errno.ETIMEDOUT, errno.ESHUTDOWN, errno.ENOTCONN)))


def verify(kind, source, scratch):
    """Compare with the installed baseline. Never trust a candidate's own verdict."""
    if not forge.validate(kind, source):
        return dict(passed=False, reason="Outside the targeted source grammar.")
    baseline, candidate = forge.policy(forge.installed()), forge.policy(source)
    if kind in forge.SQL:
        if not all(_budget(baseline, ms) <= _budget(candidate, ms) <= 7000 for ms in range(501)):
            return dict(passed=False, reason="Retry coverage or the seven-second synthetic budget regressed.")
        before, after = _locks(baseline, scratch), _locks(candidate, scratch)
        passed = (after["missed"] <= before["missed"] and
                  after["short_overshoot_ms"] <= before["short_overshoot_ms"] and
                  (after["missed"] < before["missed"] if kind == "Database contention" else
                   after["short_overshoot_ms"] <= .9 * before["short_overshoot_ms"]))
        probe = "SQLite busy conflicts with independent hold times and virtual sleeps"
    elif kind == "Timeout":
        before, after = _capacity(baseline), _capacity(candidate)
        passed = after["overloaded"] < before["overloaded"] and after["underused"] <= before["underused"]
        probe = "Synthetic capacity sweep with an overlap threshold of two"
    else:
        before, after = _network(baseline), _network(candidate)
        passed = before["unclassified"] > 0 and not after["unclassified"]
        probe = "Client socket exceptions with unrelated error controls"
    return dict(passed=passed, reason="Holdout improved." if passed else "Holdout did not qualify.",
                before=before, after=after, probe=probe)
