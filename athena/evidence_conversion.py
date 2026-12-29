"""Resumable qualified offline archive and mutation-bound update proofs.

PostgreSQL remains the live source of truth. This private compressed archive
is a rebuildable exact-byte copy, not a new operational ledger or approval.
A source mutation invalidates its proof in the very same database transaction.
Full doctor remains an independent source-byte scrub.
"""
from contextlib import closing, contextmanager
from hashlib import sha256
import hmac
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import time
import uuid
import zlib

from . import backend, doctor_verify as v, postgres_ledger as pg
from . import resilience, result_journal, storage_transition, workspace

KINDS = {"trials": ("trials", "id"), "receipts": ("receipt_objects", "key")}
MAX_PAYLOAD = 64 << 20
BATCH = 64
MAX_BATCH_BYTES = 16 << 20


def aux(schema):
    pg.schema_name(schema)
    return pg.quote(schema + "_archive")


def generation(db):
    """Only a complete, catalog-attested, enabled trigger set permits reuse."""
    scope = pg.schema_name(db.schema)
    guard, versions = db.raw.execute("SELECT to_regprocedure(%s),to_regclass(%s)",
        (db.schema+".athena_archive_guard()", db.schema+"_archive.versions")).fetchone()
    if guard is None and versions is None:
        return None
    if guard is None or versions is None:
        raise ValueError("Incomplete evidence mutation tracking")
    value = db.raw.execute("SELECT "+scope+".athena_archive_guard()").fetchone()[0]
    if not isinstance(value,str) or not re.fullmatch(r"[a-f0-9]{32}:[a-f0-9]{64}",value):
        raise ValueError("Invalid evidence tracking generation")
    epoch, digest = value.split(":")
    if pg.catalog_hash(db.raw,db.schema+"_archive") != digest:
        raise ValueError("Evidence mutation tracking catalog differs")
    if db.raw.execute("SHOW session_replication_role").fetchone()[0] != "origin":
        raise ValueError("Evidence tracking requires ordinary PostgreSQL trigger execution")
    return epoch


def install_tracking(db):
    """Caller holds exclusive authority; DDL + manifest change are atomic."""
    if not db.receipt_objects:
        raise ValueError("Activate native receipts before converting evidence")
    if generation(db):
        return
    scope = pg.schema_name(db.schema)
    target = aux(db.schema)
    with db.raw.transaction():
        db.raw.execute("SET LOCAL synchronous_commit=on")
        # A source table cannot be changed while the initial tracking boundary
        # is established. The authority's existing table inventory stays intact.
        db.raw.execute("CREATE SCHEMA "+target)
        db.raw.execute(f"""CREATE TABLE {target}.versions(
            kind text NOT NULL, identity text NOT NULL, stamp uuid NOT NULL,
            PRIMARY KEY(kind,identity))""")
        db.raw.execute(f"""CREATE FUNCTION {target}.protect_versions() RETURNS trigger
          LANGUAGE plpgsql SET search_path TO pg_catalog AS $$
          BEGIN
            IF TG_OP='TRUNCATE' OR pg_trigger_depth()<2 THEN
              RAISE EXCEPTION 'Evidence tracking rows are managed by source triggers';
            END IF;
            IF TG_OP='DELETE' THEN RETURN OLD; END IF;
            RETURN NEW;
          END $$""")
        db.raw.execute(f"""CREATE TRIGGER protect_versions BEFORE INSERT OR UPDATE OR DELETE
          ON {target}.versions FOR EACH ROW EXECUTE FUNCTION {target}.protect_versions()""")
        db.raw.execute(f"""CREATE TRIGGER protect_truncate BEFORE TRUNCATE
          ON {target}.versions FOR EACH STATEMENT EXECUTE FUNCTION {target}.protect_versions()""")
        for trigger in ("protect_versions","protect_truncate"):
            db.raw.execute(f"ALTER TABLE {target}.versions ENABLE ALWAYS TRIGGER {trigger}")
        for kind,(table,key) in KINDS.items():
            if kind=="receipts" and not db.receipt_objects:
                continue
            relation=scope+"."+pg.quote(table)
            fn=scope+".athena_archive_"+kind
            db.raw.execute(f"""CREATE FUNCTION {fn}() RETURNS trigger
              LANGUAGE plpgsql SET search_path TO pg_catalog AS $$
              BEGIN
                IF TG_OP='TRUNCATE' THEN
                  RAISE EXCEPTION 'Cannot truncate tracked evidence';
                END IF;
                IF TG_OP='DELETE' OR TG_OP='UPDATE' THEN
                  INSERT INTO {target}.versions VALUES ('{kind}',OLD.{key},gen_random_uuid())
                  ON CONFLICT(kind,identity) DO UPDATE SET stamp=EXCLUDED.stamp;
                END IF;
                IF TG_OP='INSERT' OR (TG_OP='UPDATE' AND NEW.{key} IS DISTINCT FROM OLD.{key}) THEN
                  INSERT INTO {target}.versions VALUES ('{kind}',NEW.{key},gen_random_uuid())
                  ON CONFLICT(kind,identity) DO UPDATE SET stamp=EXCLUDED.stamp;
                END IF;
                RETURN NULL;
              END $$""")
            db.raw.execute(f"""CREATE TRIGGER athena_archive_changes AFTER INSERT OR UPDATE OR DELETE
              ON {relation} FOR EACH ROW EXECUTE FUNCTION {fn}()""")
            db.raw.execute(f"""CREATE TRIGGER athena_archive_no_truncate BEFORE TRUNCATE
              ON {relation} FOR EACH STATEMENT EXECUTE FUNCTION {fn}()""")
            for trigger in ("athena_archive_changes","athena_archive_no_truncate"):
                db.raw.execute(f"ALTER TABLE {relation} ENABLE ALWAYS TRIGGER {trigger}")
        digest=pg.catalog_hash(db.raw,db.schema+"_archive")
        epoch=uuid.uuid4().hex
        db.raw.execute(f"""CREATE FUNCTION {scope}.athena_archive_guard() RETURNS text
          LANGUAGE sql IMMUTABLE SET search_path TO pg_catalog AS $$ SELECT '{epoch}:{digest}'::text $$""")
        catalog=pg.catalog_hash(db.raw,db.schema)
        changed=db.raw.execute("""UPDATE athena_native_manifest SET catalog_sha256=%s
             WHERE catalog_sha256=%s AND authority_id=%s AND source_sha256=%s""",
             (catalog,db.catalog_sha256,db.authority_id,db.source_sha256)).rowcount
        if changed!=1:
            raise ValueError("Native catalog changed during evidence tracking activation")


