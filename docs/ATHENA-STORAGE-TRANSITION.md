# ATHENA storage transition — stage 1

The following sections document the original additive staging phase. See the final operational authority section for the explicit host cutover.
SQLite remains the **only authorised operational ledger** until the full
operational backend contract and live-host qualification pass. No automatic
fallback, dual-writer mode or deletion of historical research is introduced.

## Architecture and interchangeability

- Append-only partitioned journals are the publication boundary. The continuous
  director submits bounded projection work to a separate thread-owned connection;
  the scheduler can admit work while evidence is being projected. Existing
  durable claims are retained until acknowledgement, with the existing bounded
  outstanding window and timed comparison safeguards.
- Full canonical journal receipts are stored as immutable SHA-256-addressed
  objects in `evidence-objects-v1/XX/<digest>` using a same-filesystem hard link
  to the already durable receipt, before their ledger transaction
  commits. Existing ledger evidence remains intact. Old receipts already retired
  by earlier releases are not reconstructed. No automatic object collection or
  source pruning; an interrupted projection may leave an unreferenced object.
- `athena.storage_backends.fixture(name,location)` is a selectable adapter
  registry for disposable comparative fixtures. SQLite and PostgreSQL implement
  identical seed, claim, record (including idempotent replay), read and close operations. Backend-specific
  SQL stays inside those adapters. Unknown backends fail; no implicit fallback.
  This is a qualification interface, **not** a switch for the production ledger.
- PostgreSQL staging loads every source user table and SQLite sequence, preserving
  schema definitions, row identity, nulls, binary values and dynamic mixed values.
  PostgreSQL tables are staged data, not the operational schema. Original
  constraints, triggers and indexes are recorded, not translated or activated.
- DuckDB builds derived, compressed Parquet files from the same snapshot, checks
  each row digest and writes an analytics manifest. It is not a transaction or
  approval authority. The output may be regenerated.

## Staging (operator-controlled, optional)

Use a guarded checkout of the qualified revision. The optional dependencies
are independent of the existing standard-library ATHENA installation.

    python3 -m venv .runtime/athena-storage-venv
    .runtime/athena-storage-venv/bin/pip install -r requirements-storage.txt

Stop ATHENA and drain all claims and outstanding journals; ensure the managed
dashboard is stopped too. The snapshot operation obtains both locks and refuses
pending work or source integrity failures.

    .runtime/athena-storage-venv/bin/python -m athena.storage_transition snapshot

Record the returned absolute snapshot path. Supply a dedicated staging database
and a new, unique schema name. Set `ATHENA_STAGE_POSTGRES_DSN` privately in the
environment; do not put credentials into Git or shell history.

    .runtime/athena-storage-venv/bin/python -m athena.storage_transition postgres /path/to/snapshot/director.db --schema athena_stage_candidate
    .runtime/athena-storage-venv/bin/python -m athena.storage_transition parquet /path/to/snapshot/director.db /path/to/new-analytics-directory

All staged PostgreSQL rows are copied and read back within a single transaction.
An existing schema or failed hash aborts rather than overwriting it. PostgreSQL
fsync and synchronous commit must be enabled. The original ledger, external
artifacts, approval records and source journals are not deleted or relocated.
The SQLite snapshot is not a backup of external artifacts; retain the entire
original ATHENA runtime tree as part of a separate verified backup.

## Operational activation gates (not satisfied by stage 1)

1. Introduce one backend-neutral operational contract for transactions, durable
   claims/leases, idempotent journal projection, controls, review and approval,
   discovery lineage, maintenance, snapshots, recovery and health.
2. Port and verify remaining SQLite-specific queries, triggers, transactional
   admission and direct connections, preserving whole-transaction semantics.
   Each backend must report its capabilities and fail closed if unsupported.
3. Qualify identical workload and integrity results for SQLite and PostgreSQL,
   including sustained 64-slot use, contention, concurrent readers, interruption,
   stale claims and recovery, backup restoration, migrations and lifecycle rollback.
   Test new engines in isolated fixtures before giving them operational authority.
4. Run live-host shadow qualification against a stopped, verified snapshot of
   the actual research ledger. Verify row and evidence digests and external
   artifact inventory; test operational rollback and explicit configuration.
