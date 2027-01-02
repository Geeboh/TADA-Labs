# ATHENA manual installation and recovery — STD-LCM-01 assessment

**Disposition:** manual activation regression qualified in an isolated artifact fixture; **release readiness unproven**.

## 2026-12-28 — manual activation repair

Baseline: Geeboh/TADA-Labs main at `f6fa255786393690fb1cedd022e5416c3f61ae41` (tree `f0dbef33ca8551a64ef3bac596f8cd6c2b96d361`). The baseline source snapshot was compared against every Git blob identity in that tree before editing. No parent TADA data or production ATHENA state was accessed.

Before this repair, manual install/update with `--start` switched the launcher and previous-release link before starting the dashboard. An exited child left the selected revision active; a child that exceeded the wait window could produce a successful installer exit. Manual activation now waits for a fresh readiness announcement and an HTTP 200 on the selected dashboard listener while the new child is alive. An expired deadline or exit is a failure. It terminates/reaps the unconfirmed child (forced termination after a bounded grace period if required), restores the previous launcher or removes a failed first-install launcher, preserves the previous-release pointer and restores the update preference. If a previously running service was drained, the installer attempts to restart it at its prior address. Failure to recover is reported explicitly. The failed revision is recorded for the existing automatic updater so it will not immediately retry it; manual retry remains possible.

## Executed artifact/lifecycle checks

Command (Linux, CPython 3.12; four worker processes, disk fixtures):

```sh
ATHENA_QUALIFICATION_WORKERS=4 ATHENA_QUALIFICATION_TMPFS=disk \
  python3 -B -S -m athena.qualification
```

Result: **503 passed, 1 skipped, 0 failed, 504 expected**; 82 suites. The skip is the existing hosted GitHub Actions private-interface LAN case, which is not applicable outside that runner. All seven manual lifecycle cases passed.

| Required assessment | Executed assertion | Result |
| --- | --- | --- |
| Clean installation | Empty ledger and launcher path; materialize source blobs, start staged dashboard, confirm HTTP, assert selected launcher and no previous release | PASS (fixture) |
| Repeat installation | Materialize identical artifact again, drain and start dashboard, keep release identity and previous history | PASS (fixture) |
| State-preserving upgrade | Switch between separately materialized revision identities; compare SQLite logical dump, queued records, research settings and evidence bytes; preserve previous launcher and get HTTP | PASS (fixture) |
| Failed upgrade — child exits | Real candidate subprocess exits nonzero; active launcher, rollback history, update preference and prior HTTP service restored; reject success message | PASS (fixture) |
| Failed upgrade — unconfirmed startup | Real candidate emits the expected URL but never answers HTTP and ignores SIGTERM; timeout, forced termination/reaping, failed-revision hold, old launcher and HTTP restored; preserve evidence | PASS (fixture) |
| Failed first install — exit and timeout | No launcher or previous-release pointer remains; candidate child reaped; user state and preference retained | PASS (fixture, two cases) |
| Failed update while stopped / failed recovery | Restore old launcher without starting intentionally stopped service; separately report failure to restart old service and never reactivate candidate | PASS (fixture, two cases) |
| Explicit rollback and removal | Select previous materialized revision; remove only owned launcher, retaining both release trees and byte-identical user evidence and logical SQLite state | PASS (fixture) |

The artifact fixture in `tests/test_manual_lifecycle.py` invokes the actual installer and its real `materialize`, `launch`, `drain` and activation functions. It supplies deterministic Git blob transport and two fixture revision identities; the staged source, dashboard HTTP server and assets, locks, child exit/timeout, SQLite database and file transitions are real. OMP, production Git ref transport, the CLI doctor's branch/engine checks, nested full qualification, and live research dispatch are isolated at explicit test boundaries. Full offline qualification runs separately. The fixture does not claim these revisions are published Git commits or represent a migration between independently released historical schemas. No GitGuard check was fabricated on the real host; OMP was unavailable in the qualification workspace.

## Outstanding release-artifact gates

Before claiming release/integration readiness, record a second lifecycle assessment in a disposable isolated checkout on a supported host with real Bash GitGuard enabled, using the exact reviewed release SHA and its actual previously shipped artifact. Use a separate user/state root; never run destructive tests against a live ATHENA installation or shared TADA data.

