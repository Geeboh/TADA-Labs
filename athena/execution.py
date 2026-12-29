"""Director-local execution accounting; durable claims remain authoritative on disk."""
import json

from . import result_journal


def identity(job):
    if job.get("review_task"):
        return ("review",job["id"],job["digest"],job["policy"],job["attempt"])
    if "kind" in job:
        return ("study",job["id"],job["stamp"],job["revision"],job["attempts"])
    return ("trial",job["id"],job["attempts"]+1,job["revision"])


class Window:
    def __init__(self):
        self.pending={}
        self.inflight=()
        self.analysis={}
        self.review_headroom=0
        self.split_budget=False

    def release(self,journal,job,entry):
        key=identity(job)
        if (not isinstance(entry,result_journal.Prepared) or key in self.pending or key in self.analysis
                or entry.path!=journal.path(result_journal.task_key(key[0],job))):
            raise result_journal.JournalError("Future and journal claim differ")
        record=journal.read_prepared(entry)
        if record["sha256"]!=entry.sha256 or record["body"]["job"]!=job:
            # JSON normalises tuples to lists; compare canonical encodings.
            if (record["sha256"]!=entry.sha256 or
                    result_journal.encode(record["body"]["job"])!=result_journal.encode(job)):
                raise result_journal.JournalError("Released receipt differs from worker claim")
        self.pending[key]=(job,entry)

    def batch(self,limit):
        return sorted(self.pending.values(),key=lambda item:item[1].finished)[:limit]

    def defer(self,job):
        key=identity(job)
        self.analysis[key]=self.pending.pop(key)

    def retire(self,job):
        del self.pending[identity(job)]


def outstanding(db):
    return db.execute("""SELECT
        (SELECT coalesce(sum(allocated),0) FROM trials WHERE state='running')+
        (SELECT count(*) FROM research_jobs WHERE state='running')+
        (SELECT count(*) FROM meta_trial_reviews WHERE state='running')""").fetchone()[0]


def debt(db):
    # Bound unprojected claims plus workers; do not silently grow the ledger
    # backlog if the projector or storage cannot keep up.
    window=getattr(db,"execution_window",None)
    if window is None:
        return 0
    # A background projector can commit before the director observes its
    # future. The row is no longer running in SQL, but its receipt is still
    # in the local pending window. Count both from the same SQL snapshot.
    batch=getattr(window,"inflight",())
    costs={result_journal.task_key(identity(job)[0],job):job["cost"] for job,_ in batch}
    running="""SELECT
        (SELECT coalesce(sum(allocated),0) FROM trials WHERE state='running')+
        (SELECT count(*) FROM research_jobs WHERE state='running')+
        (SELECT count(*) FROM meta_trial_reviews WHERE state='running')"""
    if not costs:
        total=db.execute(running).fetchone()[0]
    elif getattr(db,"concurrent",False):
        # The inflight window is bounded; force per-key lookup instead of a
        # planner-selected hash of the growing historical receipt table.
        # Keep running counts and acknowledged costs in ONE SQL snapshot.
        total=db.execute(running+""" + (SELECT coalesce(sum(j.cost),0)
            FROM (VALUES """+",".join(["(?::text,?::bigint)"]*len(costs))+""") j(key,cost)
            JOIN LATERAL (SELECT key FROM projected_receipts WHERE key=j.key LIMIT 1) p ON true)""",
            [v for item in costs.items() for v in item]).fetchone()[0]
    else:
        total=db.execute(running+""" +
            (SELECT coalesce(sum(CAST(j.value AS INTEGER)),0) FROM json_each(?) j
             JOIN projected_receipts p ON p.key=j.key)""",(json.dumps(costs),)).fetchone()[0]
    return total+sum(job["cost"] for job,_ in window.analysis.values())


def remaining(db,slots,*,science=False):
    window=getattr(db,"execution_window",None)
    if window is None:
        return slots
    # When verified review demand can consume unused slots, protect only
    # as much durable headroom as the measured scientific derivation debt.
    # Reviews never bypass the absolute cap, and the reservation expires on
    # the next director observation of demand and resource availability.
    reserve=window.review_headroom if science else 0
    soft=min(3*slots,max(slots,getattr(window,"soft_limit",3*slots)))
    total=debt(db)
    if not window.split_budget:
        return max(0,soft-total-reserve)
    # Scientific work has already passed primary projection. Count it against
    # the absolute durable ceiling, not the primary pacing limit a second time.
    # Never promise capacity beyond the existing three-cohort crash bound.
    analysis=sum(job["cost"] for job,_ in window.analysis.values())
    return max(0,min(soft-max(0,total-analysis),3*slots-total)-reserve)


def pending(db,key):
    win=getattr(db,"execution_window",None)
    return win is not None and key in win.pending


def trial_usage(db):
    used={}
    for row in db.execute("SELECT id,lab,allocated,attempts,revision FROM trials WHERE state='running'"):
        if not pending(db,("trial",row["id"],row["attempts"],row["revision"])):
            used[row["lab"]]=used.get(row["lab"],0)+row["allocated"]
    return used


def studies(db,timed=False):
    return sum(not pending(db,("study",r["id"],r["stamp"],r["revision"],r["attempts"]))
               for r in db.execute("SELECT id,stamp,revision,attempts FROM research_jobs WHERE state='running'"+
                                   (" AND kind IN ('storage','memory')" if timed else "")))


def reviews(db):
    return sum(not pending(db,("review",r["trial"],r["digest"],r["policy"],r["attempts"]))
               for r in db.execute("SELECT trial,digest,policy,attempts FROM meta_trial_reviews WHERE state='running'"))
