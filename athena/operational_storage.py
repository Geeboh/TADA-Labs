"""Guarded offline authority transfer and exact PostgreSQL-to-SQLite checkpoint.

No implicit rollback to the frozen source is permitted. The host operator runs
this with the dashboard drained and a full runtime backup already verified.
"""
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import time
from uuid import uuid4

from . import backend, workspace, resilience, storage_transition, result_journal, postgres_ledger


def drained(base, db):
    storage_transition.assert_drained(db)
    journal=result_journal.open_existing(base)
    if journal is not None and any(journal.pending()):
        raise ValueError("Durable journal receipts remain; recover and drain first")
    return backend.verify_archive(base,db)


def migrate(base,dsn,*,backup_confirmed=False,prepare=None):
    if not backup_confirmed and prepare is None: raise ValueError("A verified backup of the full ATHENA runtime is required")
    if not dsn and prepare is None: raise ValueError("Set ATHENA_POSTGRES_DSN privately")
    base=Path(base)
    backend.driver(base)
    with (workspace.exclusive(base,"installation"),workspace.exclusive(base,"dashboard"),
          workspace.exclusive(base),workspace.exclusive(base,"engineering"),backend.transition(base),
          resilience.admission(base/"control-admission.lock",priority=True,deadline=time.monotonic()+20)):
        cfg=backend.configuration(base)
        if cfg["backend"]=="postgresql":
            if cfg.get("phase")!="migration-prepared":
                raise ValueError("PostgreSQL is already authoritative or rollback is in progress")
            source=Path(cfg["source_snapshot"])
            if storage_transition.qualified_snapshot(source)!=cfg["source_sha256"]:
                raise ValueError("Prepared migration source has changed")
            with closing(postgres_ledger.Session(cfg["dsn"],cfg["schema"],concurrent=True,base=base)) as db:
                db.own_director()
                db.own_authority(cfg["authority_id"],exclusive=True)
                if db.source_sha256!=cfg["source_sha256"]: raise ValueError("Wrong prepared migration")
                with closing(storage_transition.read_only(source,immutable=True)) as original:
                    if drained(base,db)!=drained(base,original): raise ValueError("Prepared archive differs")
                backend.publish(base,cfg)
                finish_migration(base,source,cfg)
                return dict(backend="postgresql",schema=cfg["schema"],snapshot=str(source),resumed=True)
        source=storage_transition.snapshot_locked(base)
        with closing(storage_transition.read_only(source,immutable=True)) as db:
            archived=drained(base,db)
        if prepare is not None:
            dsn=prepare()
        if not dsn: raise ValueError("Missing PostgreSQL connection configuration")
        schema="athena_native_"+uuid4().hex
        manifest=postgres_ledger.migrate(source,dsn,schema)
        identity=uuid4().hex
        with closing(postgres_ledger.Session(dsn,schema,concurrent=True,base=base)) as db:
            db.own_director()
            if drained(base,db)!=archived: raise ValueError("Archive inventory differs after migration")
            db.raw.execute("UPDATE athena_native_manifest SET authority_id=%s",(identity,))
            db.own_authority(identity,exclusive=True)
            cfg=dict(contract=backend.CONTRACT,backend="postgresql",dsn=dsn,schema=schema,
                     authority_id=identity,source_sha256=db.source_sha256,source_snapshot=str(source),
                     phase="migration-prepared")
            backend.publish(base,cfg)
            finish_migration(base,source,cfg)
        return dict(backend="postgresql",schema=schema,snapshot=str(source),
                    archived=archived,tables=len(manifest),rows=sum(v["rows"] for v in manifest.values()))


