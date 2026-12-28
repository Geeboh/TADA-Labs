"""ATHENA Documentation Department. Render checked trials without assigning reviews."""
from collections import Counter, defaultdict
from collections.abc import Iterable
from hashlib import sha256
from html import escape as e
import json
from pathlib import Path
from shlex import quote

from . import explain

STYLE = Path(__file__).with_name("style.css")
STATES = {"accepted": "Accepted", "pending": "Awaiting review", "rejected": "Rejected in review"}
FIELDS = "id lab case revision engine digest review parent reason review_note hypothesis test assigned".split()
RESULT_FIELDS = "question finding outcome why boundary maths transfer recipient next cases input_sha256".split()


def _key(text):
    return sha256(text.encode()).hexdigest()[:20]


def page(lab: str, question: str, identity: str) -> str:
    """A stable link shared by the live dashboard and the offline edition."""
    return "q-" + _key(json.dumps((lab, question))) + ".html#t-" + _key(identity)


def discovery_page(lab, question, identity):
    # Different generated predictors may share a lab and question.
    from . import methods
    suffix = identity.rsplit("-", 1)[-1]
    if suffix.isdecimal() and int(suffix) > methods.OFFSET:
        question += "/" + identity
    return page(lab, question, identity)


def _page(title, body, script, css, edition):
    return f"""<!doctype html>
<html lang="en"><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{e(title)} · ATHENA</title><style>{css}</style>
<main><header><a class="brand" href="index.html"><span class="logo" aria-hidden="true">{'<i></i>'*8}</span>
ATHENA / Documentation</a><span class="tag">{edition}</span></header>
<h1>{e(title)}</h1>{body}
<footer><a href="index.html">Discovery library</a>
<a download href="register.json">Download the discovery register (JSON)</a>
<a href="https://geeboh.github.io/TADA-Labs/" rel="noreferrer">FRA-01 library (online)</a></footer></main>
<script>"use strict";
{script}</script></html>
""".encode()


def _card(lab, question, rows):
    counts = Counter(r["review"] for r in rows)
    statuses = " · ".join(f"{counts[k]} {v.lower()}" for k, v in STATES.items() if counts[k])
    outcomes = " · ".join(sorted({r["result"]["outcome"] for r in rows}))
    links = []
    for r in rows:
        res = r["result"]
        words = " ".join((r["id"], lab, question, r["review"], res["outcome"], res["finding"], res["recipient"],
                          res["boundary"], res["transfer"], r.get("hypothesis") or ""))
        links.append(f"""<span hidden data-page="{r['page']}" data-review="{r['review']}"
 data-outcome="{e(res['outcome'])}">{e(words)}</span>""")
    return f"""<a class="card" href="{rows[0]['page']}">
<div class="tag">{e(lab)}</div><h2>{e(question)}</h2>
<p>{e(outcomes)}</p><p class="counts">{statuses}</p>
{''.join(links)}<span class="open">Explore trials →</span></a>"""


def _index(groups, records):
    cards = "".join(_card(*key, rows) for key, rows in groups.items())
    options = "".join(f'<option value="{k}">{v}</option>' for k, v in STATES.items()
                      if any(r["review"] == k for r in records))
    outcomes = sorted({r["result"]["outcome"] for r in records})
    results = "".join(f"<option>{e(v)}</option>" for v in outcomes)
    if not cards:
        return "<p>No trials in this edition yet.</p>"
    return f"""<p class="lede">Compare recorded cases and see where each result breaks.
A negative outcome can still be an accepted finding. Review applies to the interpretation.</p>
<form role="search" class="filters" hidden>
<label>Search trials<input type="search" placeholder="Question, lab or trial ID"></label>
<label>Review<select id="review"><option value="">All reviews</option>{options}</select></label>
<label>Outcome<select id="outcome"><option value="">All outcomes</option>{results}</select></label>
<button type="reset">Clear</button></form>
<p role="status" id="library-count">{len(groups)} lab/question groups · {len(records)} trial records (not a count of distinct discoveries)</p>
<div class="shelf">{cards}</div>"""


SEARCH = r"""
const form = document.querySelector("form");
if (form) {
  const input = form.querySelector("input"), [review, outcome] = form.querySelectorAll("select");
  function filter() {
    const terms = input.value.trim().toLowerCase().split(/\s+/);
    let trials = 0, groups = 0;
    for (const card of document.querySelectorAll(".card")) {
      const hits = [...card.querySelectorAll("[data-page]")].filter(r =>
        (!review.value || r.dataset.review === review.value) &&
        (!outcome.value || r.dataset.outcome === outcome.value) &&
        terms.every(t => r.textContent.toLowerCase().includes(t)));
      card.hidden = !hits.length;
      if (hits.length) card.href = hits[0].dataset.page;
      trials += hits.length;
      if (hits.length) groups++;
    }
    const count = document.getElementById("library-count");
    count.textContent = trials ? groups + " lab/question group" + (groups === 1 ? "" : "s") + " · " + trials + " matching trial record" + (trials === 1 ? "" : "s") +
      " (not a count of distinct discoveries). Each card shows all outcomes for its question." : "No matches. Try clearing a filter.";
  }
  form.hidden = false;
  form.oninput = filter;
  form.onreset = () => setTimeout(filter, 0);
  form.onsubmit = event => event.preventDefault();
  window.onpageshow = filter;
}
"""