5. Only an explicitly authorised, drained, validated cutover may transfer
   operational authority. No automatic engine switching while live.

Until then use the existing `athena update --start` lifecycle only for merged,
qualified code. It does not convert the live database or install PostgreSQL.

## Native operational contract candidate

A separate, explicitly selected PostgreSQL backend now imports the exact
qualified ledger schema (including constraints, indexes, history and
invalidation triggers, row IDs and identity high-water marks) into a new
native schema. It keeps the drained source untouched. Any source schema
variation, integrity failure, or row digest mismatch aborts import.

    .runtime/athena-storage-venv/bin/python -m athena.postgres_ledger /path/to/snapshot/director.db --schema athena_native_<32_lowercase_hex_digits>

Use a unique schema and the private DSN described above. This command is a
native **qualification import**, not an authority transfer. Test clients
explicitly select `ledger.connect(base, backend="postgresql", dsn=..., schema=...)`.
Unknown backend names and incomplete PostgreSQL settings fail closed. The
SQL adapter is only for trusted checked-in application SQL; it is not an
arbitrary SQL privilege sandbox or an authorization boundary.
The original managed runtime still used SQLite at this qualification stage. The final operational authority section supersedes that limitation.

The dedicated PostgreSQL fixture migrates 66,000 synthetic historical
trials, verifies source and target fingerprints, performs actual trial
claim/completion, three 64-slot independent-review claim and durable
projection waves, technical study admission, status and stop. The review
fixture produces escalation receipts, not synthetic scientific acceptances.
This is bounded claim/projection qualification, not a sustained mixed
host benchmark. Native writes currently preserve the existing single-writer
transaction invariant with a schema-scoped advisory lock; MVCC permits
concurrent readers but does not by itself guarantee faster projection.
The journal archive now batches directory syncs, and admission accounts
for committed receipts until the director retires their in-flight entries.

At the original qualification stage, the following work remained: route every direct
SQLite consumer (including installation, maintenance, dashboard and
approval paths) through a qualified backend; test mixed sustained
scheduler workload, concurrency, crash recovery, backup/restore,
migration/rollback and live-host shadow results. Do not infer qualification
from the successful fixture or switch backends while running.

## Operational PostgreSQL authority (explicit host operation)

The managed runtime now reads a private persisted authority marker, not an
environment default. SQLite is selected only when that marker is absent.
Native operational sessions use PostgreSQL serializable write transactions and
repeatable-read snapshots; ordinary readers and non-conflicting writers run
concurrently. The existing control priority turnstile and bounded retry of
known transaction aborts remain. A schema-wide director lease prevents a
second director; a shared authority lease prevents reverse cutover while
connections remain. Uncertain commits are not treated as retryable contention.
The optional isolated staging interface remains distinct.

Install on the guarded current ATHENA host, after updating to a revision
containing this section. The owner must provision a dedicated PostgreSQL 16+
database/role with schema ownership, durable fsync and synchronous commit,
UTF-8 encoding, and adequate connections for 64 workers plus control/observer
sessions. Prefer local Unix socket authentication or TLS-verified remote
connections. Do not expose the server to the LAN unnecessarily.

1. Install the pinned private driver in the canonical checkout:
   
       umask 077
       mkdir -p .runtime/athena/storage-driver
       python3 -m pip install --target .runtime/athena/storage-driver 'psycopg[binary]==3.2.10'

   This directory is deliberately used by the managed `-S` runtime and
   independent review subprocess. Do not install arbitrary packages there.
2. Stop research and drain the managed dashboard. Foreground sessions must
   terminate gracefully. Verify a separate backup of the **entire**
   `.runtime/athena` tree, including journals, evidence objects, configuration
   and artifacts. The migration refuses running claims and pending receipts.

       athena stop
       athena shutdown
       athena doctor --read-only
       
3. In the same terminal, supply the dedicated DSN privately; it may reference
   an owner-readable PostgreSQL service file or password file. Do not put a
   password in shell history or command-line arguments.

       read -rs ATHENA_POSTGRES_DSN
       export ATHENA_POSTGRES_DSN
       athena storage migrate --backup-confirmed
       unset ATHENA_POSTGRES_DSN
       athena storage status
       athena doctor --read-only
       athena launch

   All source table fingerprints and the retained content-addressed evidence
   references are checked before the atomic authority marker installs.
   Original SQLite bytes and the verified source snapshot remain under
   `storage-staging/snapshot-*/`. If migration fails before authority
   preparation, SQLite remains authoritative. If status reports
   migration-prepared, repeat the migration command to finish archiving
   and publish active authority. Ordinary clients refuse the prepared state.
   Status does not reveal connection credentials. Do not run an older runtime
   directly: legacy rollback is refused by the supported installer.

