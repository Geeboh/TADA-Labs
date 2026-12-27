"""Opt-in offline contention rehearsal. Synthetic history, no public writes."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import patch
import time

from athena import director, ledger, research, workspace, extraction, relationship_lab, pages, web


def main():
    with TemporaryDirectory() as temporary:
        base = Path(temporary)
        db = ledger.initialize(base)
        labs = list(research.s.LABS) + ["INV-" + lab for lab in research.s.LABS]
        # Valid-shaped repeated measurements for database load. They are synthetic
        # performance fixtures, not an independently verified scientific dataset.
        fixtures = {lab: [research.investigate(lab, research.sweep(6, k)) for k in range(1, 17)] for lab in labs}
        ledger.control(db, {"mode": "running"})
        with db:
            for result in fixtures["LAB-001"]:
                identity = ledger.propose(db, "LAB-001", result["case"], None, "Exact qualification fixture", 1)
                db.execute("UPDATE trials SET state='done',result=?,digest=?,revision=?,finished=? WHERE id=?",
                           (research.dump(result), research.digest(result), 'a'*40, time.time(), identity))
        with patch.object(workspace, "check_tree", return_value='a'*40):
            assert relationship_lab.study(db, base, 'a'*40) == "admitted"
        with db:
            db.execute("UPDATE labs SET enabled=1 WHERE lab LIKE 'INV-%'")
            for i in range(25000):
                lab = labs[i % 6]
                n = research.s.COUNT + i // 6
                result = dict(fixtures[lab][i // 6 % 16], case=n)
                identity = ledger.propose(db, lab, n, None, "Synthetic stress history", 1)
                if identity:
                    db.execute("UPDATE trials SET state='done',result=?,digest=?,revision=?,finished=? WHERE id=?",
                               (research.dump(result), research.digest(result), 'a'*40, i, identity))
            db.execute("UPDATE labs SET revision=? WHERE enabled", ('a'*40,))
            for lab in labs:
                for k in range(10):
                    ledger.propose(db, lab, research.sweep(35, k), None, "Live stress work", 5)
        before = dict(db.execute("SELECT id,digest FROM trials WHERE state='done'"))
        assert len(before) == 25000
        ledger.control(db, {"mode": "running"})
        stop = Event()
        # All service implementations execute. Git preparation/publication transport
        # are replaced by local fixtures so no public research or branches change.
        published = Event()
        def publish(_base):
            with closing(ledger.connect(base)) as peer, peer:
                peer.execute("BEGIN")
                prior = {k: b'<html><body><p class="lede">Test</p></body></html>' for k in ("index.html", "research.html")}
                files = pages.edition(peer, prior, "2026-12-27T00:00:00Z")
                assert "athena/activity.json" in files
            published.set()
            return True
        def worker(tree, job, engine):
            return research.investigate(job["lab"], job["number"])
        with patch.object(workspace, "prepare", return_value=(base, 'a'*40)), patch.object(workspace, "check_tree", return_value='a'*40), patch.object(director, "perform", side_effect=worker), patch.object(pages, "refresh", side_effect=publish), patch.object(pages, "due", return_value=True), ThreadPoolExecutor(4) as pool:
            # Real HTTP status snapshots and client disconnects during writes.
            import urllib.request
            with web.server(base, 0, lambda: None) as httpd:
                httpd.timeout = .2
                def dashboard():
                    while not stop.is_set():
                        httpd.handle_request()
                def requests():
                    for _ in range(8):
                        with urllib.request.urlopen(web.url(httpd) + "api/status", timeout=20) as reply:
                            assert reply.status == 200
                handler = pool.submit(dashboard)
                service = pool.submit(director.run, base, continuous=True, start=False, shutdown=stop)
                requester = pool.submit(requests)
                try:
                    until = time.monotonic()+45
                    while time.monotonic() < until:
                        time.sleep(.5)
                        with closing(ledger.connect(base)) as peer, peer:
                            peer.execute("BEGIN IMMEDIATE")
                            time.sleep(.08)
                            total = peer.execute("SELECT count(*) FROM trials WHERE state='done'").fetchone()[0]
                            scans = peer.execute("SELECT count(*) FROM extraction_evidence").fetchone()[0]
                        if scans and total > len(before) and published.is_set() and requester.done():
                            break
                    assert not service.done(), "Director stopped early"
                    assert total > len(before), total
                    assert scans > 0, scans
                    assert published.is_set()
                    requester.result(timeout=10)
                finally:
                    stop.set()
                service.result(timeout=60)
                handler.result(timeout=10)
        assert all(db.execute("SELECT digest FROM trials WHERE id=?", (i,)).fetchone()[0] == digest for i, digest in before.items())
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
        print(f"PASS 25,000 retained historical trials, {total-len(before)} new trials, {scans} extraction results and concurrent dashboard/publication.")
        db.close()


if __name__ == "__main__":
    main()