def _trial(r, pages):
    res, state = r["result"], r["review"]
    choices, panels = [], []
    for c in res["cases"]:
        choices.append(f"<option>{e(c['label'])}</option>")
        panels.append(f"""<section><span class="tag">{e(c['label'])}</span>
<div class="metrics"><div><strong>{e(c['before'])}</strong><small>Reference</small></div>
<div><strong>{e(c['after'])}</strong><small>Comparison</small></div></div>
<p>{e(c['interpretation'])}</p></section>""")
    notes = "".join(f"<p><b>{label}</b> · {e(r[k])}</p>" for k, label in (
        ("hypothesis", "Hypothesis"), ("test", "Test"), ("reason", "Selection"),
        ("review_note", "Review")) if r.get(k))
    links = []
    for label, targets in (("Parent", [r["parent"]]), ("Follow-up", r.get("assigned", []))):
        for target in targets:
            if target in pages:
                links.append(f'<a href="{pages[target]}">{label} · {e(target)}</a>')
            elif target:
                links.append(f'<p>{label} · {e(target)} (outside this edition)</p>')
    experiment = r.get("experiment") or f"""<div class="play"><nav hidden><label>Choose a recorded case<select>{''.join(choices)}</select></label>
<button>Try another case</button></nav><div aria-live="polite">{''.join(panels)}</div></div>"""
    source = e(res.get("input_sha256", "See the register for input details"))
    transfer = res["transfer"].removeprefix(res["recipient"] + " · ")
    return f"""<article id="{r['page'].split('#')[1]}">
<div class="row"><span class="tag {state}">{STATES[state]} · {e(res['outcome'])}</span>
<span class="digest">{e(r['id'])}</span></div>
<p class="lede">{e(res['finding'])}</p>
<div class="plain-language">{explain.sections(explain.trial(r))}</div>
{experiment}
<div class="check"><div><h2>Why it happens</h2><p>{e(res['why'])}</p></div>
<div class="boundary"><h2>Where it breaks</h2><p>{e(res['boundary'])}</p></div></div>
<details><summary>How the maths works</summary><p>{e(res['maths'])}</p>{notes}</details>
<details><summary>Evidence and reproduction</summary>
<p>These controls show recorded observations. Replay with Python 3.12 in the original ATHENA workspace.</p>
<code>python3 -m athena replay {e(quote(r['id']))}</code>
<span class="digest">Lab revision {e(r['revision'] or 'unrecorded')}
Input identity · {source}
Engine SHA-256 {e(r['engine'])}
Evidence SHA-256 {e(r['digest'])}</span></details>
<details><summary>What could we test next?</summary>
<p><b>Candidate for {e(res['recipient'])}</b> · {e(transfer)}</p>
<p>Suggested cases in {e(r['lab'])} · {e(', '.join(map(str, res['next'])) or 'None')}</p>
{''.join(links)}</details></article>"""


def _question(rows, pages):
    if "experiment" in rows[0] and len(rows) <= 6:
        nav = ""
        if len(rows) > 1:
            links = "".join(f'<a href="#{r["page"].split("#")[1]}">Trial {e(str(r["case"]))}</a>' for r in rows)
            nav = f'<nav class="examples" hidden>{links}<a href="#all">Compare all</a></nav>'
        return nav + "".join(_trial(r, pages) for r in rows)
    options = "".join(f"""<option value="{r['page'].split('#')[1]}">Trial {e(str(r['case']))} · {STATES[r['review']]}
 · {e(r['result']['outcome'])}</option>""" for r in rows)
    return f"""<nav hidden><label>Explore {e(rows[0]['lab'])}<select id="trials">{options}
<option value="all">Compare all trials</option></select></label><button>Reset</button></nav>
{''.join(_trial(r, pages) for r in rows)}"""


