"""Bounded authenticated deterministic replay proofs; never scientific authority.

Only successful full structural replays can be recorded. The fingerprint is
computed from every current replay input; changes, expiry, corruption, a
different engine or an unavailable cache require an actual replay.
"""
from contextlib import contextmanager, closing
import fcntl
import hashlib
import inspect
import os
from pathlib import Path
import sqlite3
import stat
import sys
import time
import zlib

from . import discovery, doctor_verify as proofs

NAME="learning-replay-proofs-v1"
MAX_BYTES=128 << 20


@contextmanager
def open_cache(base, db, validator):
    root=Path(base)/NAME
    try:
        root.mkdir(mode=0o700)
    except FileExistsError:
        pass
    else:
        from .environment import clear_inherited_acl
        clear_inherited_acl(root)
    info=root.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid!=os.getuid() or info.st_mode&0o077:
        raise ValueError("Unsafe learning proof directory")
    lock=proofs._safe_fd(root/"lock",os.O_CREAT|os.O_RDWR)
    try:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        try:
            fd=proofs._safe_fd(root/"key",os.O_CREAT|os.O_EXCL|os.O_WRONLY)
        except FileExistsError:
            with os.fdopen(proofs._safe_fd(root/"key",os.O_RDONLY),"rb") as stream:
                key=stream.read(33)
        else:
            key=os.urandom(32)
            with os.fdopen(fd,"wb") as stream:
                stream.write(key)
                stream.flush()
                os.fsync(stream.fileno())
        if len(key)!=32:
            raise ValueError("Unsafe learning proof key")
        path=root/"replay.db"
        os.close(proofs._safe_fd(path,os.O_CREAT|os.O_RDWR))
        for suffix in ("-journal","-wal","-shm"):
            side=root/("replay.db"+suffix)
            if side.exists() or side.is_symlink():
                os.close(proofs._safe_fd(side,os.O_RDONLY))
        with closing(sqlite3.connect(path,timeout=.05)) as local:
            local.execute("PRAGMA journal_mode=DELETE")
            # Disposable derived results only; no change to authority durability.
            local.execute("PRAGMA synchronous=FULL")
            page=local.execute("PRAGMA page_size").fetchone()[0]
            local.execute(f"PRAGMA max_page_count={MAX_BYTES//page}")
            with local:
                local.execute("""CREATE TABLE IF NOT EXISTS proofs(
                    authority TEXT NOT NULL,kind TEXT NOT NULL,identity TEXT NOT NULL,
                    fingerprint TEXT NOT NULL,checked INTEGER NOT NULL,mac TEXT NOT NULL,
                    PRIMARY KEY(authority,kind,identity)) WITHOUT ROWID""")
                local.execute("CREATE INDEX IF NOT EXISTS age ON proofs(checked)")
            namespace=hashlib.sha256(proofs.packed([
                "learning-replay-v1",getattr(db,"schema",None),getattr(db,"authority_id",None),
                getattr(db,"source_sha256",None),sys.version,list(sys.version_info),
                zlib.ZLIB_VERSION,zlib.ZLIB_RUNTIME_VERSION,
                hashlib.sha256(Path(discovery.__file__).read_bytes()).hexdigest(),
                inspect.getsource(validator),inspect.getsource(Replay.fingerprint),
                inspect.getsource(proofs.Proofs.hit),inspect.getsource(proofs.Proofs.mac)])).hexdigest()
            cache=Replay(LearningProofs(local,key,namespace))
            try:
                yield cache
            finally:
                cache.flush()
    finally:
        os.close(lock)


class LearningProofs(proofs.Proofs):
    def disable(self):
        self.disabled=True


class Replay:
    def __init__(self,proof):
        self.proof=proof
        self.pending=[]

    @staticmethod
    def fingerprint(row):
        return hashlib.sha256(proofs.packed([row[k] for k in (
            "id","state","topic","report","measurement_report","recipe","control","candidate")])).hexdigest()

    def hit(self,row,fp):
        return self.proof.hit("replay",row["id"],fp)

    def save(self,row,fp):
        self.pending.append((row["id"],fp))

    def flush(self):
        if not self.pending or self.proof.disabled:
            return
        # Reclaim only old derived proofs. Keep work bounded in every step.
        try:
            # Prune and authenticate new proofs in ONE SQLite transaction
            # with the original FULL durability. No second commit/fsync group.
            now=int(time.time())
            with self.proof.db:
                self.proof.db.execute("""DELETE FROM proofs WHERE (authority,kind,identity) IN
                    (SELECT authority,kind,identity FROM proofs WHERE checked<? ORDER BY checked LIMIT 512)""",
                    (now-proofs.MAX_AGE,))
                self.proof.db.executemany("""INSERT INTO proofs VALUES(?,?,?,?,?,?)
                    ON CONFLICT(authority,kind,identity) DO UPDATE SET
                    fingerprint=excluded.fingerprint,checked=excluded.checked,mac=excluded.mac""",
                    [(self.proof.authority,"replay",key,fp,now,self.proof.mac("replay",key,fp,now))
                     for key,fp in self.pending])
        except sqlite3.Error:
            self.proof.disable()
            return
        self.pending.clear()
