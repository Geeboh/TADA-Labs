"""Read-only qualification of content-addressed result factoring.

No evidence is rewritten or exported. Sample completed trial rows and their
matching direct receipts in one snapshot. Verify current raw bytes and the
exact receipt reconstruction before reporting potential logical savings.
"""
from contextlib import closing
from hashlib import sha256
import json
import time
import zlib

from . import backend, doctor_verify, ledger, result_journal as journal

MAX_ROWS=4096
MAX_BYTES=64 << 20


def factor(key,checksum,record):
    backend.verify_receipt_record(key,checksum,record)
    raw=record.encode("ascii")
    envelope=journal.decode_record(raw,key)
    body=envelope["body"]
    if not isinstance(body,dict) or "result" not in body:
        raise ValueError("Sampled receipt has no result payload")
    payload=journal.encode(body.pop("result"))
    reference=sha256(payload).hexdigest()
    # Keep the reference outside the original envelope so reconstruction
    # cannot confuse it with a legitimate result or original body field.
    factored=journal.encode([envelope,reference])
    saved,expected=json.loads(factored)
    if sha256(payload).hexdigest()!=expected:
        raise ValueError("Content-addressed payload differs")
    saved["body"]["result"]=json.loads(payload)
    restored=journal.encode(saved)
    if restored!=raw:
        raise ValueError("Receipt factoring is not byte-exact")
    backend.verify_receipt_record(key,checksum,restored.decode("ascii"))
    return payload,factored


def profile(base, limit=512):
    if type(limit) is not int or not 1<=limit<=MAX_ROWS:
        raise ValueError("Invalid evidence sample limit")
    counts=dict(trials=0,receipts=0,matching_payloads=0,source_bytes=0,
                unique_payload_bytes=0,unique_payloads=0,reference_bytes=0,
                envelope_bytes=0,compressed_payload_bytes=0)
    seen=set()
    started=time.monotonic()
    def payload(raw):
        key=sha256(raw).hexdigest()
        counts["reference_bytes"]+=64 # hex SHA-256, excluding index/row storage
        if key not in seen:
            packed=zlib.compress(raw,1)
            if zlib.decompress(packed)!=raw:
                raise ValueError("Compression round trip differs")
            seen.add(key)
            counts["unique_payloads"]+=1
            counts["unique_payload_bytes"]+=len(raw)
            counts["compressed_payload_bytes"]+=len(packed)
        return key
    with closing(ledger.connect(base,read_only=True,timeout=.25,statement_timeout=10)) as db:
        db.execute("BEGIN")
        native=hasattr(db,"stream")
        receipts=backend.has_receipt_objects(db)
        join=("LEFT JOIN receipt_objects r ON r.key='trial:'||t.id||':'||CAST(t.attempts AS TEXT) "
              "LEFT JOIN projected_receipts p ON p.key=r.key") if receipts else ""
        fields="r.key,r.sha256,r.record,p.sha256" if receipts else "NULL,NULL,NULL,NULL"
        query=f"""SELECT t.id,t.lab,t.number,t.result,t.digest,{fields}
                  FROM trials t {join} WHERE t.state='done'
                  ORDER BY t.rowid DESC LIMIT ?"""
        rows=db.stream(query,(limit,),fetch_rows=1) if native else db.execute(query,(limit,))
        byte_limit=False
        with closing(rows):
            for identity,lab,number,raw,digest,key,checksum,record,ack in rows:
                b=raw.encode("utf8") if isinstance(raw,str) else b""
                volume=len(b)+(len(record.encode("utf8")) if isinstance(record,str) else 0)
                if counts["source_bytes"]+volume>MAX_BYTES:
                    byte_limit=True
                    break
                doctor_verify.verify_trial(identity,lab,number,raw,digest)
                trial_hash=payload(b)
                counts["source_bytes"]+=volume
                counts["trials"]+=1
                if key is not None:
                    if ack!=checksum:
                        raise ValueError("Sampled completed trial receipt acknowledgement differs")
                    body,header=factor(key,checksum,record)
                    receipt_hash=payload(body)
                    counts["matching_payloads"]+=int(receipt_hash==trial_hash)
                    counts["receipts"]+=1
                    # The factored envelope already includes the receipt's hex
                    # reference: avoid counting it twice.
                    counts["reference_bytes"]-=64
                    counts["envelope_bytes"]+=len(header)
    counts["factored_logical_bytes"]=counts["unique_payload_bytes"]+counts["reference_bytes"]+counts["envelope_bytes"]
    counts["compressed_logical_bytes"]=counts["compressed_payload_bytes"]+counts["reference_bytes"]+counts["envelope_bytes"]
    return dict(counts,backend="postgresql" if native else "sqlite",limit=limit,byte_limit=byte_limit,
                seconds=round(time.monotonic()-started,3),
                boundary="Latest completed rows and matching direct receipts only; byte limit excludes the first unprocessed row. Exact sampled payload/receipt reconstruction; no physical disk or full migration estimate. Excludes indexes, durable storage overhead and legacy archive objects. No authoritative writes.")
