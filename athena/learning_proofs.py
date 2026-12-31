"""Bounded authenticated deterministic replay proofs; never scientific authority.

Only successful full structural replays can be recorded. The fingerprint is
computed from every current replay input; changes, expiry, corruption, a
different engine or an unavailable cache require an actual replay.
"""
from contextlib import contextmanager
import fcntl
import hashlib
import inspect
import os
from pathlib import Path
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
        namespace=hashlib.sha256(proofs.packed([
            "learning-replay-v1",getattr(db,"schema",None),getattr(db,"authority_id",None),
            getattr(db,"source_sha256",None),sys.version,list(sys.version_info),
            zlib.ZLIB_VERSION,zlib.ZLIB_RUNTIME_VERSION,
            hashlib.sha256(Path(discovery.__file__).read_bytes()).hexdigest(),
            inspect.getsource(validator),inspect.getsource(Replay.fingerprint),
            inspect.getsource(proofs.Proofs.hit),inspect.getsource(proofs.Proofs.mac)])).hexdigest()
        from . import proof_journal
        with proof_journal.open_journal(root,key,namespace,"replay.db",memory=MAX_BYTES//4,disk=MAX_BYTES,profile=False,remember=True) as local:
            cache=Replay(local)
            try:
                yield cache
            finally:
                cache.flush()
    finally:
        os.close(lock)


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
        self.proof.save("replay",self.pending)
        self.pending.clear()
