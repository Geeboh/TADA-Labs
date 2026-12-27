"""Build or check the portable FRA-01 bounded discovery edition with the standard library."""
import argparse
from collections import Counter
from hashlib import sha256
from html import escape
import json
from pathlib import Path

FOLDER = Path(__file__).resolve().parent / "v1"
STUDIES = "1c7a8d6da3fb11674641438cb1baef6f5d682aa1c9b0c9e3d9cc316556de0a68"
GROUP = {"BIT": "Bit patterns", "RAD": "Radices", "NUM": "Number systems", "CON": "Constants"}
# Question, A, B, bounded answer, mechanism, proposed falsification, challenge case, related question.
NOTES = {
    "BIT-02": (
        "What is one bit of misalignment worth?", "Byte offsets", "Bit offsets",
        "Each shifted block saved 154 bytes. Already aligned copies cost 24 more with bit addresses.",
        "A byte address skips seven of eight possible starting positions. A bit address needs three extra bits per copy. On these two templates the savings change sign when shifted blocks exceed 24/178 of non-noise blocks.",
        "Vary the frequency of slips within a block and compare with a single paid phase per block.",
        "Aligned", "BIT-03"),
    "BIT-03": (
        "When is a wide range cheap?", "Minimum plus offset", "Constant planes",
        "Only two bit positions vary across 3, 7, 131 and 135. Storing those planes saved 94 bytes. A narrow range across 128 reversed the result.",
        "The numbers 124 to 131 fit in three offset bits after subtracting the minimum. But carrying across 127 changes every binary position. Constant planes then need the raw fallback.",
        "Repeat with masked samples and price a per-block selector, including exceptional values.",
        "Carry", "RAD-14"),
    "BIT-04": (
        "Does a shared symmetry buy space?", "Raw pair", "Transform or literal",
        "Only 4,824 of 65,536 pairs admitted a transform. The extra tag on the other pairs outweighed every hit.",
        "After the first byte, a hit uses a flag and five action bits for rotation, reflection and complement. A miss uses a flag and eight literal bits. Each hit saves two bits, each miss costs one. One third must hit to break even before padding.",
        "Measure hit clustering and whether the 2,776 tied hits make action sequences cheaper to describe.",
        "Miss", "CON-02"),
    "BIT-06": (
        "Does a second compression pass help?", "Raw or zlib", "Add alphabet options",
        "The extra options saved 4,984 bytes on shuffled blocks. No block selected zlib after alphabet packing.",
        "Shuffling kept each histogram fixed but broke the periodic order. Direct zlib won on periodic blocks. On shuffled blocks a local alphabet alone beat the same alphabet followed by zlib.",
        "Retain the depth limit and add clustered runs and a context coder at the same framing cost.",
        "Periodic", "RAD-14"),
    "BIT-11": (
        "Can 13 unused codes reveal damage?", "Consecutive holes", "Separated holes",
        "Separating the invalid bytes exposed 104 of 1,944 single flips, up from 60. It caught fewer four-bit changes.",
        "Five ternary digits leave 13 of 256 codes unused. Each invalid byte borders eight one-bit neighbours. Spacing the holes at least four bits apart reaches the 13 × 8 detection ceiling for single flips. A valid code can still carry the wrong value.",
        "Test biased ranks and burst faults against explicit redundancy at the same total cost.",
        "4 flipped bits", "RAD-08"),
    "BIT-13": (
        "Where did the learned predictor help?", "Starter bank", "One learned addition",
        "One synthetic quadratic test block produced the entire saving. The arithmetic, changed-step and repeated-run blocks tied.",
        "The selector chose second differences on training data and retained them on validation data. All four test blocks are now regression fixtures. Constant second differences make quadratic sequences easy to predict.",
        "Compare a fixed second-difference control on a fresh, non-polynomial family. Keep these blocks for regression.",
        "Changed step", "NUM-03"),
    "RAD-01": (
        "Do shorter digit strings take fewer bits?", "Raw bytes", "Fixed digit slots",
        "Of 255 bases, only 2, 4, 16 and 256 tied raw storage. Every other fixed-width packet expanded.",
        "Choose the fewest digits whose base raised to that count covers 256 states. Round each digit up to an integer bit width. Both packets include eight bytes of framing. The per-base calculations below reproduce the recorded size histogram.",
        "Try packing groups of values before rounding to whole bits. Include the grouping and tail costs.",
        "Base 3", "RAD-03"),
    "RAD-02": (
        "Which scale favours signed digits?", "Binary choices", "Balanced or negative base",
        "Changing the radix cut size at 51 of 127 sparse scales, increased it at 65 and tied at 11. The total includes two other controls.",
        "A scale that is a power of three fits a single balanced ternary digit plane. Different scales favour binary planes. Both selectors can store raw data if a candidate expands.",
        "Add negative base three and hold back scales between powers of three.",
        "Scale 5", "RAD-14"),
    "RAD-03": (
        "Can five fields share their spare bits?", "Separate fields", "Mixed ranks",
        "The 630-record schema saved 126 bytes. Fields with binary cardinalities tied, as did one isolated record.",
        "The fields have 3 × 5 × 7 × 3 × 2 possible combinations. Independent slots use 11 bits. A rank uses 10 bits, or 75 bits for eight records together. An incomplete group also pays for padding.",
        "Measure the cost of reading and updating just one record in an eight-record group.",
        "Isolated", "RAD-01"),
    "RAD-08": (
        "Who pays for the number of set bits?", "Raw mask", "Weight plus rank",
        "Sending the weight for every mask expanded the complete census by 59 bytes. Very sparse masks still saved bits.",
        "At weight two there are 28 positions to choose from. The rank uses five bits and the weight costs four more. The complete packed stream required six final padding bits.",
        "Share one verified weight across a tile, charge exceptions and compare with a sparse position list.",
        "Weight 4", "BIT-11"),
    "RAD-09": (
        "Can a complex address keep neighbours close?", "Dense Morton ranks", "Base −1+i",
        "The complex ordering needed 33 fewer visits with 16-byte blocks. At 64 bytes it needed 19 more.",
        "Each query asks for its centre and all present horizontal and vertical neighbours. The two layouts group different points into a block. A larger block can change which neighbours share a read.",
        "Compare the same layouts on rectangles with holes and charge the address maps.",
        "64-byte blocks", "NUM-02"),
    "RAD-14": (
        "Is a local alphabet worth its table?", "Six existing modes", "Also allow a local table",
        "The paid alphabet won on 122 of 127 three-value scales. The selector kept the previous mode on the full alphabet.",
        "An explicit list of three symbols can make grouped ranks cheap. With all 256 symbols present, the forced table costs 521 bytes against 264 for raw. The selector avoids that expense.",
        "Sweep alphabet size and repetition order on untouched blocks. Compare the best existing mode at every step.",
        "Full alphabet", "BIT-06"),
    "NUM-01": (
        "Can powers of 2i reach every point?", "Cartesian ranks", "Fixed base 2i",
        "Half the points have odd imaginary coordinates. They need a fractional slot in this representation, which charges two extra bits to every point.",
        "Every nonnegative odd power of 2i is an even imaginary multiple. Even powers are real. A digit 2 in the first fractional slot contributes −i and supplies the missing parity.",
        "Try a conditional slot with a paid indicator and compare with compact Cartesian ranks on another grid.",
        "Odd imaginary", "RAD-09"),
    "NUM-02": (
        "Which end of a byte should come first?", "Numeric order", "Low bits first",
        "Grouping keys by their low bits saved 960 page visits for residue queries and cost exactly 960 for prefix queries.",
        "Reversing the key bits makes a common suffix into a common prefix. Matching residues then occupy a contiguous range, while the original prefix queries scatter across pages.",
        "Measure an independently chosen query mix with cold and warm caches. Price any extra index.",
        "Prefix", "RAD-09"),
    "NUM-03": (
        "Does a perfect prediction always save bytes?", "Discrete increment", "Tangent",
        "The discrete predictor made no errors. The tangent missed every sample by one. Both constant residual streams compressed to 12 bytes.",
        "For f(x) = x² + 3x + 5, the exact unit increment is 2x + 4. The derivative is 2x + 3. Each correction is identical, so the count of nonzero errors alone misleads.",
        "Vary the step and polynomial, then include the cost of sending any coefficients and initial values.",
        "Nonzero residuals", "BIT-13"),
    "CON-02": (
        "How much does an address in π cost?", "Literal bytes", "First addresses",
        "All four dictionaries expanded the byte census. Even an address that finds its target needs 11 bits in this profile.",
        "Each 1,024-bit fractional prefix has 1,017 overlapping byte windows. A hit takes a tag and ten offset bits. A missing value takes a tag and eight literal bits. These finite observations give no guarantee about later digits.",
        "Compare variable-length addresses and reuse one offset across several values. Charge every miss.",
        "√2", "CON-05"),
    "CON-05": (
        "When does one address explain 64 bytes?", "Literals", "Exact stride or raw",
        "Each of four planted sequences shrank from 73 to 11 bytes. A one-bit change removed the entire gain on that block.",
        "The mode picks a constant. Two bytes give the starting position and stride. Each frame also pays nine bytes of overhead. A mismatch sends the block back to literal storage.",
        "Allow a paid exception and then test two independent substitutions.",
        "Near miss", "CON-12"),
    "CON-08": (
        "Can a cyclic dictionary predict the next byte?", "Increment", "De Bruijn successor",
        "The cyclic predictor saved 148 bytes overall. On the ascending ramp it cost 223 more.",
        "The cycle lists every byte once. Its next byte shares seven overlapping bits, but only one of two possible final bits is predicted. A miss costs a tag plus a literal. The ascending ramp already favours increment.",
        "Replace increment with a direct overlap control on the same streams.",
        "Ramp", "CON-09"),
    "CON-09": (
        "What happens when the control knows the overlap?", "Direct overlap", "De Bruijn successor",
        "Coding the shared seven bits implicitly beat the cycle by 521 bytes on the same streams used in CON-08.",
        "After the first byte only the incoming bit is needed at each step on a perfect slide. A cycle still pays for missed predictions. Both methods fell back to raw storage on the ramp.",
        "Break the overlap at controlled intervals. Price explicit restarts and local access.",
        "π", "CON-08"),
    "CON-12": (
        "Can one correction rescue a near match?", "Exact stride", "Allow one correction",
        "One planted near miss accounted for all 60 bytes saved. Two changed endpoints triggered raw fallback.",
        "A changed byte needs a position and replacement. Adding them to the 11-byte exact packet costs two more bytes. With at most one substitution, one endpoint must still match, narrowing the search.",
        "Compare multiple paid corrections with a fresh block. Keep a nonmatching control and charge the search.",
        "Two substitutions", "CON-05"),
}

