"""Compose new layout questions from pairs of byte costs on offline synthetic tiles."""
from hashlib import sha256
from itertools import combinations
from pathlib import Path

from . import method_checks, methods, research, science

# Each added objective can interact with every other objective. Tile dimensions,
# input families and observed outcomes are test cases, never new lab identities.
OBJECTIVES = {
    "ACCESS": "cold row reads",
    "DELIVERY": "delivery with one retry",
    "REWRITE": "single-byte updates",
    "STORAGE": "storage footprint",
}
PAIRS = {f"FIELD-{a}-{b}": (a, b) for a, b in combinations(sorted(OBJECTIVES), 2)}


def engine():
    # Includes the synthetic generators, frame reader, writer and runtime zlib.
    return research.digest([methods.engine(), Path(__file__).read_text(encoding="utf8")])


def valid(lab):
    return isinstance(lab, str) and lab in PAIRS


def _axes(lab):
    if not valid(lab):
        raise ValueError("unknown field")
    return PAIRS[lab]


def spec(lab):
    a, b = _axes(lab)
    name = f"{OBJECTIVES[a].capitalize()} and {OBJECTIVES[b]}"
    return dict(name=name, programme="Independent frame layouts · " + name,
                branch="field/" + lab[6:].lower(), mode="active")


def _directions(rows, a, b):
    """Compare layouts within the same fixture. A strict reversal is a witness."""
    for left, right in combinations(rows, 2):
        if left["fixture"] == right["fixture"]:
            yield (left[a] - right[a]) * (left[b] - right[b])


def candidates(result):
    """Nominate questions from observed costs only, without running a trial."""
    rows = result.get("measurements")
    if not isinstance(rows, list) or not rows:
        return ()
    if valid(result.get("lab")):
        # A field can disclose a different disagreement in its own cost table.
        if not all(isinstance(r, dict) and "fixture" in r and
                   all(type(r.get(k)) is int for k in OBJECTIVES) for r in rows):
            return ()
        return tuple(lab for lab, pair in PAIRS.items() if lab != result["lab"]
                     and any(d < 0 for d in _directions(rows, *pair)))
    usable = [r for r in rows if isinstance(r, dict) and type(r.get("width")) is int
              and type(r.get("bytes")) is int and r["bytes"] > 0]
    if not usable:
        return ()
    axes = set()
    sizes = {r["bytes"] for r in usable}
    if any(r["bytes"] > r["width"] > 1 for r in usable):
        axes.add("ACCESS")
    if any(type(r.get("raw")) is int and r["bytes"] != r["raw"] for r in usable):
        axes.add("STORAGE")
    if len(sizes) > 1 and len({r.get("outliers") for r in usable
                               if type(r.get("outliers")) is int}) > 1:
        axes.add("REWRITE")
    if max(sizes) > 64:
        axes.add("DELIVERY")
    return tuple(lab for lab, pair in PAIRS.items() if axes.issuperset(pair))


def protocol(lab, case):
    a, b = _axes(lab)
    n, step = research.dimensions(case)
    if case < science.COUNT:
        raise ValueError("a field requires a sweep case")
    return (f"At {n} × {n}, step {step}, {OBJECTIVES[a]} and {OBJECTIVES[b]} "
            "never prefer opposite frame layouts.",
            "Price one row, four rows and the whole input per independent frame. "
            "Verify exact decoding before and after an edit. One strict reversal "
            "within a fixture refutes the hypothesis. Ties give no directional evidence.")


