"""Disposable native scale gate; authentic synthetic pointers, not real archive files."""
from contextlib import closing
import json
import os
from pathlib import Path
import resource
import sqlite3
import sys
import tempfile
import time
from types import SimpleNamespace
import uuid

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from athena import cold_qualification as cq, cold_storage as cold, doctor_verify as v

TRIALS=134458
RECEIPTS=1713321
LIMITS={"trials":TRIALS,"receipts":RECEIPTS}
KEY=b"scale-fixture-only-key".ljust(32,b"!")
AUTH="synthetic-scale-fixture"
FILE="a"*64
CHECK="b"*64
VALIDATOR=v.contract()


def pointer(kind,identity,meta):
    return cold.pointer_text(KEY,AUTH,dict(kind=kind,id=identity,meta=meta,file=FILE,
        object=CHECK,sha=CHECK,bytes=4096,chars=4096,projection={},lengths={},
        header="",validator=VALIDATOR,compact=True))


def seed(raw,schema):
    registry=cold.aux(schema)
    versions=cold.tracking.aux(schema)
    raw.execute(f'CREATE SCHEMA "{schema}"')
    raw.execute("CREATE SCHEMA "+registry)
    raw.execute("CREATE SCHEMA "+versions)
    raw.execute(f'SET search_path TO "{schema}",pg_catalog')
    raw.execute("CREATE TABLE trials(rowid bigint UNIQUE,id text PRIMARY KEY,lab text,number bigint,digest text,result text,state text)")
    raw.execute("CREATE TABLE receipt_objects(rowid bigint UNIQUE,key text PRIMARY KEY,sha256 text,record text)")
    raw.execute("CREATE TABLE projected_receipts(key text PRIMARY KEY,sha256 text)")
    raw.execute("CREATE TABLE evidence_objects(key text PRIMARY KEY)")
    raw.execute(f"CREATE TABLE {registry}.refs(kind text,identity text,stamp text,metadata text,pointer text,raw_bytes bigint,mac text,PRIMARY KEY(kind,identity,stamp))")
    raw.execute(f"CREATE TABLE {versions}.versions(kind text,identity text,stamp uuid,PRIMARY KEY(kind,identity))")
    with raw.cursor() as cur:
        with cur.copy("COPY trials FROM STDIN") as copy:
            for i in range(1,TRIALS+1):
                identity=f"trial-{i:09d}"
                copy.write_row((i,identity,"LAB-001",i,CHECK,pointer("trials",identity,["LAB-001",i,CHECK]),"done"))
        with cur.copy("COPY receipt_objects FROM STDIN") as copy:
            for i in range(1,RECEIPTS+1):
                identity=f"receipt-{i:09d}"
                copy.write_row((i,identity,CHECK,pointer("receipts",identity,[CHECK])))
    raw.execute("INSERT INTO projected_receipts SELECT key,sha256 FROM receipt_objects")
    raw.execute("INSERT INTO evidence_objects SELECT key FROM receipt_objects WHERE rowid%97=0")
    raw.execute(f"INSERT INTO {versions}.versions SELECT 'receipts',key,'00000000-0000-0000-0000-000000000001'::uuid FROM receipt_objects WHERE rowid<=707459")
    raw.execute(f"INSERT INTO {registry}.refs SELECT 'receipts',key,CASE WHEN rowid<=707459 THEN '00000000-0000-0000-0000-000000000001' ELSE 'pristine' END,'[]',record,4096,'fixture-unused' FROM receipt_objects WHERE rowid<=1146086")
    for table in ("trials","receipt_objects","projected_receipts","evidence_objects",versions+".versions",registry+".refs"):
        raw.execute("ANALYZE "+table)


def walk_baseline(db,reader,kind):
    last=count=unique=0
    sql=cold._queries(db,kind)
    while True:
        rows=db.raw.execute(sql,(last,cold.BATCH)).fetchall()
        if not rows:break
        for row in rows:
            ref=cold._ref(reader,kind,row)
            assert ref is not None and ref[1]["validator"]==reader.validator
            unique+=int(kind=="trials" or row[4] is None)
            count+=1
        last=rows[-1][0]
    assert count==LIMITS[kind]
    return unique,count