1. Record the candidate and prior commit IDs, artifact hashes, Python/OMP versions, both GitGuard settings, available free space and test start/end times.
2. Run an actual clean install and repeat install through the release installer with real guarded fetch, offline qualification and doctor; verify HTTP, launcher identities, and logs.
3. Seed durable pending and reviewed research, configuration, per-lab pauses and evidence; run a compatible state-preserving upgrade with a live director and compare logical records and artifact/evidence hashes (allow only documented operational transitions).
4. Inject candidate startup exit and unconfirmed startup in the disposable release fixture; verify nonzero status, restored prior version, previous pointer, prior service availability, guard settings and ledger integrity. Assess interruption, child cleanup (including any detached workers), timeout/drain and recovery with active research. Test incompatible schema/engine releases are rejected; launcher rollback is not arbitrary data/schema rollback.
5. Run actual explicit rollback, then drain and uninstall. Verify retained state/evidence, installed version directories and owned worktrees; reinstall from the retained data and confirm recovery.
6. Run remote CI for the exact candidate head and retain the independent review and post-merge verification per repository governance.

**No production rollout, release designation, integration or authorization exception follows from this fixture pass.** The charter's project lifecycle requirement remains open until applicable release-host and project-specific assessments are recorded.

## Managed Python and local PostgreSQL lifecycle

Baseline: main `ea628df51c650f984674860302dec659d71fdb0d`.

This stage adds private contract-keyed virtual environment generations,
pinned storage dependencies, a fail-closed qualified-generation receipt,
managed full-runtime backup verification and explicit local PostgreSQL
provisioning and transfer. Selecting a database remains an operator decision.
Ordinary updates qualify their own environment, leave previous environments
untouched and retain the current trusted compatibility check before selection.

The managed lifecycle fixture exercises real venv creation and reuse,
failed-generation non-publication, installer interpreter selection, complete
archive verification/tamper detection, pre-provisioning drain rejection,
private credential reuse, ordered CLI stop/drain/doctor/setup/start and
existing service protection. The PostgreSQL fixture uses real pinned
dependencies, a dedicated database and role with a SCRAM verifier, interrupted
database creation/retry, automatic backup, explicit authority transfer,
idempotent active setup, new native research state and reverse transfer.
The OS package manager and service administration boundary is isolated in
tests; no production or shared host package/service operation is performed.
Existing mixed 64-slot research and review qualification remains mandatory.

The live host must still satisfy GitGuard, service/version prerequisites,
backup capacity, actual database and evidence checks, and sustained throughput
qualification. No claim of a successful live OS provision or migration follows
from fixture evidence. Backups remain local unless separately copied off-device.

## Inherited ACL environment repair

Host report: on the local ATHENA installation, both venv
`site-packages` directories were mode `0775` with extended ACLs even
though the launcher's shell umask was `0077`. Pip succeeded; storage
setup rejected the unsafe directories before migration, and storage
status remained SQLite.

