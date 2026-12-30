"""Exact, rebuildable native read projections; never used for admission.

The auxiliary schema is deliberately outside the portable ledger inventory.
Existing release readers can still open the authority after activation: they
validate the main catalog including our triggers, but ignore the auxiliary
schema. All counts are maintained in the same transaction as the source.
"""
from .storage_transition import quote
from .postgres_ledger import schema_name, catalog_hash

SHARDS=1024
# All expressions are fixed source-code SQL. NULL array members preserve SQL
# GROUP BY semantics, including a NULL owner/parent/group.
SPECS={
    "research_jobs": ("revision,state,depth,atlas,topic,owner,rowid",
        "ARRAY[{r}revision,{r}state,({r}depth>0)::int::text,{r}atlas::text,({r}topic='DISCOVERY')::int::text,{r}owner]",
        "mod({r}rowid,1024)"),
    "trials": ("lab,state,review,rowid", "ARRAY[{r}lab,{r}state,{r}review]", "mod({r}rowid,1024)"),
    "meta_trial_reviews": ("policy,current,state,rowid",
        "ARRAY[{r}policy,{r}current::text,{r}state]", "mod({r}rowid,1024)"),
    "discovery_questions": ("profile,rowid", "ARRAY[{r}profile]", "mod({r}rowid,1024)"),
    "discovery_leads": ("parent,athena_group,rowid", "ARRAY[{r}athena_group]",
        "CASE WHEN {r}athena_group IS NULL THEN mod({r}rowid,1024) ELSE 0 END"),
}


def projection_schema(schema):
    schema_name(schema)
    return schema+"_perf"


def table(db):
    return quote(projection_schema(db.schema))+".counts"


def fingerprint(raw,schema):
    """Fail closed if a previously installed projection is incomplete."""
    target=projection_schema(schema)
    guard,relation=raw.execute("SELECT to_regprocedure(%s),to_regclass(%s)",
        (schema+".athena_counts_guard()",target+".counts")).fetchone()
    if guard is None and relation is None:
        return None
    if guard is None or relation is None:
        raise ValueError("Incomplete native status projection")
    expected=raw.execute("SELECT "+schema_name(schema)+".athena_counts_guard()").fetchone()[0]
    if catalog_hash(raw,target)!=expected:
        raise ValueError("Native status projection catalog differs from activation")
    return expected


def present(raw,schema):
    return fingerprint(raw,schema) is not None


def _aggregate(name):
    _,dim,shard=SPECS[name]
    return ("SELECT "+dim.format(r="")+" AS dim,"+shard.format(r="")+
            " AS shard,count(*) AS n FROM "+quote(name)+" GROUP BY 1,2")


def verify(raw,schema):
    """Full comparison only under guarded maintenance, not per live poll."""
    counts=quote(projection_schema(schema))+".counts"
    for name in SPECS:
        real=_aggregate(name)
        saved="SELECT dim,shard,n FROM "+counts+" WHERE relation=%s AND n>0"
        bad=raw.execute("SELECT EXISTS (("+real+" EXCEPT "+saved+") UNION ALL ("+
                        saved+" EXCEPT "+real+"))",(name,name)).fetchone()[0]
        if bad:
            raise ValueError("Native status projection differs from source: "+name)


def install(raw,schema):
    """Caller holds drained exclusive authority and a durable transaction."""
    scope=schema_name(schema)
    if present(raw,schema):
        verify(raw,schema)
        return False
    target=projection_schema(schema)
    aux=quote(target)
    counts=aux+".counts"
    raw.execute("CREATE SCHEMA "+aux)
    raw.execute("CREATE TABLE "+counts+""" (
        relation text NOT NULL,dim text[] NOT NULL,shard bigint NOT NULL,
        n bigint NOT NULL CHECK(n>=0),PRIMARY KEY(relation,dim,shard))
        WITH (fillfactor=80,autovacuum_vacuum_scale_factor=.02,autovacuum_vacuum_threshold=100,
              autovacuum_analyze_scale_factor=.01,autovacuum_analyze_threshold=100)""")
    raw.execute("CREATE INDEX counts_dimension ON "+counts+" (relation,(dim[1]))")
    for name,(columns,dim,shard) in SPECS.items():
        raw.execute("INSERT INTO "+counts+" SELECT %s,q.* FROM ("+_aggregate(name)+") q",(name,))
        # Row-level deltas and deterministic sharding avoid a single global
        # counter lock. No increment when irrelevant fields are updated.
        fn=quote("athena_count_"+name)
        olddim,newdim=dim.format(r="OLD."),dim.format(r="NEW.")
        oldshard,newshard=shard.format(r="OLD."),shard.format(r="NEW.")
        raw.execute(f"""CREATE FUNCTION {scope}.{fn}() RETURNS trigger
            LANGUAGE plpgsql SET search_path TO {scope},pg_catalog AS $$
            DECLARE od text[]; nd text[]; os bigint; ns bigint; remaining bigint;
            BEGIN
                IF TG_OP='TRUNCATE' THEN
                    DELETE FROM {counts} WHERE relation='{name}';
                    RETURN NULL;
                END IF;
                IF TG_OP<>'INSERT' THEN od:={olddim}; os:={oldshard}; END IF;
                IF TG_OP<>'DELETE' THEN nd:={newdim}; ns:={newshard}; END IF;
                IF TG_OP='UPDATE' AND od IS NOT DISTINCT FROM nd AND os=ns THEN RETURN NULL; END IF;
                IF TG_OP<>'INSERT' THEN
                    UPDATE {counts} SET n=n-1 WHERE relation='{name}' AND dim=od AND shard=os AND n>0 RETURNING n INTO remaining;
                    IF NOT FOUND THEN RAISE EXCEPTION 'missing native count delta' USING ERRCODE='23514'; END IF;
                    IF remaining=0 THEN DELETE FROM {counts} WHERE relation='{name}' AND dim=od AND shard=os; END IF;
                END IF;
                IF TG_OP<>'DELETE' THEN
                    INSERT INTO {counts} AS c VALUES('{name}',nd,ns,1)
                        ON CONFLICT(relation,dim,shard) DO UPDATE SET n=c.n+1;
                END IF;
                RETURN NULL;
            END; $$""")
        raw.execute(f"CREATE TRIGGER {fn} AFTER INSERT OR UPDATE OF {columns} OR DELETE "
                    f"ON {scope}.{quote(name)} FOR EACH ROW EXECUTE FUNCTION {scope}.{fn}()")
        raw.execute(f"CREATE TRIGGER {quote('athena_count_truncate_'+name)} AFTER TRUNCATE "
                    f"ON {scope}.{quote(name)} FOR EACH STATEMENT EXECUTE FUNCTION {scope}.{fn}()")
    raw.execute("ANALYZE "+counts)
    verify(raw,schema)
    digest=catalog_hash(raw,target)
    raw.execute(f"""CREATE FUNCTION {scope}.athena_counts_guard() RETURNS text
        LANGUAGE sql IMMUTABLE SET search_path TO pg_catalog AS $$ SELECT '{digest}'::text $$""")
    return True


