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

from . import ledger, network, workspace, intelligence, instrument, operating_policy, resilience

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


def server(base: Path, port: int, start_callback, *, lan=None):
    address = network.resolve(lan)
    token = secrets.token_hex(32)
    instance = secrets.token_hex(16)
    html = (ASSETS / "dashboard.html").read_text(encoding="utf8")
    css = (ASSETS / "style.css").read_text(encoding="utf8")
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
            if route == "/athena":
                self.headers_for(200, "text/html", len(intelligence_html))
                return self.wfile.write(intelligence_html)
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
                    with closing(ledger.connect(base)) as db:
                        db.execute("BEGIN")
                        if self.path == "/api/history":
                            from .history import report
                            status = report(db)
                        elif self.path == "/api/rules":
                            from . import rules
                            status = rules.report(db, base)
                        else:
                            status = ledger.status(db, base)
                            status["instance"] = instance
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
                if resilience.…1883 tokens truncated…s first dedicated programme investigates database architecture and performance in disposable databases. Findings enter the local research register and can inform Engineering. [ATHENA-ENGINEERING](ATHENA-ENGINEERING.md) runs with managed automatic updates. It can use paid OMP calls and submit independently reviewed operational repairs to GitHub. Open **ATHENA Intelligence → Engineering** to follow candidates and **System health** for the latest update timings. See [host access and model costs](ATHENA-ENGINEERING.md#host-access-and-model-costs) before relying on unattended repair.

## LAN dashboard

Run this in the TADA-Labs checkout on the research host, including when upgrading a previous managed installation.

```sh
curl -fsSL https://raw.githubusercontent.com/Geeboh/TADA-Labs/main/athena-install | python3 - install --start --lan
```

Open the printed URL on another device. For a host whose address is 192.168.1.42, the URL would be `http://192.168.1.42:8789/`. To show the current address again, run `~/.local/bin/athena url` on the host.

**This gives full access without a login.** Anyone who can reach the listener from a private IPv4 address can read the internal library, including pending trials, review notes and operational details, and change director settings, worker caps, interests and run state. HTTP traffic is unencrypted. Use a trusted network. Restrict inbound TCP 8789 to trusted devices in the host or container firewall. Keep the port off public networks and avoid forwarding it through a public proxy. The installer leaves firewall settings alone.

- `--lan` selects a single private IPv4 address, preferring the lowest-metric default route. It ignores common container bridges during automatic selection. If the choice is ambiguous, specify the address, for example `--lan 192.168.1.42`. Use the address assigned to the machine or container running ATHENA.
- The listener binds only to that address. Clients must connect from 10.0.0.0/8, 172.16.0.0/12 or 192.168.0.0/16. Use the printed numeric address and port. The dashboard checks the host and browser origin, and supplies its own form token. No password, account or manual token is required.
- Managed launches remember the setting. Automatic selection runs again on each launch. Use `athena launch --lan` to switch an installed version to LAN access, or `athena launch --local` to restore loopback. An explicit selection checks the address before requesting a managed restart. In-flight assignments drain. If running in the foreground, close that dashboard with Ctrl+C first.
- To run directly from source, use `python3 -m athena dashboard --start --lan`. Foreground sessions use their own flags and ignore the managed preference. To select a different foreground port add `--port 8791`.

## Start a bounded run

Use the repository root on Linux with CPython 3.12, Git and OMP on your path. The synthetic workers use Python’s standard library. Keep GitGuard enabled. Check that both settings print `true` before fetching or provisioning worktrees.

```sh
NO_COLOR=1 omp config get bash.enabled
NO_COLOR=1 omp config get bash.gitGuard
omp bash -c 'git fetch origin refs/heads/research/fra-01:refs/remotes/origin/research/fra-01'
python3 -m athena doctor
python3 -m athena start --limit 48
python3 -m athena status
```

The limit counts assignments, including retries. A fresh ledger starts with two trials in each of three labs. A later run continues the same queue. Exit code 2 from a bounded run indicates a failed trial or blocked lab. Read the affected lab’s status before retrying.

To start the interactive director, run `python3 -m athena dashboard --start` and open the printed loopback URL. Use `--port 0` to pick a free port. Omit `--start` to inspect the ledger first. Keep the terminal open. Closing the browser leaves the process running. Ctrl+C drains work owned by that process. Keep this dashboard on a trusted local machine.

## Run and steer the labs

For a headless session run `python3 -m athena start --continuous`. When existing methods run out, ATHENA opens the methods lab automatically. It can also develop new methods while the remaining experiments continue. Use another terminal in the same checkout for controls.

| After `python3 -m athena` | Effect |
| --- | --- |
| `lab list` or `lab inspect LAB-001` | Inspect the portfolio or a worker pool. |
| `configure --slots 8 --seconds 60` | Set the global slot cap and timeout for new workers. |
| `lab scale FRA-01 --workers 4` | Set the lab’s slot cap. A heavy task can consume several slots. |
| `lab pause FRA-01` or `lab resume FRA-01` | Change admission for that lab. Existing workers finish. |
| `flag "row alignment" --level 3` | Prioritise a topic. Levels 1–3 increase preference. Level 0 clears it. |
| `pause`, `resume`, `stop` | Pause admissions, resume them or drain and exit. With no active director, resume starts continuous work. |
| `methods` | Inspect search status, recent formulas, decisions and completed recipient trials. |
| `methods --develop` | Optionally queue one early search. An active director picks it up. Otherwise it waits for the next start. |
| `status`, `history`, `brief LAB-001` | Inspect live state, retained history or a lab handoff. |


Live controls use a separate, cross-process priority admission gate on the same durable ledger. A pending control stops new cooperating write contexts from entering, lets already-started writes finish, and retries the complete transaction for up to 20 seconds of lock admission. Ordinary research retry policy, WAL durability, running trial identities and read-only dashboard access are unchanged. The configure CLI uses the same control transaction without rerunning schema setup on an existing store. A write held by a noncooperating process or a damaged database cannot be preempted; the dashboard reports an unsuccessful control honestly, leaves the requested change unapplied, and records operational diagnostics for Engineering. No forceful cancellation or durability relaxation is used.

Initial global capacity is the smaller of eight slots and the available CPU affinity count. Each lab starts with four slots. Worker processes have a 256 MiB address-space limit. Admissions pause below 512 MiB free disk space. Allow additional space for worktrees, evidence and library builds.

Stars and topic preferences influence queue order and can accelerate an investigation once evidence exists. Every fifth ordinary lab admission favours older work. **Funding** means additional scheduling turns within existing limits. The last twelve completed or failed trials inform the allocation. A lab needs at least six trials and 80% usable evidence to qualify. Completed trials count until rejected. Distinct outcomes, recipient tests and accepted findings can earn up to 25% or 50% more turns. The higher tier requires two accepted results. No money changes hands.

## What runs where

A single director holds a lock in the canonical checkout’s ignored `.runtime/athena/`. A single provisioning thread uses guarded Git operations to attach one clean linked worktree per enabled lab. Each branch stays pinned. Workers share their lab’s working directory and run the director’s local adapter in separate processes. They generate data in memory and return evidence to SQLite. They do not run arbitrary branch code, edit the worktree, commit or push.

| Programme | Current role |
| --- | --- |
| LAB-001 · `research/lab-001` | Synthetic horizontal prediction. The real terrain benchmark remains unqualified. |
| FRA-01 · `research/fra-01` | Rotating byte prediction. The existing atlas, FRA1 format and LAB-F01 programme retain their own records. |
| LAB-003 · `research/lab-003` | Reversible two-band prediction. |
| INV-LAB-001, INV-FRA-01, INV-LAB-003 | Evidence can open a separate `investigation/row-alignment-*` branch for each predictor. |
| EXTRACTION · `research/athena-extraction` | Develop and test mathematical relationship detectors alongside the research labs. Revisit the full ledger with every new method. |
| [ATHENA-ENGINEERING](ATHENA-ENGINEERING.md) · `engineering/<investigation>/<candidate>` | Investigate operational faults and qualify bounded changes in separate worktrees. |
| METHODS · `research/athena-methods` | Develop and qualify new synthetic research methods in a separate worktree. |
| LAB-002 · TESSERA | Queued after LAB-001, starting with IDEA-042N and O. |
| LAB-004 and LAB-005 · ARGUS | Await adapters. ARGUS also needs an offline fixture. No hardware access. |

If another worktree holds the requested branch, ATHENA creates a private `athena/run-<lab>-<id>` branch at that local branch’s committed revision. It leaves the other checkout and uncommitted files alone. The private assignment persists across launches. The dashboard and `athena lab inspect FRA-01` show the actual branch. A previously blocked lab retries setup on restart with its original queue. No manual worktree removal or `recover` is needed for a branch collision. Missing pins, drift or changes in ATHENA’s own checkout still block that lab while independent work proceeds. Production TADA, shared data and release scope stay untouched.

## Foundational Rules

Open **Foundational Rules** in the dashboard header or add `/rules` to its printed address. The page follows the same network settings as the dashboard. It refreshes every 30 seconds, with filters for significance and a search for formulas, implications, lab names and example IDs. Use `athena rules` or `GET /api/rules` for the same data.

The director records a compact mathematical observation with each qualifying result and indexes older trials in batches of 64. No new experiment runs when a reader opens the page. The four groups have different meanings.

| Group | Evidence required |
| --- | --- |
| Ordinary | A cost identity agrees with each measured frame of a trial, including partial strips and padding. |
| Notable | A measured boundary effect, an empirical pattern found by the extraction lab, or a learned predictor beating the best control on both clean and noisy frames by at least 8 bytes and 20%. |
| Surprising | A measured counterexample, such as a smaller packet after an extra edit, or two layouts in opposite cost order. |
| Groundbreaking | The same learned formula halves the best control’s frame size or better on both clean and noisy inputs across all three predictor labs. Each lab must have an independently accepted trial. This is a local benchmark and says nothing about priority outside ATHENA. |

For example, `C(k + 1) < C(k)` means the recorded packet used fewer bytes after one additional high-bit edit. It disproves a monotonic cost assumption for that protocol. It cannot tell us whether further edits will help. Each card separates the formula and definitions from its practical implication and scope.

A rule appears only when there is a matching measurement. The extractor recognises the current strip format, edit effects, layout trade-offs and validated byte-predictor expressions. The relationship extraction lab can learn additional tests over supported measurement formats. New formats still need a trusted measurement reader. Rules group repeated observations and show review counts and up to three examples. Open the interactive comparison for a highlighted example, or run `athena replay ID` for any local trial ID. Rejected, incomplete and failed trials do not support current rules. A group may be empty.

## Relationship extraction lab

Open **Foundational Rules → Relationship extraction lab** to see the assigned branch, recent decisions and each method’s scan progress. Each row distinguishes matches, counterexamples, skipped trials and outstanding work. Open the evidence for a learned rule to explore the measured points, then follow a trial link to reproduce the original experiment.

A continuous director commissions the side lab automatically once one programme has at least 12 completed, non-rejected sweep, layout or predictor-transfer trials of one kind. No need to empty the queue. The shared Git writer prepares a dedicated worktree. A low-priority process runs the installed search implementation in that directory. The director continues to dispatch experiments. A setup or search failure defers this lab and retries after a minute. Global pause and the free-space reserve suspend new work.

1. **Develop a test.** Rotate through eligible programmes. Combine a measured feature and cost with a transformation and an exact test. Available operations include differences, changes over a whole row, second differences, agreement or reversal of order, constant rates and coincident minima or maxima. A search explores up to 128 proposals and up to 32 more mutations of admitted methods. It removes exact repeats and collapses equivalent rankings on the development sample. No generated source code runs.
2. **Try to disprove it.** The worker sees up to 48 development trials. Freeze up to eight finalists in development order and reproduce the search. Test on up to 24 held-out trials with separate input groups. A method must match at least three informative development conditions and two informative held-out conditions, with no observed contradiction in either set. Independent calculations must agree, and exchanging the highest and lowest costs must break each match. The split can be reused across generations. These are local qualification checks and cannot establish a universal law.
3. **Incorporate and look back.** Admit the first passing proposal in one transaction with its audit record and an empty scan position. Each method starts at the oldest completed measurements, including negative results, trials already checked by other methods and trials outside the Discovery Library. Batches contain up to 128 trials. Pauses, restarts and updates retain progress. A trial that finishes late enters the scan even if originally queued years earlier. Already completed entries without a usable measurement, incompatible formats, rejected results and evidence that fails its identity check count as skipped. Failures and unfinished jobs supply no scientific observations.
4. **Keep the exceptions.** A match supports a conditional observation. A counterexample remains visible beside it. Accepting the underlying experiment never certifies a new mathematical statement. If a qualifying trial is rejected or replaced, the dependent method is withdrawn. A changed detector implementation also requires fresh qualification. The audit history is retained.
5. **Share and repeat.** After the full historical pass, the local library and lab briefs can highlight up to two patterns that match at least 12 distinct additional conditions and at least 90% of the informative additional conditions. Require support from two predictor programmes or, for layout studies, two tile widths. Same-condition aliases count once, and a conflicting observation takes precedence. This does not grant public review or publish private results. Another search can start after a minute and 96 new completions, or after five minutes even with no new trials. Each admitted detector continues to examine new completions.

Use `athena rules` for a snapshot. Use `athena rules --replay 1` to reproduce the first generation from the recorded sample IDs, evidence identities, parent detectors and decisions. Substitute the generation shown in the dashboard. Replay refuses changed inputs or a different implementation. The lab sees only this installation’s ATHENA ledger. It does not import Git history, arbitrary files or external research.

## New fields and cross-lab checks

Every five seconds the continuous director considers new fields alongside existing labs. A new field needs its own falsifiable question and executable testing protocol. Its identity is the pair of objectives under test. Larger tiles, different input families and repeated confirmations stay within that field. A question opens once, on its own branch, with its own worker budget, history and pinned engine. The dashboard can pause, scale or flag it like an original lab.

The current grammar combines four objectives into six possible research fields. It measures storage footprint, bytes needed for a cold single-row read, the cost of rewriting one changed byte, and delivery with one repeated frame. A lab compares layouts with one, four or all rows in each independently decodable frame. It tests whether a pair of objectives ever ranks those layouts in opposite orders. These are byte costs for synthetic samples. They do not measure actual hardware or network latency.

For example, repeated changes in packet cost can motivate `FIELD-ACCESS-STORAGE`. Its workers test whether smaller archives require reading more bytes to retrieve one row. Commissioning normally requires four supporting observations, two independent programmes and two distinct experimental conditions. A matching interest lowers the observation threshold to three. A predictor and its row investigation count as a single programme. Rejected results cannot support a new proposal. The director admits at most one new field per pass and starts with two different conditions.

Each lab brief includes the most recent checked summary from each other programme, with its review status and limits. The director routes compatible sweep cases across programmes, including back from new fields. A recipient tests the same conditions using its own procedure. A particular sender, recipient, question and outcome can trigger one additional replication. Different procedures such as method invention retain their own admission checks. The dashboard counts routed and completed checks separately. Prior observations join the exchange in batches of up to 64 on startup and subsequent passes.

## How ATHENA develops new methods

ATHENA commissions a generation when there is completed research and no trial left queued or running. A paused or blocked queue is still outstanding work. A finite run stops at its assignment budget. Continuous runs also check every five seconds for coverage of every built-in protocol. Once all three original labs have tried single edits, suffix sweeps and row alignment in their investigation labs, another generation can run alongside the remaining parameter sweeps. This path requires 96 completed, non-rejected original cases since the previous search started, or 96 in total on first use. Only one generation and its recipient trials can be outstanding at once.

1. **Develop.** The lab searches trees of byte operations, combining fresh proposals with mutations of up to six previous pairs. Transfer results rank the parents from the last 24 eligible generations. A formula reads its tokens left to right. The inputs L, U and D read left, upper and diagonal neighbours, with zero at missing edges. Each operation combines the last two values by addition, subtraction, floor average, minimum or maximum. Every result wraps to a byte. The interpreter permits at most 23 tokens.
2. **Test.** Exclude familiar predictors and previously screened finalists by output on 189 fixed contexts. Score training tiles by compressed residual bytes plus the rule description. Test up to four finalists on two separate validation frames. A candidate must beat identity zlib on at least one, including header, rule and checksum. Left-only and above-only controls are recorded separately. A second decoder reads the actual packet and must reconstruct every original byte.
3. **Invent a falsification test.** A second search designs a ranking formula using column, row and sample as L, U and D. Flip bit 7 of the top eighth by score, rounding the count down and breaking ties in row-major order. Compare with the same number of contiguous suffix edits. Require a new mask fingerprint, influence from all three inputs on probes, independently verified edits, exact recovery and a repeatable nonzero cost difference on a separate tile. Either direction is informative.
4. **Incorporate.** The director replays the entire search. One transaction records the decision, fingerprints and, on admission, three new assignments. LAB-001, FRA-01 and LAB-003 apply the pair on separate synthetic sources with clean and noisy variants. The ledger retains the findings and stress comparisons. A saving in the qualification set may disappear on transfer. Every interpretation starts pending review.
5. **Repeat.** The ledger freezes the inputs for replay and retains unsuccessful searches. A declined search produces no assignments. With an empty queue, continuous mode tries a new generation after five seconds, or after 60 seconds for a failed search. Ordinary pause, branch, disk, timeout and slot controls still apply. Interruptions reuse the same generation until the usual retry limit.

Use the dashboard’s **Methods lab** section or `athena methods`. To inspect a completed generation, run `athena replay METHODS-100001` with the ID from the register. The linked recipient IDs share its number. Use `athena lab pause METHODS` to stop new searches while existing recipient work continues.

These methods are executable data within a bounded family of synthetic compression experiments. Novelty is relative to retained probes. There is no guarantee of endless distinct successes or a priority claim. No generated source code, paid model call, external dataset or deployment is involved.

## Documentation and feedback

Each trial records a hypothesis, falsification test, revision, input identity, measurements and outcome. The director commits the result and new assignments together. It can test longer edited suffixes, transfer a case to another predictor, compare disagreements or open a row-alignment investigation. The original search covers a finite set of synthetic grids with sides 2–64 and steps 0–127. Repeated lab and case pairs are deduplicated. See [improvement and its limits](ATHENA-IMPROVEMENT.md).

History groups attempts by UTC day and lab. A recovered trial retains its earlier failed attempts. Unknown durations contribute no estimated cost. Live failures show only trials still in a failed state. Slot-seconds multiply elapsed time by reserved capacity. They measure scheduling cost, without estimating CPU cycles or energy. A completed transfer means the recipient finished a linked case. Check both results before claiming agreement or reuse.

Performance reflection compares eight recent attempts with eight earlier ones within a single lab and workload. It tracks completions per busy minute, median and tail latency, failures and reserved slot-seconds. The improvement lab can start when throughput drops or a reservation looks wasteful. A proposed change must save time or capacity in a held-out replay without delaying any lab. Live regressions can trigger rollback. [Performance checks](ATHENA-IMPROVEMENT.md) describe the simulation limits.

The Documentation Department checks each completed experiment. It keeps full evidence in SQLite and refreshes the private interactive highlights when the selection changes. Up to 12 representative findings appear at once. An empty edition is valid. The initial screening rule for these experiments requires both an eight-byte difference and a 20% gap, measured against the larger cost. A gap alone is insufficient. Eligible outcomes include an edit erasing a substantial gain, a counterexample where more changes cost less, a failure to recover the original cost at a row boundary, and a reversal of layout preference across at least two synthetic families. A generated rule must beat the strongest control on both clean and noisy inputs. Repetitions compete for one place per mechanism or field, and evidence from additional labs can improve rank. These are editorial criteria, not a test of statistical significance or a claim of worldwide novelty.

All runs keep a compact shelf under `library/index.html` with a matching `library/register.json`. Each card opens a short explanation, a working example, an implication, limits and replay instructions. Open the original [half-byte discovery](https://geeboh.github.io/TADA-Labs/half-byte.html) from the shelf.

- **Layouts** plot both costs in bytes. Hover, tap or focus a point for its values. Toggle the input families and connecting lines, or choose two points to compare. Dotted leaders identify crowded points. Differences are shown only within the same synthetic input. The values table provides another way to select any point.
- **Edit counts** plot measured frame sizes. Move across the graph or use the slider and arrow keys to compare cases. Gaps separate untested counts. The highlighted measurement is the starting example.
- **One-bit changes and learned predictors** use switches and bars with a common scale. The numbers come from recorded observations. Interacting with a page never submits new work.

**Trial archive** on the dashboard searches all completed trials by lab, question or identifier, with review filtering and 25 results per page. Open an individual trial to explore it on demand. The first rebuild moves obsolete volume pages outside the served library and preserves all evidence in SQLite. For an offline export use `athena library --all`. It writes the separate private `trial-archive` directory in volumes of up to 256 trials. Use `athena library --check` to verify the shelf and `athena library --all --check` for the export.

A pending interpretation may prompt another test. Only independently reviewed, accepted records enter the reviewed edition. Negative findings can qualify. Runner failures stay in incident history.

```sh
python3 -m athena replay LAB-001-00000
python3 -m athena library --check
python3 -m athena library --reviewed
```

Use an ID from the local register. After an independent check, record the decision with `python3 -m athena review ID accepted --note "Reviewer, comparison, evidence and limits"` or use `rejected`. Replace the example text with the actual review. Decisions are single-use. Check the refreshed edition after draining workers. An accepted synthetic record is eligible for the public library. Adopting a result in another project requires a separate decision.

## Public library updates

The [discovery library](https://geeboh.github.io/TADA-Labs/) and [research index](https://geeboh.github.io/TADA-Labs/research.html) link to [ATHENA activity](https://geeboh.github.io/TADA-Labs/athena/) and [reviewed trials](https://geeboh.github.io/TADA-Labs/athena/reviewed/). The site retains the original FRA-01 catalogue, its separate experiment register and all existing links. Its reviewed research classifications remain under the FRA-01 publication process. The UTC date beside the new links refers to ATHENA.

The [preliminary edition](https://geeboh.github.io/TADA-Labs/athena/preliminary/) can feature a qualifying trial while its lab continues. The publisher reconstructs the example, checks the recorded digest, requires interactive comparisons and labels it as pending independent review. Rejected or superseded examples leave this edition on the next refresh. Acceptance moves a trial to the reviewed edition. Previous public versions remain in Git history.

A running continuous director checks after initial worktree setup and then every 15 minutes. It uses the Git provisioning thread while workers continue. Lab provisioning and improvement studies can delay a check. GitHub Pages builds after a successful push. An unchanged edition keeps its prior timestamp. A bounded run, a paused or stopped director and a read-only dashboard do not schedule updates.

- **Activity.** The [JSON snapshot](https://geeboh.github.io/TADA-Labs/athena/activity.json) and activity page show aggregate counts for the publishing ledger at that time. New installations have their own counters. Keep one publishing installation. Trial counts include pending work and are separate from reviewed findings.
- **Evidence.** The publisher regenerates the seven founding trials and newly accepted results using approved synthetic adapters. It replays local evidence, retains prior public records, and stops on conflicts. Public search summaries omit private search history. Trial IDs, lab revisions, evidence hashes, reviewed formulas and measured comparisons are public. The dashboard, raw ledger, local paths, free-text notes, interest flags, unselected pending results and logs stay local.
- **Access.** Use a non-interactive Git credential authorised to push the existing `gh-pages` branch on `Geeboh/TADA-Labs`. Fetch and push destinations are checked. GitGuard stays enabled. The publisher starts from the remote tip in a temporary worktree, verifies the exact changed paths and bytes, and uses a normal fast-forward push. It never force-pushes or changes the main checkout. A failed publication leaves the labs running. The next scheduled check retries from the remote branch.
- **Controls.** Run `athena pages` for the last check, branch revision and status. `athena pages --publish` requests an immediate refresh even if automatic checks are disabled. Use `export ATHENA_PAGES=off` before starting the process to disable automatic publication. For example, `ATHENA_PAGES=off athena launch` starts a managed session with automatic checks disabled.

## Memory, supervision and recovery

- `brief` reconstructs director memory from the ledger. A lab brief includes its selected evidence, interests, queued work and incoming discoveries from other labs. Treat these summaries as samples. Use `replay` for the evidence.
- `vigil LAB-001` emits a proposed plan for up to 16 pending reviews. Add `--root "$VIGIL_ROOT" --seconds 480 --tokens 7000` to run a trusted checkout’s Node planner. Previewing a plan leaves live supervision disarmed.
- `suggest LAB-001 --model "$MODEL" --seconds 60 --cost 0.20` explicitly sends up to four summaries to the configured OMP provider. The child has no tools. A request in flight can exceed the USD threshold. Its response is advisory. Normal experiments require no model calls.
- `checkpoint` writes an integrity-checked SQLite backup. Retain the matching source revision and worktrees separately. Startup recovers interrupted claims. After diagnosis, stop the director and run `recover` to retry failed work below three attempts. Preserve the original ledger on engine drift or corruption. There is no automatic migration or checkpoint restore.

Run `python3 -B -S -m unittest discover -s tests -v` for the offline director suite. The [independent packet check](../tests/test_oracle.py) covers 102 synthetic cases and 24 strict row-boundary decisions. Real imagery, terrain, distributed execution, model-backed supervision and deployment remain outside this evidence.
