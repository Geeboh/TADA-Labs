"""Read-only projections of directed evidence links for the research diagram.

A link is a distinct (source ID, target ID), not a successful replication or
a second job. Several pieces of evidence can motivate the same discovery.
"""
import json
import time
from threading import Lock

from . import discovery, next_phase as phase, workspace

RESEARCH = "ATHENA-RESEARCH"


def add(routes, origin, target, state, source, job, count=1, observed=False):
    if not origin or origin == target:
        return
    key = origin, target
    if key not in routes:
        routes[key] = {"from": origin, "target": target, "queued": 0, "running": 0, "held": 0,
                       "interrupted": 0, "done": 0, "failed": 0, "observed": 0, "examples": []}
    edge = routes[key]
    edge[state] += count
    if observed and state == "running":
        edge["observed"] += count
    if len(edge["examples"]) < 3:
        edge["examples"].append(f"{source} → {job}")


def _sources(text, labs):
    """Read only public identifiers. A discovery uses the atlas gate, not its lane."""
    if not text or text == "[]":
        return
    try:
        sources = json.loads(text)
    except (ValueError, TypeError):
        return
    if not isinstance(sources, list):
        return
    for row in sources:
        if not isinstance(row, dict) or not isinstance(row.get("id"), str) or not row["id"]:
            continue
        lab, topic = row.get("lab"), row.get("topic")
        if not lab and isinstance(topic, str) and topic in phase.TOPICS:
            lab = "FRA-01" if topic in phase.phase_atlas.TOPICS else phase.owner_lab(topic)
        if isinstance(lab, str) and lab in labs and lab != RESEARCH:
            yield lab, row["id"]


