"""Reversible, read-only ledger export and verified PostgreSQL/Parquet staging.

No runtime backend selection: SQLite remains authoritative until a separately
qualified operational port. This module never changes source state.
"""
import argparse
import base64
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile
import time

from . import workspace, result_journal, resilience


def quote(name):
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,62}",name):
        raise ValueError("Unsupported storage identifier")
    return '"'+name+'"'


def canonical(value):
    return json.dumps(value,ensure_ascii=True,sort_keys=True,separators=(",",":"),allow_nan=False).encode("ascii")


def tag(value):
    if value is None:
        return ["null"]
    if type(value) is int:
        return ["integer",str(value)]
    if type(value) is float:
        return ["real",value.hex()]
    if type(value) is str:
        return ["text",value]
    if isinstance(value,(bytes,memoryview)):
        return ["blob",base64.b64encode(bytes(value)).decode("ascii")]
    raise ValueError("Unsupported SQLite value")


def untag(raw):
    parts=json.loads(bytes(raw))
    kind=parts[0]
    if kind=="null": return None
    if kind=="integer": return int(parts[1])
    if kind=="real": return float.fromhex(parts[1])
    if kind=="text": return parts[1]
    if kind=="blob": return base64.b64decode(parts[1],validate=True)
    raise ValueError("Unknown encoded value")


def read_only(path, *, immutable=False):
    path=Path(path)
    if not path.is_file() or path.is_symlink():
        raise ValueError("Expected an owned database file")
    db=sqlite3.connect(path.resolve().as_uri()+"?mode=ro"+("&immutable=1" if immutable else ""),uri=True)
    db.execute("PRAGMA query_only=ON")
    return db


def sha_file(path):
    h=sha256()
    with open(path,"rb") as f:
        for block in iter(lambda:f.read(1<<20),b""):
            h.update(block)
    return h.hexdigest()


def assert_receipts_drained(db):
    if db.execute("SELECT 1 FROM projected_receipts WHERE key LIKE 'analysis-pending:%' LIMIT 1").fetchone():
        raise ValueError("Outstanding durable analysis; recover and drain before staging")
    from . import backend
    if backend.has_receipt_objects(db) and db.execute("""SELECT 1 FROM receipt_objects r
            LEFT JOIN projected_receipts p ON p.key=r.key WHERE p.key IS NULL OR p.sha256<>r.sha256 LIMIT 1""").fetchone():
        raise ValueError("Outstanding or conflicting native receipts; recover and drain before staging")


DRAIN_PAGE_ROWS = 16384


def assert_receipts_drained_progress(db, progress):
    """Qualify every native acknowledgement in a bounded read-only snapshot.

    Activation holds director exclusion while the caller owns the snapshot.
    Page only identity/digest fields, never historical payloads. A lateral
    indexed probe bounds acknowledgement work per page rather than repeatedly
    joining the full corpus. Progress is emitted after completed checks only.
    """
    if not getattr(db, "read_only", False) or not db.in_transaction:
        raise ValueError("Receipt drain requires a read-only native snapshot")
    if db.execute("SELECT 1 FROM projected_receipts WHERE key LIKE 'analysis-pending:%' LIMIT 1").fetchone():
        raise ValueError("Outstanding durable analysis; recover and drain before staging")
    progress("Analysis obligations checked")
    from . import backend
    if not backend.has_receipt_objects(db):
        return
    last = None
    checked = 0
    while True:
        lower = "WHERE key>%s" if last is not None else ""
        args = (last, DRAIN_PAGE_ROWS) if last is not None else (DRAIN_PAGE_ROWS,)
        count, end, conflict = db.raw.execute("""WITH page AS MATERIALIZED (
            SELECT key,sha256 FROM receipt_objects """ + lower + """
            ORDER BY key LIMIT %s)
            SELECT count(*),max(r.key),bool_or(p.sha256 IS DISTINCT FROM r.sha256)
            FROM page r LEFT JOIN LATERAL (
                SELECT sha256 FROM projected_receipts WHERE key=r.key LIMIT 1
            ) p ON true""", args).fetchone()
        if conflict:
            raise ValueError("Outstanding or conflicting native receipts; recover and drain before staging")
        if not count:
            break
        if end is None or end == last or not 0 < count <= DRAIN_PAGE_ROWS:
            raise ValueError("Invalid native receipt drain page")
        last = end
        checked += count
        progress(f"Receipt acknowledgements {checked:,} checked")
        if count < DRAIN_PAGE_ROWS:
            break


