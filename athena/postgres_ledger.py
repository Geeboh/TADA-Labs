"""Native PostgreSQL ledger candidate; no production activation by this module.

A verified snapshot is imported using declared column types, identity sequences,
constraints, indexes and triggers, not the lossy staging-table schema. A
connection adapter is used by the same scheduler functions in qualification.
Unsupported schema or SQL is a hard failure, never an implicit SQLite fallback.
"""
from contextlib import closing
from decimal import Decimal
from hashlib import sha256
import os
import json
import time
from functools import lru_cache
import re
import sqlite3

from .storage_transition import quote, qualified_snapshot, read_only, fingerprint, assert_drained


TYPES={"INTEGER":"BIGINT","REAL":"DOUBLE PRECISION","TEXT":"TEXT","BLOB":"BYTEA"}
_IDENT=r"[A-Za-z_][A-Za-z0-9_]*"
# These tables use SQLite integer primary-key allocation when omitted/NULL.
AUTO={"method_probes","meta_choices","extraction_sources","meta_trial_review_events"}
# SQLite executes same-event triggers in reverse creation order. Explicit
# numbered names retain that ordering on PostgreSQL.
TRIGGER_NAMES={"new_results","highlight_review","highlight_invalidate","rule_invalidate",
 "extraction_insert","extraction_review","extraction_change","extraction_withdraw",
 "meta_witness_no_update","meta_witness_no_delete","meta_invalidate","meta_remove",
 "meta_review_history","meta_review_insert","meta_review_change"}


def schema_name(value):
    if not re.fullmatch(r"athena_native_[a-f0-9]{32}",value):
        raise ValueError("Expected a new uniquely named athena_native_ schema")
    return quote(value)


def trigger_body(sql):
    # Only the checked-in trigger vocabulary is ported; unrecognised constructs
    # cause import to roll back. IS [NOT] is SQLite's null-safe comparison.
    sql=re.sub(r"\bIS NOT\s+(?!NULL\b)", "IS DISTINCT FROM ",sql,flags=re.I)
    sql=re.sub(r"\bIS\s+(?!NULL\b|NOT\b|DISTINCT\b)", "IS NOT DISTINCT FROM ",sql,flags=re.I)
    sql=sql.replace("CAST(strftime('%s','now') AS REAL)","floor(extract(epoch from clock_timestamp()))")
    sql=sql.replace("SELECT raise(ABORT,'immutable META comparison')","RAISE EXCEPTION 'immutable META comparison' USING ERRCODE='23514'")
    sql=re.sub(r"INSERT OR IGNORE INTO (.*?);",r"INSERT INTO \1 ON CONFLICT DO NOTHING;",sql,flags=re.S|re.I)
    return sql


def schema_shape(db):
    return dict(((kind,name),sql) for kind,name,sql in db.execute(
        "SELECT type,name,sql FROM sqlite_schema WHERE sql IS NOT NULL AND name NOT GLOB 'sqlite_*'"))


@lru_cache(maxsize=1)
def canonical_schema():
    from . import ledger,reflection,improvement,work_queue,frontier,pages,exchange,highlights,rules,extraction,experiment,trial_review
    with closing(sqlite3.connect(":memory:")) as canonical:
        canonical.executescript(ledger.SCHEMA+reflection.SCHEMA+improvement.SCHEMA+
          work_queue.SCHEMA+frontier.SCHEMA+pages.SCHEMA+exchange.SCHEMA+highlights.SCHEMA+
          rules.SCHEMA+extraction.SCHEMA+experiment.SCHEMA+trial_review.SCHEMA)
        return schema_shape(canonical)


@lru_cache(maxsize=1)
def contract_hash():
    return sha256(json.dumps(sorted((k[0],k[1],v) for k,v in canonical_schema().items())).encode()).hexdigest()


def verify_schema(source):
    if schema_shape(source)!=canonical_schema():
        raise ValueError("Source schema differs from the qualified native contract")


