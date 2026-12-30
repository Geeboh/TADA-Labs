# ATHENA-ENGINEERING

Open **ATHENA Intelligence → Engineering** at `/athena#engineering` on the managed dashboard. Select an investigation to see the competing repairs, original and candidate replay costs, independent checks, branch, reviewed commit, pull request and event history. **System health** shows operational incidents and update timings. `athena intelligence` returns the local JSON report.

Engineering can develop, test, publish and observe **bounded source repairs**. The installed software defines which functions can change and which implementations can be generated. A new defect class may need a separately reviewed extension. A high priority alone never authorises a change.

## Starting and controlling the department

An installed, managed dashboard with automatic updates enabled starts Engineering while research is requested. The dashboard checks roughly once a minute. A low-priority process uses its own lock, worktrees and journal. It needs at least 1 GiB of free space. It reads research history without changing trials or acquiring the director's write lock. Other laboratories continue working during investigation and testing. The engineering processes still share the host's CPU, memory and disk.

- Use `athena url`, `athena version` and `athena updates` to check the endpoint and installed release.
- Use `athena pause` or `athena stop` to suspend new investigations with research. Work already underway can take time to finish. These controls do not withdraw an existing public pull request.
- Use `athena launch --no-auto-update` to suspend both automatic software updates and engineering while leaving ordinary research available. Use `athena launch --auto-update` to resume. Manual version pins and manual rollback also disable automatic updates. The Pages publisher has its own [controls](ATHENA.md#public-library-updates).
- Foreground and finite runs do not initiate this managed repair loop. See [Operating ATHENA](ATHENA.md#install-and-start) for startup, LAN settings and recovery.

### Host access and model costs

Use the same account that runs the managed installation. The checkout must have a Git commit identity, fetch and push URLs for `Geeboh/TADA-Labs`, non-interactive Git credentials for the repair branch, and GitHub CLI (`gh`) access to GitHub.com. Publication needs permission to read workflow and review state, create pull requests and squash eligible changes. Repository rules still apply. Keep credentials in the host's credential mechanisms. Do not paste them into the dashboard or commit them.

Check the environment before relying on unattended publication.

```sh
NO_COLOR=1 omp config get bash.enabled
NO_COLOR=1 omp config get bash.gitGuard
gh auth status --hostname github.com
```

Both OMP settings must print `true`. OMP also needs a configured model provider. Optional `ATHENA_ENGINEERING_MODEL` and `ATHENA_ENGINEERING_REVIEW_MODEL` select the design and review models in the managed process environment. Unset values use OMP defaults. Source review always runs in a fresh session. The same provider or model can serve both roles.

**Engineering can incur model charges automatically.** Each tool-free OMP call uses `--max-cost 0.50`, a 120-second timeout and a 64 KiB output limit. The USD threshold applies between requests within that call. An in-flight request can exceed it. An investigation can use multiple calls, including separate checks and reviews for different candidates. There is no aggregate dollar ceiling. At most four new investigations can start per rolling hour.

## What can change

| Symptom | Candidate change | Independent evidence |
| --- | --- | --- |
| Database contention | Shared transaction retry delays in `athena/operating_policy.py` | Real SQLite writer conflicts with held-out lock schedules and simulated sleeps. Require fewer misses without worse short-lock delay. |
| Repeated retry overhead | Alternative wait schedules in the same policy | Require at least 10% less excess wait on short locks without more misses. |
| Overlapping light-worker timeouts | Raise the reservation for the affected class under observed pressure | Require two distinct overlapping timeout victims in the same lab within 15 minutes. Sweep capacity limits and compare overload and underuse. |
| Repeated unclassified HTTP disconnects | Extend the shared client-disconnect classifier | Exercise socket shutdown cases and ensure unrelated errors stay visible. |
| Reproducible input exceptions | Add a generated guard to `calibration.evaluate`, `instrument._p95` or `performance._signal` | Match a recent trace's function, exception type and line. Test separate malformed inputs and compare 24 valid controls against the original function. |

The overhead study requires at least three affected sample intervals in 15 minutes. The disconnect study requires at least three affected readings spanning two or more UTC quarter-hours. Operational probes measure a mechanism under controlled conditions. They cannot establish the original root cause or predict a host's speedup by themselves.

A policy investigation can call one to three OMP designers in parallel, adding perspectives on shared causes and efficiency as priority rises. The software generates competing implementations from a fixed vocabulary. Independent probes run concurrently, each with isolated fixtures. The highest-ranked qualifying design goes first for installation checks and source review. ATHENA can test built-in policy alternatives when design suggestions are unavailable. For trace-based guards, OMP chooses a synthetic reproduction and an independent challenge from locally validated fixtures. Model responses cannot supply source text, file paths or commands. Unsupported cases, missing witnesses or fewer than two competing sources defer the investigation.

## How evidence affects priorities

Engineering uses the [incident history](ATHENA-INTELLIGENCE.md#operations-and-self-improvement), including open issues and recoveries. Related symptoms within 60 seconds count as one episode. Clusters spanning departments within two minutes suggest testing a shared cause. They do not establish that one department caused another failure.

Failed investigations and relapses increase priority and can move a case through three levels of investigation. Engineering favours strategies previously verified for the same symptom and avoids recorded unsuccessful approaches for the case. The dashboard's verified share uses verified and rolled-back attempts. Deferred attempts remain visible. Case difficulty and small samples limit comparisons. New evidence can reopen a case after five minutes. An unchanged open issue backs off from 15 minutes to 16 hours.

The forecast estimates the probability of a new operational episode in the current UTC quarter-hour from the preceding interval. Each completed interval needs readings in at least ten distinct minutes. At least 36 consecutive pairs are needed, with the final third reserved for testing. Engineering withholds the estimate when coverage or outcome diversity is inadequate, or when the model fails to improve Brier loss over the constant baseline by at least 0.01. Forecasts are informational. A forecast cannot trigger publication.

## From candidate to installed repair

1. Each qualifying finalist gets a guarded linked worktree on `engineering/<investigation>/<candidate>`, based on the installed revision. A single commit changes one approved file. Research branch pins, scientific engines and the canonical checkout remain outside this repair scope.
2. ATHENA exports the committed tree and runs the offline installer suite. A fresh OMP reviewer receives the exact change, prior source and verification evidence. Approval must identify the committed SHA, include technical justification and report no blocking findings. Missing approval prevents publication.
3. The publisher checks the repository, branch, base and scope before pushing and opening a pull request. Automatic squash requires the matching successful **Offline LAB regression** run, resolved discussions, acceptable review state and a clean mergeable PR. A moved base or changed head stops the expected transition. A GitHub-required review remains required even after OMP review.
4. ATHENA checks the squash parent and tree against the reviewed build. The updater can check early for an engineering release, subject to a 90-second interval. Normal checks run every 15 minutes. Main-push CI, compatible research engines, staging, tests and read-only doctor must still pass. During handover the director drains active jobs and the dashboard briefly reconnects on the same address.
5. Observation starts only after the merged revision is active. Verification needs at least 15 minutes, 600 seconds of recorded coverage, no matching faults and sufficient work. The thresholds are 500 transactions for SQLite, 32 requests for HTTP or 32 fresh completions for other repairs. Timeout studies count the affected lab. A performance repair also needs a reduced retry rate against a positive baseline. Insufficient clean exposure after a day is inconclusive.

Two matching incidents more than a minute apart can request rollback. Director faults also count. For SQLite, at least ten retries and a retry rate over 1.5 times a positive baseline can request rollback after sufficient exposure. These are operational safeguards. Symptoms can recur for independent reasons.

Automatic regression rollback is **local**. It requires the active repair, recorded review, expected previous launcher, direct parent and matching single-file change. The updater requalifies that release before switching back. It holds future automatic updates carrying the same regressed file contents. A failed startup also restores the previous launcher and quarantines the affected file for a known engineering release. Neither action rewrites GitHub history or restores an older science database. A different active revision supersedes attribution to the original repair.

## Staging performance and records

The installer reads Git blobs in one batch. Audited independent cases in the relationship and engineering suites run as individual jobs, and other modules retain their shared fixtures. Longest historical wall times run first. The initial ordering uses estimates from the reported slow host; subsequent installs use local measurements. CPU affinity, quota and available memory constrain workers, and the pool checks memory headroom during qualification. Immutable synthetic relationship inputs may be reused by engine identity; evidence verification, admissions, live lock probes and every assertion still run.

By default the managed installer tries a private temporary directory on real tmpfs when there is sufficient free space and memory, otherwise uses staged disk fixtures. Set `ATHENA_QUALIFICATION_TMPFS=disk` to force disk fixtures or `auto` to permit RAM. `ATHENA_QUALIFICATION_WORKERS` caps the resource-based worker count. Neither option changes SQLite journal or durability settings. The live database and installed runtime remain on their existing storage.

The Engineering page includes installation history, wall and CPU seconds, physical I/O bytes per test (when the kernel provides counters), and the slowest cases. Reports stay in `.runtime/athena/qualification-history/`, outside installed releases. The old launcher may not record detailed telemetry for the first transition; the new bootstrap does. Qualification reports describe pass/fail and exact cases, never replace the tests.

A separate low-priority Engineering worker periodically compares execution resources using four complete disposable qualifications in alternating ABBA order against the installed revision. It reserves capacity for science, checks session and updater state between runs, and never holds the updater lock during experiments. It adopts a local recommendation only when both matched comparisons improve by at least 15%, resource choices repeat, and every test identity and outcome agrees. Tests continue running for every release. Recommendations expire after seven days; explicit environment settings override them. The worker tests storage and worker caps in turn, at most one study per day, including a first study without installation telemetry. Failed or incomplete studies cannot change settings. SQLite creates the schema and seed data in one transaction, so each fresh test ledger needs one commit for setup. A failed setup rolls back together, with the normal durability settings in effect. Missing or failed suites and incomplete test counts block installation. A suite running longer than ten minutes stops qualification and reports its active test. The installer also caps the entire test invocation at 30 minutes. In a local comparison on the **same previous release**, 246 checks took 25.5 seconds serially and 5.4 seconds with nine workers. These are test-run times on one machine. Fetching, CI, staging, doctor, draining and restarting have separate costs.

The currently installed launcher stages an automatic upgrade. A first upgrade from a serial launcher still uses its old runner. The [current public bootstrap](ATHENA.md#automatic-software-updates) uses the new installer immediately. Subsequent managed checks report elapsed seconds for completed phases in `athena updates` and **System health → Update timing**. Later checks can replace that snapshot. The service log shows installer progress.

Keep the installation's `.runtime/athena/` directory intact. The engineering journal is `engineering.db`, with a dashboard projection in `engineering.json`, per-operation trace summaries, isolated worktrees and update or quarantine markers. The dashboard shows up to 64 recent investigations. An overdue heartbeat indicates last-known state. Inspect `dashboard.log` on the host for errors. Trace summaries omit exception messages, local variables and arguments. Detailed service logs may contain sensitive information.

The public discovery library excludes this telemetry. The [unauthenticated LAN dashboard](ATHENA.md#lan-dashboard) exposes operational information to people who can reach it. OMP prompts use project code, synthetic cases, strategy choices and verification summaries. Approved repair branches and pull requests are public. Missing provider access, GitHub access or a required gate can leave a repair deferred, held or awaiting review while research continues.

## Concurrency safety

Apply [STD-CSE-01](STD-CSE-01.md) before changing concurrent or shared-state
paths, including Engineering-generated candidates. Record ownership,
linearization points, lock order, deterministic interleavings, failure and
recovery evidence in the review. A passing benchmark or a readiness probe is
not an ownership proof. Missing concurrency qualification for an affected
boundary or an unresolved material race blocks admission. Retain and transfer
the counterexample through META and STD-KTR-01; receiving projects retain
their own qualification and admission authority.
