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
from threading import Lock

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


def _study_hold(base, scheduler):
    """Report observed gates without taking the updater or qualification locks."""
    from . import maintenance, updates
    with closing(ledger.connect(base)) as db:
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


def server(base: Path, port: int, start_callback, *, lan=None, study_scheduler=None):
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
            if self.path in ("/api/status", "/api/history", "/api/rules"):
                try:
                    if self.path == "/api/status":
                        motion = flow_events.snapshot(base)
                        scheduler = study_scheduler() if study_scheduler else None
                    with closing(ledger.connect(base)) as db:
                        db.execute("BEGIN")
                        if self.path == "/api/history":
                            from .history import report
                            status = report(db, flow_index=flow_index)
                        elif self.path == "/api/rules":
                            from . import rules
                            status = rules.report(db, base)
                        else:
                            status = ledger.status(db, base)
                            status["instance"] = instance
                            status["motion"] = motion
                            if scheduler:
                                status["services"] = {}
                                for name in ("engineer", "qualifier", "deep_diver", "child"):
                                    process = getattr(scheduler, name, None)
                                    status["services"][name] = process is not None and process.poll() is None
                            if status["research"]:
                                hold = _study_hold(base, scheduler)
                                if hold:
                                    status["research"]["hold"] = hold
                    return self.reply(200, **status)
                except (sqlite3.Error, ValueError, RuntimeError):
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
            if self.path not in ("/api/control","/api/deep-dives"):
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
            if self.path=="/api/deep-dives":
                from . import deep_dive
                try:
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
                with closing(ledger.connect(base)) as db:
                    ledger.control(db, change, dashboard=True)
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
                resilience.incident(base, "Dashboard controls", exc)
                if resilience.busy(exc):
                    code, payload = 503, dict(error="Database still busy after priority retry. Change not saved. Retry shortly.")
                else:
                    detail = resilience.sqlite_code(exc) or type(exc).__name__
                    code, payload = 503, dict(error=f"Control failed ({detail}). Change not confirmed. Check ATHENA health.")
            finally:
                controls.release()
            # Socket failures occur outside the application error handler;
            # a disconnected client is not a failed committed control.
            self.reply(code, **payload)

    class Server(ThreadingHTTPServer):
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

    return Server((address, port), Dashboard)


def serve(base: Path, port: int, start_callback, *, lan=None):
    with server(base, port, start_callback, lan=lan) as httpd:
        print(url(httpd), flush=True)
        httpd.serve_forever()
