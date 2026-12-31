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
import time

from . import cold_storage as cold, doctor_verify as v, result_journal as journal, proof_compat

# Fixed bounded page. A changed/deleted early row may shift later pages; hot
# proofs remain identity-bound and reusable even then.
PARTITION = 512
MAX_WORKERS = 4
PARALLEL_BYTES = 8 << 20
SEAL_BATCH = 16


def _fingerprint(*parts):
    return sha256(v.packed(parts)).hexdigest()


def context(reader,epoch):
    # Conservative invalidation for any change to this verifier, Parquet
    # reference decoding, reconstruction or source metadata checks.
    code=[proof_compat.source_digest(p) for p in (__file__,cold.__file__)]
    return _fingerprint("parquet-qualification-v1",reader.db.authority_id,epoch,
                        reader.validator,bool(reader.db.cold_payloads),sha256(reader.key).hexdigest(),code)


def query(db,kind):
    # Exactly one indexed metadata census per page, including on a cache miss.
    # No SQL JSON serialization, window aggregation or hot-table rejoin.
    return cold._queries(db,kind,qualification=True)


def hot_query(kind):
    table,_,column=cold.SPECS[kind]
    # Parameterized unique rowid probes, restricted to actual hot identities.
    # OFFSET 0 prevents a whole corpus hash/merge scan for a small batch.
    return f"""SELECT wanted.pos,h.bytes,h.fingerprint FROM
        unnest(%s::bigint[]) AS wanted(pos) JOIN LATERAL (
          SELECT octet_length({column}) AS bytes,
            pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to({column},'UTF8')),'hex') AS fingerprint
          FROM {table} WHERE rowid=wanted.pos OFFSET 0
        ) h ON true ORDER BY wanted.pos"""


def _windows(rows,kind):
    """Split one metadata fetch by bytes without refetching overlapping rows."""
    window=[]; volume=0
    maximum=cold.MAX_BYTES if kind=="trials" else journal.MAX_RECORD
    for row in rows:
        size=0
        if row[7] is None and row[9] is None:
            size=row[6]
            if type(size) is not int or not 0<size<=maximum:
                raise ValueError("Invalid hot evidence length")
        if window and volume+size>cold.CHUNK_BYTES:
            yield window
            window=[]; volume=0
        window.append(row); volume+=size
    if window:
        yield window


def _attach_hashes(db,kind,rows,metrics):
    """Hash only truly hot rows in byte-bounded batches in the same snapshot."""
    hashes={}
    pending=[]; volume=0
    maximum=cold.MAX_BYTES if kind=="trials" else journal.MAX_RECORD
    def flush():
        if not pending:
            return
        expected={row[0]:row[6] for row in pending}
        started=time.monotonic()
        for pos,size,fingerprint in db.raw.execute(hot_query(kind),(list(expected),)):
            if (pos not in expected or size!=expected.pop(pos)
                    or not isinstance(fingerprint,str) or not cold.HEX.fullmatch(fingerprint)):
                raise ValueError("Hot evidence fingerprint inventory differs")
            hashes[pos]=fingerprint
        metrics["hash_seconds"]+=time.monotonic()-started
        metrics["hash_batches"]+=1
        metrics["hash_bytes"]+=sum(row[6] for row in pending)
        if expected:
            raise ValueError("Missing hot evidence fingerprint")
    for row in rows:
        if row[7] is not None or row[9] is not None:
            continue
        size=row[6]
        if type(size) is not int or not 0<size<=maximum:
            raise ValueError("Invalid hot evidence length")
        if pending and volume+size>cold.CHUNK_BYTES:
            flush()
            pending=[]; volume=0
        pending.append(row); volume+=size
    flush()
    return [(*row,hashes.get(row[0])) for row in rows]


def root(rows):
    # Canonical JSON framing is unambiguous and includes every metadata field
    # and the actual current hot byte hash. Ordered rows bind positions.
    return sha256(v.packed(rows)).hexdigest()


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


