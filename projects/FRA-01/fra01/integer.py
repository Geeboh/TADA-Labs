"""Exact dyadic reference for finite IEEE binary32. No FP operations on the wire."""
from struct import pack, unpack

SIGN = 1 << 31
FRACTION = (1 << 23) - 1


def units(word):
    """Return the value in units of 2**-149. Exceptional words are opaque."""
    if type(word) is not int or not 0 <= word < 1 << 32:
        raise ValueError("expected a binary32 word")
    exponent = (word >> 23) & 255
    if exponent == 255 or word == SIGN:
        return None
    magnitude = word & FRACTION
    if exponent:
        magnitude = (magnitude | (1 << 23)) << (exponent - 1)
    return -magnitude if word & SIGN else magnitude


def word_of(value):
    """Reject nonrepresentable exact integers instead of silently rounding."""
    if type(value) is not int:
        raise ValueError("expected integer lattice units")
    a = abs(value)
    shift = max(0, a.bit_length() - 24)
    if shift > 253 or a != (a >> shift) << shift:
        raise ValueError("not representable in binary32")
    return (SIGN if value < 0 else 0) | ((shift << 23) + (a >> shift))


def encode(words):
    """Fixed geometry reference. Common power of two, signed values, raw escapes."""
    if not 1 <= len(words) <= 65535:
        raise ValueError("expected a bounded nonempty block")
    values = [units(w) for w in words]
    scale = min(((abs(v) & -abs(v)).bit_length() - 1 for v in values if v), default=0)
    scaled = [v >> scale for v in values if v is not None]
    width = max([1] + [1 + (v if v >= 0 else ~v).bit_length() for v in scaled])
    size = (width + 7) // 8
    mask = bytearray((len(values) + 7) // 8)
    body = bytearray()
    for i, (v, w) in enumerate(zip(values, words)):
        if v is None:
            mask[i // 8] |= 1 << (i % 8)
            body.extend(w.to_bytes(4, "big"))
        else:
            body.extend((v >> scale).to_bytes(size, "big", signed=True))
    return pack(">HHB", len(words), scale, size) + mask + body


def decode(packet):
    if type(packet) is not bytes or len(packet) < 5:
        raise ValueError("short header")
    n, shift, size = unpack(">HHB", packet[:5])
    pos = 5 + (n + 7) // 8
    if not n or shift > 276 or not 1 <= size <= 35 or len(packet) < pos:
        raise ValueError("invalid geometry")
    if n % 8 and packet[pos-1] >> (n % 8):
        raise ValueError("nonzero padding")
    out = []
    for i in range(n):
        literal = bool(packet[5 + i // 8] & (1 << (i % 8)))
        end = pos + (4 if literal else size)
        if end > len(packet):
            raise ValueError("truncation")
        v = int.from_bytes(packet[pos:end], "big", signed=not literal)
        if literal and units(v) is not None:
            raise ValueError("invalid escape")
        out.append(v if literal else word_of(v << shift))
        pos = end
    if pos != len(packet) or encode(out) != packet:
        raise ValueError("trailing bytes or noncanonical block")
    return out


def run():
    cases = {
        "quarter_steps": [word_of(i << 147) for i in range(-128, 128)],
        "extremes": [1, 0x7f7fffff, 0xff7fffff, 0, SIGN, 0x7f800000, 0xff800000,
                     0x7fa12345, 0xffc00001],
        "strata": [(s << 31) | (e << 23) | m for s in (0, 1) for e in range(256)
                   for m in (0, 1, 0x400000, FRACTION)],
    }
    report = {}
    for name, words in cases.items():
        packet = encode(words)
        if decode(packet) != words:
            raise ValueError("binary32 mismatch")
        _, scale, width = unpack(">HHB", packet[:5])
        report[name] = dict(words=len(words), raw_bytes=4*len(words), frame_bytes=len(packet),
                            scale_exponent=scale-149, signed_bytes=width,
                            raw_escapes=sum(units(w) is None for w in words),
                            exact_words=True, prefer="integer" if len(packet) < 4*len(words) else "raw")
    return {"schema": "fra01.dyadic/1", "cases": report, "max_signed_bits": 278,
            "scope": "finite storage and exact linear work only, mask kept independently",
            "control": "raw words only, no method tag, checksums or archive index in either arm"}
