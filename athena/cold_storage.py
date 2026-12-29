"""Guarded PostgreSQL/Parquet evidence tier.

Preparation is additive and checkpointed per bounded COPY batch. No original
payload is replaced until an explicit offline reclamation, after authenticated
reference and immutable segment verification. A distinct native contract
prevents pre-Parquet runtimes from opening a compacted authority.
"""
from collections import OrderedDict
from contextlib import closing, contextmanager
from hashlib import sha256
import hmac
import json
import os
from pathlib import Path
import re
import shutil
import stat
import threading
import time

from . import backend, doctor_verify as v, evidence_conversion as tracking
from . import postgres_ledger as pg, resilience, result_journal as journal
from . import storage_transition, workspace, operation_telemetry as telemetry, archive_publication as publication

PREFIX = "!ATHENA-PARQUET-v1:"
FIELDS = ("question", "outcome", "finding", "boundary", "transfer", "decision", "input_sha256")
ARRAYS = ("decreases", "measurements")
SPECS = {"trials": ("trials", "id", "result"), "receipts": ("receipt_objects", "key", "record")}
NAME = "parquet-evidence-v1"
MAX_BYTES = 64 << 20
CHUNK_BYTES = 16 << 20
BATCH = 512
# The two-segment cache is bounded by segment logical bytes, not row counts.
CACHE_BYTES = 32 << 20
POINTER_BYTES = 32 << 10
_CACHE = OrderedDict()
_CACHE_LOCK = threading.RLock()
_CACHE_SIZE = 0
HEX = re.compile(r"[0-9a-f]{64}")


def digest(raw):
    return sha256(raw).hexdigest()


def aux(schema):
    pg.schema_name(schema)
    return pg.quote(schema+"_cold")


def catalog_identity(db):
    scope = pg.schema_name(db.schema)
    guard, table = db.raw.execute("SELECT to_regprocedure(%s),to_regclass(%s)",
        (db.schema+".athena_cold_guard()", db.schema+"_cold.refs")).fetchone()
    if guard is None and table is None:
        return False
    if guard is None or table is None:
        raise ValueError("Incomplete Parquet evidence catalog")
    expected = db.raw.execute("SELECT "+scope+".athena_cold_guard()").fetchone()[0]
    if not isinstance(expected,str) or not HEX.fullmatch(expected) or pg.catalog_hash(db.raw,db.schema+"_cold")!=expected:
        raise ValueError("Parquet evidence catalog differs from activation")
    return db.schema+"_cold",expected


def catalog(db):
    return bool(catalog_identity(db))


def _private_dir(path, *, create=False):
    if create:
        try:
            path.mkdir(mode=0o700)
        except FileExistsError:
            pass
        else:
            from .environment import clear_inherited_acl
            clear_inherited_acl(path)
            journal.sync_directory(path.parent)
    s=path.lstat()
    if not stat.S_ISDIR(s.st_mode) or s.st_uid!=os.getuid() or s.st_mode&0o077:
        raise ValueError("Unsafe Parquet evidence directory")
    return path


def root(base,identity,*,create=False):
    if not isinstance(identity,str) or not re.fullmatch(r"[a-f0-9]{32}",identity):
        raise ValueError("Invalid Parquet authority identity")
    return _private_dir(_private_dir(Path(base)/NAME,create=create)/identity,create=create)


def key_for(directory,*,create=False):
    path=directory/"key"
    if create:
        try:
            fd=v._safe_fd(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY)
        except FileExistsError:
            pass
        else:
            with os.fdopen(fd,"wb") as f:
                f.write(os.urandom(32)); f.flush(); os.fsync(f.fileno())
            journal.sync_directory(directory)
    with os.fdopen(v._safe_fd(path,os.O_RDONLY),"rb") as f:
        key=f.read(33)
    if len(key)!=32:
        raise ValueError("Invalid Parquet evidence key")
    return key


def duck(base):
    import _duckdb
    from .environment import VERSIONS,storage_site
    site=storage_site(Path(base))
    if (_duckdb.__version__!=VERSIONS["duckdb"] or
        (site is not None and Path(_duckdb.__file__).resolve().parent!=site.resolve())):
        raise ValueError("Unqualified Parquet dependency")
    return _duckdb.connect(":memory:",config={"threads":"1","memory_limit":"256MB",
        "autoinstall_known_extensions":"false","autoload_known_extensions":"false",
        "max_temp_directory_size":"0B","preserve_insertion_order":"false"})


def mac(key,authority,*parts):
    return hmac.digest(key,v.packed([authority,*parts]),"sha256").hex()


def pointer_text(key,authority,fields):
    text=PREFIX+v.packed([fields,mac(key,authority,"pointer",fields)]).decode("ascii")
    if len(text)>POINTER_BYTES:
        raise ValueError("Oversized Parquet reference metadata")
    return text


def decode_pointer(key,authority,text):
    if not isinstance(text,str) or len(text.encode("utf8"))>POINTER_BYTES or not text.startswith(PREFIX):
        raise ValueError("Not an archived evidence reference")
    fields,signature=json.loads(text[len(PREFIX):])
    if (not isinstance(fields,dict) or not isinstance(signature,str)
            or not hmac.compare_digest(signature,mac(key,authority,"pointer",fields))
            or set(fields)!={"kind","id","meta","file","object","sha","bytes","chars","projection","lengths","header","validator","compact"}
            or type(fields["compact"]) is not bool or fields["kind"] not in SPECS or not isinstance(fields["id"],str)
            or not all(isinstance(fields[k],str) and HEX.fullmatch(fields[k]) for k in ("file","object","sha"))
            or type(fields["bytes"]) is not int or not 0<fields["bytes"]<=MAX_BYTES
            or type(fields["chars"]) is not int or not 0<fields["chars"]<=fields["bytes"]):
        raise ValueError("Parquet evidence reference authentication differs")
    return fields


