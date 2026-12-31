"""Single-address dashboard with same-origin controls and a read-only discovery library."""
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import errno
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import sqlite3
import stat
import sys
from threading import Event, Lock, Thread
import time

from .flow import DiscoveryIndex
from . import flow_events, ledger, network, workspace, intelligence, instrument, operating_policy, resilience

LIBRARY = re.compile(r"/library/(index\.html|register\.json|q-[0-9a-f]{20}\.html)")
TRIAL = re.compile(r"/trial/([A-Z][A-Z0-9-]{0,63}-[0-9]{5,19})")
ASSETS = Path(__file__).parent


def _open(base, name):
    # Pin both the directory and the file, including during a concurrent rebuild.
    folder = os.open(base / "library", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
    finally:
        os.close(folder)
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        os.close(fd)
        raise FileNotFoundError(name)
    return os.fdopen(fd, "rb")


def url(httpd):
    host, port = httpd.server_address
    return f"http://{host}" + (f":{port}" if port != 80 else "") + "/"


def _study_hold(base, scheduler, mode=None):
    """Report observed gates without taking the updater or qualification locks."""
    from . import maintenance, updates
    if mode is None:
        with closing(ledger.connect(base,read_only=True,timeout=.25,statement_timeout=2)) as db:
            mode = ledger.settings(db)["mode"]
    if mode != "running":
        return "Director paused" if mode == "paused" else "Director stopped"
    if (base / "shutdown").exists():
        return "Dashboard shutting down"
    if (not scheduler or workspace.ROOT.parent != base / "versions"
            or not updates.SHA.fullmatch(workspace.ROOT.name)):
        return "Waiting for a managed dashboard that owns the director"
    if not maintenance.enabled(base):
        return "Automatic updates are off. Managed technical studies are suspended"
    if scheduler.session != maintenance.read(base, "dashboard.session"):
        return "Waiting for the current managed session"
    if scheduler.child and scheduler.child.poll() is None:
        return "Software update check in progress"
    if scheduler.qualifier and scheduler.qualifier.poll() is None:
        return "Qualification is using the shared study slot"
    return ""


class StatusSnapshot:
    """Single-flight native status reads, never one corpus scan per HTTP poll.

    A snapshot begun before a control change cannot unlock the controls.
    Failed or slow refreshes retain the last sample with its explicit age.
    """
    def __init__(self, read, *, fresh_for=2.5, max_age=6):
        self.read=read
        self.fresh_for=fresh_for
        self.max_age=max_age
        self.lock=Lock()
        self.pending=None
        self.sample=None
        self.generation=0
        self.closed=False

    def invalidate(self):
        with self.lock:
            self.generation+=1
            self.sample=None

    def close(self):
        with self.lock:
            self.closed=True
            self.sample=None

    def _refresh(self, event, generation, began):
        try:
            data=self.read()
            with self.lock:
                if generation==self.generation and not self.closed:
                    self.sample=(began,data,time.monotonic())
        except (sqlite3.Error, ValueError, RuntimeError, OSError) as error:
            # No stale snapshot is relabelled as fresh on failure. Do not write
            # to the scientific ledger or leak connection credentials.
            print("ATHENA status refresh deferred · "+type(error).__name__,file=sys.stderr,flush=True)
        finally:
            with self.lock:
                self.pending=None
                event.set()

    def get(self, *, wait=1.5, allow_recent=False):
        with self.lock:
            if self.closed:
                return None
            now=time.monotonic()
            if self.sample and now-self.sample[2]<self.fresh_for and now-self.sample[0]<self.max_age:
                return dict(self.sample[1],snapshot_age_seconds=now-self.sample[0],snapshot_stale=False,
                            snapshot_read_seconds=self.sample[2]-self.sample[0])
            if self.pending is None:
                self.pending=Event()
                try:
                    Thread(target=self._refresh,args=(self.pending,self.generation,now),
                           name="athena-read-snapshot",daemon=True).start()
                except RuntimeError:
                    self.pending=None
                    raise
            pending=self.pending
            previous=self.sample
        # Bound HTTP wait independently of a database or filesystem stall.
        pending.wait(wait)
        with self.lock:
            if self.sample is None:
                return None
            age=time.monotonic()-self.sample[0]
            return dict(self.sample[1],snapshot_age_seconds=age,
                        snapshot_read_seconds=self.sample[2]-self.sample[0],
                        snapshot_stale=age>=self.max_age or (not allow_recent and (self.sample is previous or not pending.is_set())))


def server(base: Path, port: int, start_callback, *, lan=None, study_scheduler=None, operations=None):
    address = network.resolve(lan)
    token = secrets.token_hex(32)
    instance = secrets.token_hex(16)
    html = (ASSETS / "dashboard.html").read_text(encoding="utf8")
    css = (ASSETS / "style.css").read_text(encoding="utf8")
    for name in ("flow.css", "transfers.js", "flow.js"):
        html = html.replace("/*" + name + "*/", (ASSETS / name).read_text(encoding="utf8"))
    dashboard = html.replace("/*REPORT_STYLE*/", css).replace("__TOKEN__", token).replace("__INSTANCE__", instance).encode()
    banner = ('<p class="warning">LAN access is on. Anyone who can reach this dashboard '
              'on the private network can view research and change controls without signing in.</p>'
              if lan else '')
    dashboard = dashboard.replace(b"<!-- NETWORK -->", banner.encode())
    rules_html = (ASSETS / "rules.html").read_text(encoding="utf8")
    rules_html = rules_html.replace("/*REPORT_STYLE*/", css).replace("<!-- NETWORK -->", banner).encode()
    archive_html = (ASSETS / "archive.html").read_text(encoding="utf8")
    archive_html = archive_html.replace("/*REPORT_STYLE*/", css).replace("<!-- NETWORK -->", banner).encode()
    intelligence_html = (ASSETS / "intelligence.html").read_text(encoding="utf8")
    intelligence_html = intelligence_html.replace("/*REPORT_STYLE*/", css).replace("<!-- NETWORK -->", banner).replace("__TOKEN__",token).encode()
    controls = Lock()
    flow_index = DiscoveryIndex()

    def read_status():
        motion=flow_events.snapshot(base)
        scheduler=study_scheduler() if study_scheduler else None
        with closing(ledger.connect(base,read_only=True,timeout=.25,statement_timeout=4)) as db:
            db.execute("BEGIN")
            status=ledger.status(db,base)
            status["instance"]=instance
            status["motion"]=motion
            if scheduler:
                status["services"]={}
                for name in ("engineer","qualifier","deep_diver","child"):
                    process=getattr(scheduler,name,None)
                    status["services"][name]=process is not None and process.poll() is None
            if status["research"]:
                hold=_study_hold(base,scheduler,status["mode"])
                if hold:
                    status["research"]["hold"]=hold
            return status

    native_status=StatusSnapshot(read_status)

    # Small settings read is independent of status/history/library scans.
    # The endpoint itself never waits on either the ledger or a worker.
    @instrument.measured("Operational settings refresh")
    def read_settings():
        with closing(ledger.connect(base,read_only=True,timeout=.15,statement_timeout=.5)) as db:
            cfg=ledger.settings(db)
            result=dict(mode=cfg["mode"],slots=cfg["slots"],seconds=cfg["seconds"],
                        active=workspace.active(base))
        try:
            with workspace.exclusive(base,"installation"):
                result["installation_clear"]=True
        except RuntimeError:
            result["installation_clear"]=False
        return result

    operational_settings=StatusSnapshot(read_settings,fresh_for=1.5,max_age=5)
    @instrument.measured("Operational status API",http=True)
    def operational_state():
        state=operations.snapshot() if operations else dict(state="external",stage="Independent dashboard",
                                                               stage_seconds=0,execution=None)
        try:
            cfg=operational_settings.get(wait=0,allow_recent=True)
        except RuntimeError:
            cfg=None
        current=bool(cfg and not cfg["snapshot_stale"])
        return dict(instance=instance, lifecycle=state, settings=cfg, settings_current=current,
                    control_available=bool(current and cfg["installation_clear"]))

    def read_report(route):
        with closing(ledger.connect(base,read_only=True,timeout=.25,statement_timeout=8)) as db:
            db.execute("BEGIN")
            if route=="/api/history":
                from .history import report
                data=report(db,flow_index=flow_index)
            else:
                from . import rules
                return rules.report(db,base)
        # The bounded META cache has its own age and scope. Never read this
        # under a live ledger snapshot or on the hot status path.
        from . import knowledge_learning
        learned=knowledge_learning.dashboard(base)
        data["learning"]={k:learned[k] for k in ("error","last_step","complete","counts",
            "source","progress","departments","forecast","cycles","nominated","boundary") if k in learned}
        return data

    # History and rules are independently refreshed, never on the status
    # worker; multiple open tabs cannot multiply corpus-scale scans.
    native_reports={route:StatusSnapshot(lambda route=route:read_report(route),
                    fresh_for=30,max_age=90) for route in ("/api/history","/api/rules")}

    class Dashboard(BaseHTTPRequestHandler):
        timeout = 10

        def log_message(self, *args):
            pass

        def headers_for(self, code, kind, size):
            self.send_response(code)
            self.send_header("Content-Type", kind + "; charset=utf-8")
            self.send_header("Content-Length", str(size))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
            self.send_header("Referrer-Policy", "no-referrer")
            policy = "frame-ancestors 'none'"
            if self.path.startswith(("/library/", "/trial/")):
                # Keep even a locally modified report away from the control origin.
                policy += ("; sandbox allow-scripts allow-downloads; default-src 'none'; "
                           "script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                           "base-uri 'none'; form-action 'none'")
            self.send_header("Content-Security-Policy", policy)
            self.end_headers()

        def reply(self, code, **payload):
            data = json.dumps(payload, allow_nan=False).encode()
            self.headers_for(code, "application/json", len(data))
            self.wfile.write(data)

        def allowed(self):
            if lan and not network.private(self.client_address[0]):
                return False
            # Only the selected literal address and actual listening port are valid.
            # Ignore forwarded headers. The form token is provided to every visitor.
            origin = url(self.server).rstrip("/")
            origins = self.headers.get_all("Origin", [])
            return (self.headers.get_all("Host") == [origin.removeprefix("http://")] and
                    (origins == [origin] or (self.command == "GET" and not origins)))

        @instrument.measured("Dashboard GET", http=True)
        def do_GET(self):
            if not self.allowed():
                return self.reply(403, error="Use the printed dashboard URL")
            if self.path == "/":
                self.headers_for(200, "text/html", len(dashboard))
                return self.wfile.write(dashboard)
            route, _, query = self.path.partition("?")
            if route == "/api/science":
                from . import science_intake
                from urllib.parse import parse_qs
                try:
                    options=parse_qs(query,strict_parsing=True) if query else {}
                    if set(options)-{"after"} or any(len(v)!=1 for v in options.values()):
                        raise ValueError("Invalid science page")
                    return self.reply(200,**science_intake.list_page(base,options.get("after",[""])[0]))
                except (ValueError,RecursionError):
                    return self.reply(400,error="Invalid science inbox request")
                except (OSError,RuntimeError):
                    return self.reply(503,error="Science inbox unavailable")
            if route == "/api/studies":
                # The lab controls stay available if a study report is bad.
                # Keep raw arms, session credentials and private paths out.
                from . import study_overview
                try:
                    hold = _study_hold(base, study_scheduler() if study_scheduler else None)
                    summary = study_overview.overview(base)
                    with closing(ledger.connect(base)) as db:
                        db.execute("BEGIN")
                        current = ledger.work_queue.summary(db)
                    if current:
                        # Project the same claims for clients using the original endpoint.
                        first = next((j for j in current["upcoming"] if j["kind"]=="phase"),{})
                        active = next((j for j in current["active"] if j["kind"]=="phase"),{})
                        summary.update(next_topic=first.get("topic"), next_title=first.get("question",""),
                            progress={k:active[k] for k in ("topic","step","total") if k in active},
                            wait_seconds=0,deferred=current["hold"])
                    return self.reply(200, instance=instance, hold=hold, **summary)
                except (OSError, ValueError, RuntimeError, sqlite3.Error, TypeError, KeyError, OverflowError):
                    return self.reply(503, error="Study status unavailable")
            if route == "/athena":
                self.headers_for(200, "text/html", len(intelligence_html))
                return self.wfile.write(intelligence_html)
            match_decision=re.fullmatch(r"/api/deep-dives/([0-9a-f]{24})/decision",route)
            if match_decision:
                from . import deep_dive
                try:
                    result=deep_dive.decision(base,match_decision[1])
                except (OSError,ValueError,RuntimeError,KeyError,TypeError):
                    return self.reply(503,error="Decision record unavailable")
                if result is None:
                    return self.reply(404,error="No retained decision record")
                return self.reply(200,**result)
            match_dive=re.fullmatch(r"/api/deep-dives/([0-9a-f]{24})",route)
            if match_dive:
                from . import deep_dive
                try:
                    result=deep_dive.report(base,match_dive[1])
                except (OSError,ValueError,RuntimeError):
                    return self.reply(503,error="Deep-dive report unavailable")
                if result is None:
                    return self.reply(404,error="No completed deep-dive report")
                return self.reply(200,**result)
            if route == "/api/athena":
                try:
                    payload = intelligence.dashboard(base)
                except (ValueError, sqlite3.Error, RuntimeError, OSError):
                    return self.reply(503, error="Institutional snapshot unavailable")
                return self.reply(200, **payload)
            if route == "/archive":
                self.headers_for(200, "text/html", len(archive_html))
                return self.wfile.write(archive_html)
            if route == "/api/archive":
                from . import archive
                try:
                    with closing(ledger.connect(base)) as db:
                        db.execute("BEGIN")
                        result = archive.report(db, query)
                    return self.reply(200, **result)
                except ValueError:
                    return self.reply(400, error="Invalid filter or trial evidence")
                except (sqlite3.Error, RuntimeError):
                    return self.reply(503, error="Archive unavailable")
            match = TRIAL.fullmatch(self.path)
            if match:
                from . import archive
                try:
                    with closing(ledger.connect(base)) as db:
                        db.execute("BEGIN")
                        page = archive.trial(db, match[1])
                except (sqlite3.Error, ValueError, RuntimeError, OSError, TypeError, LookupError):
                    return self.reply(503, error="Trial evidence unavailable")
                if page is None:
                    return self.reply(404, error="Completed trial not found")
                self.headers_for(200, "text/html", len(page))
                return self.wfile.write(page)
            if self.path == "/rules":
                self.headers_for(200, "text/html", len(rules_html))
                return self.wfile.write(rules_html)
            if self.path == "/api/operations":
                # HTTP availability and director readiness are distinct.
                began=time.perf_counter()
                try:
                    return self.reply(200,**operational_state())
                finally:
                    instrument.emit_stage("HTTP operations",time.perf_counter()-began)
            if self.path == "/api/status":
                if operations and operations.snapshot()["state"]=="starting":
                    return self.reply(503,error="Scientific recovery in progress")
                from . import backend
                try:
                    if backend.name(base)=="postgresql":
                        status=native_status.get()
                        if status is None:
                            return self.reply(503,error="Status snapshot being refreshed")
                    else:
                        status=read_status()
                    return self.reply(200,**status)
                except (sqlite3.Error,ValueError,RuntimeError,OSError):
                    return self.reply(503,error="Director status unavailable")
            if self.path in ("/api/history", "/api/rules"):
                if operations and operations.snapshot()["state"]=="starting":
                    return self.reply(503,error="Scientific recovery in progress")
                from . import backend
                try:
                    status=(native_reports[self.path].get() if backend.name(base)=="postgresql"
                            else read_report(self.path))
                    if status is None:
                        return self.reply(503,error="Report snapshot being refreshed")
                    return self.reply(200, **status)
                except (sqlite3.Error, ValueError, RuntimeError,OSError):
                    return self.reply(503, error="Director status unavailable")
            match = LIBRARY.fullmatch(self.path)
            if not match:
                return self.reply(404, error="Unknown page")
            name = match[1]
            try:
                stream = _open(base, name)
            except OSError:
                return self.reply(404, error="Library page unavailable")
            with stream:
                kind = "application/json" if name.endswith(".json") else "text/html"
                self.headers_for(200, kind, os.fstat(stream.fileno()).st_size)
                shutil.copyfileobj(stream, self.wfile)

        @instrument.measured("Dashboard controls", http=True)
        def do_POST(self):
            if not self.allowed() or self.headers.get_all("X-Athena") != [token]:
                return self.reply(403, error="Reload the dashboard at its printed URL")
            if self.path not in ("/api/control","/api/deep-dives","/api/science"):
                return self.reply(404, error="Unknown control")
            if (len(self.headers.get_all("Content-Type", [])) != 1
                    or self.headers.get_content_type() != "application/json"):
                return self.reply(415, error="Expected application/json")
            sizes = self.headers.get_all("Content-Length", [])
            if ("Transfer-Encoding" in self.headers or len(sizes) != 1
                    or not re.fullmatch("[0-9]{1,4}", sizes[0]) or int(sizes[0]) > 2048):
                return self.reply(413, error="Expected a fixed body of at most 2048 bytes")
            body = self.rfile.read(int(sizes[0]))
            try:
                if len(body) != int(sizes[0]):
                    raise ValueError("Incomplete request")
                change = json.loads(body.decode("utf8"))
            except (ValueError, RecursionError) as exc:
                return self.reply(400, error=str(exc))
            if self.path=="/api/science":
                from . import science_intake, deep_dive
                try:
                    with workspace.exclusive(base,"installation"):
                        if isinstance(change,dict) and set(change)=={"text"}:
                            result=science_intake.submit(base,change["text"],channel="api")
                        elif isinstance(change,dict) and set(change)=={"nominate"}:
                            result=deep_dive.nominate(base,change["nominate"])
                        else:
                            raise ValueError("Submit text or nominate an exact submission ID")
                except (ValueError,RecursionError) as exc:
                    return self.reply(400,error=str(exc))
                except (OSError,RuntimeError):
                    return self.reply(503,error="Science inbox unavailable; safe to retry")
                return self.reply(200,ok=True,result=result)
            if self.path=="/api/deep-dives":
                from . import deep_dive
                try:
                    with workspace.exclusive(base,"installation"):
                        row=deep_dive.control(base,change)
                except (ValueError, RecursionError) as exc:
                    return self.reply(400,error=str(exc))
                except (sqlite3.Error, RuntimeError, OSError):
                    return self.reply(503,error="Deep-dive control unavailable. Check ATHENA health.")
                return self.reply(200,ok=True,opportunity=row)
            if not controls.acquire(timeout=2):
                return self.reply(503, error="Another dashboard control is in progress. Retry shortly.")
            code, payload = 200, dict(ok=True)
            try:
                with workspace.exclusive(base,"installation"):
                    with closing(ledger.connect(base)) as db:
                        ledger.control(db, change, dashboard=True)
                    native_status.invalidate()
                    operational_settings.invalidate()
                    # Do not confuse a successful durable mode change with a
                    # failure to start a separate director.
                    if change.get("mode") == "running":
                        try:
                            if not workspace.active(base):
                                start_callback()
                        except (sqlite3.Error, ValueError, RuntimeError, OSError) as exc:
                            resilience.incident(base, "Dashboard director start", exc)
                            code, payload = 503, dict(error="Running mode saved, but director start failed. Check health.")
            except (ValueError, RecursionError) as exc:
                code, payload = 400, dict(error=str(exc))
            except (sqlite3.Error, RuntimeError, OSError) as exc:
                if str(exc)!="installation already active":
                    resilience.incident(base, "Dashboard controls", exc)
                if str(exc)=="installation already active":
                    code, payload = 503, dict(error="Installation or shutdown owns lifecycle controls. Retry shortly.")
                elif resilience.busy(exc):
                    code, payload = 503, dict(error="Database still busy after priority retry. Change not saved. Retry shortly.")
                else:
                    detail = resilience.sqlite_code(exc) or type(exc).__name__
                    code, payload = 503, dict(error=f"Control failed ({detail}). Change not confirmed. Check ATHENA health.")
            finally:
                controls.release()
            # Socket failures occur outside the application error handler;
            # a disconnected client is not a failed committed control.
            self.reply(code, **payload)

    sampler_stop=Event()
    sampler=None
    def sample_operations():
        while not sampler_stop.is_set():
            try:
                cfg=operational_settings.get(wait=0,allow_recent=True)
            except RuntimeError:
                cfg=None
            operations.observe_settings(cfg)
            if sampler_stop.wait(1):
                return

    class Server(ThreadingHTTPServer):
        def server_close(self):
            sampler_stop.set()
            if sampler and sampler.ident is not None:
                sampler.join(timeout=1)

            operational_settings.close()
            native_status.close()
            for report in native_reports.values():
                report.close()
            super().server_close()

        def handle_error(self, request, client_address):
            error = sys.exc_info()[1]
            if isinstance(error, (BrokenPipeError, ConnectionResetError, ConnectionAbortedError)):
                return
            # Apply extended disconnect handling only at the socket boundary.
            # Internal I/O and application timeouts must retain diagnostics.
            trace = error.__traceback__
            while trace and trace.tb_next:
                trace = trace.tb_next
            if (trace and trace.tb_frame.f_globals.get("__name__") in ("socket", "socketserver")
                    and isinstance(error, OSError) and error.errno in
                    (errno.ENOTCONN, errno.ETIMEDOUT, errno.ESHUTDOWN)):
                if operating_policy.disconnected(error):
                    return
                instrument.emit("HTTP disconnect", 0, error=True)
            super().handle_error(request, client_address)

    httpd=Server((address, port), Dashboard)
    if operations is not None:
        sampler=Thread(target=sample_operations,name="athena-operational-sampler",daemon=True)
        try:
            sampler.start()
        except BaseException:
            httpd.server_close()
            raise
    return httpd


def serve(base: Path, port: int, start_callback, *, lan=None):
    with server(base, port, start_callback, lan=lan) as httpd:
        print(url(httpd), flush=True)
        httpd.serve_forever()
