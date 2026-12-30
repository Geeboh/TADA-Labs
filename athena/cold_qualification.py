"""Authenticated, resumable partition and hot-byte qualification.

No authority writes. One caller-owned snapshot and private proof transaction;
pure bounded workers never touch either connection.
"""
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from contextlib import ExitStack
from hashlib import sha256
from pathlib import Path
from multiprocessing import get_context

from . import cold_storage as cold, doctor_verify as v, result_journal as journal

# Fixed bounded page. A changed/deleted early row may shift later pages; hot
# proofs remain identity-bound and reusable even then.
PARTITION = 512
MAX_WORKERS = 4
PARALLEL_BYTES = 8 << 20
COLUMNS = ("pos,identity,a,b,c,stamp,raw_size,cold_pointer,ref_metadata,ref_pointer,"
           "ref_bytes,ref_mac,stored_size,hot_hash")


def _fingerprint(*parts):
    return sha256(v.packed(parts)).hexdigest()


def context(reader,epoch):
    # Conservative invalidation for any change to this verifier, Parquet
    # reference decoding, reconstruction or source metadata checks.
    code=[sha256(Path(p).read_bytes()).hexdigest() for p in (__file__,cold.__file__)]
    return _fingerprint("parquet-qualification-v1",reader.db.authority_id,epoch,
                        reader.validator,bool(reader.db.cold_payloads),sha256(reader.key).hexdigest(),code)


def queries(db,kind):
    source=cold._queries(db,kind,qualification=True)
    leaf=f"""SELECT q.*,pg_catalog.encode(pg_catalog.sha256(
        pg_catalog.convert_to(row_to_json(q)::text,'UTF8')),'hex') AS leaf
        FROM ({source}) AS q({COLUMNS})"""
    unique="count(*)" if kind=="trials" else "count(*) FILTER (WHERE c IS NULL)"
    summary=f"""SELECT count(*),max(pos),{unique},pg_catalog.encode(pg_catalog.sha256(
        pg_catalog.convert_to(string_agg(leaf,'' ORDER BY pos),'UTF8')),'hex')
        FROM ({leaf}) leaves"""
    return leaf+" ORDER BY pos",summary


def partition_fingerprint(ctx,inventory,count,last,unique,root):
    return _fingerprint(ctx,inventory,count,last,unique,root)


def hot_fingerprint(ctx,kind,row):
    identity,fields,stamp,size,*_=cold._metadata(kind,row[:13])
    actual=row[13]
    maximum=cold.MAX_BYTES if kind=="trials" else journal.MAX_RECORD
    if (type(size) is not int or not 0<size<=maximum
            or not isinstance(actual,str) or not cold.HEX.fullmatch(actual)):
        raise ValueError("Invalid hot evidence length or byte hash")
    return identity,_fingerprint(ctx,kind,identity,fields,stamp,size,actual)


def _validate(item):
    kind,row,raw,identity,fp=item
    if not isinstance(raw,str):
        raise ValueError("Missing hot evidence")
    payload=raw.encode("utf8")
    if len(payload)!=row[6] or sha256(payload).hexdigest()!=row[13]:
        raise ValueError("Hot evidence bytes changed within verification snapshot")
    _,fields,*_=cold._metadata(kind,row[:13])
    check,_=cold.make_record(kind,identity,fields,raw)
    if check["bytes"]!=row[6]:
        raise ValueError("Hot evidence length changed")
    return identity,fp,len(payload)


def _verify_hot(db,kind,cache,progress,pending,pool):
    """Bounded COPY followed by pure validation, with a durable checkpoint."""
    if not pending:
        return
    expected={row[0]:(row,identity,fp) for row,identity,fp in pending}
    items=[]
    for pos,raw in cold._copy_payloads(db,kind,[item[0] for item in pending]):
        if pos not in expected:
            raise ValueError("Hot evidence inventory changed")
        row,identity,fp=expected.pop(pos)
        # Check the actual size before retaining the whole bounded batch.
        if not isinstance(raw,str) or len(raw.encode("utf8"))!=row[6]:
            raise ValueError("Hot evidence length changed")
        items.append((kind,row,raw,identity,fp))
    if expected:
        raise ValueError("Hot evidence inventory changed")
    volume=sum(item[1][6] for item in items)
    parallel=(pool is not None and not getattr(pool,"athena_disabled",False)
              and len(items)>1 and volume>=PARALLEL_BYTES)
    try:
        results=list(pool.map(_validate,items,chunksize=4) if parallel else map(_validate,items))
    except (BrokenProcessPool,OSError):
        if not parallel:
            raise
        # A failed process/IPC is not an evidence rejection. Recheck every
        # item in the current bounded batch serially; no prior proof saved.
        pool.athena_disabled=True
        v.report("Parallel evidence workers unavailable; rechecking batch serially")
        results=list(map(_validate,items))
    # Never publish proof for a partially failed batch.
    verified=[(identity,fp) for identity,fp,_ in results]
    cache.save("parquet-hot-"+kind,verified)
    progress.advance(count=len(verified),payload_bytes=volume)


