"""Native PostgreSQL preservation measurements; no credential output or data writes."""

import hashlib
import json
import time

from common import MaintenanceError, run


def identifier(value):
    return '"' + value.replace('"', '""') + '"'


def sql(container, query):
    command = ('export PGPASSWORD="$POSTGRES_PASSWORD"; exec psql -h 127.0.0.1 -p 5432 '
               '-X -q -A -t -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "$1"')
    return run(["docker", "exec", container, "sh", "-c", command, "plane-audit", query], timeout=120)


def records(container, query):
    return json.loads(sql(container, "SET TIME ZONE 'UTC'; SELECT coalesce(json_agg(q),'[]'::json) FROM (" + query + ") q"))


def wait(container):
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        try:
            sql(container, "SELECT 1")
            return
        except MaintenanceError:
            time.sleep(2)
    raise MaintenanceError("Database readiness timeout")


def fingerprints(container):
    result = {}
    tables = records(container, "SELECT schemaname,tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename")
    for row in tables:
        data = sql(container, "SET TIME ZONE 'UTC'; COPY (SELECT to_jsonb(t)::text FROM public." + identifier(row["tablename"])
                   + ' t ORDER BY to_jsonb(t)::text COLLATE "C") TO STDOUT')
        result[row["tablename"]] = {"rows": len(data.splitlines()), "sha256": hashlib.sha256(data.encode()).hexdigest()}
    roles = sql(container, 'SET TIME ZONE \'UTC\'; COPY (SELECT to_jsonb(t)::text FROM pg_authid t ORDER BY rolname COLLATE "C") TO STDOUT')
    result["pg_authid"] = {"rows": len(roles.splitlines()), "sha256": hashlib.sha256(roles.encode()).hexdigest()}
    for row in records(container, "SELECT sequencename FROM pg_sequences WHERE schemaname='public' ORDER BY sequencename"):
        data = sql(container, "SELECT row_to_json(t) FROM (SELECT last_value,log_cnt,is_called FROM public." + identifier(row["sequencename"]) + ") t")
        result["sequence:" + row["sequencename"]] = {"sha256": hashlib.sha256(data.encode()).hexdigest()}
    return result


def catalog(container):
    return {
        "version": sql(container, "SHOW server_version_num").strip(),
        "extensions": records(container, "SELECT extname,extversion FROM pg_extension ORDER BY extname"),
        "partitions": records(container, "SELECT count(*) AS count FROM pg_partitioned_table"),
        "foreign_tables": records(container, "SELECT count(*) AS count FROM pg_foreign_table"),
        "slots": records(container, "SELECT slot_name,plugin,slot_type FROM pg_replication_slots ORDER BY slot_name"),
        "invalid_indexes": records(container, "SELECT indexrelid::regclass::text AS name FROM pg_index WHERE NOT indisvalid OR NOT indisready ORDER BY name"),
        "collations": records(container, "SELECT c.oid::text AS oid,n.nspname AS schema,to_jsonb(c) AS row,pg_collation_actual_version(c.oid) AS actual FROM pg_collation c JOIN pg_namespace n ON n.oid=c.collnamespace ORDER BY c.oid"),
        "collation_mismatches": records(container, "SELECT collname FROM pg_collation WHERE collversion IS NOT NULL AND collversion IS DISTINCT FROM pg_collation_actual_version(oid) ORDER BY collname"),
        "database_collation_mismatches": records(container, "SELECT datname FROM pg_database WHERE datcollversion IS NOT NULL AND datcollversion IS DISTINCT FROM pg_database_collation_actual_version(oid) ORDER BY datname"),
    }


def gate(value, *, version="150019"):
    if value["version"] != version or value["invalid_indexes"] or value["slots"] or value["collation_mismatches"] or value["database_collation_mismatches"]:
        raise MaintenanceError("Database version/catalog/index preservation gate failed")


def rows(container):
    result = {}
    for row in records(container, "SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename"):
        name = row["tablename"]
        # COPY text escapes JSON backslashes a second time; aggregate structured rows.
        values = records(container, "SELECT to_jsonb(t) AS row FROM public." + identifier(name)
                         + ' t ORDER BY to_jsonb(t)::text COLLATE "C"')
        result[name] = [value["row"] for value in values]
    return result


def preserved_rows(before, after):
    differences = {}
    for table, old_rows in before.items():
        if table not in after:
            differences[table] = "table removed"
            continue
        if table == "django_migrations":
            old = {(r["app"], r["name"]) for r in old_rows}
            new = {(r["app"], r["name"]) for r in after[table]}
            if not old <= new:
                differences[table] = "prior migration history removed"
            continue
        columns = set().union(*(row.keys() for row in old_rows)) if old_rows else set()
        canonical = lambda values: sorted(json.dumps({key: row[key] for key in columns}, sort_keys=True) for row in values)
        if any(not columns <= row.keys() for row in after[table]):
            differences[table] = "prior columns removed"
        elif canonical(old_rows) != canonical(after[table]):
            differences[table] = "prior row values/count changed"
    return differences
