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

from . import advisory, director, drain, ledger, research, web, workspace, frontier, pages, maintenance, exchange, resilience


def show(data):
    from . import terminal_progress
    terminal_progress.end_direct()
    print(json.dumps(data, ensure_ascii=False, indent=2))


def cli():
    p = argparse.ArgumentParser(prog="python3 -m athena", description=__doc__)
    subs = p.add_subparsers(dest="command", required=True)
    for name in ("pause", "resume", "stop", "status", "url", "history", "intelligence", "doctor", "checkpoint", "recover"):
        subs.add_parser(name)
    diagnostics = subs.add_parser("diagnose", help="sample read-only host and projection metrics as JSON")
    diagnostics.add_argument("--seconds", type=int, choices=range(121), default=30, metavar="0-120",
                             help="sample every five seconds for this long, or 0 for a snapshot")
    storage=subs.add_parser("storage",help="inspect or transfer the stopped ledger authority")
    storage.add_argument("action",choices=["status","preflight","setup","migrate","rollback","receipts","indexes","profile","archive-convert","archive-audit","cold-prepare","cold-reclaim","cold-restore","cold-audit","cold-relocate","cold-plan","cold-seal","history-migrate","history-export"])
    storage.add_argument("--sample",type=int,choices=range(1,4097),default=None,metavar="1-4096",
                         help="profile only: maximum completed trial rows (default 512)")
    storage.add_argument("--backup-confirmed",action="store_true")
    storage.add_argument("--destination",type=Path,help="cold-relocate only: existing private durable archive directory")
    storage.add_argument("--without-status-projection",action="store_true",
                         help="indexes only: deactivate rebuildable native status counters while drained")
    receipt_options=storage.add_mutually_exclusive_group()
    receipt_options.add_argument("--receipt-queue",dest="receipt_queue",action="store_true",default=None,
                         help="indexes only: activate rebuildable native receipt worklist while drained")
    receipt_options.add_argument("--without-receipt-queue",dest="receipt_queue",action="store_false",
                         help="indexes only: deactivate rebuildable native receipt worklist while drained")
    storage.add_argument("--start",action="store_true",help="launch after successful managed setup, receipt or index activation")
    site = subs.add_parser("pages", help="inspect the GitHub Pages publisher")
    inbox = subs.add_parser("research", help="submit and nominate new science without an engine update")
    intake = inbox.add_subparsers(dest="research_action", required=True)
    intake.add_parser("submit").add_argument("text")
    intake.add_parser("import-issue").add_argument("number", type=int)
    listing = intake.add_parser("list")
    listing.add_argument("--after", default="")
    listing.add_argument("--limit", type=int, default=30)
    intake.add_parser("nominate").add_argument("id")
    subs.add_parser("updates", help="inspect managed software updates")
    subs.add_parser("rules", help="show the mathematical rules supported by current experiments").add_argument(
        "--replay", type=int, metavar="GENERATION", help="repeat a relationship lab search and its checks")
    subs.choices["doctor"].add_argument("--read-only", action="store_true", help=argparse.SUPPRESS)
    subs.choices["doctor"].add_argument("--full", action="store_true",
        help="revalidate all canonical evidence without reusing content proofs")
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
    args=p.parse_args()
    if args.command=="storage" and (args.destination is not None)!=(args.action=="cold-relocate"):
        p.error("--destination is required only for storage cold-relocate")
    if args.command=="storage" and args.receipt_queue is not None and args.action!="indexes":
        p.error("receipt queue options require storage indexes")
    if args.command=="storage" and args.without_status_projection and args.action!="indexes":
        p.error("--without-status-projection requires storage indexes")
    if args.command=="storage" and args.sample is not None and args.action!="profile":
        p.error("--sample requires storage profile")
    if args.command=="storage" and args.action in ("preflight","profile","archive-audit","archive-convert","cold-prepare","cold-audit","cold-plan") and (args.start or args.backup_confirmed):
        p.error("storage profile is read-only")
    return args


