"""Reversible synthetic views and explicit failure domains. No external media."""
from itertools import combinations
from random import Random
import zlib

from .atlas_radix import _frame, _read

TOPICS = {
    "URO-01": ("RA", "Byte prediction versus 16-bit PCM prediction", "Bs", "LAB-F01, LAB-001"),
    "URO-03": ("RA", "Image rows versus a linear predictor", "Bs", "LAB-002, LAB-003"),
    "URO-04": ("RA", "Motion compensation with a paid reference", "Bs", "LAB-003, LAB-004"),
    "URO-05": ("UKR", "Share a waveform across phase offsets", "Bs", "LAB-F01, FRA-01"),
    "URO-13": ("ER", "Interleave parity groups against contiguous erasures", "unrecovered", "LAB-003, SISYPHUS"),
    "URO-20": ("ER", "Survive a missing decoder with two representations", "unrecovered", "LAB-004, PHOENIX, SISYPHUS"),
}
CONTRACTS = {
    "URO-01": dict(domain="Four 512-byte streams, little-endian sample pairs.",
                   semantics="Second differences on bytes or 16-bit words, two zero initial values. Preserve all bits.",
                   limits="Even lengths only. Synthetic PCM interpretation, no acoustic channel or FLAC claim."),
    "URO-03": dict(domain="Four byte rasters, 16 rows of 32 columns.",
                   semantics="Subtract the previous byte or the byte one row above, with zero outside the stream.",
                   limits="Fixed width in the profile. No real imagery, selection or PNG container."),
    "URO-04": dict(domain="Four pairs of 256-byte frames, including an unrelated pair.",
                   semantics="Store frame one, then correct either zero motion or the best of 16 circular shifts.",
                   limits="One global displacement per frame. The motion arm always pays one byte for its shift."),
    "URO-05": dict(domain="Four banks of eight 64-byte cycles. The first cycle belongs to the packet.",
                   semantics="Predict each later cycle from the first, with a fixed or individually priced phase.",
                   limits="No frequency estimation. All 64 phases are searched, including for unrelated cycles."),
    "URO-13": dict(domain="Eight groups of three bytes plus XOR parity. All 275 linear bursts of length 1 to 10.",
                   semantics="Count failed whole-object recoveries for known erasures in group or column order.",
                   limits="Intact layout description. No wrapping, unknown corruption or device independence assumed."),
    "URO-20": dict(domain="Two framed copies, five dependency failures singly and in pairs, 15 scenarios.",
                   semantics="Compare two delta copies with one delta and one XOR copy. Count complete read failures.",
                   limits="Both codecs pre-installed. Equal weight per fault set is a stress test, not a reliability forecast."),
}


def _diff(data, width, inverse=False):
    if len(data) % width:
        raise ValueError("Partial sample")
    prev = older = 0
    result = bytearray()
    for i in range(0, len(data), width):
        x = int.from_bytes(data[i:i+width], "little")
        prediction = 2 * prev - older
        y = (x + prediction if inverse else x - prediction) % (1 << (8*width))
        result.extend(y.to_bytes(width, "little"))
        older, prev = prev, y if inverse else x
    return bytes(result)


def _shift(data, k):
    return data[k:] + data[:k]