A POSIX default ACL can determine child permissions instead of the
process umask. The updated installer uses a new permission-contract
identity, creates a completely new private generation, removes inherited
POSIX access/default ACLs **only on that new owned generation directory**
before populating it, enforces umask `0077` during construction, validates
the generated tree before executing or publishing it, and restores the
calling umask. Python distributions can also copy a group-writable template
mode independently of umask (observed in CI's Conda Python). Fresh, still
unpublished owned files and directories are tightened before every execution
boundary; symlinks are never chmodded and hardlinked/foreign artifacts are
refused. Reuse only validates, never repairs previously published content. The existing site-packages checks are retained and now
check every directory component without following symlinks. Refusal to
clear an inherited ACL, unsafe artifacts or external links fails closed.

Existing environments from the older contract remain untouched and
unselected by the new contract; they are not made trustworthy by chmod
or reused. Parent permissions, parent ACLs, old receipts, research and
database authority are not modified. A failed build is never published.
A normal guarded update and repeated `athena storage setup --start`
create the new environment and resume the existing storage workflow.

The regression uses actual Linux POSIX ACL inheritance and verifies mode
`0775` despite umask `0077`, unchanged parent ACLs, new private
site-packages, preserved legacy generations, unsafe artifact rejection,
failure before execution, and a real PostgreSQL/DuckDB migration fixture
on an ACL-bearing environment root. The storage CI job requires POSIX
ACL support; it cannot silently skip the inherited-ACL regression.
Host filesystem-specific behavior remains subject to actual host
qualification. No host ACLs or research were modified remotely.


## Forward installer handoff (protocol 1)

A pre-handoff manual launcher could terminate a progressing native Doctor
after 600 seconds even when the selected release had already replaced that
deadline with a progress watchdog. The managed updater had already delegated
Doctor/startup but still staged and qualified using the installed installer.

The forward-update transport now resolves one full fetched commit, checks
the standalone installer Git blob framing and digest, loads it in a private
temporary directory and delegates materialization to that installer. The
materialized installer must match the selected Git bytes. Protocol 1 is a
stable standalone bootstrap interface: preserve `INSTALLER_HANDOFF = 1`,
`materialize(root, versions, sha)` with explicit paths (no reliance on
bootstrap siblings), and the returned staged installer lifecycle functions.
The candidate owns qualification, Doctor and candidate launch policies;
manual activation receives the calling runtime's guarded selection and
recovery callbacks. A fresh bootstrap runs the native receipt-drain check
from the pinned installed authority (or the verified candidate on first
installation), not from the possibly stale checkout or temporary installer
location. The automatic supervisor retains its session/CI/pin
eligibility and existing failure quarantine. Older explicit pins and
rollback keep the calling installer's compatibility boundary. Unpinned
forward updates without the contract fail closed rather than silently
reverting to obsolete limits.

Regression fixtures distinguish candidate and installed staging, Doctor,
drain, activation and launch functions; exercise a separately loaded Git
blob; reject a modified installer before execution and missing handoff
contracts; and retain failed startup recovery, pending receipt, active
director, opt-out and changed-head tests. The hosted/fixture qualification
does not establish performance on the live 105,800-trial authority. A
one-time fresh official bootstrap is required for a launcher that predates
this protocol and cannot finish its own upgrade.


## Corpus-scale activation receipt gate

A live offline Parquet qualification verified 105,800 trials and 1,034,520
receipts, yet the installed launcher's three-second statement deadline canceled
its final receipt acknowledgement join. The same exact pinned guard passed
in 6.31 seconds using a 60-second deadline (connection ~0.15s). This is an
activation-policy defect, not evidence loss or a failed conversion.

Activation still holds director exclusion and opens the installed authority's
verified interpreter in a read-only repeatable-read transaction. For a new
runtime, it checks the analysis marker and every receipt identity/digest in
bounded ordered pages of 16,384 with indexed acknowledgement probes. No
payload decoding, proof-cache trust, row updates or acknowledgement shortcuts.
Legacy authorities retain their exact original predicate. The child uses a
120-second per-statement safety bound and the parent's existing 180-second
no-progress watchdog, reporting only completed stages/pages, elapsed time and
sanitized failure class/SQLSTATE or the explicit pending-obligation message.
No live PostgreSQL settings change. A real pending receipt or durable analysis
still refuses activation; stalled, failed and interrupted checks fail closed.

For a launcher predating this repair, use the exact reviewed installer blob
from guarded fetched main as a one-time bootstrap (see the forward handoff
above). Run ordinary `update --start`, not `--parquet`; completed Parquet
preparation is retained and release qualification will still check the archive.
Do not manually replace the launcher or skip the drain gate. Paged scans are
linear in receipt identities; they are not a constant-time obligation index.

## Installer drain ownership and STD-CSE-01

Reported counterexample: the managed dashboard withdraws its URL and scheduler
session before its HTTP socket closes (it is still draining the director).
The installer must not infer a free port from the absence or value of either
record. A speculative bind of the requested LAN endpoint failed with EADDRINUSE
while that legitimate old owner was still running.

The lifecycle lock order for participating callers is installation → dashboard
→ director → ledger authority. The installer holds installation ownership
through staging, drain, activation and readiness/recovery. The dashboard holds
dashboard ownership until HTTP close and all supervised work joins. A
standalone director or foreground dashboard admits under installation ownership
before acquiring its own lock, checks that an installed runtime is still
selected, then releases installation ownership so it can be drained. A managed child inherits the launcher's admission; the dashboard's
supervised director inherits the dashboard's admission. Release selection
holds dashboard and director exclusion from receipt checks through atomic link
selection. Shutdown waits for dashboard ownership to end; an idle shutdown
still publishes the shutdown marker. Progress records and metadata are
advisory only; read once from an opened descriptor. Only the actual server bind
under dashboard ownership determines whether the external port is available.

Regression qualification uses a real socket and flock, explicitly withholding
the URL or reporting a stale endpoint while the old owner is still listening,
and events to control release. Also test foreground admission against an
installer, independent director admission, active-dashboard selection
rejection, synchronous shutdown, suspended stale-version admission,
an already-requested drain after session withdrawal, and vanished/linked
advisory records. Existing
activation, rollback, receipt and evidence preservation tests remain mandatory.
Older installed launchers retain their authority/rollback guard on the first
transition (the fetched installer supplies the corrected drain). Legacy
independently invoked runtimes and unrelated external processes cannot be
fenced by a new runtime's advisory locks; external bind failures must remain
errors, never cause another service to be killed. The fixture is not evidence
that every live host or all future interleavings are race-free.

Remaining coverage: the legacy first-step launcher and explicitly invoked
older or unmanaged artifacts cannot enforce new admission fencing. The
existing startup protocol uses a fresh log readiness line plus HTTP and
child liveness, not an authenticated child-specific readiness channel.
This scoped repair does not constitute a whole-repository concurrency
audit; prioritize identity-bound startup/rollback and the evidence,
scheduler, publication and analysis boundaries in subsequent STD-CSE-01
assessments.

### Pinned journal recovery on update

A stopped installation may have acknowledged-but-not-retired files,
unprojected native receipts or deferred analysis following an outage.
A manual candidate's doctor first attempts offline recovery with the selected
runtime; live producers retain ownership and recovery is deferred to drain.
Before any forward selection, manual activation and the managed supervisor
replay outstanding obligations in the pinned runtime after drain. Recovery
does not initialize a ledger, change the selected engine, reset claims, render
the library, or discard a malformed receipt. Native pending worklists are hints; the pinned canonical acknowledgement/analysis
relation remains authoritative. No-work hints avoid a redundant canonical
anti-join: a receipt-gate failure triggers one bounded authoritative replay
and a fresh guarded check; other gate failures never get this retry.
The final existing guarded selection still verifies every obligation under
dashboard and director ownership. A recovered receipt is retired only by the
existing exact identity, transaction and durable acknowledgement contract.
Failure, timeout or incompatible runtime keeps the old selection (or reports
blocked recovery if a failed candidate has its own unresolved receipts).

STD-CSE-01: installation ownership precedes dashboard and director locks;
recovery passes both held file descriptors to the child (even parent death
cannot release ownership while it is writing) while the child obtains the normal authority and native
director advisory session lock. Early recovery never waits for an active owner.
The independent guarded switch re-acquires both locks and validates again;
there is no check-then-act admission based on the recovery observation.
Automatic qualification outside installation ownership does not mutate the
journal; automatic recovery occurs only after the session's drain under
installation ownership. The failed candidate is itself the pinned authority
for recovery before a reverse switch. No cross-version replay is permitted.
An already-installed older automatic supervisor has its existing fail-closed
guard; the first manual update invokes the qualified candidate's activation
and recovery helper even from the older launcher.

STD-ORS-01/STD-KTR-01: recovery reports the stage, projected receipt count and
elapsed time, uses a bounded 900-second child deadline, and never compares or
renders the full research corpus. Existing software, compatibility, branch,
GitGuard and evidence qualification gates remain. Existing content proofs
and archive partition seals stay in the same authenticated namespaces; do not
invalidate them merely because the launcher or journal lifecycle changes.
There is one candidate evidence scan per update attempt, not another after
recovery. A retry still checks the actual current content/identity, expiry,
authority, archive generation and validator contract; unchanged valid proofs
are reused, while altered or expired content is verified. No blanket reuse
of the previous doctor's successful process exit is safe. Production elapsed
time depends on native identity reconciliation, pending work and storage I/O;
the hosted fixture does not reproduce the owner's million-receipt corpus.
