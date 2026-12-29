"""Bounded PostgreSQL performance observations, scoped and read-only.

Settings and cumulative counters are diagnostic evidence, not authority to
alter a shared cluster. The director owns its operational pacing separately.
"""
import math

# Each numeric setting's name fixes its unit. Export only numeric and
# enumerated values from a small allowlist; SHOW ALL would include paths.
_SETTINGS = {
    "server_version_num": (None, int),
    "fsync": (None, bool), "full_page_writes": (None, bool),
    "synchronous_commit": (None, ("on", "off", "local", "remote_write", "remote_apply")),
    "jit": (None, bool), "track_io_timing": (None, bool),
    "track_wal_io_timing": (None, bool),
    "shared_buffers": ("8kB", int), "effective_cache_size": ("8kB", int),
    "work_mem": ("kB", int), "wal_buffers": ("8kB", int),
    "min_wal_size": ("MB", int), "max_wal_size": ("MB", int),
    "checkpoint_timeout": ("s", int), "checkpoint_completion_target": (None, float),
    "wal_writer_delay": ("ms", int), "wal_writer_flush_after": ("8kB", int),
    "commit_delay": ("us", int), "commit_siblings": (None, int),
    "effective_io_concurrency": (None, int), "random_page_cost": (None, float),
    "max_parallel_workers_per_gather": (None, int),
    "wal_sync_method": (None, ("open_datasync", "fdatasync", "fsync", "fsync_writethrough", "open_sync")),
}
_DB = ("xact_commit", "xact_rollback", "blks_read", "blks_hit", "temp_files",
       "temp_bytes", "deadlocks", "blk_read_time", "blk_write_time")
_WAL = ("wal_records", "wal_fpi", "wal_bytes", "wal_buffers_full")


def _safe_numbers(row, fields):
    result = {}
    for key, value in zip(fields,row):
        if value is not None and type(value) in (float,int) and 0 <= value < 1e24 and math.isfinite(value):
            result[key] = value
    return result


def _settings(raw):
    rows = raw.execute(
        "SELECT name,setting,unit FROM pg_catalog.pg_settings WHERE name=ANY(%s)",
        (list(_SETTINGS),))
    result = {}
    for name, value, unit in rows:
        if name not in _SETTINGS:
            continue
        normal_unit, parser = _SETTINGS[name]
        # Nonstandard compiled block sizes must not be mislabelled.
        if unit != normal_unit:
            continue
        try:
            if parser is bool:
                value = {"on":True,"off":False}[value]
            elif isinstance(parser,tuple):
                if value not in parser:
                    continue
            else:
                value = parser(value)
                if not -1 <= value < 1e18 or not math.isfinite(value):
                    continue
        except (TypeError, ValueError, KeyError, OverflowError):
            continue
        result[name] = value
    return result


def _database(raw):
    fields = ",".join(_DB+("extract(epoch FROM stats_reset)::float8",))
    row = raw.execute(
        "SELECT "+fields+" FROM pg_catalog.pg_stat_database WHERE datname=current_database()").fetchone()
    return _safe_numbers(row or (),_DB+("reset_epoch",))


def _wal(raw):
    # PostgreSQL 16+ records shared cluster WAL statistics. Cast WAL bytes
    # explicitly; avoid optional timing fields moved in newer versions.
    fields = "wal_records,wal_fpi,wal_bytes::float8,wal_buffers_full,extract(epoch FROM stats_reset)::float8"
    row = raw.execute("SELECT "+fields+" FROM pg_catalog.pg_stat_wal").fetchone()
    return _safe_numbers(row or (),_WAL+("reset_epoch",))


_TABLES=("trials","research_jobs","receipt_objects","projected_receipts",
         "discovery_questions","discovery_links","discovery_measurements",
         "discovery_merit","discovery_merit_sources","discovery_leads","meta_trial_reviews")
_TABLE_STATS=("seq_scan","seq_tup_read","idx_scan","idx_tup_fetch","n_live_tup","n_dead_tup",
              "vacuum_count","autovacuum_count","analyze_count","autoanalyze_count")


def _tables(raw):
    rows=raw.execute("SELECT relname,"+",".join(_TABLE_STATS)+"""
        FROM pg_catalog.pg_stat_user_tables
        WHERE schemaname=current_schema() AND relname=ANY(%s) ORDER BY relname""",(list(_TABLES),))
    return {row[0]:_safe_numbers(row[1:],_TABLE_STATS) for row in rows if row[0] in _TABLES}


def _index_activity(raw):
    from .pg_indexes import INDEXES,RANK_INDEX
    names=[item[0] for item in INDEXES]+[RANK_INDEX]
    fields=("idx_scan","idx_tup_read","idx_tup_fetch","idx_blks_read","idx_blks_hit")
    rows=raw.execute("""SELECT s.indexrelname,s.idx_scan,s.idx_tup_read,s.idx_tup_fetch,
        i.idx_blks_read,i.idx_blks_hit FROM pg_catalog.pg_stat_user_indexes s
        JOIN pg_catalog.pg_statio_user_indexes i ON i.indexrelid=s.indexrelid
        WHERE s.schemaname=current_schema() AND s.indexrelname=ANY(%s)""",(names,))
    return {row[0]:_safe_numbers(row[1:],fields) for row in rows if row[0] in names}


def _table_io(raw):
    fields=("heap_blks_read","heap_blks_hit","idx_blks_read","idx_blks_hit","toast_blks_read","toast_blks_hit")
    rows=raw.execute("SELECT relname,"+",".join(fields)+""" FROM pg_catalog.pg_statio_user_tables
        WHERE schemaname=current_schema() AND relname=ANY(%s)""",(list(_TABLES),))
    return {row[0]:_safe_numbers(row[1:],fields) for row in rows if row[0] in _TABLES}


def _checkpoints(raw):
    fields=("num_timed","num_requested","write_time","sync_time","buffers_written")
    row=raw.execute("SELECT "+",".join(fields)+",extract(epoch FROM stats_reset)::float8 FROM pg_catalog.pg_stat_checkpointer").fetchone()
    return _safe_numbers(row or (),fields+("reset_epoch",))


def sample(raw):
    """One observation; omit inaccessible counters and never reset statistics."""
    result={}
    for section, read in (("settings",_settings),("database_counters",_database),("cluster_wal_counters",_wal),("table_counters",_tables),("table_io_counters",_table_io),("performance_index_counters",_index_activity),("cluster_checkpoint_counters",_checkpoints)):
        try:
            values=read(raw)
            if values:
                result[section]=values
        except Exception:
            # Older servers/limited privileges may expose fewer counters.
            # Never export error messages which can contain connection data.
            result[section+"_unavailable"]=True
    return result
