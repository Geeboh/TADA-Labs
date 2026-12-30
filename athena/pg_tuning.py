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
    from .pg_indexes import INDEXES,RANK_INDEX,SCORE_INDEX
    names=[item[0] for item in INDEXES]+[RANK_INDEX,SCORE_INDEX]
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
    version=getattr(getattr(raw,"info",None),"server_version",None)
    if type(version) is int and version<170000:
        # PostgreSQL 16 exposes checkpoint counters on pg_stat_bgwriter.
        columns="checkpoints_timed,checkpoints_req,checkpoint_write_time,checkpoint_sync_time,buffers_checkpoint"
        view="pg_stat_bgwriter"
    else:
        columns=",".join(fields)
        view="pg_stat_checkpointer"
    row=raw.execute("SELECT "+columns+",extract(epoch FROM stats_reset)::float8 FROM pg_catalog."+view).fetchone()
    return _safe_numbers(row or (),fields+("reset_epoch",))


def _query_activity(raw):
    """Optional existing extension; numeric fingerprints, not SQL or binds."""
    from .storage_transition import quote
    row=raw.execute("""SELECT n.nspname FROM pg_catalog.pg_extension e
        JOIN pg_catalog.pg_namespace n ON n.oid=e.extnamespace
        WHERE e.extname='pg_stat_statements'""").fetchone()
    if not row:
        return {}
    schema=quote(row[0])
    fields=("calls","total_exec_time","rows","shared_blks_hit","shared_blks_read",
            "shared_blks_dirtied","shared_blks_written","temp_blks_read","temp_blks_written","wal_bytes")
    rows=raw.execute("SELECT queryid,"+",".join(fields[:-1])+""",wal_bytes::float8 FROM """+
        schema+""".pg_stat_statements WHERE dbid=(SELECT oid FROM pg_catalog.pg_database WHERE datname=current_database())
        AND userid=(SELECT oid FROM pg_catalog.pg_roles WHERE rolname=current_user)
        AND toplevel AND queryid IS NOT NULL ORDER BY total_exec_time DESC LIMIT 32""")
    return {str(row[0]):_safe_numbers(row[1:],fields) for row in rows if type(row[0]) is int}


