"""Disposable bounded disk-backed lookup for a private proof journal.

The unlinked scratch hash table is only a routing hint. A lookup must read
the actual journal record, match identity and authenticate the original MAC.
No index bytes are authoritative; no service, SQLite, or persistent index.
"""
from hashlib import blake2b
import os
import shutil
import struct
import tempfile

SLOT=struct.Struct(">16sQI")
MAX_INDEX=512<<20

def key(kind,identity):
    from .doctor_verify import packed
    return blake2b(packed([kind,identity]),digest_size=16).digest()

class Index:
    def __init__(self,fd,rows,directory):
        self.capacity=1<<max(4,(max(rows,1)*2-1).bit_length())
        if self.capacity*SLOT.size>MAX_INDEX:
            raise OSError("Proof lookup index exceeds scratch bound")
        from .result_journal import RESERVE
        if directory is not None and shutil.disk_usage(directory).free<RESERVE+self.capacity*SLOT.size:
            raise OSError("Proof lookup index would consume receipt reserve")
        self.file=tempfile.TemporaryFile(dir=directory)
        self.source=None
        self.source_size=os.fstat(fd).st_size
        self.counts={}
        self.size=0
        try:
            self.source=os.dup(fd)
            os.ftruncate(self.file.fileno(),self.capacity*SLOT.size)
        except BaseException:
            self.close()
            raise

    def close(self):
        self.file.close()
        if self.source is not None:
            os.close(self.source)
            self.source=None

    def _probe(self,k):
        n=int.from_bytes(k[:8],"big")&(self.capacity-1)
        for _ in range(self.capacity):
            pos=n*SLOT.size
            raw=os.pread(self.file.fileno(),SLOT.size,pos)
            if len(raw)!=SLOT.size:
                raise OSError("Truncated proof index")
            found,offset,length=SLOT.unpack(raw)
            if length==0 or found==k:
                return pos,offset,length
            n=(n+1)&(self.capacity-1)
        raise OSError("Proof lookup index full")

    def put(self,kind,identity,offset,length):
        k=key(kind,identity)
        pos,old,old_length=self._probe(k)
        if not old_length:
            if self.size>=self.capacity*0.7:
                raise OSError("Proof lookup index requires rebuild")
            self.size+=1
            if kind in self.counts or len(self.counts)<64:
                self.counts[kind]=self.counts.get(kind,0)+1
        if os.pwrite(self.file.fileno(),SLOT.pack(k,offset,length),pos)!=SLOT.size:
            raise OSError("Incomplete proof lookup index")
        self.source_size=max(self.source_size,offset+length)

    def get(self,kind,identity):
        _,offset,length=self._probe(key(kind,identity))
        if not length:
            return None
        if length>16384 or offset+length>self.source_size:
            raise OSError("Invalid proof index offset")
        raw=os.pread(self.source,length,offset)
        if len(raw)!=length:
            return None
        return raw
