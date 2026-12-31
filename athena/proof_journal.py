"""Private authenticated derived proofs: bounded memory index + append journal.

The caller holds the existing exclusive cache lock for the entire lifetime.
The research authority is never written. A torn/missing/invalid entry is a
miss, not an authority decision. Legacy databases are retained read-only.
"""
from contextlib import contextmanager, closing
from collections import OrderedDict
import hmac
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
import time

MAX_LINE = 16384
MAX_DISK = 1 << 30
MAX_NAMESPACES = 4
MAX_MEMORY = 2 << 30
BATCH = 8192
INTERVAL = 30
HEX = re.compile(r"[0-9a-f]{64}")
# One bounded in-process learning index. Reuse only under the existing file
# lock, with identical file identity/version, authority, key and budget.
_memo = None

def _version(fd):
    st=os.fstat(fd)
    return (st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns)


class _Work:
    """Report completed cache maintenance work, never an idle heartbeat.

    These counts describe inspected bytes/rows, not authenticated evidence.
    A blocked read, fsync, SQLite query or index operation emits nothing.
    """
    def __init__(self,label,unit,*,enabled,total=None):
        self.label,self.unit,self.enabled,self.total=label,unit,enabled,total
        self.done=self.reported=0
        self.last=time.monotonic()
        if enabled:
            self._emit()

    def _emit(self):
        from . import doctor_verify as v
        total=f"/{self.total:,}" if self.total is not None else ""
        v.report(f"{self.label}: {self.done:,}{total} {self.unit} processed")
        self.reported=self.done
        self.last=time.monotonic()

    def advance(self,n):
        if self.enabled:
            self.done+=n
            if self.done>self.reported and time.monotonic()-self.last>=2:
                self._emit()

    def finish(self):
        if self.enabled and self.done>self.reported:
            self._emit()


def _count_lines(source,size,observe):
    work=_Work("Counting proof journal records","bytes",enabled=observe,total=size)
    lines=0
    for block in iter(lambda:source.read(1<<20),b""):
        lines+=block.count(b"\n")
        work.advance(len(block))
    work.finish()
    return lines