def _page(db,reader,cache,ctx,kind,rows,progress,pool):
    pending=[]; volume=0; unique=0; sealable=True
    for row in rows:
        ref=cold._ref(reader,kind,row[:13])
        if ref is not None:
            _,f=ref
            if f["validator"]!=reader.validator:
                # Legacy validation needs actual segment/object re-verification
                # on every pass. In prepared-only mode inventory is size-only;
                # even a prior successful revalidation cannot certify that
                # those file bytes are unchanged today. Do not issue a seal.
                sealable=False
                cold.make_record(kind,f["id"],f["meta"],cold.reconstruct(f,reader._object(f)))
            progress.advance(reused=int(f["validator"]==reader.validator))
        else:
            identity,fp=hot_fingerprint(ctx,kind,row)
            if cache.hit("parquet-hot-"+kind,identity,fp):
                progress.advance(reused=1)
            else:
                size=row[6]
                if pending and volume+size>cold.CHUNK_BYTES:
                    _verify_hot(db,kind,cache,progress,pending,pool)
                    pending=[]; volume=0
                pending.append((row,identity,fp))
                volume+=size
        unique+=int(kind=="trials" or row[4] is None)
    _verify_hot(db,kind,cache,progress,pending,pool)
    return unique,sealable


def _scan(db,reader,cache,ctx,inventory,kind,pool):
    table=cold.SPECS[kind][0]
    total=db.raw.execute("SELECT count(*) FROM "+table+
        (" WHERE state='done'" if kind=="trials" else "")).fetchone()[0]
    progress=v.Progress("Parquet qualification "+kind,total)
    leaf,summary=queries(db,kind)
    proof_kind="parquet-partition-"+kind
    last=unique=0
    reused_partitions=verified_partitions=0
    while True:
        start=last
        # Existing key is only a planning hint. New partitions avoid a
        # redundant hash scan; a matching authenticated seal is still needed.
        warm=cache.has(proof_kind,str(start))
        if warm:
            n,end,distinct,root=db.raw.execute(summary,(start,PARTITION)).fetchone()
            if not n:
                break
            if (type(n) is not int or not 0<n<=PARTITION or end<=start
                    or not 0<=distinct<=n or not isinstance(root,str) or not cold.HEX.fullmatch(root)):
                raise ValueError("Invalid Parquet partition summary")
            fp=partition_fingerprint(ctx,inventory,n,end,distinct,root)
            if cache.hit(proof_kind,str(start),fp):
                unique+=distinct
                last=end
                progress.advance(count=n,reused=n)
                reused_partitions+=1
                continue
        rows=db.raw.execute(leaf,(start,PARTITION)).fetchall()
        if not rows:
            if warm:
                raise ValueError("Parquet partition disappeared within snapshot")
            break
        end=rows[-1][0]
        positions=[row[0] for row in rows]
        if len(rows)>PARTITION or positions!=sorted(set(positions)) or positions[0]<=start:
            raise ValueError("Invalid ordered Parquet partition inventory")
        if not all(isinstance(row[-1],str) and cold.HEX.fullmatch(row[-1]) for row in rows):
            raise ValueError("Invalid Parquet partition digest")
        digest=sha256("".join(row[-1] for row in rows).encode("ascii")).hexdigest()
        distinct,sealable=_page(db,reader,cache,ctx,kind,rows,progress,pool)
        actual=partition_fingerprint(ctx,inventory,len(rows),end,distinct,digest)
        if warm and actual!=fp:
            raise ValueError("Parquet partition changed within verification snapshot")
        if sealable:
            cache.save(proof_kind,[(str(start),actual)])
        unique+=distinct
        last=end
        verified_partitions+=1
    progress.emit()
    v.report(f"Parquet {kind}: {reused_partitions:,} authenticated partitions reused; "
             f"{verified_partitions:,} partitions reconciled")
    if progress.count!=total:
        raise ValueError("Cold evidence inventory changed")
    return unique,progress.reused


def verify(db,reader,cache,epoch):
    """Caller checked current file inventory; never replace that check."""
    if not (getattr(db,"read_only",False) and getattr(db,"_snapshot",False)):
        raise ValueError("Partition qualification requires read-only snapshot")
    ctx=context(reader,epoch)
    # Include membership and contents of the current segment registry. A
    # registry addition conservatively invalidates earlier partition seals;
    # row-level proofs and existing archive references can still be reused.
    inventory=_fingerprint(sorted(reader.manifests().items()))
    from . import qualification
    workers=qualification.workers(MAX_WORKERS)
    counts=[]; reused=0
    # spawn, never fork a process owning a live PostgreSQL/SQLite connection.
    # The pool is lazy: small or fully reused partitions start no workers.
    with ExitStack() as stack:
        pool=None
        if workers>1:
            try:
                pool=stack.enter_context(ProcessPoolExecutor(max_workers=workers,mp_context=get_context("spawn")))
            except (OSError,NotImplementedError):
                v.report("Parallel evidence workers unavailable; using serial verification")
        for kind in cold.SPECS:
            count,hits=_scan(db,reader,cache,ctx,inventory,kind,pool)
            counts.append(count)
            reused+=hits
    return *counts,reused
