"""Short, self-contained discoveries. The trial catalogue has its own reader."""
from html import escape
import re
from urllib.parse import quote

from . import documentation as doc, fieldwork, layout_graph, methods, playground, research, rules, explain

ORIGINAL = "https://geeboh.github.io/TADA-Labs/"
PRELIMINARY = '<span class="tag">Preliminary findings</span>'

STYLE = """
main{max-width:1090px}
header nav,footer nav{align-items:center;gap:10px 20px;font-size:14px;font-weight:600}
h1{max-width:23ch;line-height:1.04;margin:28px 0 16px}
.shelf{margin:20px 0 32px}
.card h2{font-size:clamp(25px,3vw,32px);margin:12px 0 8px}
.card p{line-height:1.55}
.card .stat{font:normal clamp(27px,3vw,39px)/1.2 Georgia,serif;margin:13px 0 4px}
.card .caption{font-size:14px;margin:0 0 15px}
.card .tag{white-space:normal}
.next{border-top:1px solid var(--line);padding:16px 0 0;margin:20px 0}
.next a{font-weight:600}
.next p{font-size:15px;color:var(--soft);max-width:66ch}
.crumb{margin-top:16px}
.crumb a{font-size:14px}
article{margin:0;scroll-margin-top:80px}
article .lede{max-width:70ch}
.details{display:grid;grid-template-columns:1fr 1fr;gap:14px;margin:18px 0}
.details>section{background:#fffefa;border:1px solid var(--line);border-radius:12px;padding:20px}
.details h2{font-size:26px;margin-bottom:9px}
.scope{border-left:3px solid var(--orange);padding-left:14px;color:var(--soft);margin:20px 0}
.scope strong{color:var(--orange)}
details{font-size:14px}
details summary{color:var(--teal);font-weight:600}
details code{display:block;padding:6px 0}
details p{max-width:90ch}
@media(max-width:700px){.details{grid-template-columns:1fr}header nav{gap:14px}}
"""


def _layout(lab, rows):
    a, b = fieldwork.PAIRS[lab]
    x, y = layout_graph.example(lab, rows)
    labels = {"ACCESS": "reading one row", "DELIVERY": "sending the data with a retry",
              "REWRITE": "updating one byte", "STORAGE": "storing the data"}
    left, right = labels[a], labels[b]
    title = {
        ("ACCESS", "STORAGE"): "The smaller file can cost more to read",
        ("ACCESS", "REWRITE"): "Easy to read, expensive to change",
        ("ACCESS", "DELIVERY"): "An easier read can cost more to send",
        ("DELIVERY", "REWRITE"): "Cheaper to send, costlier to change",
        ("DELIVERY", "STORAGE"): "The smaller file can cost more to send",
        ("REWRITE", "STORAGE"): "Saving space can make one edit cost more",
    }[a, b]
    before, after = x["rows"], y["rows"]
    start = f"{before} row" + ("s" if before != 1 else "")
    end = f"{after} row" + ("s" if after != 1 else "")
    intro = (f"On the same synthetic {x['fixture']} input, switching from {start} to {end} per frame "
             f"cut the cost of {right} from {x[b]:,} to {y[b]:,} bytes. "
             f"The cost of {left} rose from {x[a]:,} to {y[a]:,} bytes.")
    why = ("A frame is a piece of the tile that can be decoded on its own. Small frames repeat "
           "headers and need a longer directory. Larger frames can make a small read, edit or retry move more data.")
    use = (f"Measure the operation you expect to do most. A layout chosen for {left} "
           f"can be a poor choice for {right}.")
    return title, f"{x[a]} B vs {y[a]} B", left.capitalize(), intro, why, use


