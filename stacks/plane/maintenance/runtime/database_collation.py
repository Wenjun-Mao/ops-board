"""Explicit PG 15.19 unused-system-ICU metadata correction, never a gate waiver.

Root cause: a new ICU binary supplies a different version from stored, unused
pg_collation metadata. Refresh belongs here only after fresh catalog proof that
no object uses it; REFRESH itself does not check that objects were rebuilt.
Namespace 'n' and extension membership 'e' are outgoing ownership relationships,
not consumers. Every incoming or unclassified edge refuses correction.

Caller holds the shared maintenance lock AND keeps all database writers stopped
through review/apply. lock_held is the caller's explicit assertion, not a lock
acquisition or proof generator. snapshot is read-only; classify/expected_delta
are pure. apply requires reviewed inputs, a fresh named attempt, and never retries.
Snapshots are private (all native catalogs, including roles); journals hold hashes.
No CLI/default repair, reindex, drop, extension update, or database refresh.
"""

from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re

import database
from common import MaintenanceError

REQUIRED = {'pg_collation', 'pg_database', 'pg_depend', 'pg_shdepend', 'pg_namespace',
            'pg_extension', 'pg_class', 'pg_attribute', 'pg_index', 'pg_authid', 'pg_type', 'pg_sequence'}
COLLATION_FIELDS = {'oid', 'collname', 'collnamespace', 'collowner', 'collprovider',
                    'collisdeterministic', 'collencoding', 'collcollate', 'collctype',
                    'colliculocale', 'collversion'}
EDGE_FIELDS = {'classid', 'objid', 'objsubid', 'refclassid', 'refobjid', 'refobjsubid', 'deptype'}
ROW_OIDS = {'pg_collation': ('oid', 'collnamespace', 'collowner'), 'pg_database': ('oid',),
            'pg_namespace': ('oid',), 'pg_extension': ('oid',), 'pg_authid': ('oid',),
            'pg_class': ('oid', 'relnamespace'), 'pg_attribute': ('attrelid', 'attcollation'),
            'pg_type': ('oid', 'typcollation'),
            'pg_index': ('indexrelid', 'indrelid'),
            'pg_depend': ('classid', 'objid', 'refclassid', 'refobjid'),
            'pg_shdepend': ('dbid', 'classid', 'objid', 'refclassid', 'refobjid')}
INDEX_VECTOR = 'indcollation::pg_catalog.oid[]::pg_catalog.int8[]'


def projection(catalog, alias):
    # PG15 JSON emits scalar OIDs as strings and oidvectors as arrays. Normalize
    # only these declared fields in SQL; no Python string/number tolerance.
    fields = ["'" + key + "'," + alias + '.' + key + '::pg_catalog.int8' for key in ROW_OIDS.get(catalog, ())]
    if catalog == 'pg_index':
        fields.append("'indcollation'," + alias + '.' + INDEX_VECTOR)
    return 'pg_catalog.to_jsonb(' + alias + ')' + (' || pg_catalog.jsonb_build_object(' + ','.join(fields) + ')' if fields else '')


def refuse(message):
    raise MaintenanceError('Collation guard: ' + message)


def encoded(value):
    try:
        return json.dumps(value, sort_keys=True, ensure_ascii=True, allow_nan=False, separators=(',', ':'))
    except (ValueError, TypeError):
        refuse('non-JSON or malformed evidence')


def exact(left, right):
    return encoded(left) == encoded(right)


def text(value):
    if type(value) is not str or not value or '\x00' in value:
        refuse('missing/invalid text')
    return value


def integer(value, minimum=0):
    if type(value) is not int or value < minimum:
        refuse('missing/invalid integer')
    return value


def version(value, nullable=False):
    if nullable and value is None:
        return
    if type(value) is not str or not re.fullmatch(r'[0-9]+(?:\.[0-9]+){1,3}', value):
        refuse('missing/malformed provider version')


def rows(value, fields=None, *, unique=True):
    if type(value) is not list or any(type(row) is not dict for row in value):
        refuse('missing/malformed catalog rows')
    if fields is not None and any(set(row) != fields for row in value):
        refuse('unknown/missing catalog fields')
    if unique and len({encoded(row) for row in value}) != len(value):
        refuse('duplicate catalog rows')
    return value


