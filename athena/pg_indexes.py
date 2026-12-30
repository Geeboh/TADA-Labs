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
    ("athena_perf_analysis_pending", "projected_receipts", "key", "(key ~~ 'analysis-pending:%'::text)"),
    ("athena_perf_discovery_recent", "research_jobs", "topic, finished", "(state = 'done'::text)"),
    ("athena_perf_review_recent", "meta_trial_reviews", "policy, finished",
     "(state = ANY (ARRAY['verified'::text, 'escalated'::text]))"),
    # Match native NULLS LAST and exact hot-path predicates. The old
    # revision/finished index orders PostgreSQL NULLs first.
    ("athena_perf_job_recent", "research_jobs", "revision, finished DESC NULLS LAST",
     "(state = ANY (ARRAY['done'::text, 'failed'::text]))"),
    ("athena_perf_queue_preview", "research_jobs", "revision, rowid", "(state = 'queued'::text)"),
    ("athena_perf_job_roots", "research_jobs", "revision, rowid",
     "((kind = 'phase'::text) AND (depth = 0) AND (topic <> 'DISCOVERY'::text))"),
    ("athena_perf_original_mine", "research_jobs", "rowid",
     "((topic <> 'DISCOVERY'::text) AND (kind = 'phase'::text) AND (state = 'done'::text) AND (report IS NOT NULL))"),
    ("athena_perf_live_trials", "trials", "state, parent",
     "(state = ANY (ARRAY['queued'::text, 'running'::text]))"),
    ("athena_perf_trial_recent", "trials", "finished DESC NULLS LAST, id DESC", "(state = 'done'::text)"),
    ("athena_perf_trial_funding", "trials", "lab, finished DESC NULLS LAST, id DESC",
     "(state = ANY (ARRAY['done'::text, 'failed'::text]))"),
    ("athena_perf_review_escalated", "meta_trial_reviews", "policy, enqueued NULLS FIRST, trial",
     "((current = 1) AND (state = 'escalated'::text))"),
    ("athena_perf_retry_recent", "prior_attempts", "lab, finished DESC NULLS LAST, trial, attempt", None),
    ("athena_perf_forecast_queue", "research_jobs", "topic, rowid",
     "((state = 'queued'::text) AND (attempts = 0))"),

)

BASE_INDEXES=INDEXES[:8]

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

# A native-only derived column, not an authoritative portable research field.
# The original SQLite table inventory, values, and catalog contract hash stay
# unchanged. Native catalog fingerprints include the column and its triggers.
RANK_INDEX="athena_perf_rank_group"
RANK_TRIGGERS=("athena_lead_group","athena_source_group","athena_source_truncate")
RANK_FUNCTIONS=("athena_lead_group_fn","athena_source_group_fn","athena_source_truncate_fn")
RANK_COLUMN="athena_group"
SCORE_INDEX="athena_perf_merit_score"

def score_definition(schema):
    # This exact canonical expression matches discovery_frontier.MERIT_SCORE.
    return (f"CREATE INDEX {SCORE_INDEX} ON {schema}.discovery_merit USING btree "
            "((((abs(signed_sum) / (((n)::numeric + 2.0))::double precision) * "
            "((1.0 - ((0.5 * (tradeoffs)::numeric) / (n)::numeric)))::double precision)) DESC, group_key)")

def install_score(raw,schema):
    from .postgres_ledger import schema_name
    schema_name(schema)
    expected=score_definition(schema)
    row=raw.execute("""SELECT pg_get_indexdef(i.oid),k.indisvalid,k.indisready
        FROM pg_index k JOIN pg_class i ON i.oid=k.indexrelid JOIN pg_namespace n ON n.oid=i.relnamespace
        WHERE n.nspname=%s AND i.relname=%s""",(schema,SCORE_INDEX)).fetchone()
    if row is not None:
        if row!=(expected,True,True):
            raise ValueError("Native merit score index differs from qualified definition")
        return False
    raw.execute(expected)
    return True



