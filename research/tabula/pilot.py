"""TABULA proposal-only synthetic storage experiment; no host storage access."""
import hashlib
import itertools
import json
import random
import struct

N, B = 16, 64
HEADER = struct.Struct(">4sHHB")  # magic, number, block size, mode
MODES = ("table", "formula", "label", "label-parity")


def digest(data):
    return hashlib.sha256(data).digest()


def xor(blocks):
    result = bytearray(B)
    for block in blocks:
        if len(block) != B:
            raise ValueError("bad block size")
        for j, value in enumerate(block):
            result[j] ^= value
    return bytes(result)


def fixture(seed):
    r = random.Random(seed)
    return tuple(bytes(r.randrange(256) for _ in range(B)) for _ in range(N))


def encode(data, mode):
    if mode not in MODES or len(data) != N or any(len(b) != B for b in data):
        raise ValueError("unsupported profile")
    # Trusted manifest is a separately retained object; charge all its bytes.
    manifest = HEADER.pack(b"TAB1", N, B, MODES.index(mode)) + b"".join(map(digest, data))
    # Logical -> physical. Explicit control uses same physical layout, not a straw random map.
    addresses = [(5*i + 3) % N for i in range(N)]
    table = bytes(addresses) if mode == "table" else b""
    slots = [None] * N
    for i, p in enumerate(addresses):
        slots[p] = (bytes([i]) if mode.startswith("label") else b"") + data[i]
    if mode == "label-parity":
        slots.append(xor(data))
    return manifest, table, tuple(slots)


def recover(manifest, table, slots, mode):
    """Return only verified logical blocks; unavailable positions are omitted.
    Manifest supplied by trusted caller; NOT a signature or self-authenticating.
    """
    if mode not in MODES or len(manifest) != HEADER.size + N*32:
        raise ValueError("invalid manifest")
    if HEADER.unpack_from(manifest) != (b"TAB1", N, B, MODES.index(mode)):
        raise ValueError("profile mismatch")
    if len(slots) != N + (mode == "label-parity"):
        raise ValueError("wrong geometry")
    expected = [manifest[HEADER.size+i*32:HEADER.size+(i+1)*32] for i in range(N)]
    found = {}
    def accept(i, value):
        if 0 <= i < N and value is not None and len(value) == B and digest(value) == expected[i]:
            found[i] = value
    if mode == "table":
        if table is None or len(table) != N or set(table) != set(range(N)):
            return {}
        for i,p in enumerate(table):
            accept(i, slots[p])
    elif mode == "formula":
        for i in range(N):
            accept(i, slots[(5*i+3)%N])
    else:
        for frame in slots[:N]:
            if frame is not None and len(frame) == B+1:
                accept(frame[0], frame[1:])
        missing = set(range(N)) - found.keys()
        if mode == "label-parity" and len(missing) == 1 and slots[N] is not None and len(slots[N]) == B:
            accept(missing.pop(), xor([slots[N], *found.values()]))
    return found


def corrupt(slots, erased=(), flipped=(), swapped=None):
    changed = list(slots)
    for p in erased:
        changed[p] = None
    for p in flipped:
        b = changed[p]
        if b:
            changed[p] = b[:1] + bytes([b[1]^1]) + b[2:]
    if swapped:
        a,b = swapped
        changed[a],changed[b] = changed[b],changed[a]
    return tuple(changed)


def experiment():
    result = {"schema": 1, "profile": {"blocks": N, "block_bytes": B, "seeds": [11, 29, 47, 83]},
              "cost_scope": "serialized manifest + table + frames; profile code and trust external, not priced",
              "physical_io": None, "energy": None, "cases": []}
    for mode in MODES:
        counts = {"healthy": [], "table_missing": [], "single_erasure": [], "double_erasure": [],
                  "single_corruption": [], "swapped": [], "parity_erasure": [], "parity_corrupt_with_data_erasure": []}
        prefix = []
        for seed in result["profile"]["seeds"]:
            data = fixture(seed)
            m,t,s = encode(data,mode)
            for name, table, damaged in [
                ("healthy",t,s), ("table_missing",None,s),
                ("swapped",t,corrupt(s,swapped=(0,1))),
                *[("single_erasure",t,corrupt(s,erased=(i,))) for i in range(N)],
                *[("double_erasure",t,corrupt(s,erased=p)) for p in itertools.combinations(range(N),2)],
                *[("single_corruption",t,corrupt(s,flipped=(i,))) for i in range(N)],
                *([("parity_erasure",t,corrupt(s,erased=(N,))),
                   ("parity_corrupt_with_data_erasure",t,corrupt(s,erased=(0,),flipped=(N,)))] if mode=="label-parity" else [])
            ]:
                got = recover(m,table,damaged,mode)
                if any(data[i] != value for i,value in got.items()):
                    raise AssertionError("silent wrong data")
                counts[name].append(len(got))
            seq=[]
            for k in range(len(s)+1):
                got = recover(m,t,tuple(v if p<k else None for p,v in enumerate(s)),mode)
                if any(data[i] != value for i,value in got.items()):
                    raise AssertionError("wrong progressive output")
                seq.append(len(got))
            prefix.append(seq)
        result["cases"].append({"mode": mode, "bytes": {"payload": N*B, "manifest": len(m),
            "allocation_table": len(t), "labels": N if mode.startswith("label") else 0,
            "parity": B if mode=="label-parity" else 0, "total": len(m)+len(t)+sum(map(len,s))},
            "faults": {k: {"trials":len(v), "min_verified":min(v), "max_verified":max(v),
                "complete":sum(x==N for x in v)} for k,v in counts.items() if v},
            "progression_verified_blocks": prefix})
    return result


if __name__ == "__main__":
    print(json.dumps(experiment(),indent=2,sort_keys=True))