def by_oid(value):
    result = {}
    for row in rows(value):
        oid = integer(row['oid'], 1)
        if oid in result:
            refuse('duplicate catalog OID')
        result[oid] = row
    return result


def user_relations(catalogs):
    namespaces = by_oid(catalogs['pg_namespace'])
    result = {}
    for row in catalogs['pg_class']:
        integer(row['oid'], 1)
        integer(row['relnamespace'], 1)
        if row['relkind'] not in {'r', 'i', 'S', 't', 'v', 'm', 'c', 'f', 'p', 'I'}:
            refuse('unknown relation kind')
        schema = text(namespaces[row['relnamespace']]['nspname'])
        if schema.startswith(('pg_temp_', 'pg_toast_temp_')):
            refuse('temporary relations require separate review')
        if schema in {'pg_catalog', 'information_schema'} or schema.startswith('pg_toast'):
            continue
        if row['relkind'] == 'f':
            refuse('foreign data cannot be fingerprinted locally')
        if row['relkind'] in {'r', 'm', 'S'}:
            result[str(integer(row['oid'], 1))] = (schema, text(row['relname']))
    return result


def validate(value):
    try:
        if type(value) is not dict or set(value) != {'format', 'container', 'identity', 'catalogs',
                                                   'collations', 'databases', 'indexes', 'fingerprints'}:
            refuse('unknown/missing snapshot fields')
        if value['format'] != 'plane-pg15-collation-v1':
            refuse('unknown snapshot format')
        text(value['container'])
        identity = value['identity']
        if type(identity) is not dict or set(identity) != {'version', 'server_version', 'database', 'system_identifier'}:
            refuse('missing native server identity')
        if not re.fullmatch(r'150[0-9]{3}', text(identity['version'])):
            refuse('not PostgreSQL 15')
        for item in identity.values():
            text(item)
        catalogs = value['catalogs']
        if type(catalogs) is not dict or not REQUIRED <= set(catalogs):
            refuse('missing catalog inventory')
        for name, items in catalogs.items():
            if not re.fullmatch(r'pg_[a-z0-9_]+', name):
                refuse('invalid catalog name')
            # Native heap catalogs are multisets, not unique-row inventories.
            # Keep every dependency occurrence in the exact before/after proof.
            rows(items, unique=False)
        if any(not catalogs[name] for name in ['pg_collation', 'pg_database', 'pg_depend', 'pg_namespace',
                                                'pg_class', 'pg_attribute', 'pg_index', 'pg_authid', 'pg_type']):
            refuse('empty mandatory native catalog proof')
        namespaces = by_oid(catalogs['pg_namespace'])
        by_oid(catalogs['pg_class'])
        roles = by_oid(catalogs['pg_authid'])
        if roles.get(10, {}).get('rolsuper') is not True:
            refuse('missing bootstrap superuser identity')
        system = [n['oid'] for n in namespaces.values() if n['nspname'] == 'pg_catalog']
        if len(system) != 1:
            refuse('missing/ambiguous system namespace')
        inventory = {r['relname'] for r in catalogs['pg_class']
                     if r['relnamespace'] == system[0] and r['relkind'] == 'r'}
        if inventory != set(catalogs):
            refuse('incomplete actual system catalog inventory')
        for section, catalog in [('collations', 'pg_collation'), ('databases', 'pg_database'), ('indexes', 'pg_index')]:
            entries = rows(value[section], {'row', 'nspname', 'actual'} if section == 'collations'
                           else {'row', 'actual'} if section == 'databases' else {'row', 'collation_oids'})
            if not exact(sorted((e['row'] for e in entries), key=encoded), sorted(catalogs[catalog], key=encoded)):
                refuse('native usage inventory differs from raw catalog')
        for entry in value['collations']:
            row = entry['row']
            if set(row) != COLLATION_FIELDS or row['collprovider'] not in {'d', 'c', 'i'}:
                refuse('unknown collation schema/provider')
            for key in ['oid', 'collnamespace', 'collowner']:
                integer(row[key], 1)
            text(row['collname'])
            if type(row['collisdeterministic']) is not bool:
                refuse('malformed deterministic flag')
            integer(row['collencoding'], -1)
            if entry['nspname'] != namespaces[row['collnamespace']]['nspname']:
                refuse('collation namespace differs')
            for key in ['collcollate', 'collctype', 'colliculocale']:
                if row[key] is not None:
                    text(row[key])
            version(row['collversion'], nullable=row['collprovider'] != 'i')
            version(entry['actual'], nullable=row['collprovider'] != 'i')
        by_oid(catalogs['pg_collation'])
        by_oid(catalogs['pg_database'])
        if not value['databases'] or identity['database'] not in {d['row']['datname'] for d in value['databases']}:
            refuse('missing connected database')
        collation_ids = set(by_oid(catalogs['pg_collation']))
        for entry in value['databases']:
            row = entry['row']
            integer(row['oid'], 1)
            text(row['datname'])
            if (row['datlocprovider'] not in {'c', 'i'} or type(row['datistemplate']) is not bool
                    or type(row['datallowconn']) is not bool):
                refuse('unknown database provider/type')
            version(row['datcollversion'], nullable=True)
            version(entry['actual'], nullable=row['datlocprovider'] != 'i')
            if row['datcollversion'] != entry['actual']:
                # PG15 initdb.c:make_template0 intentionally clears this version.
                if not (row['oid'] == 4 and row['datname'] == 'template0' and row['datistemplate'] is True
                        and row['datallowconn'] is False and row['datcollversion'] is None):
                    refuse('database default collation mismatch/untracked version')
        for entry in value['indexes']:
            oids = entry['collation_oids']
            # PG15 indcollation covers keys only; INCLUDE attributes add no slots.
            keys = integer(entry['row']['indnkeyatts'], 1)
            total = integer(entry['row']['indnatts'], 1)
            if keys > total or type(oids) is not list or len(oids) != keys:
                refuse('malformed index collation vector')
            for oid in oids:
                integer(oid)
                if oid and oid not in collation_ids:
                    refuse('unknown index collation OID')
            if not exact(entry['row']['indcollation'], oids):
                refuse('index collation vector differs from raw catalog')
            if entry['row']['indisvalid'] is not True or entry['row']['indisready'] is not True:
                refuse('invalid/not-ready index')
        for edge in rows(catalogs['pg_depend'], EDGE_FIELDS, unique=False):
            for key in EDGE_FIELDS - {'deptype'}:
                integer(edge[key])
            if edge['deptype'] not in {'n', 'a', 'i', 'P', 'S', 'e', 'x'}:
                refuse('unknown dependency type')
        for edge in rows(catalogs['pg_shdepend'], (EDGE_FIELDS - {'refobjsubid'}) | {'dbid'}, unique=False):
            for key in set(edge) - {'deptype'}:
                integer(edge[key])
            if edge['deptype'] not in {'o', 'a', 'i', 'r', 't'}:
                refuse('unknown shared dependency type')
        for column in catalogs['pg_attribute']:
            integer(column['attrelid'], 1)
            integer(column['attcollation'])
            integer(column['attnum'], -32768)
            if type(column['attisdropped']) is not bool or (column['attcollation'] and column['attcollation'] not in collation_ids):
                refuse('malformed/unknown column collation')
        for item in catalogs['pg_type']:
            integer(item['typcollation'])
            if item['typcollation'] and item['typcollation'] not in collation_ids:
                refuse('unknown type collation')
        relations = user_relations(catalogs)
        fingerprints = value['fingerprints']
        if not relations or type(fingerprints) is not dict or set(fingerprints) != set(relations):
            refuse('incomplete user relation fingerprints')
        for key, item in fingerprints.items():
            if type(item) is not dict or set(item) != {'nspname', 'relname', 'rows', 'sha256'}:
                refuse('malformed fingerprint')
            if (item['nspname'], item['relname']) != relations[key]:
                refuse('fingerprint relation identity differs')
            integer(item['rows'])
            if type(item['sha256']) is not str or not re.fullmatch(r'[0-9a-f]{64}', item['sha256']):
                refuse('malformed fingerprint hash')
        encoded(value)
    except (KeyError, TypeError, AttributeError):
        refuse('incomplete/malformed evidence')
    return value


