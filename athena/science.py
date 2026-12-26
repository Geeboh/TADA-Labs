"""Offline development fixtures. No FRA1 packet, terrain file or holdout is read."""
from hashlib import sha256
import json
from zlib import crc32

LABS = ("LAB-001", "FRA-01", "LAB-003")
WIDTHS = (4, 8, 16, 32)
STEPS = (1, 4, 8, 16, 32, 64)
GRID = tuple((n, step) for step in STEPS for n in WIDTHS)
COUNT = len(GRID)

# Each contract defines a different generator and reversible transform.
QUESTIONS = {
    "LAB-001": "Can one height change wipe out a terrain predictor’s savings?",
    "FRA-01": "Does a rotating byte predictor still save space after one high bit flips?",
    "LAB-003": "Can one pixel cancel the savings from cross-band prediction?",
}
METHODS = {
    "LAB-001": "Synthetic byte heights alternate between row number and row number plus step. "
               "Keep each row’s first height and predict the rest from the left.",
    "FRA-01": "Each synthetic row starts at its row number. Rotate the previous byte left "
              "by one bit and add the step modulo 256. Keep the first byte and predict "
              "the rest with the rotation alone. This probe uses its own format, separate from FRA1.",
    "LAB-003": "Two synthetic byte bands share a ramp (row + column). The second adds the step. "
               "Keep the first band and subtract it from the second. Add it back for exact recovery.",
}


def _rotate(x):
    return ((x << 1) | (x >> 7)) & 255


def _fixture(lab, n, step, outliers):
    base = b""
    if lab == "LAB-003":
        base = bytes(i + j for i in range(n) for j in range(n))
        target = bytearray(x + step for x in base)
    elif lab == "LAB-001":
        target = bytearray(i + (j % 2) * step for i in range(n) for j in range(n))
    else:
        target = bytearray()
        for i in range(n):
            target.append(i)
            for _ in range(n - 1):
                target.append((_rotate(target[-1]) + step) % 256)
    for i in range(outliers):
        target[-1-i] ^= 128
    prefix = base or bytes(target[::n])
    return base + target, prefix, target


