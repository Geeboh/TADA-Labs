"""Autonomously propose, independently test, admit and replay relationship detectors."""
from contextlib import closing
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import time

from . import resilience, reflection, instrument
from . import extraction as x, extractors, ledger, methods, research, science, workspace

WORKER = Path(__file__).with_name("extraction_worker.py")
MINIMUM = 12


def _cohorts(db, generation):
    # Rotate the source programme and protocol. A large old sweep must never
    # drown out a smaller new field or the recipient tests for learned methods.
    families = db.execute("""SELECT lab,number>? AS transfer,count(*) AS n FROM trials
        WHERE state='done' AND digest IS NOT NULL AND review!='rejected' AND lab!=?
        AND number>=? GROUP BY lab,transfer HAVING count(*)>=? ORDER BY lab,transfer""",
        (methods.OFFSET, methods.LAB, science.COUNT, MINIMUM)).fetchall()
    if not families:
        return [], []
    cycle, index = divmod(generation-1, len(families))
    lab, transfer, count = families[index]
    offset = (cycle*72) % count
    # Use fixed train/test membership across generations, even for the same
    # input under a different predictor. Consult older windows on later rounds.
    data = ([], [])
    seen = set()
    for skip, limit in ((offset, min(160, count-offset)), (0, min(offset, max(0, 160-count+offset)))):
        if not limit:
            continue
        rows = db.execute("""SELECT t.id,t.lab,t.number,t.review,t.digest,t.result,s.seq
            FROM trials t INDEXED BY completed JOIN extraction_sources s ON s.trial=t.id
            WHERE t.state='done' AND t.digest IS NOT NULL AND t.review!='rejected'
            AND t.lab=? AND (t.number>?)=? AND t.number>=?
            ORDER BY t.finished DESC,t.id DESC LIMIT ? OFFSET ?""",
            (lab, methods.OFFSET, transfer, science.COUNT, limit, skip))
        for row in rows:
            result = x.checked(row)
            key = extractors.cohort(result) if result else None
            if key is None or key in seen:
                continue
            seen.add(key)
            test = int(research.digest(key)[:8], 16) % 3 == 0
            if len(data[test]) < (24 if test else 48):
                data[test].append((dict(id=row["id"], digest=row["digest"], seq=row["seq"]), result))
            if len(data[0]) == 48 and len(data[1]) == 24:
                return data
    return data


def due(db):
    if not x.running(db):
        return False
    # Finish every admission-time snapshot before adding another full pass.
    # Later completions can keep arriving without starving a new generation.
    if db.execute("""SELECT 1 FROM extraction_methods m JOIN extraction_rounds r
            ON r.generation=m.generation WHERE m.pos<r.last_seq
            AND EXISTS (SELECT 1 FROM extraction_sources WHERE seq>m.pos AND seq<=r.last_seq)
            LIMIT 1""").fetchone():
        return False
    last = db.execute("SELECT time,last_seq FROM extraction_rounds ORDER BY generation DESC LIMIT 1").fetchone()
    if last:
        elapsed = time.time() - last["time"]
        if elapsed < 60 or (elapsed < 300 and x.high_water(db)-last["last_seq"] < 96):
            return False
    return db.execute("""SELECT 1 FROM trials WHERE state='done' AND review!='rejected'
        AND number>=? AND lab!=? GROUP BY lab,number>? HAVING count(*)>=? LIMIT 1""",
        (science.COUNT, methods.LAB, methods.OFFSET, MINIMUM)).fetchone() is not None


def _propose(tree, generation, engine, training, parents, seen):
    job = dict(generation=generation, engine=engine, training=training, parents=parents, seen=seen)
    result = subprocess.run([sys.executable, "-I", "-B", "-S", str(WORKER)],
        input=research.dump(job).encode(), cwd=tree, env={"LC_ALL": "C.UTF-8"},
        capture_output=True, timeout=30, check=True)
    return json.loads(result.stdout)


def _verify(candidates, training, heldout, seen):
    if type(candidates) is not list or len(candidates) > 8:
        raise ValueError("invalid search budget")
    verdicts = []
    known = set(seen)
    for method in candidates:
        extractors.describe(method)
        identity = research.digest(method)
        if identity in known:
            raise ValueError("repeated proposal")
        known.add(identity)
        check = extractors.verify(method, training, heldout)
        verdicts.append(dict(id=identity, recipe=method, check=check))
    return verdicts


def _inputs(db, sample):
    for item in sample["training"] + sample["heldout"]:
        row = db.execute("""SELECT t.review,t.digest FROM extraction_sources s
            JOIN trials t ON t.id=s.trial WHERE s.seq=? AND s.trial=?""",
            (item["seq"], item["id"])).fetchone()
        if not row or row["digest"] != item["digest"] or row["review"] == "rejected":
            raise ValueError("qualification evidence changed")
        yield item["seq"]


def _check_tree(tree, pin):
    if workspace.check_tree(tree, x.LAB) != pin:
        raise ValueError("extraction lab moved")


