"""Bounded research epochs with concurrent workers and a separate editorial queue."""
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from contextlib import closing, ExitStack, contextmanager
import json
import os
import re
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time

from . import ledger as l, dispatch, research, workspace as w, editions, reflection, improvement, frontier, pages, exchange, fieldwork, highlights, discoveries, extraction, relationship_lab, resilience, intelligence, instrument, experiment

from . import adaptive, drain, execution, result_journal, flow_events, trial_review, meta, discovery_frontier

WORKER = Path(__file__).with_name("worker.py")


def ensure_revision(tree, lab, expected):
    try:
        if w.check_tree(tree, lab) != expected:
            raise ValueError(f"{lab} branch changed")
    except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
        raise ValueError(f"{lab} inaccessible worktree: {exc}") from exc


@instrument.measured("Research worker")
def perform(tree, job, engine):
    """Only a pinned, local adapter executes. The lab branch never supplies code."""
    lab = job["lab"]
    ensure_revision(tree, lab, job["revision"])
    stdin = ({"input": research.dump(job["method"]).encode()} if "method" in job
             else {"stdin": subprocess.DEVNULL})
    args = ["field", job["field"]] if "field" in job else ["method"] if "method" in job else []
    result = subprocess.run([sys.executable, "-I", "-B", str(WORKER), lab, str(job["number"]), engine,
                             *args],
                            cwd=tree, capture_output=True, timeout=job["seconds"], check=False,
                            env={"LC_ALL": "C.UTF-8"}, **stdin)
    ensure_revision(tree, lab, job["revision"])
    if result.returncode:
        raise RuntimeError(result.stderr.decode(errors="replace")[-400:] or f"exit {result.returncode}")
    return json.loads(result.stdout)



def perform_journalled(journal, tree, job, engine):
    """Return a durable receipt rather than an in-memory result."""
    result = perform(tree, job, engine)
    return result_journal.stage(journal,"trial",job,engine,result)

@instrument.measured("Documentation selection")
def _selection(db):
    ids = highlights.selected(db, review=None)
    # The editor computes replication statistics. The scheduler only needs a
    # compact change token, including withdrawals while a scan is in flight.
    links = tuple(map(tuple, db.execute("""SELECT m.id,m.pos FROM extraction_methods m
        JOIN extraction_rounds r ON r.generation=m.generation
        WHERE m.pos>=r.last_seq ORDER BY m.id""")))
    return links, tuple(discovery_frontier.library_selection(db)), tuple(map(tuple, db.execute("""SELECT id,review,digest FROM trials
                          WHERE id IN (SELECT value FROM json_each(?)) ORDER BY id""", (json.dumps(ids),))))


@instrument.measured("Documentation")
def render(base, reviewed=False, check=False, *, curated=True):
    """Write self-contained pages first. Replace the register and index last."""
    curated = curated and not reviewed
    name = "reviewed" if reviewed else "library" if curated else "trial-archive"
    folder = w.private(base, name)
    instrument.stage("library lock and connection")
    with w.exclusive(base, name, wait=True), closing(l.connect(base)) as db:
        db.execute("BEGIN")
        names = set()
        with tempfile.TemporaryDirectory(dir=base) as stage:
            instrument.stage("library shortlist")
            shortlist = highlights.selected(db, review=None) if curated else None
            marker = base / "library.selection"
            if curated and (marker.is_symlink() or (check and
                    (not marker.is_file() or marker.read_text() != json.dumps(shortlist)))):
                raise ValueError("stale or linked library.selection")
            records = l.records(db, shortlist=shortlist, reviewed_only=reviewed)
            if curated:
                instrument.stage("library extraction")
                leads=extraction.leads(db)
                instrument.stage("library studies")
                findings=discovery_frontier.library_findings(db)
                instrument.stage("library assembly")
                output=discoveries.build(records,leads=leads,studies=findings).items()
            else:
                output=editions.emit(records,reviewed)
            instrument.stage("library publication")
            for key, data in output:
                if not (reviewed or curated) and key.endswith(".html"):
                    data = data.replace(b"Discovery library", b"Trial archive")
                names.add(key)
                current = folder / key
                if current.is_symlink():
                    raise ValueError(f"refusing linked {key}")
                if current.is_file() and current.read_bytes() == data:
                    continue
                if check:
                    raise ValueError(f"stale {key}")
                (Path(stage) / key).write_bytes(data)
            db.rollback()
            unknown = {p.name for p in folder.iterdir()} - names
            # Retain superseded volumes outside the currently served edition.
            if unknown:
                if check or any(not re.fullmatch(r"q-[0-9a-f]{20}\.html", k) or not (folder / k).is_file() or (folder / k).is_symlink() for k in unknown):
                    raise ValueError(f"unexpected files in {folder}")
                archive = Path(tempfile.mkdtemp(dir=base, prefix="past-pages-"))
                for key in unknown:
                    os.replace(folder / key, archive / key)
            for key in sorted(Path(stage).iterdir(), key=lambda p: (p.name == "index.html", p.name == "register.json")):
                os.replace(key, folder / key.name)
            if curated and not check:
                record = Path(stage) / "selection"
                record.write_text(json.dumps(shortlist))
                record.replace(marker)
    return folder


