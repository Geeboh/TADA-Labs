"""Learn from operational incidents without converting them into research outcomes."""
import time
from subprocess import TimeoutExpired

SCHEMA = """
CREATE TABLE IF NOT EXISTS lessons (
    time REAL, lab TEXT, trial TEXT, kind TEXT, action TEXT, status TEXT, resolved REAL);
CREATE INDEX IF NOT EXISTS unresolved ON lessons(lab,status,trial);
"""


def incident(db, lab, identity, error):
    if isinstance(error, TimeoutExpired):
        kind, action = "Timeout", "Drain competing work and retry alone within the original timeout."
    elif isinstance(error, InterruptedError):
        kind, action = "Interrupted", "Recover the incomplete claim and retain all committed evidence."
    elif isinstance(error, ValueError):
        kind, action = "Integrity or identity", "Hold the lab. Recheck its revision and evidence on restart."
    elif not identity:
        kind, action = "Provisioning", "Isolate this lab and recheck its worktree on restart."
    else:
        kind, action = "Worker error", "Preserve the failed attempt. Retry through recover after diagnosis."
    db.execute("INSERT INTO lessons VALUES(?,?,?,?,?,'open',NULL)",
               (time.time(), lab, identity, kind, action))


def success(db, lab, identity):
    db.execute("""UPDATE lessons SET status='recovered',resolved=?
                  WHERE lab=? AND trial=? AND status='open'""", (time.time(), lab, identity))


def solo(db, lab):
    return db.execute("""SELECT trial FROM lessons WHERE lab=? AND kind='Timeout' AND status='open'
        AND trial IN (SELECT id FROM trials WHERE state IN ('queued','running'))
        ORDER BY time LIMIT 1""", (lab,)).fetchone()


def report(db, lab=None):
    rows = db.execute("""SELECT time,lab,trial,kind,action,status FROM lessons
        WHERE ? IS NULL OR lab=? ORDER BY time DESC LIMIT 12""", (lab, lab))
    counts = dict(db.execute("""SELECT status,count(*) FROM lessons
        WHERE ? IS NULL OR lab=? GROUP BY status""", (lab, lab)))
    return dict(incidents=sum(counts.values()), recovered=counts.get("recovered", 0),
                open=counts.get("open", 0), lessons=[dict(row) for row in rows])