def catalog_hash(db,schema):
    """Fingerprint live structural safeguards, not mutable sequence values."""
    statements=(
        """SELECT c.relname,a.attname,a.attnum,format_type(a.atttypid,a.atttypmod),
                  a.attnotnull,a.attidentity,a.attgenerated,pg_get_expr(d.adbin,d.adrelid)
             FROM pg_attribute a JOIN pg_class c ON c.oid=a.attrelid
             JOIN pg_namespace n ON n.oid=c.relnamespace
             LEFT JOIN pg_attrdef d ON d.adrelid=c.oid AND d.adnum=a.attnum
             WHERE n.nspname=%s AND c.relkind='r' AND a.attnum>0 AND NOT a.attisdropped
             ORDER BY c.relname,a.attnum""",
        """SELECT c.relname,k.conname,k.convalidated,pg_get_constraintdef(k.oid)
             FROM pg_constraint k JOIN pg_class c ON c.oid=k.conrelid
             JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname=%s
             ORDER BY c.relname,k.conname""",
        """SELECT c.relname,t.tgname,t.tgenabled,pg_get_triggerdef(t.oid)
             FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid
             JOIN pg_namespace n ON n.oid=c.relnamespace
             WHERE n.nspname=%s AND NOT t.tgisinternal ORDER BY c.relname,t.tgname""",
        """SELECT c.relname,i.relname,k.indisvalid,k.indisready,pg_get_indexdef(i.oid)
             FROM pg_index k JOIN pg_class c ON c.oid=k.indrelid
             JOIN pg_class i ON i.oid=k.indexrelid JOIN pg_namespace n ON n.oid=c.relnamespace
             WHERE n.nspname=%s ORDER BY c.relname,i.relname""",
        """SELECT p.proname,pg_get_function_identity_arguments(p.oid),pg_get_functiondef(p.oid)
             FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
             WHERE n.nspname=%s AND p.prokind='f' ORDER BY 1,2""",
    )
    return sha256(json.dumps([db.execute(q,(schema,)).fetchall() for q in statements],
                             sort_keys=True).encode()).hexdigest()