def projection(raw):
    doc=json.loads(raw)
    if not isinstance(doc,dict):
        raise ValueError("Invalid trial result object")
    values={k:doc[k] for k in FIELDS if k in doc}
    lengths={k:len(doc[k]) if isinstance(doc[k],list) else None for k in ARRAYS if k in doc}
    return values,lengths


def make_record(kind,identity,meta,raw):
    original=raw.encode("utf8")
    if not 0<len(original)<=MAX_BYTES:
        raise ValueError("Oversized Parquet evidence")
    values,lengths={},{}
    header=""
    body=original
    if kind=="trials":
        v.verify_trial(identity,*meta[:2],raw,meta[2])
        values,lengths=projection(raw)
    else:
        v.verify_receipt(identity,meta[0],raw)
        envelope=json.loads(raw)
        if "result" in envelope["body"]:
            body=journal.encode(envelope["body"].pop("result"))
            header=journal.encode(envelope).decode("ascii")
            envelope["body"]["result"]=json.loads(body)
            if journal.encode(envelope)!=original:
                raise ValueError("Receipt factoring is not byte exact")
    compact=True
    if len(v.packed([values,lengths]))>POINTER_BYTES//4:
        # Oversized projections remain hot. Archive the exact bytes without
        # embedding a second copy in the metadata scan.
        values,lengths,compact={}, {},False
    if len(header)>POINTER_BYTES//4:
        body,header=original,""
    fields=dict(kind=kind,id=identity,meta=meta,object=digest(body),sha=digest(original),compact=compact,
                bytes=len(original),chars=len(raw),projection=values,lengths=lengths,header=header)
    return fields,body


def reconstruct(fields,body):
    if digest(body)!=fields["object"]:
        raise ValueError("Parquet object digest differs")
    if fields["header"]:
        envelope=json.loads(fields["header"])
        envelope["body"]["result"]=json.loads(body)
        body=journal.encode(envelope)
    if len(body)!=fields["bytes"] or digest(body)!=fields["sha"]:
        raise ValueError("Parquet evidence reconstruction differs")
    text=body.decode("utf8")
    if len(text)!=fields["chars"]:
        raise ValueError("Parquet evidence character count differs")
    return text


class Reader:
    """Lazily decode only referenced Parquet segments, never source SQL JSON."""
    def __init__(self,base,db,*,create=False,offline=False):
        self.base,self.db=Path(base),db
        self.directory=root(base,db.authority_id,create=create)
        self.key=key_for(self.directory,create=create)
        self.validator=v.contract()
        self.connection=None
        self.inventory=None
        self.offline=offline
        self.pending=None

    def close(self):
        if self.connection is not None:
            self.connection.close()
            self.connection=None

    def conn(self):
        if self.connection is None:
            self.connection=duck(self.base)
        return self.connection

    def manifests(self,*,refresh=False):
        if self.inventory is None or refresh:
            self.inventory={r[0]:tuple(r[1:]) for r in self.db.raw.execute(
                "SELECT sha,bytes,objects,logical_bytes FROM "+aux(self.db.schema)+".segments")}
        return self.inventory

    def check_file(self,file,*,hash_file=False):
        if not isinstance(file,str) or not HEX.fullmatch(file):
            raise ValueError("Invalid Parquet segment identity")
        info=self.manifests().get(file)
        if info is None:
            raise ValueError("Unregistered Parquet segment")
        path=self.pending.path(file) if self.pending is not None else self.directory/(file+".parquet")
        with os.fdopen(v._safe_fd(path,os.O_RDONLY),"rb") as f:
            if os.fstat(f.fileno()).st_size!=info[0]:
                raise ValueError("Parquet segment size differs")
            if hash_file and __import__("hashlib").file_digest(f,"sha256").hexdigest()!=file:
                raise ValueError("Parquet segment hash differs")
        return path,info

    def check_inventory(self,*,full=False):
        self.manifests(refresh=True)
        for file in self.inventory:
            self.check_file(file,hash_file=full)
        return len(self.inventory)

    def read(self,text):
        f=decode_pointer(self.key,self.db.authority_id,text)
        return reconstruct(f,self._object(f))

    def _object(self,f):
        """Resolve already authenticated/internal fields; verify segment and object bytes."""
        global _CACHE_SIZE
        file=f["file"]
        info=self.manifests().get(file)
        if info is None:
            raise ValueError("Unregistered Parquet segment")
        path=self.pending.path(file) if self.pending is not None else self.directory/(file+".parquet")
        st=path.lstat()
        if (not stat.S_ISREG(st.st_mode) or st.st_uid!=os.getuid() or st.st_nlink!=1
                or st.st_mode&0o077 or st.st_size!=info[0]):
            raise ValueError("Unsafe or changed Parquet segment")
        identity=(str(path),st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns)
        # All ledger sessions in one process share the same bounded cache.
        # Serialize cache misses, avoiding a DuckDB connection per scheduler lane.
        with _CACHE_LOCK:
            if identity not in _CACHE:
                self.check_file(file,hash_file=True)
                if not (0<info[2]<=MAX_BYTES+CHUNK_BYTES and 0<info[1]<=BATCH and info[0]>0):
                    raise ValueError("Oversized Parquet segment")
                if self.offline:
                    rows=self.conn().execute("SELECT digest,payload FROM read_parquet(?)",[str(path)]).fetchall()
                else:
                    with closing(duck(self.base)) as conn:
                        rows=conn.execute("SELECT digest,payload FROM read_parquet(?)",[str(path)]).fetchall()
                values=dict(rows)
                actual=sum(len(b) for b in values.values())
                if len(rows)!=len(values) or len(values)!=info[1] or actual!=info[2]:
                    raise ValueError("Parquet segment inventory differs")
                for key,payload in values.items():
                    if digest(payload)!=key:
                        raise ValueError("Parquet segment object differs")
                while _CACHE and _CACHE_SIZE+actual>CACHE_BYTES:
                    _,(_,size)=_CACHE.popitem(last=False); _CACHE_SIZE-=size
                if actual<=CACHE_BYTES:
                    _CACHE[identity]=(values,actual); _CACHE_SIZE+=actual
                else:
                    obj=values.get(f["object"])
                    if obj is None: raise ValueError("Missing Parquet evidence object")
                    return obj
            _CACHE.move_to_end(identity)
            obj=_CACHE[identity][0].get(f["object"])
            if obj is None:
                raise ValueError("Missing Parquet evidence object")
            return obj


