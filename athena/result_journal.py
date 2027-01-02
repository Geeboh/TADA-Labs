"""Partitioned, durable result spool (Linux, local lab-owned filesystem).

Each receipt is an immutable, independently published segment. No SQLite
transaction or shared Python mutex is needed to publish. SQLite remains the
authoritative scheduler and verified evidence projection. A segment is retired
only after FULL-synchronous projection, or an exact matching durable receipt.
"""
from hashlib import sha256
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import closing, contextmanager
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import stat
import tempfile
import time

from . import instrument, native_receipts, research, workspace

PARTITIONS = 48
MAX_RECORD = 8 << 20
# Leave room for all 64 executor threads to publish a maximum-sized receipt,
# in addition to the existing director's 512 MiB free-space reserve.
PUBLICATION_FLOOR = 512 << 20
RESERVE = PUBLICATION_FLOOR + 64 * MAX_RECORD
DIRECTORY = "result-journal-v1"
FLAG = "ATHENA_RESULT_JOURNAL"
NAME = re.compile(r"[0-9a-f]{64}\.json")



def admission_ready(base):
    # The journal keeps its aggregate 64-receipt reserve even at low occupancy.
    return shutil.disk_usage(base).free >= RESERVE + MAX_RECORD


class JournalError(RuntimeError):
    """Never mark a claim failed or requeue it on an ambiguous journal error."""


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True, allow_nan=False).encode("ascii")


def digest(data):
    return sha256(data).hexdigest()


def decode_record(raw,key=None):
    """Strict canonical receipt verification shared by both durable stores."""
    try:
        if not isinstance(raw,bytes) or not 0<len(raw)<=MAX_RECORD:
            raise JournalError("Invalid receipt size")
        record=json.loads(raw)
        if (not isinstance(record,dict) or set(record)!={"version","key","body","sha256"}
                or record["version"]!=1 or not isinstance(record["key"],str)
                or not 0<len(record["key"])<=1024 or (key is not None and key!=record["key"])
                or raw!=encode(record)
                or record["sha256"]!=digest(encode([1,record["key"],record["body"]]))):
            raise JournalError("Receipt integrity or routing mismatch")
        return record
    except (ValueError,TypeError,KeyError,UnicodeError,OverflowError,RecursionError) as exc:
        raise JournalError("Cannot verify receipt") from exc


def private_directory(path, *, create=True):
    if create:
        path.mkdir(mode=0o700, exist_ok=True)
    info = path.lstat()
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid()
            or info.st_mode & 0o022):
        raise JournalError("Unsafe journal directory")
    return path


def sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def sync_partitions(paths, pool, stage, flush):
    """Join every submitted fsync, even on submission or device failure.

    The caller owns ordering relative to parent directories and SQL. Count
    actual partition flushes separately from elapsed wall time at the barrier.
    """
    if not paths:
        return
    instrument.stage(stage)
    sync = instrument.measured(stage)(flush)
    if pool is None or len(paths) == 1:
        for path in sorted(paths):
            sync(path)
        return
    pending = []
    try:
        for path in sorted(paths):
            pending.append(pool.submit(sync, path))
    finally:
        wait(pending)
    for task in pending:
        task.result()


