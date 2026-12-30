"""Deterministic synthetic follow-ups for FRA-01. No changes to v1 packets.

Each context has a finite, ordered experimental axis. A saving directs a
wide step towards higher stress and a smaller check in the other direction.
A loss reverses those directions. Ties explore both sides symmetrically.
The director deduplicates convergent paths by revision, topic and parameters.
"""
import json
from math import comb, isfinite, prod
from random import Random
import re
import resource
import sys
import time
import zlib

from . import atlas_algebra as alg, atlas_bits as bits, atlas_composition as layers
from . import atlas_constants as const, atlas_radix as rad, next_phase as phase, phase_atlas as atlas

PROFILE = "fra-investigate-1"
# Context, context values, challenge, 2**k-1 settings, control and alternative.
# Order is a hypothesis about difficulty, not a monotonicity assumption.
_LENGTHS = (5, 7, 8, 9, 15, 16, 17, 31, 32, 33, 63, 64, 65, 95, 112)
_PAGES = (2, 3, 4, 7, 8, 12, 15, 16, 17, 24, 31, 32, 48, 64, 128)
_SCALES = (1, 2, 3, 4, 5, 7, 8, 9, 12, 15, 16, 17, 25, 26, 27, 28,
           31, 32, 33, 40, 41, 50, 63, 64, 65, 79, 80, 81, 82, 99, 127)
_PLAN = {
    "BIT-02": ("phase_bits", (1, 2, 3, 5, 7), "shifted_words", range(62, 0, -2),
               "Byte vs bit dictionary offsets on a stream with phase slips"),
    "BIT-03": ("origin", (0, 3, 15, 31, 127), "stride", range(1, 32),
               "Range offsets vs active planes on four equally spaced symbols"),
    "BIT-04": ("action", (1, 7, 9, 16, 30), "escapes", range(2, 125, 4),
               "Raw vs tagged pairs with controlled transform misses"),
    "BIT-06": ("symbols", (2, 3, 4, 5, 8), "shuffled_groups", range(1, 16),
               "Raw or zlib vs also local alphabets at fixed histogram"),
    "BIT-11": ("flipped_bits", range(1, 6), "boosted_ranks", range(0, 241, 8),
               "Contiguous vs spread holes with extra mass on low ranks"),
    "BIT-13": ("quadratic_scale", (5, 7, 9, 13, 17), "outliers", range(1, 32),
               "Starter bank vs validated second differences under sparse drift"),
    "RAD-01": ("samples", (7, 15, 31, 63, 127), "base",
               (2, 3, 4, 5, 7, 8, 9, 15, 16, 17, 31, 32, 33, 63, 64, 65,
                78, 80, 81, 95, 99, 100, 110, 127, 128, 129, 144, 192, 240, 255, 256),
               "Raw vs fixed radix digits including partial-byte tails"),
    "RAD-02": ("samples", (7, 15, 31, 64, 128), "scale", _SCALES,
               "Binary modes vs signed radices on short symmetric walks"),
    "RAD-03": ("records", (65, 95, 130, 257, 513), "frame_records", range(1, 32),
               "Separate fields vs grouped mixed ranks across packet boundaries"),
    "RAD-08": ("mask_weight", range(5), "shared_count", range(31, 0, -1),
               "Raw masks vs one paid weight per group and exact ranks"),
    "RAD-09": ("stencil_stride", range(1, 6), "page_bytes", _PAGES,
               "Morton vs Gaussian order on sparse stencils with cold logical pages"),
    "RAD-14": ("samples", (7, 15, 31, 64, 128), "scale", _SCALES,
               "Signed radix bank vs adding a paid local alphabet"),
    "NUM-01": ("samples", (24, 40, 80, 128, 208), "point_stride", range(1, 62, 2),
               "Cartesian vs base 2i ranks under the same zlib backend"),
    "NUM-02": ("residue_queries", (0, 2, 4, 6, 8), "page_bytes", _PAGES,
               "Numeric vs reversed keys across mixed residue and prefix lookups"),
    "NUM-03": ("period", (2, 3, 5, 11, 19), "stride", range(2, 33),
               "Discrete vs tangent residuals with intermittent long steps"),
    "CON-02": ("constant", range(1, 5), "samples", _LENGTHS,
               "Literal vs individual addresses on short constant windows"),
    "CON-05": ("stride", (1, 2, 3, 5, 8), "samples", _LENGTHS[::-1],
               "Literal vs shared stride on planted streams and single errors"),
    "CON-08": ("samples", (48, 64, 96, 128, 256), "departures", range(1, 32),
               "Increment vs cyclic successor on disturbed walks"),
    "CON-09": ("samples", (48, 64, 96, 128, 256), "departures", range(1, 32),
               "Direct overlap vs cyclic successor on disturbed walks"),
    "CON-12": ("stride", (1, 2, 3, 5, 8), "samples", _LENGTHS[::-1],
               "Exact vs patched strides with endpoint substitutions"),
}