def assert_drained(db):
    if db.execute("SELECT mode FROM director").fetchone()[0]!="stopped":
        raise ValueError("Stop and drain ATHENA before staging a migration")
    assert_receipts_drained(db)
    for table,state in (("trials","state"),("research_jobs","state"),("meta_trial_reviews","state")):
        if db.execute(f"SELECT count(*) FROM {quote(table)} WHERE {quote(state)}='running'").fetchone()[0]:
            raise ValueError("Outstanding durable claims; recover and drain before staging")


def snapshot(base):
    """A stopped, drained source snapshot; preserve original database and journals."""
    base=Path(base)
    from . import backend
    with (workspace.exclusive(base,"dashboard"),workspace.exclusive(base),backend.transition(base),
          resilience.admission(base/"control-admission.lock",priority=True,deadline=time.monotonic()+20)):
        if backend.name(base)!="sqlite": raise ValueError("Use the authoritative PostgreSQL checkpoint")
        return snapshot_locked(base)


def snapshot_locked(base):
    """Caller holds all lifecycle and authority exclusion locks."""
    with closing(read_only(base/"director.db")) as source:
        assert_drained(source)
        journal=base/result_journal.DIRECTORY
        if journal.is_symlink() or (journal.exists() and any(journal.glob("*/*.json"))):
            raise ValueError("Pending journal evidence; replay before staging")
        root=result_journal.private_directory(base/"storage-staging")
        target=Path(tempfile.mkdtemp(prefix="snapshot-",dir=root))
        result_journal.sync_directory(root)
        path=target/"director.db"
        with closing(sqlite3.connect(path)) as destination:
            source.backup(destination)
            destination.execute("PRAGMA journal_mode=DELETE")
            assert_drained(destination)
            if destination.execute("PRAGMA integrity_check").fetchone()[0]!="ok":
                raise ValueError("Snapshot integrity check failed")
            if destination.execute("PRAGMA foreign_key_check").fetchone():
                raise ValueError("Source contains unresolved foreign-key violations")
        with open(path,"rb") as stream:
            os.fsync(stream.fileno())
        result_journal.sync_directory(target)
        return path


def table_specs(db):
    """Retain schema SQL and row identity; detect dynamic mixed SQLite types."""
    definitions=[list(row) for row in db.execute(
        "SELECT type,name,tbl_name,sql FROM sqlite_schema WHERE sql IS NOT NULL ORDER BY type,name")]
    specs=[]
    for kind,table,_,ddl in definitions:
        if kind!="table": continue
        if table.startswith("sqlite_") and table!="sqlite_sequence": continue
        if table=="_athena_manifest": raise ValueError("Reserved migration table name")
        info=list(db.execute(f"PRAGMA table_xinfo({quote(table)})"))
        if any(r[6] for r in info): raise ValueError("Unsupported generated or hidden column")
        columns=[r[1] for r in info]
        if "_athena_rowid" in columns: raise ValueError("Reserved migration column name")
        for column in columns: quote(column)
        flags=db.execute("SELECT wr FROM pragma_table_list WHERE schema='main' AND name=?",(table,)).fetchone()
        without=bool(flags[0])
        if without:
            pk=sorted((r[5],r[1]) for r in db.execute(f"PRAGMA table_info({quote(table)})") if r[5])
            order=",".join(quote(name) for _,name in pk)
            select=f"SELECT * FROM {quote(table)} ORDER BY {order}"
        else:
            if {"rowid","_rowid_","oid"}&{c.lower() for c in columns}:
                raise ValueError("Ambiguous SQLite rowid alias")
            select=f"SELECT _rowid_,* FROM {quote(table)} ORDER BY _rowid_"
        kinds=[set() for _ in columns]
        for row in db.execute(select):
            values=row if without else row[1:]
            for i,v in enumerate(values):
                if v is not None:
                    kinds[i].add("encoded" if isinstance(v,str) and "\x00" in v else
                                 {int:"integer",float:"real",str:"text",bytes:"blob"}[type(v)])
        mapping={"integer":"BIGINT","real":"DOUBLE PRECISION","text":"TEXT","blob":"BYTEA"}
        types=[mapping.get(next(iter(k)),"ENCODED") if len(k)==1 else "TEXT" if not k else "ENCODED" for k in kinds]
        specs.append(dict(table=table,columns=columns,types=types,without_rowid=without,select=select))
    return definitions,specs


