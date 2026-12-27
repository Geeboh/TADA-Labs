"""Framed constant references and cyclic order-8 address experiments.

C1 packets use MSB-first fields, zero tail padding and no external index.
The fixed decoder knows the generators and their 1,024-bit prefix bound.
"""
from math import isqrt
from struct import Struct
from zlib import crc32

TOPICS = {
    "CON-02": ("UKR", "First binary offsets versus literal bytes", "Bs", "FRA-01, LAB-F01"),
    "CON-05": ("RA", "One shared constant stride versus literals", "Bs", "FRA-01, PHOENIX"),
    "CON-08": ("CE", "Cyclic byte successor versus increment", "Bs", "FRA-01, LAB-004"),
    "CON-09": ("CE", "Cyclic byte successor versus exact overlap", "Bs", "FRA-01, LAB-004"),
    "CON-12": ("RA", "One patched constant stride versus exact matches", "Bs", "FRA-01, PHOENIX"),
}
_DOMAIN = "Four sliding-window streams of 256 bytes plus an ascending byte ramp"
CONTRACTS = {
    key: dict(domain=domain, semantics="C1 lossless byte streams with mode, count and CRC32",
              limits=limit + " Shared decoder code excluded. No normality or real-corpus claim.")
    for key, domain, limit in [
        ("CON-02", "All 256 values once per 1,024-bit fractional prefix",
         "Independent fixed-width references with explicit misses, deliberately no block fallback."),
        ("CON-05", "Four planted constant strides, a near miss, a ramp and a modular progression",
         "Exact strides 1..8 only, otherwise raw. Positive controls deliberately use the dictionary."),
        ("CON-08", _DOMAIN, "One prefer-one cycle versus +1 modulo 256, each with raw fallback."),
        ("CON-09", _DOMAIN, "Same cycle challenged by one-bit overlap coding with raw fallback."),
        ("CON-12", "CON-05 plus one two-byte substitution control",
         "One byte position and replacement allowed on a planted stride. Raw fallback on misses."),
    ]
}
_NAMES = ("pi", "e", "sqrt2", "phi")
_WIDTH = 1024
_HEADER = Struct(">2sBH")
# Mode 0 literal, 1..4 address, 5..8 stride, 9 increment, 10 cycle, 11 overlap.
# Modes 12..15 use a stride plus one unsigned position byte and replacement byte.


def _atan(q, scale):
    """Enclose scale * atan(1/q) with integer endpoints, rounding outwards."""
    lo = hi = k = 0
    power = q
    while True:
        term = scale // ((2*k + 1) * power)
        if not term:  # Alternating remainder is smaller than the first omitted term.
            return lo - 1, hi + 1
        lo += -term - 1 if k % 2 else term
        hi += -term if k % 2 else term + 1
        k += 1
        power *= q*q


def _certify(lo, hi):
    if lo >> 32 != hi >> 32:
        raise ArithmeticError("unresolved prefix")
    return (lo >> 32) % (1 << _WIDTH)