def _encode(mode, n, prefix, target):
    body = bytearray(prefix)
    widths = []
    for start in range(0, len(target), 4*n):
        codes = []
        for i in range(start, min(len(target), start + 4*n)):
            if mode == 3:
                prediction = prefix[i]
            elif i % n:
                prediction = target[i-1] if mode == 1 else _rotate(target[i-1])
            else:
                continue
            diff = (target[i] - prediction + 128) % 256 - 128
            codes.append(2*diff if diff >= 0 else -2*diff-1)
        width = max(codes).bit_length()
        widths.append(width)
        body.append(width)
        packed = sum(value << (j * width) for j, value in enumerate(codes))
        body.extend(packed.to_bytes((len(codes)*width + 7)//8, "little"))
    return bytes(body), widths


def _frame(mode, n, body):
    block = bytes((mode, n)) + body
    return block + crc32(block).to_bytes(4, "little")


def _decode(packet):
    """Separate reader using only the frame, including a bit-at-a-time unpacker."""
    block = packet[:-4]
    if len(block) < 2 or crc32(block) != int.from_bytes(packet[-4:], "little"):
        raise ValueError("bad checksum")
    mode, n = block[:2]
    if mode > 4 or not 2 <= n <= 64:
        raise ValueError("bad header")
    if mode in (0, 4):
        if len(block) != 2 + (2 if mode else 1)*n*n:
            raise ValueError("bad raw frame")
        return block[2:]
    pos = 2 + (n*n if mode == 3 else n)
    literals = block[2:pos]
    out = bytearray()
    for i in range(n*n):
        if i % (4*n) == 0:
            if pos >= len(block) or block[pos] > 8:
                raise ValueError("bad strip width")
            width = block[pos]
            bit = (pos + 1)*8
        if mode != 3 and i % n == 0:
            out.append(literals[i//n])
            continue
        if mode == 3:
            guess = literals[i]
        elif mode == 2:
            guess = out[-1]*2 % 256 + out[-1]//128
        else:
            guess = out[-1]
        if bit + width > len(block)*8:
            raise ValueError("short strip")
        code = 0
        for j in range(width):
            code |= ((block[bit//8] >> (bit % 8)) & 1) << j
            bit += 1
        pos = (bit + 7)//8
        if (i+1) % (4*n) == 0 or i == n*n-1:
            if bit % 8 and block[pos-1] >> (bit % 8):
                raise ValueError("nonzero padding")
        out.append((guess + ((code >> 1) ^ -(code & 1))) % 256)
    if pos != len(block):
        raise ValueError("trailing bytes")
    return (literals if mode == 3 else b"") + out


def probe(lab, width, step, outliers):
    """Test one synthetic square tile with a controlled high-bit perturbation."""
    if (lab not in LABS or any(type(x) is not int for x in (width, step, outliers))
            or not 2 <= width <= 64 or not 0 <= step <= 127
            or not 0 <= outliers <= min(64, width*width)):
        raise ValueError("outside probe domain")
    data, prefix, target = _fixture(lab, width, step, outliers)
    mode = LABS.index(lab) + 1
    body, bits = _encode(mode, width, prefix, target)
    packet = _frame(mode, width, body)
    raw = _frame(4 if mode == 3 else 0, width, data)
    if _decode(packet) != data or _decode(raw) != data:
        raise ValueError("exact reconstruction failed")
    return {"width": width, "step": step, "outliers": outliers,
            "raw": len(raw), "bytes": len(packet), "bits_per_strip": bits,
            "input_sha256": sha256(data).hexdigest(), "packet_sha256": sha256(packet).hexdigest()}


def _priority(case, savings):
    # Push profitable trials towards larger residuals. When the impulse causes
    # a loss, test a larger tile to dilute the cost of the affected strip.
    row, col = divmod(case, len(WIDTHS))
    if savings[1] > 0:
        row = min(row + 1, len(STEPS) - 1)
    elif savings[0] > 0:
        col = min(col + 1, len(WIDTHS) - 1)
    else:
        row = max(row - 1, 0)

    def distance(index):
        y, x = divmod(index, len(WIDTHS))
        return abs(y - row) + abs(x - col)

    return sorted((i for i in range(COUNT) if i != case), key=distance)


def run(lab, case):
    if lab not in LABS or type(case) is not int or not 0 <= case < COUNT:
        raise ValueError("unknown lab or case")
    n, step = GRID[case]
    rows = [probe(lab, n, step, k) for k in (0, 1)]
    savings = [r["raw"] - r["bytes"] for r in rows]
    changes = [f"{s} B saved" if s > 0 else f"{-s} B extra" if s < 0 else "Tie (0 B)" for s in savings]
    outcome = ("Positive" if min(savings) > 0 else "Mixed" if max(savings) > 0
               else "Negative" if min(savings) < 0 else "Inconclusive")
    recipient = LABS[(LABS.index(lab)+1) % len(LABS)]
    return {
        "lab": lab, "case": case, "question": QUESTIONS[lab],
        "finding": f"Synthetic {n} × {n}, step {step}. Unchanged input — {changes[0]}. "
                   f"Flip the final high bit — {changes[1]}. Both restored exactly.",
        "outcome": outcome, "measurements": rows,
        "input_sha256": sha256(b"".join(bytes.fromhex(r["input_sha256"]) for r in rows)).hexdigest(),
        "cases": [
            {"label": f"{n} × {n} · step {step} · {label}",
             "before": f"{r['raw']} B raw", "after": f"{r['bytes']} B predicted",
             "interpretation": f"{change}. Final strip uses {r['bits_per_strip'][-1]} bits per residual."}
            for label, r, change in zip(("unchanged", "last high bit flipped"), rows, changes)
        ],
        "why": "Each strip pays for its largest coded difference. A single edit can widen "
               "the entire strip while the other strips keep their original widths.",
        "boundary": "Flip bit 7 of the last target byte. At eight bits per residual the "
                    "width byte is pure overhead for that strip. Synthetic exact byte tests "
                    "leave real data, masks, speed, energy and archive costs unmeasured.",
        "maths": METHODS[lab] + " Interpret differences modulo 256 as signed bytes. Map "
                 "nonnegative d to 2d and negative d to −2d−1. Pack each four-row strip "
                 "at its maximum code’s bit length, with one width byte and zero padding "
                 "to whole bytes. Both frames include mode, side length and CRC32 (6 B).",
        "recipient": recipient,
        "transfer": f"{recipient} · Repeat the size and step under your predictor. "
                    "Check exact recovery and count all bytes before transferring the result.",
        "next": _priority(case, savings),
    }


def verify(lab, case, result):
    """Replay the full record, then check grid costs from a closed-form oracle."""
    expected = run(lab, case)
    if json.dumps(result, sort_keys=True, allow_nan=False) != json.dumps(expected, sort_keys=True):
        raise ValueError("evidence differs from replay")
    n, step = GRID[case]
    # All unedited differences are +step or ±step. The edited final positive
    # step becomes step−128. No other residual can depend on the final sample.
    literal = n*n if lab == "LAB-003" else n
    count = 4*(n if lab == "LAB-003" else n-1)
    normal = step.bit_length()+1
    changed = max(normal, (127-step).bit_length()+1)
    for k, row in enumerate(result["measurements"]):
        widths = [normal] * (n//4)
        if k:
            widths[-1] = changed
        size = 6 + literal + sum(1 + (count*w + 7)//8 for w in widths)
        if (row["bits_per_strip"] != widths or row["bytes"] != size
                or row["raw"] != 6 + n*n * (2 if lab == "LAB-003" else 1)):
            raise ValueError("independent size calculation failed")