def rows(db,spec):
    for index,row in enumerate(db.execute(spec["select"]),1):
        yield (index,*row) if spec["without_rowid"] else tuple(row)


def encoded(row,spec):
    return (row[0],*(canonical(tag(v)) if t=="ENCODED" and v is not None else v
                     for t,v in zip(spec["types"],row[1:])))


def decoded(row,spec):
    return (row[0],*(untag(v) if t=="ENCODED" and v is not None else v
                     for t,v in zip(spec["types"],row[1:])))


def fingerprint(iterable):
    h=sha256()
    count=0
    for row in iterable:
        h.update(canonical([tag(v) for v in row])+b"\n")
        count+=1
    return dict(rows=count,sha256=h.hexdigest())


def ddl(spec,binary):
    types={"BYTEA":binary,"ENCODED":binary}
    return '"_athena_rowid" BIGINT PRIMARY KEY,'+",".join(
        quote(c)+" "+types.get(t,t) for c,t in zip(spec["columns"],spec["types"]))


def qualified_snapshot(path):
    """Hash the immutable snapshot before and after import; fail closed on change."""
    path=Path(path)
    if path.is_symlink() or not path.is_file():
        raise ValueError("Expected a regular snapshot")
    if any(Path(str(path)+suffix).exists() for suffix in ("-wal","-journal","-shm")):
        raise ValueError("Snapshot has mutable SQLite sidecars; create a drained snapshot first")
    return sha_file(path)


def postgres_stage(path,dsn,schema):
    """Create a NEW schema in one transaction; COPY and verify all rows.
    
    Staged tables preserve native types and exact dynamic mixed values, but
    do not yet implement operational constraints, triggers or scheduler SQL.
    """
    import psycopg
    if not schema.startswith("athena_stage_"):
        raise ValueError("Use a new athena_stage_ schema")
    target=quote(schema)
    before=qualified_snapshot(path)
    with closing(read_only(path,immutable=True)) as source:
        definitions,specs=table_specs(source)
        manifest=dict(format=1,source_sha256=before,source_schema=definitions,authority="staged-only",tables={})
        with psycopg.connect(dsn,connect_timeout=5) as sink:
            sink.execute("SET LOCAL synchronous_commit = on")
            if sink.execute("SHOW fsync").fetchone()[0]!="on":
                raise ValueError("PostgreSQL fsync must be enabled")
            sink.execute("CREATE SCHEMA "+target)
            for spec in specs:
                name=target+"."+quote(spec["table"])
                sink.execute("CREATE TABLE "+name+"("+ddl(spec,"BYTEA")+")")
                with sink.cursor().copy("COPY "+name+" FROM STDIN") as copy:
                    for row in rows(source,spec):
                        copy.write_row(encoded(row,spec))
                expected=fingerprint(rows(source,spec))
                # Server-side cursor bounds the driver's readback buffer.
                with sink.cursor(name="athena_verify") as cursor:
                    cursor.execute("SELECT * FROM "+name+' ORDER BY "_athena_rowid"')
                    actual=fingerprint(decoded(row,spec) for row in cursor)
                if expected!=actual:
                    raise ValueError("PostgreSQL row verification failed: "+spec["table"])
                manifest["tables"][spec["table"]]=dict(expected,columns=spec["columns"],types=spec["types"],
                    without_rowid=spec["without_rowid"])
            if before!=qualified_snapshot(path):
                raise ValueError("Migration snapshot changed")
            sink.execute("CREATE TABLE "+target+'."_athena_manifest"(manifest TEXT NOT NULL)')
            sink.execute("INSERT INTO "+target+'."_athena_manifest" VALUES(%s)',(canonical(manifest).decode(),))
    return manifest