def dashboard(base, args, shutdown):
    from .operations_status import Operations
    operations=Operations()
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
                             session=scheduler.session if scheduler else None, dashboard_owned=True, operations=operations)
                return
            except Exception as exc:
                ready.clear()
                operations.mark("Director recovery retry", "starting")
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
            ready.clear()
            operations.mark("Director stopped", "idle")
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
            if shutdown.is_set() or (args.managed and (base / "shutdown").exists()):
                return
            if not any(t.is_alive() for t in threads) and not workspace.active(base):
                if args.managed and args.start and scheduler is None:
                    try:
                        scheduler = maintenance.Scheduler(base)
                    except OSError as exc:
                        resilience.incident(base, "Updater scheduling", exc)
                ready.clear()
                operations.mark("Starting director")
                thread = threading.Thread(target=background)
                threads[:] = [thread]
                thread.start()

    endpoint = base / "dashboard.url"
    endpoint.unlink(missing_ok=True)
    # A running director can belong to another process. Only the dashboard
    # supervising its own director has a managed technical scheduler.
    def study_scheduler():
        return scheduler if any(t.is_alive() for t in threads) else None

    service_stage = "service loop"

    def supervise_services():
        nonlocal service_stage
        while not shutdown.wait(.5):
            if args.managed and (base / "shutdown").exists():
                return
            with launch_lock:
                if scheduler and ready.is_set() and not shutdown.is_set() and (any(t.is_alive() for t in threads) or not workspace.active(base)):
                    try:
                        for service_stage, tick in (("updater", scheduler.tick),
                                                    ("engineering", scheduler.engineering_tick),
                                                    ("qualification", scheduler.qualification_tick),
                                                    ("deep dive", scheduler.deep_dive_tick)):
                            if shutdown.is_set() or (args.managed and (base / "shutdown").exists()):
                                return
                            tick()
                        service_stage = "service loop"
                    except (OSError,ValueError,RuntimeError,sqlite3.Error) as exc:
                        resilience.incident(base,"Engineering scheduling",exc)

    service_thread=None
    with web.server(base, args.port, launch, lan=args.lan, study_scheduler=study_scheduler, operations=operations) as httpd:
        try:
            if args.handover and workspace.active(base):
                raise RuntimeError("A separate director owns this ledger")
            # Continuous director refreshes its first edition immediately.
            # On a warm restart keep the last complete edition available
            # while the director checks and replaces it asynchronously.
            library = base / "library"
            warm = (args.start and not library.is_symlink() and
                    all((library / name).is_file() and not (library / name).is_symlink()
                        for name in ("index.html", "register.json")))
            if not args.start and not warm and not workspace.active(base):
                director.department(base, "Documentation", director.render, base)
            if args.start:
                with closing(ledger.connect(base)) as db:
                    ledger.control(db, {"mode": "running"})
                if not workspace.active(base):
                    launch()
            address = web.url(httpd)
            with tempfile.TemporaryDirectory(dir=base) as tmp:
                record = Path(tmp) / "url"
                record.write_text(address + "\n", encoding="ascii")
                record.replace(endpoint)
            if args.lan:
                print("LAN dashboard · Full control without sign-in on this private network.", flush=True)
            if not args.handover:
                print(address, flush=True)
            httpd.timeout = 0.5
            service_thread=threading.Thread(target=supervise_services,name="athena-services")
            service_thread.start()
            handover_pending = args.handover
            deadline = time.monotonic() + 120
            while not shutdown.is_set():
                if handover_pending:
                    if ready.is_set():
                        handover_pending = False
                        # Legacy supervisors treat this line as director readiness.
                        print(address, flush=True)
                    elif not any(t.is_alive() for t in threads) or time.monotonic() >= deadline:
                        raise RuntimeError("Director did not start")
                if args.managed and (base / "shutdown").exists():
                    break
                httpd.handle_request()
        finally:
            shutdown.set()
            if service_thread:
                while service_thread.is_alive():
                    drain.report(base, "dashboard", "joining " + service_stage)
                    service_thread.join(2)
            try:
                drain.report(base, "dashboard", "closing scheduler and endpoint")
                with launch_lock:
                    if scheduler:
                        scheduler.close()
                endpoint.unlink(missing_ok=True)
            finally:
                for thread in threads:
                    while thread.is_alive():
                        drain.report(base, "dashboard", "joining director")
                        thread.join(2)
                drain.report(base, "dashboard", "closing HTTP server")