4. Compare sustained throughput, journal pressure, retry rates, slot
   utilisation, discovery and review receipts against the same host's prior
   workload. PostgreSQL does not guarantee a speedup; serializable conflicts
   can still occur. No live-host throughput claim is made here.

To reverse the engine selection, drain and back up again; run
`athena storage rollback --backup-confirmed`. This exports the **current**
PostgreSQL ledger, verifies all table fingerprints, row identities,
constraints and archived receipts, seals the PostgreSQL authority and only
then reinstates SQLite. It never restores the frozen pre-cutover snapshot
over new research. If interrupted after rollback preparation, rerun the
same rollback command; normal ledger reads fail closed until completion.
`athena checkpoint` exports a new SQLite-format snapshot of the authoritative
PostgreSQL ledger, not of the retired source; external artifacts still require
a separate backup. Software rollback to a SQLite-only runtime is refused while
PostgreSQL is authoritative. Schema-changing future releases must implement
an explicit native upgrade or reverse-transfer first.

Local/CI qualification uses actual PostgreSQL with a 66,000-row historical
fixture, three mixed 64-slot waves, real independent verification and ABBA
measurements, concurrent non-conflicting writers, the elastic director
regression, checkpoint, interrupted reverse cutover and post-migration receipt
preservation. It does not provision or benchmark the owner's live server.

### STD-LCM-01 managed setup (recommended)

After the usual guarded update, select PostgreSQL explicitly:

```sh
athena update
athena storage setup --start
```

If the older launcher has an active dashboard, stop and drain it before the
first update (or update with `--start`, then use the setup command). Setup
stops admission, drains the dashboard, runs the read-only doctor, builds
ATHENA's private pinned virtual environment, verifies a complete offline
runtime tar archive, provisions a unique database/role and transfers the
ledger. The backup is retained under `.runtime/athena-backups/` with mode
0600. This is a local recovery copy, not an independent off-device backup.
Keep an additional independent copy for disk failure protection.

The environment generations are under
`.runtime/athena/environments/<contract>-<generation>/.venv`. Default SQLite
uses a minimal environment; PostgreSQL adds pinned psycopg, binary driver,
DuckDB and typing-extensions. Qualification and activation do not modify the
system Python or an existing environment. An optional owner-controlled
`ATHENA_WHEELHOUSE` directory permits a network-free installation of the same
pins. The old manually installed `storage-driver` is neither deleted nor
overwritten. It remains an explicit compatibility path for legacy runtimes.
Uninstall retains research, databases, backups and environment generations.

Automatic local service provisioning supports root on Debian/Ubuntu with
PostgreSQL 16+ accessible through the distribution's default local socket and
TCP 127.0.0.1:5432. It installs the missing distribution PostgreSQL package,
starts the service if necessary, generates a dedicated role/database and
private credentials (only a SCRAM verifier is sent in role creation SQL); it never modifies existing database objects, authentication
rules or shared service settings. If the distribution offers an older
PostgreSQL release, setup refuses migration. For an existing or remote
PostgreSQL 16+ server, supply `ATHENA_POSTGRES_DSN` privately and run the same
setup command; no OS provisioning is then performed.

If setup fails before the transfer, SQLite remains authoritative and no
research is deleted. Repeat setup once the reported blocker is resolved;
generated credentials and completed database provisioning are reused.
A prepared migration is resumed by the same command; a prepared rollback
must be completed first. The command intentionally does not silently switch
engines or start an unverified ledger. Reverse transfer remains
`athena storage rollback --backup-confirmed`.

#### Site-packages and inherited ACLs

