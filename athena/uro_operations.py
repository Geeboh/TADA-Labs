"""Small reversible operation experiments with a separate bounded reader.

Profile 0x51 reuses the eight-byte atlas wrapper. The selector's top bit
chooses zlib level 9 on the entire body. The other bits name the operation.
No routine reads an external dataset or evaluates arbitrary expressions.
"""
from itertools import combinations
from random import Random
from struct import iter_unpack
import zlib

from . import atlas_radix as wire

TOPICS = {
    "URO-61": ("RA", "Fixed versus adaptive change-point partitions", "Bs", "LAB-001, LAB-003"),
    "URO-67": ("RA", "Causal integer deconvolution", "Bs", "LAB-F01, LAB-003"),
    "URO-101": ("RA", "Recursion beyond one differencing pass", "Bs", "FRA-01, LAB-001"),
    "URO-116": ("RA", "Greedy versus exhaustive stopping", "Bs", "FRA-01, ATHENA-META"),
    "URO-121": ("RA", "An operation on a paid reference", "Bs", "LAB-F01, FRA-01"),
    "URO-123": ("RA", "Reversible lifting of two byte channels", "Bs", "LAB-003"),
    "URO-124": ("RA", "Interleaving before entropy coding", "Bs", "LAB-003, LAB-004"),
    "URO-134": ("CE", "Fused reconstruction and aggregation", "touched", "LAB-001, LAB-003"),
}

_BLOCKS = "Six synthetic 256-byte blocks including polynomial, step and independent noise controls."
_PAIRS = "Six synthetic pairs of 256-byte channels including independent and duplicated controls."
CONTRACTS = {
    "URO-61": dict(domain="Four 256-byte streams with aligned, displaced or absent transitions.",
                   semantics="Bit-pack four local ranges at fixed quarters or search all 455 partitions on a 16-byte grid.",
                   limits="Three cut bytes charged only for adaptive partitions. Fixed four ranges, no entropy coding."),
    "URO-67": dict(domain="Four 256-byte observations including matched and mismatched kernels.",
                   semantics="Direct bytes versus exact integer inverse of an eight-tap moving sum, zero initial state.",
                   limits="Truncated causal output. Forced inverse with wider coefficients if required. No blind recovery claim."),
    "URO-101": dict(domain=_BLOCKS,
                    semantics="Choose depth 0–1 or 0–4 of modular differences. Store every seed and encode the depth.",
                    limits="Same raw or zlib choice at each depth. An expanded menu cannot worsen selected byte cost."),
    "URO-116": dict(domain="Four modular polynomials perturbed by period seven, a repeated ramp and fresh noise.",
                    semantics="Stop on the first non-improvement or inspect all five fully framed residual depths.",
                    limits="Compare search count too. The optimum is local to this menu."),
    "URO-121": dict(domain=_PAIRS,
                    semantics="Direct pair versus also allowing a modulo-256 affine rule and correction from the first channel.",
                    limits="Charge the first channel, scale, offset and residual. A missing reference prevents decoding."),
    "URO-123": dict(domain=_PAIRS,
                    semantics="Planar channel pair versus modular midpoint and signed wrapped difference.",
                    limits="Both channels preserved. Fixed transform before raw or zlib selection. Inspect per-pair losses."),
    "URO-124": dict(domain=_PAIRS,
                    semantics="Planar channel pair versus alternating left and right bytes before raw or zlib selection.",
                    limits="Same samples and histograms as URO-123. No separate evidence of physical access or recovery."),
    "URO-134": dict(domain="Modular first differences of six synthetic byte sequences.",
                    semantics="Count samples at least 128 and sum them, with or without a materialised reconstruction.",
                    limits="Logical byte visits for the query only. Excludes verification, header parsing and scalar state. No I/O claim."),
}

_PROFILE = 0x51
_FIXED, _ADAPTIVE, _INVERSE, _WIDE, _AFFINE, _LIFT, _ZIP = range(5, 12)
_SCALES = (1, 2, 3, 255)


def _frame(mode, size, body, compress=True):
    packet = wire._frame(_PROFILE, mode, size, body)
    if not compress:
        return packet
    packed = wire._frame(_PROFILE, mode | 128, size, zlib.compress(body, 9))
    return min(packet, packed, key=len)


def _read_ranges(mode, body):
    cuts = (64, 128, 192)
    if mode == _ADAPTIVE:
        cuts, body = tuple(body[:3]), body[3:]
        if len(cuts) != 3 or any(x % 16 for x in cuts):
            raise ValueError("Invalid partition grid")
    decoded = bytearray()
    for stop in (*cuts, 256):
        size = stop - len(decoded)
        if size <= 0 or len(body) < 2 or body[1] > 8:
            raise ValueError("Invalid range description")
        base, width = body[:2]
        end = 2 + (size * width + 7) // 8
        decoded.extend(base + x for x in wire._unpack(body[2:end], size, width))
        body = body[end:]
    if body:
        raise ValueError("Trailing range bytes")
    return bytes(decoded)