NAMES = {"pi": "π", "sqrt2": "√2", "phi": "φ", "e": "e", "near": "Near miss",
         "two": "Two substitutions", "full": "Full alphabet", "negative": "0 and −128"}
UNITS = {"BIT-11": "silent flips", "NUM-02": "page visits", "RAD-09": "block visits"}


def digest(obj):
    """Hash canonical UTF-8 JSON with sorted keys and no whitespace."""
    return sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False,
                             separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def cases(key, row):
    """Only recorded cases or named arithmetic derived from the pinned measurement."""
    a, b = row["control"], row["candidate"]
    x, y, y2, x2 = row["values"]
    if (x, y) != (x2, y2) or row["lower"] != (y < x):
        raise ValueError(key + " matched arms differ")
    unit = UNITS.get(key, "bytes")
    out = [("Primary comparison", x, y, unit, "Recorded · " + row["contract"]["domain"])]

    def add(label, u, v, note, units=unit, kind="Recorded"):
        label = NAMES.get(label, label.replace("_", " ").capitalize())
        out.append((label, u, v, units, kind + " · " + note))

    if key.startswith("CON"):
        for name in ("pi", "e", "sqrt2", "phi", "near", "two", "ramp", "modular"):
            if name in b:
                info = b[name]
                if "misses" in info:
                    note = f'{info["misses"]} of 256 byte values absent. Last first occurrence at bit {info["last"]}, counting from zero.'
                else:
                    note = "The alternative selected raw storage." if not info["mode"] else "The alternative used its coded form."
                add(name, a[name]["bytes"], info["bytes"], note + " Both include nine framing bytes.")
    elif key in ("BIT-02", "BIT-03"):
        for name, info in b.items():
            label = "Shift " + name[5:] if name.startswith("shift") else name
            note = "Raw fallback selected." if info["mode"] == "R" else "Coded form selected."
            add(label, a[name]["stored_bytes"], info["stored_bytes"], "Alternative before fallback, "
                + str(info["coded_bytes"]) + " bytes. " + note)
    elif key == "BIT-04":
        for label, field, width in [("Hit", "transform_hits", 6), ("Miss", "escapes", 9)]:
            add(label, 16, 8+width, f'{b["pairs"][field]:,} of 65,536 pairs. Includes the seed byte. Excludes shared framing.',
                "bits per pair", "From field widths")
    elif key == "BIT-06":
        for name, info in b.items():
            f = info["forced_bytes"]
            add(name, a[name]["selected_bytes"], info["selected_bytes"],
                f"Across 127 blocks, alphabet alone took {f[2]:,} bytes and alphabet then zlib took {f[3]:,} bytes.")
    elif key == "BIT-11":
        for weight, item in b["by_weight"].items():
            total, hits = item["total"], item["flagged"]
            before = a["by_weight"][weight]["flagged"]
            add(weight+" flipped bit"+("" if weight == "1" else "s"), total-before, total-hits,
                f"Of {total:,} substitutions, A flagged {before} and B flagged {hits}.",
                kind="Total minus flags")
    elif key == "BIT-13":
        for name, cost in b["sizes"].items():
            add(name, a["sizes"][name], cost,
                "One 128-byte block with six framing bytes. " +
                ("B used the new predictor." if b["modes"][name] == 2 else "B retained a starter mode."))
    elif key == "RAD-01":
        histogram = Counter()
        for base in range(2, 257):
            digits = 1
            while base**digits < 256:
                digits += 1
            width = (base-1).bit_length()
            size = 8 + 32*width*digits
            histogram[str(size)] += 1
            add(f"Base {base}", 264, size, f"{digits} slots × {width} bits for each of 256 values, plus eight frame bytes.",
                kind="Calculated from slot widths")
        if histogram != b["packets_by_size"]:
            raise ValueError("calculated packet distribution changed")
    elif key in ("RAD-02", "RAD-14"):
        for name in ("full", "negative"):
            note = "256 signed samples."
            if key == "RAD-14":
                note += f' Forcing the local table would cost {b["alphabet_trial_bytes"][name]} bytes.'
            add(name, a["witnesses"][name][1], b["witnesses"][name][1], note)
        for s, (u, v) in enumerate(zip(a["bytes_by_scale"], b["bytes_by_scale"], strict=True), 1):
            note = f"64 repetitions of (−{s}, 0, {s}, 0)."
            if str(s) in b["witnesses"]:
                note += f' Selected modes were {a["witnesses"][str(s)][0]} and {b["witnesses"][str(s)][0]}.'
            add(f"Scale {s}", u, v, note)
    elif key == "RAD-03":
        for name, info in b.items():
            single, group = info["tried"]
            add(name, a[name]["selected"], info["selected"],
                f"One rank per record cost {single} bytes. Groups of eight cost {group} bytes.")
    elif key == "RAD-08":
        for weight, sizes in enumerate(zip(a["bits_per_weight"], b["bits_per_weight"], strict=True)):
            add(f"Weight {weight}", *sizes, f"{weight} set bits. B spends four bits on weight before the rank.",
                "bits per mask")
    elif key == "RAD-09":
        for width in ("4", "16", "64"):
            add(width+"-byte blocks", a["block_visits"][width], b["block_visits"][width],
                "Cold reads across 256 centres and 778 directed neighbour relations.")
    elif key == "NUM-01":
        for odd in (False, True):
            label = "Odd imaginary" if odd else "Even imaginary"
            count = b["odd_imaginary"] if odd else 256-b["odd_imaginary"]
            note = "Without the fractional slot these points are unreachable." if odd else "These points still pay for the unused fractional slot."
            add(label, count*a["bits_per_point"]//8, count*b["bits_per_point"]//8,
                f"{count} points at 8 and 10 bits each. " + note, kind="Calculated by parity")
    elif key == "NUM-02":
        for name in ("prefix", "residue"):
            add(name, a[name], b[name], "All 254 queries of this family across widths one to seven.")
    elif key == "NUM-03":
        add("Nonzero residuals", a["nonzero"], b["nonzero"],
            "256 predictions. Every tangent error was +1, so a single repeated correction sufficed.", "nonzero errors")
    if key not in {"BIT-04", "BIT-11", "RAD-08", "RAD-09", "NUM-03"}:
        if tuple(sum(r[i] for r in out[1:]) for i in (1, 2)) != (x, y):
            raise ValueError(key + " components do not sum to totals")
    return out