def migrate(path,dsn,schema):
    """Copy the entire drained source into an isolated native transaction.

    No existing schema is overwritten or any local state changed. A failure
    (including a mixed type, unknown schema feature or row digest mismatch)
    rolls back the whole candidate.
    """
    import psycopg
    target=schema_name(schema)
    before=qualified_snapshot(path)
    with closing(read_only(path,immutable=True)) as src,psycopg.connect(dsn,connect_timeout=5) as db:
        assert_drained(src)
        verify_schema(src)
        if src.execute("PRAGMA integrity_check").fetchone()[0]!="ok" or src.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("Unverified source snapshot")
        if db.execute("SHOW fsync").fetchone()[0]!="on":
            raise ValueError("PostgreSQL fsync must be enabled")
        db.execute("SET LOCAL synchronous_commit=on")
        db.execute("CREATE SCHEMA "+target)
        db.execute("SET LOCAL search_path TO "+target+",pg_catalog")
        tables={r[0]:r[1] for r in src.execute("SELECT name,sql FROM sqlite_schema WHERE type='table' AND name NOT GLOB 'sqlite_*' ORDER BY rowid")}
        triggers=list(src.execute("SELECT name,sql FROM sqlite_schema WHERE type='trigger' ORDER BY rowid"))
        if {n for n,_ in triggers}!=TRIGGER_NAMES:
            raise ValueError("Unqualified source triggers")
        meta={};manifest={}
        for table,ddl in tables.items():
            name=quote(table)
            info=list(src.execute(f"PRAGMA table_xinfo({name})"))
            if any(r[6] or r[2] not in TYPES for r in info) or any(r[1] in ("rowid","_athena_rowid") for r in info):
                raise ValueError("Unqualified column schema: "+table)
            cols=[r[1] for r in info]
            pk=[r[1] for r in sorted((r for r in info if r[5]),key=lambda r:r[5])]
            integer_pk=pk[0] if len(pk)==1 and next(r[2] for r in info if r[1]==pk[0])=="INTEGER" else None
            without=ddl.upper().endswith("WITHOUT ROWID")
            pieces=[]
            for _,c,t,nn,default,p,_ in info:
                part=quote(c)+" "+TYPES[t]
                if c==integer_pk and table in AUTO:
                    part+=" GENERATED BY DEFAULT AS IDENTITY"
                if nn: part+=" NOT NULL"
                if default is not None: part+=" DEFAULT "+default
                pieces.append(part)
            if pk:
                pieces.append("PRIMARY KEY ("+",".join(map(quote,pk))+")")
            checks=re.findall(r"CHECK\(([^()]*)\)",ddl,re.I)
            if ddl.upper().count("CHECK(")!=len(checks): raise ValueError("Unsupported check constraint")
            pieces.extend("CHECK("+c+")" for c in checks)
            if not without:
                if integer_pk:
                    pieces.append("rowid BIGINT GENERATED ALWAYS AS ("+quote(integer_pk)+") STORED UNIQUE")
                else:
                    pieces.append("rowid BIGINT GENERATED BY DEFAULT AS IDENTITY UNIQUE")
            db.execute("CREATE TABLE "+name+"("+",".join(pieces)+")")
            meta[table]=(cols,pk,integer_pk,without)
            fields=cols if without or integer_pk else [*cols,"rowid"]
            projection=",".join(map(quote,fields))
            order=",".join(map(quote,pk)) if without else "rowid"
            select="SELECT "+projection+" FROM "+name+" ORDER BY "+order
            with db.cursor().copy("COPY "+name+"("+projection+") FROM STDIN") as copy:
                for row in src.execute(select): copy.write_row(tuple(row))
            expected=fingerprint(src.execute(select))
            with db.cursor(name="verify") as cursor:
                cursor.execute(select)
                actual=fingerprint(cursor)
            if expected!=actual: raise ValueError("Native migration row mismatch: "+table)
            manifest[table]=expected
            if not without:
                sequence=integer_pk if integer_pk and table in AUTO else ("rowid" if not integer_pk else None)
                if sequence:
                    high=src.execute("SELECT coalesce(max("+quote(sequence)+"),0) FROM "+name).fetchone()[0]
                    if table=="extraction_sources":
                        old=src.execute("SELECT seq FROM sqlite_sequence WHERE name=?",(table,)).fetchone()
                        high=max(high,old[0] if old else 0)
                    db.execute("SELECT setval(pg_get_serial_sequence(%s,%s),%s,false)",(table,sequence,max(1,high+1)))
        # All referenced tables now exist. Preserve unique constraints and
        # ordinary/partial indexes before creating foreign keys.
        for table in tables:
            for _,idx,unique,origin,partial in src.execute(f"PRAGMA index_list({quote(table)})"):
                if origin=="pk": continue
                if origin=="u":
                    cols=[r[2] for r in src.execute(f"PRAGMA index_info({quote(idx)})")]
                    db.execute("ALTER TABLE "+quote(table)+" ADD UNIQUE ("+",".join(map(quote,cols))+")")
                else:
                    ddl=src.execute("SELECT sql FROM sqlite_schema WHERE name=?",(idx,)).fetchone()[0]
                    if not ddl: raise ValueError("Unsupported index "+idx)
                    db.execute(ddl)
        for table in tables:
            groups={}
            for row in src.execute(f"PRAGMA foreign_key_list({quote(table)})"):
                groups.setdefault(row[0],[]).append(row)
            for group in groups.values():
                rows=sorted(group,key=lambda r:r[1])
                _,_,parent,_,_,update,delete,match=rows[0]
                dest=[r[4] for r in rows]
                if all(x is None for x in dest): dest=meta[parent][1]
                if match!="NONE" or update not in ("NO ACTION","CASCADE","RESTRICT","SET NULL","SET DEFAULT") or delete not in ("NO ACTION","CASCADE","RESTRICT","SET NULL","SET DEFAULT"):
                    raise ValueError("Unsupported foreign key")
                db.execute("ALTER TABLE "+quote(table)+" ADD FOREIGN KEY ("+",".join(quote(r[3]) for r in rows)+") REFERENCES "+
                           quote(parent)+"("+",".join(map(quote,dest))+") ON UPDATE "+update+" ON DELETE "+delete)
        for i,(name,ddl) in enumerate(reversed(triggers)):
            match=re.fullmatch(r"CREATE TRIGGER\s+"+_IDENT+r"\s+(.*?)\s+BEGIN\s+(.*?)\s*END",ddl,re.I|re.S)
            if not match: raise ValueError("Unsupported trigger "+name)
            header,body=match.groups()
            parts=re.split(r"\s+WHEN\s+",header,maxsplit=1,flags=re.I)
            header=parts[0]
            condition=" WHEN ("+trigger_body(parts[1])+")" if len(parts)==2 else ""
            fname=quote("trigger_"+name)
            ret="OLD" if " DELETE ON " in " "+header.upper()+" " else "NEW"
            db.execute("CREATE FUNCTION "+fname+"() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN "+trigger_body(body)+" RETURN "+ret+"; END; $$")
            db.execute("CREATE TRIGGER "+quote(f"t{i:02d}_{name}")+" "+header+" FOR EACH ROW"+condition+" EXECUTE FUNCTION "+fname+"()")
        if before!=qualified_snapshot(path): raise ValueError("Source snapshot changed")
        db.execute("CREATE TABLE athena_native_manifest(source_sha256 TEXT NOT NULL, manifest TEXT NOT NULL, contract_sha256 TEXT NOT NULL, catalog_sha256 TEXT NOT NULL, authority_id TEXT)")
        # SQLite json_valid semantics, including historical malformed text.
        db.execute("""CREATE FUNCTION athena_json_valid(s text) RETURNS boolean LANGUAGE plpgsql IMMUTABLE AS $$
            BEGIN IF s IS NULL THEN RETURN false; END IF; PERFORM s::jsonb; RETURN true;
            EXCEPTION WHEN invalid_text_representation THEN RETURN false; END $$""")
        db.execute("INSERT INTO athena_native_manifest(source_sha256,manifest,contract_sha256,catalog_sha256) VALUES(%s,%s,%s,%s)",(before,json.dumps(manifest,sort_keys=True),contract_hash(),catalog_hash(db,schema)))
        # Imported tables have no planner statistics until autovacuum runs.
        # Analyze only the new isolated schema, never another database owner.
        for table in manifest:
            db.execute("ANALYZE "+target+"."+quote(table))
    return manifest


