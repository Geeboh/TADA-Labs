"""Deterministic reader-facing explanations of bounded scientific comparisons.

Only measured costs, known synthetic contracts and fixed explanatory prose are used.
No generated scientific claims or review decisions are written to the ledger.
"""
from html import escape

METRICS = {
    "Bs": ("space needed to store the complete data", "stored bytes"),
    "touched": ("data processed to read a few selected values", "bytes read or decoded"),
    "unrecovered": ("data lost when one stored frame is destroyed", "unrecovered bytes"),
}
FAMILIES = {
    "terrain": "artificial terrain-like height values",
    "imagery": "artificial image-like values",
    "multichannel": "artificial data representing several related channels",
    "periodic": "artificial repeating patterns",
    "sparse": "artificial data with many low-information values",
    "noise": "artificial noise-like data",
}
OPS = {
    "xor": ("XOR", "compare each byte with the preceding byte using exclusive OR, exposing which bits change"),
    "planes": ("bit-plane transformation", "group bits of the same significance within each group of eight bytes rather than keeping each byte intact"),
    "delta": ("difference coding", "replace each byte by its difference from the previous byte (with wraparound at 256)"),
    "reverse": ("reversal", "reverse the order of bytes"),
    "nibble": ("half-byte swap", "swap the upper and lower four bits of each byte"),
    "zigzag": ("zigzag mapping", "reorder byte values with a reversible mapping"),
}

def representation(spec):
    size, ops = spec
    return (f"{size:,}-byte blocks: " + (" then ".join(OPS[op][0] for op in ops) if ops else "no transformation"))

def study(finding):
    """Describe the actual winning representative and its trade-offs, not an extrapolated cause."""
    metric = finding["objective"]
    sample = next(s for s in finding["samples"] if s["agrees"])
    a, b = sample["control"], sample["candidate"]
    winner, loser, win, lose = (sample["a"], sample["b"], a, b) if a[metric]<b[metric] else (sample["b"],sample["a"],b,a)
    label, unit = METRICS[metric]
    improvement = 100*(lose[metric]-win[metric])/max(1,lose[metric])
    operations = list(dict.fromkeys(winner[1]+loser[1]))
    what = (f"ATHENA compared two reversible ways of arranging {FAMILIES[sample['family']]}. "
            f"Both restored every original byte in the undamaged test. "
            f"The lower-cost approach used {representation(winner)}; the comparison used {representation(loser)}.")
    does = (f"In one replayed example with {sample['size']:,} input bytes, it reduced {label} "
            f"from {lose[metric]:,} to {win[metric]:,} {unit} ({improvement:.1f}% less). "
            "This percentage compares the two costs in that example, not the average across all conditions.")
    why = ("The representations work by " + "; then, where applicable, ".join(OPS[op][1] for op in operations) + ". "
           if operations else "Both representations keep byte values unchanged. ")
    why += ("Changing the arrangement can change how the compressed data repeats; block size also changes "
            "the directory overhead and how much must be decoded or can be lost at once. "
            "These are plausible explanations, not an isolated proof of which operation caused the difference.")
    tradeoffs = [f"{METRICS[k][1]} rose from {lose[k]:,} to {win[k]:,}" for k in METRICS if k!=metric and win[k]>lose[k]]
    implications = ({"Bs":"If it holds on actual data, it could reduce archive size and transfer volume.",
                     "touched":"If it holds on actual data, it could reduce the work needed for selective reads.",
                     "unrecovered":"Smaller independently decodable frames may limit the damage from a lost frame; they do not recover its contents."}[metric])
    implications += (" In this example, "+ "; ".join(tradeoffs)+ "." if tradeoffs else
                     " No increase in the other two measured structural costs was observed in this example.")
    return (("What is it?",what),("What does it do?",does),("Why might it work?",why),
            ("Why does it matter?",implications),
            ("What should happen next?","Repeat on new synthetic conditions and representative real data; compare complete storage, access, resilience, speed and energy costs. Independent scientific review is still required."))

def trial(record):
    result=record["result"]
    lab=record["lab"]
    if lab=="METHODS":
        what="ATHENA searches for a mathematical rule that predicts a byte from nearby bytes, and a separate rule for choosing challenging edits."
    elif record["case"]>100_000:
        what="This experiment tests a learned rule for predicting data values."
    elif lab.startswith("FIELD-"):
        what="This experiment compares two ways to arrange data in separately readable pieces."
    elif lab in ("LAB-001","FRA-01","LAB-003") or lab.startswith("INV-"):
        what="This experiment tests whether changing a small part of synthetic data affects how much space is needed to store it exactly."
    else:
        what="This is a bounded comparison of two recorded approaches."
    first=result["cases"][0] if result["cases"] else None
    does=(f"For the recorded case “{first['label']}”, the reference was {first['before']} and the comparison was {first['after']}. "
          f"{first['interpretation']} See the other cases below." if first else result["finding"])
    implications=("A successful result under these conditions is a reason to test on new data, not a guarantee of savings. "
                  "A negative or mixed result is also useful: it shows where an approach should not be assumed to work.")
    return (("What is it?",what),("What does it do?",does),("Why does it matter?",implications),
            ("What should happen next?",result["transfer"]))

def sections(items):
    return "".join(f"<h2>{escape(title)}</h2><p>{escape(body)}</p>" for title,body in items)
