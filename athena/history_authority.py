"""Durable operational history admission, independent of the science marker.

Transitions run with dashboard/director/engineering and science authority
exclusion. Retained SQLite files are never live while native history owns
the state: their old filenames are directory fences, which even previous
executables cannot open as databases. A crash resumes the recorded phase.
"""
import json
import os
from pathlib import Path
import re
import shutil
import stat
import tempfile

from . import history_transfer, result_journal, storage_transition

MARKER="operational-history.json"
EVER="operational-history-ever"
PHASES=("native-prepared","native","legacy-prepared","legacy")
SUFFIXES=("","-wal","-shm","-journal")
NAMES=tuple(name+suffix for name in history_transfer.TABLES for suffix in SUFFIXES)
HEX=re.compile(r"[a-f0-9]{64}")
SCHEMA=re.compile(r"athena_history_[a-f0-9]{32}")
CHECKPOINT=re.compile(r"history-[a-zA-Z0-9_-]+")


def regular(path):
    info=path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or info.st_nlink!=1 or info.st_mode&0o022:
        raise ValueError("Unsafe operational history file: "+path.name)
    return info


def hash_file(path):
    regular(path)
    return storage_transition.sha_file(path)


def absent(path):
    return not path.exists() and not path.is_symlink()


def validate_witness(base):
    if not absent(base/EVER):
        info=regular(base/EVER)
        if info.st_mode&0o077 or info.st_size:
            raise ValueError("Unsafe operational history witness")


def read(base):
    validate_witness(base)
    try:
        fd=os.open(base/MARKER,os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC|os.O_NONBLOCK)
    except FileNotFoundError:
        if not absent(base/EVER):
            raise ValueError("Missing operational history authority marker")
        return {"phase":"legacy"}
    with os.fdopen(fd,"r") as stream:
        info=os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or info.st_nlink!=1 or info.st_mode&0o077 or info.st_size>65536:
            raise ValueError("Unsafe operational history authority marker")
        value=json.load(stream)
    if (not isinstance(value,dict) or value.get("phase") not in PHASES
            or not SCHEMA.fullmatch(value.get("schema",""))
            or not re.fullmatch(r"[a-f0-9]{32}",value.get("authority",""))
            or not CHECKPOINT.fullmatch(value.get("directory",""))
            or not isinstance(value.get("files"),dict)):
        raise ValueError("Invalid operational history authority marker")
    if any(k not in NAMES or not isinstance(v,str) or not HEX.fullmatch(v) for k,v in value["files"].items()):
        raise ValueError("Invalid operational history file inventory")
    if value["phase"]=="legacy-prepared" and set(value["files"])!=set(history_transfer.TABLES):
        raise ValueError("Incomplete reverse history inventory")
    return value


def publish(base,value):
    validate_witness(base)
    # First record a durable recoverable phase, then the permanent fail-closed
    # witness. A crash before the witness still leaves the phase marker.
    fd,tmp=tempfile.mkstemp(prefix=".history-authority-",dir=base)
    try:
        with os.fdopen(fd,"w") as stream:
            json.dump(value,stream,sort_keys=True)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp,base/MARKER)
        result_journal.sync_directory(base)
        fd=os.open(base/EVER,os.O_CREAT|os.O_WRONLY|os.O_NOFOLLOW|os.O_CLOEXEC|os.O_NONBLOCK,0o600)
        try:
            info=os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or info.st_nlink!=1 or info.st_mode&0o077:
                raise ValueError("Unsafe operational history witness")
            os.fsync(fd)
        finally:
            os.close(fd)
        result_journal.sync_directory(base)
    finally:
        Path(tmp).unlink(missing_ok=True)


def new_checkpoint(base):
    root=result_journal.private_directory(base/"history-checkpoints")
    dest=Path(tempfile.mkdtemp(prefix="history-",dir=root))
    result_journal.sync_directory(root)
    return dest


def checkpoint(base,state):
    root=result_journal.private_directory(base/"history-checkpoints",create=False)
    return result_journal.private_directory(root/state["directory"],create=False)


def legacy_inventory(base):
    files={}
    for name in NAMES:
        path=base/name
        if not absent(path):
            files[name]=hash_file(path)
    return files


def fence(path):
    st=path.lstat()
    if not stat.S_ISDIR(st.st_mode) or st.st_uid!=os.getuid() or st.st_mode&0o077 or any(path.iterdir()):
        raise ValueError("Invalid operational history fence: "+path.name)


def exchange(first,second):
    """Linux atomic exchange leaves no interval with an absent legacy name."""
    import ctypes
    libc=ctypes.CDLL(None,use_errno=True)
    if not hasattr(libc,"renameat2"):
        raise OSError("Filesystem requires atomic rename exchange for history activation")
    if libc.renameat2(-100,os.fsencode(first),-100,os.fsencode(second),2):
        code=ctypes.get_errno()
        raise OSError(code,os.strerror(code))


