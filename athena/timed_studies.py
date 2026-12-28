"""Submit timing-sensitive comparisons through the director, one at a time.

Keep the established supervision, resource limits, ABBA and evidence formats.
Run the benchmark driver outside the multi-threaded process (SQLite uses fork).
"""
import json
import os
import subprocess
import sys
import time

from . import memory_research as memory, storage_research as storage
from . import qualification_study as qualification, workspace as w, work_queue as queue, resilience

KINDS = {"storage":storage, "memory":memory}


@resilience.transaction
def enqueue(db,base):
    plan = storage.plan(base)
    requests = []
    if plan["topic"]:
        topic = plan["topic"]
        _, title, question, metric = storage.NAMES[topic]
        requests.append(("storage",topic,plan["mode"],("DATA",title,metric,question)))
    topic = memory.due(base)
    if topic:
        _,title,question,_ = memory.NAMES[topic]
        requests.append(("memory",topic,"daily",("MFE",title,"elapsed",question)))
    if not requests:
        return
    with db:
        db.execute("BEGIN IMMEDIATE")
        for kind,topic,mode,spec in requests:
            if db.execute("""SELECT 1 FROM research_jobs WHERE kind=? AND revision=?
                         AND state IN ('queued','running')""",(kind,w.ROOT.name)).fetchone():
                continue
            # A request is tied to its preceding report, never to a poll.
            previous = (storage._records(base) if kind=="storage" else memory.records(base))
            key = previous[0].get("id",previous[0]["time"]) if previous else None
            identity = queue.add(db,topic,dict(mode=mode,after=key),kind=kind,spec=spec)
            # A driver that never wrote a report leaves the same plan due.
            # Reopen only that request, once daily after bounded crash retries.
            db.execute("""UPDATE research_jobs SET state='queued',attempts=0,step=0,
                        started=NULL,finished=NULL,reason='Rechecking interrupted benchmark'
                        WHERE id=? AND state='failed' AND report IS NULL AND finished<=?""",
                       (identity,time.time()-86400))


def recover(base,job):
    folder = base/(job["kind"]+"-research")
    if folder.is_symlink():
        return None
    row = qualification.read_report(folder/f'study-{job["stamp"]}.json')
    if (row and row.get("claim")==job["id"] and row.get("topic")==job["topic"]
            and (job["kind"]!="storage" or row.get("mode")==job["params"]["mode"])
            and row.get("revision")==job["revision"] and row.get("id")==f'study-{job["stamp"]}'):
        return row


def outcome(job,row):
    if (row.get("claim")!=job["id"] or row.get("topic")!=job["topic"]
            or row.get("revision")!=job["revision"] or row.get("id")!=f'study-{job["stamp"]}'
            or (job["kind"]=="storage" and row.get("mode")!=job["params"]["mode"])):
        raise ValueError("Timed comparison claim mismatch")
    decision = KINDS[job["kind"]].compare(job["topic"],row["arms"])
    if "gain" not in decision or decision!=row["decision"]:
        raise ValueError("Timed comparison incomplete or unsupported")
    return [decision["baseline"],decision["candidate"]],decision["reason"],[]


def perform(base,job,lock,progress,session):
    fd=lock.fileno()
    command=[sys.executable,"-B","-S","-m","athena.timed_studies",session,str(fd),json.dumps(job)]
    last_step=0
    with subprocess.Popen(command,pass_fds=(fd,),cwd=w.ROOT,stdin=subprocess.DEVNULL,
                          start_new_session=True) as child:
        while child.poll() is None:
            current=qualification.read_report(base/(job["kind"]+"-research")/"progress.json") or {}
            step=current.get("step")
            if (current.get("topic")==job["topic"] and type(step) is int and last_step<step<=4
                    and type(current.get("time")) in (int,float) and current["time"]>=job["started"]):
                progress(step)
                last_step=step
            try:
                child.wait(.2)
            except subprocess.TimeoutExpired:
                pass
    return recover(base,job)


if __name__=="__main__":
    _,session,fd,raw=sys.argv
    job=json.loads(raw)
    base=w.home()
    os.nice(max(0,10-os.nice(0)))
    with os.fdopen(int(fd),"a") as lock, w.exclusive(base,job["kind"]+"-research"):
        KINDS[job["kind"]].run(base,session,lock,request=job)
