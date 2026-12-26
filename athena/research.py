"""A bounded grammar of executable hypotheses. A proposal never contains code."""
from hashlib import sha256
import json
from pathlib import Path

from . import science as s, mechanism


def dump(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value):
    return sha256(dump(value).encode()).hexdigest()


def engine():
    return digest([Path(p).read_text(encoding="utf8") for p in (s.__file__, mechanism.__file__, __file__)])


def sweep(n, step):
    if not (2 <= n <= 64 and 0 <= step <= 127):
        raise ValueError("outside approved extension")
    return s.COUNT + (n - 2)*128 + step


def dimensions(case):
    if type(case) is not int or not 0 <= case < s.COUNT + 63*128:
        raise ValueError("unknown investigation")
    if case < s.COUNT:
        return s.GRID[case]
    row, step = divmod(case - s.COUNT, 128)
    return row + 2, step


def weight(case):
    """Reserve more capacity when the decoder must check many large tiles."""
    n, _ = dimensions(case)
    cells = n*n*(2 if case < s.COUNT else 1 + min(n*n, 64))
    return 1 if cells <= 4096 else 2 if cells <= 32768 else 4


def protocol(lab, case):
    if lab.startswith("INV-"):
        return mechanism.protocol(case)
    n, step = dimensions(case)
    if case < s.COUNT:
        return (f"Prediction saves bytes on both {n} × {n} tiles at step {step}.",
                "Falsify on any tie or expansion versus the complete raw frame. Require exact decoding.")
    return (f"At {n} × {n}, step {step}, flipping a longer suffix never reduces encoded size.",
            f"Flip bit 7 in the last k target bytes for k = 0…{min(64, n*n)}. "
            "One adjacent fall in complete frame bytes falsifies monotonicity.")


def investigate(lab, case):
    if lab.startswith("INV-"):
        return mechanism.run(lab, case)
    n, step = dimensions(case)
    if case < s.COUNT:
        return s.run(lab, case)
    rows = [s.probe(lab, n, step, k) for k in range(min(64, n*n)+1)]
    sizes = [r["bytes"] for r in rows]
    drops = [i for i in range(1, len(rows)) if sizes[i] < sizes[i-1]]
    k = drops[0] if drops else sizes.index(max(sizes))
    finding = (f"First drop at {k-1} → {k} edits, {sizes[k-1]} → {sizes[k]} B."
               if drops else "No adjacent decrease in this range.")
    # A counterexample motivates reduction. Otherwise stress a wider tile.
    direction = -1 if drops else 1
    candidates = [(n+direction, step), (n, step+direction), (n-direction, step),
                  (n, step-direction), (n, step ^ 64)]
    recipient = s.LABS[(s.LABS.index(lab)+1) % len(s.LABS)]
    return {
        "lab": lab, "case": case,
        "question": "Can more altered samples make a predicted tile smaller?",
        "finding": f"Synthetic {n} × {n}, step {step}. {finding} "
                   f"All {len(rows)} suffix lengths round-tripped.",
        "outcome": "Negative" if drops else "Positive",
        "measurements": rows, "decreases": drops,
        "input_sha256": digest([r["input_sha256"] for r in rows]),
        "cases": [{"label": f"{i} edits · step {step}", "before": f"{r['raw']} B raw",
                   "after": f"{r['bytes']} B predicted",
                   "interpretation": f"Change from the unaltered predictor frame: {sizes[i]-sizes[0]:+d} B."}
                  for i, r in enumerate(rows) if i in {0, 1, k-1, k, len(rows)-1}],
        "why": "The number of changed samples does not set a strip’s cost. Its largest "
               "coded difference does. Adjacent edits can change both a sample and its predictor.",
        "boundary": "A negative result falsifies monotonicity. A positive one covers only "
                    "these contiguous suffixes and this synthetic generator. No general compression claim.",
        "maths": s.METHODS[lab] + f" Flip high bits of the final 0 to {len(rows)-1} target "
                 "bytes. Compare consecutive packet lengths, including literals, four-row strip "
                 "widths, packed signed residuals with padding, two header bytes and CRC32.",
        "recipient": recipient,
        "transfer": f"{recipient} · Check the same suffixes under a different prediction rule.",
        "next": [sweep(w, d) for w, d in candidates if 2 <= w <= 64 and 0 <= d <= 127],
    }


def verify(lab, case, result):
    if case < s.COUNT:
        s.verify(lab, case, result)
    elif digest(investigate(lab, case)) != digest(result):
        raise ValueError("suffix replay differs")
    lab = lab.removeprefix("INV-")
    for r in result["measurements"]:
        n, widths = r["width"], r["bits_per_strip"]
        literal = n*n if lab == "LAB-003" else n
        columns = n if lab == "LAB-003" else n-1
        packed = sum((min(4, n-4*i)*columns*w+7)//8 for i, w in enumerate(widths))
        if (len(widths) != (n+3)//4 or r["bytes"] != 6 + literal + len(widths) + packed
                or r["raw"] != 6 + n*n*(2 if lab == "LAB-003" else 1)):
            raise ValueError("packet cost mismatch")


def followups(r):
    """Yield alternative moves in priority order. The ledger eliminates repeats."""
    lab, case = r["lab"], r["case"]
    n, step = dimensions(case)
    if case < s.COUNT:
        yield lab, sweep(n, step), 3, f"{r['outcome']} single-edit trial. Test longer suffixes."
        for candidate in r["next"]:
            yield lab, candidate, 2, f"{r['outcome']} against raw. Probe a neighbouring cost boundary."
    else:
        why = ("Recheck row alignment" if lab.startswith("INV-") else "Shrink the counterexample" if r["decreases"] else "Stress the surviving hypothesis")
        for candidate in r["next"]:
            yield lab, candidate, 4 if r["decreases"] else 1, why + " by changing one factor."
    if lab.startswith("INV-"):
        return
    yield r["recipient"], case, 2, f"Transfer test from {lab}. Check whether {r['outcome'].lower()} recurs."