STYLE = """
:root{--ink:#102f32;--quiet:#425f61;--line:#bfcfc8;--sea:#00675d;--rust:#943e05;--paper:#f6f5ef;--wash:#d5efe2;--mono:ui-monospace,"Cascadia Mono",Consolas,monospace}
*{box-sizing:border-box}
body{margin:0;background:var(--paper);color:var(--ink);font:16px/1.55 system-ui,sans-serif}
main{margin:auto;max-width:1030px;padding:0 30px 38px;overflow-wrap:anywhere}
header,footer,.pair,.row,.bar,.tools{display:flex;justify-content:space-between;gap:16px;align-items:center}
header,footer{padding:18px 0;border-bottom:1px solid var(--ink)}
header a{display:flex;align-items:center;gap:10px;text-decoration:none;color:var(--ink)}
header a:hover{text-decoration:underline}
footer{margin-top:32px;border-top:1px solid var(--ink);border-bottom:0}
small,header,footer,.tag,label{font:600 12px/1.45 var(--mono);letter-spacing:.05em;text-transform:uppercase}
small,.tag,a,summary{color:var(--sea)}
.tag{margin:24px 0 0}
mark{color:var(--sea);background:var(--wash);padding:4px 8px;border-radius:4px}
mark.higher{color:var(--rust);background:#ffebd6}
mark.tied{background:#dfe6e2;color:var(--quiet)}
h1,h2,h3,.number{font:normal clamp(38px,5.3vw,62px)/1.06 Georgia,serif;letter-spacing:-.035em;margin:12px 0}
h1{max-width:29ch}
h2,.number{font-size:clamp(28px,3.9vw,38px)}
h3{font-size:26px;margin:5px 0}
p{max-width:76ch;margin:8px 0}
.intro{font-size:18px;margin-bottom:22px}
.sheet{background:#fffefa;border:1px solid var(--line);border-radius:13px;overflow:hidden}
.tools{background:var(--ink);color:white;padding:16px 22px;align-items:end;flex-wrap:wrap}
.tools label{display:block;flex:1;min-width:160px}
input,button,select{font:500 15px/1.5 system-ui,sans-serif;padding:9px 12px;border-radius:6px;border:1px solid #759491;background:#21494b;color:white;cursor:pointer;min-height:43px}
input,select{margin-top:5px;width:100%;display:block}
input{cursor:text}
input::placeholder{color:#d1e7e2}
button:hover,button:focus-visible{background:var(--wash);color:var(--ink)}
:focus-visible{outline:3px solid #de8434;outline-offset:3px}
#limit{background:var(--wash);color:var(--ink)}
#limit:hover{background:white}
.comparison{display:grid;grid-template-columns:1.25fr 1fr;gap:28px;padding:22px}
.comparison>div+div{border-left:1px solid var(--line);padding-left:24px}
.track{height:14px;background:#e6ebe6;border-radius:3px;overflow:hidden;margin:5px 0 15px}
.track div{height:100%;background:#627d80}
#bbar{background:var(--sea)}
.bar{font-size:15px}
.bar b,.values{font:600 16px var(--mono)}
.number{margin:7px 0;color:var(--sea)}
.number.higher{color:var(--rust)}
.sub{color:var(--quiet);font-size:14px}
aside{margin:20px 0;background:#e6eee7;padding:15px 20px;border-radius:8px}
section{border-top:1px solid var(--line);margin-top:25px;padding-top:15px}
details{padding:12px 0;border-bottom:1px solid var(--line)}
summary{font-weight:650;cursor:pointer}
code,pre{font:13px/1.55 var(--mono);white-space:pre-wrap;overflow-wrap:anywhere}
code{display:block;margin:5px 0 14px}
pre{background:#e9eee8;padding:15px;max-height:390px;overflow:auto}
.row{border-top:1px solid var(--line);padding:16px 0;text-decoration:none;color:inherit}
.row:hover h3,.row:focus-visible h3{text-decoration:underline;text-decoration-thickness:1px;text-underline-offset:3px}
.row:hover{background:#fffefa}
.row>div:last-child{min-width:172px;text-align:right}
.values{white-space:nowrap}
[hidden]{display:none!important}
@media(max-width:670px){
main{padding:0 16px 26px}
header,footer{font-size:10px;gap:8px}
.intro{font-size:16px}
.comparison{grid-template-columns:1fr;gap:6px;padding:16px}
.comparison>div+div{padding:11px 0 0;border-left:0;border-top:1px solid var(--line)}
.tools{padding:14px;gap:10px}
.tools label{flex-basis:100%}
.row{display:block}
.row>div:last-child{display:flex;align-items:center;gap:8px;text-align:left;flex-wrap:wrap;margin-top:10px}
h3{font-size:24px}
.values{font-size:14px}
}
@media print{.tools{display:none}body{background:white}.sheet,details,.row{break-inside:avoid}}
"""
SCRIPT = """
const cases = document.querySelector('#case');
const el = id => document.getElementById(id);
function change(index){
  cases.selectedIndex = index;
  const o = cases.options[index].dataset;
  for (const side of ['a','b']){
    el(side).textContent = Number(o[side]).toLocaleString('en-AU');
    el(side+'bar').style.width = (100*o[side]/Math.max(o.a,o.b))+'%';
  }
  el('caption').textContent = o.caption;
  el('difference').textContent = o.difference;
  el('difference').className = 'number '+o.outcome;
  el('units').textContent = o.units;
}
cases.addEventListener('change', () => change(cases.selectedIndex));
el('reset').onclick = () => change(0);
el('limit').onclick = () => change(Number(el('limit').dataset.index));
change(0);
"""
INDEX_SCRIPT = """
const box = document.querySelector('#search'), filter = document.querySelector('#outcome');
function search(){
  let n = 0;
  const words = box.value.toLowerCase().trim().split(/\\s+/);
  for(const row of document.querySelectorAll('.row')){
    const text = (row.textContent+' '+row.dataset.terms).toLowerCase();
    row.hidden = !(words.every(word => text.includes(word)) && (!filter.value || row.dataset.outcome===filter.value));
    if(!row.hidden) n++;
  }
  document.querySelector('#count').textContent = n+' questions shown';
}
box.oninput = filter.onchange = search;
document.querySelector('#reset').onclick = () => {box.value='';filter.value='';search();box.focus();};
search();
"""

