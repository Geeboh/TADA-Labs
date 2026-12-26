"""Single-writer, resumable local experiments. The decoder never reads this state."""

from contextlib import contextmanager
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import random
import re
import tempfile
import time

from . import atlas, corpus, invariants, learn

PROJECT = Path(__file__).resolve().parents[1]
ROOT = PROJECT.parents[1]
DATA = PROJECT / "data"
RUNTIME = ROOT / ".runtime" / "fra-01"
MAX_JOBS = 128
VERSION = "fra01-cycle-v1"


def canonical(value):
    return (json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode()


def digest(data):
    return sha256(data).hexdigest()


def safe_directory(path):
    """Refuse redirected runtime directories beneath the Labs root."""
    path = Path(path).absolute()
    if ".." in path.parts or not path.is_relative_to(RUNTIME):
        raise ValueError("expected a Labs runtime directory")
    here = ROOT
    for item in path.relative_to(ROOT).parts:
        here /= item
        here.mkdir(mode=0o700, exist_ok=True)
        if here.is_symlink() or not here.is_dir():
            raise ValueError("unsafe runtime directory")
    return path


def publish(path, data):
    """Fsync and publish once. An interrupted write cannot replace older evidence."""
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
            os.link(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)
    directory = os.open(path.parent, os.O_DIRECTORY | os.O_RDONLY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def frozen():
    return learn.verify_bank(json.loads((DATA / "search.json").read_bytes())["ids"])


def _context():
    inputs = [DATA / "search.json", *sorted((DATA / "manifests").glob("*.json")),
              *sorted((PROJECT / "fra01").glob("*.py"))]
    return digest(canonical([VERSION, *[digest(p.read_bytes()) for p in inputs]]))


def _protected():
    hashes = {row["sha256"] for row in learn.fingerprint(corpus.samples("test")).values()}
    for name in ("canterbury", "calgary"):
        pins = json.loads((DATA / "manifests" / (name + ".json")).read_bytes())
        hashes.update(item["sha256"] for item in pins["files"])
    return hashes


def _generated(round_id):
    # Different starts and independent perturbations test noisy recurrence families.
    # These are capability probes. Their gains cannot establish transfer to real files.
    pool = [i for i in atlas.canonical_ids() if i not in frozen()]
    code = pool[round_id]
    table = atlas.tables()[code]

    def example(seed, period):
        rng = random.Random(seed)
        x = rng.randrange(256)
        out = bytearray()
        for j in range(4096):
            out.append(x)
            x = table[x] if (j + 1) % period else rng.randrange(256)
        return bytes(out)

    return ({"orbit-a": example(2 * code, 257)}, {"orbit-b": example(2 * code + 1, 97)})


@contextmanager
def _writer(state):
    fd = os.open(state / ".writer", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def history(state):
    """Validate the chain including bank lineage and input-independent context."""
    entries = []
    previous = _context()
    ids = frozen()
    total = 0
    for seq, path in enumerate(sorted(state.glob("*.json")), 1):
        if path.is_symlink() or path.name != f"{seq:04}.json" or seq > MAX_JOBS:
            raise ValueError("checkpoint sequence is invalid")
        raw, _, _ = corpus._read(path, 1 << 20)
        total += len(raw)
        if total > 32 << 20:
            raise ValueError("history exceeds budget")
        envelope = json.loads(raw)
        record = envelope["record"]
        search = record.get("search")
        if (record["seq"] != seq or record["previous"] != previous
                or envelope["digest"] != digest(canonical(record))):
            raise ValueError("checkpoint chain mismatch")
        if (search is None) == ("error" not in record):
            raise ValueError("ambiguous checkpoint")
        if search is not None:
            new = learn.verify_bank(search["ids"])
            if tuple(search["initial_ids"]) != ids or not set(ids).issubset(new):
                raise ValueError("inconsistent bank history")
            ids = new
        previous = envelope["digest"]
        entries.append(record)
    return entries, ids, previous


def _signatures(result):
    return {key: {v["sha256"] for v in rows.values()}
            for key, rows in result["inputs"].items()}


def _train(a, b, ids, records):
    discovery, validation = (set(digest(x) for x in cases.values()) for cases in (a, b))
    if (discovery | validation) & _protected():
        raise ValueError("reserved evaluation content")
    for old in records:
        if "search" not in old:
            continue
        seen = _signatures(old["search"])
        if discovery & seen["validation"] or validation & seen["discovery"]:
            raise ValueError("development split reassignment")
        if discovery == seen["discovery"] and validation == seen["validation"]:
            raise ValueError("duplicate development pair")
    return learn.fit(a, b, ids)


def _next_job(inbox, entries, generate):
    done = {row["job"] for row in entries}
    pending = []
    for item in inbox.glob("*.ready"):
        if len(pending) >= 256:
            raise ValueError("too many inbox entries")
        pending.append(item)
    for item in sorted(pending):
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,48}\.ready", item.name):
            continue
        if item.name not in done:
            return item.name, item
    if generate:
        index = sum(v.startswith("probe-") and not v.endswith(".ready") for v in done)
        return f"probe-{index:03}", index
    return None


def run(state, *, limit=1, generate=False, poll=10, stopped=lambda: False, wait=None, notify=print):
    """Consume whole jobs. limit=None waits for local work between finite experiments."""
    if limit is not None and (type(limit) is not int or not 1 <= limit <= MAX_JOBS):
        raise ValueError("limit must be 1..128")
    if type(poll) is not int or not 1 <= poll <= 3600:
        raise ValueError("poll interval must be 1..3600 seconds")
    if wait is None:
        wait = time.sleep
    state = safe_directory(state)
    inbox = safe_directory(state / "inbox")
    with _writer(state):
        entries, ids, parent = history(state)
        done = failures = 0
        reason = "limit"
        seed = json.loads((DATA / "search.json").read_bytes())
        options = dict(max_cases=learn.MAX_CASES, max_bytes=learn.MAX_INPUT, manifest_bytes=16384)
        while limit is None or done < limit:
            if stopped() or (state / "STOP").exists():
                reason = "stopped"
                break
            if len(ids) >= learn.MAX_BANK or len(entries) >= MAX_JOBS:
                reason = "capacity"
                break
            job = _next_job(inbox, entries, generate)
            if job is None:
                if limit is not None:
                    reason = "idle"
                    break
                wait(poll)
                continue
            name, source = job
            seq = len(entries) + 1
            record = {"seq": seq, "job": name, "previous": parent}
            start = time.perf_counter_ns()
            cpu = time.process_time_ns()
            prior = [{"search": seed}, *entries]
            if isinstance(source, int):
                record["search"] = _train(*_generated(source), ids, prior)
            else:
                # Keep all evidence private. Source changes invalidate the entire job.
                audit = record["audit"] = []
                try:
                    with corpus.external(source / "discovery.json", audit=audit.append, **options) as d, \
                            corpus.external(source / "validation.json", audit=audit.append, **options) as v:
                        search = _train(d, v, ids, prior)
                    record["search"] = search
                except (OSError, ValueError) as exc:
                    record["error"] = str(exc)
                    failures += 1
            if "search" in record:
                record["invariance"] = invariants.campaign_probes(tuple(record["search"]["ids"]))
            record.update(wall_ns=time.perf_counter_ns() - start, cpu_ns=time.process_time_ns() - cpu)
            new_digest = digest(canonical(record))
            payload = canonical({"record": record, "digest": new_digest})
            if len(payload) > 256 * 1024:
                raise ValueError("checkpoint exceeds history budget")
            publish(state / f"{seq:04}.json", payload)
            entries.append(record)
            done += 1
            parent = new_digest
            if "search" in record:
                ids = learn.verify_bank(record["search"]["ids"])
            notify(dict(seq=seq, job=name, ids=list(ids), error=record.get("error")))
            if limit is None and not stopped():
                wait(poll)
        return {"processed": done, "failed": failures, "ids": list(ids), "reason": reason}
