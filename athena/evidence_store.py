"""Immutable, hash-addressed local evidence. The journal remains the recovery boundary."""
from hashlib import sha256
import os
from pathlib import Path
import re
import stat

from .result_journal import JournalError, private_directory, sync_directory, MAX_RECORD

KEY=re.compile(r"[0-9a-f]{64}")


class Store:
    def __init__(self,base):
        self.base=Path(base)
        self.root=private_directory(self.base/"evidence-objects-v1")
        sync_directory(self.base)

    def path(self,key):
        if not isinstance(key,str) or not KEY.fullmatch(key):
            raise JournalError("Invalid evidence object digest")
        return self.root/key[:2]/key

    def get(self,key):
        path=self.path(key)
        # Do not follow a linked partition or object.
        if not path.parent.is_dir() or path.parent.is_symlink():
            raise JournalError("Missing or unsafe evidence partition")
        fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        with os.fdopen(fd,"rb") as stream:
            info=os.fstat(stream.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid()
                    or info.st_mode&0o022 or info.st_size>MAX_RECORD):
                raise JournalError("Unsafe evidence object")
            raw=stream.read(MAX_RECORD+1)
        if len(raw)!=info.st_size or sha256(raw).hexdigest()!=key:
            raise JournalError("Evidence object digest mismatch")
        return raw

    def put(self,source,raw):
        return self.put_many([(source,raw)])[0]

    def put_many(self,objects):
        """Link a bounded batch, then fsync shared directories once.

        The journal has already fsynced each source inode. Nothing is
        acknowledged to the ledger until all directory entries are durable.
        """
        keys=[]
        partitions=set()
        for source,raw in objects:
            if not isinstance(raw,bytes) or not 0<len(raw)<=MAX_RECORD:
                raise JournalError("Evidence object exceeds record bound")
            key=sha256(raw).hexdigest()
            path=self.path(key)
            if path.parent not in partitions:
                private_directory(path.parent)
                partitions.add(path.parent)
            try:
                os.link(source,path,follow_symlinks=False)
            except FileExistsError:
                pass
            except OSError as exc:
                raise JournalError("Cannot link durable journal evidence") from exc
            if self.get(key)!=raw:
                raise JournalError("Conflicting content-addressed object")
            keys.append(key)
        for partition in sorted(partitions):
            sync_directory(partition)
        sync_directory(self.root)
        return keys