def _transform(kind, mode, data, inverse=False):
    if mode not in (0, 1):
        raise ValueError("Unknown predictor")
    if kind == 1:
        return _diff(data, mode+1, inverse)
    if kind == 3:
        step = 32 if mode else 1
        output = bytearray()
        for i, x in enumerate(data):
            y = (output if inverse else data)[i-step] if i >= step else 0
            output.append((x+y if inverse else x-y) % 256)
        return bytes(output)
    if kind not in (4, 5):
        raise ValueError("Unknown profile")
    width, phases = (256, 16) if kind == 4 else (64, 64)
    first = data[:width]
    if len(data) != 512 + (512//width-1)*mode*inverse:
        raise ValueError("Wrong number of cycles")
    output = bytearray(first)
    stride = width + mode*inverse
    for i in range(width, len(data), stride):
        row = data[i:i+stride]
        if inverse:
            k = row[0] if mode else 0
            if k >= phases:
                raise ValueError("Unknown phase")
            ref = _shift(first, k)
            output.extend((x+y) % 256 for x, y in zip(row[mode:], ref, strict=True))
        else:
            def residual(k):
                return bytes((x-y) % 256 for x, y in zip(row, _shift(first, k), strict=True))
            k = max(range(phases), key=lambda j: residual(j).count(0)) if mode else 0
            if mode:
                output.append(k)
            output.extend(residual(k))
    return bytes(output)


def _encode(kind, mode, data):
    # Fixed predictor per arm. Both allow an independently decodable raw fallback.
    transformed = _transform(kind, mode, data)
    compressed = zlib.compress(transformed, 9)
    if len(compressed) >= len(data):
        return _frame(0xA0 + kind, 2, len(data), data)
    return _frame(0xA0 + kind, mode, len(data), compressed)


def _decode(kind, packet):
    mode, length, body = _read(packet, 0xA0 + kind)
    if length != 512 or mode > 2:
        raise ValueError("Unexpected media header")
    if mode == 2:
        result = body
    else:
        decoder = zlib.decompressobj()
        try:
            raw = decoder.decompress(body, 520)
        except zlib.error as error:
            raise ValueError("Invalid payload") from error
        if not decoder.eof or decoder.unused_data or len(raw) > 519:
            raise ValueError("Invalid payload length")
        result = _transform(kind, mode, raw, True)
    if len(result) != length:
        raise ValueError("Decoded length")
    return result


def _fixtures(kind):
    rng = Random(2100 + kind)
    noise = rng.randbytes(512)
    if kind == 1:
        return dict(curve=b"".join(((3*i*i+7*i+37) % 65536).to_bytes(2, "little") for i in range(256)),
                    ramp=bytes(range(256))*2, shuffled=bytes(rng.sample(list(range(256))*2, 512)), noise=noise)
    if kind == 3:
        base = rng.randbytes(32)
        return dict(columns=bytes((x+row) % 256 for row in range(16) for x in base),
                    rows=bytes((rng_i+x) % 256 for rng_i in rng.randbytes(16) for x in range(32)),
                    flat=bytes(512), noise=noise)
    if kind == 4:
        first = rng.randbytes(256)
        moved = bytearray(_shift(first, 9))
        moved[7] ^= 11
        return dict(shift=first+_shift(first, 7), static=first*2, edited=first+moved, noise=noise)
    first = rng.randbytes(64)
    shifted = b"".join(_shift(first, 7*i) for i in range(8))
    edited = bytearray(shifted)
    for i in (77, 136, 289, 510):
        edited[i] ^= 5
    return dict(shift=shifted, aligned=first*8, edited=bytes(edited), noise=noise)


def _recover(symbols):
    result = bytearray()
    for i in range(0, 32, 4):
        group = symbols[i:i+4]
        if group.count(None) > 1:
            return None
        if None in group:
            value = 0
            for x in group:
                if x is not None:
                    value ^= x
            group[group.index(None)] = value
        result.extend(group[:3])
    return bytes(result)


def _bursts(mode):
    source = bytes(range(24))
    cells = []
    for i in range(0, len(source), 3):
        a, b, c = source[i:i+3]
        cells.extend([a,b,c,a^b^c])
    order = sorted(range(32), key=lambda i: i % 4) if mode else list(range(32))
    by_length = {}
    checks = True
    for length in range(1, 11):
        failures = 0
        for start in range(33-length):
            missing = order[start:start+length]
            received = cells.copy()
            for index in missing:
                received[index] = None
            restored = _recover(received)
            # A separate rank test. Each group can lose at most one symbol.
            possible = len({index//4 for index in missing}) == length
            checks &= restored == (source if possible else None)
            failures += restored is None
        by_length[str(length)] = failures
    return dict(source=source.hex(), output=_recover(cells).hex(), checks=checks,
                Bs=32, unrecovered=sum(by_length.values()), details=dict(failed=by_length, trials=275, coded_bytes=32))


def _replicas(mode):
    source = Random(2120).randbytes(128)
    prior = bytes(1) + source[:-1]
    delta = bytes((x-y) % 256 for x,y in zip(source, prior))
    xor = bytes(x^y for x,y in zip(source, prior))
    frames = [_frame(20, method, 128, xor if method else delta) for method in (0, mode)]
    faults = ("copy0", "copy1", "delta", "xor", "reader")

    def recover(lost):
        if "reader" in lost:
            return None
        for i, frame in enumerate(frames):
            if "copy"+str(i) in lost:
                continue
            method, size, values = _read(frame, 20)
            if ("xor" if method else "delta") in lost:
                continue
            data = bytearray([0])
            for x in values:
                data.append(x^data[-1] if method else (x+data[-1]) % 256)
            if len(data)-1 != size:
                raise ValueError("Bad replica size")
            return bytes(data[1:])

    checks = recover(()) == source
    failed = []
    for count in (1, 2):
        for lost in combinations(faults, count):
            answer = recover(lost)
            paths = [{"reader", "copy0", "delta"}, {"reader", "copy1", "xor" if mode else "delta"}]
            available = any(path.isdisjoint(lost) for path in paths)
            checks &= answer == (source if available else None)
            if answer is None:
                failed.append(list(lost))
    return dict(source=source.hex(), output=recover(()).hex(), checks=checks,
                Bs=sum(map(len, frames)), unrecovered=len(failed), details=dict(failed=failed, trials=15, coded_bytes=sum(map(len, frames))))


def evaluate(topic, arm):
    if topic not in TOPICS or arm not in ("A","B"):
        raise ValueError("Unknown media comparison")
    mode = int(arm == "B")
    if topic == "URO-13":
        return _bursts(mode)
    if topic == "URO-20":
        return _replicas(mode)
    kind = int(topic[4:])
    fixtures = _fixtures(kind)
    packets = {k: _encode(kind, mode, x) for k,x in fixtures.items()}
    decoded = {k: _decode(kind, p) for k,p in packets.items()}
    return dict(source={k:x.hex() for k,x in fixtures.items()}, output={k:x.hex() for k,x in decoded.items()},
                checks=decoded == fixtures, Bs=sum(map(len, packets.values())),
                details=dict(bytes={k:len(p) for k,p in packets.items()},
                             raw=[k for k,p in packets.items() if p[1] == 2]))