def available(db):
    return getattr(db,"status_projection",False)


def trial_totals(db):
    if not available(db):
        return db.execute("SELECT lab,state,review,count(*) FROM trials GROUP BY lab,state,review")
    return db.execute("SELECT dim[1] lab,dim[2] state,dim[3] review,sum(n) total FROM "+table(db)+
                      " WHERE relation='trials' AND n>0 GROUP BY 1,2,3")


def trial_state_totals(db):
    """Exact operational counts without reading historical evidence payloads."""
    if not available(db):
        return dict(db.execute("SELECT state,count(*) FROM trials GROUP BY state"))
    return dict(db.execute("SELECT dim[2] state,sum(n) total FROM "+table(db)+
                           " WHERE relation='trials' AND n>0 GROUP BY 1"))


def review_totals(db,policy):
    if not available(db):
        return db.execute("SELECT state,count(*) FROM meta_trial_reviews WHERE policy=? AND current=1 GROUP BY state",(policy,))
    return db.execute("SELECT dim[3] state,sum(n) total FROM "+table(db)+
                      " WHERE relation='meta_trial_reviews' AND dim[1]=? AND dim[2]='1' AND n>0 GROUP BY 1",(policy,))


def research_totals(db,revision,owners,details):
    # Keep this separate from the scheduler: exact admission still counts
    # real active claims and uses the durable receipt accounting snapshot.
    if not available(db):
        columns=(" ,sum(CASE WHEN atlas=1 AND topic<>'DISCOVERY' THEN 1 ELSE 0 END)"
            +",sum(CASE WHEN atlas=0 AND topic<>'DISCOVERY' AND owner=? THEN 1 ELSE 0 END)"*len(owners)
            if details else "")
        return db.execute("SELECT state,count(*),sum(depth>0),sum(atlas)"+columns+
                          " FROM research_jobs WHERE revision=? GROUP BY state",(*owners,revision))
    columns=(" ,sum(CASE WHEN dim[4]='1' AND dim[5]='0' THEN n ELSE 0 END) fra"
        +"".join(",sum(CASE WHEN dim[4]='0' AND dim[5]='0' AND dim[6]=? THEN n ELSE 0 END) owner_"+str(i)
                 for i in range(len(owners))) if details else "")
    return db.execute("SELECT dim[2] state,sum(n) total,sum(dim[3]::bigint*n) children,sum(dim[4]::bigint*n) atlas"+columns+
        " FROM "+table(db)+" WHERE relation='research_jobs' AND dim[1]=? AND n>0 GROUP BY 1",(*owners,revision))


def discoveries(db,profile):
    if not available(db):
        return (db.execute("SELECT count(*) FROM discovery_questions WHERE profile=?",(profile,)).fetchone()[0],
                db.execute("SELECT count(*) FROM discovery_leads").fetchone()[0])
    return tuple(db.execute("SELECT coalesce(sum(n) FILTER (WHERE relation='discovery_questions' AND dim[1]=?),0) generated,"
        "coalesce(sum(n) FILTER (WHERE relation='discovery_leads'),0) leads FROM "+table(db)+
        " WHERE relation IN ('discovery_questions','discovery_leads')",(profile,)).fetchone())


def active_groups_sql(db):
    # Exactly one positive shard per non-null active group. No scan of
    # historical merit groups or individual lead payloads.
    return "SELECT dim[1] group_key FROM "+table(db)+" WHERE relation='discovery_leads' AND n>0 AND dim[1] IS NOT NULL"


def remove(raw,schema):
    """Reversible performance-only deactivation, no CASCADE or ledger edits."""
    if not present(raw,schema):
        return False
    scope=schema_name(schema)
    aux=quote(projection_schema(schema))
    for name in SPECS:
        fn=quote("athena_count_"+name)
        raw.execute(f"DROP TRIGGER {fn} ON {scope}.{quote(name)}")
        raw.execute(f"DROP TRIGGER {quote('athena_count_truncate_'+name)} ON {scope}.{quote(name)}")
        raw.execute(f"DROP FUNCTION {scope}.{fn}()")
    raw.execute("DROP FUNCTION "+scope+".athena_counts_guard()")
    raw.execute("DROP TABLE "+aux+".counts")
    raw.execute("DROP SCHEMA "+aux)
    return True
