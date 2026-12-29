"""Native-only performance indexes. Never alter research rows or authority."""
# Indexes are not part of the interchangeable SQLite row contract. The native
# catalog manifest *does* include them; install only under exclusive authority.
INDEXES = (
    ("athena_perf_queue_fifo", "research_jobs", "revision, kind, rowid", "(state = 'queued'::text)"),
    ("athena_perf_geometry", "research_jobs", "revision, topic, finished DESC",
     "((kind = 'phase'::text) AND (depth = 0) AND (state = 'done'::text) AND (report IS NOT NULL))"),
    ("athena_perf_lead_parent", "discovery_leads", "parent, rowid", None),
    ("athena_perf_merit_members", "discovery_merit_sources", "group_key, job", None),
    ("athena_perf_recoverable", "research_jobs", "revision, id",
     "((state = 'queued'::text) OR ((state = 'failed'::text) AND (report IS NULL)))"),
    ("athena_perf_question_age", "discovery_questions", "profile, created, job", None),
    ("athena_perf_trial_summary", "trials", "lab, state, review", None),
    ("athena_perf_review_summary", "meta_trial_reviews", "policy, current, state", None),
)

def definition(schema, name, table, columns, predicate):
    return f"CREATE INDEX {name} ON {schema}.{table} USING btree ({columns})" + (
        " WHERE "+predicate if predicate else "")

def install(raw, schema):
    """Caller has verified old catalog and holds exclusive authority/transaction."""
    from .postgres_ledger import schema_name
    schema_name(schema)
    rows=dict(raw.execute("""SELECT c.relname,pg_get_indexdef(c.oid)
        FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname=%s AND c.relname=ANY(%s)""",(schema,[x[0] for x in INDEXES])))
    added=[]
    for name,table,columns,predicate in INDEXES:
        expected=definition(schema,name,table,columns,predicate)
        if name in rows:
            if rows[name]!=expected:
                raise ValueError("Native performance index differs from qualified definition")
            continue
        raw.execute(expected)
        added.append(name)
    return added