def _write_segment(reader,objects,operation=None,*,pending=None):
    mark=operation.mark if operation else lambda name: None
    if pending is None:
        with publication.Publication(reader.directory) as single:
            segment=_write_segment(reader,objects,operation,pending=single)
            single.flush(operation)
            return segment
    mark("compression")
    if not objects:
        raise ValueError("Empty Parquet segment")
    logical=sum(len(b) for b in objects.values())
    if logical>MAX_BYTES+CHUNK_BYTES:
        raise ValueError("Oversized Parquet segment")
    if shutil.disk_usage(reader.directory).free < journal.RESERVE+logical*2+CHUNK_BYTES:
        raise ValueError("Insufficient free space for durable Parquet segment")
    conn=reader.conn()
    path=pending.stage()
    conn.execute("CREATE OR REPLACE TEMP TABLE packet_objects(digest VARCHAR,payload BLOB)")
    conn.execute("INSERT INTO packet_objects SELECT unnest(?),unnest(?)",
                 [list(objects),list(objects.values())])
    conn.execute("COPY packet_objects TO ? (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 2048)",[str(path)])
    conn.execute("DROP TABLE packet_objects")
    mark("readback")
    os.chmod(path,0o600)
    with path.open("rb") as stream:
        file=__import__("hashlib").file_digest(stream,"sha256").hexdigest()
        size=os.fstat(stream.fileno()).st_size
    if dict(conn.execute("SELECT digest,payload FROM read_parquet(?)",[str(path)]).fetchall())!=objects:
        raise ValueError("Parquet segment readback differs")
    target=reader.directory/(file+".parquet")
    # An interrupted prior group may have left an exact durable final file.
    # Verify and resync that actual inode, never assume it is trustworthy.
    try:
        info=target.lstat()
    except FileNotFoundError:
        pass
    else:
        if file not in reader.manifests():
            if info.st_nlink==2:
                publication.recover_staged_link(reader.directory,target,size,file)
            publication.clear_empty_staging(reader.directory)
        with os.fdopen(v._safe_fd(target,os.O_RDONLY),"rb") as f:
            if os.fstat(f.fileno()).st_size!=size or __import__("hashlib").file_digest(f,"sha256").hexdigest()!=file:
                raise ValueError("Conflicting Parquet segment")
        path=target
    pending.add(file,size,path)
    return file,size,len(objects),logical


