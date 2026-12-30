"""Disposable columnar packet summaries for the read-only META observer.

The authoritative extraction-source identity is invalidated transactionally
on changes to result, digest, lab, case, state or rejection. Every observation
still joins the current snapshot, and immutable packet summaries are HMAC
bound to source identity and the validation contract. Original evidence and
the independent exact-byte doctor are never replaced.
"""
from contextlib import contextmanager, closing
import fcntl
import hashlib
import hmac
import inspect
import json
import os
from pathlib import Path
import re
import stat
import sys
import time

from . import doctor_verify, meta, research

BATCH = 512
MAX_AGE = 7 * 86400
MAX_SUMMARY = 64 * 1024
NAME = "packet-analytics-v1"
_FIELDS = ("question", "outcome", "input_sha256", "decision")
_META = """SELECT t.id,t.lab,t.number,t.parent,t.started,t.finished,t.state,t.digest,
    t.attempts,t.review,s.seq,s.lab,s.number,s.review
    FROM trials t LEFT JOIN extraction_sources s ON s.trial=t.id
    WHERE t.state IN ('done','queued')"""


def _packed(value):
    return json.dumps(value, ensure_ascii=True, separators=(",", ":"), allow_nan=False).encode("ascii")


def _namespace(db):
    code = [inspect.getsource(f) for f in (meta.decode_packet, meta.packet_valid,
            research.dump, research.digest, _summary, _identity)]
    return hashlib.sha256(_packed([1, db.schema, db.authority_id, db.source_sha256,
                          list(sys.version_info[:2]), list(meta.LABELS), list(_FIELDS), code])).hexdigest()


def _identity(row):
    key, lab, number, _, _, _, state, digest, _, review, seq, source_lab, source_number, source_review = row
    # No high-water mark: check every current source identity. Missing or
    # mismatched source entries cannot authorize reuse, even for older rows.
    if (state == "done" and type(seq) is int and seq > 0 and isinstance(key, str)
            and isinstance(digest, str) and source_lab == lab and source_number == number
            and source_review == review):
        return hashlib.sha256(_packed([key, lab, number, seq, digest])).hexdigest()


def _summary(row, raw):
    result = meta.decode_packet(raw)
    fields = [result.get(k) if isinstance(result.get(k), str) else None for k in _FIELDS]
    return fields, meta.packet_valid(row[1], row[2], raw, row[7], result)


def _private(path, directory=False):
    s = path.lstat()
    expected = stat.S_ISDIR if directory else stat.S_ISREG
    if (not expected(s.st_mode) or s.st_uid != os.getuid() or s.st_mode & (0o077 if directory else 0o022)
            or (not directory and s.st_nlink != 1)):
        raise ValueError("Unsafe derived analytics artifact")