def refresh_edition(base,previous):
    with closing(l.connect(base)) as db:
        selection=_selection(db)
    if selection!=previous:
        render(base)
    return selection


def replay(db, identity, *, allow_published=True):
    row = next(l.records(db, identity), None)
    if not row and not allow_published:
        raise ValueError("review requires completed local evidence")
    if not row:
        pin = w.ROOT / "docs" / "athena-library" / "register.json"
        published = json.loads(pin.read_bytes())["records"]
        row = next((item for item in published if item["id"] == identity), None)
        if not row:
            raise ValueError(f"missing completed trial {identity}")
        row["result"] = research.investigate(row["lab"], row["case"])
        if research.digest(row["result"]) != row["digest"]:
            raise ValueError("pinned discovery differs from replay")
    if fieldwork.valid(row["lab"]):
        if row["engine"] != fieldwork.engine():
            raise ValueError("restore the recorded field engine")
        fieldwork.verify(row["lab"], row["case"], row["result"])
        return row
    if row["case"] > frontier.OFFSET:
        frontier.check(db, row["lab"], row["case"], row["result"])
        return row
    if row["engine"] != research.engine():
        raise ValueError("restore the recorded engine before replay")
    research.verify(row["lab"], row["case"], row["result"])
    return row


def review_queue(db, limit=32, lab=None, *, verify=False, after=None, escalated=False):
    """Prepare bounded independent-review packets; never change a decision."""
    if type(limit) is not int or not 1 <= limit <= 128:
        raise ValueError("Review queue limit must be 1–128")
    clauses = " AND lab=?" if lab else ""
    args = [lab] if lab else []
    if escalated:
        if not trial_review.available(db):
            return dict(authority="No autonomous review receipts yet",reviews=[],next_after=None)
        clauses += """ AND EXISTS (SELECT 1 FROM meta_trial_reviews q WHERE q.trial=trials.id
            AND q.digest=coalesce(trials.digest,'') AND q.policy=? AND q.current=1 AND q.state='escalated')"""
        args.append(trial_review.POLICY)
    if after is not None:
        cursor = db.execute("SELECT finished,lab FROM trials WHERE id=? AND state='done'",(after,)).fetchone()
        if not cursor or (lab and cursor["lab"]!=lab):
            raise ValueError("Invalid review queue cursor")
        stamp = cursor["finished"]
        if stamp is None:
            clauses += " AND (finished IS NOT NULL OR (finished IS NULL AND id>?))"
            args.append(after)
        else:
            clauses += " AND (finished>? OR (finished=? AND id>?))"
            args.extend((stamp,stamp,after))
    args.append(limit)
    candidates = db.execute("""SELECT id,lab,number AS 'case',digest,finished,
        hypothesis,test FROM trials WHERE state='done' AND review='pending'"""+
        clauses+" ORDER BY finished NULLS FIRST,id LIMIT ?",args).fetchall()
    items = []
    for row in candidates:
        item = dict(row, decision=None, note="")
        if trial_review.available(db):
            receipt=db.execute("""SELECT state,reason,policy FROM meta_trial_reviews
                WHERE trial=? AND digest=? AND policy=? AND current=1""",(row["id"],row["digest"] or "",trial_review.POLICY)).fetchone()
            if receipt:
                item["meta_review"]=dict(receipt)
        if verify:
            try:
                checked = replay(db,row["id"],allow_published=False)
                item["replay"] = ("verified" if checked["digest"]==row["digest"] else "changed")
                result = checked["result"]
                item["evidence"] = {k:result[k] for k in ("outcome","finding","boundary","question") if k in result}
            except (ValueError,KeyError,TypeError,RuntimeError) as exc:
                item["replay"] = "held"
                item["reason"] = type(exc).__name__
        items.append(item)
    packet=dict(authority="Independent reviewer must decide and supply evidence note",
                reviews=items,next_after=items[-1]["id"] if items else None)
    if escalated:
        packet["themes"]=trial_review.themes(db,lab)
    return packet


def review_batch(base, entries):
    """Replay every explicit decision before a single digest-pinned commit.

    No default decisions, no bulk acceptance by replay, no change to proposal
    authority. If any item is stale or invalid, none of the batch is recorded.
    """
    if not isinstance(entries,list) or not 1 <= len(entries) <= 128:
        raise ValueError("Supply 1–128 individual review decisions")
    checked, identities = [], set()
    with closing(l.connect(base)) as db:
        for entry in entries:
            if not isinstance(entry,dict):
                raise ValueError("Invalid review entry")
            identity,decision,note = (entry.get(k) for k in ("id","decision","note"))
            if (not isinstance(identity,str) or identity in identities or
                    decision not in ("accepted","rejected") or not isinstance(note,str) or not note.strip()):
                raise ValueError("Record unique individual review decisions and evidence notes")
            identities.add(identity)
            row = replay(db,identity,allow_published=False)
            if entry.get("digest") != row["digest"]:
                raise ValueError("Review evidence digest changed or missing")
            if row["review"] != "pending":
                raise ValueError("review already recorded")
            checked.append((row,decision,note))
        with db:
            db.execute("BEGIN IMMEDIATE")
            for row,decision,note in checked:
                if not db.execute("""UPDATE trials SET review=?,review_note=?
                         WHERE id=? AND state='done' AND digest=? AND review='pending'""",
                         (decision,note,row["id"],row["digest"])).rowcount:
                    raise ValueError("review already recorded or evidence changed")
                l.event(db,f"{row['id']} · {decision} · {row['digest']}")
    for row,decision,_ in checked:
        flow_events.emit(base,decision,row)
    render(base,reviewed=True)
    if not w.active(base):
        render(base)
    return len(checked)