def install_catalog(db):
    if catalog(db):
        return
    scope=pg.schema_name(db.schema); target=aux(db.schema)
    with db.raw.transaction():
        db.raw.execute("SET LOCAL synchronous_commit=on")
        db.raw.execute("CREATE SCHEMA "+target)
        db.raw.execute(f"""CREATE TABLE {target}.segments(sha text PRIMARY KEY,bytes bigint NOT NULL,
            objects bigint NOT NULL,logical_bytes bigint NOT NULL)""")
        db.raw.execute(f"""CREATE TABLE {target}.objects(digest text PRIMARY KEY,
            file text NOT NULL REFERENCES {target}.segments(sha),bytes bigint NOT NULL)""")
        db.raw.execute(f"""CREATE TABLE {target}.refs(kind text NOT NULL,identity text NOT NULL,
            stamp text NOT NULL,metadata text NOT NULL,pointer text NOT NULL,
            raw_bytes bigint NOT NULL,mac text NOT NULL,PRIMARY KEY(kind,identity,stamp))""")
        db.raw.execute(f"""CREATE FUNCTION {target}.immutable() RETURNS trigger
          LANGUAGE plpgsql SET search_path TO pg_catalog AS $$ BEGIN
          RAISE EXCEPTION 'Parquet evidence registry is append-only'; END $$""")
        for table in ("segments","objects","refs"):
            db.raw.execute(f"""CREATE TRIGGER immutable_rows BEFORE UPDATE OR DELETE ON {target}.{table}
                  FOR EACH ROW EXECUTE FUNCTION {target}.immutable()""")
            db.raw.execute(f"""CREATE TRIGGER immutable_truncate BEFORE TRUNCATE ON {target}.{table}
                  FOR EACH STATEMENT EXECUTE FUNCTION {target}.immutable()""")
            for trigger in ("immutable_rows","immutable_truncate"):
                db.raw.execute(f"ALTER TABLE {target}.{table} ENABLE ALWAYS TRIGGER {trigger}")
        # Protected compact references may only be introduced by the drained
        # transactional storage operation, never by ordinary research writes.
        for kind,(table,idcol,column) in SPECS.items():
            relation=scope+"."+pg.quote(table)
            identity_changes=("NEW.id IS DISTINCT FROM OLD.id OR NEW.lab IS DISTINCT FROM OLD.lab OR "
                "NEW.number IS DISTINCT FROM OLD.number OR NEW.digest IS DISTINCT FROM OLD.digest OR "
                "NEW.state IS DISTINCT FROM OLD.state" if kind=="trials" else
                "NEW.key IS DISTINCT FROM OLD.key OR NEW.sha256 IS DISTINCT FROM OLD.sha256")
            fn=scope+".athena_cold_"+kind
            db.raw.execute(f"""CREATE FUNCTION {fn}() RETURNS trigger
              LANGUAGE plpgsql SET search_path TO pg_catalog AS $$ BEGIN
              IF starts_with(NEW.{column},'{PREFIX}') THEN
                IF TG_OP='INSERT' THEN RAISE EXCEPTION 'Unapproved cold reference'; END IF;
                IF NEW.{column} IS DISTINCT FROM OLD.{column} OR {identity_changes}
                  THEN RAISE EXCEPTION 'Unapproved cold evidence identity change'; END IF;
              END IF; RETURN NEW; END $$""")
            db.raw.execute(f"""CREATE TRIGGER athena_cold_protect BEFORE INSERT OR UPDATE ON {relation}
                FOR EACH ROW EXECUTE FUNCTION {fn}()""")
            db.raw.execute(f"ALTER TABLE {relation} ENABLE ALWAYS TRIGGER athena_cold_protect")
        # SQL projections use a non-JSON reserved prefix: unadapted raw JSON
        # casts fail loudly rather than silently returning missing fields.
        offset=len(PREFIX)+1
        db.raw.execute(f"""CREATE FUNCTION {scope}.athena_cold_json(value text) RETURNS jsonb
          LANGUAGE sql IMMUTABLE SET search_path TO pg_catalog AS $$ SELECT CASE
          WHEN starts_with(value,'{PREFIX}') THEN substring(value from {offset})::jsonb->0->'projection'
          ELSE value::jsonb END $$""")
        db.raw.execute(f"""CREATE FUNCTION {scope}.athena_cold_length(value text) RETURNS bigint
          LANGUAGE sql IMMUTABLE SET search_path TO pg_catalog AS $$ SELECT CASE
          WHEN starts_with(value,'{PREFIX}') THEN (substring(value from {offset})::jsonb->0->>'chars')::bigint
          ELSE length(value)::bigint END $$""")
        db.raw.execute(f"""CREATE FUNCTION {scope}.athena_cold_array(value text,field text) RETURNS bigint
          LANGUAGE sql IMMUTABLE SET search_path TO pg_catalog AS $$ SELECT CASE
          WHEN starts_with(value,'{PREFIX}') THEN (substring(value from {offset})::jsonb->0->'lengths'->>field)::bigint
          ELSE jsonb_array_length(value::jsonb->field)::bigint END $$""")
        db.raw.execute(f"""CREATE FUNCTION {scope}.athena_cold_valid(value text) RETURNS boolean
          LANGUAGE sql IMMUTABLE SET search_path TO {scope},pg_catalog AS $$ SELECT CASE
          WHEN starts_with(value,'{PREFIX}') THEN true ELSE athena_json_valid(value) END $$""")
        value=pg.catalog_hash(db.raw,db.schema+"_cold")
        db.raw.execute(f"""CREATE FUNCTION {scope}.athena_cold_guard() RETURNS text
           LANGUAGE sql IMMUTABLE SET search_path TO pg_catalog AS $$ SELECT '{value}'::text $$""")
        _manifest(db,db.contract_sha256)


def _manifest(db,contract):
    fingerprint=pg.catalog_hash(db.raw,db.schema)
    changed=db.raw.execute("""UPDATE athena_native_manifest SET contract_sha256=%s,catalog_sha256=%s
          WHERE authority_id=%s AND source_sha256=%s AND catalog_sha256=%s""",
          (contract,fingerprint,db.authority_id,db.source_sha256,db.catalog_sha256)).rowcount
    if changed!=1:
        raise ValueError("Native catalog changed during Parquet transition")


def _refresh(db):
    db.contract_sha256,db.catalog_sha256=db.raw.execute(
        "SELECT contract_sha256,catalog_sha256 FROM athena_native_manifest").fetchone()
    db.verify_contract()