@contextmanager
def _open(base, db, *, reader_only=False, wait_seconds=.2):
    """Only a private, rebuildable local database; no authority writes."""
    import _duckdb as duckdb
    from .environment import storage_site, VERSIONS
    site=storage_site(Path(base))
    if (duckdb.__version__ != VERSIONS["duckdb"] or
            (site is not None and Path(duckdb.__file__).resolve().parent != site.resolve())):
        raise ValueError("Unqualified analytics dependency")
    root = Path(base) / NAME
    try:
        root.mkdir(mode=0o700)
    except FileExistsError:
        pass
    else:
        from .environment import clear_inherited_acl
        clear_inherited_acl(root)
    _private(root, directory=True)
    lock = doctor_verify._safe_fd(root / "lock", os.O_CREAT | os.O_RDWR)
    try:
        # A learning reader drops its lock before fetching misses. Give the
        # isolated full observer a short bounded chance to acquire that lock
        # rather than needlessly fall back to the entire raw corpus.
        deadline=time.monotonic()+(0 if reader_only else wait_seconds)
        while True:
            try:
                fcntl.flock(lock, (fcntl.LOCK_SH if reader_only else fcntl.LOCK_EX) | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic()>=deadline:
                    raise
                time.sleep(.01)
        key_path = root / "key"
        if reader_only:
            with os.fdopen(doctor_verify._safe_fd(key_path, os.O_RDONLY), "rb") as f:
                secret=f.read(33)
        else:
            try:
                fd = doctor_verify._safe_fd(key_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                with os.fdopen(doctor_verify._safe_fd(key_path, os.O_RDONLY), "rb") as f:
                    secret = f.read(33)
            else:
                secret = os.urandom(32)
                with os.fdopen(fd, "wb") as f:
                    f.write(secret)
                    f.flush()
                    os.fsync(f.fileno())
        if len(secret) != 32:
            raise ValueError("Invalid analytics proof key")
        path = root / "packets.duckdb"
        for p in (path, root / "packets.duckdb.wal"):
            if p.exists() or p.is_symlink():
                _private(p)
        # The worker has an independent address space and one thread. No
        # extensions, file attachments or network access from this database.
        with closing(duckdb.connect(str(path), read_only=reader_only, config={
                "threads": "1", "memory_limit": "64MB",
                "enable_external_access": "false", "max_temp_directory_size": "0B",
                "preserve_insertion_order": "false"})) as local:
            _private(path)
            if not reader_only:
                local.execute("""CREATE TABLE IF NOT EXISTS packets(
                    id VARCHAR PRIMARY KEY, fingerprint VARCHAR NOT NULL,
                    summary VARCHAR NOT NULL, checked BIGINT NOT NULL, mac VARCHAR NOT NULL)""")
            cache = PacketCache(local, secret, _namespace(db), duckdb.Error)
            try:
                yield cache
            finally:
                cache.close_reader()
    finally:
        os.close(lock)


class PacketCache:
    def __init__(self, db, secret, namespace, error):
        self.db, self.secret, self.namespace, self.error = db, secret, namespace, error
        self.disabled = False

    def mac(self, key, fp, summary, checked):
        return hmac.digest(self.secret, _packed([self.namespace,key,fp,summary,checked]), "sha256").hex()

    def empty(self):
        try:
            return self.db.execute("SELECT NOT EXISTS(SELECT 1 FROM packets)").fetchone()[0]
        except self.error:
            self.disabled = True
            return False

    def close_reader(self):
        reader=getattr(self,"reader",None)
        if reader is not None:
            reader.close()
            self.reader=None

    def _next(self):
        row=next(getattr(self,"buffer",iter(())),None)
        if row is None:
            self.buffer=iter(self.reader.fetchmany(128))
            row=next(self.buffer,None)
        return row

    def lookup(self, identities):
        if self.disabled or not identities:
            return {}
        hits = {}
        try:
            if not hasattr(self,"reader"):
                # Single ordered columnar scan, not one full DuckDB table
                # scan per PostgreSQL metadata batch. A separate connection
                # preserves the cache read snapshot during vectorized writes.
                self.reader=self.db.cursor()
                self.reader.execute("SELECT id,fingerprint,summary,checked,mac FROM packets ORDER BY id")
                self.current=self._next()
            for key, wanted in identities.items():
                while self.current is not None and self.current[0] < key:
                    self.current=self._next()
                if self.current is None:
                    break
                if self.current[0]!=key:
                    continue
                _, fp, summary, checked, mac = self.current
                self.current=self._next()
                if (wanted != fp or not isinstance(summary, str) or len(summary)>MAX_SUMMARY
                        or type(checked) is not int or not 0 <= time.time()-checked <= MAX_AGE
                        or not isinstance(mac, str) or not re.fullmatch(r"[0-9a-f]{64}",mac)
                        or not hmac.compare_digest(mac,self.mac(key,fp,summary,checked))):
                    continue
                try:
                    fields, valid = json.loads(summary)
                    if (not isinstance(fields, list) or len(fields)!=4 or type(valid) is not bool
                            or any(x is not None and not isinstance(x,str) for x in fields)
                            or (valid and fields[1] not in meta.LABELS)):
                        continue
                except (ValueError, TypeError, RecursionError):
                    continue
                hits[key] = (fields, valid)
        except self.error:
            self.disabled=True
            self.close_reader()
        return hits

    def lookup_points(self, identities):
        """Bounded indexed lookup for a rolling learning census, not a full cache sort."""
        if self.disabled or not identities:
            return {}
        hits={}
        try:
            # Bound parameters allow the ART primary-key index to be used.
            # An unnest subquery plans as a full-table semi join in DuckDB 1.4.
            placeholders=",".join("?" for _ in identities)
            rows=self.db.execute("SELECT id,fingerprint,summary,checked,mac FROM packets WHERE id IN ("
                                 +placeholders+")",list(identities)).fetchall()
            for key,fp,summary,checked,mac in rows:
                if (identities.get(key)!=fp or not isinstance(summary,str) or len(summary)>MAX_SUMMARY
                        or type(checked) is not int or not 0<=time.time()-checked<=MAX_AGE
                        or not isinstance(mac,str) or not re.fullmatch(r"[0-9a-f]{64}",mac)
                        or not hmac.compare_digest(mac,self.mac(key,fp,summary,checked))):
                    continue
                try:
                    fields,valid=json.loads(summary)
                    if (not isinstance(fields,list) or len(fields)!=4 or type(valid) is not bool
                            or any(x is not None and not isinstance(x,str) for x in fields)
                            or (valid and fields[1] not in meta.LABELS)):
                        continue
                except (ValueError,TypeError,RecursionError):
                    continue
                hits[key]=(fields,valid)
        except self.error:
            self.disabled=True
        return hits

    def save(self, entries):
        if self.disabled or not entries:
            return
        # One vectorized insert per batch, rather than executemany's
        # per-row query/transaction overhead.
        now = int(time.time())
        rows = []
        for key, fp, summary in entries:
            serialized = _packed(summary).decode("ascii")
            if len(serialized) <= MAX_SUMMARY:
                rows.append((key, fp, serialized, now, self.mac(key,fp,serialized,now)))
        if not rows:
            return
        try:
            self.db.execute("""INSERT INTO packets SELECT unnest(?),unnest(?),unnest(?),unnest(?),unnest(?)
                         ON CONFLICT(id) DO UPDATE SET fingerprint=excluded.fingerprint,
                         summary=excluded.summary,checked=excluded.checked,mac=excluded.mac""",
                            [list(values) for values in zip(*rows)])
        except self.error:
            self.disabled = True


def _raw(db, identities):
    # A separate server cursor, on the same repeatable-read source snapshot.
    # Never buffer a batch of large payloads in the client or fetch raw history
    # for unchanged rows.
    with db.raw.cursor(name="athena_analytics_payload") as cursor:
        cursor.itersize = 8
        cursor.execute("SELECT id,result FROM trials WHERE id=ANY(%s) AND state='done'", (list(identities),))
        for identity,raw in cursor:
            yield identity,db.hydrate(raw)


def _batches(rows):
    batch = []
    for row in rows:
        batch.append(tuple(row))
        if len(batch) == BATCH:
            yield batch
            batch = []
    if batch:
        yield batch


def _apply(row, summary, fields, observations, highlights):
    key, lab, number, parent, start, end, state, digest, attempts, review = row[:10]
    values, valid = summary
    if state=="done":
        fields[key] = tuple(values)
    if observations is not None and review in ("pending","accepted"):
        observation = meta.observed(key,lab,number,parent,start,end,state,key in highlights,
                                    attempts,values[1],valid)
        if observation:
            observations.append(observation)


def _cold(db,cache,observations,highlights,progress,telemetry):
    """One streaming payload scan; don't reread a cold corpus via point probes."""
    fields, saves = {}, []
    statement = _META.replace("s.number,s.review","s.number,s.review,t.result",1)
    for record in db.stream(statement,fetch_rows=8):
        row, raw = tuple(record)[:-1],record[-1]
        if row[6]=="done":
            telemetry["misses"]+=1
            if isinstance(raw,str):
                telemetry["payload_bytes"]+=len(raw.encode("utf8"))
            summary=_summary(row,raw)
            fp=_identity(row)
            if fp is not None:
                saves.append((row[0],fp,summary))
            if len(saves)>=BATCH:
                cache.save(saves)
                saves.clear()
        else:
            summary=((None,)*4,False)
        _apply(row,summary,fields,observations,highlights)
        telemetry["metadata_rows"]+=1
        if telemetry["metadata_rows"]%4096==0:
            progress("packet verification",telemetry["metadata_rows"])
    cache.save(saves)
    return fields


def _project(db, cache, observations, highlights, progress, telemetry):
    fields = {}
    for batch in _batches(db.stream(_META+' ORDER BY t.id COLLATE "C"', fetch_rows=128)):
        by_key = {row[0]:row for row in batch}
        identities = {row[0]:fp for row in batch if (fp := _identity(row)) is not None}
        hits = cache.lookup(identities)
        telemetry["hits"] += len(hits)
        missing = {row[0] for row in batch if row[6]=="done" and row[0] not in hits}
        telemetry["misses"] += len(missing)
        fresh, saves = {}, []
        if missing:
            for key, raw in _raw(db, missing):
                if key not in missing or key in fresh:
                    raise ValueError("Analytics source inventory differs")
                if isinstance(raw,str):
                    telemetry["payload_bytes"] += len(raw.encode("utf8"))
                summary = _summary(by_key[key],raw)
                fresh[key] = summary
                if key in identities:
                    saves.append((key,identities[key],summary))
            if fresh.keys()!=missing:
                raise ValueError("Analytics source inventory changed")
            cache.save(saves)
        for row in batch:
            key=row[0]
            _apply(row,hits.get(key) or fresh.get(key) or ((None,)*4,False),fields,observations,highlights)
        telemetry["metadata_rows"] += len(batch)
        if telemetry["metadata_rows"] % 4096 == 0:
            progress("packet verification", telemetry["metadata_rows"])
    if cache.disabled:
        telemetry["mode"] = "degraded"
    return fields


def packets(base, db, observations, highlights, progress, telemetry, fallback):
    """Optional acceleration, never a replacement for current source authority."""
    from contextlib import ExitStack
    from importlib.metadata import version
    from .environment import VERSIONS
    telemetry.update(mode="source", hits=None, misses=None, payload_bytes=None, metadata_rows=None)
    if not (base is not None and getattr(db,"read_only",False) and getattr(db,"_snapshot",False)
            and getattr(db,"concurrent",False)):
        return fallback(db,observations,highlights,progress)
    with ExitStack() as stack:
        try:
            if version("duckdb") != VERSIONS["duckdb"]:
                raise ValueError("Unqualified analytics dependency")
            # The pinned native binding avoids the package-level default
            # connection and its hardware-sized thread pool under RLIMIT_AS.
            import _duckdb as duckdb
            cache = stack.enter_context(_open(base,db))
        except (ImportError, OSError, ValueError, RuntimeError) as exc:
            telemetry["fallback_reason"] = type(exc).__name__
            return fallback(db,observations,highlights,progress)
        except duckdb.Error as exc:
            telemetry["fallback_reason"] = type(exc).__name__
            return fallback(db,observations,highlights,progress)
        telemetry.update(mode="duckdb", hits=0, misses=0, payload_bytes=0, metadata_rows=0)
        if cache.empty():
            fields=_cold(db,cache,observations,highlights,progress,telemetry)
        else:
            fields=_project(db,cache,observations,highlights,progress,telemetry)
        if cache.disabled:
            telemetry["mode"]="degraded"
        return fields

def learning_batch(base, db, cursor, upper, limit):
    """Use an existing warm projection for one bounded native census step.

    Never build another projection in the director or wait for META's lock.
    All source metadata and missing payloads use the same MVCC snapshot.
    """
    from contextlib import ExitStack
    from importlib.metadata import version
    from .environment import VERSIONS
    if not (getattr(db,"read_only",False) and getattr(db,"concurrent",False)
            and (Path(base)/NAME/"packets.duckdb").is_file()):
        return
    db.execute("BEGIN")
    if not db._snapshot:
        return
    statement=_META.replace("SELECT t.id","SELECT t.rowid,t.id",1).replace(
        "WHERE t.state IN ('done','queued')","WHERE t.rowid>? AND t.rowid<=? ORDER BY t.rowid LIMIT ?")
    batch=[tuple(r) for r in db.stream(statement,(cursor,upper,limit),fetch_rows=128)]
    identities={r[1]:fp for r in batch if (fp:=_identity(r[1:])) is not None}
    with ExitStack() as stack:
        try:
            if version("duckdb")!=VERSIONS["duckdb"]:
                return
            import _duckdb as duckdb
            cache=stack.enter_context(_open(base,db,reader_only=True))
        except (ImportError,OSError,ValueError,RuntimeError):
            return
        except duckdb.Error:
            return
        hits=cache.lookup_points(identities)
    missing={r[1]:r[1:] for r in batch if r[7]=="done" and r[1] not in hits}
    fresh={}
    if missing:
        for key,raw in _raw(db,missing):
            if key not in missing or key in fresh:
                raise ValueError("Learning source inventory differs")
            fresh[key]=_summary(missing[key],raw)
        if fresh.keys()!=missing.keys():
            raise ValueError("Learning source inventory changed")
        # Opportunistically warm only the verified identities already read
        # on this snapshot. No second source scan; never wait behind META.
        entries=[(key,identities[key],summary) for key,summary in fresh.items() if key in identities][:64]
        if entries:
            try:
                with _open(base,db,wait_seconds=0) as writer:
                    writer.save(entries)
            except (OSError,ValueError,RuntimeError,duckdb.Error):
                pass
    return [(r[0],r[1],r[2],r[3],r[7],r[10],hits.get(r[1]) or fresh.get(r[1]),r[1] in hits)
            for r in batch]
