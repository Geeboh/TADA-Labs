"""Derived investigations into the effect of row alignment on predictor cost."""
from . import research
from . import science


EXPLANATION = {
    "LAB-001": "Flipping bit 7 adds 128 modulo 256. On a complete row, both neighbours "
               "shift equally. Every horizontal difference survives, and the first "
               "height still occupies one byte. A partial row leaves a changed difference.",
    "FRA-01": "Rotating a byte left turns a flipped high bit into a flipped low bit. "
              "The previous byte and the predicted sample therefore shift by different "
              "amounts. Completing a row need not restore the differences.",
    "LAB-003": "The first band stays unchanged. Flipping high bits only in the second "
               "band changes the differences, even across a whole row.",
}


def protocol(case):
    n, step = research.dimensions(case)
    if case < science.COUNT:
        raise ValueError("row alignment requires a suffix sweep")
    return (
        f"At {n} × {n}, step {step}, completing each edited row reduces the packet "
        "to its original byte count.",
        f"For each positive multiple k of {n} through {min(n*n, 64)}, flip bit 7 in the last "
        "k target bytes. Require size(k−1) > size(k) = size(0) at every boundary. "
        "Check the following edit where available and decode every frame exactly.",
    )


def run(lab, case):
    source = lab.removeprefix("INV-")
    if source not in science.LABS or lab == source:
        raise ValueError("unknown derived laboratory")
    _, test = protocol(case)
    n, step = research.dimensions(case)
    limit = min(64, n*n)
    boundaries = list(range(n, limit+1, n))
    edits = {0} | {k+j for k in boundaries for j in (-1, 0, 1) if k+j <= limit}
    rows = [science.probe(source, n, step, k) for k in sorted(edits)]
    sizes = {r["outliers"]: r["bytes"] for r in rows}
    decreases = [k for k in boundaries if sizes[k-1] > sizes[k]]
    misses = [k for k in boundaries if k not in decreases or sizes[k] != sizes[0]]
    example = misses[0] if misses else boundaries[0]
    recipient = "INV-" + science.LABS[(science.LABS.index(source)+1) % len(science.LABS)]
    # Change one factor at a time. Test both sides of 8-bit saturation.
    direction = -1 if misses else 1
    candidates = [(n+direction, step), (n, 63), (n, 64), (n-direction, step)]
    return {
        "lab": lab, "case": case,
        "question": "Does completing an edited row restore the original packet size?",
        "finding": f"Synthetic {n} × {n}, step {step}. {len(boundaries)-len(misses)} of "
                   f"{len(boundaries)} row endings fell back to the original {sizes[0]} B. "
                   f"At {example-1} → {example} edits, the packet went from {sizes[example-1]} "
                   f"to {sizes[example]} B. All {len(rows)} trials decoded exactly.",
        "outcome": "Negative" if misses else "Positive",
        "measurements": rows, "decreases": decreases, "misses": misses,
        "input_sha256": research.digest([r["input_sha256"] for r in rows]),
        "cases": [
            {"label": f"{k} edits · step {step}", "before": f"{sizes[0]} B unedited",
             "after": f"{sizes[k]} B predicted",
             "interpretation": f"{k//n} full rows and {k%n} extra samples. "
                               f"Packet size change {sizes[k]-sizes[0]:+d} B."}
            for k in sorted(edits)
        ],
        "why": EXPLANATION[source],
        "boundary": "One tie or failure to restore the original size refutes the rule. "
                    "At eight bits per residual even a changed difference can cost the "
                    "same. Equal lengths alone cannot establish identical differences.",
        "maths": science.METHODS[source] + " " + test + " Both sizes count literal bytes, "
                 "four-row strip widths, packed residuals, byte padding, header and CRC32.",
        "recipient": recipient,
        "transfer": f"{recipient} · Repeat the row boundary test under the next predictor.",
        "next": [research.sweep(w, d) for w, d in candidates if 2 <= w <= 64 and (w, d) != (n, step)],
    }