def classify(value, expected_rows):
    """Return exact reviewed mismatch entries or refuse; no SQL or side effects."""
    validate(value)
    if value['identity']['version'] != '150019':
        refuse('correction is restricted to PostgreSQL 15.19')
    candidates = [e for e in value['collations'] if e['row']['collversion'] != e['actual']]
    rows(expected_rows, {'row', 'nspname', 'actual'})
    if not candidates or not exact(candidates, expected_rows):
        refuse('empty/different exact reviewed mismatch rows')
    catalogs = value['catalogs']
    ids = {r['relname']: r['oid'] for r in catalogs['pg_class'] if r['relname'] in REQUIRED
           and any(n['oid'] == r['relnamespace'] and n['nspname'] == 'pg_catalog' for n in catalogs['pg_namespace'])}
    extensions = by_oid(catalogs['pg_extension'])
    for entry in candidates:
        row, oid = entry['row'], entry['row']['oid']
        if (entry['nspname'] != 'pg_catalog' or row['collprovider'] != 'i' or not 12000 <= oid < 16384
                or row['collowner'] != 10 or row['collencoding'] != -1 or row['collisdeterministic'] is not True):
            refuse('not a built-in system ICU collation')
        if any(a['attcollation'] == oid for a in catalogs['pg_attribute']):
            refuse('collation is used by an actual column')
        if any(oid in i['collation_oids'] for i in value['indexes']):
            refuse('collation is used by an actual index')
        if any(t['typcollation'] == oid for t in catalogs['pg_type']):
            refuse('collation is used by an actual type')
        for edge in catalogs['pg_depend']:
            if edge['refclassid'] == ids['pg_collation'] and edge['refobjid'] == oid:
                refuse('incoming collation reference dependency')
            if edge['classid'] != ids['pg_collation'] or edge['objid'] != oid:
                continue
            namespace = (edge['refclassid'] == ids['pg_namespace'] and edge['refobjid'] == row['collnamespace']
                         and edge['deptype'] == 'n')
            extension = (edge['refclassid'] == ids['pg_extension'] and edge['refobjid'] in extensions
                         and edge['deptype'] == 'e')
            if edge['objsubid'] != 0 or edge['refobjsubid'] != 0 or not (namespace or extension):
                refuse('unclassified outgoing collation dependency')
        for edge in catalogs['pg_shdepend']:
            if edge['refclassid'] == ids['pg_collation'] and edge['refobjid'] == oid:
                refuse('shared incoming collation dependency')
            if edge['classid'] == ids['pg_collation'] and edge['objid'] == oid:
                if (edge['deptype'] != 'o' or edge['objsubid'] != 0 or edge['refclassid'] != ids['pg_authid']
                        or edge['refobjid'] != row['collowner']):
                    refuse('unclassified shared collation dependency')
    return deepcopy(candidates)


