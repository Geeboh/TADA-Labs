"""STD-BDL-01 portable renderer. Only reviewed Python adapters may supply code."""
from argparse import ArgumentParser
from hashlib import sha256
from html import escape as e
import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

STYLE = Path(__file__).with_name("style.css")
FIELDS = "slug question answer result finding why boundary maths transfer related evidence project topic".split()
LABEL = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
POLICY = """<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">"""


def js(data):
    return json.dumps(data, allow_nan=False, separators=(",", ":")).replace("<", "\\u003c")


def start(title, group, brand):
    return f"""<!doctype html>
<html lang="en"><meta charset="utf-8">{POLICY}
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{e(title)} · {e(brand)}</title>
<style>{STYLE.read_text(encoding="utf8")}</style>
<main><header><a class="brand" href="index.html"><span class="logo" aria-hidden="true">{'<i></i>'*8}</span>{e(brand)}</a>
<span class="tag">{e(group)}</span></header>"""


def trail(row, book, sources):
    citations = []
    for key in row["evidence"]:
        src = sources[key]
        citations.append(f"""<span class="digest">{e(src['name'])} · Evidence revision {e(src['revision'])}
SHA-256 {e(src['sha256'])}</span><code>{e(src['replay'])}</code>""")
    links = "".join(f'<a href="{k}.html">{e(book[k]["question"])} →</a>' for k in row["related"])
    return f"""<details><summary>Evidence and reproduction</summary>
<p>Figures come from the recorded experiment. Exploring a case here does not rerun the benchmark.</p>
{''.join(citations)}</details>
<details><summary>Where could we try this next?</summary><p>{e(row['transfer'])}</p></details>
<footer><div class="tag">Related discoveries</div>{links}<a href="index.html">← All discoveries</a></footer>"""


def note(row, book, sources, brand):
    ending = trail(row, book, sources)
    if "original" in row:
        return (row["original"].replace('<meta charset="utf-8">', '<meta charset="utf-8">'+POLICY, 1)
                .replace("</style>", ".digest,code{display:block;white-space:pre-wrap;overflow-wrap:anywhere;"
                         "font:13px/1.6 var(--mono)}footer a{display:block;margin:6px 0}</style>", 1)
                .replace("<h1>", '<p style="margin-top:16px"><a href="index.html">← All discoveries</a></p><h1>', 1)
                .replace("</main>", ending+"</main>", 1))
    return start(row["question"], row["project"]+"  /  "+row["topic"], brand)+f"""
<h1>{e(row["question"])}</h1>
<p class="lede">{e(row["answer"])}</p>
<noscript>Enable JavaScript to try the controls. The recorded finding and its limits are below.</noscript>
<div class="play" id="play"><div class="tag">Try it</div>{row["play"]}</div>
<div class="check">
<div><div class="tag {row['result']}">Measured · {row['result']}</div>
<p class="finding">{e(row['finding'])}</p><p>{e(row["why"])}</p></div>
<div class="boundary"><div class="tag">Where it breaks</div><p style="margin-top:10px">{e(row["boundary"])}</p></div>
</div>
<details><summary>How the maths works</summary><p>{e(row["maths"])}</p></details>
{ending}</main>
<script>(()=>{{"use strict";
const $=id=>document.getElementById(id),root=$("play");
{row["script"]}
}})();</script></html>
"""


def index(rows, brand):
    cards = []
    for r in rows:
        cards.append(f"""<a class="card" href="{r['slug']}.html" data-outcome="{r['result']}"
 data-topic="{e(r['topic'])}" data-keywords="{e(' '.join(r[k] for k in ('project','transfer','boundary','finding','slug')))}">
<div class="row"><span class="tag">{e(r['topic'])}</span><span class="tag {r['result']}">{r['result']}</span></div>
<h2>{e(r['question'])}</h2><p>{e(r['answer'])}</p>
<span class="open">Try it →</span></a>""")

    def choices(k):
        return "".join(f"<option>{e(v)}</option>" for v in sorted({r[k] for r in rows}))

    return start("Discovery library", "Bounded discoveries", brand)+f"""
<h1>Discovery library</h1>
<p class="lede">Pick a question. Change the inputs and find the case where the answer changes.
Every experiment works offline.</p>
<form class="filters" role="search">
<label>Search discoveries<input type="search" id="search" placeholder="Try a question or a project name"></label>
<label>Topic<select id="topic"><option value="">All topics</option>{choices('topic')}</select></label>
<label>Finding<select id="outcome"><option value="">All findings</option>{choices('result')}</select></label>
<button type="reset">Clear</button></form>
<p role="status" id="library-count">{len(rows)} discoveries</p>
<div class="shelf">{''.join(cards)}</div>
<footer><p>Each result holds within the conditions on its page. Follow a related question to see how a different goal changes the answer.</p></footer></main>
<script>
const form=document.querySelector("form"), cards=[...document.querySelectorAll(".card")];
function filter(){{
  const terms=form.querySelector("input").value.toLowerCase().trim().split(/\\s+/);
  const [topic,outcome]=[...form.querySelectorAll("select")].map(x=>x.value);
  let shown=0;
  for(const card of cards){{
    const text=(card.textContent+" "+card.dataset.keywords).toLowerCase();
    card.hidden=!!((topic&&card.dataset.topic!==topic)||(outcome&&card.dataset.outcome!==outcome)||!terms.every(t=>text.includes(t)));
    if(!card.hidden)shown++;
  }}
  document.getElementById("library-count").textContent=shown?shown+" of "+cards.length+" discoveries":"0 matches. Clear a filter or try another word.";
}}
form.onsubmit=event=>event.preventDefault();
form.oninput=filter;
form.onreset=()=>setTimeout(filter,0);
window.onpageshow=filter;
</script></html>
"""