class Row:
    """SQLite Row-compatible indexing/iteration, including dict(row)."""
    def __init__(self,names,values):
        self.names=names
        self.values=tuple((int(v) if v==v.to_integral_value() else float(v))
                          if isinstance(v,Decimal) else v for v in values)
    def keys(self): return self.names
    def __getitem__(self,key):
        return self.values[self.names.index(key)] if isinstance(key,str) else self.values[key]
    def __iter__(self): return iter(self.values)
    def __len__(self): return len(self.values)
    def __eq__(self,other): return tuple(self)==tuple(other)


class Cursor:
    def __init__(self,cursor,sql="",lastrowid=None):
        self.cursor=cursor
        self.rowcount=cursor.rowcount
        self.lastrowid=lastrowid
        names=[x.name for x in cursor.description or ()]
        # PG rowid is a real final column, SQLite hides it from star
        # projections. Explicit rowid must remain accessible.
        projection=re.split(r"\sFROM\s",sql,1,flags=re.I)[0].upper()
        explicit=bool(re.search(r"\bROWID\b",projection))
        self.indices=[]
        existing=set()
        for i,n in enumerate(names):
            if n=="rowid" and (not explicit or n in existing): continue
            self.indices.append(i)
            existing.add(n)
        self.names=[names[i] for i in self.indices]
    def convert(self,row):
        return Row(self.names,[row[i] for i in self.indices]) if row is not None else None
    def fetchone(self): return self.convert(self.cursor.fetchone())
    def fetchall(self): return [self.convert(r) for r in self.cursor.fetchall()]
    def __iter__(self): return (self.convert(r) for r in self.cursor)


class Result:
    def __init__(self,rows=(),rowcount=-1):
        self.data=iter(rows);self.rowcount=rowcount;self.lastrowid=None
    def fetchone(self): return next(self.data,None)
    def fetchall(self): return list(self.data)
    def __iter__(self): return self.data