def decode(frame):
    """Recover both channels or the entire block using only a profile 0x51 frame."""
    selector, size, body = wire._read(frame, _PROFILE)
    mode = selector & 127
    if selector & 128:
        obj = zlib.decompressobj()
        try:
            body = obj.decompress(body, 2 * size + 1)
        except zlib.error as exc:
            raise ValueError("Damaged stream") from exc
        if not obj.eof or obj.unused_data or len(body) > 2 * size:
            raise ValueError("Overflow, truncation or trailing stream")
    if mode in (_FIXED, _ADAPTIVE) and size == 256:
        return _read_ranges(mode, body)
    expected = 2 * size if mode == _WIDE else size + 2 if mode == _AFFINE else size
    if len(body) != expected:
        raise ValueError("Incorrect body length")
    if mode <= 4 and size > mode:
        # Seed i is the initial value before making difference i+1.
        data = body[mode:]
        for seed in reversed(body[:mode]):
            prefix = bytearray([seed])
            for x in data:
                prefix.append((prefix[-1] + x) % 256)
            data = bytes(prefix)
        return data
    if mode in (_INVERSE, _WIDE):
        x = [v for v, in iter_unpack(">h", body)] if mode == _WIDE else list(body)
        return bytes(sum(x[max(0, i - 7):i + 1]) for i in range(size))
    if size % 2:
        raise ValueError("Incomplete pair")
    if mode == _ZIP:
        return body[::2] + body[1::2]
    if mode == _AFFINE and body[0] in _SCALES:
        a, b = body[:2]
        left, errors = body[2:2 + size // 2], body[2 + size // 2:]
        return left + bytes((a * x + b + r) % 256 for x, r in zip(left, errors, strict=True))
    if mode == _LIFT:
        mid, delta = body[:size // 2], body[size // 2:]
        left = bytes((m - (d if d < 128 else d - 256) // 2) % 256 for m, d in zip(mid, delta))
        return left + bytes((x + d) % 256 for x, d in zip(left, delta))
    raise ValueError("Unknown or inapplicable operator")


def _partition(data, alt):
    grid = range(0, 257, 16)

    def pack(block):
        base = min(block)
        width = (max(block) - base).bit_length()
        return bytes([base, width]) + wire._pack([v - base for v in block], width)

    candidates = list(combinations(grid[1:-1], 3)) if alt else [(64, 128, 192)]
    segments = {}

    def encode(cuts):
        blocks = []
        for start, stop in zip((0, *cuts), (*cuts, 256)):
            if (start, stop) not in segments:
                segments[start, stop] = pack(data[start:stop])
            blocks.append(segments[start, stop])
        return (bytes(cuts) if alt else b"") + b"".join(blocks)

    body, cuts = min(((encode(c), c) for c in candidates), key=lambda row: len(row[0]))
    packet = _frame(_ADAPTIVE if alt else _FIXED, 256, body, compress=False)
    return packet, dict(cuts=list(cuts), candidates=len(candidates))


def _inverse(data, alt):
    if not alt:
        return _frame(0, len(data), data), dict(coefficient_bytes=1)
    # y[i] - y[i-1] = x[i] - x[i-8]. This is integer, not modular.
    x = []
    for i, y in enumerate(data):
        x.append(y - (data[i - 1] if i else 0) + (x[i - 8] if i >= 8 else 0))
    wide = min(x) < 0 or max(x) > 255
    body = b"".join(v.to_bytes(2, "big", signed=True) for v in x) if wide else bytes(x)
    packet = _frame(_WIDE if wide else _INVERSE, len(data), body)
    return packet, dict(coefficient_bytes=1 + int(wide), minimum=min(x), maximum=max(x))


def _difference(data):
    return data[:1] + bytes((y - x) % 256 for x, y in zip(data, data[1:]))


def _search(data, last, greedy):
    seeds, residual = b"", data
    frames = [_frame(0, len(data), data)]
    for depth in range(1, last + 1):
        seeds += residual[:1]
        residual = _difference(residual)[1:]
        frames.append(_frame(depth, len(data), seeds + residual))
        if greedy and len(frames[-1]) >= len(frames[-2]):
            break
    chosen = min(frames, key=len)
    return chosen, dict(depth=chosen[1] & 127, tried_bytes=list(map(len, frames)))


def _channels(topic, data, alt):
    left, right = data[:len(data)//2], data[len(data)//2:]
    pairs = list(zip(left, right, strict=True))
    if not alt:
        return _frame(0, len(data), data), dict(layout="planar")
    if topic == "URO-124":
        return _frame(_ZIP, len(data), bytes(v for pair in pairs for v in pair)), dict(layout="zip")
    if topic == "URO-123":
        delta = [(y - x + 128) % 256 - 128 for x, y in pairs]
        mid = bytes((x + d // 2) % 256 for x, d in zip(left, delta))
        body = mid + bytes(d % 256 for d in delta)
        return _frame(_LIFT, len(data), body), dict(layout="lifting")

    options = [_frame(0, len(data), data)]
    for a in _SCALES:
        b = (right[0] - a * left[0]) % 256
        errors = bytes((y - a * x - b) % 256 for x, y in pairs)
        options.append(_frame(_AFFINE, len(data), bytes([a, b]) + left + errors))
    best = min(range(len(options)), key=lambda k: len(options[k]))
    return options[best], dict(scale=([None] + list(_SCALES))[best], tried_bytes=list(map(len, options)))


def _fixtures(topic):
    noise = Random(1812).randbytes(256)
    if topic == "URO-61":
        return dict(aligned=b"a"*64 + b"z"*192, offset=b"a"*48 + b"z"*208,
                    scattered=bytes((x % 4) + (160 if 80 <= i < 176 else 0) for i, x in enumerate(noise)),
                    noise=noise)
    if topic == "URO-67":
        source = [v % 32 for v in noise]

        def convolve(width):
            return bytes(sum(source[max(0, i + 1 - width):i + 1]) for i in range(len(source)))
        return dict(matched=convolve(8), mismatch=convolve(7), constant=bytes([41])*256, noise=noise)
    if topic == "URO-116":
        mixed = {f"degree_{k}": bytes((i**k + i % 7) % 256 for i in range(256))
                 for k in range(1, 5)}
        return dict(mixed, repeat=bytes(range(16))*16, noise=Random(1116).randbytes(256))
    if topic in ("URO-101", "URO-134"):
        return dict(ramp=bytes(range(256)), quadratic=bytes(i*i % 256 for i in range(256)),
                    cubic=bytes(i**3 % 256 for i in range(256)), step=b"a"*90 + b"b"*166,
                    impulses=bytes(255 if i % 31 == 0 else 0 for i in range(256)), noise=noise)
    # Splitting an odd-period stream into even and odd channels changes
    # which repeats the byte coder can find, without changing the histogram.
    periodic = (Random(454).randbytes(31) * 17)[:512]
    return dict(odd_period=periodic[::2] + periodic[1::2], duplicate=noise*2, complement=noise + bytes(255-v for v in noise),
                affine=noise + bytes((3*v + 17 + (i % 43 == 0)) % 256 for i, v in enumerate(noise)),
                ramp=bytes(range(256)) + bytes((v+1) % 256 for v in range(256)),
                noise=noise + Random(1506).randbytes(256))


def _query(blocks, fused):
    source, results, details = {}, {}, {}
    for name, raw in blocks.items():
        encoded = _difference(raw)
        source[name] = encoded.hex()
        value = count = total = 0
        materialised = bytearray()
        for x in encoded:
            value = (value + x) % 256
            if fused:
                if value >= 128:
                    count += 1
                    total += value
            else:
                materialised.append(value)
        for v in materialised:
            if v >= 128:
                count += 1
                total += v
        results[name] = [count, total]
        details[name] = dict(read=len(encoded), written=len(materialised), reread=len(materialised))
    oracle = {k: [sum(v >= 128 for v in data), sum(v for v in data if v >= 128)]
              for k, data in blocks.items()}
    return dict(source=source, output=results, details=details, checks=results == oracle,
                touched=sum(sum(row.values()) for row in details.values()))


def evaluate(topic, arm):
    if topic not in TOPICS or arm not in ("A", "B"):
        raise ValueError("Unknown operation comparison")
    alt, blocks = arm == "B", _fixtures(topic)
    if topic == "URO-134":
        return _query(blocks, alt)
    source, output, details = {}, {}, {}
    for name, data in blocks.items():
        if topic == "URO-61":
            packet, row = _partition(data, alt)
        elif topic == "URO-67":
            packet, row = _inverse(data, alt)
        elif topic == "URO-101":
            packet, row = _search(data, 4 if alt else 1, False)
        elif topic == "URO-116":
            packet, row = _search(data, 4, not alt)
        else:
            packet, row = _channels(topic, data, alt)
        source[name], output[name] = data.hex(), decode(packet).hex()
        details[name] = dict(row, stored_bytes=len(packet), selector=packet[1])
    return dict(source=source, output=output, details=details, checks=source == output,
                Bs=sum(row["stored_bytes"] for row in details.values()))