def activate_receipts(base):
    """Install only the additive native receipt catalog on a drained authority.

    Existing data and the authority marker stay unchanged. A failed DDL or
    manifest update rolls back atomically. An older runtime can no longer
    open the new catalog; reverse transfer is available through this release.
    """
    base=Path(base)
    backend.driver(base)
    with (workspace.exclusive(base,"updater"),workspace.exclusive(base,"installation"),
          workspace.exclusive(base,"dashboard"),workspace.exclusive(base),backend.transition(base),
          resilience.admission(base/"control-admission.lock",priority=True,deadline=time.monotonic()+20)):
        cfg=backend.configuration(base)
        if cfg["backend"]!="postgresql" or cfg.get("phase","active")!="active":
            raise ValueError("Receipt activation requires an active PostgreSQL authority")
        with closing(postgres_ledger.Session(cfg["dsn"],cfg["schema"],concurrent=True,base=base)) as db:
            db.own_director()
            db.own_authority(cfg["authority_id"],exclusive=True)
            if db.source_sha256!=cfg["source_sha256"]:
                raise ValueError("Wrong PostgreSQL authority")
            db.verify_contract()
            if db.receipt_objects:
                return dict(backend="postgresql",receipt_objects=True,already_active=True)
            # No pending or running work may be stranded across the contract
            # boundary. This is a transactional additive catalog upgrade,
            # not a data transfer: no old rows or file objects are rewritten.
            # The full archive verification remains part of authority moves.
            storage_transition.assert_drained(db)
            journal=result_journal.open_existing(base)
            if journal is not None and any(journal.pending()):
                raise ValueError("Durable journal receipts remain; recover and drain first")
            with db.raw.transaction():
                db.raw.execute("SET LOCAL synchronous_commit=on")
                postgres_ledger.create_receipt_table(db.raw)
                catalog=postgres_ledger.catalog_hash(db.raw,db.schema)
                changed=db.raw.execute("""UPDATE athena_native_manifest
                         SET contract_sha256=%s,catalog_sha256=%s
                         WHERE contract_sha256=%s AND catalog_sha256=%s AND authority_id=%s AND source_sha256=%s""",
                         (postgres_ledger.contract_hash(),catalog,db.contract_sha256,db.catalog_sha256,
                          cfg["authority_id"],cfg["source_sha256"])).rowcount
                if changed!=1:
                    raise ValueError("Native catalog changed during receipt activation")
            # The session is deliberately discarded: cached inventory and
            # manifest belong to the prior contract; do not reuse that session.
            return dict(backend="postgresql",receipt_objects=True)


def activate_indexes(base, *, status_projection=True, receipt_queue=None):
    """Qualified native-only indexes, atomic catalog update, no row migration."""
    from . import pg_indexes, pg_counts, pg_tuning, pg_receipt_queue
    base=Path(base)
    backend.driver(base)
    with (workspace.exclusive(base,"updater"),workspace.exclusive(base,"installation"),
          workspace.exclusive(base,"dashboard"),workspace.exclusive(base),backend.transition(base),
          resilience.admission(base/"control-admission.lock",priority=True,deadline=time.monotonic()+20)):
        cfg=backend.configuration(base)
        if cfg["backend"]!="postgresql" or cfg.get("phase","active")!="active":
            raise ValueError("Index activation requires an active PostgreSQL authority")
        with closing(postgres_ledger.Session(cfg["dsn"],cfg["schema"],concurrent=True,base=base)) as db:
            db.own_director()
            db.own_authority(cfg["authority_id"],exclusive=True)
            if db.source_sha256!=cfg["source_sha256"]:
                raise ValueError("Wrong PostgreSQL authority")
            db.verify_contract()
            storage_transition.assert_drained(db)
            journal=result_journal.open_existing(base)
            if journal is not None and any(journal.pending()):
                raise ValueError("Durable journal receipts remain; recover and drain first")
            with db.raw.transaction():
                db.raw.execute("SET LOCAL synchronous_commit=on")
                db.raw.execute("SET LOCAL statement_timeout='120s'")
                added=pg_indexes.install(db.raw,db.schema)
                rank_added=pg_indexes.install_rank(db.raw,db.schema)
                score_added=pg_indexes.install_score(db.raw,db.schema)
                counts_added=pg_counts.install(db.raw,db.schema) if status_projection else False
                counts_removed=pg_counts.remove(db.raw,db.schema) if not status_projection else False
                queue_enabled=db.receipt_queue if receipt_queue is None else receipt_queue
                queue_added=pg_receipt_queue.install(db.raw,db.schema) if queue_enabled and db.receipt_objects else False
                queue_removed=pg_receipt_queue.remove(db.raw,db.schema) if not queue_enabled else False
                tuned_tables=pg_tuning.tune_owned_tables(db.raw,db.schema) if pg_tuning.managed_local_connection(base,db.raw) else []
                if added or rank_added or score_added or counts_added or counts_removed or queue_added or queue_removed:
                    catalog=postgres_ledger.catalog_hash(db.raw,db.schema)
                    changed=db.raw.execute("""UPDATE athena_native_manifest SET catalog_sha256=%s
                        WHERE contract_sha256=%s AND catalog_sha256=%s AND authority_id=%s AND source_sha256=%s""",
                        (catalog,db.contract_sha256,db.catalog_sha256,cfg["authority_id"],cfg["source_sha256"])).rowcount
                    if changed!=1:
                        raise ValueError("Native catalog changed during index activation")
                    for table in dict.fromkeys(item[1] for item in pg_indexes.INDEXES if item[0] in added):
                        db.raw.execute("ANALYZE "+postgres_ledger.schema_name(db.schema)+"."+postgres_ledger.quote(table))
            return dict(backend="postgresql",indexes=len(pg_indexes.INDEXES)+2,added=len(added),
                        merit_projection=True,merit_projection_added=rank_added,merit_score_index_added=score_added,
                        status_projection=status_projection,status_projection_added=counts_added,
                        status_projection_removed=counts_removed,receipt_queue=bool(queue_enabled and db.receipt_objects),
                        receipt_queue_added=queue_added,receipt_queue_removed=queue_removed,autovacuum_tables=tuned_tables)