def parquet_stage(path,output):
    """Build verified columnar files without attaching the mutable ledger."""
    import duckdb
    output=Path(output)
    output.mkdir(mode=0o700,exist_ok=False)
    before=qualified_snapshot(path)
    manifest=dict(format=1,source_sha256=before,authority="derived-only",tables={})
    selected={"trials","research_jobs","meta_trial_reviews","discovery_measurements","projected_receipts",
              "evidence_objects","receipt_objects","rule_evidence","observed","cross_checks"}
    with closing(read_only(path,immutable=True)) as source, closing(duckdb.connect(":memory:")) as sink:
        sink.execute("SET threads=2")
        _,specs=table_specs(source)
        for spec in specs:
            if spec["table"] not in selected: continue
            name=quote(spec["table"])
            sink.execute("CREATE TABLE "+name+"("+ddl(spec,"BLOB")+")")
            cursor=source.execute(spec["select"])
            index=0
            while batch:=cursor.fetchmany(512):
                values=[]
                for row in batch:
                    index+=1
                    values.append(encoded((index,*row) if spec["without_rowid"] else tuple(row),spec))
                sink.executemany("INSERT INTO "+name+" VALUES("+",".join(["?"]*(len(spec["columns"])+1))+")",values)
            file=output/(spec["table"]+".parquet")
            sink.execute("COPY "+name+" TO ? (FORMAT PARQUET, COMPRESSION ZSTD)",[str(file)])
            sink.execute('SELECT * FROM read_parquet(?) ORDER BY "_athena_rowid"',[str(file)])
            def readback():
                while batch:=sink.fetchmany(512):
                    yield from (decoded(row,spec) for row in batch)
            expected=fingerprint(rows(source,spec))
            if expected!=fingerprint(readback()):
                raise ValueError("Parquet round-trip verification failed: "+spec["table"])
            manifest["tables"][spec["table"]]=dict(expected,file_sha256=sha_file(file),
                columns=spec["columns"],types=spec["types"])
            with file.open("rb") as f:
                os.fsync(f.fileno())
            sink.execute("DROP TABLE "+name)
    if before!=qualified_snapshot(path):
        raise ValueError("Analytics snapshot changed")
    # A manifest exists only after all selected files were verified.
    with (output/"manifest.json").open("xb") as f:
        f.write(canonical(manifest))
        f.flush()
        os.fsync(f.fileno())
    result_journal.sync_directory(output)
    result_journal.sync_directory(output.parent)
    return manifest


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="command",required=True)
    snap=sub.add_parser("snapshot")
    snap.add_argument("--base",type=Path)
    pg=sub.add_parser("postgres")
    pg.add_argument("snapshot",type=Path)
    pg.add_argument("--schema",required=True)
    pq=sub.add_parser("parquet")
    pq.add_argument("snapshot",type=Path)
    pq.add_argument("output",type=Path)
    args=parser.parse_args()
    if args.command=="snapshot":
        print(snapshot(args.base or workspace.home()))
    elif args.command=="postgres":
        # A DSN may include secrets; never print it or accept it on argv.
        dsn=os.environ.get("ATHENA_STAGE_POSTGRES_DSN")
        if not dsn: parser.error("Set ATHENA_STAGE_POSTGRES_DSN in the environment")
        print(json.dumps(postgres_stage(args.snapshot,dsn,args.schema),indent=2))
    else:
        print(json.dumps(parquet_stage(args.snapshot,args.output),indent=2))


if __name__=="__main__":
    main()
