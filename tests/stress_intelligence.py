"""Opt-in, offline: PYTHONPATH=. python3 -B -S tests/stress_intelligence.py

Exercises the production director, workers, observer and HTTP endpoint against a
disposable ledger. Only Git checkout and publication transport are substituted.
"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from hashlib import sha256
import json
import os
import re
import sqlite3
from pathlib import Path
from statistics import median
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event
import time
from unittest.mock import patch
import urllib.request

from athena import director, instrument, intelligence, ledger, pages, relationship_lab, research, resilience, web, workspace


PIN = "a"*40
HISTORY = 25_000


def producer_cost():
    """Isolate instrumentation from worker CPU. Do not extrapolate to throughput."""
    def noop():
        pass
    timed = instrument.measured("probe")(noop)
    pairs = []
    instrument.drain()
    for i in range(8):
        cpu = {}
        for fn in ((noop, timed) if i % 2 else (timed, noop)):
            start = time.thread_time_ns()
            for _ in range(4096):
                fn()
            cpu[fn] = time.thread_time_ns() - start
        pairs.append((cpu[timed]-cpu[noop])/4096)
        sample, parts = instrument.drain()
        assert not sample["dropped"] and parts[0]["calls"] == 4096
    return round(median(pairs))


def seed(base, db):
    labs = list(research.s.LABS) + ["INV-"+lab for lab in research.s.LABS]
    fixtures = {lab: [research.investigate(lab, research.sweep(6, k)) for k in range(1, 17)]
                for lab in labs}
    ledger.control(db, {"mode": "running"})
    epoch = time.time()-HISTORY*4-100
    with db:
        for result in fixtures["LAB-001"]:
            key = ledger.propose(db, "LAB-001", result["case"], None, "Exact qualification fixture", 1)
            db.execute("UPDATE trials SET state='done',result=?,digest=?,revision=?,finished=? WHERE id=?",
                       (research.dump(result), research.digest(result), PIN, epoch-1, key))
    assert relationship_lab.study(db, base, PIN) == "admitted"
    # Synthetic, repeated measurements for load only. Include both same-lab
    # follow-ups and transfers so history and META have full-size inputs.
    with db:
        db.execute("UPDATE labs SET enabled=1 WHERE lab LIKE 'INV-%'")
        for i in range(HISTORY):
            step, j = divmod(i, len(labs))
            lab, n = labs[j], research.s.COUNT+step
            parent = None
            if j % 3 and step % 4 == 0:
                parent = f"{labs[j-1]}-{n:05d}"
            elif step % 4:
                parent = f"{lab}-{n-1:05d}"
            key = ledger.propose(db, lab, n, parent, "Synthetic stress history", 1)
            if key:  # Exact qualification rows already exist.
                result = dict(fixtures[lab][step % 16], case=n)
                end = epoch+i*4
                db.execute("""UPDATE trials SET state='done',result=?,digest=?,revision=?,finished=?,
                    started=?,allocated=1,attempts=1 WHERE id=?""",
                    (research.dump(result), research.digest(result), PIN, end, end-.1, key))
        db.execute("UPDATE labs SET revision=? WHERE enabled", (PIN,))
        for lab in labs:
            for k in range(10):
                ledger.propose(db, lab, research.sweep(35, k), None, "Live stress work", 5)
    ledger.control(db, {"mode": "running"})


def local_send(db, base):
    prior = {k: b'<html><body><p class="lede">Test</p></body></html>' for k in ("index.html", "research.html")}
    with db:
        db.execute("BEGIN")
        files = pages.edition(db, prior, "2026-12-27T00:00:00Z")
        assert "athena/activity.json" in files
    return "f"*40, False


def control_under_load(base, db, httpd, opener):
    """Exercise real dashboard writes while the real departments compete."""
    ledger.control(db,{"slots":8,"seconds":60})
    endpoint=web.url(httpd)
    with opener.open(endpoint,timeout=10) as response:
        token=re.search(rb'"X-Athena":"([0-9a-f]{64})"',response.read())[1].decode()
    def post():
        start=time.monotonic()
        request=urllib.request.Request(endpoint+"api/control",data=b'{"slots":9,"seconds":60}',
                    headers={"Content-Type":"application/json","Origin":endpoint.rstrip("/"),"X-Athena":token})
        with opener.open(request,timeout=10) as response:
            assert json.load(response)=={"ok":True}
        return time.monotonic()-start
    with ThreadPoolExecutor(1) as client:
        db.execute("BEGIN IMMEDIATE")
        try:
            change=client.submit(post)
            deadline=time.monotonic()+3
            while True:
                try:
                    with resilience.admission(base/"control-admission.lock",priority=False,deadline=time.monotonic()):
                        pass
                except sqlite3.OperationalError:
                    break
                assert time.monotonic()<deadline,"Priority control never obtained admission"
                time.sleep(.02)
            time.sleep(.75)
            assert not change.done()
        finally:
            db.rollback()
        seconds=change.result(timeout=10)
    with opener.open(endpoint+"api/status",timeout=10) as response:
        assert json.load(response)["slots"]==9
    assert ledger.settings(db)["slots"]==9
    print(f"Contended HTTP control 8 → 9 confirmed ({seconds:.3f}s)",flush=True)


def activity(base, db, until_complete=lambda: True):
    stop, ready = Event(), Event()
    durations = []
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with web.server(base, 0, lambda: None) as httpd, ThreadPoolExecutor(3) as pool:
        httpd.timeout = .2
        def serve():
            while not stop.is_set():
                httpd.handle_request()
        server = pool.submit(serve)
        service = pool.submit(director.run, base, continuous=True, start=False, shutdown=stop, ready=ready)
        try:
            assert ready.wait(10), "Director did not start"
            publication = pool.submit(pages.refresh, base)
            control_under_load(base,db,httpd,opener)
            until = time.monotonic()+60
            while time.monotonic() < until:
                if service.done():
                    service.result()
                    raise AssertionError("Director stopped during rehearsal")
                # A competing SQLite writer overlaps the real background work.
                with db:
                    db.execute("BEGIN IMMEDIATE")
                    time.sleep(.08)
                start = time.monotonic()
                with opener.open(web.url(httpd)+"api/athena", timeout=10) as response:
                    payload = response.read()
                durations.append((time.monotonic()-start)*1000)
                data = json.loads(payload)
                health, telemetry = data["health"], data["telemetry"]
                assert health["active"] and health["state"] == "Running", health
                evidence = db.execute("SELECT count(*) FROM extraction_evidence").fetchone()[0]
                if (health["metaStatus"] == "Monitoring" and telemetry["scans"]
                        and any(s["jobs"] and s["requests"] for s in telemetry["samples"])
                        and evidence and publication.done() and (base/"library/index.html").is_file()
                        and len(durations) >= 8 and until_complete()):
                    break
                time.sleep(.25)
            else:
                raise AssertionError((health, telemetry["samples"][-1:], evidence))
            assert publication.result()
            assert intelligence._load(base)["revision"] == PIN
            history, meta = data["history"], data["meta"]
            assert sum(row["done"] for row in history["series"]) == history["totals"]["done"] >= HISTORY
            assert history["totals"]["transfers"] > 4000 and history["links"]
            assert meta["eligible"] > HISTORY//2 and meta["policies"] and meta["trends"]
            assert data["experiment"]["state"]
            assert health["done"] > HISTORY and not health["failed"]
            samples = telemetry["samples"]
            assert not sum(s["errors"]+s["dropped"] for s in samples)
            assert sum(s["transactions"] for s in samples)
            print(json.dumps(dict(scans=telemetry["scans"], samples=len(samples), evidence=evidence,
                medianSamplerCpuMs=median(s["overhead"] for s in samples),
                transfers=history["totals"]["transfers"], observed=history["totals"]["done"],
                eligiblePairs=meta["eligible"], requests=len(durations), replyBytes=len(payload),
                medianRequestMs=round(median(durations), 2), maxRequestMs=round(max(durations), 2))))
        finally:
            stop.set()
        service.result(timeout=45)
        server.result(timeout=5)


def run(base):
    print("Median incremental producer CPU (ns/call)", producer_cost(), flush=True)
    with (closing(ledger.initialize(base)) as db,
          patch.dict(os.environ, ATHENA_PAGES="off"),
          patch.object(workspace, "prepare", return_value=(base, PIN)),
          patch.object(workspace, "check_tree", return_value=PIN),
          patch.object(pages, "send", side_effect=local_send),
          patch.object(workspace, "git", side_effect=AssertionError("Offline only")) as git,
          patch.object(pages, "guarded", side_effect=AssertionError("Offline only")) as guarded):
        seed(base, db)
        digests = "SELECT id,digest FROM trials WHERE state='done'"
        pins = "SELECT lab,revision FROM labs WHERE revision != ''"
        before, branches = dict(db.execute(digests)), dict(db.execute(pins))
        assert len(before) == HISTORY and branches
        activity(base, db)
        after = dict(db.execute(digests))
        assert before.items() <= after.items()
        for key, result in db.execute("SELECT id,result FROM trials WHERE state='done'"):
            assert sha256(result.encode()).hexdigest() == after[key], key
        assert branches.items() <= dict(db.execute(pins)).items()
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
        git.assert_not_called()
        guarded.assert_not_called()
        print(f"PASS {len(before)} retained, {len(after)-len(before)} new, "
              f"{(base/'instrument.db').stat().st_size} telemetry bytes")


if __name__ == "__main__":
    if sys.argv[1:] == ["--child"]:
        with TemporaryDirectory() as tmp:
            run(Path(tmp))
    else:
        # Hard limit even if a future regression wedges a worker or the HTTP loop.
        with TemporaryDirectory() as tmp:
            subprocess.run([sys.executable, "-B", "-S", __file__, "--child"], check=True,
                           env=dict(os.environ, TMPDIR=tmp), timeout=150)