def qualification_plan(sample,host):
    """Conservative, reversible A/B candidates, not server settings.

    Host RAM can include ZFS ARC, other services or the wrong database host.
    The operator must qualify cluster ownership and memory/disk budgets.
    Never apply any suggested cluster value automatically.
    """
    settings=sample.get("settings",{})
    result={}
    ram=host.get("memory_headroom_bytes",0)
    free=host.get("runtime_free_bytes",0)
    if type(ram) in (int,float) and ram>=8<<30:
        current=settings.get("shared_buffers",0)
        if 0<current<131072:
            result["shared_buffers_8kB"]=min(131072,max(32768,current*2))
        if 0<settings.get("effective_cache_size",0)<ram//32768:
            result["effective_cache_size_8kB"]=min(8*1024*1024,int(ram//32768))
    if type(free) in (int,float) and free>=16<<30:
        if 0<settings.get("max_wal_size",0)<4096:
            result["max_wal_size_MB"]=min(4096,settings["max_wal_size"]*2)
        if 0<settings.get("wal_buffers",0)<2048:
            result["wal_buffers_8kB"]=min(2048,settings["wal_buffers"]*2)
    for name in ("track_io_timing","track_wal_io_timing"):
        if settings.get(name) is False:
            result[name]=True
    tables={}
    for name,counters in sample.get("table_counters",{}).items():
        if name in _TABLES and counters.get("n_live_tup",0)>=100000:
            tables[name]={"autovacuum_vacuum_scale_factor":.02,"autovacuum_analyze_scale_factor":.01}
    return dict(cluster_trial=result,table_trials=tables,requires_host_qualification=True)


def tune_owned_tables(raw,schema):
    """Explicit drained index maintenance, only caller-qualified managed DB.

    Preserve explicit operator reloptions. More frequent statistics/vacuum
    on large hot ATHENA tables; no shared-cluster changes.
    """
    from .storage_transition import quote
    from .postgres_ledger import schema_name
    scope=schema_name(schema)
    rows=raw.execute("""SELECT c.relname,c.reloptions,s.n_live_tup
        FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
        JOIN pg_catalog.pg_stat_user_tables s ON s.relid=c.oid
        WHERE n.nspname=%s AND c.relname=ANY(%s)""",(schema,list(_TABLES))).fetchall()
    changed=[]
    for name,options,live in rows:
        if name not in _TABLES or live<100000:
            continue
        explicit={v.split("=",1)[0] for v in options or []}
        proposed={"autovacuum_vacuum_scale_factor":".02","autovacuum_analyze_scale_factor":".01"}
        new={k:v for k,v in proposed.items() if k not in explicit}
        if new:
            raw.execute("ALTER TABLE "+scope+"."+quote(name)+" SET ("+
                        ",".join(k+"="+v for k,v in new.items())+")")
            changed.append(name)
    return changed


def sample(raw):
    """One observation; omit inaccessible counters and never reset statistics."""
    result={}
    for section, read in (("settings",_settings),("database_counters",_database),("cluster_wal_counters",_wal),("table_counters",_tables),("table_io_counters",_table_io),("performance_index_counters",_index_activity),("cluster_checkpoint_counters",_checkpoints),("query_counters",_query_activity)):
        try:
            values=read(raw)
            if values or section=="performance_index_counters":
                result[section]=values
            elif section=="query_counters":
                result["query_counters_unavailable"]=True
        except Exception:
            # Older servers/limited privileges may expose fewer counters.
            # Never export error messages which can contain connection data.
            result[section+"_unavailable"]=True
    return result


def session_profile(settings, headroom, *, local, analytical):
    """Bound only ATHENA's analytical session; never infer remote server RAM.

    The allowance covers four concurrent scientific sessions, each with room
    for multiple hash/sort operations. Do not raise an operator's larger value
    or apply a memory increase when headroom/location is unknown.
    """
    current=settings.get("work_mem")
    if (not analytical or not local or type(headroom) is not int or headroom<2<<30
            or type(current) is not int or not 0<current<16384):
        return {}
    target=min(16384 if headroom>=32<<30 else 8192,headroom//(256*1024))
    return {"work_mem":target} if target>current else {}


def tune_analysis_session(raw, headroom, *, managed_local=False):
    """Private connection setting only; no commit/durability or cluster changes."""
    row=raw.execute("""SELECT setting::int,inet_server_addr() IS NULL,
        COALESCE(inet_server_addr() IN ('127.0.0.1'::inet,'::1'::inet),false)
        FROM pg_settings WHERE name='work_mem' AND unit='kB'""").fetchone()
    if row is None:
        return {}
    profile=session_profile({"work_mem":row[0]},headroom,local=row[1] or (managed_local and row[2]),analytical=True)
    if profile:
        raw.execute("SELECT set_config('work_mem',%s,false)",(str(profile["work_mem"])+"kB",))
    return profile


def recommendations(sample, host):
    """Advisory instance experiments; no global mutation and no guessed budget."""
    settings=sample.get("settings",{})
    out={}
    if settings.get("track_io_timing") is False:
        out["measure_io_timing"]=True
    if settings.get("track_wal_io_timing") is False:
        out["measure_wal_io_timing"]=True
    # Cluster counters alone cannot assign the checkpoint load to ATHENA.
    # Require a comparable reset epoch and disk/memory qualification before
    # selecting actual server settings, rather than tuning from one snapshot.
    if settings.get("max_wal_size",0)<2048 and "max_wal_size" in settings:
        out["qualify_wal_headroom"]=True
    if settings.get("shared_buffers",0)<32768 and "shared_buffers" in settings:
        out["qualify_buffer_cache"]=True
    if host.get("memory_headroom_bytes",0)>=2<<30:
        out["qualify_analytical_work_mem"]=True
    return out


def managed_local_connection(base, raw):
    """Recognize ATHENA's existing local provision, without creating credentials."""
    from . import managed_storage
    try:
        info=raw.info
        if info.host!="127.0.0.1" or info.port!=5432 or info.user!=info.dbname:
            return False
        config=managed_storage.local_config(base,create=False)
        return info.user==config["name"]
    except (OSError,ValueError,KeyError,AttributeError,TypeError,RecursionError):
        return False
