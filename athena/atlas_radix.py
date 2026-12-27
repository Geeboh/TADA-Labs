"""Finite numerical representations for FRA-01. All inputs are synthetic.

RAD-01/02/03/14 use local, experimental frames with one schema/version byte,
one selector byte, a big-endian 16-bit count and a CRC32 over header and body.
Codebooks are specified by the experiment. No external dictionary or index.
RAD-09 measures logical block visits only, using the same supported points.
"""
from collections import Counter
from itertools import product
from math import prod
from zlib import crc32


TOPICS = {
    "RAD-01": ("RA", "Fixed digit fields across 255 bases", "Bs", "FRA-01, LAB-F01"),
    "RAD-02": ("RA", "Balanced and negative signed digit planes", "Bs", "FRA-01, LAB-001"),
    "RAD-03": ("RA", "Mixed-radix record packing", "Bs", "FRA-01, LAB-004"),
    "RAD-09": ("CE", "Gaussian integer stencil locality", "touched", "FRA-01, LAB-003"),
    "RAD-14": ("RA", "Signed digit planes versus explicit local alphabets", "Bs", "FRA-01, LAB-001"),
}

CONTRACTS = {
    "RAD-01": dict(domain="Every byte in each base 2 through 256, one 256-item packet per base.",
                   semantics="Raw bytes versus fixed-width digit slots, zero-padded to the width of 255.",
                   limits="Charges one selector in both arms. No entropy coding or joint stream model."),
    "RAD-02": dict(domain="Signed bytes, all 127 symmetric sparse scales and two 256-sample controls.",
                   semantics="Zero-plane omission in binary versus signed radices, both with raw fallback.",
                   limits="Designed alphabets reveal scale sensitivity. No terrain or learned predictor claim."),
    "RAD-03": dict(domain="All records of two specified schemas, and one isolated record.",
                   semantics="Bit-packed fields versus one or eight records per mixed-radix rank.",
                   limits="Schema identifiers refer to fixed public profiles. Group decoding costs extra work."),
    "RAD-09": dict(domain="256 eight-digit base -1+i points, centre and valid four-neighbours at every point.",
                   semantics="Dense Morton ranks versus Gaussian addresses, cold 16-byte blocks per query.",
                   limits="Support chosen by Gaussian words. Prebuilt maps, one-byte cells. No index or I/O claim."),
    "RAD-14": dict(domain="RAD-02 signed fixtures, all 127 symmetric scales and two 256-sample controls.",
                   semantics="Best of all RAD-02 modes versus adding a paid block-local alphabet and grouped ranks.",
                   limits="Same synthetic development suite. Selector fits the existing byte. No held-out corpus claim."),
}


def _frame(kind, selector, count, payload):
    body = bytes([kind, selector]) + count.to_bytes(2, "big") + payload
    return body + crc32(body).to_bytes(4, "big")


def _read(frame, expected):
    if len(frame) < 8 or frame[0] != expected or crc32(frame[:-4]) != int.from_bytes(frame[-4:], "big"):
        raise ValueError("Wrong radix profile, truncation or CRC failure")
    count = int.from_bytes(frame[2:4], "big")
    if not 1 <= count <= 630:
        raise ValueError("Count outside study")
    return frame[1], count, frame[4:-4]