def _frames(data, n, group):
    size = n * group
    frames = [method_checks._packet(0, [], data[i:i+size], n) for i in range(0, len(data), size)]
    # Three one-byte dimensions and one two-byte frame length per group.
    index = bytes((n, len(data)//n, group)) + b"".join(len(f).to_bytes(2, "big") for f in frames)
    return index, frames


def _decode(index, frames, row=None):
    if len(index) < 3 or min(index[:3]) == 0:
        raise ValueError("invalid layout header")
    width, height, group = index[:3]
    if group > height or (row is not None and not 0 <= row < height):
        raise ValueError("invalid layout extent")
    count = (height + group - 1) // group
    if len(index) != 3 + 2*count or len(frames) != count:
        raise ValueError("invalid layout directory")
    decoded = bytearray()
    for i in range(count) if row is None else (row // group,):
        packet = frames[i]
        size = int.from_bytes(index[3+2*i:5+2*i], "big")
        expected = min(group, height - i*group)
        if len(packet) != size or packet[:3] != bytes((0, width, expected)):
            raise ValueError("invalid layout frame")
        decoded.extend(method_checks._unpack(packet))
    if row is None:
        return bytes(decoded)
    start = row % group * width
    return bytes(decoded[start:start+width])


def _measure(fixture, data, edited, n, step, group):
    index, frames = _frames(data, n, group)
    updated, replacement = _frames(edited, n, group)
    row = step % (len(data)//n)
    if (_decode(index, frames) != data or _decode(updated, replacement) != edited
            or _decode(index, frames, row) != data[row*n:(row+1)*n]
            or frames[:-1] != replacement[:-1]):
        raise ValueError("layout reconstruction failed")
    lengths = [len(frame) for frame in frames]
    # Each directory or frame occupies independent 64-byte payload packets.
    # Lose the largest data frame once and resend it in full.
    delivery = sum(70 * ((size + 63)//64) for size in (len(index), *lengths, max(lengths)))
    return dict(fixture=fixture, width=n, step=step, rows=group, lengths=lengths,
                ACCESS=len(index) + lengths[row // group], DELIVERY=delivery,
                REWRITE=len(updated) + len(replacement[-1]), STORAGE=len(index) + sum(lengths))


def run(lab, case):
    _, test = protocol(lab, case)
    a, b = _axes(lab)
    n, step = research.dimensions(case)
    records, cards, inputs = [], [], []
    for fixture in science.LABS:
        data = science._fixture(fixture, n, step, 0)[0]
        edited = science._fixture(fixture, n, step, 1)[0]
        inputs.append(sha256(data + edited).hexdigest())
        height = len(data) // n
        layouts = [_measure(fixture, data, edited, n, step, group)
                   for group in sorted({1, min(4, height), height})]
        records.extend(layouts)
        for left, right in combinations(layouts, 2):
            distance = (left[a]-right[a]) * (left[b]-right[b])
            verdict = ("Each objective favours a different layout." if distance < 0 else
                       "Both objectives favour the same layout." if distance > 0 else
                       "At least one cost is tied.")
            counts = f"{left['rows']} vs {right['rows']} rows per frame"
            card = dict(label=f"{fixture} · {counts}",
                        before=f"{left[a]} B", after=f"{right[a]} B",
                        interpretation=f"For {OBJECTIVES[a]}, compare the two byte counts above. "
                        f"For {OBJECTIVES[b]}, the same layouts cost {left[b]} B and {right[b]} B. "
                        f"Lower is better. {verdict}")
            cards.append((distance, card))
    cards = [card for _, card in sorted(cards, key=lambda pair: pair[0])]
    comparisons = list(_directions(records, a, b))
    flips = sum(d < 0 for d in comparisons)
    same = sum(d > 0 for d in comparisons)
    ties = len(comparisons) - flips - same
    outcome = "Negative" if flips else "Positive" if same else "Inconclusive"
    followups = [(n-1 if flips else n+1, step), (n, step ^ 1), (n, step ^ 64)]
    return dict(lab=lab, case=case, reversals=flips, agreements=same, ties=ties,
                question=f"Do {OBJECTIVES[a]} and {OBJECTIVES[b]} agree whenever both prefer one layout?",
                finding=f"Synthetic {n} × {n}, step {step}. {flips} reversals, {same} agreements "
                        f"and {ties} ties. All layouts restored both inputs and the selected row exactly.",
                outcome=outcome, measurements=records, cases=cards, input_sha256=research.digest(inputs),
                why="Smaller independent frames bound work on a single row but repeat framing and directory costs.",
                maths=test + " Use synthetic terrain, rotating bytes and two stacked bands. "
                "Each frame has three header bytes, zlib level 6 and CRC32. The directory costs "
                "three bytes plus two per frame. Read the directory and the frame for row step modulo height. "
                "Flip the final high bit and write a new directory and final frame. Send each record in "
                "64-byte payloads padded to 70 bytes including headers, repeating the largest data frame once.",
                boundary="Byte costs for this synthetic protocol only. No physical I/O, latency, real loss rates "
                         "or benefit on other data were measured.",
                recipient="All labs", transfer="Repeat with different dimensions and verify local costs.",
                next=[research.sweep(w, d) for w, d in followups if 2 <= w <= 64])


def verify(lab, case, result):
    if research.digest(run(lab, case)) != research.digest(result):
        raise ValueError("field evidence differs from replay")