def _story(record):
    lab, case, result = record["lab"], record["case"], record["result"]
    rows = result["measurements"]
    if fieldwork.valid(lab):
        return _layout(lab, rows)
    if case > methods.OFFSET:
        controls = [min(r["raw"], r["left"], r["up"]) for r in rows]
        gap = min(100 * (size-r["bytes"]) // size for size, r in zip(controls, rows))
        return ("A new prediction rule survives noise", f"≥ {gap}% smaller", "Against the best tested control",
                "A formula learned from neighbouring bytes saved space on both a clean input and a noisy one. "
                "The comparison includes the bytes needed to send the formula.",
                rules._predictor(result["program"]) + ". L, U and D mean left, above and upper left. "
                "An average rounds down. Each arithmetic operation wraps to a byte.",
                "Compare a learned rule with the best simple predictor on held-out data. "
                "A win against raw storage alone can hide a cheaper option.")
    sizes = {r["outliers"]: r["bytes"] for r in rows}
    n = rows[0]["width"]
    if len(rows) == 2:
        raw = rows[0]["raw"]
        title = ("One bit can erase the saving" if sizes[0]<raw<=sizes[1] else
                 "One bit changes the predicted storage cost" if sizes[0]!=sizes[1] else "One bit leaves the storage cost unchanged")
        return (title, f"{sizes[0]} B → {sizes[1]} B", "Predicted frame size",
                f"A {n} × {n} tile took {raw} bytes to store directly. The predicted frame used {sizes[0]}. "
                f"Flipping just one bit in the last sample produced a {sizes[1]}-byte frame.",
                "A predictor writes the difference between its guess and the real value. Each strip gives every "
                "difference enough bits for the largest one. An outlier can make the whole strip wider.",
                "Try one awkward sample before committing to a predictor. Compare the complete frame with raw storage.")
    if lab.startswith("INV-"):
        k = max((k for k in sizes if k and k % n == 0), key=lambda k: sizes[k]-sizes[0])
        title="A whole row can still leave a penalty" if sizes[k]>sizes[0] else "Testing edits along a whole row"
        return (title, f"{sizes[0]} B → {sizes[k]} B", "Before and after full rows",
                f"The unedited tile used {sizes[0]} bytes. Changing the high bit of the last {k} samples ended "
                f"exactly on a row boundary. The packet still took {sizes[k]} bytes.", result["why"],
                "Test the predictor at row boundaries as well as inside a row. An aligned edit alone cannot guarantee recovery of the original size.")
    k = max((k for k in sizes if k-1 in sizes), key=lambda k: sizes[k-1]-sizes[k])
    title="One more edit made the packet smaller" if sizes[k]<sizes[k-1] else "How another edit changes the packet size"
    return (title, f"{sizes[k-1]} B → {sizes[k]} B",
            f"{k-1} edits vs {k} edits",
            f"Changing the last {k-1} samples took {sizes[k-1]} bytes. Changing one more changed the packet "
            f"to {sizes[k]} bytes. Both versions decoded exactly.", result["why"],
            "Try the next edit before rejecting a layout. Stopping at the first increase can miss a smaller packet just beyond it.")


def _html(title, body, public, script="", css="", *, archived=False):
    badge = PRELIMINARY if public else '<span class="tag">Discovery library</span>'
    nav = ('<a href="../reviewed/index.html">Reviewed findings</a>' if public else
           '<a href="/">Dashboard</a><a href="/rules">Foundational Rules</a><a href="/archive">Trial archive</a>')
    status = ("These synthetic findings have been replayed and are awaiting independent review." if public
              else "Each example uses measured results. Its review status appears with the finding.")
    prefix = "/library/" if archived else ""
    if archived:
        badge = '<span class="tag">Trial archive</span>'
    return f"""<!doctype html>
<html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>{escape(title)} · ATHENA</title><style>{doc.STYLE.read_text(encoding='utf8')}{STYLE}{css}</style>
<main><header><a class="brand" href="{prefix}index.html"><span class="logo" aria-hidden="true">{'<i></i>'*8}</span>
ATHENA / TADA Labs</a><nav>{nav}</nav></header>{body}
<footer>{badge}<a href="{prefix}index.html">All discoveries</a>
<a href="{prefix}register.json" download>Discovery register</a></footer>
<small>{status}</small></main><script>"use strict";
{script}</script></html>""".encode()


def trial(record):
    """On-demand, neutral presentation of a single archived trial, including rejected results."""
    result = record["result"]
    title = escape(result["question"])
    identity = escape(record["id"])
    widget = layout_graph if fieldwork.valid(record["lab"]) else playground
    body = f"""<article><div class="row crumb"><a href="/archive">← Trial archive</a>
<span class="tag">{identity} · {doc.STATES[record["review"]]}</span></div>
<h1>{title}</h1><p class="lede">{escape(result["finding"])}</p>
{widget.panel(record)}
<h2>What was tested</h2><p>{escape(result['maths'])}</p>
<p class="scope"><strong>Where it stops</strong> · {escape(result['boundary'])}</p>
<details><summary>Reproduce this trial</summary><code>athena replay {identity}</code>
<span class="digest">Evidence {escape(record["digest"])}</span></details></article>"""
    return _html(title, body, False, widget.SCRIPT, widget.CSS, archived=True)


def _studies(files, cards, studies, *, public):
    for finding in studies:
        title=escape(finding["title"])
        link=finding["page"]
        if link in files or not re.fullmatch(r"q-[a-f0-9]{20}\.html",link):
            raise ValueError("Invalid study discovery page")
        metric=escape(explain.METRICS[finding["objective"]][1])
        headline=f'{finding["mean_directional_effect"]:.0%} directional effect'
        sample=finding["samples"][0]
        blocks=escape(f'{sample["a"][0]} B vs {sample["b"][0]} B blocks (representative)')
        cards.insert(0,f'<a class="card" href="{link}"><div class="tag">Preliminary synthetic study</div>'
            f'<h2>{title}</h2><div class="stat">{headline}</div>'
            f'<p>{finding["n"]} distinct conditions · {metric}<br>{blocks}</p><span class="open">See measured evidence →</span></a>')
        rows=[]
        for sample in finding["samples"]:
            a,b=sample["control"],sample["candidate"]
            comparison="Supports dominant direction" if sample["agrees"] else "Counterexample or tie"
            rows.append(f'<tr><td>{sample["size"]} B / stress {sample["stress"]}</td>'
                f'<td>{escape(explain.representation(sample["a"]))}: {a[finding["objective"]]}</td>'
                f'<td>{escape(explain.representation(sample["b"]))}: {b[finding["objective"]]}</td>'
                f'<td>{comparison}<br>{escape(sample["report"])} · {escape(sample["id"])}</td></tr>')
        body=f"""<article><div class="tag">Preliminary synthetic study · Not independently accepted</div>
<h1>{title}</h1><p class="lede">{headline} on {metric} across {finding["n"]} distinct {"replayed sample" if public else "ledger-recorded"} conditions.
{finding["agreement"]} observations align in the dominant direction; {finding["counterexamples"]} oppose it.
{finding["observed_tradeoffs"]} show a cost increase in another measured objective.</p>
{explain.sections(explain.study(finding))}
<h2>Recomputed representative measurements</h2><div style="overflow:auto"><table>
<thead><tr><th>Input size / stress</th><th>Arm A</th><th>Arm B</th><th>Evidence</th></tr></thead>
<tbody>{''.join(rows)}</tbody></table></div>
<p class="scope"><strong>Boundary</strong> · Synthetic matched comparisons only; the table independently recomputes a bounded representative sample, not every ledger observation. This is not a universal rule,
real-corpus qualification, timing win, independent acceptance or production recommendation.</p></article>"""
        files[link]=_html(title,body,public)


def build(records, *, public=False, leads=(), studies=()):
    """Each selected finding has exactly one card and one experiment."""
    files, cards, register = {}, [], []
    for record in records:
        if not re.fullmatch("[0-9a-f]{40}", record["revision"] or ""):
            record = dict(record, revision="unrecorded")
        result = record["result"]
        title, stat, caption, intro, why, use = map(escape, _story(record))
        link = doc.discovery_page(record["lab"], result["question"], record["id"])
        name, anchor = link.split("#")
        if name in files:
            raise ValueError("duplicate discovery")
        status = "Reviewed" if record["review"] == "accepted" else "Preliminary"
        small = f'{status} · {escape(record["lab"])}'
        cards.append(f"""<a class="card" href="{link}"><div class="tag">{small}</div><h2>{title}</h2>
<div class="stat">{stat}</div><p class="caption">{caption}</p><span class="open">Try the example →</span></a>""")
        identity = escape(record["id"])
        evidence = (f'<a href="/archive?q={quote(record["id"])}">Find the source trial</a>' if not public else "")
        widget = layout_graph if fieldwork.valid(record["lab"]) else playground
        body = f"""<article id="{anchor}"><div class="row crumb"><a href="index.html">← All discoveries</a>
<span class="tag">{small}</span></div><h1>{title}</h1><p class="lede">{intro}</p>
<div class="plain-language">{explain.sections(explain.trial(record))}</div>
{widget.panel(record)}
<div class="details"><section><div class="step">01</div><h2>Why it happens</h2><p>{why}</p></section>
<section><div class="step">02</div><h2>Why it matters</h2><p>{use}</p></section></div>
<p class="scope"><strong>Where it stops</strong> · {escape(result['boundary'])}</p>
<details><summary>How it was tested · {identity}</summary><p>{escape(result['maths'])}</p>
<p>{escape(result['finding'])}</p>
<code>athena replay {identity}</code>{evidence}
<p class="digest">Lab revision {escape(record['revision'] or 'unrecorded')}<br>
Input identity {escape(result["input_sha256"])}<br>Engine {escape(record["engine"])}<br>
Evidence {escape(record['digest'])}</p></details></article>"""
        files[name] = _html(title, body, public, widget.SCRIPT, widget.CSS)
        summary = {k: record[k] for k in ("id", "lab", "case", "revision", "engine", "digest", "review")}
        summary.update(page=link, parent=None, assigned=[], title=title,
                       result={k: result[k] for k in doc.RESULT_FIELDS if k in result})
        register.append(summary)
    # Private study metadata must never enter the existing public trial renderer.
    if public and studies:
        raise ValueError("Synthetic study library is local only")
    _studies(files,cards,studies,public=False)
    intro = ("These examples passed replay and await independent review." if public else
             "Open a finding to try it, see why it happens and learn where it stops holding.")
    if not cards:
        intro = "No finding has met the selection criteria yet. The library will update as the experiments continue."
    patterns = ""
    if not public:
        for item in leads:
            if re.fullmatch("[a-f0-9]{64}", item["id"]):
                patterns += (f'<p><a href="/rules#extracted/{item["id"]}">{escape(item["title"])} →</a></p>')
        if patterns:
            patterns = ('<section class="next"><div class="step">Relationship lab · Preliminary</div>'
                        '<h2>Patterns in earlier trials</h2><p>Explore the evidence and counterexamples '
                        'for patterns that also appeared outside the original test set.</p>' + patterns + '</section>')
    index = f"""<h1>Discovery library</h1><p class="lede">{intro}</p>
<div class="shelf">{''.join(cards)}</div>{patterns}
<section class="next"><div class="step">From the original FRA-01 collection · Online</div>
<h2><a href="{ORIGINAL}half-byte.html" rel="noreferrer">What survives half a byte?</a></h2>
<p>Toggle a cell, reveal four bits and see whether a receiver can already tell if a path crosses the map.</p>
<p><a href="{ORIGINAL}" rel="noreferrer">Browse the original discoveries →</a></p></section>"""
    files["index.html"] = _html("Discovery library", index, public)
    files["register.json"] = (research.dump(dict(schema="athena-register/1", reviewed_only=False,
                                                    records=register,**({"study_findings":list(studies)} if studies else {}))) + "\n").encode()
    return files

def public_studies(findings):
    """Separate edition: only regenerated data-only synthetic witnesses enter here."""
    from . import study_publication
    studies=study_publication.sanitize(findings)
    files,cards={},[]
    _studies(files,cards,studies,public=True)
    body=('<h1>Preliminary structural discoveries</h1><p class="lede">These comparisons are '
          'replayed synthetic examples, not accepted findings or universal rules. Each uses an explicit '
          'recipe and includes the less favorable measurements.</p><p><a href="../preliminary/index.html">'
          'Preliminary trials</a> · <a href="../reviewed/index.html">Reviewed trials</a></p>'
          '<div class="shelf">'+''.join(cards)+'</div>')
    files["index.html"]=_html("Preliminary structural discoveries",body,True)
    files["register.json"]=(research.dump(dict(schema="athena-public-studies/1",study_findings=studies))+"\n").encode()
    return files
