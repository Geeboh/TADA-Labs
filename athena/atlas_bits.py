"""Three independent, synthetic bit-coding comparisons. No FRA1 changes.

All sizes count complete B1 frames. The two-byte version, one-byte mode,
four-byte decoded length and four-byte CRC cost 11 bytes in every mode.
Fields are big-endian. Bits are MSB first with zero padding to a byte.
"""
from collections import Counter
from random import Random
from zlib import crc32


TOPICS = {
    "BIT-02": ("RA", "Bit versus byte aligned dictionary copies", "Bs", "FRA-01, LAB-004"),
    "BIT-03": ("RA", "Constant bit planes versus frame of reference", "Bs", "FRA-01, LAB-001, LAB-003"),
    "BIT-04": ("RA", "Transform tags on every ordered byte pair", "Bs", "FRA-01, LAB-F01"),
}

CONTRACTS = {
    "BIT-02": dict(
        domain="Nine 512-byte blocks with equal first halves, one aligned, seven shifted, one noise.",
        semantics="Greedy 32-bit copies from the priced prefix, literal runs and whole-block raw fallback.",
        limits="Fixed dictionary and match length. The shift mix is designed, not an archive frequency estimate.",
    ),
    "BIT-03": dict(
        domain="Five independent 128-byte integer blocks with varying invariant bits and ranges.",
        semantics="Preserve every byte using minimum-plus-offset or constant planes. Both allow raw fallback.",
        limits="No float, mask or terrain fidelity claim. A narrow range across a carry can destroy constant planes.",
    ),
    "BIT-04": dict(
        domain="All 65,536 ordered pairs, independently coded in one frame with uniform weight.",
        semantics="Send x, then a tagged five-bit action on x or a tagged literal y. Compare raw pairs.",
        limits="No context, entropy coder or whole-frame fallback in this forced-mode diagnostic. "
               "An orbit alone cannot identify a member.",
    ),
}


def _bits(data):
    return "".join(f"{x:08b}" for x in data)


