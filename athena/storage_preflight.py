"""Bounded, credential-safe observation; never an authority or evidence gate."""
import os
from pathlib import Path
import sys
import subprocess
import time

from . import backend


def describe(exc):
    """Only fixed guidance escapes; libpq errors may contain private details."""
    state=getattr(exc,"sqlstate",None)
    raw=str(exc).lower()
    if state=="53100" or "no space left on device" in raw or "disk full" in raw:
        return "PostgreSQL storage exhausted; restore free space on its data/WAL filesystem before starting it."
    if state in ("28P01","28000") or "authentication failed" in raw or "pg_hba.conf" in raw:
        return "PostgreSQL authentication refused; check the configured role, credentials and access rules privately."
    if state=="3D000" or ("database" in raw and "does not exist" in raw):
        return "Configured PostgreSQL database is missing; restore the existing authority, never create an empty replacement."
    if state=="53300" or "remaining connection slots" in raw or "too many clients" in raw:
        return "PostgreSQL connection capacity exhausted; inspect active sessions."
    if state in ("57P01","57P02","57P03") or "starting up" in raw or "shutting down" in raw or "recovery mode" in raw:
        return "PostgreSQL is starting, recovering or shutting down; inspect server readiness and logs."
    if "connection refused" in raw or "no such file or directory" in raw:
        return "PostgreSQL endpoint refused or absent; for Debian/Ubuntu local service check pg_lsclusters, pg_isready and cluster logs."
    if "timeout" in raw or "timed out" in raw:
        return "PostgreSQL connection timed out; check service readiness and network reachability."
    if "could not translate host" in raw or "name resolution" in raw:
        return "PostgreSQL hostname resolution failed; check DNS and configured endpoint privately."
    if "ssl" in raw or "certificate" in raw or "tls" in raw:
        return "PostgreSQL TLS negotiation failed; check certificates and connection policy."
    return "PostgreSQL connection failed; check service readiness, disk space and server logs privately."


def free_space(path):
    try:
        stat=os.statvfs(path)
        return stat.f_bavail*stat.f_frsize//(1024*1024)
    except OSError:
        return None


def bounded_report(base):
    if base is None:
        return report(base)
    try:
        result=subprocess.run([sys.executable,"-E","-B","-S","-m","athena.storage_preflight",str(base)],
                              timeout=25)
        return result.returncode
    except subprocess.TimeoutExpired:
        print("ATHENA · PostgreSQL preflight timed out; check server readiness, network and logs",flush=True)
        return 1


def report(base):
    started=time.monotonic()
    def say(message):
        print("ATHENA · "+message,flush=True)
    def finish(ok,message):
        say(f"PostgreSQL preflight: {message} ({time.monotonic()-started:.2f}s)")
        return 0 if ok else 1

    if base is None:
        return finish(False,"ATHENA state directory unavailable")
    # No ledger or schema creation, no fallback, no evidence scans. Marker is
    # authoritative; a shared nonblocking authority lock fences migrations.
    for label,path in (("Root filesystem",Path("/")),("ATHENA state filesystem",base)):
        available=free_space(path)
        if available is not None:
            say(f"{label}: {available} MiB available"+(
                " — critically low; if PostgreSQL data/WAL is here, restore headroom before restart"
                if available<1024 else ""))
    if not any(os.path.lexists(base/name) for name in (backend.MARKER,"ledger-native-history")):
        return finish(True,"not configured for PostgreSQL (no authority marker)")
    try:
        fd=backend.lock(base)
    except (OSError,ValueError,RuntimeError):
        return finish(False,"authority lock unavailable; check permissions or resolve storage transition")
    try:
        try:
            cfg=backend.configuration(base)
        except (OSError,ValueError,RuntimeError):
            return finish(False,"authority marker invalid or missing; restore verified marker (no fallback)")
        if cfg["backend"]!="postgresql":
            return finish(False,"authority marker missing or changed; inspect storage authority before retrying")
        if cfg.get("phase","active")!="active":
            # Existing compatibility/doctor gates retain authority over
            # transition repair; never admit an interrupted transition.
            return finish(False,"interrupted storage transition; resolve it before updating")
        try:
            driver=backend.driver(base)
        except (OSError,ValueError,RuntimeError,ImportError):
            return finish(False,"qualified PostgreSQL driver unavailable; inspect managed environment")
        try:
            with driver.connect(cfg["dsn"],autocommit=True,connect_timeout=5) as conn:
                conn.execute("SET default_transaction_read_only=on")
                conn.execute("SET statement_timeout='3s'")
                if conn.execute("SELECT 1").fetchone()!=(1,):
                    return finish(False,"unexpected readiness response")
        except driver.Error as exc:
            say(describe(exc))
            return finish(False,"configured authority unreachable; installation not advanced")
        return finish(True,"configured authority reachable (full doctor still required)")
    finally:
        os.close(fd)


if __name__=="__main__":
    if len(sys.argv)!=2:
        sys.exit("ATHENA · expected state directory")
    sys.exit(report(Path(sys.argv[1])))