def expected_delta(value, expected_rows):
    """Precompute the entire post-state: only candidate collversion may change."""
    candidates = classify(value, expected_rows)
    result = deepcopy(value)
    actuals = {e['row']['oid']: e['actual'] for e in candidates}
    for row in result['catalogs']['pg_collation']:
        if row['oid'] in actuals:
            row['collversion'] = actuals[row['oid']]
    for entry in result['collations']:
        if entry['row']['oid'] in actuals:
            entry['row']['collversion'] = actuals[entry['row']['oid']]
    # Native catalog scans are ordered by complete JSON, not physical heap order.
    result['catalogs']['pg_collation'].sort(key=encoded)
    return result


def snapshot(container):
    """Native read-only snapshot; caller freezes writers across all connections."""
    text(container)
    identity = database.records(container, "SELECT pg_catalog.current_setting('server_version_num') AS version, "
                                "pg_catalog.current_setting('server_version') AS server_version, pg_catalog.current_database() AS database, "
                                "system_identifier::text FROM pg_catalog.pg_control_system()")
    if type(identity) is not list or len(identity) != 1:
        refuse('missing native identity')
    inventory = database.records(container, "SELECT c.relname FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n "
                                 "ON n.oid=c.relnamespace WHERE n.nspname='pg_catalog' AND c.relkind='r' ORDER BY c.relname")
    catalogs = {}
    for entry in rows(inventory, {'relname'}):
        name = text(entry['relname'])
        native = database.records(container, 'SELECT ' + projection(name, 't') + ' AS row FROM pg_catalog.'
                                  + database.identifier(name) + ' t ORDER BY pg_catalog.to_jsonb(t)::text COLLATE pg_catalog."C"')
        catalogs[name] = sorted([e['row'] for e in rows(native, {'row'}, unique=False)], key=encoded)
    collations = database.records(container, 'SELECT ' + projection('pg_collation', 'c') + " AS row,n.nspname, "
                                 "pg_catalog.pg_collation_actual_version(c.oid) AS actual FROM pg_catalog.pg_collation c "
                                 "JOIN pg_catalog.pg_namespace n ON n.oid=c.collnamespace ORDER BY c.oid")
    databases = database.records(container, 'SELECT ' + projection('pg_database', 'd') + " AS row, "
                                "pg_catalog.pg_database_collation_actual_version(d.oid) AS actual "
                                "FROM pg_catalog.pg_database d ORDER BY d.oid")
    indexes = database.records(container, 'SELECT ' + projection('pg_index', 'i') + ' AS row,i.' + INDEX_VECTOR
                               + ' AS collation_oids FROM pg_catalog.pg_index i ORDER BY i.indexrelid')
    fingerprints = {}
    for oid, (schema, name) in user_relations(catalogs).items():
        qualified = database.identifier(schema) + '.' + database.identifier(name)
        # Sequences have no named composite row type; an anonymous record works
        # uniformly for every retained table, sequence and materialized view.
        data = database.sql(container, "SET TIME ZONE 'UTC'; COPY (SELECT pg_catalog.to_jsonb(t)::text FROM (SELECT * FROM ONLY "
                            + qualified + ') t ORDER BY pg_catalog.to_jsonb(t)::text COLLATE pg_catalog."C") TO STDOUT')
        fingerprints[oid] = {'nspname': schema, 'relname': name, 'rows': len(data.splitlines()),
                             'sha256': hashlib.sha256(data.encode()).hexdigest()}
    return validate({'format': 'plane-pg15-collation-v1', 'container': container, 'identity': identity[0],
                     'catalogs': catalogs, 'collations': collations, 'databases': databases,
                     'indexes': indexes, 'fingerprints': fingerprints})


