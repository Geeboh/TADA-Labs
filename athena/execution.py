"""Director-local execution accounting; durable claims remain authoritative on disk."""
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

    def release(self,journal,job,entry):
        key=identity(job)
        if (not isinstance(entry,result_journal.Prepared) or key in self.pending
                or entry.path!=journal.path(result_journal.task_key(key[0],job))):
            raise result_journal.JournalError("Future and journal claim differ")
        record=journal.read(entry.path)
        if record["sha256"]!=entry.sha256 or record["body"]["job"]!=job:
            # JSON normalises tuples to lists; compare canonical encodings.
            if (record["sha256"]!=entry.sha256 or
                    result_journal.encode(record["body"]["job"])!=result_journal.encode(job)):
                raise result_journal.JournalError("Released receipt differs from worker claim")
        self.pending[key]=(job,entry)

    def batch(self,limit):
        return sorted(self.pending.values(),key=lambda item:item[1].finished)[:limit]

    def retire(self,job):
        del self.pending[identity(job)]


def outstanding(db):
    return (db.execute("SELECT coalesce(sum(allocated),0) FROM trials WHERE state='running'").fetchone()[0]
            +db.execute("SELECT count(*) FROM research_jobs WHERE state='running'").fetchone()[0]
            +db.execute("SELECT count(*) FROM meta_trial_reviews WHERE state='running'").fetchone()[0])


def remaining(db,slots):
    # Bound unprojected claims plus workers; do not silently grow the ledger
    # backlog if the projector or storage cannot keep up.
    return max(0,3*slots-outstanding(db)) if getattr(db,"execution_window",None) is not None else slots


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