def _values(topic, params):
    if topic not in _PLAN or type(params) is not dict:
        raise ValueError("Unknown follow-up")
    a, contexts, b, values, _ = _PLAN[topic]
    if (set(params) != {a, b} or any(type(v) is not int for v in params.values())
            or params[a] not in contexts or params[b] not in values):
        raise ValueError("Outside follow-up domain")
    return params[a], params[b]


def describe(topic, params):
    if params == {}:
        return phase.TOPICS[topic][1]
    if topic in phase.phase_reconstruction.FOLLOWUPS:
        return phase.phase_reconstruction.describe(topic,params)
    c, v = _values(topic, params)
    a, _, b, _, title = _PLAN[topic]
    return f"{title} · {a.replace('_', ' ')} {c} · {b.replace('_', ' ')} {v}"


def children(topic, params, decision, arms):
    """Only a verified comparison may branch, including adverse outcomes."""
    if topic in phase.phase_reconstruction.FOLLOWUPS:
        return phase.phase_reconstruction.children(topic,params,decision,arms,compare)
    if topic not in _PLAN:
        return []
    checked = compare(topic, params, arms)
    if "gain" not in checked or decision != checked:
        return []
    a, contexts, b, values, _ = _PLAN[topic]
    gain = checked["gain"]
    direction = 1 if gain >= 0 else -1
    midpoint = (len(values)+1)//2
    if not params:
        targets = [(c, midpoint) for c in contexts]
        targets.append((contexts[0], midpoint+direction*midpoint//2))
    else:
        c, v = _values(topic, params)
        pos = values.index(v)+1
        # One-based midpoint indices. Each move strictly reduces the largest
        # power of two dividing the index. Odd indices are terminal, so even
        # repeated ties and reversals terminate in at most five generations.
        step = (pos & -pos)//2
        if not step:
            return []
        if step == 1 or gain == 0:
            targets = [(c, pos-step), (c, pos+step)]
        else:
            targets = [(c, pos+direction*d) for d in (step, -step//2, step+step//2)]
    return [{a:c, b:values[pos-1]} for c, pos in targets if 1 <= pos <= len(values)]


def _bit_packet(topic, context, level, candidate):
    rng = Random(3517)
    if topic == "BIT-02":
        prefix = rng.randbytes(256)
        stream = bits._bits(prefix)
        words = [stream[i+context:i+context+32] if i//32 < level else stream[i:i+32]
                 for i in range(0, 2048, 32)]
        data = prefix + bits._pack("".join(words))
        mode = b"B" if candidate else b"A"
        body, _ = bits._copies(data, candidate)
    elif topic == "BIT-03":
        data = bytes(context+level*(x%4) for x in range(128))
        mode, body = (b"P", bits._planes(data)) if candidate else (b"F", bits._offsets(data))
    else:
        pairs = bytearray()
        for i in range(128):
            x = rng.randrange(256)
            actions = list(bits._actions(x))
            y = next(j for j in range(256) if j not in actions) if i < level else actions[context]
            pairs.extend((x, y))
        data = bytes(pairs)
        raw = bits._frame(b"R", len(data), data)
        packet = bits._frame(b"T", len(data), bits._pair_payload(data)[0]) if candidate else raw
        return data.hex(), bits.decode(packet).hex(), len(packet)
    packet = min(bits._frame(b"R", len(data), data), bits._frame(mode, len(data), body), key=len)
    return data.hex(), bits.decode(packet).hex(), len(packet)


def _composition(symbols, groups, candidate):
    rng = Random(4401)
    values = [i % symbols for i in range(256)]
    for offset in range(0, 16*groups, 16):
        chunk = values[offset:offset+16]
        rng.shuffle(chunk)
        values[offset:offset+16] = chunk
    raw = bytes(values)
    choices = [raw, zlib.compress(raw, 9)]
    if candidate:
        alphabet = rad._alphabet(values)
        choices += [alphabet, zlib.compress(alphabet, 9)]
    packet = min((rad._frame(4, i, 256, data) for i, data in enumerate(choices)), key=len)
    return values, layers._decode(packet), len(packet)


def _detection(weight, boosted, candidate):
    invalid = alg.holes(candidate)
    words = sorted(set(range(256))-invalid)
    inverse = {word:i for i, word in enumerate(words)}
    ranks = list(range(243))+list(range(boosted))
    masks = [x for x in range(256) if x.bit_count() == weight]
    silent = sum((words[i]^mask) in inverse for i in ranks for mask in masks)
    # Independent count from each invalid target back to all valid sources.
    flagged = sum(1+(rank < boosted) for word, rank in inverse.items()
                  for hole in invalid if (word^hole).bit_count() == weight)
    if flagged + silent != len(masks)*len(ranks):
        raise ValueError("Fault census mismatch")
    return ranks, [inverse[words[i]] for i in ranks], silent


def _transfer(scale, outliers, candidate):
    block = bytearray(alg.quadratic(93, scale))
    for i in Random(33).sample(range(128), outliers):
        block[i] ^= 128
    data = bytes(block)
    # Freeze the already trained model from BIT-13, never fit on these tests.
    modes = [0, 1, 3, 2] if candidate else [0, 1, 3]
    packet = min((alg.packet(data, m) for m in modes), key=len)
    return data.hex(), alg.restore(packet).hex(), len(packet)


def _radix(topic, count, level, candidate):
    if topic == "RAD-01":
        data = bytes(range(count))
        if candidate:
            bases, slots = rad._slots(level)
            ranks = [rad._rank(rad._digits(x, bases), slots) for x in data]
            body = rad._pack(ranks, (prod(slots)-1).bit_length())
            packet = rad._frame(1, level-1, count, body)
        else:
            packet = rad._frame(1, 0, count, data)
        return data.hex(), rad._read_slots(packet).hex(), len(packet)
    if topic == "RAD-03":
        source = [rad._digits(i, rad._SCHEMAS[0]) for i in range(count)]
        decoded, size = [], 0
        for first in range(0, count, level):
            chunk = source[first:first+level]
            packet = min((rad._mixed(0, chunk, m) for m in ((1, 2) if candidate else (0,))), key=len)
            decoded.extend(rad._read_mixed(packet))
            size += len(packet)
        return source, decoded, size
    source = [(-level, 0, level, 0)[x % 4] for x in range(count)]
    modes = (0, 3, 4) if candidate else (0, 1, 2, 5)
    if topic == "RAD-14":
        modes = range(7 if candidate else 6)
    packet = min((rad._signed(source, m) for m in modes), key=len)
    return source, rad._read_signed(packet), len(packet)


def _masks(weight, group, candidate):
    source = bytes(alg.unrank_mask(weight, i % comb(8, weight)) for i in range(128))
    fields = []
    for start in range(0, len(source), group):
        chunk = source[start:start+group]
        width = (comb(8, weight)-1).bit_length()
        fields.append(f"{weight:04b}")
        if width:
            fields.extend(f"{alg.rank_mask(v)[1]:0{width}b}" for v in chunk)
    packet = rad._frame(5, group if candidate else 0, len(source),
                        bits._pack("".join(fields)) if candidate else source)
    stride, count, body = rad._read(packet, 5)
    if not stride:
        return source.hex(), body.hex(), len(packet)
    recovered = bytearray()
    reader = bits._Reader(body)
    while len(recovered) < count:
        k = reader.number(4)
        width = (comb(8, k)-1).bit_length()
        for _ in range(min(stride, count-len(recovered))):
            recovered.append(alg.unrank_mask(k, reader.number(width)))
    reader.finish()
    return source.hex(), recovered.hex(), len(packet)


def _locality(topic, context, width, candidate):
    if topic == "RAD-09":
        keys = sorted(rad.gaussian_point(i) for i in range(256))
        xmin, ymin = min(x for x, y in keys), min(y for x, y in keys)
        def morton(key):
            x, y = key[0]-xmin, key[1]-ymin
            return sum((((x >> i) & 1) + 2*((y >> i) & 1)) << (2*i) for i in range(8))
        order = sorted(keys, key=rad.gaussian_address if candidate else morton)
        queries = [[(x,y), (x+context,y), (x-context,y), (x,y+context), (x,y-context)]
                   for x, y in keys]
    else:
        keys = list(range(256))
        order = sorted(keys, key=alg.reverse_key) if candidate else keys
        queries = [[x for x in keys if (x % 16 if q < context else x >> 4) == q]
                   for q in range(8)]
    addresses = {key:i for i, key in enumerate(order)}
    labels = {key:i for i, key in enumerate(keys)}
    cells = bytes(labels[key] for key in order)
    expected, actual, visits = [], [], 0
    for query in queries:
        positions = [addresses[k] for k in query if k in addresses]
        expected.append([labels[k] for k in query if k in labels])
        actual.append([cells[i] for i in positions])
        visits += len({i//width for i in positions})
    return expected, actual, visits


def _numbers(topic, context, step, candidate):
    if topic == "NUM-01":
        ids = [(i*step) % 256 for i in range(context)]
        source = [(v//16-12, v%16-12) for v in ids]
        fields = ids
        if candidate:
            fields = []
            for x, y in source:
                q = (y+1)//2
                digits = (-(q//4), -(x//4), q%4, x%4, 2*(y%2))
                fields.append(rad._rank(digits, (4,)*5))
        width = 10 if candidate else 8
        packet = rad._frame(6, width, len(ids), zlib.compress(rad._pack(fields, width), 9))
        size, count, payload = rad._read(packet, 6)
        decoded = []
        for v in rad._unpack(zlib.decompress(payload), count, size):
            if size == 8:
                decoded.append((v//16-12, v%16-12))
            else:
                x = y = 0
                for k in (8, 6, 4, 2, 0):
                    x, y = ((v >> k) & 3)-2*y, 2*x
                if x%2 or y%2:
                    raise ValueError("Nonintegral coordinate")
                decoded.append((y//2, -x//2))
        return source, decoded, len(packet)
    # Both sides know sampling positions and f(x). Only the residual stream
    # needs to be transmitted to recover f(x+d) from the sampled value.
    samples = [(x, step if x % context == 0 else 1) for x in range(256)]
    def f(x):
        return x*x+3*x+5
    source = [f(x+d) for x,d in samples]
    errors = [y-f(x)-d*(2*x+3+(0 if candidate else d)) for y,(x,d) in zip(source, samples)]
    payload = zlib.compress(b"".join(v.to_bytes(2, "big") for v in errors), 9)
    decoded = [f(x)+d*(2*x+3)+(0 if candidate else d*d)+r
               for (x,d), r in zip(samples, rad._unpack(zlib.decompress(payload), len(samples), 16))]
    return source, decoded, len(payload)


def _constants(topic, context, level, candidate):
    tables = const.dictionaries()
    if topic == "CON-02":
        data = tables[context-1][13:13+level]
        streams = [data]
        mode = context if candidate else 0
    elif topic in ("CON-05", "CON-12"):
        data = tables[0][11:11+level*context:context]
        one = bytes([data[0]^1])+data[1:]
        streams = [data, one]
        if topic == "CON-12":
            streams.append(one[:-1]+bytes([one[-1]^1]))
            mode = "patched" if candidate else "stride"
        else:
            mode = "stride" if candidate else 0
    else:
        successors = const.successors()
        walk = bytearray([27])
        deviations = set(Random(223).sample(range(1, context), level))
        for i in range(1, context):
            value = successors[walk[-1]]
            walk.append(value ^ (1 if i in deviations else 0))
        streams = [bytes(walk)]
        mode = 10 if candidate else (9 if topic == "CON-08" else 11)
    packets = [const.encode(stream, mode) for stream in streams]
    return [x.hex() for x in streams], [const.decode(p).hex() for p in packets], sum(map(len, packets))


def _measure(topic, params, arm):
    context, level = _values(topic, params)
    candidate = arm == "B"
    direct = {"BIT-06": _composition, "BIT-11": _detection, "BIT-13": _transfer, "RAD-08": _masks}
    if topic in direct:
        return direct[topic](context, level, candidate)
    if topic in ("NUM-02", "RAD-09"):
        return _locality(topic, context, level, candidate)
    kernel = {"BIT":_bit_packet, "CON":_constants, "RAD":_radix, "NUM":_numbers}[topic[:3]]
    return kernel(topic, context, level, candidate)


def _contract(topic, params):
    return dict(domain=describe(topic, params), semantics=_PLAN[topic][4],
                limits="Synthetic development data. Logical cost only. No deployment or recovery claim.")


def probe(topic, params, arm):
    if params == {}:
        return phase.probe(topic, arm)
    if topic in phase.phase_reconstruction.FOLLOWUPS:
        return phase.phase_reconstruction.probe(topic,arm,params)
    if arm not in ("A", "B"):
        raise ValueError("Unknown arm")
    start, cpu = time.perf_counter(), time.process_time()
    original, restored, value = _measure(topic, params, arm)
    metric = atlas.TOPICS[topic][2]
    work = dict(compute=None, touched=None)
    cost = dict.fromkeys(phase.COSTS)
    if metric == "Bs":
        cost["Bs"] = value
    else:
        work[metric] = value
    output = atlas.digest(restored)
    contract = _contract(topic, params)
    source = atlas.digest([PROFILE, topic, params, contract, atlas.digest(original)])
    details = dict(parameters=dict(params), metric=metric, value=value)
    cost.update(Tcpu=time.process_time()-cpu, Twall=time.perf_counter()-start,
                M=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss*1024)
    return dict(protocol=phase.PROTOCOL, profile=PROFILE, topic=topic, arm=arm,
                params=dict(params), contract=contract, source=source, output=output,
                checks=original == restored, details=details, cost=cost, work=work)


def compare(topic, params, arms):
    """Never relabel a new experiment as a frozen v1 comparison."""
    if params == {}:
        return phase.compare(topic, arms)
    if topic in phase.phase_reconstruction.FOLLOWUPS:
        return phase.compare(topic,arms,params=params)
    try:
        contract = _contract(topic, params)
        metric = atlas.TOPICS[topic][2]
        if [a["arm"] for a in arms] != list("ABBA"):
            raise ValueError
        values = []
        for row in arms:
            cost, work = row["cost"], row["work"]
            expected_work = {"compute", "touched"} | ({"undetected"} if metric == "undetected" else set())
            if (row["protocol"] != phase.PROTOCOL or row["profile"] != PROFILE or row["topic"] != topic
                    or row["checks"] is not True or row["contract"] != contract
                    or _values(topic, row["params"]) != _values(topic, params)
                    or set(cost) != set(phase.COSTS) or set(work) != expected_work):
                raise ValueError
            if (row["output"] != arms[0]["output"] or not re.fullmatch("[a-f0-9]{64}", row["output"])
                    or row["source"] != atlas.digest([PROFILE, topic, params, contract, row["output"]])):
                raise ValueError
            value = cost["Bs"] if metric == "Bs" else work[metric]
            if type(value) is not int or not 0 < value < 1 << 31:
                raise ValueError
            for key, v in (cost | work).items():
                if key in ("M", "Tcpu", "Twall"):
                    if type(v) not in (float, int) or not isfinite(v) or v < 0:
                        raise ValueError
                elif key != metric and v is not None:
                    raise ValueError
            if (row["details"] != dict(parameters=params, metric=metric, value=value)
                    or type(row["details"]["value"]) is not int
                    or _values(topic, row["details"]["parameters"]) != _values(topic, params)):
                raise ValueError
            values.append(value)
        if values != values[::-1]:
            raise ValueError
    except (KeyError, TypeError, ValueError, OverflowError, AttributeError):
        return dict(supported=False, reason="Incomplete or inconsistent follow-up")
    gain = 1-values[1]/values[0]
    return dict(supported=gain > 0, gain=gain, metric=metric, values=values,
                reason=("Lower" if gain > 0 else "Higher" if gain < 0 else "Equal") +
                       " measured cost on this synthetic condition only")


if __name__ == "__main__":
    _, key, spec, which = sys.argv
    soft, hard = resource.getrlimit(resource.RLIMIT_AS)
    cap = 256 << 20
    resource.setrlimit(resource.RLIMIT_AS, (min(soft, cap) if soft != resource.RLIM_INFINITY else cap, hard))
    print(json.dumps(probe(key, json.loads(spec), which), allow_nan=False, separators=(",", ":")))