On filesystems with default POSIX ACLs, a restrictive shell umask alone
may still produce group-writable dependency directories. Managed
environment permission contract 2 isolates the newly created generation
before installing packages, tightens modes on fresh owned artifacts (including
copied activation templates) and verifies the tree before using it. It
never changes the parent ACL or weakens the site-packages security
check. Older generation directories and receipts are preserved but not
reused by the hardened contract. After updating, repeat
`athena storage setup --start` if the earlier setup stopped at
`Unsafe managed site-packages`; no manual chmod, ACL deletion, package
reinstallation or database changes are required.

### Native runtime responsiveness qualification

A successful authority transfer is not sufficient to qualify live operation.
The owner-host failure after cutover exposed three distinct paths: PostgreSQL
reported a known-aborted lock conflict during journal projection, a buffered
full-result scan exhausted the META worker's 512 MiB address-space budget, and
the dashboard did not obtain its status snapshot within the client deadline.

The native ledger now uses bounded server-side cursors for historical
packet traversal (16 rows per fetch), including META, institutional and
history analysis. The historical identity/digest checks remain unchanged.
Native sessions disable JIT compilation overhead for operational statements;
newly imported isolated schemas receive planner statistics before activation.
No schema change, native authority transfer, or historical deletion is needed
for existing PostgreSQL installations.

Dashboard status uses a read-only repeatable-read transaction, one grouped
trial tally, and a bounded recent-result projection. Native status polling
coalesces concurrent requests into one refresh with per-statement limits and
a bounded HTTP wait. History and rules use separate coalesced refreshes so
unconditional browser polls do not multiply historical scans. Old status
snapshots explicitly show age and lock controls;
a committed control invalidates any in-flight prior snapshot. Maintenance
checks run independently of HTTP request acceptance. A failed read is not
reported as a fresh snapshot. Historical analysis remains asynchronous and
coalesced, with a size-derived bounded runtime allowance and the same memory
and shutdown safeguards.

Known-aborted native journal projections retain the original receipts, reduce
batch size, back off briefly, and avoid synchronous diagnostic writes that
would compound contention. While recovering, new claims yield to projection;
existing work continues to run and journal. Unknown commit outcomes and
integrity errors are not silently retried as lock conflicts.

Qualification exercises 66,000 packet-shaped rows with over 750 MiB of logical
result text under the real 512 MiB META process ceiling, a native HTTP status
read during an uncommitted writer and historical scan, and actual journal
lock conflict followed by exact replay. The mixed 64-slot qualification and
all lifecycle and authority contracts remain required. These fixtures are
synthetic and do not establish live-host latency or discovery quality.

### Offline evidence conversion (native PostgreSQL)

Routine software installation must not repeatedly fetch and decode the entire
historical result corpus. An explicitly requested offline conversion installs
transactional evidence change tracking in a separate PostgreSQL schema and builds
a private compressed, content-addressed archive under
`.runtime/athena/evidence-conversion-v1/`. It retains **all** original PostgreSQL
rows, legacy archive objects, journals, evidence hashes and approval decisions.
The archive's single-writer local SQLite index/object pack is not the operational
database, and is never used for scientific decisions or scheduler admission.
Identical canonical payloads are stored once; canonical native receipt envelopes
can reference the same payload as a trial where the exact bytes match.

From the canonical checkout, use the latest official installer:

```sh
curl -fsSL https://raw.githubusercontent.com/Geeboh/TADA-Labs/main/athena-install | python3 - update --archive --start
```

The installer stages and tests the exact guarded revision, stops admission,
drains the managed service and confirms exclusive authority before conversion.
Foreground directors must be stopped explicitly. Conversion checkpoints bounded
batches durably and can resume after interruption using the same command. The
source is not removed on failure or cancellation. Ensure adequate free local
space for the additional compressed archive; this does not reclaim the original
database space. The first conversion must read and verify every recoverable
native payload; the real duration is storage- and corpus-dependent. Existing
legacy journal files remain untouched.

After a complete conversion a normal `athena update --start` checks the source
catalog, current metadata and acknowledgement state, and revalidates only new or
transactionally changed evidence. Each proof binds source authority, tracking
generation, validator contract, row identity, mutation stamp and payload hash
with an owner-private MAC. Disabled or changed trigger catalogs, missing
checkpoints and incompatible validation contracts cannot authorize skipping
records. If the archive is lost or the validation contract changes, rerun the
guarded offline conversion command; do not bypass qualification. The conversion does not treat the archive as the operational
authority. A privileged database administrator must not disable or bypass
evidence triggers or modify their catalog; ordinary row mutations and deletes
invalidate previous stamps, including deletion/reinsertion.