def _queries(db,kind):
    target=aux(db.schema); versions=tracking.aux(db.schema)+".versions"
    table,idcol,column=SPECS[kind]
    if kind=="trials":
        select="t.rowid,t.id,t.lab,t.number,t.digest"
        filter="t.state='done'"
    else:
        select="t.rowid,t.key,t.sha256,p.sha256,e.key"
        filter="true"
    # Bound the indexed source window *before* joining growing registries.
    # OFFSET 0 preserves parameterised primary-key probes, rather than a
    # repeated hash/merge scan of the entire archive on each page.
    pointer=(f"CASE WHEN substring(t.{column} from 1 for {len(PREFIX)})='{PREFIX}' THEN t.{column} END"
             if db.cold_payloads else "NULL::text")
    source_select=select if kind=="trials" else "t.rowid,t.key,t.sha256"
    source=(f"SELECT {source_select},octet_length(t.{column}) AS raw_size,"
            f"{pointer} AS cold_pointer,pg_column_size(t.{column}) AS stored_size "
            f"FROM {table} t WHERE {filter} AND t.rowid>%s ORDER BY t.rowid LIMIT %s")
    join=(" LEFT JOIN LATERAL (SELECT sha256 FROM projected_receipts WHERE key=t.key OFFSET 0) p ON true"
          " LEFT JOIN LATERAL (SELECT key FROM evidence_objects WHERE key=t.key OFFSET 0) e ON true"
          if kind=="receipts" else "")
    join+=f" LEFT JOIN LATERAL (SELECT stamp FROM {versions} WHERE kind='{kind}' AND identity=t.{idcol} OFFSET 0) v ON true"
    join+=f""" LEFT JOIN LATERAL (SELECT metadata,pointer,raw_bytes,mac FROM {target}.refs
        WHERE kind='{kind}' AND identity=t.{idcol} AND stamp=coalesce(v.stamp::text,'pristine') OFFSET 0) r ON true"""
    sql=(f"WITH source_window AS MATERIALIZED ({source}) SELECT {select},coalesce(v.stamp::text,'pristine'),"
         "t.raw_size,t.cold_pointer,r.metadata,r.pointer,r.raw_bytes,r.mac,t.stored_size "
         "FROM source_window t"+join+" ORDER BY t.rowid")
    return sql


def _metadata(kind,row):
    _,identity,a,b,c,stamp,size,pointer,meta,ref,n,signature,_=row
    if kind=="trials":
        fields=[a,b,c]
    else:
        if b is not None and b!=a:
            raise ValueError("Direct receipt acknowledgement differs")
        fields=[a]
    return identity,fields,stamp,size,pointer,meta,ref,n,signature


def _ref(reader,kind,row):
    identity,fields,stamp,size,pointer,meta,ref,n,signature=_metadata(kind,row)
    if pointer is not None:
        f=decode_pointer(reader.key,reader.db.authority_id,pointer)
        if f["kind"]!=kind or f["id"]!=identity or f["meta"]!=fields or f["file"] not in reader.manifests():
            raise ValueError("Cold evidence identity or inventory differs")
        return pointer
    if ref is None:
        return None
    packed=v.packed(fields).decode("ascii")
    if (meta!=packed or n!=size or not isinstance(signature,str)
        or not hmac.compare_digest(signature,mac(reader.key,reader.db.authority_id,"ref",kind,identity,stamp,meta,ref,n))):
        raise ValueError("Prepared Parquet evidence proof differs")
    f=decode_pointer(reader.key,reader.db.authority_id,ref)
    if f["kind"]!=kind or f["id"]!=identity or f["meta"]!=fields or f["bytes"]!=size or f["file"] not in reader.manifests():
        raise ValueError("Prepared Parquet reference differs")
    return ref


def _copy_payloads(db,kind,rows):
    table,_,column=SPECS[kind]
    ids=[r[0] for r in rows]
    # COPY streams server-side rows without small named-cursor FETCH round
    # trips. The metadata plan bounds both total bytes and single-row size.
    with db.raw.cursor() as cur:
        with cur.copy(f"COPY (SELECT rowid,{column} FROM {table} WHERE rowid=ANY(%s) ORDER BY rowid) TO STDOUT (FORMAT BINARY)",(ids,)) as cp:
            cp.set_types(["int8","text"])
            for rowid,raw in cp.rows():
                yield rowid,raw