@lru_cache(maxsize=2048)
def translate(statement):
    """Deliberately limited, auditable translations for the current ledger SQL."""
    statement=re.sub(r"\bCROSS JOIN ("+_IDENT+r"\s+"+_IDENT+r") ON\b",r"JOIN \1 ON",statement,flags=re.I)
    # Only the fixed field-lab glob occurs in the repository.
    statement=re.sub(r"\b(?:unlikely|likely)\(", "(",statement,flags=re.I)
    statement=re.sub(r"\s+INDEXED BY "+_IDENT,"",statement,flags=re.I)
    s=re.sub(r"\b(NOT )?GLOB 'FIELD-\*'",lambda m: ("NOT " if m[1] else "")+"LIKE 'FIELD-%'",statement,flags=re.I)
    s=re.sub(r"\benabled AND NOT paused\b","enabled<>0 AND paused=0",s,flags=re.I)
    s=re.sub(r"\bNOT \(SELECT paused FROM labs WHERE lab='FRA-01'\)", "(SELECT paused=0 FROM labs WHERE lab='FRA-01')",s,flags=re.I)
    s=s.replace("e.matches AND","e.matches<>0 AND").replace("WHEN e.matches THEN","WHEN e.matches<>0 THEN").replace("WHEN o.hit THEN","WHEN o.hit<>0 THEN")
    s=s.replace("json_valid(","athena_json_valid(")
    s=s.replace("AS 'case'",'AS "case"')
    s=re.sub(r"\b((?:[a-z]+\.)?(?:finished|enqueued)) DESC(?!\s+NULLS)",r"\1 DESC NULLS LAST",s,flags=re.I)
    s=re.sub(r"\bORDER BY ((?:[a-z]+\.)?(?:finished|enqueued))(?=,|\s+LIMIT|$)",r"ORDER BY \1 NULLS FIRST",s,flags=re.I)
    s=s.replace("group_concat(DISTINCT CASE WHEN e.matches<>0 THEN s.lab END)","string_agg(DISTINCT CASE WHEN e.matches<>0 THEN s.lab END, ',')")
    s=re.sub(r"json_array_length\(([^,]+),\s*'\$\.([A-Za-z0-9_]+)'\)",r"jsonb_array_length(CAST(\1 AS jsonb)->'\2')",s)

    s=re.sub(r"sum\((review='accepted'|depth>0|e.matches<>0 AND s.review='accepted')\)",r"sum((\1)::int)",s,flags=re.I)
    s=re.sub(r"group_concat\(DISTINCT ([a-z_.]+)\)", r"string_agg(DISTINCT \1, ',')",s,flags=re.I)
    if "JOIN projected_receipts p ON p.key=j.key" in s:
        s=s.replace("json_each(?)","jsonb_each_text(CAST(? AS jsonb))")
    s=s.replace("json_each(?)","jsonb_array_elements_text(CAST(? AS jsonb))")
    s=s.replace("SELECT value FROM jsonb_array_elements_text(CAST(? AS jsonb))","SELECT value FROM jsonb_array_elements_text(CAST(? AS jsonb)) AS _json(value)")
    # Existing JSON documents are canonical text. Non-JSON rows must not be
    # silently accepted as evidence, and the original text remains unchanged.
    s=re.sub(r"json_extract\(t.result,\s*'\$\.question','\$\.outcome','\$\.input_sha256','\$\.decision'\)",
             "jsonb_build_array(t.result::jsonb->'question',t.result::jsonb->'outcome',t.result::jsonb->'input_sha256',t.result::jsonb->'decision')::text",s)
    s=re.sub(r"json_extract\(([^,]+),\s*'\$\.([A-Za-z0-9_]+)'\)",r"(CAST(\1 AS jsonb)->>'\2')",s,flags=re.I)
    s=re.sub(r"\binstr\((lower\([^)]*\)),(lower\([^)]*\))\)",r"strpos(\1,\2)",s)
    ignore=bool(re.match(r"\s*INSERT OR IGNORE",s,re.I))
    s=re.sub(r"^(\s*)INSERT OR IGNORE",r"\1INSERT",s,flags=re.I)
    if ignore: s+=" ON CONFLICT DO NOTHING"
    # SQLite id allocation using a literal NULL is written as DEFAULT.
    s=re.sub(r"(INSERT INTO (?:method_probes|meta_choices) VALUES\s*\()NULL,",r"\1DEFAULT,",s,flags=re.I)
    # psycopg ClientCursor interpolates string literals and bool values using
    # its own quoting. No application data is ever used to construct SQL.
    # Escape literal percent before translating bind markers.
    s=s.replace("%","%%")
    s="".join(part if i%2 else part.replace("?","%s") for i,part in enumerate(re.split(r"('(?:''|[^'])*')",s)))
    return s