EVIDENCE = "eaffd077edc6bf69b983d6073637fa236856355fda0435310fbff0e727588755"


def outcome(a, b):
    return "lower" if b < a else "higher" if b > a else "tied"


def difference(a, b):
    return ("Equal cost" if a == b else
            f"{abs(a-b):,} {'fewer' if b < a else 'more'}")


def page(title, body, script):
    return f"""<!doctype html>
<html lang="en-AU"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>{escape(title)} · FRA-01</title><style>{STYLE}</style></head>
<body><main>
<header><a href="index.html"><svg width="28" height="28" viewBox="0 0 28 28" aria-hidden="true">
<path fill="#00675d" d="M0 0H8V8H0Z M10 0H18V8H10Z M20 0H28V8H20Z M0 10H8V18H0Z M10 10H18V18H10Z M0 20H8V28H0Z"/>
<path fill="#86bba6" d="M20 10H28V18H20Z M10 20H18V28H10Z M20 20H28V28H20Z"/></svg>
TADA Labs · Atlas</a><span>LAB-F01 / FRA-01 · v1</span></header>
{body}
<footer><span>28 Dec 2026 · Synthetic evidence</span><a href="index.html">All questions</a></footer>
</main><script>"use strict";
{script}</script></body></html>
"""


def entry(key, row, evidence, *, notes=NOTES, cases_for=cases, groups=GROUP, evidence_id=EVIDENCE,
          builder="build.py", script=SCRIPT):
    question, left, right, answer, why, next_test, limit, related = notes[key]
    choices = cases_for(key, row)
    limit_index = [r[0] for r in choices].index(limit)
    if not limit_index or len(choices) < 2 or related not in notes:
        raise ValueError("Incomplete interaction for " + key)
    options = []
    for i, (label, x, y, units, note) in enumerate(choices):
        options.append(f'<option value="{i}" data-a="{x}" data-b="{y}" data-units="{escape(units)}" '
                       f'data-difference="{difference(x,y)}" data-outcome="{outcome(x,y)}" '
                       f'data-caption="{escape(note)}">{escape(label)}</option>')
    _, a, b, unit, caption = choices[0]
    kind = outcome(a, b)
    group = groups[key.split("-")[0]]
    values = " · ".join(f"{v:,}" for v in row["values"])
    replay = f"python3 -B -S -m athena.atlas_replay --topic {key} --check"
    study = digest(row)
    contract = row["contract"]
    audit = escape(json.dumps(dict(study=row, software=evidence["software"]), indent=2,
                              ensure_ascii=False, sort_keys=True))
    bars = "".join(f'<div class="bar"><span>{side.upper()} · {escape(title)}</span><b id="{side}">{value:,}</b></div>'
                   f'<div class="track" aria-hidden="true"><div id="{side}bar" style="width:{100*value/max(a,b):.5f}%"></div></div>'
                   for side, title, value in (("a", left, a), ("b", right, b)))
    body = f"""
<div class="tag">{key} &nbsp; / &nbsp; {group} &nbsp; / &nbsp; Synthetic pilot</div>
<h1>{escape(question)}</h1><p class="intro">{escape(answer)}</p>
<div class="sheet">
<div class="tools">
<label for="case">Compare the cases<select id="case">{''.join(options)}</select></label>
<button id="limit" data-index="{limit_index}">Try the limit</button>
<button id="reset">Reset</button>
</div>
<div class="comparison" aria-live="polite" aria-atomic="true">
<div>{bars}<div class="sub">Both bars start at zero. Shorter means lower cost.</div></div>
<div><small>Change with B · <span id="units">{unit}</span></small>
<div id="difference" class="number {kind}">{difference(a,b)}</div>
<p class="sub" id="caption">{escape(caption)}</p></div></div></div>
<noscript><p>The primary result is shown. Enable JavaScript to switch cases.</p></noscript>
<aside><small>Primary comparison · {unit}</small>
<p>A used <strong>{a:,}</strong> and B used <strong>{b:,}</strong>. {escape(contract["semantics"])}</p>
<p class="sub">{escape(contract["domain"])} This page compares saved results and labelled calculations. It does not run a new experiment.</p></aside>
<section><small>01 &nbsp; / &nbsp; Mechanism</small><h2>What changes the outcome?</h2>
<p>{escape(why)}</p><p><strong>Boundary.</strong> {escape(contract["limits"])}</p>
<p class="sub">Timings, energy and physical I/O are outside this record. A lower structural cost alone does not establish a faster system.</p></section>
<section><small>02 &nbsp; / &nbsp; Reuse</small><h2>How to challenge this finding</h2>
<p>{escape(next_test)}</p>
<p class="sub">Candidates for independent replay include {escape(row["recipients"])}. Withhold transfer if the same answers and benefit do not survive the receiving workload.</p>
<p><a href="{related}.html">{related} · {escape(notes[related][0])}</a></p></section>
<section><small>03 &nbsp; / &nbsp; Evidence</small><h2>Replay {key}</h2>
<p>The four runs in A B B A order measured {values} {unit}. Each pair repeated its structural cost and both methods produced the same verified answer.</p>
<details><summary>Procedure and evidence identities</summary>
<p>Use this edition of TADA-Labs on Linux with Python 3.12 and zlib {escape(evidence["zlib"])}. Run from the repository root while the technical research and qualification locks are available. No external corpus is required.</p>
<code>{replay}</code>
<p>To check the portable pages against the recorded inputs, run</p>
<code>python3 -B -S docs/representation/{builder} --check</code>
<p class="sub">SHA-256 · {escape(evidence["profile"])} · {key}. The study digest covers its sorted, compact UTF-8 JSON object, with non-ASCII characters preserved.</p>
<small>Study</small><code>{study}</code>
<small>Source and contract</small><code>{escape(row["source_sha256"])}</code>
<small>Verified answer</small><code>{escape(row["output_sha256"])}</code>
<small>Evidence file</small><code>{evidence_id}</code>
<a href="evidence.json">All synthetic evidence</a></details>
<details><summary>Recorded details and software identities</summary><pre>{audit}</pre></details></section>"""
    record = dict(id=key, question=question, answer=answer, file=key+".html", group=group,
                  outcome=kind, units=unit, control=left, alternative=right, values=row["values"],
                  limits=contract["limits"], next_test=next_test, recipients=row["recipients"],
                  related=[related], replay=replay, study_sha256=study, source_sha256=row["source_sha256"],
                  output_sha256=row["output_sha256"])
    return record, page(question, body, script)


