"""Stream the discovery library in completion order, one searchable volume at a time."""
from collections import Counter, defaultdict
from html import escape
from io import BytesIO
from itertools import batched, chain, islice
import json
import re

from . import documentation as doc

LIMIT = 256
LINK = re.compile(rb'((?:href|data-page)=")(q-[0-9a-f]{20}\.html)')


def _name(volume, original):
    if volume == 1 and original != "index.html":
        return original
    return f"q-{doc._key(f'{volume}/{original}')}.html"


def page(lab, question, identity, ordinal, total):
    """Ordinal is the trial's one-based position in this edition, ordered by finished,id."""
    if not 1 <= ordinal <= total:
        raise ValueError("trial outside this edition")
    name, anchor = doc.page(lab, question, identity).split("#")
    return _name(1 + (ordinal - 1) // LIMIT, name) + "#" + anchor


def _compact(records, reviewed):
    for row in records:
        if not reviewed or row["review"] == "accepted":
            result = row["result"]
            yield row if reviewed else dict(row, result={k: result[k] for k in doc.RESULT_FIELDS if k in result})


def _index(groups, size, reviewed):
    cards = []
    for (lab, question), volumes in sorted(groups.items()):
        links = []
        for number, (url, counts) in volumes.items():
            labels = " · ".join(f"{v} {escape(k)}" for k, v in sorted(counts.items()))
            links.append(f'<p><a href="{url}">Volume {number}</a> · {labels}</p>')
        cards.append(f"""<section class="card"><span class="tag">{escape(lab)}</span>
<h2>{escape(question)}</h2>{''.join(links)}</section>""")
    volumes = " · ".join(f'<a href="{_name(i, "index.html")}">Volume {i}</a>'
                         for i in range(1, 2 + (size-1)//LIMIT))
    body = f"""<p class="lede">{size} trials across {len(groups)} questions.
Open a volume to search individual trials by identifier, review or outcome.</p>
<label hidden>Search questions, labs and outcomes<input type="search"></label>
<p id="library-count" role="status"></p><div class="shelf">{''.join(cards)}</div>
<details><summary>Browse all volumes</summary>{volumes}</details>"""
    script = """
const input = document.querySelector("input");
input.parentElement.hidden = false;
input.oninput = () => {
  const terms = input.value.trim().toLowerCase().split(/\\s+/);
  let count = 0;
  for (const card of document.querySelectorAll(".card")) {
    const text = card.textContent;
    card.hidden = !terms.every(t => text.toLowerCase().includes(t));
    if (!card.hidden) count++;
  }
  document.getElementById("library-count").textContent = "Matching questions · " + count;
};
window.onpageshow = input.oninput;
"""
    edition = "Accepted findings" if reviewed else "Internal review"
    css = doc.STYLE.read_text(encoding="utf8") + ".card a{color:inherit;font-weight:600}"
    return doc._page("Discovery library", body, script, css, edition)


def _encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")).encode()


def emit(records, reviewed=False):
    """Yield (relative name, bytes). Write the register and entry point last."""
    stream = _compact(records, reviewed)
    head = list(islice(stream, LIMIT + 1))
    if len(head) <= LIMIT:
        files = doc.build(head, reviewed_only=reviewed, interactive=reviewed)
        for name in sorted(files, key=lambda k: (k == "index.html", k == "register.json")):
            yield name, files[name]
        return

    # Keep only the encoded summary register, identities and per-volume counts across batches.
    register = BytesIO()
    header = dict(schema="athena-register/1", reviewed_only=reviewed, summary=True)
    register.write(_encode(header)[:-1] + b',"records":[')
    groups, seen = defaultdict(dict), set()
    stream = chain(head, stream)
    del head
    for volume, batch in enumerate(batched(stream, LIMIT), 1):
        files = doc.build(batch, reviewed_only=reviewed, interactive=reviewed)
        rows = json.loads(files.pop("register.json"))["records"]
        for row in rows:
            if row["id"] in seen:
                raise ValueError("duplicate trial")
            if seen:
                register.write(b",")
            seen.add(row["id"])
            name, anchor = row["page"].split("#")
            row["page"] = _name(volume, name) + "#" + anchor
            result = row["result"]
            group = groups[row["lab"], result["question"]]
            _, counts = group.setdefault(volume, (row["page"], Counter()))
            counts[result["outcome"]] += 1
            row["result"] = {k: result[k] for k in ("question", "finding", "outcome", "recipient",
                                                   "transfer", "next", "input_sha256") if k in result}
            for field in ("hypothesis", "test", "reason", "review_note"):
                row.pop(field, None)
            register.write(_encode(row))
        del rows
        index = _name(volume, "index.html")
        for name, data in files.items():
            # Rewrite generated links only. Scientific prose stays byte-for-byte intact.
            data = LINK.sub(lambda m: m[1] + _name(volume, m[2].decode()).encode(), data)
            label = (f"Volume {volume}" if name == "index.html" else
                     f'<a href="{index}">Search volume {volume}</a>')
            yield _name(volume, name), data.replace(b"<footer>", f"<footer>{label}".encode(), 1)
        del files, batch
    register.write(b"]}\n")
    yield "register.json", register.getvalue()
    yield "index.html", _index(groups, len(seen), reviewed)