def hash_bytes(raw):
    return sha256(raw).hexdigest()


def archive_contract(db,epoch):
    # Bind to validator semantics, actual authority, and an unrepeatable
    # tracking generation. Upgrading unrelated code does not discard progress.
    return hash_bytes(v.packed([db.schema,db.authority_id,db.source_sha256,epoch,v.contract(),"archive-v1"]))


@contextmanager
def archive(base,db,epoch):
    # Keep directory/lock/key handling identical to the existing proof cache.
    directory=Path(base)/"evidence-conversion-v1"
    directory.mkdir(mode=0o700,exist_ok=True)
    import fcntl, stat
    st=directory.lstat()
    if not stat.S_ISDIR(st.st_mode) or st.st_uid!=os.getuid() or st.st_mode&0o077:
        raise ValueError("Unsafe offline archive directory")
    lock=v._safe_fd(directory/"lock",os.O_CREAT|os.O_RDWR)
    try:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        path=directory/"key"
        try:
            fd=v._safe_fd(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY)
        except FileExistsError:
            with os.fdopen(v._safe_fd(path,os.O_RDONLY),"rb") as f:
                secret=f.read(33)
        else:
            secret=os.urandom(32)
            with os.fdopen(fd,"wb") as f:
                f.write(secret); f.flush(); os.fsync(f.fileno())
            result_journal.sync_directory(directory)
        if len(secret)!=32:
            raise ValueError("Invalid offline archive key")
        path=directory/"archive.db"
        os.close(v._safe_fd(path,os.O_CREAT|os.O_RDWR))
        for name in ("archive.db-journal","archive.db-wal","archive.db-shm"):
            p=directory/name
            if p.exists() or p.is_symlink():
                os.close(v._safe_fd(p,os.O_RDONLY))
        with closing(sqlite3.connect(path,timeout=1)) as conn:
            conn.execute("PRAGMA journal_mode=DELETE")
            conn.execute("PRAGMA synchronous=FULL")
            conn.executescript("""CREATE TABLE IF NOT EXISTS objects(
                digest TEXT PRIMARY KEY, raw_bytes INTEGER NOT NULL, data BLOB NOT NULL);
                CREATE TABLE IF NOT EXISTS entries(
                sequence INTEGER PRIMARY KEY AUTOINCREMENT,authority TEXT NOT NULL,kind TEXT NOT NULL,identity TEXT NOT NULL,
                metadata TEXT NOT NULL,stamp TEXT NOT NULL, content TEXT NOT NULL,
                object TEXT NOT NULL, header TEXT NOT NULL, mac TEXT NOT NULL,
                UNIQUE(authority,kind,identity,stamp));
                CREATE TABLE IF NOT EXISTS seals(authority TEXT PRIMARY KEY,highwater INTEGER NOT NULL,
                    inventory TEXT NOT NULL,mac TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS conversions(authority TEXT PRIMARY KEY);""")
            yield Archive(conn,secret,archive_contract(db,epoch),directory)
            result_journal.sync_directory(directory)
    finally:
        os.close(lock)


