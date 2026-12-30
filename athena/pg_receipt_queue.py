"""Exact rebuildable receipt obligations; no evidence payloads or decisions.

Installed with exclusive ledger authority. Each source's own value is written
in the same transaction by an UPSERT on a common key, not by cross-table
visibility checks (which can miss concurrent insert/ack interleavings).
"""
from .postgres_ledger import schema_name, quote, catalog_hash

PREFIX="analysis-pending:"
PREDICATE="receipt IS NOT NULL AND (ack IS DISTINCT FROM receipt OR analysis IS NOT NULL)"


def projection_schema(schema):
    schema_name(schema)
    return schema+"_obligations"


def table(schema):
    return quote(projection_schema(schema))+".receipts"


def fingerprint(raw,schema):
    target=projection_schema(schema)
    guard,relation=raw.execute("SELECT to_regprocedure(%s),to_regclass(%s)",
        (schema+".athena_obligations_guard()",target+".receipts")).fetchone()
    if guard is None and relation is None:
        return None
    if guard is None or relation is None:
        raise ValueError("Incomplete native receipt obligations")
    digest=raw.execute("SELECT "+schema_name(schema)+".athena_obligations_guard()").fetchone()[0]
    if catalog_hash(raw,target)!=digest:
        raise ValueError("Native receipt obligations catalog differs from activation")
    return digest


def verify(raw,schema):
    """Independent exact comparison under exclusive maintenance or snapshot."""
    qualified=table(schema)
    scope=schema_name(schema)
    for field,source in (
        ("receipt",f"SELECT key,sha256 FROM {scope}.receipt_objects"),
        ("ack",f"SELECT key,sha256 FROM {scope}.projected_receipts"),
        ("analysis",f"SELECT substring(key from 18) AS key,sha256 FROM {scope}.projected_receipts WHERE key LIKE 'analysis-pending:%'")):
        observed=f"SELECT key,{field} AS sha256 FROM {qualified} WHERE {field} IS NOT NULL"
        if raw.execute("SELECT EXISTS (( "+source+" EXCEPT "+observed+") UNION ALL ("+
                       observed+" EXCEPT "+source+"))").fetchone()[0]:
            raise ValueError("Native receipt obligations differ from source: "+field)


def install(raw,schema):
    if fingerprint(raw,schema):
        verify(raw,schema)
        return False
    scope=schema_name(schema)
    aux=quote(projection_schema(schema))
    target=table(schema)
    raw.execute("CREATE SCHEMA "+aux)
    raw.execute("CREATE TABLE "+target+" (key text PRIMARY KEY,receipt text,ack text,analysis text)")
    raw.execute(f"""INSERT INTO {target}(key,receipt,ack,analysis)
        SELECT coalesce(r.key,p.key),r.sha256,p.sha256,NULL
        FROM {scope}.receipt_objects r FULL JOIN {scope}.projected_receipts p USING(key)""")
    raw.execute(f"""INSERT INTO {target} AS q(key,analysis)
        SELECT substring(key from 18),sha256 FROM {scope}.projected_receipts WHERE key LIKE 'analysis-pending:%'
        ON CONFLICT(key) DO UPDATE SET analysis=excluded.analysis""")
    raw.execute(f"CREATE INDEX athena_pending_receipts ON {target}(key) WHERE {PREDICATE}")
    for source,field in (("receipt_objects","receipt"),("projected_receipts","ack")):
        fn=quote("athena_obligations_"+field)
        # Always record the full key as an ACK, even when it also names an
        # analysis marker. Preserve exact semantics for unusual historical IDs.
        def change(row,value):
            lines=f"""INSERT INTO {target} AS q(key,{field}) VALUES({row}.key,{value})
                    ON CONFLICT(key) DO UPDATE SET {field}=excluded.{field};"""
            if field=="ack":
                lines+=f"""IF {row}.key LIKE 'analysis-pending:%' THEN
                    INSERT INTO {target} AS q(key,analysis) VALUES(substring({row}.key from 18),{value})
                    ON CONFLICT(key) DO UPDATE SET analysis=excluded.analysis;
                    END IF;"""
            return lines
        reset="receipt=NULL" if field=="receipt" else "ack=NULL,analysis=NULL"
        raw.execute(f"""CREATE FUNCTION {scope}.{fn}() RETURNS trigger
            LANGUAGE plpgsql SET search_path TO pg_catalog AS $$
            BEGIN
                IF TG_OP='TRUNCATE' THEN
                    UPDATE {target} SET {reset} WHERE {field} IS NOT NULL
                    {"OR analysis IS NOT NULL" if field=="ack" else ""};
                    RETURN NULL;
                END IF;
                IF TG_OP='UPDATE' THEN
                    IF OLD.key=NEW.key AND OLD.sha256=NEW.sha256 THEN RETURN NULL; END IF;
                END IF;
                IF TG_OP='DELETE' OR (TG_OP='UPDATE' AND OLD.key IS DISTINCT FROM NEW.key) THEN
                    {change("OLD","NULL")}
                END IF;
                IF TG_OP='INSERT' OR TG_OP='UPDATE' THEN
                    {change("NEW","NEW.sha256")}
                END IF;
                RETURN NULL;
            END; $$""")
        raw.execute(f"""CREATE TRIGGER {fn} AFTER INSERT OR UPDATE OF key,sha256 OR DELETE
            ON {scope}.{quote(source)} FOR EACH ROW EXECUTE FUNCTION {scope}.{fn}()""")
        truncate=quote("athena_obligations_"+field+"_truncate")
        raw.execute(f"""CREATE TRIGGER {truncate} AFTER TRUNCATE
            ON {scope}.{quote(source)} FOR EACH STATEMENT EXECUTE FUNCTION {scope}.{fn}()""")
        raw.execute(f"ALTER TABLE {scope}.{quote(source)} ENABLE ALWAYS TRIGGER {fn}")
        raw.execute(f"ALTER TABLE {scope}.{quote(source)} ENABLE ALWAYS TRIGGER {truncate}")
    raw.execute("ANALYZE "+target)
    verify(raw,schema)
    digest=catalog_hash(raw,projection_schema(schema))
    raw.execute(f"""CREATE FUNCTION {scope}.athena_obligations_guard() RETURNS text
        LANGUAGE sql IMMUTABLE SET search_path TO pg_catalog AS $$ SELECT '{digest}'::text $$""")
    return True


def remove(raw,schema):
    if not fingerprint(raw,schema):
        return False
    scope=schema_name(schema)
    for source,field in (("receipt_objects","receipt"),("projected_receipts","ack")):
        fn="athena_obligations_"+field
        for name in (fn,fn+"_truncate"):
            raw.execute(f"DROP TRIGGER {quote(name)} ON {scope}.{quote(source)}")
        raw.execute(f"DROP FUNCTION {scope}.{quote(fn)}()")
    raw.execute(f"DROP FUNCTION {scope}.athena_obligations_guard()")
    raw.execute("DROP TABLE "+table(schema))
    raw.execute("DROP SCHEMA "+quote(projection_schema(schema)))
    return True
