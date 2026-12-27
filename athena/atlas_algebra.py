"""Small exact witnesses for different notions of closeness, error and cost."""
from itertools import combinations
from math import comb
import zlib

TOPICS = {
    "BIT-11": ("ER", "Can five trits flag more bit flips at the same width?", "undetected", "FRA-01, PHOENIX, SISYPHUS"),
    "NUM-01": ("RA", "Can integer powers of 2i address every lattice point?", "Bs", "LAB-F01, FRA-01"),
    "NUM-02": ("CE", "Does low-digit order help modular lookups?", "touched", "F01-AH, LAB-004"),
    "NUM-03": ("CE", "Can a tangent predict the next integer sample?", "Bs", "F01-J, LAB-001, LAB-003"),
    "RAD-08": ("RA", "When is a mask weight worth transmitting?", "Bs", "FRA-01, TESSERA"),
    "BIT-13": ("UKR", "Do trained byte predictors transfer across generators?", "Bs", "FRA-01, METHODS"),
}
CONTRACTS = {
    "BIT-11": dict(domain="All 243 five-trit words in a byte, every single-bit substitution",
                   semantics="Recover clean ranks exactly. Count silent substitutions. Count flips of weights two to four separately.",
                   limits="Uniform rank and bit, known profile, all 13 unused states invalid. Detection only. No payload correction."),
    "NUM-01": dict(domain="All 256 lattice points with both coordinates in -12..3",
                   semantics="Packed Cartesian ranks versus four base-2i integer digits and one fractional digit.",
                   limits="Fixed-width base-four fields including the fractional slot. The shared grid is known. No entropy code."),
    "NUM-02": dict(domain="256 dense byte keys in 16-key pages, every residue and prefix query of widths 1..7",
                   semantics="Count distinct logical page reads per query assuming a cold cache and computed addresses.",
                   limits="Equal weight for the two families. Dense known key set, no index. No physical I/O claim."),
    "NUM-03": dict(domain="Exact integer f(x)=x²+3x+5, consecutive sample pairs from x=0..255",
                   semantics="Both predict the next sample from a known x and value. Compare exact signed residuals after zlib.",
                   limits="Synthetic, known polynomial and unit stride. The finite difference is the stronger control. No independent gradient data."),
    "RAD-08": dict(domain="All 256 single-byte masks in numeric order with varying weights",
                   semantics="Raw versus per-mask four-bit weight and exact combinatorial rank in a packed stream.",
                   limits="Known count 256, shared profile. Length rounded once for each complete arm. No indexing, checksum or entropy backend."),
    "BIT-13": dict(domain="Deterministic 128-byte quadratic walks for fitting and validation, then four frozen blocks",
                   semantics="Greedy train-only predictor addition with validation veto. Six framing bytes per block, raw, zlib and differential controls.",
                   limits="This is a predeclared menu. Replays are regressions. No online changes, decoder installation or corpus claim."),
}


def holes(spread):
    # Any two distinct affine Boolean functions on three variables disagree
    # in four or eight positions. Thirteen truth tables suffice.
    if not spread:
        return set(range(243, 256))
    return {sum(((((a & x).bit_count() + c) & 1) << x) for x in range(8))
            for a in range(8) for c in range(2) if 2*a+c < 13}


def detection(b):
    unused = holes(b)
    words = sorted(set(range(256)) - unused)
    inverse = {word: rank for rank, word in enumerate(words)}
    recovered = [inverse[word] for word in words]
    counts = {}
    for weight in (1, 2, 3, 4):
        masks = [v for v in range(256) if v.bit_count() == weight]
        hits = sum((w ^ m) in unused for w in words for m in masks)
        # Count the cut from the opposite side as an independent check.
        edges = sum((x ^ y).bit_count() == weight for x, y in combinations(unused, 2))
        if hits != len(unused)*comb(8, weight)-2*edges:
            raise ValueError("Hamming boundary mismatch")
        counts[str(weight)] = dict(flagged=hits, total=len(words)*len(masks))
    silent = counts["1"]["total"]-counts["1"]["flagged"]
    return dict(source=list(range(243)), output=recovered, checks=recovered == list(range(243)),
                Bs=len(words), undetected=silent,
                details=dict(unused=sorted(unused), by_weight=counts, silent_single_flips=silent))