def _available(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='discovery_links'").fetchone()


def live(db, status):
    """All outstanding routes plus the same completed window as Research activity."""
    routes = {}
    labs = {lab["lab"]: lab for lab in status["labs"]}

    sample = (status.get("research") or {}).get("supervision") or {}
    execution = sample.get("execution") or {}
    age = time.time() - sample.get("time", 0)
    roster = execution.get("workers", []) if execution.get("version") == 1 and 0 <= age < 20 and status["active"] else []
    observed = {w["id"] for w in roster if w.get("stage") == "executing"}

    def state_of(state, held):
        if state == "running" and not status["active"]:
            return "interrupted"
        if state == "queued" and held:
            return "held"
        return state

    # ANALYZE reports averages across states, even when finished trials
    # dominate. Keep this on the sparse state index as the ledger grows.
    trial_sql="""SELECT p.lab,t.lab,t.state,t.parent,t.id
        FROM trials t CROSS JOIN trials p ON p.id=t.parent
        WHERE unlikely(t.state IN ('queued','running')) AND p.lab<>t.lab"""
    if getattr(db,"concurrent",False):
        trial_sql="""SELECT p.lab AS origin,t.lab AS target,t.state,t.parent,t.id
            FROM trials t JOIN LATERAL (SELECT lab FROM trials WHERE id=t.parent LIMIT 1) p ON true
            WHERE t.state IN ('queued','running') AND p.lab<>t.lab"""
    for origin, target, state, source, job in db.execute(trial_sql):
        lab = labs[target]
        add(routes, origin, target, state_of(state, lab["blocked"] or lab["mode"] == "paused"), source, job, observed=job in observed)
    for job in status["recent"]:
        add(routes, job["parent_lab"], job["lab"], "done", job["parent"], job["id"])

    research = status["research"]
    if research and _available(db):
        held = labs["FRA-01"]["mode"] == "paused"
        recent = [job["id"] for job in research["recent"] if job["topic"] == discovery.TOPIC]
        # Probe questions by job and converging receipts by signature, never
        # walk the completed job history on a live poll.
        if getattr(db,"concurrent",False):
            # Small live worklists must not be planned as hash joins against
            # millions of completed jobs, questions or links. OFFSET 0 keeps
            # the correlated probes bounded without discarding provenance.
            rows=db.execute("""WITH jobs AS MATERIALIZED (
                SELECT id,state FROM research_jobs WHERE revision=?
                    AND state IN ('queued','running') AND topic=?
                UNION ALL
                SELECT j.id,j.state FROM jsonb_array_elements_text(?::jsonb) r(value)
                    JOIN LATERAL (SELECT id,state FROM research_jobs WHERE id=r.value
                        AND state IN ('done','failed') LIMIT 1) j ON true)
                SELECT j.id,j.state,d.sources AS direct,l.sources AS other FROM jobs j
                JOIN LATERAL (SELECT signature,sources FROM discovery_questions
                    WHERE job=j.id OFFSET 0) d ON true
                LEFT JOIN LATERAL (SELECT sources FROM discovery_links
                    WHERE signature=d.signature OFFSET 0) l ON true""",
                (research["revision"],discovery.TOPIC,json.dumps(recent)))
        else:
            rows = db.execute("""
                WITH jobs AS (
                    SELECT id,state FROM research_jobs INDEXED BY research_order
                    WHERE revision=? AND state IN ('queued','running') AND topic=?
                    UNION ALL
                    SELECT j.id,j.state FROM json_each(?) r CROSS JOIN research_jobs j ON j.id=r.value
                    WHERE j.state IN ('done','failed'))
                SELECT j.id,j.state,d.sources,l.sources
                FROM jobs j CROSS JOIN discovery_questions d ON d.job=j.id
                LEFT JOIN discovery_links l ON l.signature=d.signature""",
                (research["revision"], discovery.TOPIC, json.dumps(recent)))
        seen = set()
        previous = None
        for job, state, direct, other in rows:
            # The LEFT JOIN repeats the primary receipt for each converging lead.
            receipts = (other,) if previous == (job, direct) else (direct, other)
            previous = job, direct
            for text in receipts:
                for origin, source in _sources(text, labs):
                    if (source, job) not in seen:
                        seen.add((source, job))
                        add(routes, origin, RESEARCH, state_of(state, held), source, job, observed=job in observed)
    return dict(routes=list(routes.values()))


class DiscoveryIndex:
    """Per-dashboard, disposable cache of cross-lab discovery receipts.

    Both source lists are append-only. The question's job can be replaced
    on upgrade, so look up current IDs and states on every history snapshot.
    Bound catch-up work and storage independently of lifetime exploration.
    """

    def __init__(self, batch=4096, capacity=131072):
        self.lock = Lock()
        self.batch = batch
        self.capacity = capacity
        self.cursor = {"discovery_questions": 0, "discovery_links": 0}
        self.origins = {}
        self.size = 0
        self.full = False

    def terminal(self, db, labs, routes):
        if not _available(db):
            return True
        # No dashboard reader should wait on another reader with a snapshot open.
        if not self.lock.acquire(blocking=False):
            return False
        try:
            complete = True
            for table, cursor in self.cursor.items():
                last = db.execute(f"SELECT max(rowid) FROM {table}").fetchone()[0] or 0
                if last < cursor:  # Older concurrent read snapshot.
                    return False
                for row, signature, text in db.execute(
                        f"SELECT rowid,signature,sources FROM {table} WHERE rowid>? ORDER BY rowid LIMIT ?",
                        (cursor, self.batch)):
                    for origin, source in _sources(text, labs):
                        origins = self.origins.get(signature, {})
                        if any(source in sources for sources in origins.values()):
                            continue
                        if self.size >= self.capacity:
                            self.full = True
                            break
                        sources = self.origins.setdefault(signature, {}).setdefault(origin, {})
                        sources[source] = None  # Keep the first example stable across polls.
                        self.size += 1
                    self.cursor[table] = row
                complete &= self.cursor[table] == last

            if self.origins:
                rows = db.execute("""
                    SELECT d.signature,j.id,j.state FROM json_each(?) s
                    CROSS JOIN discovery_questions d ON d.signature=s.value
                    CROSS JOIN research_jobs j ON j.id=d.job
                    WHERE j.revision=? AND j.state IN ('done','failed')""",
                    (json.dumps(list(self.origins)), workspace.ROOT.name))
                for signature, job, state in rows:
                    for origin, sources in self.origins[signature].items():
                        add(routes, origin, RESEARCH, state, next(iter(sources)), job, len(sources))
            return complete and not self.full
        finally:
            self.lock.release()
