# Operating ATHENA

ATHENA runs several research programmes from one TADA-Labs checkout. Its first campaign tests how changing samples affects the cost of exact prediction. Open the [first reviewed discovery library](athena-library/index.html) locally to try seven findings from four questions. The [OMP handoff](../prompts/athena.md) covers continued development.

## Install and start

From inside the existing Geeboh/TADA-Labs checkout on Linux, with Git, Python 3.12 and OMP on PATH and Bash GitGuard enabled, run this command for local access. For access from another computer use the [LAN command](#lan-dashboard) instead.

```sh
curl -fsSL https://raw.githubusercontent.com/Geeboh/TADA-Labs/main/athena-install | python3 - install --start --local
```

Managed operation includes [software updates](#automatic-software-updates) and [public library updates](#public-library-updates). For offline research after installation use `ATHENA_PAGES=off athena launch --no-auto-update` when starting the service.

The bootstrap reads the public installer from GitHub. It checks the origin, fetches main and the existing FRA-01 research ref, stages versioned source under the canonical checkout, runs the offline tests and doctor, then activates a user-owned launcher. No sudo, branch switch, shell profile edit or system package installation is required. The separately launched process survives terminal closure on hosts that allow detached user processes. It has no reboot service. Open the printed URL. The explicit `--local` option overrides any remembered LAN setting. Without a selection, managed launches reuse the previous setting or default to loopback on first use.

Use `~/.local/bin/athena` if the user bin directory is outside PATH. `athena status`, `athena history`, `athena flag terrain`, `athena pause`, `athena resume` and `athena stop` work from any directory. Stop drains the director and leaves the dashboard open. `athena shutdown` drains the managed dashboard and its director. `athena launch` restarts them. The log is in `.runtime/athena/dashboard.log`. If an existing director owns the ledger, the dashboard attaches to it. Closing a dashboard leaves a separately owned director running.

For managed private Python environments and automatic local PostgreSQL provisioning, see the [STD-LCM-01 storage setup](ATHENA-STORAGE-TRANSITION.md#std-lcm-01-managed-setup-recommended). Run `athena storage setup --start` after updating to explicitly select PostgreSQL. Ordinary updates never switch the database engine.

Use `athena version` and `athena help` to inspect the local runtime. For a manual upgrade, `athena update --start` tests main, checks an existing ledger read-only while research continues, drains the managed session and starts the new version. Both manual and managed forward updates hand off to the standalone installer from the selected commit immediately after guarded fetch and exact Git blob verification. The selected installer stages and qualifies its own runtime, runs its Doctor and controls candidate startup; the running installer retains the compatibility, receipt-drain and rollback safeguards. The handoff is pinned to one full commit even if main moves. The automatic updater still checks session, opt-out, exact-main CI and engine pins before selection. During drain it reports elapsed time and durable running claims; a busy ledger is reported as unavailable rather than zero. A manual managed drain allows up to 15 minutes before reporting a timeout without switching versions. Foreground sessions must be closed explicitly. Releases predating read-only doctor require an explicit offline rollback or revision pin with no active dashboard or independent director. A nonzero exit or unconfirmed dashboard startup within 30 seconds fails activation; the candidate process is stopped, the prior launcher and rollback history are restored (or the launcher is removed on first install), and a previously running dashboard is restarted at its prior address. A failed restart is reported as an error, not a successful update. Failed upgrade revisions are held from automatic retry; a manual retry is possible. The new network preference and rollback history are recorded only after confirmed startup. The launcher rollback does not reverse arbitrary incompatible ledger migrations. See the [STD-LCM-01 qualification record](ATHENA-LIFECYCLE-QUALIFICATION.md) for the limits of the current evidence. `--revision` pins a full SHA already present in Git. `athena rollback` revalidates and selects the previous version. The main and generated experiment engines have separate fingerprints. After a methods study has been queued, select versions with a compatible methods engine. Rollback to a pre-methods launcher requires its earlier ledger, kept separately. Preserve the checkpoint and matching runtime if doctor refuses a transition. `athena uninstall` removes only its owned launcher and retains evidence, runtimes and research branches.

## Automatic software updates

**Enabled by default.** If your installed version predates this updater, run the following once from your existing checkout. The installer reads the saved dashboard setting, including an explicit LAN address. Refresh any older dashboard tab once after the upgrade. An installed launcher predating installer handoff can still impose obsolete timeouts on its own manual upgrade; use the fresh bootstrap below **once** to cross that boundary. No installed runtime files need editing and no checks are skipped. Subsequent forward updates use the selected installer automatically. Explicit legacy revision pins and rollback retain the current compatibility safeguards.

```sh
curl -fsSL https://raw.githubusercontent.com/Geeboh/TADA-Labs/main/athena-install | python3 - install --start
```

The managed dashboard schedules its first check after 30 seconds and checks every 15 minutes while research is requested and it owns the director session. Checks continue during automatic director recovery. Foreground commands, bounded experiments, paused or stopped sessions and dashboards attached to another director never initiate a software upgrade. This is separate from both Pages publication and the improvement lab’s live scheduling adjustments.

1. A background process uses OMP GitGuard to fetch main from Geeboh/TADA-Labs. It checks for a descendant of the installed revision that changes ATHENA. Unattended activation requires a successful Offline LAB regression run for that exact main push. Changes to the pinned experiment engines require a separate compatibility decision.
2. The updater checks the fetched installer blob and delegates staging to the exact selected revision, runs the offline tests and checks the existing ledger and worktrees with read-only doctor. Labs keep working. Loss of connectivity, pending CI or failed checks leave the current runtime in place. A stop, pause, replacement session or opt-out during staging cancels activation.
3. For an eligible build, ATHENA stops assigning work and lets current jobs finish. During the handover the dashboard briefly disconnects. The launcher switches versions and waits for the director to start on the same address. The new process uses the existing ledger, per-lab pauses, queue, flags and branch assignments. A failed startup triggers a restart of the previous version and holds that failed revision until a different build appears.

Supported automatic candidate Doctor scans release their exclusive qualification lease when an operator lifecycle operation takes priority, the dashboard session is withdrawn, updates are disabled, shutdown begins or the director is no longer running. Cancellation is not successful qualification. See the [cancellation qualification record](ATHENA-CANCELLATION-QUALIFICATION.md) for signal cleanup, legacy and host limitations.

The **Director log** and `athena updates` show the latest check. Use `athena version` for the installed commit. The local log is `.runtime/athena/dashboard.log`. Update choices are local to the host. Use `athena launch --no-auto-update` to opt out persistently or `athena launch --auto-update` to resume automatic checks. These switches work on a running managed dashboard without a restart. Explicit `--revision` pins and manual `rollback` also disable automatic checks so the selection persists.

The managed director schedules [ATHENA-RESEARCH](ATHENA-RESEARCH.md) comparisons and lab trials under the same slot limit. Findings enter the local research register and can inform Engineering. [ATHENA-ENGINEERING](ATHENA-ENGINEERING.md) runs with managed automatic updates. It can use paid OMP calls and submit independently reviewed operational repairs to GitHub. Open **ATHENA Intelligence → Engineering** to follow candidates and **System health** for the latest update timings. See [host access and model costs](ATHENA-ENGINEERING.md#host-access-and-model-costs) before relying on unattended repair.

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

## Research activity

**Research flow** sits immediately above **Research activity**. Use **Expand** for a wall display and **Fit** on small screens. The interactive SVG runs offline with no separate server, tracking, graphics library or GPU requirement.

- **Research cycle** shows all registered labs and programmes, the queue, director, execution pool, results, trial review, discovery and feedback. Select a lab or slot, or use **Inspect diagram** with the keyboard. A worker label such as W01 identifies one running claim in this view. A multi-slot trial repeats its label on every slot it holds. Numbers are local display positions and can be reused. Capacity changes keep existing allocations visible until they drain. Four marks show the current run of an A–B–B–A comparison. The bottom status rows show separate services outside the slot pool, including the META monitor, extraction, provisioning and documentation, when observable in the local director.
- **Lab transfers** follows actual parent trials and discovery source receipts. Select either endpoint or a path to trace it. Width uses a logarithmic scale of distinct source–target pairs. Several sources can contribute to one job. The colour prioritises running, queued, held or interrupted, then terminal work. Moving lights mean the receiving job is running. The count does not establish replication or transfer speed. **Lab totals and evidence links** lists the states and exact counts.
- The existing two-second status poll includes all outstanding routes. The ten-second history poll supplies retained trial outcomes and discovery links for the current build. Discovery history catches up in batches of 4,096 rows per source table. A partial-history notice appears during catch-up or if the in-memory index reaches 131,072 distinct receipts.
- **Director events** shows up to 1,024 recent starts, comparison steps, completions, retries, failures and local reviews over six seconds. The dashboard groups simultaneous pulses and reports gaps. An independently running director supplies ledger snapshots only. External reviews update the review totals. The event window is disposable and never determines occupancy or replaces the evidence ledger. Motion stops on disconnect or when the tab is hidden, honours reduced-motion preferences, and can be paused without stopping research.

On the main dashboard, **Research activity** shows lab trials and managed studies together. The header combines overall lab counts with studies on the current build. **Peak** records the highest simultaneous slot use observed for that build. Several slots can belong to one worker.

| View | What it shows |
| --- | --- |
| **Running** | Every active assignment, its question, elapsed time and slots. A comparison runs the control, candidate, candidate and control in sequence. |
| **Queue** | One preview per waiting lab, upcoming comparisons and reasons for holds. |
| **Results** | Recent outcomes, including control and candidate measurements with units. |
| **Topics** | The initial comparison for each next-phase topic. Search `FRA-01` for the original 20 representation studies or `URO` for the 20 URO pilots. |

Search by topic, lab or job ID within a view. Follow-ups show their parent ID, depth and parameters. Open **Laboratory controls → Idle labs** to adjust a quiet lab. Active and waiting labs stay visible.

**To use a 48-slot host**, set **Slots** to 48 and choose **Apply limits**, or run `athena configure --slots 48`. Each managed comparison reserves one slot. Independent comparisons can fill all available slots alongside ordinary lab trials. A lab’s **Trial cap** applies to its trials. Pausing FRA-01 also holds new representation studies.

**If the director is running with free slots**, check the reason above the activity list, queued work and lab pauses. A running director can exhaust a finite search. Missing pins, limited memory or disk, an update or an isolated timing study can also limit admissions. Check `athena version` and `athena updates`. Technical studies require the managed dashboard to own the director with automatic updates enabled. Use `athena launch --auto-update` to opt in. This also enables [managed Engineering](ATHENA-ENGINEERING.md#host-access-and-model-costs), which can incur model charges. A foreground or attached dashboard cannot start these studies.

## Run and steer the labs

For a headless session run `python3 -m athena start --continuous`. When existing methods run out, ATHENA opens the methods lab automatically. It can also develop new methods while the remaining experiments continue. Use another terminal in the same checkout for controls.

| After `python3 -m athena` | Effect |
| --- | --- |
| `lab list` or `lab inspect LAB-001` | Inspect the portfolio or a worker pool. |
| `configure --slots 8 --seconds 60` | Set the global slot cap and timeout for new workers. |
| `lab scale FRA-01 --workers 4` | Set the lab’s trial slot cap. A heavy trial can consume several slots. |
| `lab pause FRA-01` or `lab resume FRA-01` | Hold or resume new FRA-01 trials and representation studies. Existing workers finish. |
| `flag "row alignment" --level 3` | Prioritise a topic. Levels 1–3 increase preference. Level 0 clears it. |
| `pause`, `resume`, `stop` | Pause admissions, resume them or drain and exit. With no active director, resume starts continuous work. |
| `methods` | Inspect search status, recent formulas, decisions and completed recipient trials. |
| `methods --develop` | Optionally queue one early search. An active director picks it up. Otherwise it waits for the next start. |
| `status`, `history`, `brief LAB-001` | Inspect live state, retained history or a lab handoff. |


Live controls use a separate, cross-process priority admission gate on the same durable ledger. A pending control stops new cooperating write contexts from entering, lets already-started writes finish, and retries the complete transaction for up to 20 seconds of lock admission. Ordinary research retry policy, WAL durability, running trial identities and read-only dashboard access are unchanged. The configure CLI uses the same control transaction without rerunning schema setup on an existing store. A write held by a noncooperating process or a damaged database cannot be preempted; the dashboard reports an unsuccessful control honestly, leaves the requested change unapplied, and records operational diagnostics for Engineering. No forceful cancellation or durability relaxation is used.

Initial global capacity is the smaller of eight slots and the available CPU affinity count. Each lab starts with a trial cap of four slots. Trial workers and [representation study](ATHENA-RESEARCH.md#fra-01-representation-experiments) arms have a 256 MiB address-space limit. Timed benchmarks have their own resource checks. Admissions pause below 512 MiB free disk space. Allow additional space for worktrees, evidence and library builds.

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
| LAB-004 | Adaptive Storage Intelligence; guarded synthetic technical research. |
| LAB-005 · ARGUS | Offline identity, backup validation and recovery research; no hardware access. |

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

All reviewed trial pages (including the seven founding trials), selected preliminary trials and local discovery explanations are rendered again from evidence with plain-language sections: what was tested, what it does, why it matters, limitations and next steps. Re-rendering never changes the evidence digest or review decision. The separate [preliminary structural studies](https://geeboh.github.io/TADA-Labs/athena/studies/) edition publishes only bounded, independently recomputed synthetic witnesses. It omits local job identifiers, report names, revisions and arbitrary notes; the public data contains the validated recipe and fixture digest. Summary figures describe the replayed sample, not the entire local aggregate. These pages rotate as new promising groups qualify and previous editions remain in Git history. They are not reviewed trials or foundational mathematical identities.

A running continuous director checks for a public edition every 15 minutes using its own bounded publisher thread. Admission backpressure, lab provisioning and improvement studies do not gate this check. Disk-reserve and isolated timing safeguards still apply: a running timing comparison gets priority, and a new isolated timing comparison waits for any in-flight automatic publication to finish. GitHub Pages builds after a successful push. An unchanged edition keeps its prior timestamp. A bounded run, a paused or stopped director and a read-only dashboard do not schedule updates.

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

### Throughput starvation and independent review

The technical pool deliberately runs a single timing comparison in isolation
from other technical comparisons. The director does not remove this scientific
control to make occupancy look better. After a timing comparison, ATHENA-META
credits eligible structural comparisons with four times the measured elapsed
timing window before isolating the technical pool again (and retains the initial
192-admission wave). Credit measures structural cohort wall occupancy including draining and receipt
commitment, not CPU time; no credit is consumed while the pool is idle.
When no phase work is eligible, due timing work can run immediately. A
resource-deferred storage timing request yields to safe eligible structural work
and does not drain again until its resource preflight becomes feasible.
This is a duty-budget policy, not a guarantee of 80% utilisation: pauses,
resource ceilings, pins, timing isolation, and ordinary heavy reservations
remain authoritative. No memory or disk reserve is reduced.

The queue lists blocking reasons for the visible queued jobs. The Research
activity view reports the latest five-second admission sample, configured and
occupied slots, a conservative technical resource ceiling, and time with
queue-eligible work and free slots; stale samples are labelled as unavailable.
Sustained unexplained underutilisation is recorded as an operational incident
for the existing META/Engineering recovery process. Inspect `athena status`
and System health before changing controls. A screenshot alone cannot establish
whether a timing study, a memory limit, update gate, stale telemetry, or an
unexplained dispatcher stall caused low occupancy.

Trial review is separate from the Research Decision Centre's proposed-work
approval. Continuous ATHENA-META now reviews the historical backlog and new
completed trials automatically. It uses the existing unified pool with a
protected contention share of up to one quarter of configured slots, not a
review ceiling. Ordinary and technical research then receive first refusal on
the remaining capacity. META may borrow **every unused safe slot**, up to the
full configured pool; no fixed partition or additional executor is created.
When research eligibility increases, borrowed claims finish naturally and are
not renewed ahead of eligible science. Heavy-trial reservations, isolated timing
comparisons and memory reclamation stop new loans while the cohort drains.
Admission also checks mode, measured memory and disk reserves, owner laboratory
caps and available work. At one slot, research and review alternate. No model calls, extra daemon, Git changes
or changes to the evidence ledger's existing decision authority are required.

A separate digest- and policy-pinned receipt records each independent review.
For supported synthetic predictor and row-alignment trials, a separate oracle
reconstructs fixtures, independently packs frames, checks exact inverse arithmetic,
compares input and packet hashes, byte costs and the experiment's verdict, then
requires pinned full-record replay. Routine positive **and negative** outcomes
can be machine-verified. Mixed/inconclusive results, substantial measured
findings (existing 20% highlight threshold), unsupported protocols, engine
mismatches, missing/corrupt evidence and persistent worker failures are escalated.
Specialised protocols are replayed where supported but require independent
scientific judgement. A failed verification is **not** a falsified hypothesis.

The dashboard and ATHENA Intelligence report queued, verifying, machine-verified
and escalated trials separately from manual accepted/rejected counts. The
receipt journal survives restarts and updates; a changed digest requires a new
review, and an existing manual decision is never overwritten. Machine verification
does not change the manual `trials.review` field, approve a proposal, promote
a reviewed public edition or authorise a receiving project's adoption. Preliminary
publication retains its separate existing safeguards. This is why the historical
manual-pending count may remain high even as the machine backlog drains. The
owner does not need to export every routine trial.

Only when an escalated result needs a decision, export a bounded local packet:

```sh
athena review-queue --escalated --limit 32 --verify > review-packet.json
```

Omit `--escalated` to inspect any pending manual decision, including machine-verified trials. Use `--after ID` (the preceding packet's `next_after` value) to continue past
held or deferred records without recording decisions.

An independent reviewer must inspect each result and its limits, then populate
each selected packet entry with its explicit `decision` (accepted or rejected)
and evidence-specific `note`. Remove unreviewed entries. Submit the reviewed
packet:

```sh
athena review-batch review-packet.json
```

Each entry must retain its exact evidence digest. ATHENA replays each result,
checks it is still pending, commits the entire batch atomically, emits existing
review events, and rebuilds the reviewed edition once. No default acceptance,
automatic proposal authorisation, or publication permission is granted.
The existing single-trial review command remains supported. If rendering
fails after the durable review commit, regenerate the edition using
`athena library --reviewed` rather than replaying the decisions.

See [Scientific operations centre](ATHENA-OPERATIONS-CENTRE.md) for the unified scheduler telemetry contract.

For migration to the compressed historical tier, follow the guarded
[direct Parquet preparation and physical reclamation procedure](ATHENA-STORAGE-TRANSITION.md#direct-parquet-evidence-tier-next-phase).
The first command is resumable and retains PostgreSQL originals; only the
separate backup-confirmed reclaim command changes their physical representation.

### Operational responsiveness

The dashboard can report startup stages independently of scientific readiness.
A full archive verification/recovery still precedes scientific admission.
`athena storage indexes --receipt-queue` is an opt-in acceleration of native
receipt lookup (drain first); ordinary activation retains the current choice.
See [STD-ORS-01](STD-ORS-01.md) for tradeoffs and qualification.

### Terminal update progress

Interactive install, update, rollback and launch now use one persistent
terminal screen from preflight through completion. It refreshes independently
of the installer and displays the current stage, measured action count, elapsed
time, action ETA, estimated weighted total progress and confirmed stages.
Guarded Git output, qualification details and Doctor progress are collected
in a private temporary log; its path is shown on the display and after exit.
The log is capped at 32 MiB per invocation; omitted or incomplete logging is
reported. Temporary log retention is managed by the host/operator. The LAN
full-control warning, readiness distinction, installed revision and dashboard
address are retained on the final console.

The total bar is elapsed duration divided by elapsed plus estimated remaining
work, not equal percentages per stage. The confirmed-stage count remains exact
and monotonic; the estimated percentage may be revised as forecasts change.
Only the installer completion event after lock release reaches 100%. Per-shape
bounded successful timing history supplies later stage costs. For evidence
phases, prior corpus size is an estimate of reusable work, not a proof; separate
homogeneous unchanged/fresh observations supply row rates, and new payload
size and historical byte throughput supply an independent volume estimate.
The larger overlapping row/byte cost is used for fresh work. Mixed samples do
not fabricate per-class rates. No history, a missing cohort rate, exhausted
budget or stalled action may make the total ETA unknown; a recent-rate
estimate with unknown mix is conditional. No extra corpus scan is performed.

Qualification reports distinguish expected hosted-runner-only omissions,
unavailable fixture coverage (PostgreSQL, DuckDB, Node.js, ACLs, memory), and
unclassified skips, including per-category counts in the log and structured
report. No skipped case is reclassified as a pass; existing qualification
and required CI gates retain their authority. Unknown skip reasons remain
unclassified rather than guessed or exposed as raw private data.

STD-CSE-01 / STD-ORS-01: the outer CLI remains the sole lifecycle owner;
its locks, rollback, evidence deadlines and subprocess exit codes are unchanged.
The relay owns only the screen/model. Its bounded asynchronous log sink and
nonblocking terminal writes cannot substitute for a watchdog or authority
transition. Missing presentation events are resynchronised to the next observed
stage and invalidate that timing sample. Optional timing records are atomic,
last-successful-writer observations per command shape, not evidence. Redraws
and terminal restoration are best effort if the terminal itself is unavailable.

Plain output remains available for redirected output, non-capable or too-small
terminals, help and foreground interactions requiring unfiltered prompts:

```sh
ATHENA_PROGRESS=plain athena update --start
```

The first upgrade from an older installed launcher may still show its legacy
progress display: a fetched candidate cannot replace the already-running
outer command. Subsequent calls use the persistent screen. Neither output
mode changes the evidence, GitGuard, drain, activation or rollback checks.
Fixture tests exercise PTY rendering, pressure and failed exits; production
ETA accuracy and host-specific latency remain unmeasured.