def finish_migration(base,source,cfg):
    # Idempotent forward completion. No ordinary connection can open while
    # the prepared marker exists, even if archiving is interrupted.
    for suffix in ("","-wal","-shm","-journal"):
        original=base/("director.db"+suffix)
        target=source.parent/("original.db"+suffix)
        if original.exists():
            if target.exists(): raise ValueError("Conflicting frozen SQLite source")
            os.replace(original,target)
    result_journal.sync_directory(source.parent)
    result_journal.sync_directory(base)
    backend.publish(base,dict(cfg,phase="active"))


def export_sqlite(db,target):
    """Rebuild the canonical SQLite schema and verify each native row and rowid.

    Target is a new disposable file, never the old authority. The PostgreSQL
    session uses one read-only repeatable-read snapshot; triggers are created
    after all rows have been copied and verified.
    """
    if target.exists() or target.is_symlink(): raise ValueError("Checkpoint destination exists")
    shape=postgres_ledger.canonical_schema()
    manifest={}
    with closing(sqlite3.connect(target)) as sink:
        sink.execute("PRAGMA foreign_keys=OFF")
        db.raw.execute("BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY")
        try:
            for (kind,name),ddl in shape.items():
                if kind=="table": sink.execute(ddl)
            for (kind,table),ddl in shape.items():
                if kind!="table": continue
                q=storage_transition.quote(table)
                if table==postgres_ledger.RECEIPT_TABLE and not db.receipt_objects:
                    manifest[table]=storage_transition.fingerprint(sink.execute("SELECT * FROM "+q))
                    continue
                info=list(sink.execute(f"PRAGMA table_xinfo({q})"))
                fields=[r[1] for r in info]
                pk=[r[1] for r in sorted((r for r in info if r[5]),key=lambda r:r[5])]
                integer_pk=len(pk)==1 and next(r[2] for r in info if r[1]==pk[0])=="INTEGER"
                without=ddl.upper().endswith("WITHOUT ROWID")
                if not without and not integer_pk: fields.append("rowid")
                columns=",".join(map(storage_transition.quote,fields))
                order=",".join(map(storage_transition.quote,pk)) if without else "rowid"
                statement=f"SELECT {columns} FROM {q} ORDER BY {order}"
                with db.raw.cursor(name="athena_export") as rows:
                    rows.execute(statement)
                    sink.executemany(f"INSERT INTO {q}({columns}) VALUES("+",".join("?" for _ in fields)+")",(tuple(db.hydrate(v,k) for k,v in zip(fields,row)) for row in rows))
                with db.raw.cursor(name="athena_export") as rows:
                    rows.execute(statement)
                    expected=storage_transition.fingerprint(tuple(db.hydrate(v,k) for k,v in zip(fields,row)) for row in rows)
                if expected!=storage_transition.fingerprint(sink.execute(statement)):
                    raise ValueError("Reverse migration hash mismatch: "+table)
                manifest[table]=expected
            # AUTOINCREMENT is used by extraction_sources. Preserve its
            # sequence even if a committed or rolled-back allocation left gaps.
            sequence=db.raw.execute("SELECT pg_get_serial_sequence('extraction_sources','seq')").fetchone()[0]
            if sequence:
                from psycopg import sql
                parts=sequence.split(".")
                value,called=db.raw.execute(sql.SQL("SELECT last_value,is_called FROM {}").format(sql.Identifier(*parts))).fetchone()
                high=max(0,value if called else value-1)
                sink.execute("UPDATE sqlite_sequence SET seq=max(seq,?) WHERE name='extraction_sources'",(high,))
                if not sink.execute("SELECT 1 FROM sqlite_sequence WHERE name='extraction_sources'").fetchone() and high:
                    sink.execute("INSERT INTO sqlite_sequence VALUES('extraction_sources',?)",(high,))
            for (kind,name),ddl in shape.items():
                if kind!="table": sink.execute(ddl)
            sink.commit()
            if sink.execute("PRAGMA integrity_check").fetchone()[0]!="ok" or sink.execute("PRAGMA foreign_key_check").fetchone():
                raise ValueError("Reverse migration integrity check failed")
        finally:
            db.raw.execute("ROLLBACK")
    with target.open("rb") as f: os.fsync(f.fileno())
    result_journal.sync_directory(target.parent)
    return manifest


