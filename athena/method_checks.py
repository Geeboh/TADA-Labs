"""Independent decoder, admission screen and transfer experiments for new methods."""
from hashlib import sha256
from operator import add, sub
from random import Random
import zlib

from . import synthesis
from .research import digest
from .science import LABS

# Frozen wire order for this synthetic experiment only. All tokens cost one byte.
TOKENS = ("L", "U", "D", "add", "sub", "avg", "min", "max")
OPS = {"add": add, "sub": sub, "avg": lambda x, y: (x + y) // 2, "min": min, "max": max}
CONTROLS = ([], ["L"], ["U"])


def _reference(tokens):
    """Read a tree backwards and compose functions, independent of the search VM."""
    remaining = list(tokens)

    def read():
        if not remaining:
            raise ValueError("missing operand")
        name = remaining.pop()
        if name in TOKENS[:3]:
            index = TOKENS.index(name)
            return lambda context: context[index]
        right, left = read(), read()
        return lambda context: OPS[name](left(context), right(context)) % 256

    prediction = read()
    if remaining:
        raise ValueError("extra operand")
    return prediction


def _unpack(frame):
    """Recover the original from the frame alone, including the method description."""
    body = frame[:-4]
    if len(body) < 4 or zlib.crc32(body) != int.from_bytes(frame[-4:], "big"):
        raise ValueError("invalid frame checksum")
    mode, width, height = body[:3]
    if not width or not height or mode > 3:
        raise ValueError("invalid frame header")
    offset = 3
    if mode == 3:
        count = body[3]
        offset = 4 + count
        if not 1 <= count <= 23 or offset >= len(body) or any(i >= len(TOKENS) for i in body[4:offset]):
            raise ValueError("invalid predictor")
        tokens = [TOKENS[i] for i in body[4:offset]]
    else:
        tokens = CONTROLS[mode]
    inflater = zlib.decompressobj()
    try:
        values = inflater.decompress(body[offset:], width * height + 1)
    except zlib.error as exc:
        raise ValueError("invalid payload") from exc
    if len(values) != width * height or not inflater.eof or inflater.unused_data:
        raise ValueError("invalid payload extent")
    if not mode:
        return values
    predict = _reference(tokens)
    out = bytearray()
    for i, residual in enumerate(values):
        left = out[-1] if i % width else 0
        above = out[i - width] if i >= width else 0
        diagonal = out[i - width - 1] if i >= width and i % width else 0
        out.append((residual + predict((left, above, diagonal))) % 256)
    return bytes(out)


def _packet(mode, program, data, width):
    body = bytes((mode, width, len(data) // width))
    if mode == 3:
        body += bytes([len(program)] + [TOKENS.index(t) for t in program])
    if mode:
        residual = synthesis.encode(program, data, width)
        if synthesis.decode(program, residual, width) != data:
            raise ValueError("method round trip failed")
    else:
        residual = data
    body += zlib.compress(residual, level=6)
    packet = body + zlib.crc32(body).to_bytes(4, "big")
    if _unpack(packet) != data:
        raise ValueError("independent reconstruction failed")
    return packet


def _measure(program, label, width, data):
    frames = [_packet(i, p, data, width) for i, p in enumerate((*CONTROLS, program))]
    raw, left, up, size = map(len, frames)
    return dict(label=label, width=width, height=len(data) // width, bytes=size,
                raw=raw, left=left, up=up, input_sha256=sha256(data).hexdigest(),
                packet_sha256=sha256(frames[-1]).hexdigest())


def _identity(rows):
    return digest([r["input_sha256"] for r in rows])


def _validate(program, generation):
    synthesis.validate(program)
    if type(generation) is not int or generation < 1:
        raise ValueError("invalid generation")


def qualify(program, generation):
    """Admission is a development decision. Never use recipient scores in this gate."""
    _validate(program, generation)
    for width, data in ((1, b"\xff"), (1, b"\x00\xff\x80"), (16, bytes(range(256)))):
        _packet(3, program, data, width)
    # Disjoint from the training blocks. Every candidate in a wave sees the same cases.
    rng = Random(f"admission/{generation}")
    origins = rng.randbytes(23)
    slopes = rng.randbytes(29)
    rows = [
        _measure(program, "shifted rows", 23, bytes(
            (origins[y] + x * 7) % 256 for y in range(23) for x in range(23))),
        _measure(program, "column trends", 29, bytes(
            (slopes[x] + y * (1 + x % 3)) % 256 for y in range(19) for x in range(29))),
    ]
    wins = sum(r["bytes"] < r["raw"] for r in rows)
    return dict(passed=bool(wins), reason=f"Smaller than identity zlib on {wins}/2 validation frames.",
                measurements=rows, input_sha256=_identity(rows), zlib=zlib.ZLIB_RUNTIME_VERSION)


def cost(program, raw, width):
    """Price a complete frame, including its rule, after independent reconstruction."""
    synthesis.validate(program)
    if (type(width) is not int or not 1 <= width <= 255 or type(raw) is not bytes
            or not 1 <= len(raw) <= 255 * width or len(raw) % width):
        raise ValueError("invalid experiment dimensions")
    return len(_packet(3, program, raw, width))


def fixtures(lab, number, generation):
    if (lab not in LABS or type(number) is not int or number < 0
            or type(generation) is not int or generation < 1):
        raise ValueError("invalid recipient trial")
    rng = Random(f"transfer/{lab}/{generation}/{number}")
    width = 31
    phase, step = rng.randrange(256), rng.randrange(1, 8)
    if lab == "LAB-001":
        title = "Byte height field"
        data = bytes((phase + abs(3*x - 2*y) + y * step + x*y // 17) % 256
                     for y in range(27) for x in range(width))
    elif lab == "FRA-01":
        title = "Modular byte sequence"
        data = bytes((phase + i * step + i // (7 + step)) % 256 for i in range(width * 25))
    else:
        title = "Interleaved band rows"
        data = bytes((phase + x * y + band * (step + x // 8)) % 256
                     for y in range(16) for band in range(2) for x in range(width))
    noisy = bytearray(data)
    for i in rng.sample(range(len(data)), len(data) // 8):
        noisy[i] ^= rng.randrange(1, 256)
    return [(title, data, width), ("One in eight bytes disturbed", bytes(noisy), width)]


def investigate(lab, number, program, generation):
    _validate(program, generation)
    rows = [_measure(program, label, width, data) for label, data, width in fixtures(lab, number, generation)]
    wins = sum(r["bytes"] < r["raw"] for r in rows)
    recipient = LABS[(LABS.index(lab) + 1) % len(LABS)]
    return dict(
        lab=lab, case=number, generation=generation, program=list(program),
        question="Does a newly synthesised predictor beat identity zlib before and after noise?",
        outcome=("Negative", "Mixed", "Positive")[wins], measurements=rows,
        input_sha256=_identity(rows), zlib=zlib.ZLIB_RUNTIME_VERSION,
        finding=f"Generation {generation} · {' '.join(program)} saved bytes on {wins}/2 synthetic "
                f"frames. Both decoded exactly with two implementations.",
        cases=[dict(label=r["label"], before=f"{r['raw']} B identity", after=f"{r['bytes']} B predicted",
                    interpretation=f"{r['width']} × {r['height']} bytes. Change of {r['bytes']-r['raw']:+d} B. "
                                   f"Left alone used {r['left']} B and above alone used {r['up']} B.")
               for r in rows],
        why="Prediction changes the sequences available to zlib. Any saving must also cover "
            f"the {len(program)+1} B method description in each frame.",
        boundary="Synthetic bytes only. A saving against identity may still lose to a single neighbour. "
                 "No claim about real data, speed, archive compatibility or general novelty.",
        maths=f"Postfix rule {' '.join(program)}. L, U and D read left, above and upper left, "
              "using zero at missing edges. Average rounds down. Reduce each operation and "
              "sample minus prediction modulo 256. Use zlib level 6, a three-byte mode and "
              "dimensions header, a four-byte CRC and, for the generated rule, one length byte "
              "plus one byte per token.",
        recipient=recipient, transfer=f"{recipient} · Compare the rule on a distinct synthetic source.",
        next=[])


def verify(lab, number, program, generation, result):
    if digest(investigate(lab, number, program, generation)) != digest(result):
        raise ValueError("method evidence differs from replay")