def prefixes():
    """Fractional bits as integers. Discard guard bits only after agreement."""
    unit = 1 << _WIDTH
    scale = unit << 32
    a, b = _atan(5, scale)
    c, d = _atan(239, scale)
    pi = _certify(16*a - 4*d, 16*b - 4*c)
    factorial = 1
    count = total = 0
    while term := scale // factorial:
        total += term
        count += 1
        factorial *= count
    # At most one unit per rounded term, then a tail bounded by 1 + 1/2 + ...
    e = _certify(total, total + count + 2)
    return (pi, e, isqrt(2*unit*unit) - unit, (isqrt(5*unit*unit) - unit) // 2)


def dictionaries():
    return tuple(bytes((value >> i) & 255 for i in range(_WIDTH - 8, -1, -1))
                 for value in prefixes())


def successors():
    """Prefer-one walk seeded with 00000000, indexed by the current byte."""
    order = [0]
    seen = {0}
    for _ in range(255):
        low = (order[-1] << 1) & 255
        value = low if low + 1 in seen else low + 1
        order.append(value)
        seen.add(value)
    if len(seen) != 256 or (order[-1] << 1) & 255:
        raise ArithmeticError("invalid order-8 cycle")
    table = bytearray(256)
    for i, value in enumerate(order):
        table[value] = order[(i + 1) % 256]
    return bytes(table)


def _pack(bits):
    padded = bits + "0" * (-len(bits) % 8)
    return int(padded, 2).to_bytes(len(padded) // 8, "big")


def _frame(mode, data, body):
    prefix = _HEADER.pack(b"C1", mode, len(data))
    return prefix + body + crc32(prefix + body + data).to_bytes(4, "big")


def _stride(data, tables):
    for j, table in enumerate(tables):
        for start, value in enumerate(table):
            if value == data[0]:
                for step in range(1, 9):
                    if table[start:start + step*len(data):step] == data:
                        return _frame(5+j, data, ((start << 3) | (step-1)).to_bytes(2, "big"))
    return None


def _patched_stride(data, tables):
    """A single substitution leaves at least one endpoint intact."""
    if len(data) <= 4:  # Four body bytes cannot improve on raw.
        return None
    for j, table in enumerate(tables):
        for step in range(1, 9):
            span = (len(data)-1) * step
            for start in range(len(table)-span):
                if table[start] != data[0] and table[start+span] != data[-1]:
                    continue
                predicted = table[start:start+span+1:step]
                pos = next((i for i, x in enumerate(data) if x != predicted[i]), None)
                if pos is not None and predicted[pos+1:] == data[pos+1:]:
                    address = ((start << 3) | (step-1)).to_bytes(2, "big")
                    return _frame(12+j, data, address + bytes([pos, data[pos]]))
    return None


def encode(data, mode):
    """Select raw on expansion or a tie, except in the forced address experiment."""
    if not 1 <= len(data) <= 256:
        raise ValueError("input size")
    raw = _frame(0, data, data)
    if mode == 0:
        return raw
    if mode in range(1, 5):
        table = dictionaries()[mode-1]
        fields = []
        for value in data:
            pos = table.find(bytes([value]))
            fields.append(f"1{pos:010b}" if pos >= 0 else f"0{value:08b}")
        return _frame(mode, data, _pack("".join(fields)))
    if mode in ("stride", "patched"):
        tables = dictionaries()
        packet = _stride(data, tables)
        if packet is None and mode == "patched":
            packet = _patched_stride(data, tables)
    elif mode in (9, 10, 11):
        fields = [f"{data[0]:08b}"]
        cycle = successors() if mode == 10 else None
        for prev, value in zip(data, data[1:]):
            if mode == 11:
                if prev & 127 != value >> 1:
                    return raw
                fields.append(str(value & 1))
            else:
                predicted = cycle[prev] if cycle else (prev+1) % 256
                fields.append("1" if predicted == value else f"0{value:08b}")
        packet = _frame(mode, data, _pack("".join(fields)))
    else:
        raise ValueError("mode")
    return packet if packet and len(packet) < len(raw) else raw


def decode(packet):
    """Read a complete packet using only the fixed profile and packet bytes."""
    if not 10 <= len(packet) <= 361:
        raise ValueError("packet size")
    magic, mode, count = _HEADER.unpack_from(packet)
    if magic != b"C1" or mode > 15 or not 1 <= count <= 256:
        raise ValueError("header")
    body = packet[_HEADER.size:-4]
    if mode == 0:
        data = body
    elif 5 <= mode <= 8 or mode >= 12:
        patched = mode >= 12
        if len(body) != (4 if patched else 2):
            raise ValueError("stride length")
        start, step = divmod(int.from_bytes(body[:2], "big"), 8)
        table = dictionaries()[mode - (12 if patched else 5)]
        if start + (step+1)*(count-1) >= len(table):
            raise ValueError("stride range")
        data = bytes(table[start+i*(step+1)] for i in range(count))
        if patched:
            pos, value = body[2:]
            if pos >= count or value == data[pos]:
                raise ValueError("invalid correction")
            data = data[:pos] + bytes([value]) + data[pos+1:]
    else:
        bits = "".join(f"{byte:08b}" for byte in body)
        pos = 0

        def take(n):
            nonlocal pos
            pos += n
            if pos > len(bits):
                raise ValueError("truncated field")
            return int(bits[pos-n:pos], 2)

        if mode <= 4:
            table = dictionaries()[mode-1]
            data = bytearray()
            for _ in range(count):
                if take(1):
                    address = take(10)
                    if address >= len(table):
                        raise ValueError("offset range")
                    data.append(table[address])
                else:
                    data.append(take(8))
        else:
            data = bytearray([take(8)])
            cycle = successors() if mode == 10 else None
            for _ in range(count-1):
                prev = data[-1]
                if mode == 11:
                    value = ((prev & 127) << 1) | take(1)
                elif take(1):
                    value = cycle[prev] if cycle else (prev+1) % 256
                else:
                    value = take(8)
                data.append(value)
        if len(bits)-pos >= 8 or "1" in bits[pos:]:
            raise ValueError("padding")
        data = bytes(data)
    if len(data) != count or crc32(packet[:-4]+data) != int.from_bytes(packet[-4:], "big"):
        raise ValueError("length or checksum")
    return data


def evaluate(topic, arm):
    if topic not in TOPICS or arm not in ("A", "B"):
        raise ValueError("unknown comparison")
    tables = dictionaries()
    ramp = bytes(range(256))
    details = {}
    if topic == "CON-02":
        samples = dict.fromkeys(_NAMES, ramp)
        modes = [1, 2, 3, 4] if arm == "B" else [0]*4
        for name, table in zip(_NAMES, tables):
            first = sorted(table.index(x) for x in set(table))
            details[name] = dict(misses=256-len(first), median_lower=first[(len(first)-1)//2],
                                 last=first[-1])
    elif topic in ("CON-05", "CON-12"):
        samples = {name: table[7:7+64*s:s] for name, table, s in zip(_NAMES, tables, (1, 3, 5, 8))}
        almost = samples["pi"]
        samples.update(near=almost[:-1]+bytes([almost[-1] ^ 1]), ramp=ramp[:64],
                       modular=bytes(37*i % 256 for i in range(64)))
        if topic == "CON-12":
            samples["two"] = bytes([almost[0] ^ 1]) + samples["near"][1:]
            modes = ["patched" if arm == "B" else "stride"]*len(samples)
        else:
            modes = ["stride" if arm == "B" else 0]*len(samples)
    else:
        samples = {name: table[:256] for name, table in zip(_NAMES, tables)}
        samples["ramp"] = ramp
        control = 9 if topic == "CON-08" else 11
        modes = [10 if arm == "B" else control]*len(samples)
    source, output = {}, {}
    size = 0
    for (name, data), mode in zip(samples.items(), modes, strict=True):
        packet = encode(data, mode)
        source[name] = data.hex()
        output[name] = decode(packet).hex()
        size += len(packet)
        details.setdefault(name, {}).update(bytes=len(packet), mode=packet[2])
    return dict(source=source, output=output, checks=output == source, Bs=size,
                compute=None, touched=None, details=details)