`athena storage archive-audit` reconstructs and verifies each archived entry.
`athena doctor --full` independently reads and verifies original source payloads
without relying on the mutation proofs. Use this separate full scrub to detect
physical corruption not represented by transactional mutations. Run these
maintenance checks periodically and before any future physical storage cutover.
Archive errors or interrupted conversion do not justify bypassing the normal
release checks; resume the conversion, and retain the original source.

This phase deliberately does not evict the live PostgreSQL payload columns or
replace query readers with archive references. Physical reclamation, online
archive ingest and a Parquet/DuckDB historical read tier require separate
qualification and rollback against the live corpus. Fixture tests are not
live-host performance qualification.

### Direct Parquet evidence tier (next phase)

The new `--parquet` installer option, and `--archive` on a release that
supports Parquet, prepare immutable compressed segments directly from the
drained PostgreSQL authority. No intermediate SQLite conversion is required.
Source metadata is selected without fetching hot result text; bounded COPY
batches transfer missing exact payloads once. Each segment is content-addressed,
fsynced and read back before its append-only PostgreSQL registry transaction
commits. A cancellation preserves the last committed batch and all original
PostgreSQL evidence. Prior archive packs and journal files remain untouched.

1. From the canonical checkout, stage and install the guarded release without
   starting the director:

   ```sh
   curl -fsSL https://raw.githubusercontent.com/Geeboh/TADA-Labs/main/athena-install | python3 - update --parquet
   ```

2. Retain and verify a recoverable backup of the PostgreSQL authority **and**
   the complete private ATHENA runtime, including `parquet-evidence-v1`
   and its private key. Confirm free space on the PostgreSQL server volume:
   physical table rewrites require temporary disk space and WAL headroom.
   After the dashboard and all director sessions are drained, explicitly run:

   ```sh
   athena storage cold-reclaim --backup-confirmed --start
   ```

   This operation revalidates stored references against actual reconstructed
   objects before replacing eligible large payloads, preserves the logical
   bytes and all scientific decisions, restores trigger modes in the same
   transaction and activates a distinct contract older runtimes must reject.
   Nonbeneficial or oversized projections stay hot. PostgreSQL `VACUUM FULL`
   and `ANALYZE` then reclaim the two evidence relations; the report measures
   their actual before/after sizes, not the net storage used across all tiers.
   Failed physical rewrites do not undo the already durable logical activation.
   Rerun the command during a maintenance window; never delete archive segments.

3. `athena storage status` identifies prepared and compacted states.
   `athena storage cold-audit` hashes the registered segments and independently
   verifies all current trial and receipt bytes. Historical unreachable
   segments are retained; audit does not reinterpret superseded records.

4. To return to the original PostgreSQL layout before selecting an older
   release, stop/drain the dashboard, retain a verified backup and run
   `athena storage cold-restore --backup-confirmed`. The exact logical bytes
   are restored, including when newer hot evidence has been added. The
   existing portable SQLite checkpoint/rollback reads the full logical rows.

PostgreSQL remains authoritative for scheduling, review authority, searchable
metadata and provenance. DuckDB reads the cold content-addressed segments
lazily; a process-wide bounded cache avoids a separate historical segment
cache per operational lane. New receipts and results still commit directly
to PostgreSQL, and new or changed hot evidence is verified during installation
until a subsequent explicitly guarded preparation/reclamation. Automatic
online reclamation is not enabled. No system-wide PostgreSQL settings are
changed. Qualification on a synthetic corpus cannot establish live disk
throughput, rewrite headroom or sustained 64-slot learning performance.

### Configurable cold archive placement

The default remains `.runtime/athena/parquet-evidence-v1` on the workspace
filesystem. PostgreSQL data, WAL, the durable outage journal and the private
runtime are not moved by this command. Provision a durable owner-only
directory on the desired mounted storage. Do not use tmpfs or disable
durability. Stop the dashboard and verify a recoverable backup of PostgreSQL,
the private runtime and all external archive directories before relocation.

```sh
athena storage cold-plan
athena shutdown
# Replace with an existing private directory on the desired tier.
athena storage cold-relocate --destination /mnt/athena-fast/parquet-evidence-v1 --backup-confirmed
athena storage cold-plan
```