def review(base, identity, decision, note):
    if decision not in ("accepted","rejected") or not isinstance(note,str) or not note.strip():
        raise ValueError("record a review decision and evidence note")
    with closing(l.connect(base)) as db:
        row = db.execute("SELECT digest FROM trials WHERE id=? AND state='done'",(identity,)).fetchone()
        if not row:
            raise ValueError("review requires completed local evidence")
    return review_batch(base,[dict(id=identity,decision=decision,note=note,digest=row["digest"])])


def department(base, name, operation, *args):
    try:
        return operation(*args)
    except Exception as exc:
        resilience.incident(base, name, exc)


@resilience.transaction
def interrupted_improvement(db):
    with db:
        db.execute("UPDATE improvements SET decision='blocked',reason='Study interrupted' WHERE decision='running'")


@instrument.measured("Knowledge exchange")
def advance_exchange(base):
    with closing(l.connect(base)) as db:
        db.execute("PRAGMA busy_timeout=150")
        db.admission_seconds=.15
        exchange.advance(db,limit=2)
        if hasattr(db,"verify_contract"): return
        # PASSIVE never waits for outstanding readers or truncates the WAL.
        db.execute("PRAGMA busy_timeout=0")
        began=time.monotonic()
        try:
            db.execute("PRAGMA wal_checkpoint(PASSIVE)").fetchone()
        finally:
            instrument.emit("Passive WAL checkpoint",time.monotonic()-began)


def prepare_ready(base, db, prepared, pending, setup):
    """One Git writer. Other labs continue during setup and when a peer is blocked."""
    if pending is not None:
        lab, future = pending
        if not future.done():
            return pending
        try:
            tree, sha = future.result()
            previous = db.execute("SELECT revision FROM labs WHERE lab=?", (lab,)).fetchone()[0]
            if previous and previous != sha:
                raise ValueError("branch moved since the campaign was pinned")
            with db:
                db.execute("UPDATE labs SET revision=?,blocked='' WHERE lab=?", (sha, lab))
                reflection.success(db, lab, "")
                l.event(db, f"{lab} ready · {w.assigned_branch(base, lab)} · {sha[:12]}")
            prepared[lab] = tree
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
            with db:
                db.execute("UPDATE labs SET blocked=? WHERE lab=?", (str(exc)[:400], lab))
                reflection.incident(db, lab, "", exc)
                l.event(db, f"{lab} held · {str(exc)[:200]}")
            prepared[lab] = None
    for (lab,) in db.execute("SELECT lab FROM labs WHERE enabled AND NOT paused ORDER BY rowid"):
        if lab not in prepared:
            return lab, setup.submit(w.prepare, base, lab)
    return None


def _wait_for_completion(running, parallel, projection_task):
    """Wake for a commit or derivation even if a long-running worker is busy."""
    futures=set(running)
    if parallel:
        futures.update(task[0] for task in parallel.tasks.values())
    if projection_task is not None:
        futures.add(projection_task)
    if futures:
        wait(futures,timeout=.2,return_when=FIRST_COMPLETED)
    else:
        time.sleep(.05)  # aborted transaction waiting for its retry deadline


def _report_drain(base, running, window, parallel, serial):
    now=time.monotonic()
    counts=dict(trials=0,studies=0,reviews=0)
    for job in running.values():
        counts["reviews" if job.get("review_task") else "studies" if "kind" in job else "trials"]+=1
    entries=[entry for group in (window.pending,window.analysis) for _,entry in group.values()]
    drain.report(base,"director","workers and receipts",**counts,pending=len(window.pending),
                 derivations=len(window.analysis),oldest_s=max((now-e.finished for e in entries),default=0))
    if parallel:
        inbox=parallel.journal.direct_status()
        if inbox and inbox["pending"]:
            drain.report(base,"inbox",inbox["stage"],pending=inbox["pending"],
                         stage_s=inbox["stage_seconds"],oldest_s=inbox["oldest_seconds"])
        else:
            drain.clear(base,"inbox")
        for name,stats in parallel.status().items():
            current=stats["current"]
            if current:
                drain.report(base,name,current["stage"],batch=stats["batch"],stage_s=current["stage_seconds"],
                             seconds=current["elapsed_seconds"],conflicts=stats["conflicts"])
            else:
                drain.clear(base,name)
    elif serial:
        current=serial.sample()
        drain.report(base,"projection",current["stage"],stage_s=current["stage_seconds"])
    else:
        drain.clear(base,"projection")


