# Operating ATHENA

ATHENA runs several research programmes from one TADA-Labs checkout. Its first campaign tests how changing samples affects the cost of exact prediction. Open the [first reviewed discovery library](athena-library/index.html) locally to try seven findings from four questions. The [OMP handoff](../prompts/athena.md) covers continued development.

## Install and start

From inside the existing Geeboh/TADA-Labs checkout on Linux, with Git, Python 3.12 and OMP on PATH and Bash GitGuard enabled, run this after the directorate is on main.

```sh
curl -fsSL https://raw.githubusercontent.com/Geeboh/TADA-Labs/main/athena-install | python3 - install --start
```

The bootstrap reads the public installer from GitHub. It checks the origin, fetches main and the existing FRA-01 research ref, stages versioned source under the canonical checkout, runs the offline tests and doctor, then activates a user-owned launcher. No sudo, branch switch, shell profile edit or system package installation is required. The separately launched process survives terminal closure on hosts that allow detached user processes. It has no reboot service. Open the printed URL on the host. For remote use, forward the loopback port over an existing trusted SSH connection.

Use `~/.local/bin/athena` if the user bin directory is outside PATH. `athena status`, `athena history`, `athena flag terrain`, `athena pause`, `athena resume` and `athena stop` work from any directory. Stop drains the director and leaves the dashboard open. `athena shutdown` drains the managed dashboard and its director. `athena launch` restarts them. The log is in `.runtime/athena/dashboard.log`. If an existing director owns the ledger, the dashboard attaches to it. Closing a dashboard leaves a separately owned director running.

Use `athena version` and `athena help` to inspect the local runtime. After shutdown and drain, `athena update --start` tests and activates the current main. `--revision` pins a full SHA already present in Git. `athena rollback` revalidates and selects the previous version. Neither operation migrates a changed research engine. Preserve the checkpoint and matching runtime if doctor refuses a transition. `athena uninstall` removes only its owned launcher and retains evidence, runtimes and research branches.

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

For a headless session run `python3 -m athena start --continuous`. The director waits when the current search is exhausted. It never repeats an unchanged case to fill idle time. Use another terminal in the same checkout for controls.

| After `python3 -m athena` | Effect |
| --- | --- |
| `lab list` or `lab inspect LAB-001` | Inspect the portfolio or a worker pool. |
| `configure --slots 8 --seconds 60` | Set the global slot cap and timeout for new workers. |
| `lab scale FRA-01 --workers 4` | Set the lab’s slot cap. A heavy task can consume several slots. |
| `lab pause FRA-01` or `lab resume FRA-01` | Change admission for that lab. Existing workers finish. |
| `flag "row alignment" --level 3` | Prioritise a topic. Levels 1–3 increase preference. Level 0 clears it. |
| `pause`, `resume`, `stop` | Pause admissions, resume them or drain and exit. With no active director, resume starts continuous work. |
| `status`, `history`, `brief LAB-001` | Inspect live state, retained history or a lab handoff. |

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
| LAB-002 · TESSERA | Queued after LAB-001, starting with IDEA-042N and O. |
| LAB-004 and LAB-005 · ARGUS | Await adapters. ARGUS also needs an offline fixture. No hardware access. |

If Git reports an occupied branch, preserve the existing checkout and inspect it. A blocked lab leaves independent work available. Production TADA, shared data and release scope stay untouched.

## Documentation and feedback

Each trial records a hypothesis, falsification test, revision, input identity, measurements and outcome. The director commits the result and new assignments together. It can test longer edited suffixes, transfer a case to another predictor, compare disagreements or open a row-alignment investigation. The search covers a finite set of synthetic grids with sides 2–64 and steps 0–127. Repeated lab and case pairs are deduplicated. See [improvement and its limits](ATHENA-IMPROVEMENT.md).

History groups attempts by UTC day and lab. A recovered trial retains its earlier failed attempts. Unknown durations contribute no estimated cost. Live failures show only trials still in a failed state. Slot-seconds multiply elapsed time by reserved capacity. They measure scheduling cost, without estimating CPU cycles or energy. A completed transfer means the recipient finished a linked case. Check both results before claiming agreement or reuse.

The Documentation Department refreshes `library/index.html` and `library/register.json` under the private runtime directory. Larger editions group trials into volumes of 256. The register links each summary to its interactive comparison. Full measurements stay in the ledger. A pending interpretation may prompt another test. Only independently reviewed, accepted records enter the reviewed edition. Negative findings can qualify. Runner failures stay in incident history.

```sh
python3 -m athena replay LAB-001-00000
python3 -m athena library --check
python3 -m athena library --reviewed
```

Use an ID from the local register. After an independent check, record the decision with `python3 -m athena review ID accepted --note "Reviewer, comparison, evidence and limits"` or use `rejected`. Replace the example text with the actual review. Decisions are single-use. Check the refreshed edition after draining workers. Publishing to GitHub Pages or adopting a result in another project requires a separate decision.

## Memory, supervision and recovery

- `brief` reconstructs director memory from the ledger. A lab brief includes its own selected evidence, interests and queued work. Treat these summaries as samples. Use `replay` for the evidence.
- `vigil LAB-001` emits a proposed plan for up to 16 pending reviews. Add `--root "$VIGIL_ROOT" --seconds 480 --tokens 7000` to run a trusted checkout’s Node planner. Previewing a plan leaves live supervision disarmed.
- `suggest LAB-001 --model "$MODEL" --seconds 60 --cost 0.20` explicitly sends up to four summaries to the configured OMP provider. The child has no tools. A request in flight can exceed the USD threshold. Its response is advisory. Normal experiments require no model calls.
- `checkpoint` writes an integrity-checked SQLite backup. Retain the matching source revision and worktrees separately. Startup recovers interrupted claims. After diagnosis, stop the director and run `recover` to retry failed work below three attempts. Preserve the original ledger on engine drift or corruption. There is no automatic migration or checkpoint restore.

Run `python3 -B -S -m unittest discover -s tests -v` for the offline director suite. The [independent packet check](../tests/test_oracle.py) covers 102 synthetic cases and 24 strict row-boundary decisions. Real imagery, terrain, distributed execution, model-backed supervision and deployment remain outside this evidence.
