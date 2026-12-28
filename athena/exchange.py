"""Open distinct fields from evidence and give every programme a shared discovery feed."""
import json
import time

from . import resilience
from . import fieldwork, interests, research as r, science, highlights, rules

SCHEMA = """
CREATE TABLE IF NOT EXISTS exchange_cursor(id INTEGER PRIMARY KEY, pos INTEGER);
INSERT OR IGNORE INTO exchange_cursor VALUES(1,0);
CREATE TABLE IF NOT EXISTS exchange_rotation(id INTEGER PRIMARY KEY, lab TEXT);
INSERT OR IGNORE INTO exchange_rotation VALUES(1,'');
CREATE TABLE IF NOT EXISTS field_labs(
    lab TEXT PRIMARY KEY REFERENCES labs(lab), runtime TEXT, opened REAL, reason TEXT);
CREATE TABLE IF NOT EXISTS field_leads(
    field TEXT, source TEXT REFERENCES trials(id), PRIMARY KEY(field, source));
CREATE TABLE IF NOT EXISTS observed(
    source TEXT PRIMARY KEY REFERENCES trials(id), sender TEXT, number INTEGER,
    question TEXT, outcome TEXT, finished REAL);
CREATE INDEX IF NOT EXISTS feed ON observed(finished DESC);
CREATE INDEX IF NOT EXISTS feed_sender ON observed(sender, finished DESC);
CREATE INDEX IF NOT EXISTS observed_case ON observed(number);
CREATE TABLE IF NOT EXISTS cross_checks(
    sender TEXT, recipient TEXT, question TEXT, outcome TEXT, source TEXT, target TEXT,
    PRIMARY KEY(sender, recipient, question, outcome));
"""


def check_runtime(db):
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='field_labs'").fetchone():
        if db.execute("SELECT 1 FROM field_labs WHERE runtime!=?", (fieldwork.engine(),)).fetchone():
            raise ValueError("restore the recorded field engine")


def observe(db, identity, result):
    # An existing design can supply a lead. Opening a field also requires distinct
    # experimental conditions and observations from independent programmes.
    inserted = db.execute("""INSERT OR IGNORE INTO observed
        SELECT id,lab,number,?,?,finished FROM trials WHERE id=? AND state='done'""",
        (result["question"], result["outcome"], identity)).rowcount
    if inserted:
        highlights.observe(db, identity, result)
    if inserted and science.COUNT <= result["case"] < science.COUNT + 63*128:
        for lab in fieldwork.candidates(result):
            db.execute("""INSERT OR IGNORE INTO field_leads SELECT ?,?
                    WHERE NOT EXISTS (SELECT 1 FROM labs WHERE lab=?)""", (lab, identity, lab))


def backfill(db):
    cursor = db.execute("SELECT pos FROM exchange_cursor WHERE id=1").fetchone()[0]
    latest = cursor
    for row in db.execute("""SELECT t.rowid AS pos,t.id,t.result,t.digest,t.lab,t.number FROM trials t
            LEFT JOIN observed o ON o.source=t.id WHERE t.rowid>? AND t.state='done' AND o.source IS NULL
            AND t.digest IS NOT NULL AND t.review!='rejected' ORDER BY t.rowid LIMIT 64""", (cursor,)).fetchall():
        latest = row["pos"]
        result = json.loads(row["result"])
        if (r.digest(result) == row["digest"] and result.get("lab") == row["lab"]
                and result.get("case") == row["number"]):
            observe(db, row["id"], result)
    if latest == cursor:
        latest = db.execute("SELECT coalesce(max(rowid),0) FROM trials").fetchone()[0]
    if latest > cursor:
        db.execute("UPDATE exchange_cursor SET pos=? WHERE id=1", (latest,))


def incoming(db, lab):
    """Every lab, including dormant ones, can consult verified summaries from any other."""
    rows = db.execute("""SELECT t.id,t.lab,t.review,t.number,t.result,t.digest FROM labs l
        JOIN trials t ON t.id=(SELECT o.source FROM observed o JOIN trials s ON s.id=o.source
            WHERE o.sender=l.lab AND s.review!='rejected' AND s.state='done'
            ORDER BY o.finished DESC LIMIT 1)
        WHERE l.lab!=? ORDER BY t.finished DESC""", (lab,))
    selected = {}
    for row in rows:
        item = json.loads(row["result"])
        if (r.digest(item) != row["digest"] or item.get("lab") != row["lab"]
                or item.get("case") != row["number"]):
            continue
        selected[row["lab"]] = dict(id=row["id"], lab=row["lab"], review=row["review"],
                                     finding=item["finding"][:400], boundary=item["boundary"][:400])
    return list(selected.values())