def checkpoint(base):
    from . import ledger
    root=workspace.private(base,"checkpoints")
    target=root/(str(time.time_ns())+".db")
    with closing(ledger.connect(base,read_only=True)) as db:
        export_sqlite(db,target)
    return target


def rollback(base,*,backup_confirmed=False):
    if not backup_confirmed: raise ValueError("A verified backup of the full ATHENA runtime is required")
    base=Path(base)
    backend.driver(base)
    with (workspace.exclusive(base,"installation"),workspace.exclusive(base,"dashboard"),
          workspace.exclusive(base),workspace.exclusive(base,"engineering"),backend.transition(base),
          resilience.admission(base/"control-admission.lock",priority=True,deadline=time.monotonic()+20)):
        cfg=backend.configuration(base)
        if cfg["backend"]!="postgresql": raise ValueError("PostgreSQL is not authoritative")
        if cfg.get("phase")=="migration-prepared": raise ValueError("Resume storage migrate first")
        root=result_journal.private_directory(base/"storage-staging")
        destination=Path(tempfile.mkdtemp(prefix="rollback-",dir=root))
        result_journal.sync_directory(root)
        fresh=destination/"director.db"
        with closing(postgres_ledger.Session(cfg["dsn"],cfg["schema"],concurrent=True,base=base)) as db:
            db.own_director()
            if db.source_sha256!=cfg["source_sha256"]:
                raise ValueError("Wrong PostgreSQL authority")
            if db.authority_id is None and cfg.get("phase")=="rollback-prepared":
                # Server was sealed after the exact reverse export. A crash
                # before marker removal must not reopen either stale authority.
                db.own_authority(None,exclusive=True)
                finish_rollback(base,cfg)
                return dict(backend="sqlite",resumed=True)
            db.own_authority(cfg["authority_id"],exclusive=True)
            if db.authority_id!=cfg["authority_id"]:
                raise ValueError("Wrong PostgreSQL authority")
            archived=drained(base,db)
            manifest=export_sqlite(db,fresh)
            with closing(storage_transition.read_only(fresh,immutable=True)) as restored:
                if drained(base,restored)!=archived: raise ValueError("Reverse archive inventory differs")
            old=base/"director.db"
            # Never allow stale SQLite sidecars to be applied to a restored DB.
            for suffix in ("-wal","-shm","-journal"):
                side=Path(str(old)+suffix)
                if side.exists() or side.is_symlink():
                    raise ValueError("Frozen SQLite sidecars remain; resolve offline before rollback")
            if old.exists():
                frozen=destination/"pre-cutover.db"
                os.link(old,frozen,follow_symlinks=False)
                result_journal.sync_directory(destination)
            # Joint reverse transfer: a previous runtime must not resume
            # against stale operational history when the science ledger is
            # restored. Keep both native catalogs and every original file.
            from . import history_native, history_authority
            if history_authority.read(base)["phase"]!="legacy":
                history_native.transition_locked(base,db,cfg,False)
            # Record the verified replacement before replacing anything.
            # While this phase is present all ordinary readers fail closed.
            cfg.update(phase="rollback-prepared",rollback_sha256=storage_transition.qualified_snapshot(fresh),
                       rollback_snapshot=str(fresh))
            backend.publish(base,cfg)
            db.raw.execute("UPDATE athena_native_manifest SET authority_id=NULL")
            finish_rollback(base,cfg)
        return dict(backend="sqlite",archive=str(destination),tables=len(manifest),
                    rows=sum(v["rows"] for v in manifest.values()))


def finish_rollback(base,cfg):
    old=base/"director.db"
    fresh=Path(cfg["rollback_snapshot"])
    target=fresh if fresh.exists() else old
    if storage_transition.qualified_snapshot(target)!=cfg.get("rollback_sha256"):
        raise ValueError("Interrupted rollback SQLite checkpoint differs")
    with closing(storage_transition.read_only(target,immutable=True)) as restored:
        drained(base,restored)
    for suffix in ("-wal","-shm","-journal"):
        if Path(str(old)+suffix).exists() or Path(str(old)+suffix).is_symlink():
            raise ValueError("Frozen SQLite sidecars remain; resolve offline before rollback")
    if target==fresh:
        os.replace(fresh,old)
        result_journal.sync_directory(fresh.parent)
        result_journal.sync_directory(base)
    backend.clear(base)
