"""Compile the same byte stream for reconstruction or an earlier mask query.

Bytes are interpreted as 2x4 masks as a workload, including non-geographic files.
No interpretation of their original meaning is implied. Never train on these scores.
"""
from collections import Counter
from hashlib import sha256

from . import codec, halfbyte
from .cycle import frozen


def structure(data):
    """Find a repeated spacing on the first 4096 bytes and try it on the next 4096."""
    if len(data) < 8192:
        return {"status": "short", "tested_bytes": 0}

    def hits(chunk, step):
        return sum(a == b for a, b in zip(chunk[256:], chunk[256-step:len(chunk)-step], strict=True))

    a, b = data[:4096], data[4096:8192]
    choices = [(hits(a, d), d) for d in (1, 2, 3, 4, 8, 12, 16, 24, 32, 48, 64, 128, 256)]
    peak = max(n for n, d in choices)
    ties = [d for n, d in choices if n == peak]
    d = min(ties)
    return dict(status="diagnostic", compared_pairs_per_window=3840, tested_bytes=8192,
                chosen_stride=d, compared=[list(pair) for pair in choices], ties=ties,
                next_window_hits=hits(b, d), next_window_lag1_hits=hits(b, 1))


def plan(decoder):
    """Compile shortest certain length by raw byte, preserving both query semantics."""
    answers = halfbyte.query_tables()
    encode = halfbyte.inverse(decoder)
    lengths = {}
    for q in ("crossing", "count", "both"):
        first = [8] * 256
        for k in reversed(range(9)):
            size = 256 >> k
            for offset in range(0, 256, size):
                masks = decoder[offset:offset+size]
                if len({answers[q][x] for x in masks}) == 1:
                    for x in masks:
                        first[x] = k
        lengths[q] = first
    return encode, lengths


def evaluate(cases, decoder):
    """Frozen, reversible transform with shared tables or a charged inline table."""
    ids = frozen()
    encode, lengths = plan(decoder)
    rows = {}
    for name, data in sorted(cases.items()):
        codes = data.translate(encode)
        if codes.translate(decoder) != data:
            raise ValueError("invalid purpose layout")
        histogram = Counter(data)
        queries = {}
        for q, first in lengths.items():
            hits = Counter()
            for byte, count in histogram.items():
                hits[first[byte]] += count
            at = [hits[i] for i in range(9)]
            rounds = [sum(at[k+1:]) for k in range(8)]
            queries[q] = dict(first_exact=at, known_after_four=sum(at[:5]),
                              logical_bits=sum(rounds),
                              padded_round_bytes=sum((n+7)//8 for n in rounds))
        original = codec.encode(data, ids=ids)
        modified = codec.encode(codes, ids=ids)
        if codec.decode(original) != data or codec.decode(modified).translate(decoder) != data:
            raise ValueError("failed FRA1 composition")
        rows[name] = dict(raw_bytes=len(data), sha256=sha256(data).hexdigest(),
                          direct_crossing_index_bytes=(len(data)+7)//8, queries=queries,
                          original_fra1=len(original), remapped_fra1=len(modified),
                          stride=structure(data))
    return dict(schema="fra01.purpose/1", cases=rows, ids=list(ids),
                table_sha256=sha256(decoder).hexdigest(), inverse_table_bytes=len(decoder),
                raw_bytes=sum(r["raw_bytes"] for r in rows.values()),
                original_fra1=sum(r["original_fra1"] for r in rows.values()),
                remapped_fra1=sum(r["remapped_fra1"] for r in rows.values()),
                limits=["Two distinct experiments. Prefixes address the uncompressed codes only.",
                        "Padded rounds assume stable order, shared decoder and no transport framing.",
                        "Packet totals exclude a selector and 256-byte shared inverse table.",
                        "Constant-stride probes suggest hypotheses only. No source semantics inferred."])
