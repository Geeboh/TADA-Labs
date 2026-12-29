"""Display-only scheduler observations; no admission or decision authority."""
from collections import Counter, deque
import time

WINDOW=300
KINDS=("offered","verification_offered","durable","verification_durable",
       "projected","review_projected","derived")

class Rates:
    """Bounded second-bucket counters from observed transitions, not event previews."""
    def __init__(self, clock=time.monotonic):
        self.clock=clock
        self.started=clock()
        self.buckets=deque(maxlen=WINDOW+1)

    def add(self, kind, count=1):
        if kind not in KINDS or count<0:
            raise ValueError("Invalid operations counter")
        second=int(self.clock())
        if not self.buckets or self.buckets[-1][0]!=second:
            self.buckets.append((second,Counter()))
        self.buckets[-1][1][kind]+=count

    def sample(self):
        now=self.clock()
        cutoff=int(now)-WINDOW+1
        while self.buckets and self.buckets[0][0]<cutoff:
            self.buckets.popleft()
        elapsed=min(WINDOW,max(0,now-self.started))
        counts=Counter()
        for _,row in self.buckets:
            counts.update(row)
        return dict(window_seconds=round(elapsed,2),counts={k:counts[k] for k in KINDS},
                    per_minute={k:round(counts[k]*60/elapsed,2) if elapsed>=10 else None for k in KINDS})

def public_id(job):
    return "META-REVIEW:"+job["id"] if job.get("review_task") else job["id"]

def worker(job, step=0, intake=False):
    """Expose only bounded public display fields, never raw jobs or evidence."""
    review=bool(job.get("review_task"))
    study="kind" in job and not review
    lane=("ATHENA-META" if review else
          "ATHENA-RESEARCH" if study and job.get("topic")=="DISCOVERY" else
          "FRA-01" if study and job.get("atlas") else
          (job.get("owner") or "ATHENA-RESEARCH") if study else job["lab"])
    kind="review" if review else "comparison" if study else "trial"
    row=dict(id=public_id(job),lab=lane,cost=job["cost"],kind=kind,
             state="running",stage="receipt intake" if intake else "executing",
             step=step if study else 0,total=4 if study else 1)
    for field in ("topic","title","question","hypothesis","parent","started","attempts"):
        value=job.get(field)
        if isinstance(value,str):
            row[field]=value[:200]
        elif type(value) in (int,float):
            row[field]=value
    if review:
        row.update(title="Independent trial verification",attempts=job.get("attempt",0))
    return row
