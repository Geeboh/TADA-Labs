"""Private register of qualified mathematical detectors and resumable evidence scans."""
import json
from pathlib import Path

from . import instrument
from . import resilience
from . import extractors, research, science, workspace

LAB = "EXTRACTION"
BATCH = 128
# A trial may have been queued before the scan began. Queue by *completion*
# rather than trial rowid. A replacement gets a fresh, never reused sequence.
SCHEMA = """
CREATE TABLE IF NOT EXISTS extraction_lab(
    id INTEGER PRIMARY KEY, revision TEXT, status TEXT);
CREATE TABLE IF NOT EXISTS extraction_sources(
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    trial TEXT UNIQUE NOT NULL REFERENCES trials(id) ON DELETE CASCADE,
    lab TEXT NOT NULL, number INTEGER NOT NULL, review TEXT);
CREATE TABLE IF NOT EXISTS extraction_rounds(
    generation INTEGER PRIMARY KEY, time REAL, last_seq INTEGER, revision TEXT, engine TEXT,
    decision TEXT, reason TEXT, tested INTEGER, sample TEXT, verdicts TEXT);
CREATE TABLE IF NOT EXISTS extraction_methods(
    id TEXT PRIMARY KEY, generation INTEGER NOT NULL REFERENCES extraction_rounds,
    recipe TEXT NOT NULL, pos INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS extraction_seeds(
    seq INTEGER REFERENCES extraction_sources ON DELETE CASCADE,
    method TEXT REFERENCES extraction_methods ON DELETE CASCADE, PRIMARY KEY(seq,method));
CREATE TABLE IF NOT EXISTS extraction_evidence(
    method TEXT REFERENCES extraction_methods ON DELETE CASCADE,
    seq INTEGER REFERENCES extraction_sources ON DELETE CASCADE,
    matches INTEGER NOT NULL, PRIMARY KEY(method,seq)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS extraction_by_source ON extraction_evidence(seq);
CREATE INDEX IF NOT EXISTS extraction_by_outcome ON extraction_evidence(method,matches,seq);
CREATE TRIGGER IF NOT EXISTS extraction_insert AFTER INSERT ON trials
WHEN NEW.state='done' AND NEW.id IS NOT NULL AND NEW.lab IS NOT NULL AND NEW.number IS NOT NULL
BEGIN INSERT INTO extraction_sources(trial,lab,number,review)
    VALUES (NEW.id,NEW.lab,NEW.number,NEW.review); END;
CREATE TRIGGER IF NOT EXISTS extraction_review AFTER UPDATE OF review ON trials
BEGIN UPDATE extraction_sources SET review=NEW.review WHERE trial=NEW.id; END;
CREATE TRIGGER IF NOT EXISTS extraction_change
AFTER UPDATE OF state,result,digest,number,lab,review ON trials
WHEN (OLD.state='done' OR NEW.state='done') AND
 (OLD.state IS NOT NEW.state OR OLD.result IS NOT NEW.result OR OLD.digest IS NOT NEW.digest
  OR OLD.number IS NOT NEW.number OR OLD.lab IS NOT NEW.lab
  OR (OLD.review='rejected') IS NOT (NEW.review='rejected'))
BEGIN
 DELETE FROM extraction_sources WHERE trial=OLD.id;
 INSERT INTO extraction_sources(trial,lab,number,review)
     SELECT NEW.id,NEW.lab,NEW.number,NEW.review WHERE NEW.state='done'
     AND NEW.id IS NOT NULL AND NEW.lab IS NOT NULL AND NEW.number IS NOT NULL;
END;
CREATE TRIGGER IF NOT EXISTS extraction_withdraw BEFORE DELETE ON extraction_sources
BEGIN
 UPDATE extraction_rounds SET decision='withdrawn',reason='Qualification evidence changed. Recheck on fresh data.'
    WHERE generation IN (SELECT generation FROM extraction_methods WHERE id IN
        (SELECT method FROM extraction_seeds WHERE seq=OLD.seq));
 DELETE FROM extraction_methods WHERE id IN (SELECT method FROM extraction_seeds WHERE seq=OLD.seq);
END;
"""


def initialize(db):
    if db.execute("""INSERT OR IGNORE INTO extraction_lab VALUES
                    (1,'','Waiting for measurements')""").rowcount:
        db.execute("""INSERT OR IGNORE INTO extraction_sources(trial,lab,number,review)
                      SELECT id,lab,number,review FROM trials WHERE state='done' ORDER BY rowid""")