EXAMPLE_NAV = """
const examples = document.querySelector(".examples");
if (examples) {
  const trials = document.querySelectorAll("article");
  function display(){
    const id = location.hash.slice(1);
    const active = id==="all" || [...trials].some(t=>t.id===id) ? id : trials[0].id;
    for (const t of trials) t.hidden = active!=="all" && t.id!==active;
    for (const a of examples.children) a.setAttribute("aria-current",String(a.hash==="#"+active));
  }
  examples.hidden = false;
  window.addEventListener("hashchange",()=>{display();window.scrollTo(0,0)});
  display();
}
"""
EXAMPLE_STYLE = """
.examples{margin:18px 0 10px;gap:8px}
.examples a{padding:9px 14px;border-radius:22px;border:1px solid var(--teal);font-size:14px;text-decoration:none}
.examples a:hover,.examples a[aria-current=true]{background:#123b3c;color:#fffefa}
"""

TRIAL_NAV = """
const select = document.getElementById("trials"), trials = document.querySelectorAll("article");
function show() {
  const target = location.hash.slice(1);
  select.value = [...select.options].some(o => o.value === target) ? target : select.options[0].value;
  for (const trial of trials) trial.hidden = select.value !== "all" && trial.id !== select.value;
}
"""
CASE_PICKER = """for (const trial of trials) {
  const picker = trial.querySelector("select"), cases = trial.querySelectorAll("section");
  picker.oninput = () => cases.forEach((c,i) => c.hidden = i !== picker.selectedIndex);
  trial.querySelector("button").onclick = () => {
    picker.selectedIndex = (picker.selectedIndex + 1) % cases.length;
    picker.oninput();
  };
  trial.querySelector("nav").hidden = false;
  picker.oninput();
}
"""
SHOW_TRIAL = """select.closest("nav").hidden = false;
document.documentElement.classList.add("interactive");
select.oninput = () => { history.replaceState(null, "", "#" + select.value); show(); };
document.querySelector("nav button").onclick = () => {
  for (const picker of document.querySelectorAll("select")) { picker.selectedIndex = 0; picker.oninput(); }
};
window.onhashchange = () => { show(); window.scrollTo(0, 0); };
show();
"""


def build(records: Iterable[dict], *, reviewed_only: bool = False, interactive=False) -> dict[str, bytes]:
    """One page per lab question. Only accepted records enter a reviewed edition."""
    # Stream from the ledger. Full measurement vectors remain there under the digest.
    rows, graphs = [], {}
    for record in records:
        if reviewed_only and record["review"] != "accepted":
            continue
        summary = {k: record[k] for k in FIELDS if k in record}
        result = record["result"]
        summary["result"] = {k: result[k] for k in RESULT_FIELDS if k in result}
        if interactive and (result.get("measurements") or record["lab"] == "METHODS"):
            from . import fieldwork, layout_graph, methods, playground, science
            if fieldwork.valid(record["lab"]):
                graphs[record["id"]] = (layout_graph, layout_graph.panel(record))
            elif record["lab"].removeprefix("INV-") in (*science.LABS, methods.LAB):
                graphs[record["id"]] = (playground, playground.panel(record))
        rows.append(summary)
    if any(r["review"] not in STATES for r in rows):
        raise ValueError("unknown review status")
    rows.sort(key=lambda r: (r["lab"], r["result"]["question"],
                             list(STATES).index(r["review"]), r["case"], r["id"]))
    groups, pages = defaultdict(list), {}
    for r in rows:
        key = (r["lab"], r["result"]["question"])
        if r["id"] in pages:
            raise ValueError("duplicate trial")
        r["page"] = pages[r["id"]] = page(*key, r["id"])
        groups[key].append(r)
    if reviewed_only:
        for r in rows:
            if r["parent"] not in pages:
                r["parent"] = None
            r["assigned"] = [i for i in r.get("assigned", []) if i in pages]
    register = dict(schema="athena-register/1", reviewed_only=reviewed_only, records=rows)
    css = STYLE.read_text(encoding="utf8")
    edition = "Accepted findings" if reviewed_only else "Internal review"
    files = {"register.json": (json.dumps(register, ensure_ascii=False, allow_nan=False,
                                          sort_keys=True, separators=(",", ":")) + "\n").encode(),
             "index.html": _page("Discovery library", _index(groups, rows), SEARCH, css, edition)}
    for (_, question), trials in groups.items():
        name = trials[0]["page"].split("#")[0]
        # Add graphs only after serializing the portable register. Prior reviewed
        # editions and their evidence hashes must round-trip byte for byte.
        script, styles = TRIAL_NAV + CASE_PICKER + SHOW_TRIAL, css
        if all(row["id"] in graphs for row in trials):
            widget = graphs[trials[0]["id"]][0]
            for row in trials:
                row["experiment"] = graphs[row["id"]][1]
            if len(trials) <= 6:
                script = EXAMPLE_NAV + widget.SCRIPT
                styles += EXAMPLE_STYLE
            else:
                script = TRIAL_NAV + SHOW_TRIAL + widget.SCRIPT
            styles += widget.CSS
        files[name] = _page(question, _question(trials, pages), script, styles, edition)
    return files