class Session:
    """Native ledger session: MVCC reads, serializable operational writers.

    Isolated comparison clients can explicitly retain the legacy schema lock;
    operational sessions use serializable transactions, fail on conflicts, and
    let the existing whole-operation retry policy resolve safe known aborts.
    Uncertain commits are never retried as lock errors.
    """
    control_path=None
    admission_seconds=22
    control_owner=False
    def __init__(self,dsn,schema,*,read_only=False,timeout=15,concurrent=False,statement_timeout=None):
        import psycopg
        self.driver=psycopg
        self.schema=schema
        self.concurrent=concurrent
        self.total_changes=0
        try: self.raw=psycopg.connect(dsn,autocommit=True,connect_timeout=5,cursor_factory=psycopg.ClientCursor)
        except psycopg.Error: raise sqlite3.OperationalError("PostgreSQL connection unavailable") from None
        try:
            # Small operational queries should never pay LLVM compilation costs.
            # Keep all catalog/authority validation in force on every session.
            self.raw.execute("SET jit=off")
            if statement_timeout is not None:
                self.raw.execute("SET statement_timeout=%s",(str(max(1,int(statement_timeout*1000)))+"ms",))
            self.raw.execute("SET search_path TO "+schema_name(schema)+",pg_catalog")
            self.raw.execute("SET synchronous_commit=on")
            if self.raw.execute("SHOW fsync").fetchone()[0]!="on":
                self.close(); raise ValueError("PostgreSQL fsync disabled")
            self.read_only=read_only
            if read_only: self.raw.execute("SET default_transaction_read_only=on")
            self._timeout=max(1,int(timeout*1000))
            self._write=False
            self._snapshot=False
            self._outer_savepoint=None
            self.raw.execute("SET lock_timeout=%s",(str(self._timeout)+"ms",))
            self.keys={r[0]:tuple(r[1]) for r in self.raw.execute("""SELECT c.relname,array_agg(a.attname ORDER BY k.n)
                FROM pg_index i JOIN pg_class c ON c.oid=i.indrelid
                JOIN pg_namespace n ON n.oid=c.relnamespace
                CROSS JOIN LATERAL unnest(i.indkey) WITH ORDINALITY k(att,n)
                JOIN pg_attribute a ON a.attrelid=c.oid AND a.attnum=k.att
                WHERE i.indisprimary AND n.nspname=%s GROUP BY c.relname""",(schema,))}
            self.columns={r[0]:tuple(r[1]) for r in self.raw.execute("""SELECT table_name,array_agg(column_name::text ORDER BY ordinal_position)
                  FROM information_schema.columns WHERE table_schema=%s AND column_name<>'rowid' GROUP BY table_name""",(schema,))}
            manifests=self.raw.execute("SELECT source_sha256,contract_sha256,catalog_sha256,authority_id FROM athena_native_manifest").fetchall()
            if len(manifests)!=1:
                self.close();raise ValueError("Missing qualified native migration manifest")
            self.source_sha256,self.contract_sha256,self.catalog_sha256,self.authority_id=manifests[0]
            try: self.verify_contract()
            except BaseException:
                self.close()
                raise
        except psycopg.Error:
            self.close()
            raise sqlite3.OperationalError("PostgreSQL session setup unavailable") from None
        except BaseException:
            self.close()
            raise

    def stream(self,statement,args=()):
        """Stream a trusted read under an explicit snapshot, not a buffered 1GB result."""
        if not re.match(r"\s*SELECT\b",statement,re.I):
            raise ValueError("Only SELECT can be streamed")
        try:
            if not self.in_transaction:
                self.begin(False)
            # ClientCursor quotes arguments; the named cursor fetches
            # bounded server batches.
            with self.raw.cursor() as compiler:
                query=compiler.mogrify(translate(statement),args)
            with self.raw.cursor(name="athena_stream") as cursor:
                # A packet may contain large measurement arrays.
                cursor.itersize=16
                cursor.execute(query)
                for row in Cursor(cursor,statement):
                    yield row
        except self.driver.Error as exc:
            self._sql_error(exc)

    @staticmethod
    def _sql_error(exc):
        if exc.sqlstate in ("55P03","40001","40P01"):
            raise sqlite3.OperationalError("database is locked") from exc
        if exc.sqlstate and exc.sqlstate.startswith("23"):
            raise sqlite3.IntegrityError("native ledger constraint failed") from exc
        raise sqlite3.OperationalError("Native ledger SQL failed: "+type(exc).__name__) from exc

    def database_size(self):
        size=self.raw.execute("""SELECT coalesce(sum(pg_total_relation_size(c.oid)),0)
            FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
            WHERE n.nspname=%s AND c.relkind='r'""",(self.schema,)).fetchone()[0]
        return round(float(size)/1024**2,3)

    def own_authority(self,identity,*,exclusive=False):
        """Prevent a cutover while any session using this authority is open."""
        try:
            method="pg_try_advisory_lock" if exclusive else "pg_try_advisory_lock_shared"
            if not self.raw.execute("SELECT "+method+"(hashtextextended(%s,2))",(self.schema,)).fetchone()[0]:
                raise RuntimeError("PostgreSQL authority transition or active connections")
            actual=self.raw.execute("SELECT authority_id FROM athena_native_manifest").fetchone()[0]
            if actual!=identity:
                raise ValueError("PostgreSQL authority identity no longer matches")
        except self.driver.Error:
            raise sqlite3.OperationalError("PostgreSQL authority verification unavailable") from None

    def own_director(self):
        # Session-scoped, survives commits; independent of database write locks.
        if not self.raw.execute("SELECT pg_try_advisory_lock(hashtextextended(%s,1))",(self.schema,)).fetchone()[0]:
            raise RuntimeError("Another PostgreSQL director owns this schema")

    def verify_contract(self):
        if self.contract_sha256!=contract_hash():
            raise ValueError("Native ledger schema contract differs from this runtime")
        actual={k for k in self.columns if k!="athena_native_manifest"}
        expected={name for kind,name in canonical_schema() if kind=="table"}
        if actual!=expected:
            raise ValueError("Native ledger table inventory differs from contract")
        if self.catalog_sha256!=catalog_hash(self.raw,self.schema):
            raise ValueError("Native ledger catalog safeguards differ from migration")
        return True

    @property
    def in_transaction(self):
        return self.raw.info.transaction_status!=self.driver.pq.TransactionStatus.IDLE

    def close(self):
        try: self.raw.close()
        finally:
            fd=getattr(self,"authority_fd",None)
            if fd is not None:
                self.authority_fd=None
                os.close(fd)
    def rollback(self):
        if self.in_transaction: self.raw.execute("ROLLBACK")
        self._write=False
    def commit(self):
        if self.raw.info.transaction_status==self.driver.pq.TransactionStatus.INERROR:
            self.rollback()
            raise sqlite3.OperationalError("Cannot commit failed native transaction")
        try:
            if self.in_transaction: self.raw.execute("COMMIT")
        except self.driver.Error as exc:
            if exc.sqlstate in ("55P03","40001","40P01"):
                raise sqlite3.OperationalError("database is locked") from exc
            raise sqlite3.OperationalError("Native commit failed; outcome may be uncertain") from exc
        finally: self._write=False
    def __enter__(self):
        if self.control_path is not None and not self.control_owner and not self.in_transaction:
            from .resilience import admission
            with admission(self.control_path,priority=False,deadline=time.monotonic()+self.admission_seconds):
                pass
        return self
    def __exit__(self,typ,val,tb):
        if typ: self.rollback()
        else: self.commit()

    def begin_receipts(self):
        """Only for receipt-only projection with explicit per-claim row locks.

        Scientific derivation, admission, owner decisions and schema operations
        retain SERIALIZABLE. These writes have no range/predicate invariant:
        the caller locks the exact source before inspecting or changing it.
        """
        if not self.concurrent or self.read_only or self.in_transaction:
            raise ValueError("Invalid native receipt transaction")
        self.raw.execute("BEGIN ISOLATION LEVEL READ COMMITTED")
        self._snapshot=False
        self._write=True

    def begin(self,write):
        if write and self.read_only: raise ValueError("Read-only native connection")
        if not self.in_transaction:
            self._write=False
            self._snapshot=not write
            self.raw.execute(("BEGIN ISOLATION LEVEL SERIALIZABLE" if self.concurrent else "BEGIN") if write else "BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY")
        if write and self._snapshot:
            raise ValueError("Cannot upgrade an explicit read snapshot to a write transaction")
        if write and not self._write:
            if not self.concurrent:
                self.raw.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",(self.schema,))
            self._write=True

    def execute(self,sql,args=()):
        s=sql.strip()
        try:
            if s=="BEGIN IMMEDIATE": self.begin(True);return Result()
            if s=="BEGIN": self.begin(False);return Result()
            if s=="PRAGMA synchronous": return Result([(2,)])
            if s=="PRAGMA busy_timeout": return Result([(self._timeout,)])
            if s.startswith("PRAGMA busy_timeout="):
                self._timeout=int(s.split("=")[1])
                self.raw.execute("SET lock_timeout=%s",(str(max(1,self._timeout))+"ms",))
                return Result()
            if s=="PRAGMA query_only=ON":
                if self.in_transaction: raise ValueError("Set read-only before beginning a native transaction")
                self.raw.execute("SET default_transaction_read_only=on")
                self.read_only=True
                return Result()
            if ";" in re.sub(r"'(?:''|[^'])*'", "", s):
                raise ValueError("Multiple statements are not part of the native ledger contract")
            if re.fullmatch(r"(SAVEPOINT|RELEASE|ROLLBACK TO) "+_IDENT,s,re.I):
                if not self.in_transaction:
                    if s.upper().startswith("SAVEPOINT"):
                        self.begin(False)
                        self._outer_savepoint=s.split()[1]
                    else: raise ValueError("Native savepoints require an explicit transaction")
                self.raw.execute(s)
                if s.upper().startswith("RELEASE") and self._outer_savepoint==s.split()[1]:
                    self._outer_savepoint=None
                    self.commit()
                return Result()
            if not re.match(r"(SELECT|WITH|INSERT|UPDATE|DELETE)\b",s,re.I):
                raise ValueError("Unsupported native ledger statement")
            if "sqlite_master" in s:
                s=s.replace("sqlite_master","(SELECT table_name AS name,'table' AS type FROM information_schema.tables WHERE table_schema=current_schema()) AS sqlite_master")
            replace=re.match(r"INSERT OR REPLACE INTO ("+_IDENT+r")",s,re.I)
            if replace:
                table=replace[1]
                s=s.replace("INSERT OR REPLACE","INSERT",1)
                # All current replacement statements use a stable, explicit
                # primary key. Update in place; no destructive DELETE.
                keys=self.keys[table]
                s+=" ON CONFLICT("+",".join(keys)+") DO UPDATE SET "+",".join(c+"=excluded."+c for c in self.columns[table] if c not in keys)
            write=bool(re.match(r"(INSERT|UPDATE|DELETE)\b",s,re.I) or
                       (re.match(r"WITH\b",s,re.I) and re.search(r"\b(INSERT|UPDATE|DELETE)\b",s,re.I)))
            if write: self.begin(True)
            # Boolean arguments in INSERT/UPDATE values correspond to SQLite
            # INTEGER columns. Predicate parameters retain their bool type.
            if re.match(r"INSERT|UPDATE labs SET cap=",s,re.I): args=tuple(int(v) if type(v) is bool else v for v in args)
            native=translate(s)
            gen=re.match(r"INSERT INTO (method_probes|meta_choices|improvements)\b",s,re.I)
            lastrowid=None
            if gen and gen[1] in ("meta_choices","improvements"):
                native+=" RETURNING rowid"
                cursor=self.raw.execute(native,args)
                lastrowid=cursor.fetchone()[0]
                self.total_changes+=1
                return Cursor(cursor,s,lastrowid)
            res=self.raw.execute(native,args)
            if write: self.total_changes+=max(0,res.rowcount)
            return Cursor(res,re.sub(r"\s+"," ",s))
        except self.driver.Error as exc:
            self._sql_error(exc)

    def executemany(self,sql,rows):
        count=0
        for row in rows: count+=max(0,self.execute(sql,row).rowcount)
        return Result(rowcount=count)


def main():
    import argparse,json,os
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("snapshot",type=__import__("pathlib").Path)
    p.add_argument("--schema",required=True)
    a=p.parse_args()
    dsn=os.environ.get("ATHENA_STAGE_POSTGRES_DSN")
    if not dsn: p.error("Set ATHENA_STAGE_POSTGRES_DSN privately")
    print(json.dumps(migrate(a.snapshot,dsn,a.schema),indent=2))


if __name__=="__main__":
    main()