class Journal:
    def __init__(self, base):
        self._sync_pool = None
        self._direct_pool = None
        self.base = Path(base)
        self.root = private_directory(self.base / DIRECTORY)
        self.partitions = tuple(private_directory(self.root / f"{i:02d}")
                                for i in range(PARTITIONS))
        # Persist new directory entries before acknowledging any receipt.
        sync_directory(self.root)
        sync_directory(self.base)

    @contextmanager
    def sync_pool(self):
        """One shared pool for the lifetime of native projection workers."""
        if self._sync_pool is not None:
            raise JournalError("Journal sync pool already active")
        with ThreadPoolExecutor(max_workers=4, thread_name_prefix="athena-fsync") as pool:
            self._sync_pool = pool
            try:
                yield self
            finally:
                self._sync_pool = None

    @contextmanager
    def direct_pool(self):
        """Enable the qualified PostgreSQL inbox for this director run."""
        if self._direct_pool is not None:
            raise JournalError("Native receipt inbox already active")
        with native_receipts.Pool(self.base) as pool:
            self._direct_pool=pool
            try:
                yield self
            finally:
                self._direct_pool=None

    def direct_status(self):
        return self._direct_pool.status() if self._direct_pool is not None else None

    def read_prepared(self,entry):
        if entry.record is None:
            return self.read(entry.path)
        record=decode_record(entry.record)
        if self.path(record["key"])!=entry.path or record["sha256"]!=entry.sha256:
            raise JournalError("Prepared native receipt differs from its identity")
        return record

    def path(self, key):
        if not isinstance(key, str) or not key or len(key) > 1024:
            raise JournalError("Invalid journal key")
        h = digest(key.encode("utf-8"))
        return self.partitions[int(h[:16], 16) % PARTITIONS] / (h + ".json")

    def read(self, path):
        """Bounded, canonical, checksummed immutable segment with route check."""
        path = Path(path)
        try:
            if path.parent not in self.partitions or not NAME.fullmatch(path.name):
                raise JournalError("Invalid journal segment path")
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, "rb") as stream:
                info = os.fstat(stream.fileno())
                if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                        or info.st_mode & 0o022 or not 0 < info.st_size <= MAX_RECORD):
                    raise JournalError("Unsafe journal segment")
                raw = stream.read(MAX_RECORD + 1)
            if len(raw) != info.st_size or len(raw) > MAX_RECORD:
                raise JournalError("Changed journal segment")
            record = decode_record(raw)
            if self.path(record["key"]) != path:
                raise JournalError("Journal segment routing mismatch")
            return record
        except (OSError, ValueError, TypeError, KeyError, UnicodeError) as exc:
            raise JournalError("Cannot verify journal segment") from exc

    def append(self, key, body):
        """Publish once, returning only after file and directory fsync."""
        path = self.path(key)
        temporary = None
        try:
            raw = encode(dict(version=1, key=key, body=body,
                              sha256=digest(encode([1, key, body]))))
            if len(raw) > MAX_RECORD:
                raise JournalError("Journal receipt exceeds bounded record size")
            if shutil.disk_usage(self.base).free < PUBLICATION_FLOOR + len(raw):
                raise JournalError("Journal free-space reserve reached")
            fd, name = tempfile.mkstemp(prefix=".pending-", dir=path.parent)
            temporary = Path(name)
            with os.fdopen(fd, "wb") as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            # Hard-link publication is atomic and cannot overwrite existing
            # evidence, even if independent producers race for the same key.
            try:
                os.link(temporary, path, follow_symlinks=False)
            except FileExistsError:
                if encode(self.read(path)) != raw:
                    raise JournalError("Conflicting receipt for the same claim")
            temporary.unlink()
            temporary = None
            # One directory fsync persists the published name and removal of
            # the temporary name. No success is returned before this point.
            sync_directory(path.parent)
            return path
        except (OSError, ValueError, TypeError, UnicodeError) as exc:
            raise JournalError("Journal publication not acknowledged") from exc
        finally:
            if temporary is not None:
                # A killed process may leave an unacknowledged .pending file.
                # Never treat that as a published receipt.
                try:
                    temporary.unlink(missing_ok=True)
                    sync_directory(path.parent)
                except OSError as exc:
                    raise JournalError("Cannot clean temporary journal link") from exc

    def pending(self):
        """Only atomically published segments are eligible for replay."""
        for partition in self.partitions:
            for path in sorted(partition.iterdir()):
                if NAME.fullmatch(path.name):
                    yield path
                elif not path.name.startswith(".pending-"):
                    raise JournalError("Unexpected journal directory entry")

    def retire(self, path, record):
        self.retire_many([(path,record)])

    @instrument.measured("Journal retirement")
    def retire_many(self, records):
        """Verify every acknowledged segment before deletion; sync each touched partition once."""
        records=list(records)
        if len({path for path,_ in records})!=len(records):
            raise JournalError("Duplicate journal retirement")
        for path,record in records:
            if self.read(path)!=record:
                raise JournalError("Journal segment changed before acknowledgement")
        touched=set()
        try:
            for path,_ in records:
                path.unlink()
                touched.add(path.parent)
        except OSError as exc:
            raise JournalError("Cannot retire projected receipt") from exc
        finally:
            try:
                sync_partitions(touched, self._sync_pool, "Sync journal partitions", sync_directory)
            except OSError as exc:
                raise JournalError("Cannot sync projected receipt retirement") from exc


def open_existing(base):
    root = Path(base) / DIRECTORY
    enabled = os.environ.get(FLAG, "on")
    if enabled not in ("on", "off"):
        raise JournalError(f"{FLAG} must be on or off")
    # Even after disabling new writes, replay any pending prior receipts.
    return Journal(base) if enabled == "on" or root.exists() or root.is_symlink() else None


def claim_key(job):
    # ledger.claim returns the PRE-increment attempts counter.
    return f'trial:{job["id"]}:{job["attempts"] + 1}'


@instrument.measured("Result journal publication")
def publish(journal, job, engine, result):
    try:
        return journal.append(claim_key(job), dict(job=job, engine=engine,
                              runtime=workspace.ROOT.name, result=result))
    except JournalError:
        raise
    except Exception as exc:
        raise JournalError("Unacknowledged result publication") from exc


