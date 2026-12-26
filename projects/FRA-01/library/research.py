"""Compile public summaries of the two approved registers, never the private campaign."""
from collections import Counter
from datetime import date
from html import escape
import json
import re
from string import ascii_uppercase

from .render import start

STATUSES = {"tested": "Tested", "underway": "Underway", "todo": "To do"}
PROJECTS = {"FRA-01": ("FRA-01", ascii_uppercase),
            "LAB-F01": ("F01-", [*ascii_uppercase, *("A"+c for c in ascii_uppercase[:22])])}


def register(project, source):
    prefix, suffixes = PROJECTS[project]
    expected = {prefix+s for s in suffixes}
    seen = set()
    for line in source.splitlines():
        if not re.match(r"^\| "+prefix+r"[A-Z]", line):
            continue
        key, title, description = (v.strip() for v in line.strip("|").split("|"))
        if key in seen or key not in expected or not title:
            raise ValueError(f"unexpected {project} ID {key}")
        seen.add(key)
        # Public labels and short evidence summaries only. No Markdown links or HTML.
        description = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", description.replace("**",""))
        level, _, summary = description.partition(". ")
        if level not in ("Measured", "Pilot", "Open") or not summary:
            raise ValueError(f"unrecognised evidence for {key}")
        yield dict(id=key, project=project, title=title, level=level, summary=summary)
    if seen != expected:
        raise ValueError(f"incomplete {project} register")


def compile_index(programmes, settings, book):
    when = date.fromisoformat(settings["as_of"])
    active, notes, related = (settings[k] for k in ("underway", "notes", "related"))
    records = [r for project in PROJECTS for r in register(project, programmes[project])]
    entries = {r["id"]:r for r in records}
    if not isinstance(active, dict) or (active.keys() | notes.keys()) - entries.keys():
        raise ValueError("unknown research direction")
    if related.keys() - book.keys():
        raise ValueError("unresolved discovery link")
    for row in records:
        key = row["id"]
        task = active.get(key, "")
        if key in active and (not isinstance(task, str) or not task.strip()):
            raise ValueError("underway needs a confirmed current activity")
        status = "underway" if task else "todo" if row["level"] == "Open" else "tested"
        row.update(status=status, activity=task, note=notes.get(key, ""), related=[])
    for slug, codes in related.items():
        ids = codes.split()
        if not ids or set(ids)-entries.keys() or len(ids) != len(set(ids)):
            raise ValueError(f"check related directions for {slug}")
        for key in ids:
            entries[key]["related"].append(slug)
    totals = Counter(r["status"] for r in records)
    return dict(schema="research-index/1", as_of=when.isoformat(),
                counts={key:totals[key] for key in STATUSES}, directions=records)


CSS = """
.jump{border-bottom:1px solid var(--line);padding:12px 0 17px;margin:-6px 0 18px}
.jump a{text-decoration:none;font-size:14px;font-weight:650}
.jump a:hover{text-decoration:underline}
.jump .totals{display:flex;gap:16px;flex-wrap:wrap}
.status{display:grid;grid-template-columns:repeat(3,1fr);gap:12px;margin:20px 0 14px}
.status a{padding:13px 18px;border-radius:10px;background:#fffefa;border:1px solid var(--line);text-decoration:none}
.status a strong{display:block;font:36px/1.1 Georgia,serif;color:inherit}
.status a:hover{border-color:var(--teal)}
.status a[aria-current=true]{background:#123b3c;color:#fff}
@media(max-width:540px){.status{gap:6px}.status a{font-size:14px;padding:10px 8px}.status a strong{font-size:29px}}
#entries{margin:8px 0 24px}
#entries details{padding:3px 0}
#entries summary{display:grid;grid-template-columns:90px 1fr auto;align-items:baseline;gap:12px;color:var(--ink);padding:13px 0;list-style:none}
#entries summary::-webkit-details-marker{display:none}
#entries summary:after{content:'+';grid-column:4;grid-row:1;color:var(--teal)}
#entries details[open] summary:after{content:'−'}
#entries .tag{letter-spacing:.025em}
#entries .stage{color:var(--soft);font-size:13px;font-weight:500}
#entries [data-stage=todo] .stage{color:var(--orange)}
#entries .detail{padding:2px 0 16px 102px}
#entries .detail a{display:block;margin:5px 0}
#entries .detail .tag{margin-top:14px}
#progress{color:var(--soft);margin:18px 0 10px}
#how{margin-top:14px;font-size:14px;color:var(--soft)}
@media(max-width:640px){
 #entries summary{grid-template-columns:auto 1fr auto;gap:4px 12px}
 #entries summary .name{grid-column:1/4;grid-row:2}
 #entries summary:after{grid-column:3}
 #entries .detail{padding-left:0}
}
"""


def item(row, book):
    badges = {"tested": "Tested · "+row["level"], "underway": "Underway", "todo": "To do"}
    detail = ""
    if row["activity"]:
        detail += f'<p><strong>Current work</strong> · {escape(row["activity"])}</p>'
    detail += f'<p>{escape(row["summary"])}</p>'
    if row["note"]:
        detail += f'<p>{escape(row["note"])}</p>'
    if row["related"]:
        detail += '<p class="tag">Related experiments</p>'
        for slug in row["related"]:
            detail += f'<a href="{slug}.html">{escape(book[slug])} →</a>'
    key = row["id"]
    return f"""<details id="{key}" data-stage="{row['status']}" data-project="{row['project']}" data-level="{row['level']}">
<summary><span class="tag">{key}</span><span class="name">{escape(row['title'])}</span>
<span class="stage">{badges[row['status']]}</span></summary>
<div class="detail">{detail}<a href="#{key}">Link to this direction</a></div></details>"""