def verify_native_fences(base):
    for name in history_transfer.TABLES:
        fence(base/name)
    for name in set(NAMES)-set(history_transfer.TABLES):
        if not absent(base/name):
            raise ValueError("Unexpected SQLite history sidecar while native")


def finish_native(base,state):
    if state["phase"]!="native-prepared":
        raise ValueError("History cutover is not prepared")
    dest=checkpoint(base,state)
    # Move each original byte-for-byte to the private checkpoint. Never
    # overwrite an archived original, including after interruption.
    for name in NAMES:
        src,target=base/name,dest/name
        expected=state["files"].get(name)
        if expected is not None:
            if name in history_transfer.TABLES and (absent(target) or target.is_dir()):
                if hash_file(src)!=expected:
                    raise ValueError("History source changed after native copy")
                if absent(target):
                    target.mkdir(mode=0o700)
                    result_journal.sync_directory(dest)
                fence(target)
                exchange(src,target)
                result_journal.sync_directory(dest)
                result_journal.sync_directory(base)
            elif absent(target):
                if hash_file(src)!=expected:
                    raise ValueError("History source changed after native copy")
                os.replace(src,target)
                result_journal.sync_directory(dest)
                result_journal.sync_directory(base)
            elif hash_file(target)!=expected:
                raise ValueError("Frozen operational history differs")
        elif not absent(target):
            raise ValueError("Unexpected frozen history object")
        if name in history_transfer.TABLES:
            if absent(src):
                src.mkdir(mode=0o700)
                result_journal.sync_directory(base)
            fence(src)
        elif not absent(src):
            raise ValueError("Legacy sidecar recreated during history cutover")
    verify_native_fences(base)
    active=dict(state,phase="native")
    publish(base,active)
    return active


def abort_native(base,state):
    """No native writer was admitted: restore the original legacy files.

    If a source was changed before any exchange, it remains the authority.
    If a source was unexpectedly recreated after being frozen, refuse to
    guess which history to prefer. Both copies remain intact.
    """
    if state["phase"]!="native-prepared":
        raise ValueError("Only a non-active forward transfer can be aborted")
    dest=checkpoint(base,state)
    for name in NAMES:
        src,target=base/name,dest/name
        expected=state["files"].get(name)
        if not absent(target) and not target.is_dir():
            if expected is None or hash_file(target)!=expected:
                raise ValueError("Frozen source differs during history abort")
            if not absent(src):
                if name in history_transfer.TABLES and src.is_dir():
                    fence(src)
                    exchange(src,target)
                else:
                    raise ValueError("Divergent legacy history; retain both sources")
            else:
                os.replace(target,src)
            result_journal.sync_directory(dest)
            result_journal.sync_directory(base)
        elif name in history_transfer.TABLES and not absent(src) and src.is_dir():
            # No original source existed, so the empty fence is disposable.
            if expected is not None:
                raise ValueError("Missing frozen original during history abort")
            fence(src)
            src.rmdir()
            result_journal.sync_directory(base)
    legacy=dict(state,phase="legacy")
    publish(base,legacy)
    return legacy


def install_legacy(base,state):
    if state["phase"]!="legacy-prepared":
        raise ValueError("Reverse history transfer is not prepared")
    dest=checkpoint(base,state)
    for name in history_transfer.TABLES:
        source,target=dest/name,base/name
        expected=state["files"][name]
        if hash_file(source)!=expected:
            raise ValueError("Prepared history export changed")
        if not absent(target):
            if target.is_dir() and not target.is_symlink():
                fence(target)
            elif hash_file(target)==expected:
                continue
            else:
                raise ValueError("Unrecognised history file during reverse transfer")
        # Copy (do not consume) the verified checkpoint, then atomically
        # publish each file. A resumed phase recognises the exact digest.
        fd,tmp=tempfile.mkstemp(prefix=".reverse-history-",dir=base)
        try:
            with os.fdopen(fd,"wb") as stream,source.open("rb") as inp:
                shutil.copyfileobj(inp,stream)
                stream.flush()
                os.fsync(stream.fileno())
            if hash_file(Path(tmp))!=expected:
                raise ValueError("Reverse history copy differs")
            if not absent(target):
                fence(target)
                exchange(Path(tmp),target)
            else:
                os.replace(tmp,target)
            result_journal.sync_directory(base)
        finally:
            if Path(tmp).is_dir() and not Path(tmp).is_symlink():
                Path(tmp).rmdir()
            else:
                Path(tmp).unlink(missing_ok=True)
    for name in set(NAMES)-set(history_transfer.TABLES):
        if not absent(base/name):
            raise ValueError("Unexpected legacy sidecar during reverse transfer")
    legacy=dict(state,phase="legacy")
    publish(base,legacy)
    return legacy