def _prepare_window(db,reader,kind,rows,last,controller,pending,operation):
    """Validate and stage a bounded source window inside the private transaction."""
    mark=operation.mark if operation else lambda name: None
    target=aux(db.schema)
    mark("reference verification")
    selected=[]; volume=0; advance=0
    for row in rows:
        ref=_ref(reader,kind,row)
        if ref is not None:
            f=decode_pointer(reader.key,db.authority_id,ref)
            if f["validator"]!=reader.validator:
                make_record(kind,f["id"],f["meta"],reader.read(ref))
            advance+=1; last=row[0]
            continue
        n=row[6]
        limit=MAX_BYTES if kind=="trials" else journal.MAX_RECORD
        if type(n) is not int or not 0<n<=limit:
            raise ValueError("Missing or oversized source evidence")
        if selected and volume+n>controller.byte_limit:
            break
        selected.append(row); volume+=n; last=row[0]
        if volume>=controller.byte_limit:
            break
    if not selected:
        return last,advance,0,0
    by_id={row[0]:row for row in selected}
    staged=[]; objects={}
    mark("source COPY")
    validation=0.0
    for pos,raw in _copy_payloads(db,kind,selected):
        checked=time.monotonic()
        row=by_id.pop(pos)
        identity,fields,stamp,size,*_=_metadata(kind,row)
        if not isinstance(raw,str) or len(raw.encode("utf8"))!=size:
            raise ValueError("COPY source inventory differs")
        f,body=make_record(kind,identity,fields,raw)
        objects.setdefault(f["object"],body)
        staged.append((f,stamp))
        validation+=time.monotonic()-checked
    if by_id:
        raise ValueError("COPY omitted source evidence")
    mark("object lookup")
    if operation: operation.attribute("source COPY","validation",validation)
    known={r[0]:(r[1],r[2]) for r in db.raw.execute(
        "SELECT o.digest,o.file,o.bytes FROM unnest(%s::text[]) AS k(digest) "
        "JOIN LATERAL (SELECT digest,file,bytes FROM "+target+".objects WHERE digest=k.digest OFFSET 0) o ON true",(list(objects),))}
    missing={key:raw for key,raw in objects.items() if key not in known}
    if missing:
        segment=_write_segment(reader,missing,operation,pending=pending)
        mark("registry COPY")
        db.raw.execute("INSERT INTO "+target+".segments VALUES(%s,%s,%s,%s)",segment)
        with db.raw.cursor().copy("COPY "+target+".objects(digest,file,bytes) FROM STDIN") as cp:
            for key,body in missing.items():
                cp.write_row((key,segment[0],len(body)))
                known[key]=(segment[0],len(body))
        reader.inventory[segment[0]]=segment[1:]
    mark("deduplicated verification")
    staged.sort(key=lambda item: known[item[0]["object"]][0])
    references=[]
    for fields,stamp in staged:
        file,size=known[fields["object"]]
        if size!=len(objects[fields["object"]]):
            raise ValueError("Parquet deduplicated object length differs")
        fields["file"]=file
        fields["validator"]=reader.validator
        pointer=pointer_text(reader.key,db.authority_id,fields)
        if fields["object"] not in missing:
            # make_record already verified the original and exact
            # receipt factoring. Compare its canonical object
            # bytes to the authenticated archived object, rather
            # than decode and reconstruct the same raw receipt
            # again. Missing mappings still fail closed.
            if reader._object(decode_pointer(reader.key,db.authority_id,pointer))!=objects[fields["object"]]:
                raise ValueError("Parquet deduplicated object bytes differ")
        meta=v.packed(fields["meta"]).decode("ascii")
        args=(fields["kind"],fields["id"],stamp,meta,pointer,fields["bytes"])
        references.append((*args,mac(reader.key,db.authority_id,"ref",*args)))
    mark("registry COPY")
    with db.raw.cursor().copy("COPY "+target+".refs(kind,identity,stamp,metadata,pointer,raw_bytes,mac) FROM STDIN") as cp:
        for args in references:
            cp.write_row(args)
    return last,advance,len(staged),volume


def prepare_locked(base,db,operation=None):
    mark=operation.mark if operation else lambda name: None
    if not tracking.generation(db):
        tracking.install_tracking(db); _refresh(db)
    # Create private files before publishing a catalog which needs them.
    with closing(Reader(base,db,create=not catalog(db),offline=True)) as reader:
        install_catalog(db); _refresh(db)
        reader.check_inventory()
        counts={}
        fs=publication.filesystem(reader.directory)
        if operation: operation.storage_filesystem=fs
        for kind in SPECS:
            last=0; converted=0; done=False
            controller=telemetry.Batch(BATCH,maximum_bytes=CHUNK_BYTES)
            groups=publication.Group(fs)
            if operation: operation.begin("prepare "+kind)
            total=db.raw.execute("SELECT count(*) FROM "+SPECS[kind][0]+
                 (" WHERE state='done'" if kind=="trials" else "")).fetchone()[0]
            progress=v.Progress("Parquet preparation "+kind,total)
            while not done:
                began=time.monotonic()
                pending=publication.Publication(reader.directory)
                windows=advance=fresh=volume=0
                byte_capped=False
                timings=[]
                # Group size is bounded independently of the single segment
                # format and the per-window scratch allocation.
                with pending, db.raw.transaction():
                    reader.pending=pending
                    db.raw.execute("SET LOCAL synchronous_commit=on")
                    db.raw.execute("LOCK TABLE "+SPECS[kind][0]+" IN SHARE MODE")
                    while windows<groups.limit:
                        mark("metadata")
                        if operation:
                            operation.batch_limit=controller.limit
                            operation.batch_byte_limit=controller.byte_limit
                            operation.group_limit=groups.limit
                            operation.pending_segments=len(pending.files)
                            operation.pending_bytes=pending.bytes
                        rows=db.raw.execute(_queries(db,kind),(last,controller.limit)).fetchall()
                        if not rows:
                            done=True
                            break
                        t=time.monotonic()
                        last,reused,staged,size=_prepare_window(db,reader,kind,rows,last,controller,pending,operation)
                        windows+=1; advance+=reused; fresh+=staged; volume+=size
                        if staged: timings.append((staged,size,time.monotonic()-t))
                        if operation:
                            operation.pending_segments=len(pending.files)
                            operation.pending_bytes=pending.bytes
                        # No independent stage can grow without bound. A
                        # single oversize record is subject to existing caps.
                        byte_capped=volume>=publication.MAX_GROUP_BYTES-MAX_BYTES
                        if byte_capped or (operation and operation.pressure=="memory pressure"):
                            break
                    # Catalog inserts are NOT committed until every verified
                    # file and its directory entry are durable. An error or
                    # interrupt aborts the entire transaction; source retained.
                    sync_seconds=pending.flush(operation)
                    reader.pending=None
                    mark("commit")
                if operation:
                    operation.pending_segments=0
                    operation.pending_bytes=0
                    if windows:
                        if fresh: operation.publication_groups+=1
                        operation.published_segments+=len(pending.files)
                        operation.group_rows=fresh+advance
                        operation.group_bytes=volume
                        operation.batch(fresh+advance,volume,controller.limit)
                        operation.batch_rows=reused+staged
                        operation.batch_bytes=size
                # Proof/progress advances only after the durable transaction.
                converted+=fresh
                if advance: progress.advance(count=advance,reused=advance)
                if fresh: progress.advance(count=fresh,payload_bytes=volume)
                pressure=operation.pressure if operation else False
                # Do not shrink fetch windows simply because a file flush is
                # slow. The independent group controller sees that overhead.
                if pressure=="memory pressure":
                    controller.observe(0,0,0,pressure)
                else:
                    for staged,size,seconds in timings:
                        prior=controller.limit,controller.byte_limit
                        controller.observe(staged,size,seconds,pressure)
                        if (controller.limit,controller.byte_limit)!=prior:
                            break
                groups.observe(windows if not advance else 0,fresh,volume,time.monotonic()-began,sync_seconds,pressure,
                               byte_capped=byte_capped and not advance)
            progress.emit()
            if progress.count!=total:
                raise ValueError("Prepared evidence inventory differs")
            counts[kind]=converted
        return dict(counts,segments=len(reader.manifests()),source_retained=True)