def _pack(bits):
    if not bits:
        return b""
    return int(bits + "0" * (-len(bits) % 8), 2).to_bytes((len(bits) + 7) // 8, "big")


def _frame(mode, size, payload):
    record = b"B1" + mode + size.to_bytes(4, "big") + payload
    return record + crc32(record).to_bytes(4, "big")


class _Reader:
    def __init__(self, payload):
        self.bits = _bits(payload)
        self.pos = 0

    def take(self, n):
        start = self.pos
        self.pos += n
        if self.pos > len(self.bits):
            raise ValueError("Truncated field")
        return self.bits[start:self.pos]

    def number(self, n):
        return int(self.take(n), 2) if n else 0

    def finish(self):
        tail = self.bits[self.pos:]
        if len(tail) >= 8 or "1" in tail:
            raise ValueError("Trailing data or nonzero padding")


def _actions(x):
    """Enumerate IDs in wire order. Low three bits rotate left after optional reversal."""
    for flip in (0, 255):
        for v in (x, int(f"{x:08b}"[::-1], 2)):
            for k in range(8):
                yield (((v << k) | (v >> (8 - k))) & 255) ^ flip


def _pair_payload(data):
    actions = [list(_actions(x)) for x in range(256)]
    counts = [Counter(row) for row in actions]
    # Lowest ID breaks ties within a pair. Other IDs remain valid for decoding.
    codes = [{y: f"0{row.index(y):05b}" for y in count}
             for row, count in zip(actions, counts)]
    tags = []
    hits = ties = 0
    for x, y in zip(data[::2], data[1::2], strict=True):
        tag = codes[x].get(y)
        if tag is not None:
            hits += 1
            ties += counts[x][y] > 1
        else:
            tag = f"1{y:08b}"
        tags.append(f"{x:08b}" + tag)
    details = dict(pairs=len(tags), transform_hits=hits, tied_hits=ties, escapes=len(tags) - hits,
                   rotation_classes=len({min(row[:8]) for row in actions}),
                   reflection_rotation_classes=len({min(row[:16]) for row in actions}),
                   complement_rotation_classes=len({min(row[:8] + row[16:24]) for row in actions}),
                   full_classes=len({min(row) for row in actions}))
    return _pack("".join(tags)), details


def _decode_pairs(reader, size):
    if size % 2:
        raise ValueError("Incomplete pair")
    out = bytearray()
    for _ in range(size // 2):
        seed = reader.take(8)
        if reader.number(1):
            y = reader.number(8)
        else:
            # Separate string evaluator, independent of the encoder's integer table.
            flip, reverse, k = reader.number(1), reader.number(1), reader.number(3)
            seq = seed[::-1] if reverse else seed
            y = int(seq[k:] + seq[:k], 2) ^ (255 if flip else 0)
        out.extend((int(seed, 2), y))
    return bytes(out)


def _copies(data, bitwise):
    """Greedy parse. Both offsets and literal lengths use the selected alignment."""
    first, second = _bits(data[:256]), _bits(data[256:])
    unit, width = (1, 11) if bitwise else (8, 8)
    index = {}
    for i in range(0, len(first) - 31, unit):
        index.setdefault(first[i:i + 32], i // unit)
    tokens = []
    start = pos = copies = 0
    while pos < len(second):
        offset = index.get(second[pos:pos + 32])
        if offset is None:
            pos += unit
            continue
        if start < pos:
            tokens.append(f"0{(pos - start) // unit - 1:0{width}b}" + second[start:pos])
        tokens.append(f"1{offset:0{width}b}")
        copies += 1
        pos += 32
        start = pos
    if start < pos:
        tokens.append(f"0{(pos - start) // unit - 1:0{width}b}" + second[start:pos])
    return data[:256] + _pack("".join(tokens)), copies


def _decode_copies(reader, bitwise):
    dictionary = reader.take(2048)
    unit, width = (1, 11) if bitwise else (8, 8)
    target = ""
    while len(target) < 2048:
        copy, address = reader.number(1), reader.number(width)
        if copy:
            start = address * unit
            if start + 32 > 2048:
                raise ValueError("Reference outside prefix")
            target += dictionary[start:start + 32]
        else:
            target += reader.take((address + 1) * unit)
    if len(target) != 2048:
        raise ValueError("Copy or run exceeded block")
    return _pack(dictionary + target)


def _planes(data):
    mask = 0
    for v in data:
        mask |= v ^ data[0]
    payload = _pack("".join(str(v >> k & 1) for k in range(8) if mask >> k & 1 for v in data))
    return bytes((mask, data[0] & ~mask)) + payload


def _offsets(data):
    base = min(data)
    width = (max(data) - base).bit_length()
    packed = _pack("".join(f"{v - base:0{width}b}" for v in data)) if width else b""
    return bytes((base, width)) + packed


def decode(frame):
    """Read one bounded B1 packet without the encoder's index or any original data."""
    if not 11 <= len(frame) <= 11 + 17 * 8192 or frame[:2] != b"B1":
        raise ValueError("Invalid B1 frame")
    if crc32(frame[:-4]) != int.from_bytes(frame[-4:], "big"):
        raise ValueError("Checksum mismatch")
    mode, size, payload = frame[2:3], int.from_bytes(frame[3:7], "big"), frame[7:-4]
    if not 1 <= size <= 131072:
        raise ValueError("Invalid output bound")
    if mode == b"R" and len(payload) == size:
        return payload
    reader = _Reader(payload)
    if mode == b"T":
        out = _decode_pairs(reader, size)
    elif mode in (b"A", b"B") and size == 512:
        out = _decode_copies(reader, mode == b"B")
    elif mode == b"P" and size == 128:
        mask, fixed = reader.number(8), reader.number(8)
        if mask & fixed:
            raise ValueError("Variable bits in fixed field")
        values = [fixed] * size
        for k in range(8):
            if mask & (1 << k):
                for i in range(size):
                    values[i] |= reader.number(1) << k
        out = bytes(values)
    elif mode == b"F" and size == 128:
        base, width = reader.number(8), reader.number(8)
        if width > 8:
            raise ValueError("Invalid offset width")
        out = bytes(base + reader.number(width) for _ in range(size))
    else:
        raise ValueError("Unexpected mode or size")
    reader.finish()
    return out


def _fixtures(topic):
    rng = Random(8021)
    if topic == "BIT-04":
        return {"pairs": bytes(v for x in range(256) for y in range(256) for v in (x, y))}
    if topic == "BIT-03":
        return {
            "flat": bytes([31]) * 128,
            "narrow": bytes(120 + rng.randrange(8) for _ in range(128)),
            "scattered": bytes(rng.choice((3, 7, 131, 135)) for _ in range(128)),
            "carry": bytes(124 + rng.randrange(8) for _ in range(128)),
            "noise": rng.randbytes(128),
        }
    prefix = rng.randbytes(256)
    bits = _bits(prefix)
    blocks = {"aligned": prefix * 2, "noise": prefix + rng.randbytes(256)}
    for shift in range(1, 8):
        # Distinct source and destination offsets, with random boundary bits.
        edge = _bits(rng.randbytes(2))
        start = (2 * shift) % 8
        target = edge[:shift] + bits[start:start + 2032] + edge[shift:]
        blocks[f"shift{shift}"] = prefix + _pack(target)
    return blocks


def evaluate(topic, arm):
    if topic not in TOPICS or arm not in ("A", "B"):
        raise ValueError("Unknown bit comparison")
    blocks = _fixtures(topic)
    candidate = arm == "B"
    recovered, details = {}, {}
    total = 0
    for name, data in blocks.items():
        raw = _frame(b"R", len(data), data)
        stats = {}
        if topic == "BIT-04":
            # Force this grammar to reveal expansion. A production selector could retain raw.
            packet = raw
            if candidate:
                payload, stats = _pair_payload(data)
                packet = _frame(b"T", len(data), payload)
        else:
            if topic == "BIT-02":
                mode = b"B" if candidate else b"A"
                payload, stats["attempted_copies"] = _copies(data, candidate)
            else:
                mode = b"P" if candidate else b"F"
                payload = _planes(data) if candidate else _offsets(data)
            coded = _frame(mode, len(data), payload)
            stats["coded_bytes"] = len(coded)
            packet = min((raw, coded), key=len)
        recovered[name] = decode(packet)
        total += len(packet)
        details[name] = dict(stats, mode=packet[2:3].decode(), stored_bytes=len(packet))
    return dict(source={k: v.hex() for k, v in blocks.items()},
                output={k: v.hex() for k, v in recovered.items()},
                checks=recovered == blocks, Bs=total, compute=None, touched=None, details=details)
