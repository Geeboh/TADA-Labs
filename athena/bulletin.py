"""Public ATHENA activity. Only aggregate counts cross the ledger boundary."""
from datetime import datetime, timedelta

from . import fieldwork, methods
from .documentation import STYLE

# Only these programmes are public. Never use database text as a label.
LABS = {
    "LAB-001": "Terrain prediction",
    "FRA-01": "Rotating byte prediction",
    "LAB-003": "Cross-band prediction",
    "INV-LAB-001": "Row alignment in terrain",
    "INV-FRA-01": "Row alignment in byte sequences",
    "INV-LAB-003": "Row alignment across bands",
    "METHODS": "New predictors and stress tests",
    **{lab: fieldwork.spec(lab)["name"] for lab in fieldwork.PAIRS},
}
STATES = {"done": "Completed", "running": "In progress", "queued": "Queued", "failed": "Failed"}


def snapshot(db) -> dict:
    """Take one consistent read. A retry counts only in its current trial state."""
    totals = dict.fromkeys(STATES, 0)
    labs = {}
    searches = dict(admitted=0, declined=0, trials=0)
    rows = db.execute("""
        SELECT lab, state, count(*),
            count(*) FILTER (WHERE lab='METHODS' AND state='done'
                             AND json_extract(result,'$.decision')='admitted'),
            count(*) FILTER (WHERE lab='METHODS' AND state='done'
                             AND json_extract(result,'$.decision')='declined'),
            count(*) FILTER (WHERE lab!='METHODS' AND state='done' AND number>?)
        FROM trials GROUP BY lab, state""", (methods.OFFSET,))
    for lab, state, n, admitted, declined, trials in rows:
        if lab not in LABS or state not in STATES:
            continue
        totals[state] += n
        labs.setdefault(lab, dict.fromkeys(STATES, 0))[state] = n
        searches["admitted"] += admitted
        searches["declined"] += declined
        searches["trials"] += trials
    return dict(totals, labs=labs, methods=searches)


def _count(value):
    if type(value) is not int or value < 0:
        raise ValueError("expected a non-negative trial count")
    return f"{value:,}"


def render(stats: dict, updated: str, reviewed: int, preliminary: int = 0, studies: int = 0) -> bytes:
    """Render a standalone snapshot alongside the separately reviewed edition."""
    stamp = datetime.fromisoformat(updated)
    if stamp.utcoffset() != timedelta(0):
        raise ValueError("expected a UTC snapshot time")
    iso = stamp.isoformat().replace("+00:00", "Z")
    metrics = "".join(f'<div><strong>{_count(stats[k])}</strong><small>{name}</small></div>'
                      for k, name in STATES.items())
    columns = "".join(f'<th scope="col">{name}</th>' for name in STATES.values())
    rows = []
    for lab, title in LABS.items():
        if lab in stats["labs"]:
            cells = "".join(f'<td>{_count(stats["labs"][lab][k])}</td>' for k in STATES)
            rows.append(f'<tr><th scope="row">{lab}<span>{title}</span></th>{cells}</tr>')
    searches = stats["methods"]
    return f"""<!doctype html>
<html lang="en"><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>ATHENA activity · TADA Labs</title><style>{STYLE.read_text(encoding='utf8')}
table{{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}}
th,td{{text-align:right;padding:9px 2px;border-bottom:1px solid var(--line)}}
th:first-child{{text-align:left}}th span{{display:block;font-weight:400;color:var(--soft)}}
@media(max-width:560px){{table{{font-size:13px}}th span{{display:none}}}}
</style>
<main><header><a class="brand" href="../index.html"><span class="logo" aria-hidden="true">{'<i></i>'*8}</span>
TADA Labs / Discovery library</a><a href="reviewed/index.html">Reviewed trials →</a></header>
<h1>ATHENA activity</h1>
<p class="lede">ATHENA tests how small changes to synthetic data affect the space needed
to store it exactly. The <a href="../research.html">FRA-01 research index</a>
covers the separate byte atlas and fringe lab.</p>
<section class="play" aria-label="Trial counts">
<div class="tag">Snapshot · <time datetime="{iso}">{stamp:%Y-%m-%d · %H:%M:%S UTC}</time></div>
<div class="metrics">{metrics}</div>
<p>Each trial counts once. Work shown in progress may have finished since this snapshot.
Counts change when a new snapshot is published.</p></section>
<section><h2>Preliminary findings</h2>
<p>Explore results as experiments finish. These synthetic examples have been replayed
and are awaiting independent review. Each comparison shows the exact cases tested.</p>
<p><a href="preliminary/index.html">Explore {_count(preliminary)} preliminary {'finding' if preliminary == 1 else 'findings'} →</a></p>
<p><a href="studies/index.html">Explore {_count(studies)} preliminary structural studies →</a></p>
<p>These separately labelled studies compare reversible representations and are not accepted trials.</p>
</section>
<div class="check"><section><h2>Reviewed trials</h2>
<p>Completed trials include work awaiting review. The reviewed edition contains only
accepted interpretations, including negative results.</p>
<p><a href="reviewed/index.html">Explore {_count(reviewed)} reviewed {'trial' if reviewed == 1 else 'trials'} →</a></p>
</section><section class="boundary"><h2>Methods lab</h2>
<p>ATHENA pairs new predictors with stress tests. Other labs try the selected pairs on fresh synthetic data.</p>
<p><b>{_count(searches['admitted'])}</b> admitted · <b>{_count(searches['declined'])}</b> declined<br>
<b>{_count(searches['trials'])}</b> follow-up {'trial' if searches['trials'] == 1 else 'trials'} completed</p>
</section></div>
<section><h2 id="labs">Trials by lab</h2>
<table aria-labelledby="labs"><thead><tr><th scope="col">Lab</th>{columns}</tr></thead>
<tbody>{''.join(rows)}</tbody></table></section>
<footer><p>A failed trial records a problem running the experiment. A completed trial
can disprove a prediction. These synthetic tests cannot establish performance on real data.</p>
<a href="activity.json" download>Download this snapshot (JSON)</a>
<a href="../index.html">Back to the discovery library</a></footer></main></html>
""".encode()