class JournalProofs:
    def __init__(self, fd, secret, authority, *, memory=MAX_MEMORY, disk=MAX_DISK, memo=None, path=None, observe=False):
        self.fd, self.secret, self.authority = fd, secret, authority
        self.memory, self.disk, self.path = memory, disk, path
        self.observe=observe
        self.disabled = False
        self.index = OrderedDict()
        self.counts = {}
        self.used = self.pending_bytes = 0
        self.evicted = 0
        self.disk_index = None
        self.disk_index_failed = False
        self.pending = []
        self.last = time.monotonic()
        self.metrics = dict(load_seconds=0., import_seconds=0., lookup_seconds=0.,
                            write_seconds=0., sync_seconds=0., loaded=0,
                            lookups=0, writes=0, batches=0, rejected=0)
        t=time.monotonic()
        size=os.fstat(fd).st_size
        if size>disk:
            raise ValueError("Proof journal exceeds bounded disk budget")
        if memo is not None:
            self.index,self.counts,self.used,self.evicted,self.disk_index=memo
            self._evict()
            self.metrics["load_seconds"]=time.monotonic()-t
            return
        # Build routing in the first parse for journals likely to exceed
        # object memory accounting, avoiding a second JSON pass on a miss.
        if size>memory//4 and size:
            try:
                from . import proof_index
                with os.fdopen(os.dup(fd),"rb") as source:
                    source.seek(0)
                    lines=_count_lines(source,size,self.observe)
                self.disk_index=proof_index.Index(fd,lines+1,path.parent if path else None)
            except OSError:
                self.disk_index_failed=True
        work=_Work("Loading proof journal index","bytes",enabled=self.observe,total=size)
        with os.fdopen(os.dup(fd),"rb") as source:
            source.seek(0)
            offset=0
            for line in iter(lambda:source.readline(MAX_LINE+1),b""):
                start=offset
                offset+=len(line)
                if len(line)>MAX_LINE:
                    self.close_index()
                    raise ValueError("Oversized proof journal entry")
                if not line.strip():
                    work.advance(len(line))
                    continue
                try:
                    if not line.endswith(b"\n"):
                        raise ValueError("Incomplete entry")
                    kind,identity,fp,checked,mac=json.loads(line)
                    if not self._shape(kind,identity,fp,checked,mac):
                        raise ValueError("Invalid proof entry")
                    self._index(kind,identity,fp,checked,mac)
                    if self.disk_index is not None:
                        try:
                            self.disk_index.put(kind,identity,start,len(line))
                        except OSError:
                            self.close_index()
                            self.disk_index_failed=True
                    self.metrics["loaded"]+=1
                except (ValueError,TypeError,UnicodeError,RecursionError):
                    self.metrics["rejected"]+=1
                work.advance(len(line))
        work.finish()
        self.metrics["load_seconds"]=time.monotonic()-t

    def _disk(self):
        if self.disk_index is not None or self.disk_index_failed or not self.evicted:
            return self.disk_index
        from . import proof_index
        start=time.monotonic()
        index=None
        try:
            # Count physical lines (not merely the retained memory subset).
            # Independent descriptor avoids changing the append position.
            with os.fdopen(os.dup(self.fd),"rb") as source:
                source.seek(0)
                size=os.fstat(self.fd).st_size
                total=_count_lines(source,size,self.observe)
                index=proof_index.Index(self.fd,total+1,self.path.parent if self.path else None)
                source.seek(0)
                offset=0
                work=_Work("Rebuilding proof routing index","bytes",enabled=self.observe,total=size)
                for line in iter(lambda:source.readline(MAX_LINE+1),b""):
                    if len(line)>MAX_LINE:
                        raise ValueError("Oversized proof journal entry")
                    try:
                        row=json.loads(line)
                        if line.endswith(b"\n") and self._shape(*row):
                            index.put(row[0],row[1],offset,len(line))
                    except (ValueError,TypeError,UnicodeError,RecursionError):
                        pass
                    offset+=len(line)
                    work.advance(len(line))
                work.finish()
            self.disk_index=index
        except (OSError,ValueError):
            if index is not None:
                index.close()
            self.disk_index_failed=True
        self.metrics["disk_index_seconds"]=time.monotonic()-start
        return self.disk_index

    def _lookup(self,kind,identity):
        row=self.index.get((kind,identity))
        if row is not None:
            return row
        disk=self._disk()
        if disk is None:
            return None
        try:
            raw=disk.get(kind,identity)
            if raw is None:
                return None
            item=json.loads(raw)
            if self._shape(*item) and item[:2]==[kind,identity]:
                return tuple(item[2:])
        except (OSError,ValueError,TypeError,UnicodeError,RecursionError):
            self.close_index()
            self.disk_index_failed=True
        return None

    def mac(self, kind, identity, fingerprint, checked):
        from . import doctor_verify as v
        return hmac.digest(self.secret,v.packed([self.authority,kind,identity,fingerprint,checked]),"sha256").hex()

    @staticmethod
    def _shape(kind,identity,fp,checked,mac):
        return (isinstance(kind,str) and 0<len(kind)<=128 and isinstance(identity,str)
                and 0<len(identity)<=1024 and isinstance(fp,str) and len(fp)<=1024
                and type(checked) is int and 0<=checked<2**63 and isinstance(mac,str) and len(mac)<=128)

    def _index(self,kind,identity,fp,checked,mac):
        key=(kind,identity); record=(fp,checked,mac)
        # Conservative accounting includes hash-table/allocator overhead.
        cost=256+sum(sys.getsizeof(x) for x in (*key,*record))
        old=self.index.get(key)
        if old is not None:
            self.used-=256+sum(sys.getsizeof(x) for x in (*key,*old))
        else:
            self.counts[kind]=self.counts.get(kind,0)+1
        self.index[key]=record
        self.index.move_to_end(key)
        self.used+=cost
        self._evict()

    def _evict(self):
        while self.used>self.memory and self.index:
            # Eviction can only cause revalidation, never a new hit.
            k,value=self.index.popitem(last=False)
            self.evicted+=1
            self.used-=256+sum(sys.getsizeof(x) for x in (*k,*value))
            self.counts[k[0]]-=1
            if not self.counts[k[0]]:
                del self.counts[k[0]]

    def disable(self):
        from . import doctor_verify as v
        if not self.disabled:
            v.report("Proof journal unavailable; using full verification for remaining evidence")
        self.disabled=True
        self.pending.clear()
        self.pending_bytes=0

    def valid(self,kind,identity,fp,checked,mac):
        from . import doctor_verify as v
        return (self._shape(kind,identity,fp,checked,mac)
                and HEX.fullmatch(mac) is not None and 0<=time.time()-checked<=v.MAX_AGE
                and hmac.compare_digest(mac,self.mac(kind,identity,fp,checked)))

    def hit(self,kind,identity,fingerprint):
        start=time.monotonic()
        try:
            if self.disabled:
                return False
            row=self._lookup(kind,identity)
            return bool(row is not None and row[0]==fingerprint and self.valid(kind,identity,*row))
        finally:
            self.metrics["lookups"]+=1
            self.metrics["lookup_seconds"]+=time.monotonic()-start

    def has(self,kind,identity):
        return not self.disabled and self._lookup(kind,identity) is not None

    def count(self,kind):
        if self.disabled:
            return 0
        disk=self._disk()
        return max(self.counts.get(kind,0),disk.counts.get(kind,0) if disk else 0)

    def add(self,kind,identity,fp,checked,mac):
        from . import doctor_verify as v
        if self.disabled:
            return
        if not self._shape(kind,identity,fp,checked,mac):
            return
        line=v.packed([kind,identity,fp,checked,mac])+b"\n"
        if len(line)>MAX_LINE:
            return
        self._index(kind,identity,fp,checked,mac)
        self.pending.append(line)
        self.pending_bytes+=len(line)
        if len(self.pending)>=BATCH or self.pending_bytes>=8<<20 or time.monotonic()-self.last>=INTERVAL:
            self.flush()

    def save(self,kind,entries):
        now=int(time.time())
        for identity,fp in entries:
            self.add(kind,identity,fp,now,self.mac(kind,identity,fp,now))

    def compact(self):
        """Atomically retain recent authenticated derived entries within cap.

        Existing proof lock spans publication, including file and directory
        fsync. Evicted/expired entries are simply revalidated by the caller.
        Never remove a legacy database or an authoritative record.
        """
        from . import doctor_verify as v, result_journal
        if self.path is None:
            raise OSError("No private proof journal path")
        fd,tmp=tempfile.mkstemp(prefix=".proof-compaction-",dir=self.path.parent)
        published=False
        try:
            started=time.monotonic()
            size=0
            # Stream the physical journal in chronological order. The
            # latest authenticated record for a key wins. Keep a bounded
            # recent physical suffix; pending validated entries are newest.
            # This does not depend on the RAM cache or discard its evictions.
            with os.fdopen(os.dup(fd),"wb") as stream:
                pending_bytes=sum(map(len,self.pending))
                budget=max(0,self.disk//2-pending_bytes)
                with os.fdopen(os.dup(self.fd),"rb") as source:
                    end=os.fstat(self.fd).st_size
                    if end>budget:
                        source.seek(end-budget)
                        source.readline(MAX_LINE+1)
                    else:
                        source.seek(0)
                    work=_Work("Compacting derived proof journal","bytes",enabled=self.observe,total=end-source.tell())
                    for line in iter(lambda:source.readline(MAX_LINE+1),b""):
                        try:
                            if len(line)<=MAX_LINE and line.endswith(b"\n") and self.valid(*json.loads(line)):
                                stream.write(line)
                        except (ValueError,TypeError,UnicodeError,RecursionError):
                            pass
                        work.advance(len(line))
                    work.finish()
                for line in self.pending:
                    if stream.tell()+len(line)<=self.disk:
                        stream.write(line)
                stream.flush()
                self.metrics["write_seconds"]+=time.monotonic()-started
                syncing=time.monotonic()
                os.fsync(stream.fileno())
                self.metrics["sync_seconds"]+=time.monotonic()-syncing
            # The append handle and path must still identify the owned file.
            before=os.fstat(self.fd)
            current=self.path.lstat()
            if (before.st_dev,before.st_ino)!=(current.st_dev,current.st_ino):
                raise OSError("Proof journal replaced externally")
            self.close_index()
            os.replace(tmp,self.path)
            published=True
            new=v._safe_fd(self.path,os.O_RDWR|os.O_APPEND)
            old,self.fd=self.fd,new
            os.close(old)
            syncing=time.monotonic()
            result_journal.sync_directory(self.path.parent)
            self.metrics["sync_seconds"]+=time.monotonic()-syncing
            self.metrics["compactions"]=self.metrics.get("compactions",0)+1
        finally:
            os.close(fd)
            if not published:
                os.unlink(tmp)

    def close_index(self):
        if self.disk_index is not None:
            self.disk_index.close()
            self.disk_index=None
        self.disk_index_failed=False

    def flush(self):
        if not self.pending or self.disabled:
            return
        try:
            from .result_journal import RESERVE
            if self.path is not None:
                needed=self.pending_bytes+1
                if os.fstat(self.fd).st_size+needed>self.disk:
                    needed+=self.disk//2
                if shutil.disk_usage(self.path.parent).free<RESERVE+needed:
                    raise OSError("Proof checkpoint would consume receipt reserve")
            if os.fstat(self.fd).st_size+self.pending_bytes+1>self.disk:
                self.compact()
                # Pending entries were already inserted into the index; the
                # compacted checkpoint covered the bounded retained subset.
                # Never claim an evicted proof durable: a future miss rechecks.
                self.metrics["batches"]+=1
                self.pending.clear()
                self.pending_bytes=0
                self.last=time.monotonic()
                return
            # Leading delimiter isolates an interrupted earlier tail; all
            # completed records have individual MACs and original expiry.
            offset=os.fstat(self.fd).st_size+1
            body=b"\n"+b"".join(self.pending)
            t=time.monotonic()
            remaining=memoryview(body)
            while remaining:
                wrote=os.write(self.fd,remaining)
                if wrote<=0:
                    raise OSError("Incomplete proof journal write")
                remaining=remaining[wrote:]
            self.metrics["write_seconds"]+=time.monotonic()-t
            t=time.monotonic()
            os.fsync(self.fd)
            self.metrics["sync_seconds"]+=time.monotonic()-t
            if self.disk_index is not None:
                try:
                    for line in self.pending:
                        row=json.loads(line)
                        self.disk_index.put(row[0],row[1],offset,len(line))
                        offset+=len(line)
                except (OSError,ValueError):
                    self.close_index()
            self.metrics["writes"]+=len(self.pending)
            self.metrics["batches"]+=1
            self.pending.clear()
            self.pending_bytes=0
            self.last=time.monotonic()
        except OSError:
            self.disable()


@contextmanager
def open_journal(directory,secret,authority,legacy,*,memory=MAX_MEMORY,disk=MAX_DISK,profile=True,remember=False):
    from . import doctor_verify as v, result_journal, qualification
    global _memo
    available=qualification.available_memory()
    memory=min(memory,max(0,available//16) if available is not None else 16<<20)
    # Only authenticated namespace filenames; existing cache lock is shared
    # with previous software, preventing a live legacy writer during import.
    import hashlib
    name="journal-"+hashlib.sha256(authority.encode()).hexdigest()+".proofs"
    path=directory/name
    try:
        fd=v._safe_fd(path,os.O_RDWR|os.O_APPEND)
        created=False
    except FileNotFoundError:
        fd=v._safe_fd(path,os.O_CREAT|os.O_EXCL|os.O_RDWR|os.O_APPEND)
        created=True
    cache=None
    try:
        stamp=(str(path),_version(fd),authority,secret,disk)
        memo=None
        if remember and _memo is not None:
            if _memo[0]==stamp:
                memo=_memo[1]
            elif _memo[1][4] is not None:
                _memo[1][4].close()
            _memo=None
        try:
            cache=JournalProofs(fd,secret,authority,memory=memory,disk=disk,memo=memo,path=path,observe=profile)
        except BaseException:
            if memo is not None and memo[4] is not None:
                memo[4].close()
            raise
        # Bound disposable namespace retention and abandoned compaction
        # scratch under the existing exclusive lock, including after death.
        siblings=[]
        removed=False
        for temp in directory.glob(".proof-compaction-*"):
            if re.fullmatch(r"\.proof-compaction-[a-z0-9_]{8}",temp.name):
                os.close(v._safe_fd(temp,os.O_RDONLY))
                temp.unlink()
                removed=True
        for sibling in directory.glob("journal-*.proofs"):
            if sibling==path or not re.fullmatch(r"journal-[0-9a-f]{64}\.proofs",sibling.name):
                continue
            other=v._safe_fd(sibling,os.O_RDONLY)
            try:
                siblings.append((os.fstat(other).st_mtime_ns,sibling))
            finally:
                os.close(other)
        for _,stale in sorted(siblings,reverse=True)[MAX_NAMESPACES-1:]:
            stale.unlink()
            removed=True
        if created or removed:
            result_journal.sync_directory(directory)
        if created:
            # Migration is opportunistic and non-destructive: a crash may
            # leave a partial new journal, but all absent proofs are rechecked.
            # Never open legacy SQLite unless it exists and has no sidecars.
            old=directory/legacy
            if old.exists() or old.is_symlink():
                t=time.monotonic()
                try:
                    os.close(v._safe_fd(old,os.O_RDONLY))
                    if any((directory/(legacy+suffix)).exists() or (directory/(legacy+suffix)).is_symlink()
                           for suffix in ("-journal","-wal","-shm")):
                        raise ValueError("Legacy proof cache requires recovery")
                    work=_Work("Importing legacy derived proofs","rows",enabled=profile)
                    with closing(sqlite3.connect(old.absolute().as_uri()+"?mode=ro&immutable=1",uri=True)) as db:
                        for kind,identity,fp,checked,mac in db.execute(
                            "SELECT kind,identity,fingerprint,checked,mac FROM proofs WHERE authority=?",(authority,)):
                            if cache.valid(kind,identity,fp,checked,mac):
                                cache.add(kind,identity,fp,checked,mac)
                            work.advance(1)
                            if cache.disabled:
                                break
                    work.finish()
                    cache.flush()
                except (OSError, ValueError, sqlite3.Error):
                    v.report("Legacy proof import unavailable; missing proofs will be rechecked")
                cache.metrics["import_seconds"]=time.monotonic()-t
        try:
            yield cache
        finally:
            cache.flush()
            if remember and not cache.disabled and not cache.metrics.get("compactions"):
                _memo=((str(path),_version(cache.fd),authority,secret,disk),
                       (cache.index,cache.counts,cache.used,cache.evicted,cache.disk_index),memory)
                cache.disk_index=None
            if profile:
                v.report("Proof journal profile: "+", ".join(
                    f"{k}={x:.3f}" if isinstance(x,float) else f"{k}={x}" for k,x in cache.metrics.items()))
    finally:
        if cache is not None:
            cache.close_index()
        os.close(cache.fd if cache is not None else fd)