@resilience.transaction
def check_engine(db):
    """When the interpreter changes, keep the audit and requalify from scratch."""
    with db:
        db.execute("BEGIN IMMEDIATE")
        changed = db.execute("""UPDATE extraction_rounds SET decision='withdrawn',
            reason='Extractor implementation changed. A new search is required.'
            WHERE decision='admitted' AND engine!=?""", (engine(),)).rowcount
        if changed:
            db.execute("""DELETE FROM extraction_methods WHERE generation IN
                       (SELECT generation FROM extraction_rounds WHERE decision='withdrawn')""")
        db.execute("UPDATE extraction_lab SET status='Waiting for measurements'")


def engine():
    return research.digest(Path(extractors.__file__).read_text(encoding="utf8"))


def checked(row):
    """Historical, negative and unreviewed measurements can qualify. Rejections cannot."""
    if row["review"] not in ("pending", "accepted") or not row["digest"]:
        return
    try:
        result = json.loads(row["result"])
        if (row["id"] == f"{row['lab']}-{row['number']:05d}" and
                isinstance(result, dict) and result.get("lab") == row["lab"]
                and result.get("case") == row["number"] and research.digest(result) == row["digest"]):
            return result
    except (TypeError, ValueError, RecursionError):
        return


def _recipe(row):
    recipe = json.loads(row["recipe"])
    if research.digest(recipe) != row["id"]:
        raise ValueError("extractor identity changed")
    extractors.describe(recipe)
    return recipe


def running(db):
    return db.execute("SELECT mode FROM director WHERE id=1").fetchone()[0] == "running"


def high_water(db):
    return db.execute("SELECT coalesce(max(seq),0) FROM extraction_sources").fetchone()[0]


@resilience.transaction
@instrument.measured("Relationship extraction scan")
def scan(db, batch=BATCH):
    """Scan the oldest pending range once for all detectors sharing that position.

    Only IDs and outcomes are retained. Points are reconstructed from the original
    checked trial. Skips advance progress but never become mathematical evidence.
    """
    if not running(db):
        return 0
    active = db.execute("""SELECT * FROM extraction_methods
                           WHERE pos=(SELECT min(pos) FROM extraction_methods)""").fetchall()
    if not active:
        return 0
    start = active[0]["pos"]
    rows = db.execute("""SELECT s.seq,t.id,t.lab,t.number,t.review,t.digest,t.result
        FROM extraction_sources s JOIN trials t ON t.id=s.trial
        WHERE s.seq>? ORDER BY s.seq LIMIT ?""", (start, batch)).fetchall()
    if not rows:
        return 0
    recipes = [(m["id"], _recipe(m)) for m in active]
    outcomes = []
    for row in rows:
        result = checked(row)
        if result is None:
            continue
        outcomes.extend((identity, row["seq"], int(match))
                        for identity, match in extractors.evaluate(recipes, result))
    # A review, correction or pause may have arrived while computing. Never
    # resurrect retired methods or assign an old answer to replacement evidence.
    with db:
        db.execute("BEGIN IMMEDIATE")
        if not running(db):
            return 0
        db.executemany("""INSERT OR IGNORE INTO extraction_evidence
            SELECT m.id,s.seq,? FROM extraction_methods m, extraction_sources s
            WHERE m.id=? AND s.seq=? AND m.pos=?""",
            [(match, identity, seq, start) for identity, seq, match in outcomes])
        db.executemany("UPDATE extraction_methods SET pos=? WHERE id=? AND pos=?",
                       [(rows[-1]["seq"], identity, start) for identity, _ in recipes])
    return len(rows)


def _examples(db, identity, recipe, counterexamples):
    for match, limit in ((1, 2 if counterexamples else 3), (0, 1 if counterexamples else 0)):
        rows = db.execute("""SELECT t.id,t.lab,t.number,t.review,t.digest,t.result
            FROM extraction_evidence e JOIN extraction_sources s ON s.seq=e.seq
            JOIN trials t ON t.id=s.trial WHERE e.method=? AND e.matches=?
            ORDER BY e.seq LIMIT ?""", (identity, match, limit))
        for row in rows:
            result = checked(row)
            evidence = extractors.apply(recipe, result) if result else None
            if evidence and evidence["matches"] == match:
                yield dict(evidence, id=row["id"], lab=row["lab"], review=row["review"],
                           page="/trial/" + row["id"])