def index(records, *, title="When does a representation pay?", edition="Offline edition 01",
          intro="Change a bit, a base or an address. See when a saving disappears as the control gets stronger.",
          example="Try overlap, RAD-09 or PHOENIX"):
    counts = Counter(r["outcome"] for r in records)
    rows = []
    for r in records:
        a, b = r["values"][:2]
        terms = " ".join(r[k] for k in ("recipients", "control", "alternative", "limits", "next_test"))
        rows.append(f"""<a class="row" href="{r['file']}" data-terms="{escape(terms)}" data-outcome="{r['outcome']}">
<div><small>{r['id']} &nbsp; / &nbsp; {r['group']}</small>
<h3>{escape(r['question'])}</h3><div class="sub">{escape(r['answer'])}</div></div>
<div><small><mark class="{r['outcome']}">B {r['outcome']}</mark></small>
<div class="values">{a:,} → {b:,}</div><div class="sub">{r['units']}</div></div></a>""")
    body = f"""
<div class="tag">{len(records)} questions &nbsp; / &nbsp; {escape(edition)}</div>
<h1>{title}</h1>
<p class="intro">{escape(intro)} Each question compares an alternative B with a control A on synthetic inputs.</p>
<div class="sheet tools">
<label for="search">Search questions and recipients<input type="search" id="search" placeholder="{escape(example)}"></label>
<label for="outcome">Primary cost<select id="outcome"><option value="">All outcomes</option>
<option value="lower">B lower ({counts['lower']})</option><option value="higher">B higher ({counts['higher']})</option>
<option value="tied">Tied ({counts['tied']})</option></select></label><button id="reset">Reset</button></div>
<p class="sub"><strong id="count" aria-live="polite">{len(records)} questions shown</strong> · A → B in each study’s units. Compare within a row only.</p>
<noscript><p>All questions remain available. Enable JavaScript to filter them.</p></noscript>
{''.join(rows)}
<p><a href="register.json">Machine-readable catalogue</a> · <a href="evidence.json">Evidence file</a></p>
<p class="sub">Keep the folder together for navigation. Each study also works on its own, offline. These pilots do not qualify a codec for release.</p>"""
    return page(title, body, INDEX_SCRIPT)