class Archive:
    def __init__(self,db,secret,authority,directory):
        self.db,self.secret,self.authority,self.directory=db,secret,authority,directory

    def mac(self,*parts):
        return hmac.digest(self.secret,v.packed([self.authority,*parts]),"sha256").hex()

    def seal_record(self):
        row=self.db.execute("SELECT highwater,inventory,mac FROM seals WHERE authority=?",(self.authority,)).fetchone()
        if row and not hmac.compare_digest(row[2],self.mac("complete",row[0],row[1])):
            raise ValueError("Archive seal authentication failed")
        return row

    def highwater(self):
        return self.db.execute("SELECT coalesce(max(sequence),0) FROM entries WHERE authority=?",
                               (self.authority,)).fetchone()[0]

    def inventory(self,highwater):
        digest=sha256()
        for row in self.db.execute("""SELECT sequence,kind,identity,stamp,mac FROM entries
                 WHERE authority=? AND sequence<=? ORDER BY sequence""",(self.authority,highwater)):
            digest.update(v.packed(list(row)))
        return digest.hexdigest()

    def sealed(self):
        row=self.seal_record()
        if row and self.inventory(row[0])!=row[1]:
            raise ValueError("Archive inventory differs from the authenticated seal")
        return bool(row)

    def converting(self):
        return bool(self.db.execute("SELECT 1 FROM conversions WHERE authority=?",(self.authority,)).fetchone())

    def mark_conversion(self):
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO conversions VALUES(?)",(self.authority,))

    def seal(self):
        prior=self.seal_record()
        # Only append authenticated entry metadata to the inventory, including
        # checkpoints left by a previous interrupted incremental verification.
        for row in self.db.execute("""SELECT kind,identity,metadata,stamp,content,object,header,mac
                FROM entries WHERE authority=? AND sequence>?""",(self.authority,prior[0] if prior else 0)):
            if not hmac.compare_digest(row[-1],self.mac(*row[:-1])):
                raise ValueError("Unsealed archive entry authentication failed")
        highwater=self.highwater()
        inventory=self.inventory(highwater)
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO seals VALUES(?,?,?,?)",
                            (self.authority,highwater,inventory,self.mac("complete",highwater,inventory)))
            self.db.execute("DELETE FROM conversions WHERE authority=?",(self.authority,))

    def hit(self,kind,identity,metadata,stamp,*,restore=False):
        row=self.db.execute("""SELECT metadata,stamp,content,object,header,mac FROM entries
             WHERE authority=? AND kind=? AND identity=? AND stamp=?""",(self.authority,kind,identity,stamp)).fetchone()
        if not row:
            return False
        if tuple(row[:2])!=(metadata,stamp) or not hmac.compare_digest(row[-1],self.mac(kind,identity,*row[:-1])):
            raise ValueError("Archive entry authentication or tracked source identity differs")
        if restore:
            self.restore(kind,identity,*row)
        return True

    def put_object(self,raw):
        key=hash_bytes(raw)
        if not self.db.execute("SELECT 1 FROM objects WHERE digest=?",(key,)).fetchone():
            # Do not consume the director's durable publication reserve.
            if shutil.disk_usage(self.directory).free < result_journal.RESERVE + 2*len(raw) + MAX_BATCH_BYTES:
                raise ValueError("Insufficient free space for archive conversion; research publication reserve protected")
            compressed=zlib.compress(raw,1)
            self.db.execute("INSERT INTO objects VALUES(?,?,?)",(key,len(raw),compressed))
        return key

    def get_object(self,key):
        row=self.db.execute("SELECT raw_bytes,data FROM objects WHERE digest=? AND length(data)<=?",(key,MAX_PAYLOAD+(1<<20))).fetchone()
        if not row or not 0 < row[0] <= MAX_PAYLOAD:
            raise ValueError("Missing or oversized archive object")
        dec=zlib.decompressobj()
        raw=dec.decompress(row[1],row[0]+1)
        if len(raw)!=row[0] or not dec.eof or dec.unused_data or dec.unconsumed_tail or hash_bytes(raw)!=key:
            raise ValueError("Corrupt archive object")
        return raw

    def save(self,kind,identity,metadata,stamp,raw):
        # Verify before publishing any proof. Factor canonical direct receipt
        # payloads only when exact reconstruction is possible.
        original=raw.encode("utf8")
        body=original
        if not 0<len(body)<=MAX_PAYLOAD:
            raise ValueError("Unsupported offline evidence object size")
        fields=json.loads(metadata)
        header=""
        if kind=="trials":
            v.verify_trial(identity,*fields[:2],raw,fields[2])
        else:
            v.verify_receipt(identity,fields[0],raw)
            # The envelope is already canonically validated. Parse it once,
            # factor its result, and require exact-byte reconstruction below.
            envelope=json.loads(body)
            if "result" in envelope["body"]:
                body=result_journal.encode(envelope["body"].pop("result"))
                header=result_journal.encode([envelope,hash_bytes(body)]).decode("ascii")
        content=hash_bytes(original)
        obj=self.put_object(body)
        values=(metadata,stamp,content,obj,header)
        mac=self.mac(kind,identity,*values)
        if self.restore(kind,identity,*values,mac,validate=False)!=original:
            raise ValueError("Archive compression or factoring round trip differs")
        self.db.execute("""INSERT INTO entries(authority,kind,identity,metadata,stamp,content,object,header,mac)
          VALUES(?,?,?,?,?,?,?,?,?)""",
          (self.authority,kind,identity,*values,mac))

    def restore(self,kind,identity,metadata,stamp,content,obj,header,mac,*,validate=True):
        if not hmac.compare_digest(mac,self.mac(kind,identity,metadata,stamp,content,obj,header)):
            raise ValueError("Archive entry authentication failed")
        raw=self.get_object(obj)
        if header:
            envelope,reference=json.loads(header)
            if reference!=obj:
                raise ValueError("Archive payload reference differs")
            envelope["body"]["result"]=json.loads(raw)
            raw=result_journal.encode(envelope)
        if hash_bytes(raw)!=content:
            raise ValueError("Archived evidence exact-byte reconstruction differs")
        if validate:
            fields=json.loads(metadata)
            if kind=="trials":
                v.verify_trial(identity,*fields[:2],raw.decode("utf8"),fields[2])
            else:
                v.verify_receipt(identity,fields[0],raw.decode("utf8"))
        return raw

    def audit(self):
        if not self.sealed() or self.converting() or self.highwater()!=self.seal_record()[0]:
            raise ValueError("Archive inventory not fully sealed; resume offline conversion")
        count=0
        for row in self.db.execute("""SELECT kind,identity,metadata,stamp,content,object,header,mac
                FROM entries WHERE authority=?""",(self.authority,)):
            self.restore(*row)
            count+=1
        return count


