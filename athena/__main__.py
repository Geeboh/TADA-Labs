"""Run from the ATHENA checkout with python3 -m athena."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time

from . import advisory, director, ledger, research, web, workspace, frontier, pages, maintenance, exchange, resilience


def show(data):
    print(json.dumps(data, ensure_ascii=False, indent=2))


def cli():
    p = argparse.ArgumentParser(prog="python3 -m athena", description=__doc__)
    subs = p.add_subparsers(dest="command", required=True)
    for name in ("pause", "resume", "stop", "status", "url", "history", "intelligence", "doctor", "checkpoint", "recover"):
        subs.add_parser(name)
    storage=subs.add_parser("storage",help="inspect or transfer the stopped ledger authority")
    storage.add_argument("action",choices=["status","setup","migrate","rollback"])
    storage.add_argument("--backup-confirmed",action="store_true")
    storage.add_argument("--start",action="store_true",help="launch after successful managed setup")
    site = subs.add_parser("pages", help="inspect the GitHub Pages publisher")
    subs.add_parser("updates", help="inspect managed software updates")
    subs.add_parser("rules", help="show the mathematical rules supported by current experiments").add_argument(
        "--replay", type=int, metavar="GENERATION", help="repeat a relationship lab search and its checks")
    subs.choices["doctor"].add_argument("--read-only", action="store_true", help=argparse.SUPPRESS)
    site.add_argument("--publish", action="store_true", help="refresh the public edition now")
    methods = subs.add_parser("methods", help="inspect the autonomous methods laboratory")
    methods.add_argument("--develop", action="store_true", help="queue one early generation, without waiting for exhaustion")
    launches = subs.add_parser("start")
    limits = launches.add_mutually_exclusive_group()
    limits.add_argument("--limit", type=int, help="maximum new assignments (default 48)")
    limits.add_argument("--continuous", action="store_true", help="stay available for new work")
    dash = subs.add_parser("dashboard")
    dash.add_argument("--managed", action="store_true", help=argparse.SUPPRESS)
    dash.add_argument("--handover", action="store_true", help=argparse.SUPPRESS)
    dash.add_argument("--lan", nargs="?", const="auto", metavar="IP",
                      help="enable unauthenticated controls on the selected private LAN IPv4")
    dash.add_argument("--port", type=int, default=8789)
    dash.add_argument("--start", action="store_true", help="run continuously alongside dashboard")
    settings = subs.add_parser("configure")
    settings.add_argument("--slots", type=int)
    settings.add_argument("--seconds", type=int)
    lab = subs.add_parser("lab")
    lab.add_argument("action", choices=["list", "pause", "resume", "scale", "inspect"])
    lab.add_argument("lab", nargs="?")
    lab.add_argument("--workers", type=int, help="maximum concurrent light workers")
    flag = subs.add_parser("flag")
    flag.add_argument("topic")
    flag.add_argument("--level", type=int, default=2, choices=range(4), help="0 removes the preference")
    library = subs.add_parser("library")
    selection = library.add_mutually_exclusive_group()
    selection.add_argument("--reviewed", action="store_true")
    selection.add_argument("--all", action="store_true", help="generate the complete private trial edition")
    library.add_argument("--check", action="store_true")
    subs.add_parser("replay").add_argument("id")
    check = subs.add_parser("review")
    check.add_argument("id")
    check.add_argument("decision", choices=["accepted", "rejected"])
    check.add_argument("--note", required=True, help="independent reviewer and evidence")
    review_queue = subs.add_parser("review-queue",help="export bounded pending independent review packets")
    review_queue.add_argument("--limit",type=int,default=32)
    review_queue.add_argument("--lab")
    review_queue.add_argument("--after",help="continue after the last ID of a previous packet")
    review_queue.add_argument("--escalated",action="store_true",help="only META escalations requiring independent judgement")
    review_queue.add_argument("--verify",action="store_true",help="replay evidence without deciding")
    batch = subs.add_parser("review-batch",help="record explicit digest-pinned independent review decisions")
    batch.add_argument("file",type=Path)
    subs.add_parser("brief").add_argument("lab", nargs="?")
    plan = subs.add_parser("vigil")
    plan.add_argument("lab")
    plan.add_argument("--root", type=Path, help="trusted VIGIL checkout for a live preview")
    plan.add_argument("--seconds", type=int, default=480)
    plan.add_argument("--tokens", type=int, default=7000)
    suggest = subs.add_parser("suggest", help="send up to four summary records to a configured OMP provider")
    suggest.add_argument("lab")
    suggest.add_argument("--model", required=True)
    suggest.add_argument("--seconds", type=int, required=True)
    suggest.add_argument("--cost", type=float, required=True, help="USD threshold between requests")
    return p.parse_args()


def dashboard(base, args, shutdown):
    threads = []
    ready = threading.Event()
    scheduler = None

    launch_lock = threading.Lock()

    def supervise():
        delay = 1
        while not shutdown.is_set() and not (args.managed and (base / "shutdown").exists()):
            started = time.monotonic()
            try:
                director.run(base, continuous=True, start=False, shutdown=shutdown, ready=ready,
                             session=scheduler.session if scheduler else None)
                return
            except Exception as exc:
                resilience.incident(base, "Director", exc)
                if time.monotonic() - started >= 60:
                    delay = 1
                if shutdown.wait(delay):
                    return
                delay = min(delay * 2, 60)
                try:
                    with closing(ledger.connect(base)) as db:
                        if ledger.settings(db)["mode"] == "stopped":
                            return
                except sqlite3.Error as exc:
                    resilience.incident(base, "Director restart", exc)
                if workspace.active(base):
                    return

    def background():
        nonlocal scheduler
        try:
            supervise()
        finally:
            with launch_lock:
                if scheduler:
                    try:
                        scheduler.close()
                    except OSError as exc:
                        resilience.incident(base, "Updater scheduling", exc)
                    scheduler = None

    def launch():
        nonlocal scheduler
        with launch_lock:
            if not any(t.is_alive() for t in threads) and not workspace.active(base):
                if args.managed and args.start and scheduler is None:
                    try:
                        scheduler = maintenance.Scheduler(base)
                    except OSError as exc:
                        resilience.incident(base, "Updater scheduling", exc)
                ready.clear()
                thread = threading.Thread(target=background)
                threads[:] = [thread]
                thread.start()

    endpoint = base / "dashboard.url"
    endpoint.unlink(missing_ok=True)
    # A running director can belong to another process. Only the dashboard
    # supervising its own director has a managed technical scheduler.
    def study_scheduler():
        return scheduler if any(t.is_alive() for t in threads) else None

    def supervise_services():
        while not shutdown.wait(.5):
            if args.managed and (base / "shutdown").exists():
                return
            with launch_lock:
                if scheduler and not shutdown.is_set() and (any(t.is_alive() for t in threads) or not workspace.active(base)):
                    try:
                        scheduler.tick()
                        scheduler.engineering_tick()
                        scheduler.qualification_tick()
                        scheduler.deep_dive_tick()
                    except (OSError,ValueError,RuntimeError,sqlite3.Error) as exc:
                        resilience.incident(base,"Engineering scheduling",exc)

    service_thread=None
    with web.server(base, args.port, launch, lan=args.lan, study_scheduler=study_scheduler) as httpd:
        try:
            if args.handover and workspace.active(base):
                raise RuntimeError("A separate director owns this ledger")
            if not workspace.active(base):
                director.department(base, "Documentation", director.render, base)
            if args.start:
                with closing(ledger.connect(base)) as db:
                    ledger.control(db, {"mode": "running"})
                if not workspace.active(base):
                    launch()
                if args.handover:
                    deadline = time.monotonic() + 30
                    while not ready.wait(.1):
                        if shutdown.is_set() or not any(t.is_alive() for t in threads) or time.monotonic() >= deadline:
                            raise RuntimeError("Director did not start")
            address = web.url(httpd)
            with tempfile.TemporaryDirectory(dir=base) as tmp:
                record = Path(tmp) / "url"
                record.write_text(address + "\n", encoding="ascii")
                record.replace(endpoint)
            if args.lan:
                print("LAN dashboard · Full control without sign-in on this private network.", flush=True)
            print(address, flush=True)
            httpd.timeout = 0.5
            service_thread=threading.Thread(target=supervise_services,name="athena-services")
            service_thread.start()
            while not shutdown.is_set():
                if args.managed and (base / "shutdown").exists():
                    break
                httpd.handle_request()
        finally:
            shutdown.set()
            if service_thread:
                service_thread.join()
            try:
                if scheduler:
                    scheduler.close()
                endpoint.unlink(missing_ok=True)
            finally:
                for thread in threads:
                    thread.join()


def main():
    args = cli()
    cmd = args.command
    base = workspace.home()
    if cmd=="storage":
        from . import backend, operational_storage
        if args.action=="status":
            cfg=backend.configuration(base)
            from . import environment
            env=environment.read_ready(base,cfg["backend"]=="postgresql")
            show({k:v for k,v in cfg.items() if k not in ("dsn","authority_id")} |
                 {"environment":str(env) if env else None})
            return
        workspace.guard(workspace.ROOT)
        if args.action=="setup":
            import os,runpy
            from . import managed_storage
            # Stop admission and drain the managed dashboard before snapshotting.
            # A prepared transition already excludes normal ledger access.
            cfg=backend.configuration(base)
            if cfg.get("phase","active")=="active":
                subprocess.run([sys.executable,"-B","-S","-m","athena","stop"],
                               cwd=workspace.ROOT,check=True,timeout=120)
                app=runpy.run_path(str(workspace.ROOT/"athena-install"))
                preference=base/"dashboard.network"
                mode=preference.read_text().strip() if preference.is_file() else "local"
                app["drain"](base,app["selected_address"](workspace.ROOT,mode))
                subprocess.run([sys.executable,"-B","-S","-m","athena","doctor","--read-only"],
                               cwd=workspace.ROOT,check=True,timeout=600)
            show(managed_storage.setup(base,os.environ.get("ATHENA_POSTGRES_DSN")))
            subprocess.run([sys.executable,"-B","-S","-m","athena","doctor","--read-only"],cwd=workspace.ROOT,check=True,timeout=600)
            if args.start:
                subprocess.run([sys.executable,str(workspace.ROOT/"athena-install"),"launch"],cwd=workspace.ROOT,check=True,timeout=180,
                               env={k:v for k,v in os.environ.items() if k!="ATHENA_POSTGRES_DSN"})
        elif args.action=="migrate":
            import os
            from . import environment
            if backend.name(base)=="sqlite":
                environment.ensure(base,True,install_system=True)
            show(operational_storage.migrate(base,os.environ.get("ATHENA_POSTGRES_DSN"),backup_confirmed=args.backup_confirmed))
        else:
            show(operational_storage.rollback(base,backup_confirmed=args.backup_confirmed))
        return
    if cmd == "updates":
        show(maintenance.status(base))
        return
    if cmd == "url":
        try:
            with workspace.exclusive(base, "dashboard"):
                raise ValueError("Dashboard is not running")
        except RuntimeError:
            record = base / "dashboard.url"
            if not record.is_file() or record.is_symlink():
                raise ValueError("Dashboard is starting or has no recorded URL")
            print(record.read_text().strip())
            return
    shutdown = threading.Event()
    if cmd in ("dashboard", "start", "resume"):
        for sig in (signal.SIGINT, signal.SIGTERM):
            signal.signal(sig, lambda *_: shutdown.set())
    if cmd == "intelligence":
        from . import intelligence
        show(intelligence.dashboard(base))
        return
    if cmd == "doctor" and args.read_only:
        connection = ledger.connect(base,read_only=True)
        connection.execute("BEGIN")
    elif cmd in ("status", "history", "rules", "brief", "configure", "review-queue", "pause", "resume", "stop") and ((base / "director.db").is_file() or ((base / "ledger-backend.json").exists() or (base / "ledger-backend.json").is_symlink())):
        connection = ledger.connect(base,read_only=cmd=="status",timeout=.25 if cmd=="status" else 15,
                                    statement_timeout=8 if cmd=="status" else None)
        if cmd=="status":
            connection.execute("BEGIN")
    else:
        connection = ledger.initialize(base)
    with closing(connection) as db:
        cfg = ledger.settings(db)
        if getattr(args, "lab", None) and not db.execute(
                "SELECT 1 FROM labs WHERE lab=?", (args.lab,)).fetchone():
            raise ValueError("unknown lab")
        if cmd == "dashboard":
            with workspace.exclusive(base, "dashboard"):
                dashboard(base, args, shutdown)
        elif cmd == "start" or (cmd == "resume" and not workspace.active(base)):
            limit = getattr(args, "limit", None)
            if limit is not None and limit <= 0:
                raise ValueError("limit must be positive")
            continuous = cmd == "resume" or args.continuous
            count = director.run(base, None if continuous else limit or 48, continuous, shutdown=shutdown)
            state = ledger.status(db, base)
            show({"assignments": count, "library": str(base / "library/index.html"),
                  "labs": [{k: x[k] for k in ("lab", "done", "queued", "failed", "blocked")}
                           for x in state["labs"] if x["mode"] == "active"]})
            if any(x["failed"] or x["blocked"] for x in state["labs"]):
                return 2
        elif cmd in ("pause", "resume", "stop"):
            ledger.control(db, {"mode": {"pause": "paused", "resume": "running", "stop": "stopped"}[cmd]})
        elif cmd == "status":
            show(ledger.status(db, base))
        elif cmd == "pages":
            if args.publish and not pages.refresh(base):
                show(pages.status(db, base))
                return 2
            show(pages.status(db, base))
        elif cmd == "methods":
            if args.develop:
                frontier.commission(db, early=True)
            show(frontier.report(db))
        elif cmd == "history":
            from .history import report
            show(report(db))
        elif cmd == "rules":
            from . import rules, relationship_lab
            db.execute("BEGIN")
            show(rules.report(db, base) if args.replay is None else relationship_lab.replay(db, args.replay))
        elif cmd == "doctor":
            workspace.guard(workspace.ROOT)
            if cfg["engine"] != research.engine():
                raise ValueError("engine revision changed")
            if hasattr(db,"verify_contract"): db.verify_contract()
            elif db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("ledger corruption")
            # Additive tables may not yet exist on a pre-methods ledger.
            # Absence is safe only if no corresponding work was ever recorded.
            tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "method_rounds" in tables:
                frontier.check_runtime(db)
            elif db.execute("SELECT 1 FROM trials WHERE lab=? LIMIT 1", (frontier.LAB,)).fetchone():
                raise ValueError("missing method runtime evidence")
            if "field_labs" not in tables and db.execute("SELECT 1 FROM labs WHERE lab GLOB 'FIELD-*'").fetchone():
                raise ValueError("missing field runtime evidence")
            exchange.check_runtime(db)
            for lab, revision in db.execute("SELECT lab,revision FROM labs WHERE revision!=''"):
                if workspace.check_tree(base / "trees" / lab, lab) != revision:
                    raise ValueError(f"{lab} revision changed")
            # Verify every stored trial without depending on newly added
            # review/metadata tables. The digest and identity checks match records().
            evidence = 0
            scan=getattr(db,"stream",db.execute)
            for row in scan("SELECT id,lab,number,result,digest FROM trials WHERE state='done'"):
                result = json.loads(row["result"])
                if research.digest(result) != row["digest"] or (result["lab"], result["case"]) != (row["lab"], row["number"]):
                    raise ValueError(f"invalid evidence for {row['id']}")
                evidence += 1
            show({"gitGuard": True, "engine": cfg["engine"], "evidence": evidence,
                  "active": workspace.active(base), "store": str(base)})
        elif cmd == "flag":
            ledger.control(db, {"topic": args.topic, "level": args.level})
        elif cmd == "configure":
            ledger.control(db, {k: getattr(args, k) if getattr(args, k) is not None else cfg[k]
                                for k in ("slots", "seconds")})
        elif cmd == "lab":
            if args.action == "list":
                show(ledger.status(db, base)["labs"])
                return
            if not args.lab:
                raise ValueError("specify a laboratory")
            row = db.execute("SELECT * FROM labs WHERE lab=?", (args.lab,)).fetchone()
            if args.action == "inspect":
                show(dict(row, branch=workspace.assigned_branch(base, args.lab)))
                return
            if args.action == "scale" and args.workers is None:
                raise ValueError("supply --workers")
            ledger.control(db, {"lab": args.lab, "cap": row["cap"] if args.workers is None else args.workers,
                                "paused": bool(row["paused"]) if args.action == "scale" else args.action == "pause"})
        elif cmd == "checkpoint":
            print(director.checkpoint(base))
        elif cmd == "recover":
            with workspace.exclusive(base):
                print(ledger.recover(db), "interrupted claims")
                with db:
                    count = db.execute("UPDATE trials SET state='queued' WHERE state='failed' AND attempts<3").rowcount
                    ledger.event(db, f"Requeued {count} failed trials")
                director.render(base)
        elif cmd == "library":
            print(director.render(base, args.reviewed, args.check, curated=not args.all) / "index.html")
        elif cmd == "replay":
            show(director.replay(db, args.id))
        elif cmd == "review":
            director.review(base, args.id, args.decision, args.note)
        elif cmd == "review-queue":
            show(director.review_queue(db,args.limit,args.lab,verify=args.verify,after=args.after,escalated=args.escalated))
        elif cmd == "review-batch":
            if args.file.stat().st_size > 2<<20:
                raise ValueError("Review batch exceeds 2 MiB")
            document = json.loads(args.file.read_text())
            if not isinstance(document,dict):
                raise ValueError("Expected review packet object")
            show(dict(recorded=director.review_batch(base,document.get("reviews"))))
        elif cmd == "vigil":
            rows = [dict(x) for x in db.execute("""SELECT id, lab, number AS 'case', review FROM trials
                        WHERE lab=? AND state='done' AND review='pending' ORDER BY finished LIMIT 16""", (args.lab,))]
            plan = advisory.plan(args.lab, rows, min(4, cfg["slots"]))
            show(advisory.preview(args.root, plan, args.seconds, args.tokens) if args.root else plan)
        else:
            from . import briefing
            if cmd == "brief":
                show(briefing.brief(db, args.lab))
            elif cmd == "suggest":
                print(advisory.suggest(args.lab, briefing.context(db, args.lab), args.model, args.seconds, args.cost))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError, RuntimeError, sqlite3.Error, subprocess.SubprocessError) as exc:
        sys.exit(f"ATHENA · {exc}")