def imaginary(b):
    points = [(x,y) for x in range(-12,4) for y in range(-12,4)]
    bits = ""
    for x,y in points:
        if b:
            # x = d0-4*d2, y = 2*(d1-4*d3)-d[-1]/2.
            q = (y+1)//2
            digits = (- (q//4), - (x//4), q%4, x%4, 2*(y%2))
            bits += "".join(f"{d:02b}" for d in digits)
        else:
            bits += f"{x+12:04b}{y+12:04b}"
    body = int(bits,2).to_bytes(len(bits)//8, "big")
    stream = "".join(f"{x:08b}" for x in body)
    width = 10 if b else 8
    out = []
    for i in range(0,len(stream),width):
        value = int(stream[i:i+width],2)
        if b:
            # Horner at 2i on scaled coordinates, then divide by 2i.
            u = v = 0
            for shift in (8,6,4,2,0):
                u,v = ((value>>shift)&3)-2*v,2*u
            if u%2 or v%2:
                raise ValueError("Non-integral point")
            out.append((v//2,-u//2))
        else:
            out.append(((value>>4)-12,(value&15)-12))
    return dict(source=points, output=out, checks=out==points, Bs=len(body),
                details=dict(bits_per_point=width, odd_imaginary=sum(y%2 for _,y in points)))


def reverse_key(x):
    return int(f"{x:08b}"[::-1], 2)


def pages(b):
    # Compute physical positions directly, re-read the actual keys, then
    # compare the exact returned sets with an independent predicate scan.
    order = sorted(range(256), key=reverse_key) if b else list(range(256))
    totals = {}
    answers = []
    for low in (True, False):
        touched = 0
        for k in range(1, 8):
            for query in range(1 << k):
                suffix = low != b
                label = int(f"{query:0{k}b}"[::-1], 2) if b else query
                positions = (range(label, 256, 1 << k) if suffix else
                             range(label << (8-k), (label+1) << (8-k)))
                touched += len({i//16 for i in positions})
                answer = sorted(order[i] for i in positions)
                oracle = [x for x in range(256) if (x % (1 << k) if low else x >> (8-k)) == query]
                if answer != oracle:
                    raise ValueError("Incorrect residue/prefix answer")
                answers.append(answer)
        totals["residue" if low else "prefix"] = touched
    return dict(source=[list(range(256)), 16, list(range(1, 8))], output=answers, checks=True,
                Bs=256, touched=sum(totals.values()), details=totals)


def dual_product(u, v):
    return u[0]*v[0], u[0]*v[1]+u[1]*v[0]


def next_sample(b):
    # A uses the exact discrete increment. B uses the tangent with a
    # transmitted signed correction. Neither arm sends initial samples.
    f = lambda x: x*x+3*x+5
    samples = [(x, f(x), f(x+1)) for x in range(256)]
    def increment(x):
        if not b:
            return 2*x+4
        return dual_product((x, 1), (x+3, 1))[1]
    errors = [y-v-increment(x) for x, v, y in samples]
    payload = zlib.compress(bytes(e+128 for e in errors), 9)
    residuals = zlib.decompress(payload)
    result = [v+2*x+(3 if b else 4)+r-128 for (x, v, _), r in zip(samples, residuals)]
    return dict(source=samples, output=result, checks=result == [y for _, _, y in samples],
                Bs=len(payload), details=dict(distinct_residuals=sorted(set(errors)), nonzero=sum(e!=0 for e in errors)))


def rank_mask(x):
    if type(x) is not int or not 0 <= x < 256:
        raise ValueError("Expected byte")
    indices = [i for i in range(8) if x & (1 << i)]
    return len(indices), sum(comb(i,j) for j,i in enumerate(indices,1))


def unrank_mask(k, rank):
    if (type(k) is not int or not 0 <= k <= 8 or type(rank) is not int
            or not 0 <= rank < comb(8,k)):
        raise ValueError("Invalid combination")
    value = 0
    for i in reversed(range(8)):
        if k and rank >= comb(i,k):
            value |= 1 << i
            rank -= comb(i,k)
            k -= 1
    return value


def masks(b):
    data = list(range(256))
    widths = [(comb(8,k)-1).bit_length() for k in range(9)]
    stream = ""
    for x in data:
        k,r = rank_mask(x)
        stream += (f"{k:04b}" + (f"{r:0{widths[k]}b}" if widths[k] else "")) if b else f"{x:08b}"
    payload = int(stream.ljust((len(stream)+7)//8*8, "0"),2).to_bytes((len(stream)+7)//8, "big")
    bits = "".join(f"{x:08b}" for x in payload)
    result = []
    pos = 0
    for _ in range(256):
        if b:
            k = int(bits[pos:pos+4], 2)
            pos += 4
            w = widths[k]
            result.append(unrank_mask(k, int(bits[pos:pos+w] or "0", 2)))
            pos += w
        else:
            result.append(int(bits[pos:pos+8], 2))
            pos += 8
    return dict(source=data, output=result, checks=result==data and pos==len(stream) and "1" not in bits[pos:],
                Bs=len(payload), details=dict(bits=pos, pad=len(bits)-pos, bits_per_weight=[4+w if b else 8 for w in widths]))


def walk(seed, step):
    return bytes((seed+step*i) % 256 for i in range(128))


def packet(block, mode):
    if len(block) != 128 or mode not in (0, 1, 2, 3, 5, 9, 13):
        raise ValueError("Unknown block or predictor")
    if mode == 0:
        body = block
    elif mode == 1:
        body = zlib.compress(block, 9)
    elif mode == 2:
        delta = bytes((x-2*y+z) % 256 for x,y,z in zip(block[2:],block[1:],block))
        body = block[:2]+zlib.compress(delta, 9)
    else:
        delta = bytes((x-y-mode+2) % 256 for x,y in zip(block[1:],block))
        body = block[:1]+zlib.compress(delta, 9)
    frame = bytes([mode, len(body)])+body
    return frame+zlib.crc32(frame).to_bytes(4,"big")


def restore(blob):
    if (len(blob) < 7 or blob[0] not in (0,1,2,3,5,9,13) or len(blob) != blob[1]+6
            or zlib.crc32(blob[:-4]) != int.from_bytes(blob[-4:],"big")):
        raise ValueError("Invalid predictor frame")
    mode, body = blob[0], blob[2:-4]
    if mode == 0:
        data = body
    else:
        seeds = 0 if mode == 1 else 2 if mode == 2 else 1
        out = bytearray(body[:seeds])
        decoder = zlib.decompressobj()
        try:
            residuals = decoder.decompress(body[seeds:], 129)
        except zlib.error as exc:
            raise ValueError("Bad compressed residuals") from exc
        if not decoder.eof or decoder.unused_data or len(residuals) != 128-seeds:
            raise ValueError("Bad residual stream")
        for x in residuals:
            pred = 0 if not seeds else 2*out[-1]-out[-2] if seeds==2 else out[-1]+mode-2
            out.append((pred+x) % 256)
        data = bytes(out)
    if len(data) != 128:
        raise ValueError("Bad block length")
    return data


def quadratic(seed, scale):
    return bytes((scale*i*i+13*i+seed) % 256 for i in range(128))


def transfer(b):
    train = [quadratic(i,1) for i in range(8)]
    validation = [quadratic(i,3) for i in range(12,16)]
    test = {"arithmetic": walk(20,3), "changed_step": walk(37,11),
            "runs": b"A"*64+b"B"*64, "quadratic": quadratic(27,5)}
    seen = train+validation+list(test.values())
    if len(set(seen)) != len(seen):
        raise ValueError("Training or validation overlap")

    def best(block, bank):
        return min((packet(block,m) for m in bank), key=lambda p:(len(p),p[0]))

    def score(blocks, bank):
        return sum(len(best(x,bank)) for x in blocks)

    # Include a first difference. Merely translating its residual can tie.
    bank = [0,1,3]
    scores = {"initial":score(train,bank)}
    if b:
        candidates = {m:score(train,bank+[m]) for m in (2,5,9,13)}
        scores.update({str(k):v for k,v in candidates.items()})
        m = min(candidates, key=candidates.get)
        if (candidates[m] < scores["initial"]
                and score(validation,bank+[m]) < score(validation,bank)):
            bank.append(m)
    frozen = tuple(bank)
    chosen = {k:best(x,frozen) for k,x in test.items()}
    original = {k:x.hex() for k,x in test.items()}
    result = {k:restore(p).hex() for k,p in chosen.items()}
    return dict(source=[x.hex() for x in seen], output=result, checks=result==original,
                Bs=sum(map(len,chosen.values())), details=dict(bank=bank, train_bytes=scores,
                validation_bytes=score(validation,bank), modes={k:p[0] for k,p in chosen.items()},
                sizes={k:len(p) for k,p in chosen.items()}))


RUN = {"BIT-11":detection, "NUM-01":imaginary, "NUM-02":pages, "NUM-03":next_sample, "RAD-08":masks, "BIT-13":transfer}


def evaluate(topic, arm):
    if topic not in RUN or arm not in ("A","B"):
        raise ValueError("Unknown algebra comparison")
    return RUN[topic](arm=="B")