def run(base, limit=None, continuous=False, start=True, shutdown=None, ready=None, session=None,
        *, dashboard_owned=False, operations=None):
    def startup(stage):
        if operations is not None:
            operations.mark(stage)

    def initialize_production():
        from . import history_native
        history_native.require_production(base,w.ROOT)
        return l.initialize(base)

    startup("Opening ledger authority")
    with (w.admitted_owner(base, "director", inherited=dashboard_owned),
          closing(initialize_production()) as db, flow_events.recording(base)):
        if hasattr(db,"own_director"): db.own_director()
        archive = archive_admitted = None
        if getattr(db,"cold_payloads",False):
            startup("Checking archive integrity (seals or full hashes)")
            from . import cold_storage, operation_telemetry
            with (closing(cold_storage.Reader(base,db)) as reader,
                  operation_telemetry.observe(base,db,"startup archive") as operation):
                archive=reader.integrity()
                archive_admitted=archive.scan(operation=operation)
        startup("Checking pinned engines")
        db.execute("PRAGMA busy_timeout=150")
        db.admission_seconds=.15
        engine = l.settings(db)["engine"]
        if engine != research.engine():
            raise ValueError("engine changed. Keep earlier evidence and run with its pinned revision")
        frontier.check_runtime(db)
        exchange.check_runtime(db)
        startup("Reconciling durable receipts")
        journal = result_journal.open_existing(base)
        if journal is not None:
            result_journal.replay(journal, db, engine)
        else:
            result_journal.require_analysis_drained(db)
        journal_writes = journal is not None and os.environ.get(result_journal.FLAG,"on") == "on"
        startup("Recovering interrupted claims")
        l.recover(db)
        trial_review.recover(db)
        startup("Recovering managed studies")
        comparisons = dispatch.Research(base,session if continuous else None)
        comparisons.operations = operations
        comparisons.journal = journal if journal_writes else None
        comparisons.recover(db)
        startup("Checking scientific extraction and session")
        if continuous:
            extraction.check_engine(db)
        if start:
            l.control(db, {"mode": "running"})
        with db:
            pages.record_session(db, continuous)
            l.event(db, "Director started")
        successes = {}
        native_contention={}
        def observed(name, operation, *args, **kwargs):
            began=time.monotonic()
            try:
                result = operation(*args, **kwargs)
            except dispatch.SubmissionError:
                # Drain before recovery. The executor may already have queued the
                # task even if creating its underlying thread raised an error.
                raise
            except Exception as exc:
                if getattr(db,"concurrent",False) and resilience.busy(exc):
                    now=time.monotonic()
                    if now>=native_contention.get(name,0):
                        resilience.diagnostic(base,name,exc)
                        native_contention[name]=now+30
                else:
                    resilience.incident(base, name, exc)
            else:
                successes[name] = time.time()
                return result
            finally:
                instrument.emit("Director · "+name,time.monotonic()-began)

        def stopping():
            return shutdown is not None and shutdown.is_set()

        def admit_reviews(workers,running,slots,*,elastic=False):
            if stopping():
                return []
            with ExitStack() as stack:
                # When another process owns the isolated qualification lock,
                # do not begin new reviews. The comparisons coordinator may
                # already own the lock for its own compatible structural jobs.
                if comparisons.lock is None:
                    try:
                        stack.enter_context(w.exclusive(base,"qualification-study"))
                    except (OSError,RuntimeError):
                        return []
                if journal_writes and not result_journal.admission_ready(base):
                    return []
                technical=sum("kind" in j for j in running.values())
                ordinary=sum("kind" not in j and not j.get("review_task") for j in running.values())
                ceiling=trial_review.capacity(base,slots,technical,ordinary_active=ordinary,elastic=elastic)
                jobs=observed("META review admission",trial_review.claim,db,ceiling,elastic=elastic) or []
                if (not elastic and getattr(db,"concurrent",False) and window.analysis
                        and (jobs or any(j.get("review_task") for j in running.values()))
                        and db.execute("SELECT 1 FROM meta_trial_reviews WHERE current=1 AND state='queued' AND policy=? LIMIT 1",
                                       (trial_review.POLICY,)).fetchone()):
                    headroom=trial_review.capacity(base,slots,technical,ordinary_active=ordinary,elastic=True)
                    active=sum(j["cost"] for j in running.values() if j.get("review_task"))+len(jobs)
                    window.review_headroom=min(max(0,headroom-active),sum(j["cost"] for j,_ in window.analysis.values()))
                for job in jobs:
                    try:
                        running[(workers.submit(result_journal.perform_review,journal,base,job,engine) if journal_writes
                                 else workers.submit(trial_review.perform,base,job))] = job
                        flow_events.emit(base,"start",job)
                    except Exception as exc:
                        raise dispatch.SubmissionError("Claimed META review could not start") from exc
                return jobs

        def admit_science(workers,running,slots):
            if stopping():
                return False
            comparisons.fill(db,workers,running,slots)
            return True

        stable = time.monotonic()+60
        next_recovery = 0
        last_reopen = None
        count = 0
        prepared, running = {}, {}
        study_turn = False
        review_turn = True
        review_reserved = False
        pending = edition = study = publication = exchange_task = None
        side = relationship_lab.Service()
        from . import next_phase
        phase = next_phase.Provisioner()
        next_check = next_frontier = 0
        projection=meta.ProjectionBudget()
        comparisons.projection=projection
        window=execution.Window()
        if journal_writes and continuous:
            db.execution_window=window
        def collect(done, running):
            nonlocal next_frontier
            # Preflight exceptional journal futures before committing any receipt.
            for future in done:
                if isinstance(future.exception(),result_journal.JournalError):
                    raise future.exception()
            for future in done:
                if future.exception() is None and isinstance(future.result(),result_journal.Prepared):
                    job=running[future]
                    entry=future.result()
                    window.release(journal,job,entry)
                    if job.get("kind") in ("storage","memory"):
                        comparisons.next_check=0
                        comparisons.throughput.finish_timing(time.monotonic())
                    del running[future]
            if not continuous:
                project_pending()
            done=[future for future in done if future in running and
                  (future.exception() is not None or not isinstance(future.result(),result_journal.Prepared))]
            for future in done:
                job = running[future]
                if job.get("review_task"):
                    try:
                        trial_review.complete(db,job,future)
                    except sqlite3.OperationalError as exc:
                        if not resilience.busy(exc):
                            raise
                        resilience.incident(base,"META review commit",exc)
                        continue
                    del running[future]
                    continue
                if "kind" in job:
                    try:
                        comparisons.complete(db,job,future)
                    except sqlite3.OperationalError as exc:
                        if not resilience.busy(exc):
                            raise
                        resilience.incident(base,"Research result commit",exc)
                        continue
                    del running[future]
                    continue
                try:
                    l.finish(db, job, future.result())
                    if job["number"] > frontier.OFFSET:
                        next_frontier = 0
                    successes["Result commit"] = time.time()
                    state = "done"
                except sqlite3.OperationalError as exc:
                    if not resilience.busy(exc):
                        raise
                    resilience.incident(base, "Result commit", exc)
                    continue
                except result_journal.JournalError:
                    # The receipt may already be durable. Never mark its
                    # claim failed, and let restart replay before recovery.
                    raise
                except (ValueError, RuntimeError, OSError, subprocess.SubprocessError) as exc:
                    if isinstance(exc, ValueError):
                        with db:
                            db.execute("""UPDATE trials SET state=CASE WHEN attempts<3 THEN
                                'queued' ELSE 'failed' END, error=? WHERE id=?""", (str(exc), job["id"]))
                            reflection.incident(db, job["lab"], job["id"], exc)
                            l.event(db, f"{job['id']} held · {exc}")
                        # Trial claims expose the pre-increment attempts counter.
                        state = "queued" if job["attempts"] + 1 < 3 else "failed"
                        prepared[job["lab"]] = None
                        with db:
                            db.execute("UPDATE labs SET blocked=? WHERE lab=?", (str(exc), job["lab"]))
                    else:
                        state = l.fail(db, job, exc)
                flow_events.emit(base, "retry" if state == "queued" else state, job)
                del running[future]

        projection_task=serial_trace=None
        projection_batch=None
        projection_started=None
        projection_retry=0
        projection_fault=0
        native_projection=hasattr(db,"concurrent") and db.concurrent

        from . import projection as projection_service
        def projected(job):
            flow_events.tally(base,"review_projected" if job.get("review_task") else "projected")
            if not job.get("review_task"):
                flow_events.emit(base,"done",job)
                successes["Result commit"]=time.time()

        def plan_methods(plan):
            with closing(l.connect(base,timeout=.15)) as sink:
                sink.admission_seconds=.15
                frontier.commission(sink)
                if plan:
                    experiment.resume(sink,plan)

        method_task=None
        parallel=projection_service.Native(base,journal,engine,window,projected) if (
            native_projection and continuous and journal_writes) else None

        def project_worker(batch):
            # A separate, thread-owned connection. Only this service projects
            # receipts; scheduling continues using its original connection.
            with closing(l.connect(base)) as sink:
                sink.execute("PRAGMA busy_timeout="+("1000" if native_projection else "150"))
                sink.admission_seconds=1 if native_projection else .15
                result_journal.project_many(journal,sink,[entry for _,entry in batch],engine)

        def project_pending(projector=None):
            nonlocal next_frontier,serial_trace
            nonlocal projection_task, projection_batch, projection_started, projection_retry, projection_fault
            if projection_task is not None:
                if not projection_task.done():
                    return
                task,batch,began=projection_task,projection_batch,projection_started
                projection_task=projection_batch=projection_started=serial_trace=None
            elif not window.pending or (projector is not None and time.monotonic()<projection_retry):
                return
            else:
                batch=window.batch(projection.select(len(window.pending)))
                began=time.monotonic()
                if projector is not None:
                    window.inflight=batch
                    serial_trace=projection_service.BatchTrace(began)
                    projection_task=projector.submit(projection_service._traced,serial_trace,project_worker,batch)
                    projection_batch,projection_started=batch,began
                    return
                task=None
            try:
                if task is not None:
                    task.result()
                else:
                    result_journal.project_many(journal,db,[entry for _,entry in batch],engine)
            except sqlite3.OperationalError as exc:
                if not resilience.busy(exc):
                    raise
                now=time.monotonic()
                if not native_projection or now>=projection_fault:
                    if native_projection:
                        # A known-aborted PostgreSQL transaction is retried
                        # from its immutable receipts; do not amplify the
                        # collision with another synchronous ledger writer.
                        resilience.diagnostic(base,"Result journal batch projection",exc)
                        projection_fault=now+30
                    else:
                        resilience.incident(base,"Result journal batch projection",exc)
                if native_projection:
                    projection_retry=now+.1
                projection.observe(time.monotonic()-began,0)
                window.inflight=()
                return
            projection_retry=0
            projection.observe(time.monotonic()-began,len(batch),len(window.pending))
            for job,entry in batch:
                window.retire(job)
                flow_events.tally(base,"review_projected" if job.get("review_task") else "projected")
                if not job.get("review_task"):
                    flow_events.emit(base,"done",job)
                    if not continuous and "kind" not in job and job["number"]>frontier.OFFSET:
                        next_frontier=0
                    successes["Result commit"]=time.time()
            window.inflight=()

        rendered, next_edition, previous_selection = -1, 0, None
        next_publication_check=0
        def report(stage):
            if stopping():
                drain.report(base,"director",stage)

        @contextmanager
        def service(stage, workers=1):
            with ThreadPoolExecutor(workers) as pool:
                try:
                    yield pool
                finally:
                    report(stage)

        # Exit in reverse dependency order. Never release authority while
        # a worker, durable projection or directory barrier is outstanding.
        with ExitStack() as stack:
            enter=stack.enter_context
            enter(comparisons)
            if parallel:
                enter(parallel)
                enter(journal.sync_pool())
                from . import native_receipts
                if native_receipts.supported(db):
                    enter(journal.direct_pool())
            setup=enter(service("worktree preparation"))
            workers=enter(service("worker pool",64))
            editor=enter(service("editor"))
            analyst=enter(service("extraction"))
            knowledge=enter(service("knowledge exchange"))
            projector=enter(service("projector pool",4 if parallel else 1))
            derivations=enter(service("scientific derivation",len(projection_service.ANALYSIS_LANES) if parallel else 1))
            planning=enter(service("method planning"))
            reservoir=enter(service("historical learning"))
            publisher=enter(service("publisher"))
            diagnostics=enter(service("diagnostics"))
            if archive is not None:
                from .archive_integrity import Monitor
                archive_monitor=enter(Monitor(archive))
            else:
                archive_monitor=None
            archive_hold=False
            observer=enter(intelligence.Observer(base, continuous))
            supervisor=adaptive.Supervisor(base)
            if parallel:
                enter(supervisor.watchdog(diagnostics))
                window.split_budget=True
                comparisons.maintenance_pool=reservoir
                comparisons.native_projector=parallel
            if archive is not None:
                archive.check_fence(archive_admitted.generation)
            if operations is not None:
                operations.mark("Scheduler ready", "ready")
            if ready is not None:
                ready.set()
            while True:
                instrument.heartbeat()
                if stopping():
                    observer.stop.set()
                    supervisor.observation=None
                if parallel:
                    parallel.poll(projector,derivations)
                elif projection_task is not None and projection_task.done():
                    project_pending(projector)
                if running:
                    collect([future for future in running if future.done()],running)
                config = l.settings(db)
                mode = config["mode"]
                if archive_monitor is not None:
                    if not stopping() and not archive_hold:
                        try:
                            archive_admitted=archive_monitor.tick(archive_admitted)
                            if time.monotonic()>=archive_admitted.deadline:
                                raise RuntimeError("Archive physical scrub overdue")
                        except Exception as exc:
                            archive_hold=True
                            resilience.incident(base,"Archive integrity scrub",exc)
                    if stopping() or archive_hold:
                        archive_monitor.close()
                    if archive_hold and mode!="stopped":
                        l.control(db,{"mode":"stopped"})
                        mode="stopped"
                if stopping() and mode!="stopped":
                    report("stop admission")
                    l.control(db, {"mode": "stopped"})
                    mode="stopped"
                if mode=="stopped":
                    supervisor.observation=None
                    # Stop submitting new work immediately. Keep only receipt,
                    # derivation and final publication obligations in the drain.
                    if continuous:
                        comparisons._collect_steps()
                        comparisons.pending.clear()
                    if not parallel and window.pending:
                        project_pending(projector if continuous else None)
                    if stopping():
                        _report_drain(base,running,window,parallel,serial_trace)
                    if not running and not window.pending and not window.analysis:
                        break
                    _wait_for_completion(running,parallel,projection_task)
                    continue
                if parallel:
                    supervisor.tick(diagnostics,parallel,config["slots"],comparisons)
                observed("Research progress", comparisons.flush, db, running)
                if continuous:
                    observed("META scheduling", observer.tick, setup, mode)
                    now = time.monotonic()
                    if now >= next_recovery:
                        if now >= stable:
                            successes["Director"] = successes["Director restart"] = time.time()
                        successes.update(observer.recovered)
                        department(base, "Recovery tracking", reflection.resolve, db, successes)
                        next_recovery = now+10
                full = limit is not None and count >= limit
                if edition and edition.done():
                    if edition.exception() is not None:
                        resilience.incident(base, "Documentation", edition.exception())
                        previous_selection = None
                    else:
                        successes["Documentation"] = time.time()
                        if continuous:
                            previous_selection=edition.result()
                    edition = None
                if not edition and time.monotonic() >= next_edition:
                    generation = db.execute("SELECT generation FROM editorial").fetchone()[0]
                    if continuous:
                        edition=editor.submit(refresh_edition,base,previous_selection)
                    elif generation!=previous_selection:
                        edition=editor.submit(render,base)
                        previous_selection=generation
                    changed = rendered != generation
                    rendered = generation
                    # No editorial generation reads while an edition is busy
                    # or before its next eligible refresh.
                    next_edition = time.monotonic() + (15 if continuous else max(3, generation / 100) if changed else 3)
                # Public documentation is a separate service. Its cadence must
                # not depend on a free research slot, provisioning, an improvement
                # study, or successful receipt projection. Preserve the existing
                # running-only policy and yield to isolated timing comparisons.
                if publication is not None and publication.done():
                    if publication.exception() is not None:
                        observed("Publication",publication.result)
                    publication=None
                if (continuous and mode=="running" and not full and publication is None
                        and time.monotonic()>=next_publication_check
                        and not comparisons.review_drain
                        and not any(j.get("kind") in ("storage","memory") for j in running.values())):
                    next_publication_check=time.monotonic()+5
                    if (observed("Publication planning",pages.due,db)
                            and shutil.disk_usage(base).free>=512<<20):
                        publication=publisher.submit(pages.refresh,base)
                comparisons.publication_active=publication is not None and not publication.done()
                journal_ready=not journal_writes or result_journal.admission_ready(base)
                if (continuous and not full and shutil.disk_usage(base).free>=512<<20):
                    if mode=="running" and not stopping() and journal_ready:
                        observed("Discovery reservoir",comparisons.reservoir_tick,db,running,config["slots"])
                    comparisons.history_tick(reservoir,mode,running,config["slots"],len(window.pending)+len(window.analysis))
                if mode=="running" and not journal_ready:
                    comparisons.hold="Result journal disk reserve: waiting for free space"
                # Known-aborted native projection gets a short exclusive turn
                # against *new* admissions. Live workers and their immutable
                # receipt writes continue; non-conflicting services remain
                # independent. Resume admission as soon as a batch commits.
                window.review_headroom=0
                projection_recovering=not parallel and native_projection and projection.contested and bool(window.pending)
                if projection_recovering:
                    comparisons.hold="PostgreSQL result projection retry: admitting after durable commit"
                if (mode == "running" and not stopping() and not full and journal_ready and not projection_recovering
                        and (not journal_writes or execution.remaining(db,config["slots"])>0)):
                    if continuous and time.monotonic() >= next_frontier:
                        if exchange_task is None or exchange_task.done():
                            if exchange_task and exchange_task.exception():
                                resilience.incident(base,"Knowledge exchange",exchange_task.exception())
                            exchange_task=knowledge.submit(advance_exchange,base)
                        plan = observer.plan
                        reopen=plan if plan and plan.get("reopen") and plan is not last_reopen else None
                        if parallel:
                            if method_task is not None and method_task.done():
                                observed("Methods",method_task.result)
                                method_task=None
                            if method_task is None:
                                method_task=planning.submit(plan_methods,reopen)
                                last_reopen=plan if reopen else last_reopen
                        else:
                            observed("Methods", frontier.commission, db)
                            if reopen:
                                observed("META reconsideration", experiment.resume, db, plan)
                                last_reopen = plan
                        next_frontier = time.monotonic() + 5
                    pending = observed("Provisioning", prepare_ready, base, db, prepared, pending, setup)
                    if continuous:
                        if w.ROOT.parent==base/"versions":
                            observed("Technical lab provisioning", phase.tick, base, setup)
                        department(base, "Extraction", side.tick, base, db, setup, analyst)
                    if (pending is None and (study is None or study.done())
                            and time.monotonic() >= next_check):
                        if study and study.exception() is not None:
                            resilience.incident(base, "Improvement", study.exception())
                            observed("Improvement recovery", interrupted_improvement, db)
                        study = None
                        ticket = observed("Improvement planning", improvement.due, db)
                        if ticket is not None:
                            study = setup.submit(improvement.study, base, ticket)
                        next_check = time.monotonic() + 1
                    ready = {k for k, v in prepared.items() if v}
                    # A finite budget needs a common start. Continuous science
                    # must never wait for unrelated worktrees to finish setup.
                    if (limit is not None and not all(k in prepared for k, in db.execute(
                            "SELECT lab FROM labs WHERE enabled AND NOT paused"))):
                        ready.clear()
                    # Reserve a bounded META lane before ordinary admission, but
                    # yield to a heavy reservation and alternate at one slot.
                    if continuous and review_turn and not review_reserved and not comparisons.review_drain and not comparisons.review_reclaim and not any(
                            j.get("kind") in ("storage","memory") for j in running.values()):
                        jobs = admit_reviews(workers,running,config["slots"])
                        if jobs and config["slots"]==1:
                            review_turn = False
                    elif not review_turn and not running:
                        review_turn = True
                    # Alternate first choice under pressure. A heavy trial waiting
                    # for slots keeps priority as the active cohort drains.
                    reserved = False
                    admission_failed = False
                    if ready and study_turn and not stopping():
                        before = len(running)
                        observed("Research admission", comparisons.fill, db, workers, running, config["slots"], share=True)
                        if len(running)>before:
                            study_turn = False
                    while ready and not stopping() and (limit is None or count < limit):
                        if journal_writes and not result_journal.admission_ready(base):
                            comparisons.hold="Result journal disk reserve: waiting for free space"
                            admission_failed=True
                            break
                        if shutil.disk_usage(base).free < 512 << 20:
                            l.control(db, {"mode": "paused"})
                            with db:
                                l.event(db, "Paused at the 512 MiB free-space reserve")
                            break
                        try:
                            job = l.claim(db, ready, observer.plan, report_wait=True)
                            successes["Assignment"] = time.time()
                        except sqlite3.OperationalError as exc:
                            if not resilience.busy(exc) or not continuous:
                                raise
                            if native_projection:
                                now=time.monotonic()
                                if now>=native_contention.get("Assignment",0):
                                    resilience.diagnostic(base,"Assignment",exc)
                                    native_contention["Assignment"]=now+30
                            else:
                                resilience.incident(base, "Assignment", exc)
                            admission_failed = True
                            break
                        if isinstance(job,l.Reservation):
                            reserved, study_turn = True, False
                            comparisons.hold = f"Reserving {job.slots} slots for {job.lab} as current work finishes"
                            break
                        if not job:
                            break
                        study_turn = True
                        if journal_writes:
                            future = workers.submit(perform_journalled, journal, prepared[job["lab"]], job, engine)
                        else:
                            future = workers.submit(perform, prepared[job["lab"]], job, engine)
                        running[future] = job
                        flow_events.emit(base, "start", job)
                        count += 1
                    review_reserved = reserved
                    if not reserved and not stopping():
                        science_pass=observed("Research admission",admit_science,workers,running,config["slots"])
                        # Work-conserving second pass: scientific admission had
                        # first refusal, so only residual safe slots are loaned.
                        # Never renew a loan while a heavy/timed cohort drains,
                        # memory has to be returned, or admission was uncertain.
                        if (continuous and science_pass and not admission_failed
                                and not comparisons.review_drain and not comparisons.review_reclaim
                                and (limit is None or count<limit)
                                and sum(j["cost"] for j in running.values())<config["slots"]
                                and not any(j.get("kind") in ("storage","memory") for j in running.values())):
                            borrowed = admit_reviews(workers,running,config["slots"],elastic=True)
                            if borrowed and config["slots"]==1:
                                review_turn = False
                # Observe existing futures and the META monitor without extra
                # processes or ledger transactions. These are outside the pool.
                flow_events.services(base,
                    meta=bool(observer.thread and observer.thread.is_alive()),
                    extraction=bool(side.pending and not side.pending.done()),
                    provisioning=bool((pending and not pending[1].done()) or
                                      (phase.future and not phase.future.done()) or
                                      (observer.pending and not observer.pending.done())),
                    editorial=bool(edition and not edition.done()),
                    improvement=bool(study and not study.done()),
                    publishing=bool(publication and not publication.done()))
                if parallel:
                    parallel.poll(projector,derivations)
                elif continuous:
                    project_pending(projector)
                elif window.pending:
                    project_pending()
                if running or window.pending or window.analysis:
                    _wait_for_completion(running,parallel,projection_task)
                    continue
                if mode == "stopped" or full:
                    break
                if pending and mode == "running":
                    time.sleep(0.05)
                    continue
                if not parallel and mode == "running" and journal_ready and observed("Methods", frontier.commission, db):
                    continue
                if not continuous:
                    break
                time.sleep(1)
            if edition:
                report("edition join")
                observed("Documentation", edition.result)
            report("final edition")
            if rendered != db.execute("SELECT generation FROM editorial").fetchone()[0]:
                with instrument.stages(report):
                    observed("Documentation", render, base)
            report("META observer")
        report("final ledger event")
        with db:
            if l.settings(db)["mode"] == "running":
                db.execute("UPDATE director SET mode='stopped'")
            l.event(db, f"Director drained · {count} assignments")
        drain.clear(base,"director")
        return count


def checkpoint(base):
    from . import backend
    if backend.name(base)=="postgresql":
        from .operational_storage import checkpoint as native_checkpoint
        return native_checkpoint(base)
    root = w.private(base, "checkpoints")
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        target = Path(tmp) / "snapshot.db"
        with closing(l.connect(base)) as source, closing(sqlite3.connect(target)) as dest:
            source.backup(dest)
            if dest.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("invalid checkpoint")
        path = root / f"{time.time_ns()}.db"
        os.replace(target, path)
    return path