def build(raw):
    if sha256(raw).hexdigest() != EVIDENCE:
        raise ValueError("Evidence identity differs. Preserve v1 and review new evidence separately.")
    evidence = json.loads(raw)
    if digest(evidence["studies"]) != STUDIES or set(evidence["studies"]) != set(NOTES):
        raise ValueError("Study identities differ")
    records, files = [], {}
    for key in NOTES:
        record, html = entry(key, evidence["studies"][key], evidence)
        records.append(record)
        files[record["file"]] = html
    files["index.html"] = index(records)
    catalogue = dict(project="FRA-01", parent="LAB-F01", version=1, profile=evidence["profile"],
                     scope=evidence["scope"], order="ABBA", evidence_sha256=EVIDENCE, studies=records)
    files["register.json"] = json.dumps(catalogue, ensure_ascii=False, indent=2, sort_keys=True)+"\n"
    return {name: body.encode("utf-8") for name, body in files.items()}


def check_register():
    # The institutional inventory reads every table. Only the four work
    # package lists should have bare keys. Results tables use linked IDs.
    import re
    source = FOLDER.parents[1] / "ATHENA-REPRESENTATION.md"
    rows = [line.split("|") for line in source.read_text(encoding="utf-8").splitlines()
            if re.match(r"^\| (?:BIT|RAD|NUM|CON)-[0-9]{2} \|", line)]
    keys = [row[1].strip() for row in rows]
    expected = {f"{group}-{i:02}" for group in GROUP
                for i in range(1, 17 if group=="CON" else 16)}
    if len(keys)!=len(expected) or set(keys)!=expected:
        raise ValueError("Expected one authoritative register row per work package")
    if any(len(row)!=6 or row[3].strip() not in {"Pilot","Open","Related"} for row in rows):
        raise ValueError("Missing or invalid register stage")
    if {row[1].strip() for row in rows if row[3].strip()=="Pilot"} != set(NOTES):
        raise ValueError("Pilot list differs from the discovery edition")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Check the edition in memory without writing")
    args = parser.parse_args()
    check_register()
    render(FOLDER, build, args.check)


def render(folder, build, check):
    if folder.is_symlink() or any(p.is_symlink() for p in folder.iterdir()):
        raise SystemExit("Refusing symlinks in the edition")
    files = build((folder/"evidence.json").read_bytes())
    extra = {p.name for p in folder.iterdir()} - files.keys() - {"evidence.json"}
    if extra:
        raise SystemExit("Unexpected entries in the edition: "+", ".join(sorted(extra)))
    stale = [name for name, body in files.items()
             if not (folder/name).is_file() or (folder/name).read_bytes() != body]
    if check and stale:
        raise SystemExit("Missing or stale files: "+", ".join(stale))
    for name in stale:
        (folder/name).write_bytes(files[name])
    print(f"{len(files)-2} portable questions verified, {len(stale)} files written")


if __name__ == "__main__":
    main()
