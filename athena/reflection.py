"""Learn from operational incidents without converting them into research outcomes."""
import time
from subprocess import TimeoutExpired

SCHEMA = """
CREATE TABLE IF NOT EXISTS lessons (
    time REAL, lab TEXT, trial TEXT, kind TEXT, action TEXT, status TEXT, resolved REAL);
CREATE INDEX IF NOT EXISTS lesson_period ON lessons(time);
CREATE INDEX IF NOT EXISTS current_faults ON lessons(status,time);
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
        AND EXISTS (SELECT 1 FROM trials WHERE id=lessons.trial AND state IN ('queued','running'))
        ORDER BY time LIMIT 1""", (lab,)).fetchone()


def report(db, lab=None):
    rows = db.execute("""SELECT time,lab,trial,kind,action,status FROM lessons
        WHERE ? IS NULL OR lab=? ORDER BY time DESC LIMIT 12""", (lab, lab))
    counts = dict(db.execute("""SELECT status,count(*) FROM lessons
        WHERE ? IS NULL OR lab=? GROUP BY status""", (lab, lab)))
    return dict(incidents=sum(counts.values()), recovered=counts.get("recovered", 0),
                open=counts.get("open", 0), lessons=[dict(row) for row in rows])


def operational(db, department, action, kind="Department error"):
    db.execute("INSERT INTO lessons VALUES(?,?,?,?,?,'open',NULL)",
               (time.time(), department, "", kind, action))


def resolve(db, successes):
    """Only close operational lessons predating an observed success of the same operation."""
    due = [(stamp, name, stamp) for name, stamp in successes.items()
           if db.execute("""SELECT 1 FROM lessons WHERE lab=? AND status='open' AND trial=''
                        AND kind IN ('Department error','Database contention') AND time<?""",(name,stamp)).fetchone()]
    if due:
        with db:
            db.executemany("""UPDATE lessons SET status='recovered',resolved=? WHERE lab=?
                            AND status='open' AND trial='' AND time<?
                            AND kind IN ('Department error','Database contention')""", due)


def priorities(db, now=None):
    """Score recent recurrence, impact and outstanding duration, without counting a retry storm as new faults."""
    now = time.time() if now is None else now
    groups = {}
    for row in db.execute("""SELECT rowid,time,lab,kind,action,status,resolved FROM lessons
                  WHERE time>=? OR status='open' ORDER BY time,rowid""", (now-7*86400,)):
        key = row["lab"],row["kind"]
        item = groups.setdefault(key, dict(lab=key[0],kind=key[1],action=row["action"],latest=None,
                                           episodes=0,occurrences=0,open=0,first=now,episode=0,returns=0,resolved=None))
        if item["latest"] is None or row["time"]-item["latest"] > 60:
            if item["resolved"] and row["time"] >= item["resolved"]:
                item["returns"] += 1
            item["episodes"] += 1
            item["episode"] = row["rowid"]
        item["latest"] = row["time"]
        item["resolved"] = row["resolved"]
        item["occurrences"] += 1
        if row["status"] == "open":
            item["open"] += 1
            item["first"] = min(item["first"],row["time"])
    for item in groups.values():
        duration = max(0,now-item.pop("first"))
        # A single protracted outage also merits intervention even when the
        # retry interval is too short to count a new independent episode.
        persistent = duration >= 300 and item["occurrences"] >= 3
        impact = (50 if item["lab"] == "Director" or item["kind"] == "Throughput starvation" else 35 if item["kind"] in
                  ("Database contention", "Integrity or identity") else 15)
        # Each independent recurrence outweighs another routine one-off.
        item["score"] = (impact + 25*min(20,item["episodes"]-1) + 20*bool(item["open"])
                         + 25*persistent + 15*min(10,item["returns"]) + min(48,int(duration/3600)))
    return sorted(groups.values(),key=lambda r:(-r["score"],-r["latest"]))[:32]