@resilience.transaction
def study(db, tree, revision):
    """A worker never sees validation inputs. Admission and a fresh cursor commit together."""
    if not x.running(db):
        return
    _check_tree(tree, revision)
    generation = db.execute("SELECT coalesce(max(generation),0)+1 FROM extraction_rounds").fetchone()[0]
    engine = x.engine()
    train, test = _cohorts(db, generation)
    training, heldout = [row for _, row in train], [row for _, row in test]
    active = db.execute("SELECT * FROM extraction_methods ORDER BY generation DESC").fetchall()
    parents = [x._recipe(row) for row in active[:16]]
    seen = [row["id"] for row in active]
    sample = dict(training=[item for item, _ in train], heldout=[item for item, _ in test],
                  parents=parents, seen=seen)
    verdicts = []
    if len(train) >= 3 and len(test) >= 2:
        proposals = _propose(tree, generation, engine, training, parents, seen)
        if proposals != extractors.invent(generation, training, parents, set(seen)):
            raise ValueError("worker proposals differ from replay")
        verdicts = _verify(proposals, training, heldout, seen)
        reason = "No new candidate passed all checks."
    else:
        reason = "Waiting for distinct development and held-out inputs."
    # Order was fixed on development data. Admit at most one per generation.
    winner = next((v for v in verdicts if v["check"]["passed"]), None)
    decision = "declined"
    if winner:
        decision = "admitted"
        reason = extractors.describe(winner["recipe"])["title"]
    _check_tree(tree, revision)
    with db:
        db.execute("BEGIN IMMEDIATE")
        if not x.running(db):
            return
        seeds = list(_inputs(db, sample))
        if seen != [r[0] for r in db.execute("SELECT id FROM extraction_methods ORDER BY generation DESC")]:
            raise ValueError("detector set changed during verification")
        # Include trials completed by other labs while the worker was proposing methods.
        high = x.high_water(db)
        db.execute("""INSERT INTO extraction_rounds VALUES(?,?,?,?,?,?,?,?,?,?)""",
                   (generation, time.time(), high, revision, engine, decision, reason,
                    len(verdicts), research.dump(sample), research.dump(verdicts)))
        if winner:
            db.execute("INSERT INTO extraction_methods(id,generation,recipe) VALUES(?,?,?)",
                       (winner["id"], generation, research.dump(winner["recipe"])))
            db.executemany("INSERT INTO extraction_seeds VALUES(?,?)", [(i, winner["id"]) for i in seeds])
        ledger.event(db, f"Extraction lab · generation {generation} · {decision} · {reason}")
    return decision


def replay(db, generation):
    """Repeat the frozen development search and all tests without installing anything."""
    row = db.execute("SELECT * FROM extraction_rounds WHERE generation=?", (generation,)).fetchone()
    if not row or row["engine"] != x.engine():
        raise ValueError("unknown generation or different extraction engine")
    sample = json.loads(row["sample"])
    list(_inputs(db, sample))
    def load(items):
        results = []
        for item in items:
            record = db.execute("SELECT * FROM trials WHERE id=?", (item["id"],)).fetchone()
            result = x.checked(record)
            if result is None or record["digest"] != item["digest"]:
                raise ValueError("invalid replay evidence")
            results.append(result)
        return results
    train, held = load(sample["training"]), load(sample["heldout"])
    proposals = (extractors.invent(generation, train, sample["parents"], set(sample["seen"]))
                 if len(train) >= 3 and len(held) >= 2 else [])
    checks = _verify(proposals, train, held, sample["seen"])
    if research.dump(checks) != row["verdicts"]:
        raise ValueError("extractor replay differs")
    return dict(generation=generation, decision=row["decision"], engine=row["engine"],
                revision=row["revision"], verdicts=checks)


def prepare(base):
    """Only the director's Git writer calls this function."""
    tree, revision = workspace.prepare(base, x.LAB)
    with closing(ledger.connect(base)) as db, db:
        pin = db.execute("SELECT revision FROM extraction_lab").fetchone()[0]
        if pin and pin != revision:
            raise ValueError("extraction branch changed")
        db.execute("UPDATE extraction_lab SET revision=?,status='Ready'", (revision,))
    return tree, revision


@instrument.measured("Relationship extraction")
def work(base, tree, revision):
    with closing(ledger.connect(base)) as db:
        if due(db):
            with db:
                db.execute("UPDATE extraction_lab SET status='Testing new methods'")
            study(db, tree, revision)
            with db:
                db.execute("UPDATE extraction_lab SET status='Watching for new evidence'")
        result = x.scan(db)
        if db.execute("SELECT 1 FROM lessons WHERE lab='Extraction' AND status='open'").fetchone():
            with db:
                reflection.success(db,"Extraction","")
        return result


class Service:
    """One outstanding side task. Provision serially and analyse away from the Git writer."""
    def __init__(self):
        self.pending = self.prepared = None
        self.next = 0

    def tick(self, base, db, setup, analyst):
        if time.monotonic() < self.next:
            return
        try:
            if self.pending:
                if not self.pending.done():
                    return
                previous, self.pending = self.pending, None
                result = previous.result()
                if not self.prepared:
                    self.prepared = result
            if not x.running(db) or shutil.disk_usage(base).free < 512 << 20:
                return
            self.next = time.monotonic() + 1
            backlog = db.execute("""SELECT 1 FROM extraction_methods
                WHERE pos < (SELECT max(seq) FROM extraction_sources) LIMIT 1""").fetchone()
            if not backlog and not due(db):
                self.next += 4
                return
            if not self.prepared:
                self.pending = setup.submit(prepare, base)
            else:
                self.pending = analyst.submit(work, base, *self.prepared)
        except Exception as error:
            # Side lab faults never interrupt scientific workers. Retry without
            # advancing the scan or recording an unsuccessful test as evidence.
            self.prepared = None
            self.next = time.monotonic() + 60
            resilience.diagnostic(base,"Extraction",error)
            try:
                with db:
                    kind = "Database contention" if resilience.busy(error) else "Department error"
                    code = resilience.sqlite_code(error)
                    detail = kind if kind=="Database contention" else type(error).__name__
                    message = "Deferred · " + detail + (" · "+code if code else "")
                    db.execute("UPDATE extraction_lab SET status=?", (message,))
                    ledger.event(db, "Extraction lab · " + message)
                    reflection.operational(db,"Extraction","Verify the pinned detector and resume the unfinished scan.",
                                           kind)
            except sqlite3.Error:
                pass
