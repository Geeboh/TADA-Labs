# ATHENA storage transition — stage 1

This is an additive, reversible migration stage, not a live database cutover.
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
The existing managed runtime still opens SQLite. Do not configure a live
service to use the native candidate or remove the original source.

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

Still required before operational authority changes: route every direct
SQLite consumer (including installation, maintenance, dashboard and
approval paths) through a qualified backend; test mixed sustained
scheduler workload, concurrency, crash recovery, backup/restore,
migration/rollback and live-host shadow results. Do not infer qualification
from the successful fixture or switch backends while running.