def scan(db,a,kind,*,cold=False,conversion=False):
    target=aux(db.schema)
    if kind=="trials":
        query=f"""SELECT t.id,t.lab,t.number,t.digest,coalesce(v.stamp::text,'pristine')
            {{payload}} FROM trials t LEFT JOIN {target}.versions v ON v.kind='trials' AND v.identity=t.id
            WHERE t.state='done'"""
        payload=f",CASE WHEN octet_length(t.result)<={MAX_PAYLOAD} THEN t.result END"
        total=db.execute("SELECT count(*) FROM trials WHERE state='done'").fetchone()[0]
    else:
        query=f"""SELECT r.key,r.sha256,p.sha256,e.key,coalesce(v.stamp::text,'pristine')
            {{payload}} FROM receipt_objects r LEFT JOIN projected_receipts p ON p.key=r.key
            LEFT JOIN evidence_objects e ON e.key=r.key LEFT JOIN {target}.versions v
            ON v.kind='receipts' AND v.identity=r.key"""
        payload=f",CASE WHEN octet_length(r.record)<={result_journal.MAX_RECORD} THEN r.record END"
        total=db.execute("SELECT count(*) FROM receipt_objects").fetchone()[0]
    progress=v.Progress("Offline archive "+kind,total)
    unique=0
    pending=[]
    volume=0
    # Do not hold one unbounded write transaction. Each committed batch is
    # resumable; cancellation affects at most the in-flight bounded batch.
    def flush():
        nonlocal volume
        with a.db:
            if not cold and pending:
                column="result" if kind=="trials" else "record"
                limit=MAX_PAYLOAD if kind=="trials" else result_journal.MAX_RECORD
                table,key=KINDS[kind]
            for identity,meta,stamp,body in pending:
                if cold:
                    raw=body
                else:
                    row=db.execute(f"SELECT CASE WHEN octet_length({column})<={limit} THEN {column} END FROM {table} WHERE {key}=?",(identity,)).fetchone()
                    raw=row[0] if row else None
                if not isinstance(raw,str) or not raw:
                    raise ValueError("Missing or oversized source evidence")
                a.save(kind,identity,meta,stamp,raw)
                progress.advance(payload_bytes=len(raw.encode("utf8")))
        pending.clear()
        volume=0
    # A bounded named cursor keeps payload transport streaming even during
    # the initial conversion. Resume/release checks fetch only cache misses.
    for row in db.stream(query.format(payload=payload if cold else ""),fetch_rows=4 if cold else 128):
        parts=tuple(row)
        identity=parts[0]
        stamp=parts[-2] if cold else parts[-1]
        body=parts[-1] if cold else None
        if kind=="trials":
            meta=v.packed(list(parts[1:4])).decode("ascii")
        else:
            checksum,ack,duplicate=parts[1:4]
            if ack is not None and ack!=checksum:
                raise ValueError("Direct receipt acknowledgement differs")
            unique+=duplicate is None
            meta=v.packed([checksum]).decode("ascii")
        if kind=="trials":
            unique+=1
        if not cold and a.hit(kind,identity,meta,stamp,restore=conversion):
            progress.advance(reused=1)
            continue
        if cold:
            if not isinstance(body,str) or not body:
                raise ValueError("Missing or oversized source evidence")
            volume+=len(body.encode("utf8"))
        pending.append((identity,meta,stamp,body))
        if len(pending)>=(BATCH if cold else 4) or volume>=MAX_BATCH_BYTES:
            flush()
    flush()
    progress.emit()
    if progress.count!=total:
        raise ValueError("Offline archive inventory changed")
    return unique,progress.reused