def main():
    args = cli()
    cmd = args.command
    if cmd == "diagnose":
        from . import diagnose
        print(json.dumps(diagnose.series(diagnose.existing_home(), args.seconds),
                         allow_nan=False, separators=(",", ":")))
        return
    if cmd=="storage" and args.action=="preflight":
        from . import diagnose, storage_preflight
        return storage_preflight.bounded_report(diagnose.existing_home())
    base = workspace.home()
    if cmd=="research":
        from . import science_intake, deep_dive
        action = args.research_action
        if action == "list":
            show(science_intake.list_page(base,args.after,args.limit))
        elif action == "import-issue":
            show(science_intake.import_issue(base,args.number))
        elif action == "submit":
            with workspace.exclusive(base,"installation"):
                show(science_intake.submit(base,args.text))
        else:
            with workspace.exclusive(base,"installation"):
                show(deep_dive.nominate(base,args.id))
        return
    if cmd=="storage":
        from . import backend, operational_storage
        if args.action in ("history-migrate","history-export"):
            from . import history_native
            workspace.guard(workspace.ROOT)
            if args.start:
                raise ValueError("Operational history transfer requires a stopped runtime")
            operation=history_native.migrate if args.action=="history-migrate" else history_native.export
            show(operation(base,backup_confirmed=args.backup_confirmed))
            return
        if args.action.startswith("cold-"):
            from . import cold_storage,doctor_verify
            workspace.guard(workspace.ROOT)
            if args.action=="cold-prepare":
                show(cold_storage.prepare(base))
            elif args.action=="cold-plan":
                with closing(ledger.connect(base,read_only=True,timeout=2,statement_timeout=30)) as db:
                    show(cold_storage.reclamation_plan(base,db))
            elif args.action=="cold-relocate":
                show(cold_storage.relocate(base,args.destination,backup_confirmed=args.backup_confirmed))
                if args.start:
                    subprocess.run([sys.executable,str(workspace.ROOT/"athena-install"),"launch"],
                                   cwd=workspace.ROOT,check=True,timeout=180)
            elif args.action=="cold-seal":
                show(cold_storage.seal_archive(base,backup_confirmed=args.backup_confirmed))
                if args.start:
                    subprocess.run([sys.executable,str(workspace.ROOT/"athena-install"),"launch"],
                                   cwd=workspace.ROOT,check=True,timeout=180)
            elif args.action=="cold-audit":
                with closing(ledger.connect(base,read_only=True)) as db:
                    db.execute("BEGIN")
                    if not getattr(db,"parquet_ready",False):
                        raise ValueError("No qualified Parquet evidence catalog")
                    show(dict(zip(("trials","receipts","proofs"),doctor_verify.verify(base,db,full=True))))
            else:
                # This command requires an already drained dashboard and a
                # verified recoverable backup. It never kills active workers.
                show(cold_storage.reclaim(base,backup_confirmed=args.backup_confirmed,
                                         restore=args.action=="cold-restore"))
                if args.start:
                    subprocess.run([sys.executable,str(workspace.ROOT/"athena-install"),"launch"],
                                   cwd=workspace.ROOT,check=True,timeout=180)
            return
        if args.action=="archive-convert":
            from . import evidence_conversion
            workspace.guard(workspace.ROOT)
            show(evidence_conversion.convert(base))
            return
        if args.action=="archive-audit":
            from . import evidence_conversion
            if backend.name(base)!="postgresql":
                raise ValueError("Offline archive requires PostgreSQL authority")
            workspace.guard(workspace.ROOT)
            with closing(ledger.connect(base,read_only=True,statement_timeout=120)) as db:
                db.execute("BEGIN")
                epoch=evidence_conversion.generation(db)
                if not epoch:
                    raise ValueError("No offline evidence archive")
                with evidence_conversion.archive(base,db,epoch) as archive:
                    if not archive.sealed():
                        raise ValueError("Incomplete offline evidence archive")
                    show({"archive_entries_verified":archive.audit()})
            return
        if args.action=="profile":
            from . import evidence_profile
            show(evidence_profile.profile(base,args.sample or 512))
            return
        if args.action=="status":
            cfg=backend.configuration(base)
            from . import environment
            env=environment.read_ready(base,cfg["backend"]=="postgresql")
            state={k:v for k,v in cfg.items() if k not in ("dsn","authority_id")}
            state["environment"]=str(env) if env else None
            state["parquet_prepared"]=False
            state["cold_payloads"]=False
            state["receipt_objects"]=False
            state["performance_indexes"]=False
            state["merit_projection"]=False
            state["status_projection"]=False
            state["throughput_indexes"]=False
            if cfg["backend"]=="postgresql":
                state["parquet_prepared"]="unavailable"
                state["cold_payloads"]="unavailable"
                state["receipt_objects"]="unavailable"
                state["performance_indexes"]="unavailable"
                state["merit_projection"]="unavailable"
                state["status_projection"]="unavailable"
                state["throughput_indexes"]="unavailable"
                if cfg.get("phase","active")=="active":
                    try:
                        with closing(ledger.connect(base,read_only=True,timeout=.2,statement_timeout=2)) as db:
                            state["parquet_prepared"]=db.parquet_ready
                            state["cold_payloads"]=db.cold_payloads
                            if db.parquet_ready:
                                from . import cold_storage
                                state["archive_tier"]=cold_storage.tier_status(base,db)
                            state["receipt_objects"]=db.receipt_objects
                            state["performance_indexes"]=db.performance_indexes
                            state["merit_projection"]=db.merit_projection
                            state["status_projection"]=db.status_projection
                            state["receipt_queue"]=db.receipt_queue
                            state["throughput_indexes"]=db.throughput_indexes
                    except (ValueError,RuntimeError,sqlite3.Error,OSError):
                        pass
            show(state)
            return
        workspace.guard(workspace.ROOT)
        if args.action in ("setup","receipts","indexes"):
            import os,runpy
            from . import managed_storage
            # Stop admission and drain the managed dashboard before snapshotting.
            # A prepared transition already excludes normal ledger access.
            cfg=backend.configuration(base)
            if args.action in ("receipts","indexes") and (cfg["backend"]!="postgresql" or cfg.get("phase","active")!="active"):
                raise ValueError("Catalog activation requires an active PostgreSQL authority")
            if cfg.get("phase","active")=="active":
                subprocess.run([sys.executable,"-B","-S","-m","athena","stop"],
                               cwd=workspace.ROOT,check=True,timeout=120)
                app=runpy.run_path(str(workspace.ROOT/"athena-install"))
                preference=base/"dashboard.network"
                mode=preference.read_text().strip() if preference.is_file() else "local"
                app["drain"](base,app["selected_address"](workspace.ROOT,mode))
                app["run_doctor"]([sys.executable,"-B","-S","-m","athena","doctor","--read-only"],
                                  workspace.ROOT)
            if args.action=="receipts":
                show(operational_storage.activate_receipts(base))
            elif args.action=="indexes":
                show(operational_storage.activate_indexes(base,status_projection=not args.without_status_projection,
                                                         receipt_queue=args.receipt_queue))
            else:
                show(managed_storage.setup(base,os.environ.get("ATHENA_POSTGRES_DSN")))
            if cfg.get("phase","active")!="active":
                app=runpy.run_path(str(workspace.ROOT/"athena-install"))
            app["run_doctor"]([sys.executable,"-B","-S","-m","athena","doctor","--read-only"],workspace.ROOT)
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
            endpoint = maintenance.read(base, "dashboard.url")
            if not endpoint:
                raise ValueError("Dashboard is starting or draining; no recorded URL")
            print(endpoint)
            return
    shutdown = threading.Event()
    if cmd in ("dashboard", "start", "resume"):
        for sig in (signal.SIGINT, signal.SIGTERM):
            signal.signal(sig, lambda *_: shutdown.set())
    if cmd == "dashboard":
        # Win admission before touching the ledger or publishing an endpoint.
        with workspace.dashboard_owner(base, args.managed), drain.session(base):
            from . import history_native
            history_native.require_production(base,workspace.ROOT)
            with closing(ledger.initialize(base)) as db:
                ledger.settings(db)
                dashboard(base, args, shutdown)
        return
    if cmd == "start" or (cmd == "resume" and not workspace.active(base)):
        limit = getattr(args, "limit", None)
        if limit is not None and limit <= 0:
            raise ValueError("limit must be positive")
        continuous = cmd == "resume" or args.continuous
        count = director.run(base, None if continuous else limit or 48, continuous, shutdown=shutdown)
        with closing(ledger.connect(base, read_only=True)) as db:
            state = ledger.status(db, base)
        show({"assignments": count, "library": str(base / "library/index.html"),
              "labs": [{k: x[k] for k in ("lab", "done", "queued", "failed", "blocked")}
                       for x in state["labs"] if x["mode"] == "active"]})
        if any(x["failed"] or x["blocked"] for x in state["labs"]):
            return 2
        return
    if cmd == "intelligence":
        from . import intelligence
        show(intelligence.dashboard(base))
        return
    if cmd == "doctor" and (args.read_only or (base / "ledger-backend.json").exists() or (base / "ledger-backend.json").is_symlink()):
        from . import doctor_verify
        doctor_verify.report("Opening read-only authority snapshot")
        connection = ledger.connect(base,read_only=True,statement_timeout=120)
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
        if cmd in ("pause", "resume", "stop"):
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
            from . import doctor_verify
            doctor_verify.report("Checking GitGuard, engine and ledger contract")
            workspace.guard(workspace.ROOT)
            if cfg["engine"] != research.engine():
                raise ValueError("engine revision changed")
            if hasattr(db,"verify_contract"): db.verify_contract()
            elif db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("ledger corruption")
            # Additive tables may not yet exist on a pre-methods ledger.
            tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "method_rounds" in tables:
                frontier.check_runtime(db)
            elif db.execute("SELECT 1 FROM trials WHERE lab=? LIMIT 1", (frontier.LAB,)).fetchone():
                raise ValueError("missing method runtime evidence")
            if "field_labs" not in tables and db.execute("SELECT 1 FROM labs WHERE lab GLOB 'FIELD-*'").fetchone():
                raise ValueError("missing field runtime evidence")
            exchange.check_runtime(db)
            doctor_verify.report("Checking laboratory branch pins")
            for lab, revision in db.execute("SELECT lab,revision FROM labs WHERE revision!=''"):
                if workspace.check_tree(base / "trees" / lab, lab) != revision:
                    raise ValueError(f"{lab} revision changed")
                doctor_verify.report(f"Verified branch pin: {lab}")
            evidence,receipts,reused = doctor_verify.verify(base,db,
                full=getattr(args,"full",False),cached=getattr(db,"read_only",False))
            show({"gitGuard": True, "engine": cfg["engine"], "evidence": evidence,
                  "direct_receipts": receipts, "unchanged_proofs": reused,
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
            from . import result_journal
            with workspace.exclusive(base):
                if hasattr(db,"own_director"):
                    db.own_director()
                journal=result_journal.open_existing(base)
                if journal is not None:
                    result_journal.replay(journal,db,cfg["engine"])
                else:
                    result_journal.require_analysis_drained(db)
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
    from . import terminal_progress
    if len(sys.argv)>1 and sys.argv[1] in ("doctor","storage"):
        terminal_progress.enable_direct()
    try:
        sys.exit(main())
    except (ValueError, OSError, RuntimeError, sqlite3.Error, subprocess.SubprocessError) as exc:
        hint=getattr(exc,"postgres_diagnostic",None)
        if hint:
            print(f"ATHENA · {hint}",file=sys.stderr,flush=True)
        sys.exit(f"ATHENA · {exc}")
    finally:
        terminal_progress.end_direct()