@contextmanager
def exclusive(base,*,backup_confirmed=None):
    if backup_confirmed is False:
        raise ValueError("Verified recoverable backup of PostgreSQL and the ATHENA runtime required")
    base=Path(base)
    backend.driver(base)
    with (workspace.exclusive(base,"updater"),workspace.exclusive(base,"dashboard"),
          workspace.exclusive(base),backend.transition(base),
          resilience.admission(base/"control-admission.lock",priority=True,deadline=time.monotonic()+20)):
        cfg=backend.configuration(base)
        if cfg["backend"]!="postgresql" or cfg.get("phase","active")!="active":
            raise ValueError("Active PostgreSQL authority required")
        with closing(pg.Session(cfg["dsn"],cfg["schema"],concurrent=True,base=base)) as db:
            db.own_director(); db.own_authority(cfg["authority_id"],exclusive=True)
            if db.source_sha256!=cfg["source_sha256"]:
                raise ValueError("Wrong PostgreSQL authority")
            storage_transition.assert_drained(db)
            pending=journal.open_existing(base)
            if pending is not None and any(pending.pending()):
                raise ValueError("Pending durable fallback journal")
            yield db


def prepare(base):
    with exclusive(base) as db, telemetry.observe(base,db,"prepare") as operation:
        return prepare_locked(base,db,operation)


def verify(base,db,*,full=False):
    """Fast seal verification on routine startup; explicit scrub reads bytes."""
    with closing(Reader(base,db)) as reader:
        reader.check_inventory(full=full or db.cold_payloads)
        if full:
            return v._check(db,None,full=True)
        if not tracking.generation(db):
            raise ValueError("Missing mutation tracking for Parquet evidence")
        counts=[]; reused=0
        for kind,(table,_,_) in SPECS.items():
            total=db.raw.execute("SELECT count(*) FROM "+table+
                (" WHERE state='done'" if kind=="trials" else "")).fetchone()[0]
            progress=v.Progress("Parquet qualification "+kind,total)
            last=0; unique=0
            while True:
                rows=db.raw.execute(_queries(db,kind),(last,BATCH)).fetchall()
                if not rows:
                    break
                missing=[]; volume=0
                for row in rows:
                    ref=_ref(reader,kind,row)
                    if ref is not None:
                        f=decode_pointer(reader.key,db.authority_id,ref)
                        if f["validator"]!=reader.validator:
                            make_record(kind,f["id"],f["meta"],reader.read(ref))
                        progress.advance(reused=int(f["validator"]==reader.validator))
                    else:
                        n=row[6]
                        if type(n) is not int or not 0<n<=(MAX_BYTES if kind=="trials" else journal.MAX_RECORD):
                            raise ValueError("Invalid hot evidence length")
                        if missing and volume+n>CHUNK_BYTES:
                            break
                        missing.append(row); volume+=n
                    last=row[0]
                    unique+=int(kind=="trials" or row[4] is None)
                if missing:
                    by_id={row[0]:row for row in missing}
                    for pos,raw in _copy_payloads(db,kind,missing):
                        identity,fields,stamp,size,*_=_metadata(kind,by_id.pop(pos))
                        if len(raw.encode("utf8"))!=size:
                            raise ValueError("Hot evidence length changed")
                        make_record(kind,identity,fields,raw)
                        progress.advance(payload_bytes=size)
                    if by_id:
                        raise ValueError("Hot evidence inventory changed")
            progress.emit()
            if progress.count!=total:
                raise ValueError("Cold evidence inventory changed")
            counts.append(unique); reused+=progress.reused
        return *counts,reused


@contextmanager
def storage_only(db,table):
    """Temporarily suspend user triggers under ACCESS EXCLUSIVE in one transaction.

    This is a byte-preserving representation change, not a scientific mutation.
    Restore each original trigger mode before committing; rollback restores DDL
    and evidence together if interrupted. Internal constraints remain enabled.
    """
    relation=pg.schema_name(db.schema)+"."+pg.quote(table)
    triggers=db.raw.execute("""SELECT tgname,tgenabled FROM pg_trigger
        WHERE tgrelid=%s::regclass AND NOT tgisinternal ORDER BY tgname""",(relation,)).fetchall()
    db.raw.execute("ALTER TABLE "+relation+" DISABLE TRIGGER USER")
    try:
        yield
    except BaseException:
        # Transaction rollback restores trigger modes, including failed SQL.
        raise
    else:
        for name,mode in triggers:
            command={"O":"ENABLE TRIGGER ","A":"ENABLE ALWAYS TRIGGER ",
                     "R":"ENABLE REPLICA TRIGGER ","D":"DISABLE TRIGGER "}[mode]
            db.raw.execute("ALTER TABLE "+relation+" "+command+pg.quote(name))