def _scan(db,reader,cache,ctx,inventory,kind,pool,hot_ctx=None):
    table=cold.SPECS[kind][0]
    total=db.raw.execute("SELECT count(*) FROM "+table+
        (" WHERE state='done'" if kind=="trials" else "")).fetchone()[0]
    progress=v.Progress("Parquet qualification "+kind,total)
    sql=query(db,kind)
    proof_kind="parquet-partition-"+kind
    last=unique=0
    reused_partitions=verified_partitions=0
    seals=[]
    metrics=dict(metadata_seconds=0.,hash_seconds=0.,root_seconds=0.,
                 validation_seconds=0.,checkpoint_seconds=0.,metadata_pages=0,
                 hash_batches=0,hash_bytes=0,checkpoint_batches=0)
    def save():
        if seals:
            started=time.monotonic()
            cache.save(proof_kind,seals)
            metrics["checkpoint_seconds"]+=time.monotonic()-started
            metrics["checkpoint_batches"]+=1
            seals.clear()
    try:
        while True:
            start=last
            started=time.monotonic()
            rows=db.raw.execute(sql,(start,PARTITION)).fetchall()
            metrics["metadata_seconds"]+=time.monotonic()-started
            if not rows:
                break
            metrics["metadata_pages"]+=1
            end=rows[-1][0]
            positions=[row[0] for row in rows]
            if len(rows)>PARTITION or positions!=sorted(set(positions)) or positions[0]<=start:
                raise ValueError("Invalid ordered Parquet partition inventory")
            for window in _windows(rows,kind):
                start=last
                end=window[-1][0]
                rows_with_hash=_attach_hashes(db,kind,window,metrics)
                started=time.monotonic()
                distinct=sum(kind=="trials" or row[4] is None for row in rows_with_hash)
                fp=partition_fingerprint(ctx,inventory,len(rows_with_hash),end,distinct,root(rows_with_hash))
                metrics["root_seconds"]+=time.monotonic()-started
                started=time.monotonic()
                if cache.hit(proof_kind,str(start),fp):
                    progress.advance(count=len(rows_with_hash),reused=len(rows_with_hash))
                    reused_partitions+=1
                else:
                    actual,sealable=_page(db,reader,cache,hot_ctx or ctx,kind,rows_with_hash,progress,pool)
                    if actual!=distinct:
                        raise ValueError("Parquet partition counts differ")
                    if sealable:
                        seals.append((str(start),fp))
                    verified_partitions+=1
                metrics["validation_seconds"]+=time.monotonic()-started
                if len(seals)>=SEAL_BATCH:
                    save()
                unique+=distinct
                last=end
        if progress.count!=total:
            raise ValueError("Cold evidence inventory changed")
        save()
        progress.emit()
        v.report(f"Parquet {kind}: {reused_partitions:,} authenticated partitions reused; "
                 f"{verified_partitions:,} partitions reconciled")
        return unique,progress.reused
    finally:
        # No extra authority queries or payloads in telemetry. Pending seals
        # are deliberately discarded on failure; hot batch proofs are durable.
        v.report("Parquet "+kind+" profile: "+", ".join(
            f"{name}={value:.3f}" if isinstance(value,float) else f"{name}={value}"
            for name,value in metrics.items()))


def hot_context(reader,epoch,current):
    """Reuse PR97 hot proofs only for these exact equivalent reviewed paths.

    The old partition roots are deliberately never reused. Current bytes,
    validator, authority, mutation epoch, archive mode and key still bind
    every hot proof; any future implementation change falls back to a new
    namespace. No cache record is imported without the existing HMAC check.
    """
    import inspect
    expected = {
        "_fingerprint":"bce3c9aec6daa25b6737ab8094f400f5d9d48fe59b0c4e5355f09c6aa987adb8",
        "query":"cfa6700a1ae7599b44b2e3a282ed6cbd25a68d5e1e86f9efd64608d0af8d548b",
        "hot_query":"3fd083354d352005f323d518cf29a867bbbae539db1e40aa57cef81a1d207883",
        "_windows":"1b4b38d955164dc049b87fa85db47657eed355b18db864e3175e8f57d5ca6819",
        "_attach_hashes":"099803e3c59560734c1d898145c378145919d30d7c7d33db450526e3e94feb51",
        "hot_fingerprint":"cdbdd7c1d6a9a21569695c0a9bf4cdd86327599f228513a0ef58cb7a18da7360",
        "_validate":"9085f4996e56bf860b2a510e2244784024f19cb6034409f970ea7ea78ccd0f62",
        "_verify_hot":"768432282b78a93bec27c61d3320493ffc996287bae013fdfffcd6f1fa906395",
        "_page":"3a8411916feb61a30ced9b3d9d058e8d184702bd56f35fa9bc01f5e118910efc",
        "_scan":"7faa74cdf826b6e9e43c8dc370f4f34461ad096648e180bedf460c3e538256a5",
    }
    # The second exact source identity separates sealed cold admission from
    # physical scrubs; hot-byte validation and metadata extraction are unchanged.
    # Never alias its partition context, only the independent hot proofs.
    if proof_compat.source_digest(cold.__file__) not in (
            "cd8ced901fd4920c96339c0f0fb38e8f87e682beccaa9b4790bee32695dd6d80",
            "73cab694c6b48b4d8519719d8ed4d3bc7e0d1e42e42cacdb183e762e23de5a93"):
        return current
    try:
        if any(sha256(inspect.getsource(globals()[name]).encode()).hexdigest()!=digest
               for name,digest in expected.items()):
            return current
    except (OSError,TypeError,KeyError):
        return current
    return _fingerprint("parquet-qualification-v1",reader.db.authority_id,epoch,
                        reader.validator,bool(reader.db.cold_payloads),sha256(reader.key).hexdigest(),[
                            "01049083bb988a5d85589eb894ab875d0603311c1cdb7cb9f2a3fe7c4023eb01",
                            "6bff8b7c6c9ad06922a728dbd1137d2d8b6b0d8b7ca02ebf6a82380d5fce7786"])


def verify(db,reader,cache,epoch):
    """Caller checked current file inventory; never replace that check."""
    if not (getattr(db,"read_only",False) and getattr(db,"_snapshot",False)):
        raise ValueError("Partition qualification requires read-only snapshot")
    ctx=context(reader,epoch)
    hot_ctx=hot_context(reader,epoch,ctx)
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
            count,hits=_scan(db,reader,cache,ctx,inventory,kind,pool,hot_ctx)
            counts.append(count)
            reused+=hits
    return *counts,reused