def report(db, base, groups):
    """Attach empirical relationships to the live rules, retaining disconfirming cases."""
    state = db.execute("SELECT * FROM extraction_lab").fetchone()
    total = db.execute("SELECT count(*) FROM extraction_sources").fetchone()[0]
    rounds = [dict(r) for r in db.execute("""SELECT generation,time,decision,reason,tested
                    FROM extraction_rounds ORDER BY generation DESC LIMIT 5""")]
    output = []
    for row in db.execute("""SELECT m.* FROM extraction_methods m JOIN extraction_rounds r
                         ON m.generation=r.generation WHERE r.engine=? ORDER BY m.generation DESC""", (engine(),)):
        try:
            recipe = _recipe(row)
        except (TypeError, ValueError, KeyError):
            continue
        identity = row["id"]
        info = extractors.describe(recipe)
        scanned = db.execute("SELECT count(*) FROM extraction_sources WHERE seq<=?", (row["pos"],)).fetchone()[0]
        yes, no, accepted, labs = db.execute("""SELECT coalesce(sum(e.matches),0),
            count(*)-coalesce(sum(e.matches),0),sum(e.matches AND s.review='accepted'),
            group_concat(DISTINCT CASE WHEN e.matches THEN s.lab END)
            FROM extraction_evidence e JOIN extraction_sources s ON s.seq=e.seq
            WHERE e.method=?""", (identity,)).fetchone()
        output.append(dict(id=identity, generation=row["generation"], title=info["title"],
                           formula=info["formula"], total=total, scanned=scanned, matches=yes,
                           counterexamples=no, skipped=scanned-yes-no, remaining=total-scanned))
        if yes:
            info["boundary"] += " Tested on recorded examples. The pattern may have counterexamples and does not establish a general law."
            groups["Notable"]["rules"].append(dict(info, id="extracted/"+identity, observations=yes,
                accepted=accepted or 0, counterexamples=no, labs=sorted(labs.split(",")),
                examples=list(_examples(db, identity, recipe, no))))
    status = state["status"]
    if not running(db):
        status = "Director paused or stopped"
    elif any(item["remaining"] for item in output) and not status.startswith("Deferred"):
        status = "Scanning completed trials"
    try:
        branch = workspace.assigned_branch(base, LAB)
    except (ValueError, OSError):
        branch = "Branch assignment unavailable"
    return dict(status=status, branch=branch, methods=output, rounds=rounds)


def leads(db):
    """A short list of replicated patterns outside the development and validation set."""
    # Do not count the same input repeated across FIELD-* or INV-* branches
    # as fresh corroboration. The single-edit grid aliases the sweep grid, so
    # omit it here. Count each new condition once and let any contradiction win.
    rows = db.execute("""WITH seeds AS MATERIALIZED (
            SELECT q.method,s.number FROM extraction_seeds q JOIN extraction_sources s ON s.seq=q.seq
        ), outside AS (
            SELECT e.method,s.number,min(e.matches) AS hit,
                min(CASE WHEN s.lab GLOB 'FIELD-*' THEN 'FIELD' ELSE replace(s.lab,'INV-','') END) AS first,
                max(CASE WHEN s.lab GLOB 'FIELD-*' THEN 'FIELD' ELSE replace(s.lab,'INV-','') END) AS last
            FROM extraction_evidence e JOIN extraction_sources s ON s.seq=e.seq
            LEFT JOIN seeds q ON q.method=e.method AND q.number=s.number
            WHERE q.method IS NULL AND s.number>=? GROUP BY e.method,s.number
        )
        SELECT m.id,m.recipe,sum(o.hit) AS hits,count(*) AS tested
        FROM extraction_methods m JOIN outside o ON o.method=m.id
        JOIN extraction_rounds r ON r.generation=m.generation
        WHERE m.pos>=r.last_seq AND r.engine=? GROUP BY m.id
        HAVING sum(o.hit)>=12 AND 10*sum(o.hit)>=9*count(*) AND
            (min(CASE WHEN o.hit THEN o.first END)!=max(CASE WHEN o.hit THEN o.last END)
             OR (min(o.first)='FIELD' AND count(DISTINCT CASE WHEN o.hit THEN (o.number-?)/128 END)>=2))
        ORDER BY hits DESC,m.id LIMIT 2""", (science.COUNT, engine(), science.COUNT))
    for row in rows:
        try:
            info = extractors.describe(_recipe(row))
        except (TypeError, ValueError, KeyError):
            continue
        yield dict(id=row["id"], title=info["title"], formula=info["formula"],
                   matches=row["hits"], tested=row["tested"])