Relocation copies and hashes every registered segment and the private key,
resumes only matching existing files, fsyncs the destination files and
directories, and commits an authority-bound placement contract only after
verification. The old directory is retained, including unregistered files.
Older runtimes reject the new contract rather than silently appending to
the retained source. Include the immutable private placement descriptors in
backups. Missing or altered descriptors or a missing archive fail closed.
Return placement to the original directory with the same command and its
absolute path; all current segments are verified again, including later
additions. No source deletion, automatic mount changes or global sync.

`cold-plan` reports prepared segment bytes, physical relation sizes, archive
placement and free space there. It does not certify server-volume free space,
WAL capacity, backup recoverability or expected savings. Verify those before
`cold-reclaim --backup-confirmed`. Reclamation reports measured physical
relation bytes reclaimed, excluding registry/Parquet overhead, WAL, snapshots
and actual filesystem free-space changes. Restore preserves selected placement
and exact logical evidence. Older runtime compatibility also requires returning
placement to its default and restoring hot payloads.

After restart, use `athena diagnose --seconds 120`. The export distinguishes
a fresh active scheduler from stale or inactive saved observations, reports
observed durable/projection/derivation rates, and includes bounded META
learning snapshots at both interval boundaries. Census deltas apply only to
the same pass; resets are not negative work. Trial validation, replay/proof
reuse, knowledge transfer and prospective forecast skill are separate metrics,
not acceptance authority or proof of scientific benefit. Missing observations
are not zero throughput. Diagnostic exports contain no archive paths, evidence
payloads or decision text. Live qualification requires repeated comparable
workloads and observation windows.

## Independent immutable archive integrity

An explicitly confirmed offline `athena storage cold-seal --backup-confirmed`
qualifies the actual archive tier for independent archive integrity. Routine
update and startup can then reuse authenticated current immutable segment
proofs; actual reads and scheduled full scrubs remain cryptographically
checked. Unsupported storage, unavailable capability, and unsealed files
retain full hashing. See the [integrity contract and one-time procedure](ATHENA-ARCHIVE-INTEGRITY.md).

### Local PostgreSQL filesystem placement and connectivity

Keep the live PostgreSQL cluster on a capacity-qualified filesystem, rather
than assuming the distribution's root-volume default has room. For a dedicated
ATHENA cluster, the operator may use the repository-root `athena-data/postgresql/`
directory (ignored by Git). The existing private `.runtime/athena/` tree remains
unchanged. PostgreSQL must be able to traverse the dedicated data path without
relaxing permissions on the private runtime tree. The database directory itself
must remain owned by postgres with restrictive permissions. Do not put it under
an immutable release directory.

The distribution cluster may contain other applications: inspect its ownership,
tablespaces, WAL links, backups, mount availability and space before relocating.
An offline physical copy must be verified before changing the cluster's data
directory, and rollback must remain possible. Do not initialize a new cluster,
delete the original, change DSN/authority markers, or automatically move a
shared server. Host relocation remains an explicit operator operation; updates
never change PostgreSQL service settings. A backup on the same filesystem is
not an independent backup.

For an installed release supporting it, `athena storage preflight` checks the
existing authority marker, available root/state filesystem space, and a bounded
read-only PostgreSQL readiness query without scanning evidence. A fresh native
candidate performs the same probe before expensive release qualification;
failure prevents qualification/publication or draining. The probe neither
selects an authority nor replaces the existing compatibility and doctor gates.
It never starts the service or falls back to SQLite. Errors use fixed diagnostic
categories rather than raw libpq messages, which may contain credentials.
Under STD-CSE-01 the nonblocking shared authority lock fences the observation
against storage transitions; installation ownership and later activation
checks remain unchanged. The existing authority-lock helper may create its
private coordination lock if missing on a native state; it never changes the
database or authority marker. Fresh state creates no lock. Under STD-ORS-01 and STD-KTR-01, record connection
readiness separately from scientific/evidence integrity and never treat a
successful probe as approval. The standalone and update probe subprocesses have a 25-second deadline (the
installer may need to prepare its pinned driver environment first);
individual connection and query limits are five and three seconds respectively.
Root/state capacity is observational and does not locate a remote PostgreSQL
server's actual data volume.