def rank_presence(raw,schema):
    """Check the optional projection's complete catalog footprint, never partial."""
    parts=raw.execute("""SELECT
        (SELECT count(*) FROM information_schema.columns WHERE table_schema=%s
         AND table_name='discovery_leads' AND column_name=%s AND data_type='text' AND is_nullable='YES'),
        (SELECT count(*) FROM pg_catalog.pg_trigger t JOIN pg_catalog.pg_class c ON c.oid=t.tgrelid
         JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
         WHERE n.nspname=%s AND t.tgname=ANY(%s) AND t.tgenabled='O'),
        (SELECT count(*) FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
         WHERE n.nspname=%s AND p.proname=ANY(%s)),
        (SELECT count(*) FROM pg_catalog.pg_index k JOIN pg_catalog.pg_class c ON c.oid=k.indrelid
         JOIN pg_catalog.pg_class i ON i.oid=k.indexrelid JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
         WHERE n.nspname=%s AND c.relname='discovery_leads' AND i.relname=%s
           AND k.indisvalid AND k.indisready)""",
        (schema,RANK_COLUMN,schema,list(RANK_TRIGGERS),schema,list(RANK_FUNCTIONS),schema,RANK_INDEX)).fetchone()
    if parts==(0,0,0,0):
        return False
    if parts!=(1,len(RANK_TRIGGERS),len(RANK_FUNCTIONS),1):
        raise ValueError("Incomplete native lead projection catalog")
    return True


def verify_rank(raw):
    # Explicit activation/qualification only, not a hot-path census.
    if raw.execute("""SELECT EXISTS (
        SELECT 1 FROM discovery_leads l LEFT JOIN discovery_merit_sources s ON s.job=l.parent
        WHERE l.athena_group IS DISTINCT FROM s.group_key)""").fetchone()[0]:
        raise ValueError("Native lead projection differs from authoritative membership")


def install_rank(raw,schema):
    """Rebuild the derived mapping atomically on a drained authority.

    Both arrivals (lead before source and source before lead), source removal
    and parent changes are maintained within the ordinary durable transaction.
    No scientific decision, provenance, or portable row field is changed.
    """
    from .postgres_ledger import schema_name
    scope=schema_name(schema)+",pg_catalog"
    if rank_presence(raw,schema):
        verify_rank(raw)
        return False
    raw.execute("ALTER TABLE discovery_leads ADD COLUMN athena_group TEXT")
    raw.execute("""UPDATE discovery_leads l SET athena_group=s.group_key
        FROM discovery_merit_sources s WHERE s.job=l.parent""")
    raw.execute("""CREATE INDEX athena_perf_rank_group ON discovery_leads
        (athena_group,rowid) WHERE athena_group IS NOT NULL""")
    raw.execute("""CREATE FUNCTION athena_lead_group_fn() RETURNS trigger
        LANGUAGE plpgsql SET search_path TO """+scope+""" AS $$
        BEGIN
            NEW.athena_group := (SELECT group_key FROM discovery_merit_sources WHERE job=NEW.parent);
            RETURN NEW;
        END; $$""")
    raw.execute("""CREATE TRIGGER athena_lead_group BEFORE INSERT OR UPDATE OF parent,athena_group
        ON discovery_leads FOR EACH ROW EXECUTE FUNCTION athena_lead_group_fn()""")
    raw.execute("""CREATE FUNCTION athena_source_group_fn() RETURNS trigger
        LANGUAGE plpgsql SET search_path TO """+scope+""" AS $$
        BEGIN
            IF TG_OP='UPDATE' THEN
                IF OLD.job=NEW.job AND OLD.group_key=NEW.group_key THEN RETURN NULL; END IF;
            END IF;
            IF TG_OP='DELETE' OR TG_OP='UPDATE' THEN
                UPDATE discovery_leads SET athena_group=NULL WHERE parent=OLD.job;
            END IF;
            IF TG_OP='INSERT' OR TG_OP='UPDATE' THEN
                UPDATE discovery_leads SET athena_group=NEW.group_key
                    WHERE parent=NEW.job AND athena_group IS DISTINCT FROM NEW.group_key;
            END IF;
            RETURN NULL;
        END; $$""")
    raw.execute("""CREATE TRIGGER athena_source_group AFTER INSERT OR UPDATE OR DELETE
        ON discovery_merit_sources FOR EACH ROW EXECUTE FUNCTION athena_source_group_fn()""")
    raw.execute("""CREATE FUNCTION athena_source_truncate_fn() RETURNS trigger
        LANGUAGE plpgsql SET search_path TO """+scope+""" AS $$
        BEGIN
            UPDATE discovery_leads SET athena_group=NULL WHERE athena_group IS NOT NULL;
            RETURN NULL;
        END; $$""")
    raw.execute("""CREATE TRIGGER athena_source_truncate AFTER TRUNCATE ON discovery_merit_sources
        FOR EACH STATEMENT EXECUTE FUNCTION athena_source_truncate_fn()""")
    verify_rank(raw)
    raw.execute("ANALYZE discovery_leads")
    return True