def _open(db, flags):
    from . import ledger
    options = []
    for field, in db.execute("""SELECT DISTINCT field FROM field_leads
            WHERE field NOT IN (SELECT lab FROM labs) ORDER BY field"""):
        # Multiple derived investigations of one predictor do not count as independent.
        rows = db.execute("""SELECT t.id,t.number,t.lab FROM field_leads l JOIN trials t ON l.source=t.id
                WHERE l.field=? AND t.state='done' AND t.review!='rejected'
                ORDER BY t.review='accepted' DESC,t.finished DESC,t.id LIMIT 64""", (field,)).fetchall()
        sources = {"layout" if fieldwork.valid(row["lab"]) else row["lab"].removeprefix("INV-")
                   for row in rows}
        cases = {row["number"] for row in rows}
        spec = fieldwork.spec(field)
        boost = interests.match(flags, field, spec["name"], spec["programme"])
        if len(sources) < 2 or len(cases) < 2 or len(rows) < (3 if boost else 4):
            continue
        options.append((boost, len(sources), len(cases), field, rows))
    if not options:
        return
    boost, sources, cases, lab, rows = max(options)
    reason = f"New layout question from {sources} programmes across {cases} conditions. Interest +{boost}."
    db.execute("INSERT INTO labs(lab,cap,enabled) VALUES(?,4,1)", (lab,))
    db.execute("INSERT INTO field_labs VALUES(?,?,?,?)", (lab, fieldwork.engine(), time.time(), reason))
    first = rows[0]
    second = next(row for row in rows if row["number"] != first["number"])
    for row in (first, second):
        ledger.propose(db, lab, row["number"], row["id"], reason, 9)
    ledger.event(db, f"Opened {lab} · {reason}")
    return lab


def _candidate(db, recipient):
    # Only route compatible experiments. Other findings stay available in briefs.
    # One replication per originating programme/question/outcome and destination.
    return db.execute("""SELECT o.* FROM observed o JOIN trials t ON t.id=o.source
        WHERE o.sender!=? AND t.review!='rejected' AND t.state='done'
        AND o.number>=? AND o.number<? AND NOT EXISTS (
            SELECT 1 FROM cross_checks c WHERE c.sender=o.sender AND c.recipient=?
            AND c.question=o.question AND c.outcome=o.outcome)
        AND NOT EXISTS (SELECT 1 FROM trials x WHERE x.lab=? AND x.number=o.number)
        ORDER BY o.finished DESC LIMIT 1""",
        (recipient, science.COUNT, science.COUNT + 63*128, recipient, recipient)).fetchone()
 

def _transfer(db, recipient, rows):
    from . import ledger
    # Recheck mutable source and destination state after the read-only scan.
    if not rows:
        return
    if not db.execute("""SELECT 1 FROM labs, director WHERE lab=? AND enabled AND NOT paused
                         AND blocked='' AND mode='running'""",(recipient,)).fetchone():
        return
    if not db.execute("SELECT 1 FROM trials WHERE id=? AND state='done' AND review!='rejected'",
                      (rows["source"],)).fetchone():
        return
    if db.execute("SELECT 1 FROM cross_checks WHERE sender=? AND recipient=? AND question=? AND outcome=?",
                  (rows["sender"],recipient,rows["question"],rows["outcome"])).fetchone():
        return
    reason = f"Check {rows['source']} under the local protocol. Source outcome was {rows['outcome']}."
    target = ledger.propose(db, recipient, rows["number"], rows["source"], reason, 5)
    if target:
        db.execute("INSERT INTO cross_checks VALUES(?,?,?,?,?,?)",
                   (rows["sender"], recipient, rows["question"], rows["outcome"], rows["source"], target))
        db.execute("INSERT OR IGNORE INTO signals VALUES(?,?,?,?,?)",
                   (recipient, reason, rows["source"], target, time.time()))


@resilience.transaction
def advance(db, *, limit=None):
    """One new field per pass. Keep setup independent from active assignments."""
    with db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT mode FROM director").fetchone()[0] != "running":
            return
        backfill(db)
        rules.backfill(db)
        opened = _open(db, interests.flags(db))
    # Historical search can be expensive. Never hold SQLite's writer lock
    # across the per-lab anti-joins. Recheck eligibility inside each short write.
    recipients=[row[0] for row in db.execute("""SELECT lab FROM labs WHERE enabled AND NOT paused AND blocked=''
                AND lab!='METHODS' ORDER BY lab""")]
    if limit is not None:
        last=db.execute("SELECT lab FROM exchange_rotation WHERE id=1").fetchone()[0]
        recipients=([lab for lab in recipients if lab>last]+[lab for lab in recipients if lab<=last])[:limit]
    for lab in recipients:
        if lab != opened:
            candidate=_candidate(db,lab)
            if candidate:
                with db:
                    db.execute("BEGIN IMMEDIATE")
                    _transfer(db,lab,candidate)
        if limit is not None:
            with db:
                db.execute("UPDATE exchange_rotation SET lab=? WHERE id=1",(lab,))
    return opened


def report(db):
    return dict(fields=[dict(r) for r in db.execute(
        "SELECT lab,opened,reason FROM field_labs ORDER BY opened DESC")],
        checks=db.execute("SELECT count(*) FROM cross_checks").fetchone()[0],
        completed=db.execute("""SELECT count(*) FROM cross_checks c JOIN trials t ON c.target=t.id
                                WHERE t.state='done'""").fetchone()[0])