def qualify(base,db,*,conversion=False,audit=False):
    epoch=generation(db)
    if not epoch:
        return None
    with archive(base,db,epoch) as a:
        sealed=a.sealed()
        if not conversion and (not sealed or a.converting()):
            raise ValueError("Offline evidence conversion incomplete; resume guarded conversion before updating")
        if conversion:
            a.mark_conversion()
        def cold(kind):
            return not a.db.execute("SELECT 1 FROM entries WHERE authority=? AND kind=? LIMIT 1",(a.authority,kind)).fetchone()
        trials,t_hits=scan(db,a,"trials",cold=cold("trials"),conversion=conversion)
        receipts,r_hits=scan(db,a,"receipts",cold=cold("receipts"),conversion=conversion) if db.receipt_objects else (0,0)
        a.seal()
        if audit:
            v.report(f"Reconstructing and checking {trials:,} trial records and archived receipts")
            a.audit()
        return trials,receipts,t_hits+r_hits


def convert(base):
    """Exclusive, additive, resumable conversion; no source payload removed."""
    base=Path(base)
    backend.driver(base)
    with (workspace.exclusive(base,"updater"),workspace.exclusive(base,"dashboard"),
          workspace.exclusive(base),backend.transition(base),
          resilience.admission(base/"control-admission.lock",priority=True,deadline=time.monotonic()+20)):
        cfg=backend.configuration(base)
        if cfg["backend"]!="postgresql" or cfg.get("phase","active")!="active":
            raise ValueError("Offline archive requires active PostgreSQL authority")
        def connect():
            return pg.Session(cfg["dsn"],cfg["schema"],concurrent=True,base=base)
        with closing(connect()) as db:
            db.own_director()
            db.own_authority(cfg["authority_id"],exclusive=True)
            if db.source_sha256!=cfg["source_sha256"]:
                raise ValueError("Wrong PostgreSQL authority")
            storage_transition.assert_drained(db)
            journal=result_journal.open_existing(base)
            if journal is not None and any(journal.pending()):
                raise ValueError("Pending durable fallback journal")
            install_tracking(db)
            # New session is unnecessary: catalog fingerprint is refreshed
            # before reading the immutable snapshot under the authority lock.
            db.catalog_sha256=db.raw.execute("SELECT catalog_sha256 FROM athena_native_manifest").fetchone()[0]
            db.verify_contract()
            v.report("Offline conversion: sealed PostgreSQL tracking boundary; source retained")
            db.execute("BEGIN")
            evidence,receipts,reused=qualify(base,db,conversion=True)
            return dict(evidence=evidence,receipts=receipts,resumed_proofs=reused,
                        source_retained=True,archive="evidence-conversion-v1/archive.db")