def task_key(kind,job):
    if kind=="trial":
        return claim_key(job)
    if kind=="study":
        return f'study:{job["id"]}:{job["stamp"]}'
    if kind=="review":
        return f'review:{job["id"]}:{job["digest"]}:{job["policy"]}:{job["attempt"]}'
    raise JournalError("Unknown result lane")


@dataclass(frozen=True)
class Prepared:
    # In-memory capability supplied by the trusted local worker, never loaded
    # from JSON. The projector compares the complete record digest.
    path: Path
    sha256: str
    validation: object
    finished: float
    # Native records are immutable byte strings acknowledged by the shared
    # inbox writer. The projector independently checks the committed SQL row.
    record: bytes | None = None
    learning: object = None
    learning_keys: frozenset | None = None


@instrument.measured("Receipt validation")
def prepare(journal, db, path, engine):
    from . import ledger, work_queue, timed_studies, trial_review
    record=journal.read(path)
    body=record["body"]
    kind=body.get("kind","trial")
    job,result=body["job"],body["result"]
    if (body["engine"]!=engine or body["runtime"]!=workspace.ROOT.name
            or record["key"]!=task_key(kind,job)):
        raise JournalError("Receipt belongs to another engine, runtime or claim")
    validation=validate(db,kind,job,result)
    learning=_learning(kind,job,result)
    return Prepared(path,record["sha256"],validation,time.monotonic(),learning=learning)


def _learning(kind,job,result):
    from . import discovery, discovery_frontier
    if kind=="study" and job.get("topic")==discovery.TOPIC and job.get("kind")=="phase":
        try:
            return discovery_frontier.prepare_learning(job,result,result["decision"])
        except Exception:
            # Advisory precomputation cannot prevent durable storage of a
            # validated measurement. Derivation reruns the same plan under
            # its ordinary transaction and retains the receipt on failure.
            instrument.emit("Scientific proposal precomputation",0,error=True)