def _pack(numbers, width):
    bits = 0
    for number in numbers:
        if not 0 <= number < 1 << width:
            raise ValueError("Field overflow")
        bits = (bits << width) | number
    return bits.to_bytes((len(numbers)*width + 7)//8, "big")


def _unpack(payload, count, width):
    bits = int.from_bytes(payload, "big")
    if len(payload) != (count*width + 7)//8 or bits.bit_length() > count*width:
        raise ValueError("Nonzero padding or incorrect length")
    mask = (1 << width) - 1
    return [(bits >> (width*i)) & mask for i in reversed(range(count))]


def _rank(digits, bases):
    value = 0
    for digit, base in zip(digits, bases, strict=True):
        if not 0 <= digit < base:
            raise ValueError("Invalid digit")
        value = value*base + digit
    return value


def _digits(value, bases):
    out = []
    for base in reversed(bases):
        value, digit = divmod(value, base)
        out.append(digit)
    if value:
        raise ValueError("Rank outside alphabet")
    return tuple(reversed(out))


def _slots(base):
    count = 1
    while base**count < 256:
        count += 1
    return (base,)*count, (1 << (base-1).bit_length(),)*count


def _read_slots(packet):
    selector, count, data = _read(packet, 1)
    if selector == 0:
        return bytes(_unpack(data, count, 8))
    bases, slots = _slots(selector + 1)
    words = _unpack(data, count, (prod(slots)-1).bit_length())
    return bytes(_rank(_digits(word, slots), bases) for word in words)


def _census(candidate):
    raw = bytes(range(256))
    sizes, outputs = Counter(), []
    for base in range(2, 257):
        if candidate:
            bases, slots = _slots(base)
            values = [_rank(_digits(v, bases), slots) for v in raw]
            payload = _pack(values, (prod(slots)-1).bit_length())
        else:
            payload = raw
        packet = _frame(1, base-1 if candidate else 0, len(raw), payload)
        sizes[len(packet)] += 1
        outputs.append(_read_slots(packet).hex())
    return dict(source=[raw.hex(), list(range(2, 257))], output=outputs,
                checks=outputs == [raw.hex()]*255, Bs=sum(k*v for k, v in sizes.items()),
                details=dict(pairs=65280, packets_by_size={str(k): v for k, v in sorted(sizes.items())},
                             header_crc_bytes=255*8))


# Zero occupies digit code 0 in every plane. Balanced trits use code 2 for -1.
_MODES = ("raw", "signed", "zigzag", "negabinary", "balanced", "sign-magnitude", "alphabet")
_PLANES = (0, 8, 8, 9, 6, 9)


def _planes(value, mode):
    if mode == 1:
        value &= 255
    if mode == 2:
        value = 2*value if value >= 0 else -2*value-1
    if mode == 5:
        value = abs(value) + 256*(value < 0)
    base = {1: 2, 2: 2, 3: -2, 4: 3, 5: 2}[mode]
    for _ in range(_PLANES[mode]):
        digit = value % abs(base)
        yield digit
        value = (value - (-1 if digit == 2 else digit)) // base
    if value:
        raise ValueError("Residual out of range")


def _group_size(size):
    # A singleton needs no indices. Otherwise use the largest whole group per byte.
    if size == 1:
        return 0
    group = 1
    while size**(group+1) <= 256:
        group += 1
    return group


def _alphabet(values):
    symbols = sorted(set(values))
    size = len(symbols)
    header = bytes([size-1]) + bytes(x & 255 for x in symbols)
    group = _group_size(size)
    if not group:
        return header
    ranks = {x: i for i, x in enumerate(symbols)}
    data = bytearray()
    for first in range(0, len(values), group):
        digits = [ranks[x] for x in values[first:first+group]]
        data.append(_rank(digits, (size,)*len(digits)))
    return header + data


def _read_alphabet(data, count):
    if not data:
        raise ValueError("Missing alphabet")
    size = data[0]+1
    symbols = [x if x < 128 else x-256 for x in data[1:1+size]]
    if size > count or len(symbols) != size or symbols != sorted(set(symbols)):
        raise ValueError("Invalid signed alphabet")
    group = _group_size(size)
    payload = data[1+size:]
    if len(payload) != ((count+group-1)//group if group else 0):
        raise ValueError("Invalid alphabet payload length")
    if not group:
        return symbols*count
    values = []
    for v in payload:
        k = min(group, count-len(values))
        values.extend(symbols[d] for d in _digits(v, (size,)*k))
    if len(set(values)) != size:
        raise ValueError("Unused alphabet entries")
    return values


def _signed(values, mode):
    if mode == 6:
        return _frame(2, mode, len(values), _alphabet(values))
    if mode == 0:
        return _frame(2, 0, len(values), bytes(x & 255 for x in values))
    mask, data = 0, bytearray()
    for j, digits in enumerate(zip(*(_planes(x, mode) for x in values))):
        if not any(digits):
            continue
        mask |= 1 << j
        if mode == 4:
            for i in range(0, len(digits), 5):
                group = digits[i:i+5]
                data.append(_rank(group, (3,)*len(group)))
        else:
            data.extend(_pack(digits, 1))
    return _frame(2, mode, len(values), mask.to_bytes((_PLANES[mode]+7)//8, "big") + data)


def _read_signed(packet):
    mode, count, data = _read(packet, 2)
    if mode == 6:
        return _read_alphabet(data, count)
    if mode >= len(_MODES):
        raise ValueError("Unknown signed mode")
    if mode == 0:
        return [x if x < 128 else x-256 for x in _unpack(data, count, 8)]
    size = (_PLANES[mode]+7)//8
    mask = int.from_bytes(data[:size], "big")
    if len(data) < size or mask >= 1 << _PLANES[mode]:
        raise ValueError("Invalid plane mask")
    data = data[size:]
    values = [0]*count
    for j in range(_PLANES[mode]):
        if not (mask >> j) & 1:
            continue
        if mode == 4:
            size = (count+4)//5
            if len(data) < size:
                raise ValueError("Truncated ternary plane")
            digits = [d for i, v in enumerate(data[:size])
                      for d in _digits(v, (3,)*min(5, count-5*i))]
            weight = 3**j
        else:
            size = (count+7)//8
            digits = _unpack(data[:size], count, 1)
            weight = (-2)**j if mode == 3 else 2**j
        data = data[size:]
        for k, digit in enumerate(digits):
            values[k] += (-1 if digit == 2 else digit)*weight
    if mode == 1:
        values = [x if x < 128 else x-256 for x in values]
    if mode == 2:
        values = [(x >> 1) ^ -(x & 1) for x in values]
    if mode == 5:
        if 256 in values:
            raise ValueError("Negative zero in sign-magnitude plane")
        values = [256-x if x >= 256 else x for x in values]
    if data or any(v < -128 or v > 127 for v in values):
        raise ValueError("Trailing data or residual outside signed byte")
    return values


def _residuals(candidate, *, union=False):
    scales = range(1, 128)
    source = {"full": list(range(-128, 128)), "negative": [0, -128]*128}
    source.update({str(s): [-s, 0, s, 0]*64 for s in scales})
    outputs, results, alphabet_bytes = {}, {}, {}
    modes = (0, 3, 4) if candidate else (0, 1, 2, 5)
    if union:
        modes = range(7 if candidate else 6)
    witnesses = ("full", "negative", "1", "2", "3", "27", "64", "81")
    for label, values in source.items():
        frames = [_signed(values, m) for m in modes]
        packet = min(frames, key=len)
        outputs[label] = _read_signed(packet)
        results[label] = [_MODES[packet[1]], len(packet)]
        if 6 in modes and label in witnesses:
            alphabet_bytes[label] = len(frames[6])
    return dict(source=source, output=outputs, checks=outputs == source,
                Bs=sum(n for _, n in results.values()),
                details=dict(witnesses={k: results[k] for k in witnesses},
                             alphabet_trial_bytes=alphabet_bytes,
                             mode_counts=dict(Counter(m for m, _ in results.values())),
                             bytes_by_scale=[results[str(s)][1] for s in scales]))


_SCHEMAS = ((3, 5, 7, 3, 2), (4, 2, 8, 2))
_GROUPS = (1, 1, 8)


def _layout(schema, mode):
    fields = _SCHEMAS[schema]
    if mode == 0:
        fields = tuple(1 << (b-1).bit_length() for b in fields)
    group = _GROUPS[mode]
    return fields*group, (prod(fields)**group-1).bit_length()


def _mixed(schema, records, mode):
    bases, width = _layout(schema, mode)
    group = _GROUPS[mode]
    ranks = []
    for first in range(0, len(records), group):
        digits = sum(records[first:first+group], ())
        ranks.append(_rank(digits + (0,)*(len(bases)-len(digits)), bases))
    return _frame(3, schema*3+mode, len(records), _pack(ranks, width))


def _read_mixed(packet):
    selector, count, data = _read(packet, 3)
    schema, mode = divmod(selector, 3)
    if schema >= len(_SCHEMAS):
        raise ValueError("Unknown record schema")
    fields = _SCHEMAS[schema]
    group = _GROUPS[mode]
    bases, width = _layout(schema, mode)
    records = []
    for v in _unpack(data, (count+group-1)//group, width):
        digits = _digits(v, bases)
        for i in range(0, len(digits), len(fields)):
            record = digits[i:i+len(fields)]
            _rank(record, fields)  # reject unused independent field codes
            records.append(record)
    if any(any(row) for row in records[count:]):
        raise ValueError("Nonzero unused record")
    return records[:count]


def _records(candidate):
    source, outputs, sizes = {}, {}, {}
    for name, schema in (("mixed", 0), ("binary", 1), ("isolated", 0)):
        records = list(product(*map(range, _SCHEMAS[schema])))
        if name == "isolated":
            records = records[-1:]
        frames = [_mixed(schema, records, m) for m in ((1, 2) if candidate else (0,))]
        packet = min(frames, key=len)
        source[name] = records
        outputs[name] = _read_mixed(packet)
        sizes[name] = dict(selected=len(packet), tried=[len(f) for f in frames])
    return dict(source=source, output=outputs, checks=outputs == source,
                Bs=sum(item["selected"] for item in sizes.values()), details=sizes)


def gaussian_point(word):
    """Horner evaluation in base -1+i, most significant digit first."""
    if not 0 <= word < 256:
        raise ValueError("Expected byte")
    x = y = 0
    for bit in reversed(range(8)):
        x, y = -x-y+((word >> bit) & 1), x-y
    return x, y


def gaussian_address(point):
    x, y = point
    address = 0
    for j in range(8):
        bit = (x+y) & 1
        address |= bit << j
        x, y = (y-x+bit)//2, (bit-x-y)//2
    if (x, y) != (0, 0):
        raise ValueError("Point outside eight-digit support")
    return address


def _stencils(candidate):
    support = {gaussian_point(i) for i in range(256)}
    points = sorted(support)
    xmin, ymin = min(x for x, y in points), min(y for x, y in points)

    def morton(point):
        x, y = point[0]-xmin, point[1]-ymin
        return sum((((x >> i) & 1) + 2*((y >> i) & 1)) << (2*i)
                   for i in range(max(x.bit_length(), y.bit_length())))

    order = sorted(points, key=gaussian_address if candidate else morton)
    addresses = {point: i for i, point in enumerate(order)}
    # Both arrays carry the same arbitrary per-point label, in different orders.
    labels = {point: i for i, point in enumerate(points)}
    cells = bytes(labels[p] for p in order)
    outputs, expected = [], []
    touches = {4: 0, 16: 0, 64: 0}
    for x, y in points:
        stencil = [(x, y), (x-1, y), (x+1, y), (x, y-1), (x, y+1)]
        indices = [addresses[p] for p in stencil if p in support]
        for block in touches:
            touches[block] += len({i//block for i in indices})
        outputs.append([cells[i] for i in indices])
        expected.append([labels[p] for p in stencil if p in support])
    checks = (len(points) == 256 and outputs == expected
              and all(gaussian_address(gaussian_point(i)) == i for i in range(256)))
    return dict(source=points, output=outputs, checks=checks, Bs=None, touched=touches[16],
                details=dict(block_visits={str(k): v for k, v in touches.items()},
                             points=len(points), directed_edges=sum(map(len, expected))-len(points)))


def evaluate(topic, arm):
    if topic not in TOPICS or arm not in ("A", "B"):
        raise ValueError("Unknown radix study or arm")
    if topic == "RAD-14":
        return dict(compute=None, touched=None, **_residuals(arm == "B", union=True))
    run = {"RAD-01": _census, "RAD-02": _residuals, "RAD-03": _records, "RAD-09": _stencils}
    return {"compute": None, "touched": None, **run[topic](arm == "B")}