def apply(container, reviewed_snapshot, expected_rows, *, attempt_path, lock_held):
    """One explicit attempt under caller's held lock; failures require review."""
    if lock_held is not True:
        refuse('caller-held maintenance lock required')
    reviewed = deepcopy(reviewed_snapshot)
    candidates = classify(reviewed, deepcopy(expected_rows))
    expected = expected_delta(reviewed, candidates)
    if container != reviewed['container']:
        refuse('reviewed native container identity differs')
    if not isinstance(attempt_path, Path) or not attempt_path.is_absolute() or attempt_path.suffix != '.json':
        refuse('absolute named JSON attempt path required')
    fresh = snapshot(container)
    if not exact(fresh, reviewed):
        refuse('fresh native snapshot differs from reviewed inputs')
    journal = {'attempt': attempt_path.stem, 'container': container,
               'started_at': datetime.now(timezone.utc).isoformat(), 'candidates': candidates,
               'before_sha256': hashlib.sha256(encoded(fresh).encode()).hexdigest(),
               'expected_after_sha256': hashlib.sha256(encoded(expected).encode()).hexdigest(),
               'status': 'attempted-not-verified', 'automatic_retry': False}
    try:
        with os.fdopen(os.open(attempt_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600), 'w') as output:
            output.write(encoded(journal) + '\n')
            output.flush()
            os.fsync(output.fileno())
        directory = os.open(attempt_path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    except OSError:
        refuse('attempt journal exists/is unsafe/could not be made durable; no DDL')
    ddl = ['ALTER COLLATION ' + database.identifier(e['nspname']) + '.'
           + database.identifier(e['row']['collname']) + ' REFRESH VERSION;' for e in candidates]
    database.sql(container, 'BEGIN; SET LOCAL search_path=pg_catalog;\n' + '\n'.join(ddl) + '\nCOMMIT;')
    after = snapshot(container)
    if not exact(after, expected):
        refuse('post-state differs from exact precomputed delta; retain attempt for review')
    return {'attempt': str(attempt_path), 'refreshed_oids': [e['row']['oid'] for e in candidates],
            'exact_delta_verified': True, 'after_sha256': hashlib.sha256(encoded(after).encode()).hexdigest()}