def text(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("expected non-empty text")
    return value


def render(rows, sources, brand):
    """Return a deterministic file map. No network, clock or machine paths."""
    book = {}
    if not rows:
        raise ValueError("empty library")
    for row in rows:
        for k in FIELDS:
            if k not in ("related", "evidence"):
                text(row[k])
        k = row["slug"]
        if not LABEL.fullmatch(k) or k in book or k == "index":
            raise ValueError("invalid or duplicate discovery ID")
        if row["result"] not in ("Negative", "Positive", "Mixed", "Inconclusive"):
            raise ValueError("unknown outcome")
        for key in ("related", "evidence"):
            values = row[key]
            if not isinstance(values, list) or len(set(values)) != len(values):
                raise ValueError("expected distinct references")
        if not row["evidence"] or set(row["evidence"])-sources.keys():
            raise ValueError("unresolved evidence")
        book[k] = row
    if any(k in r["related"] or set(r["related"])-book.keys() for k, r in book.items()):
        raise ValueError("unresolved relationship")
    files = {key+".html": note(row, book, sources, brand) for key, row in book.items()}
    files["index.html"] = index(rows, brand)
    catalog = {"schema": "bounded-library/1", "brand": brand, "sources": sources,
               "records": [{k: row[k] for k in FIELDS} for row in rows]}
    files["catalog.json"] = json.dumps(catalog, ensure_ascii=False, sort_keys=True, indent=2)+"\n"
    return {k: v.encode() for k, v in files.items()}


def trials(row, cases):
    """Data-only playground. All strings are treated as plain text, including labels."""
    if not isinstance(cases, list) or len(cases) < 2:
        raise ValueError("include a control and a contrasting case")
    if len({text(c["label"]) for c in cases}) != len(cases):
        raise ValueError("duplicate case")
    keys = ("before", "after", "interpretation")
    values = [[text(c[k]) for k in keys] for c in cases]
    options = "".join(f'<option value="{i}">{e(c["label"])}</option>' for i,c in enumerate(cases))
    return dict(row, play=f"""
<label>Choose a recorded case<select id="trial">{options}</select></label>
<div aria-live="polite"><div class="metrics"><div><strong id="before"></strong><small>Before</small></div>
<div><strong id="after"></strong><small>After</small></div></div><p id="meaning"></p></div>
<button id="contrast">Try another case</button>""", script=f"""
const cases={js(values)}, select=$("trial");
function show(){{const [a,b,c]=cases[+select.value];$("before").textContent=a;$("after").textContent=b;$("meaning").textContent=c}}
select.oninput=show;$("contrast").onclick=()=>{{select.selectedIndex=(select.selectedIndex+1)%cases.length;show()}};
show();""")


def load_records(folder, rows, sources):
    """Discover evidence bundles. Their JSON can never select Python, files or JS."""
    if not folder.is_dir() or folder.is_symlink():
        raise ValueError("expected an existing record directory")
    for path in sorted(folder.glob("*.json")):
        if path.is_symlink() or not path.is_file():
            raise ValueError("expected a regular record")
        raw = path.read_bytes()
        item = json.loads(raw)
        if item["schema"] != "bounded-discovery/1":
            raise ValueError("unknown record schema")
        allowed = (set(FIELDS)-{"evidence"}) | {"schema","revision","replay","cases"}
        if set(item) != allowed:
            raise ValueError("unexpected or missing record field")
        record = {k: item[k] for k in FIELDS if k != "evidence"}
        key = "record-"+record["slug"]
        if key in sources or path.stem != record["slug"]:
            raise ValueError("ambiguous record identity")
        sources[key] = dict(name=path.name, revision=text(item["revision"]),
                            sha256=sha256(raw).hexdigest(), replay=text(item["replay"]))
        rows.append(trials(dict(record, evidence=[key]), item["cases"]))


def write(files, dest, check=False):
    """Only write to a dedicated flat output directory. Leave unknown files intact."""
    if any(p.is_symlink() for p in (dest, *dest.parents)):
        raise ValueError("refuse linked output")
    if not check:
        dest.mkdir(exist_ok=True)
    present = {p.name for p in dest.iterdir()}
    extra = present - files.keys()
    if extra:
        raise ValueError(f"unexpected output, inspect before removing {sorted(extra)}")
    # Complete all ownership and path checks before replacing even the first page.
    for name in present:
        target = dest/name
        if target.is_symlink() or (target.exists() and not target.is_file()):
            raise ValueError("unsafe output")
    if present and not check:
        if "catalog.json" not in present:
            raise ValueError("refuse to overwrite unowned files")
        old = json.loads((dest/"catalog.json").read_bytes())
        if old.get("schema") != "bounded-library/1":
            raise ValueError("unrecognised library")
        owned = {"index.html", "catalog.json", *(r["slug"]+".html" for r in old["records"])}
        if old.get("research_index") == "research.json":
            owned.update(("research.json", "research.html"))
        if present - owned:
            raise ValueError("unowned files in output")
    for name, content in files.items():
        target = dest/name
        if check:
            if not target.exists() or target.read_bytes() != content:
                raise ValueError(f"missing or stale discovery file {name}")
        else:
            with NamedTemporaryFile(dir=dest, delete=False) as fp:
                fp.write(content)
            Path(fp.name).replace(target)


if __name__ == "__main__":
    parser = ArgumentParser(description="Build a portable library of reviewed JSON records")
    parser.add_argument("records", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--brand", default="Discovery library")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    rows, sources = [], {}
    load_records(args.records, rows, sources)
    write(render(rows, sources, args.brand), args.output, args.check)