def _learning_keys(job,planned):
    """Conservative pure footprint for independently prepared discovery writes.

    Include *potential* scale leads even if their contribution is duplicate
    or below threshold, and the source condition/group. Unknown work remains
    serial. Keys are private in-memory scheduling data, not exported.
    """
    if planned is None:
        return None
    from . import discovery as d, discovery_frontier as f
    try:
        p=job["params"]
        keys={("job",job["id"]),("group",f.merit_group(p)[0]),("signature",f.signature(p))}
        for candidate,_,_,_ in planned:
            if candidate is not None:
                keys.add(("signature",f.signature(candidate)))
        for extent in (p["size"]*2,p["size"]//2):
            if extent in d.SIZES and max(p["a"][0],p["b"][0])<=extent:
                candidate=d.recipe(p["family"],extent,p["stress"],p["objective"],p["a"],p["b"])
                if candidate is not None:
                    keys.add(("signature",f.signature(candidate)))
        return frozenset(keys)
    except Exception:
        # Optional scheduling metadata cannot affect a durable receipt.
        return None


@instrument.measured("Receipt replay verification")
def validate(db,kind,job,result):
    from . import ledger, work_queue, timed_studies, trial_review
    if kind=="trial":
        return ledger.validate_result(db,job,result)
    if kind=="study":
        return (work_queue.outcome if job["kind"]=="phase" else timed_studies.outcome)(job,result)
    if kind=="review":
        if (job["policy"]!=trial_review.POLICY or not isinstance(result,list) or len(result)!=2
                or result[0] not in ("verified","escalated","superseded") or not isinstance(result[1],str)
                or len(result[1])>400):
            raise ValueError("Invalid META result")
        return tuple(result)
    raise JournalError("Unknown result lane")


def stage(journal,kind,job,engine,result):
    """Observe result intake without changing validation or receipt authority."""
    from . import flow_events
    with flow_events.intake(journal.base,job):
        entry=_stage(journal,kind,job,engine,result)
        flow_events.tally(journal.base,"verification_durable" if kind=="review" else "durable")
        return entry


def _stage(journal,kind,job,engine,result):
    """Validate off the admission loop, then publish a bounded, durable receipt."""
    if kind=="review":
        result=list(result)
    # Read-only connection: no schema operations or writer admission.
    unavailable=None
    try:
        from . import ledger, frontier
        if kind=="trial" and job["number"]>frontier.OFFSET:
            with closing(ledger.connect(journal.base,read_only=True,timeout=2)) as db:
                validation=validate(db,kind,job,result)
        else:
            validation=validate(None,kind,job,result)
    except sqlite3.Error as exc:
        if journal._direct_pool is not None and not native_receipts.availability(exc):
            raise JournalError("Native receipt validation integrity or authority failure") from exc
        # Preserve the completed computation for replay; never requeue a claim
        # merely because the verifier's database read was unavailable.
        unavailable=exc
    learning=_learning(kind,job,result) if unavailable is None else None
    body=dict(job=job,engine=engine,runtime=workspace.ROOT.name,result=result)
    if kind!="trial":
        body["kind"]=kind
    key=task_key(kind,job)
    expected=digest(encode([1,key,body]))
    raw=encode(dict(version=1,key=key,body=body,sha256=expected))
    if len(raw)>MAX_RECORD:
        raise JournalError("Result receipt exceeds bounded record size")
    direct=journal._direct_pool
    if direct is not None and unavailable is None and direct.publish(key,expected,raw):
        return Prepared(journal.path(key),expected,validation,time.monotonic(),raw,learning,_learning_keys(job,learning))
    # A failed native write must never masquerade as durable success. Keep
    # the exact record as a bounded local receipt for restart/online replay.
    path=publish(journal,job,engine,result) if kind=="trial" else journal.append(key,body)
    if journal.read(path)["sha256"]!=expected:
        raise JournalError("Published result differs from validated result")
    if direct is not None:
        direct.fallback()
        instrument.emit("Native inbox local fallback",0)
    if unavailable is not None:
        raise JournalError("Verification database unavailable; receipt retained for replay") from unavailable
    return Prepared(path,expected,validation,time.monotonic(),learning=learning)


@instrument.measured("Independent trial verification and receipt")
def perform_review(journal,base,job,engine):
    from . import trial_review
    result=trial_review.perform(base,job)
    return stage(journal,"review",job,engine,result)


def perform_study(journal,kind,base,job,lock,progress,session):
    from . import research_worker,timed_studies
    if kind=="phase":
        result=(research_worker.perform(base,job,lock,progress,retain_success=False)
                if journal._direct_pool is not None else research_worker.perform(base,job,lock,progress))
    else:
        result=timed_studies.perform(base,job,lock,progress,session)
    if result is None:
        return None
    try:
        return stage(journal,"study",job,workspace_engine(journal),result)
    except Exception as exc:
        # Preserve any completed follow-up for recovery if its normal
        # acknowledgement failed. The durable fallback does not clear errors.
        if kind=="phase" and journal._direct_pool is not None:
            try:
                research_worker.retain_report(base,job,result)
            except Exception:
                raise JournalError("Unacknowledged study and report retention failed") from exc
        raise


def workspace_engine(journal):
    from . import research
    return research.engine()


def _identity(record,prepared,engine):
    body=record["body"]
    kind=body.get("kind","trial")
    job=body["job"]
    if (record["sha256"]!=prepared.sha256 or body["engine"]!=engine
            or body["runtime"]!=workspace.ROOT.name or record["key"]!=task_key(kind,job)):
        raise JournalError("Receipt changed or belongs to another claim")


def _study_claim(held,job):
    from . import work_queue
    if held is None:
        raise JournalError("Unknown study claim")
    actual=work_queue.unpack(held)
    immutable=("id","revision","kind","topic","programme","title","metric","question",
               "params","parent","depth","atlas","owner","state","attempts","stamp","lab_pin","started")
    if actual["state"]!="running" or any(actual[k]!=job[k] for k in immutable):
        raise JournalError("Study receipt differs from durable claim")


def _deferred_study(row,job,result,prepared):
    from . import work_queue
    values,reason,children=prepared.validation
    actual=work_queue.unpack(row) if row else None
    immutable=("id","revision","kind","topic","programme","title","metric","question",
               "params","parent","depth","atlas","owner","attempts","stamp","lab_pin","started")
    if (not actual or actual["state"]!="done" or actual["report"]!=result["id"]
            or any(actual[k]!=job[k] for k in immutable)
            or [actual["a"],actual["b"]]!=list(values)
            or actual["reason"]!=reason[:300]):
        raise JournalError("Deferred study evidence changed")
    return values,children


def _apply(db,record,prepared,engine,defer_analysis=False,lock_claim=False,accumulate=None):
    from . import ledger, work_queue, trial_review, frontier
    _identity(record,prepared,engine)
    body=record["body"]
    kind=body.get("kind","trial")
    job,result=body["job"],body["result"]
    key=record["key"]
    if lock_claim:
        instrument.stage("Lock receipt claim")
        # Trial updates and META invalidation use the same lock order:
        # source trial first, then its review row. Study claims are disjoint.
        table="research_jobs" if kind=="study" else "trials"
        db.execute("SELECT id FROM "+table+" WHERE id=? FOR UPDATE",(job["id"],)).fetchone()
        if kind=="review":
            db.execute("SELECT trial FROM meta_trial_reviews WHERE trial=? AND digest=? AND policy=? FOR UPDATE",
                       (job["id"],job["digest"],job["policy"])).fetchone()
    instrument.stage("Recheck receipt identity")
    ack=db.execute("SELECT sha256 FROM projected_receipts WHERE key=?",(key,)).fetchone()
    marker="analysis-pending:"+key
    pending=db.execute("SELECT sha256 FROM projected_receipts WHERE key=?",(marker,)).fetchone() if ack else None
    if ack:
        if ack[0]!=record["sha256"]:
            raise JournalError("Conflicting projected receipt")
        if pending:
            if pending[0]!=ack[0]:
                raise JournalError("Conflicting pending analysis")
            if defer_analysis:
                return False,True
            if kind=="trial":
                row=db.execute("SELECT state,attempts,revision,lab,number,digest,result,review FROM trials WHERE id=?",(job["id"],)).fetchone()
                if (not row or (row["state"],row["attempts"],row["revision"],row["lab"],row["number"],row["digest"],row["result"])!=
                    ("done",job["attempts"]+1,job["revision"],job["lab"],job["number"],research.digest(result),research.dump(result))):
                    raise JournalError("Deferred trial evidence changed")
                if row["review"]!="rejected":
                    instrument.stage("Derive trial follow-ups")
                    ledger.analyze_result(db,job,result,prepared.validation)
            elif kind=="study":
                row=db.execute("SELECT * FROM research_jobs WHERE id=?",(job["id"],)).fetchone()
                values,children=_deferred_study(row,job,result,prepared)
                instrument.stage("Derive study leads and merit")
                work_queue.analyze_result(db,job,values,children,result["id"],result,planned=prepared.learning,accumulate=accumulate)
            else:
                raise JournalError("Unexpected deferred analysis lane")
            db.execute("DELETE FROM projected_receipts WHERE key=?",(marker,))
        return False,False
    newly_applied=True
    deferred=False
    if kind=="trial":
        instrument.stage("Verify and apply trial")
        row=db.execute("SELECT state,attempts,revision,lab,number,digest,result FROM trials WHERE id=?",
                         (job["id"],)).fetchone()
        if (row is None or (row["attempts"],row["revision"],row["lab"],row["number"])
                != (job["attempts"]+1,job["revision"],job["lab"],job["number"])):
            raise JournalError("Stale or unknown journal claim")
        if row["state"]=="running":
            if defer_analysis and job["number"]<=frontier.OFFSET:
                ledger.commit_result(db,job,result)
                deferred=True
            else:
                ledger.apply_result(db,job,result,prepared.validation)
        elif row["state"]!="done" or (row["digest"],row["result"])!=(research.digest(result),research.dump(result)):
            raise JournalError("Projected result does not match retained receipt")
        else:
            newly_applied=False
    elif kind=="study":
        instrument.stage("Verify and apply study")
        held=db.execute("SELECT * FROM research_jobs WHERE id=?",(job["id"],)).fetchone()
        _study_claim(held,job)
        values,reason,children=prepared.validation
        if defer_analysis and job["kind"]=="phase":
            work_queue.commit_result(db,job,values,reason,result["id"])
            deferred=True
        else:
            work_queue.apply_result(db,job,values,reason,children,result["id"],evidence=result)
    elif kind=="review":
        instrument.stage("Verify and apply trial review")
        held=db.execute("""SELECT 1 FROM meta_trial_reviews WHERE trial=? AND digest=? AND policy=?
               AND attempts=? AND state='running'""",(job["id"],job["digest"],job["policy"],job["attempt"])).fetchone()
        if not held:
            raise JournalError("Stale or unknown META claim")
        trial_review.apply_result(db,job,*prepared.validation)
    else:
        raise JournalError("Unknown result lane")
    db.execute("INSERT INTO projected_receipts VALUES(?,?)",(key,record["sha256"]))
    if deferred:
        db.execute("INSERT INTO projected_receipts VALUES(?,?)",(marker,record["sha256"]))
    return newly_applied,deferred


def _known(db,keys):
    # A bounded indexed lookup for a whole batch. Acknowledgments observed
    # before archive validation are never treated as write authority.
    wanted=[key for k in keys for key in (k,"analysis-pending:"+k)]
    return {key:(checksum,obj) for key,checksum,obj in db.execute(
        """SELECT p.key,p.sha256,e.object_sha256 FROM projected_receipts p
           LEFT JOIN evidence_objects e ON e.key=p.key WHERE p.key IN ("""
        +",".join("?" for _ in wanted)+")",wanted)}


def _native_phase(db,verified,engine):
    """Apply fresh, ordinary phase results in a bounded native transaction.

    Lock all source identities in stable order before checking acknowledgments.
    Replays and mixed batches always use the normal idempotent path. Deriving
    science remains a separate SERIALIZABLE transaction with receipt validation.
    """
    if not all(record["body"].get("kind")=="study" and
               record["body"]["job"]["kind"]=="phase" for _,record,_,_ in verified):
        return
    ids=[record["body"]["job"]["id"] for _,record,_,_ in verified]
    if len(set(ids))!=len(ids):
        raise JournalError("Repeated phase claim")
    instrument.stage("Lock study claims")
    rows=db.execute("SELECT * FROM research_jobs WHERE id IN ("+",".join("?" for _ in ids)
                    +') ORDER BY id COLLATE "C" FOR UPDATE',ids)
    held={row["id"]:row for row in rows}
    if _known(db,[record["key"] for _,record,_,_ in verified]):
        return
    instrument.stage("Verify study claims")
    results=[]
    receipts=[]
    for _,record,prepared,_ in verified:
        _identity(record,prepared,engine)
        job=record["body"]["job"]
        _study_claim(held.get(job["id"]),job)
        values,reason,_=prepared.validation
        a,b=values
        results.extend((job["id"],job["stamp"],job["revision"],time.time(),
                        reason[:300],a,b,record["body"]["result"]["id"]))
        key=record["key"]
        receipts.extend((key,record["sha256"],"analysis-pending:"+key,record["sha256"]))
    instrument.stage("Write study results")
    row="(?::text,?::bigint,?::text,?::double precision,?::text,?::double precision,?::double precision,?::text)"
    updated=db.execute("""UPDATE research_jobs AS j SET state='done',step=4,finished=v.finished,
         reason=v.reason,a=v.a,b=v.b,report=v.report FROM (VALUES """+
         ",".join([row]*len(ids))+""") AS v(id,stamp,revision,finished,reason,a,b,report)
         WHERE j.id=v.id AND j.stamp=v.stamp AND j.revision=v.revision AND j.state='running'""",results)
    if updated.rowcount!=len(ids):
        raise JournalError("Duplicate or stale research receipt")
    db.execute("INSERT INTO projected_receipts(key,sha256) VALUES "+",".join(["(?,?)"]*(2*len(ids))),receipts)
    return [(True,True)]*len(ids)


def _native_analysis(db,verified,engine):
    """Apply homogeneous discovery derivations atomically in one snapshot.

    Batch reads, lock/recheck the exact claim and digest, and batch receipt
    marker retirement. The merit accumulator keeps original ordered updates.
    Anything mixed, replayed or not prepared uses the full ordinary path.
    """
    from . import discovery, discovery_frontier
    if not all(rec["body"].get("kind")=="study" and
               rec["body"]["job"]["topic"]==discovery.TOPIC and
               rec["body"]["job"]["kind"]=="phase" for _,rec,_,_ in verified):
        return
    keys=[rec["key"] for _,rec,_,_ in verified]
    known=_known(db,keys)
    for _,rec,prepared,_ in verified:
        _identity(rec,prepared,engine)
        if rec["key"] not in known or "analysis-pending:"+rec["key"] not in known:
            return
        if any(known[k][0]!=rec["sha256"] for k in (rec["key"],"analysis-pending:"+rec["key"])):
            raise JournalError("Conflicting pending analysis")
    ids=[rec["body"]["job"]["id"] for _,rec,_,_ in verified]
    if len(set(ids))!=len(ids):
        raise JournalError("Repeated scientific claim")
    instrument.stage("Recheck receipt identity")
    rows=db.execute("SELECT * FROM research_jobs WHERE id IN ("+
                    ",".join("?" for _ in ids)+') ORDER BY id COLLATE "C" FOR UPDATE',ids)
    held={row["id"]:row for row in rows}
    observations=[]
    for _,rec,prepared,_ in verified:
        job,result=rec["body"]["job"],rec["body"]["result"]
        values,children=_deferred_study(held.get(job["id"]),job,result,prepared)
        if children:
            return
        observations.append((job,result,prepared.learning))
    instrument.stage("Derive study leads and merit")
    discovery_frontier.learn_many(db,observations)
    markers=["analysis-pending:"+key for key in keys]
    changed=db.execute("DELETE FROM projected_receipts WHERE key IN ("+
                       ",".join("?" for _ in markers)+")",markers)
    if changed.rowcount!=len(markers):
        raise JournalError("Missing deferred analysis marker")
    return [(False,False)]*len(keys)


def _check_references(db,verified,archived):
    new=[(record["key"],obj) for path,record,_,obj in verified if path not in archived]
    if new:
        db.execute("INSERT OR IGNORE INTO evidence_objects(key,object_sha256) VALUES "+
                   ",".join(["(?,?)"]*len(new)),[v for row in new for v in row])
    expected={record["key"]:obj for _,record,_,obj in verified}
    actual=dict(db.execute("SELECT key,object_sha256 FROM evidence_objects WHERE key IN ("+
                           ",".join("?" for _ in expected)+")",tuple(expected)))
    if actual!=expected:
        raise JournalError("Conflicting archive reference")


@instrument.measured("Result journal projection")
def project_many(journal,db,receipts,engine,*,defer_analysis=False):
    """Validate outside the WAL writer lock; atomically project a bounded batch."""
    if not receipts or len(receipts)>32:
        raise JournalError("Invalid journal projection batch")
    if db.execute("PRAGMA synchronous").fetchone()[0]<2:
        raise JournalError("Journal projection requires FULL SQLite synchronous mode")
    from .evidence_store import Store
    from . import frontier
    instrument.stage("Check journal segments")
    verified=[]
    archived={}
    began=time.monotonic()
    try:
        segments=[]
        files=set()
        direct={}
        for entry in receipts:
            path=entry.path if isinstance(entry,Prepared) else entry
            record=journal.read_prepared(entry) if isinstance(entry,Prepared) else journal.read(path)
            segments.append((entry,path,record))
            if isinstance(entry,Prepared) and entry.record is not None:
                direct[record["key"]]=(record["sha256"],entry.record.decode("ascii"))
            else:
                files.add(path)
        keys=[record["key"] for _,_,record in segments]
        if len(set(keys))!=len(keys):
            raise JournalError("Duplicate journal projection")
        instrument.stage("Read receipt acknowledgments")
        known=_known(db,keys)
        # An uncertain native COMMIT may also have produced a fallback file.
        # In this case the original SQL record is the evidence object.
        retained=native_receipts.load(db,[record["key"] for _,path,record in segments if path in files])
        for _,path,record in segments:
            key=record["key"]
            if key in retained:
                expected=record["sha256"],encode(record).decode("ascii")
                if retained[key]!=expected:
                    raise JournalError("Conflicting local and native receipt")
                direct[key]=expected
        instrument.stage("Verify journal evidence")
        # Native receipts need no filesystem object. Existing legacy archive
        # references still verify the exact acknowledged file.
        file_segments=[(path,record) for _,path,record in segments
                       if record["key"] not in direct or known.get(record["key"],(None,None))[1]]
        archive=None
        if file_segments:
            existing=all("analysis-pending:"+record["key"] in known or record["key"] in direct
                         for _,record in file_segments)
            if existing:
                instrument.stage("Verify archived objects")
            archive=Store(journal.base,read_only=existing)
        for entry,path,record in segments:
            ack=known.get(record["key"])
            marker=known.get("analysis-pending:"+record["key"])
            native=record["key"] in direct
            if (marker and not native) or (native and ack and ack[1]):
                raw=encode(record)
                if not ack or not ack[1] or ack[1]!=digest(raw) or archive.get(ack[1])!=raw:
                    raise JournalError("Deferred analysis archive differs from acknowledged evidence")
                archived[path]=ack[1]
            prepared=(entry if isinstance(entry,Prepared) else
                      Prepared(path,record["sha256"],None,time.monotonic()) if ack and not marker else prepare(journal,db,path,engine))
            verified.append((path,record,prepared))
        # One fsync per touched hash partition, only on the legacy path.
        local=[(path,encode(record)) for path,record,_ in verified if path not in archived and record["key"] not in direct]
        instrument.stage("Link and sync evidence archive")
        objects=iter(archive.put_many(local,pool=journal._sync_pool) if local else [])
        verified=[(*item,archived[item[0]] if item[0] in archived else
                   None if item[1]["key"] in direct else next(objects)) for item in verified]
        instrument.emit("Projection validation and archive",time.monotonic()-began)
        began=time.monotonic()
        narrow=defer_analysis and getattr(db,"concurrent",False) and all(
            body.get("kind","trial")=="review" or
            (body.get("kind","trial")=="study" and body["job"]["kind"]=="phase") or
            (body.get("kind","trial")=="trial" and body["job"]["number"]<=frontier.OFFSET)
            for _,record,_,_ in verified for body in (record["body"],))
        instrument.stage("Wait for writer admission")
        with db:
            if narrow:
                db.begin_receipts()
            else:
                db.execute("BEGIN IMMEDIATE")
            # Verify the committed native bytes while locking their rows
            # for the same transaction that acknowledges the projection.
            instrument.stage("Verify native receipt objects")
            actual=native_receipts.load(db,keys,lock=True)
            if any(actual.get(key)!=value for key,value in direct.items()):
                raise JournalError("Native receipt missing or changed")
            for _,record,_,_ in verified:
                key=record["key"]
                if key in actual and actual[key]!=(record["sha256"],encode(record).decode("ascii")):
                    raise JournalError("Conflicting committed native receipt")
            instrument.stage("Apply ledger results")
            applied=(_native_phase(db,verified,engine) if narrow else
                     _native_analysis(db,verified,engine) if not defer_analysis and getattr(db,"concurrent",False) else None)
            if applied is None:
                from . import discovery, discovery_frontier
                accumulate=[] if not defer_analysis and all(
                    rec["body"].get("kind")=="study" and rec["body"]["job"].get("topic")==discovery.TOPIC
                    and "analysis-pending:"+rec["key"] in known
                    for _,rec,_,_ in verified) else None
                applied=[_apply(db,record,prepared,engine,defer_analysis,narrow,accumulate)
                         for _,record,prepared,_ in verified]
                if accumulate:
                    instrument.stage("Commit scientific leads")
                    discovery_frontier._leads(db,accumulate)
            instrument.stage("Check archive references")
            references=[item for item in verified if item[3] is not None]
            if references:
                _check_references(db,references,archived)
            instrument.stage("Commit ledger transaction")
        instrument.emit("Projection SQL transaction",time.monotonic()-began)
    except (JournalError,sqlite3.Error):
        raise
    except Exception as exc:
        raise JournalError("Invalid journal claim or result; receipt retained") from exc
    for (path,record,prepared,object_sha),(new,deferred) in zip(verified,applied):
        if new:
            kind=record["body"].get("kind","trial")
            instrument.emit("Journal META review committed" if kind=="review" else "Journal scientific result committed",
                            0,job=kind!="review")
    outstanding=set()
    retiring=[]
    for (path,record,prepared,object_sha),(_,deferred) in zip(verified,applied):
        if deferred:
            outstanding.add(path)
            continue
        instrument.emit("Receipt projection wait",time.monotonic()-prepared.finished)
        if path in files:
            retiring.append((path,record))
    instrument.stage("Retire committed journal segments")
    journal.retire_many(retiring)
    instrument.stage("Journal batch complete")
    return outstanding


def project(journal,db,path,engine):
    project_many(journal,db,[path],engine)


@instrument.measured("Durable receipt reconciliation")
def replay(journal,db,engine):
    """Project every acknowledged receipt before resetting interrupted claims."""
    count=0
    batch=[]
    for path in journal.pending():
        batch.append(path)
        if len(batch)==32:
            project_many(journal,db,batch,engine)
            count+=len(batch)
            batch=[]
    if batch:
        project_many(journal,db,batch,engine)
        count+=len(batch)
    # The database inbox contains durable records with either no
    # acknowledgment or an outstanding scientific analysis marker.
    # Complete both before recovering any interrupted claims.
    count+=_replay_native(journal,db,engine)
    # A derived queue cannot prove drain. If its content is incomplete,
    # recover directly from canonical receipts before allowing claim reset.
    try:
        require_analysis_drained(db)
    except JournalError:
        if not getattr(db,"receipt_queue",False):
            raise
        instrument.emit("Native receipt worklist fallback",0,error=True)
        count+=_replay_native(journal,db,engine,authoritative=True)
        require_analysis_drained(db)
    return count


def _replay_native(journal,db,engine,*,authoritative=False):
    count=0
    after=None
    while rows:=native_receipts.pending(db,after=after,authoritative=authoritative):
        native=[]
        for key,checksum,text in rows:
            try:
                raw=text.encode("ascii")
            except (AttributeError,UnicodeError) as exc:
                raise JournalError("Invalid native receipt encoding") from exc
            record=decode_record(raw,key)
            body=record["body"]
            kind=body.get("kind","trial")
            job,result=body["job"],body["result"]
            if checksum!=record["sha256"] or body["engine"]!=engine or body["runtime"]!=workspace.ROOT.name or task_key(kind,job)!=key:
                raise JournalError("Native receipt differs from its pinned claim")
            native.append(Prepared(journal.path(key),checksum,validate(db,kind,job,result),time.monotonic(),raw))
        project_many(journal,db,native,engine)
        count+=len(native)
        after=rows[-1][0]
    return count

@instrument.measured("Canonical receipt drain proof")
def require_analysis_drained(db):
    if db.execute("SELECT 1 FROM projected_receipts WHERE key LIKE 'analysis-pending:%' LIMIT 1").fetchone():
        raise JournalError("Missing deferred analysis receipt")
    # An auxiliary worklist is never authoritative proof of a drained ledger.
    # Qualify the canonical identity/digest relation before claim recovery.
    if native_receipts.has_store(db) and db.execute("""SELECT 1 FROM receipt_objects r
        LEFT JOIN projected_receipts p ON p.key=r.key
        WHERE p.key IS NULL OR p.sha256<>r.sha256 LIMIT 1""").fetchone():
        raise JournalError("Unprojected PostgreSQL receipt requires recovery")
