"""Read a page of local evidence without materializing a full trial edition."""
import json
import re
from urllib.parse import parse_qsl

from . import ledger, research

PAGE_SIZE = 25


def _query(query):
    if len(query) > 2048:
        raise ValueError("Query too long")
    pairs = parse_qsl(query, keep_blank_values=True, strict_parsing=True,
                      errors="strict", max_num_fields=4)
    params = dict(pairs)
    if len(params) != len(pairs) or params.keys() - {"q", "lab", "review", "page"}:
        raise ValueError("Unknown or repeated filter")
    if any(not v.isprintable() or len(v) > 160 for v in params.values()):
        raise ValueError("Invalid search")
    page = params.get("page", "1")
    if not re.fullmatch("[1-9][0-9]{0,8}", page):
        raise ValueError("Invalid page number")
    if params.get("review", "") not in ("", "accepted", "pending", "rejected"):
        raise ValueError("Invalid review filter")
    return params.get("q", "").strip(), params.get("lab"), params.get("review"), int(page)


def _summary(row):
    trial = dict(row)
    result = json.loads(trial.pop("result"))
    if (research.digest(result) != trial["digest"] or result.get("lab") != trial["lab"]
            or result.get("case") != trial["number"]):
        raise ValueError("Trial evidence mismatch")
    for field in ("question", "finding", "outcome", "boundary", "why"):
        trial[field] = result.get(field, "")
    return trial


def trial(db, identity):
    """Load one completed record. The ledger verifies its digest, lab and case."""
    from . import discoveries
    record = next(ledger.records(db, identity, shortlist=[identity]), None)
    if record is None:
        return None
    if identity != f"{record['lab']}-{record['case']:05d}":
        raise ValueError("Trial identifier mismatch")
    return discoveries.trial(record)


def report(db, query):
    """Caller opens a read snapshot. Project only public-facing fields of each match."""
    text, lab, review, page = _query(query)
    labs = [r[0] for r in db.execute("SELECT DISTINCT lab FROM trials WHERE state='done' ORDER BY lab")]
    source = "trials t"
    filters = ["t.state='done'"]
    args = []
    if lab:
        filters.append("t.lab=?")
        args.append(lab)
    if review:
        filters.append("t.review=?")
        args.append(review)
    if text:
        # Use the compact question index. A legacy trial may still be awaiting backfill.
        source += " LEFT JOIN observed o ON t.id=o.source"
        filters.append("""(instr(lower(t.id),lower(?)) OR instr(lower(t.lab),lower(?))
               OR instr(lower(coalesce(o.question,json_extract(t.result,'$.question'))),lower(?)))""")
        args.extend((text, text, text))
    matches = " FROM " + source + " WHERE " + " AND ".join(filters)
    count = db.execute("SELECT count(*)" + matches, args).fetchone()[0]
    pages = max(1, (count + PAGE_SIZE - 1) // PAGE_SIZE)
    page = min(page, pages)
    # Sort lightweight identifiers before touching any large measurement vectors.
    results = db.execute("""WITH selected AS MATERIALIZED (SELECT t.id""" + matches + """
            ORDER BY t.finished DESC,t.id DESC LIMIT ? OFFSET ?)
        SELECT t.id,t.lab,t.number,t.review,t.finished,t.digest,t.result
        FROM selected s JOIN trials t ON t.id=s.id ORDER BY t.finished DESC,t.id DESC""",
        (*args, PAGE_SIZE, (page-1)*PAGE_SIZE))
    return dict(count=count, page=page, pages=pages, page_size=PAGE_SIZE, labs=labs,
                results=[_summary(row) for row in results])