SCRIPT = """
const controls=document.querySelector('form'), rows=[...document.querySelectorAll('#entries details')];
const tabs=[...document.querySelectorAll('.status a')], progress=document.getElementById('progress');
const field=id=>document.getElementById(id);
let stage='';
function apply(){
 const terms=field('query').value.toLowerCase().trim().split(/\\s+/);
 let n=0;
 for(const row of rows){
  row.hidden=!!((stage&&row.dataset.stage!==stage)
   ||(field('project').value&&row.dataset.project!==field('project').value)
   ||(field('level').value&&row.dataset.level!==field('level').value)
   ||!terms.every(t=>(row.dataset.project+' '+row.textContent).toLowerCase().includes(t)));
  if(!row.hidden)n++;
 }
 for(const tab of tabs) tab.setAttribute('aria-current',String(tab.hash.slice(1)===stage));
 progress.textContent=n?n+' of '+rows.length+' research directions':
  stage==='underway'&&!rows.some(x=>x.dataset.stage===stage)?
  'No experiments were listed as underway on the review date. Pilots appear under Tested.':
  'No matches. Clear the filters or try a different term.';
}
function navigate(){
 const key=location.hash.slice(1), entry=rows.find(x=>x.id===key);
 stage=tabs.some(x=>x.hash.slice(1)===key)?key:'';
 if(entry){controls.reset();entry.open=true}
 apply();
 if(entry)entry.scrollIntoView({block:'start'});
}
controls.oninput=apply;
controls.onsubmit=e=>e.preventDefault();
field('clear').onclick=()=>{controls.reset();stage='';if(location.hash)location.hash='';apply()};
window.onhashchange=navigate;window.onpageshow=navigate;
navigate();
"""


def attach(files, root):
    """Add navigation only to the FRA edition. Portable single-record builds stay independent."""
    catalog = json.loads(files["catalog.json"])
    catalog["research_index"] = "research.json"
    files["catalog.json"] = (json.dumps(catalog,ensure_ascii=False,sort_keys=True,indent=2)+"\n").encode()
    book = {r["slug"]:r["question"] for r in catalog["records"]}
    if "research" in book:
        raise ValueError("reserved research page name")
    programmes = {p:(root.parent/p/"ROADMAP.md").read_text(encoding="utf8") for p in PROJECTS}
    settings = json.loads((root/"library/research.json").read_bytes())
    index = compile_index(programmes, settings, book)
    rows = index["directions"]
    counts = index["counts"]
    levels = Counter(r["level"] for r in rows)
    day = date.fromisoformat(index["as_of"]).strftime("%d %B %Y")
    pills = "".join(f'<a href="research.html#{s}">{counts[s]} {label.lower()}</a>' for s,label in STATUSES.items())
    nav = f"""<nav class="row jump" aria-label="Research overview"><a href="research.html">Research index →</a>
<span class="totals">{pills}</span></nav>"""
    landing = files["index.html"].decode().replace("</style>", CSS+"</style>", 1)
    files["index.html"] = landing.replace('<form class="filters"', nav+'<form class="filters"', 1).encode()
    tabs = "".join(f'<a href="#{s}"><strong>{counts[s]}</strong>{label}</a>' for s,label in STATUSES.items())
    contents = "".join(item(r,book) for r in rows)
    page = start("Research index","FRA-01  /  LAB-F01",catalog["brand"]).replace("</style>", CSS+"</style>")
    page += f"""<nav class="row" style="margin-top:18px"><a href="index.html">← {len(book)} interactive discoveries</a>
<span class="tag">Reviewed {day}</span></nav>
<h1>Research index</h1>
<p class="lede">Explore {len(rows)} research directions across the byte atlas and the fringe lab.
Open a row to see what we tried, what remains open and which experiments you can play with.</p>
<nav class="status" aria-label="Filter by status">{tabs}</nav>
<form class="filters" role="search">
<label>Search the index<input type="search" id="query" placeholder="Try a question, an ID or a topic"></label>
<label>Programme<select id="project"><option value="">Both labs</option><option>FRA-01</option><option>LAB-F01</option></select></label>
<label>Evidence<select id="level"><option value="">All levels</option><option>Measured</option><option>Pilot</option><option>Open</option></select></label>
<button type="button" id="clear">Show all</button></form>
<p id="how">The registers record {levels['Measured']} measured results and {levels['Pilot']} limited pilots.
Tested includes negative results. Underway requires a confirmed activity at the review date.
To do covers open questions, even where a related example already exists.</p>
<noscript>All directions are listed below. Enable JavaScript to filter them.</noscript>
<p id="progress" role="status">{len(rows)} research directions</p>
<div id="entries">{contents}</div>
<footer><a href="index.html">← Discovery library</a><a href="research.json">Research index · JSON</a></footer>
</main><script>{SCRIPT}</script></html>
"""
    files["research.html"] = page.encode()
    files["research.json"] = (json.dumps(index,ensure_ascii=False,sort_keys=True,indent=2)+"\n").encode()
    return files
