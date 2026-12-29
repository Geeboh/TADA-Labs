"""Turn an observed disagreement or diminishing returns into a bounded assignment."""
import time

from . import research
from .science import COUNT


def _signal(db, propose, lab, case, source, reason):
    target = propose(db, lab, case, source, reason, 6)
    if target:
        db.execute("INSERT INTO signals VALUES(?,?,?,?,?)", (lab, reason, source, target, time.time()))
        return True
    return False


def reconsider(db, propose, identity, lab, case):
    if case < COUNT:
        return
    # Compare like protocols, including failed hypotheses, across different predictors.
    pair = db.execute("""SELECT b.lab,b.id FROM trials a JOIN trials b ON b.number=a.number
        WHERE a.id=? AND b.state='done' AND b.review!='rejected'
        AND b.lab NOT GLOB 'FIELD-*'
        AND (a.lab LIKE 'INV-%')=(b.lab LIKE 'INV-%')
        AND json_extract(a.result,'$.outcome')!=json_extract(b.result,'$.outcome')
        ORDER BY b.id LIMIT 1""", (identity,)).fetchone()
    width, step = research.dimensions(case)
    if pair:
        reason = (f"Outcome differs between {identity} and {pair['id']}. "
                  "Hold tile size fixed and test both predictors at a nearby step.")
        for change in (1, -1, 2, -2, 4, -4):
            if not 0 <= step + change <= 127:
                continue
            target = research.sweep(width, step + change)
            if db.execute("SELECT 1 FROM trials WHERE number=? AND lab IN (?,?)",
                          (target, lab, pair["lab"])).fetchone():
                continue
            _signal(db, propose, lab, target, identity, reason)
            _signal(db, propose, pair["lab"], target, pair["id"], reason)
            break
    # Compare disjoint windows on a fixed cadence. Timing triggers a diagnostic
    # probe only. These are concurrent wall times and cannot prove a slowdown.
    source=db.execute("SELECT finished FROM trials WHERE id=?",(identity,)).fetchone()[0]
    # A row comparison seeks directly into the completed(lab,finished,id)
    # index. The cutoff excludes NULL times, so use its native DESC null
    # ordering and avoid parsing every previous trial's JSON before LIMIT.
    cutoff=" AND (finished,id)<=(?,?)"
    count = db.execute("SELECT count(*) FROM trials WHERE lab=? AND state='done'"+cutoff,
                       (lab,source,identity)).fetchone()[0]
    if count < 16 or count % 8:
        return
    recent = db.execute("""SELECT (finished-started)*allocated AS cost,
        json_extract(result,'$.question'),json_extract(result,'$.outcome')
        FROM trials WHERE lab=? AND state='done' AND review!='rejected'
        """+cutoff+" ORDER BY finished DESC NULLS FIRST,id DESC LIMIT 16", (lab,source,identity)).fetchall()
    if len(recent) != 16 or any(x[0] is None or x[0] <= 0 for x in recent):
        return

    def per_pair(rows):
        return sum(x[0] for x in rows) / len({(x[1], x[2]) for x in rows})

    new, old = per_pair(recent[:8]), per_pair(recent[8:])
    if new > 1.25 * old:
        candidates=[research.sweep(smaller,step) for smaller in range(width-1,1,-1)]
        existing={n for n, in db.execute("SELECT number FROM trials WHERE lab=? AND number IN ("+
            ",".join("?" for _ in candidates)+")",(lab,*candidates))} if candidates else set()
        for smaller in range(width-1, 1, -1):
            if research.sweep(smaller,step) in existing:
                continue
            reason = (f"Reserved slot-seconds per distinct question/outcome rose from {old:.3g} "
                      f"to {new:.3g} across two sets of eight. Probe the same step on a smaller tile.")
            if _signal(db, propose, lab, research.sweep(smaller, step), identity, reason):
                break