def plan(db,kind):
    sql=cq.query(db,kind)
    def nodes(p):
        yield p
        for child in p.get("Plans",[]):yield from nodes(child)
    for start in (0,LIMITS[kind]//2,LIMITS[kind]-1024):
        result=db.raw.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) "+sql,(start,512)).fetchone()[0][0]
        probes=[p for p in nodes(result["Plan"]) if p.get("Relation Name") in ("versions","refs")]
        assert all(p.get("Actual Loops",0)==0 for p in probes),[(p.get("Relation Name"),p.get("Actual Loops")) for p in probes]
        assert result["Plan"]["Actual Rows"]==512
        print(json.dumps(dict(kind=kind,start=start,ms=result["Execution Time"],registry_probes=0,
            shared_hit=result["Plan"].get("Shared Hit Blocks",0),
            shared_read=result["Plan"].get("Shared Read Blocks",0))),flush=True)


def main():
    import psycopg
    from psycopg.conninfo import conninfo_to_dict
    dsn=os.environ["ATHENA_TEST_POSTGRES_DSN"]
    info=conninfo_to_dict(dsn)
    if (os.environ.get("ATHENA_SCALE_FIXTURE")!="1" or info.get("host")!="127.0.0.1"
            or info.get("dbname")!="postgres" or info.get("user")!="postgres"):
        raise SystemExit("Disposable localhost CI fixture required")
    schema="athena_native_"+uuid.uuid4().hex
    with psycopg.connect(dsn,autocommit=True,cursor_factory=psycopg.ClientCursor) as raw:
        try:
            raw.execute("SET jit=off")
            raw.execute("SET statement_timeout='180s'")
            t=time.monotonic()
            seed(raw,schema)
            print(f"Fixture cardinality: {TRIALS} trials, {RECEIPTS} receipts; setup {time.monotonic()-t:.2f}s",flush=True)
            db=SimpleNamespace(raw=raw,schema=schema,authority_id=AUTH,cold_payloads=True,
                               read_only=True,_snapshot=True)
            reader=SimpleNamespace(db=db,key=KEY,validator=VALIDATOR,manifests=lambda:{FILE:(4096,1,4096)})
            ctx=cq.context(reader,"scale-epoch")
            inventory=cq._fingerprint(sorted(reader.manifests().items()))
            with tempfile.TemporaryDirectory() as directory,closing(sqlite3.connect(Path(directory)/"proofs")) as store:
                store.execute("PRAGMA journal_mode=DELETE")
                store.execute("PRAGMA synchronous=FULL")
                store.execute("CREATE TABLE proofs(authority TEXT,kind TEXT,identity TEXT,fingerprint TEXT,checked INT,mac TEXT,PRIMARY KEY(authority,kind,identity)) WITHOUT ROWID")
                cache=v.Proofs(store,KEY,"scale-authority")
                raw.execute("BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY")
                try:
                    for kind in LIMITS:plan(db,kind)
                    times=[]
                    expected=(TRIALS,TRIALS,RECEIPTS-RECEIPTS//97,RECEIPTS)
                    for label in ("baseline","candidate-cold","candidate-warm","baseline"):
                        begin=time.monotonic();counts=[]
                        for kind in LIMITS:
                            if label=="baseline":
                                counts.extend(walk_baseline(db,reader,kind))
                            else:
                                counts.extend(cq._scan(db,reader,cache,ctx,inventory,kind,None))
                        elapsed=time.monotonic()-begin
                        assert tuple(counts)==expected,(label,counts,expected)
                        assert not cache.disabled
                        times.append(elapsed)
                        print(json.dumps(dict(label=label,seconds=elapsed,counts=counts,rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)),flush=True)
                    assert times[1]<=times[0]*1.05,(times,"cold census regression")
                    assert times[2]<=times[3]*.95,(times,"warm improvement below 5%")
                finally:
                    raw.execute("ROLLBACK")
        finally:
            for name in (schema,schema+"_cold",schema+"_archive"):
                raw.execute(f'DROP SCHEMA IF EXISTS "{name}" CASCADE')


if __name__=="__main__":
    main()