def _size(db):
    return {table:db.raw.execute("SELECT pg_total_relation_size(%s::regclass)",(table,)).fetchone()[0]
            for table,_,_ in SPECS.values()}


def reclaim(base,*,backup_confirmed=False,restore=False):
    # Installation and the whole authority must be exclusively owned during
    # both pointer activation and physical relation rewrites.
    with workspace.exclusive(base,"installation"),exclusive(base,backup_confirmed=backup_confirmed) as db, telemetry.observe(base,db,"reclaim") as operation:
        if restore and not db.cold_payloads:
            return dict(restored=0,source_retained=True)
        if not restore:
            prepare_locked(base,db,operation)
        operation.begin("reclaim")
        before=_size(db); moved=0
        with closing(Reader(base,db,offline=True)) as reader:
            reader.check_inventory(full=True)
            with db.raw.transaction():
                db.raw.execute("SET LOCAL synchronous_commit=on")
                db.raw.execute("LOCK TABLE trials,receipt_objects IN ACCESS EXCLUSIVE MODE")
                db.raw.execute("""CREATE TEMP TABLE athena_compaction(kind text,identity text,
                    payload text,PRIMARY KEY(kind,identity)) ON COMMIT DROP""")
                for kind,(table,idcol,column) in SPECS.items():
                    last=0; count=0
                    total=db.raw.execute("SELECT count(*) FROM "+table+
                        (" WHERE state='done'" if kind=="trials" else "")).fetchone()[0]
                    progress=v.Progress("Parquet "+("restore " if restore else "activation ")+kind,total)
                    operation.begin(("restore " if restore else "activate ")+kind)
                    controller=telemetry.Batch(BATCH,maximum_bytes=CHUNK_BYTES)
                    while True:
                        began=time.monotonic()
                        operation.mark("metadata")
                        operation.batch_limit=controller.limit
                        operation.batch_byte_limit=controller.byte_limit
                        rows=db.raw.execute(_queries(db,kind),(last,controller.limit)).fetchall()
                        if not rows:
                            break
                        last=rows[-1][0]
                        operation.mark("restore" if restore else "reference verification")
                        staged=[]; staged_bytes=0
                        def flush():
                            nonlocal count,staged_bytes
                            if not staged:
                                return
                            with db.raw.cursor() as c,c.copy("COPY athena_compaction FROM STDIN") as cp:
                                for item in staged: cp.write_row(item)
                            count+=len(staged)
                            staged.clear(); staged_bytes=0
                        references=[]
                        for row in rows:
                            if restore and row[7] is None:
                                continue
                            ref=_ref(reader,kind,row)
                            if ref is None:
                                raise ValueError("Missing qualified Parquet reference")
                            f=decode_pointer(reader.key,db.authority_id,ref)
                            references.append((f["file"],row,ref,f))
                        references.sort(key=lambda item:item[0])
                        for _,row,ref,f in references:
                            if restore:
                                if row[7] is not None:
                                    # Reverse transfer uses the same bounded
                                    # batches, not one COPY handshake per row.
                                    raw=reader.read(ref)
                                    if staged and staged_bytes+f["bytes"]>controller.byte_limit:
                                        flush()
                                    staged.append((kind,f["id"],raw))
                                    staged_bytes+=f["bytes"]
                            elif row[7] is None and f["compact"] and len(ref.encode("utf8"))+128<row[12] and None not in f["lengths"].values():
                                raw=reader.read(ref)
                                make_record(kind,f["id"],f["meta"],raw)
                                staged.append((kind,f["id"],ref))
                        flush()
                        operation.batch(len(rows),0,controller.limit)
                        controller.observe(len(rows),0,time.monotonic()-began,operation.pressure)
                        progress.advance(count=len(rows))
                    progress.emit()
                    if progress.count!=total:
                        raise ValueError("Compaction inventory differs")
                    if count:
                        operation.mark("activation")
                        with storage_only(db,table):
                            changed=db.raw.execute(f"UPDATE {table} t SET {column}=p.payload FROM athena_compaction p "
                                f"WHERE p.kind=%s AND t.{idcol}=p.identity",(kind,)).rowcount
                        if changed!=count:
                            raise ValueError("Compaction replacement count differs")
                    moved+=count
                if moved or restore:
                    _manifest(db,pg.contract_hash() if restore else pg.cold_contract_hash())
            operation.mark("commit")
            _refresh(db)
        # VACUUM FULL requires disk workspace and an exclusive table lock. The
        # logical activation is already durable; failure here is safely retryable.
        if not restore:
            for table,_,_ in SPECS.values():
                operation.mark("relation rewrite")
                v.report("Reclaiming PostgreSQL relation "+table)
                db.raw.execute("VACUUM (FULL, ANALYZE) "+pg.quote(table))
        registry_bytes=db.raw.execute("""SELECT coalesce(sum(pg_total_relation_size(c.oid)),0)
             FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
             WHERE n.nspname=%s AND c.relkind='r'""",(db.schema+"_cold",)).fetchone()[0]
        parquet_bytes=db.raw.execute("SELECT coalesce(sum(bytes),0) FROM "+aux(db.schema)+".segments").fetchone()[0]
        return dict(restored=moved if restore else 0,compacted=moved if not restore else 0,
                    before_bytes=before,after_bytes=_size(db),evidence_retained=True,
                    registry_bytes=int(registry_bytes),parquet_bytes=int(parquet_bytes),
                    cold_payloads=db.cold_payloads)
