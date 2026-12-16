"""Mocked native read/apply boundaries; no PostgreSQL or Docker operations."""

from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from test_plane_runtime_database_collation import C, candidates, fixture, sync


class NativeSnapshotTests(unittest.TestCase):
    def native_records(self, value):
        def read(container, query):
            self.assertEqual(container, 'owned-db')
            if 'pg_control_system()' in query:
                return [deepcopy(value['identity'])]
            if "c.relkind='r'" in query:
                return [{'relname': name} for name in sorted(value['catalogs'])]
            if 'pg_collation_actual_version' in query:
                return deepcopy(value['collations'])
            if 'pg_database_collation_actual_version' in query:
                return deepcopy(value['databases'])
            if ' AS collation_oids ' in query:
                return deepcopy(value['indexes'])
            for name, rows in value['catalogs'].items():
                if 'pg_catalog."' + name + '" t' in query:
                    return [{'row': deepcopy(row)} for row in reversed(rows)]
            self.fail('Unexpected native records query: ' + query)
        return read

    def test_snapshot_uses_complete_actual_catalogs_and_quoted_all_schema_fingerprints(self):
        value = fixture()
        value['catalogs']['pg_namespace'][1]['nspname'] = 'user"schema'
        for row in value['catalogs']['pg_class']:
            if row['oid'] == 20001:
                row['relname'] = 'items"name'
        sync(value)
        data = '{"value":"one"}\n{"value":"two"}\n'
        value['fingerprints']['20001'] = {'nspname': 'user"schema', 'relname': 'items"name',
                                          'rows': 2, 'sha256': hashlib.sha256(data.encode()).hexdigest()}
        with mock.patch.object(C.database, 'records', side_effect=self.native_records(value)) as records:
            with mock.patch.object(C.database, 'sql', return_value=data) as sql:
                actual = C.snapshot('owned-db')
        self.assertTrue(C.exact(actual, value))
        self.assertEqual(records.call_count, len(value['catalogs']) + 5)
        query = sql.call_args.args[1]
        self.assertIn('FROM ONLY "user""schema"."items""name"', query)
        self.assertIn('COLLATE pg_catalog."C"', query)
        self.assertTrue(all('pg_catalog.' in call.args[1] for call in records.call_args_list))
        self.assertNotIn('ALTER', query)
        collation_query = next(c.args[1] for c in records.call_args_list if 'pg_collation_actual_version' in c.args[1])
        self.assertIn("'oid',c.oid::pg_catalog.int8", collation_query)
        self.assertIn("'collnamespace',c.collnamespace::pg_catalog.int8", collation_query)
        index_query = next(c.args[1] for c in records.call_args_list if ' AS collation_oids ' in c.args[1])
        self.assertIn('i.indcollation::pg_catalog.oid[]::pg_catalog.int8[] AS collation_oids', index_query)

    def test_fingerprints_cover_materialized_views_sequences_and_nonpublic_tables(self):
        value = fixture()
        value['catalogs']['pg_class'] += [
            {'oid': 20003, 'relname': 'view_cache', 'relnamespace': 2200, 'relkind': 'm'},
            {'oid': 20004, 'relname': 'counter', 'relnamespace': 2200, 'relkind': 'S'}]
        sync(value)
        data = '{"n":1}\n'
        for oid, (schema, name) in C.user_relations(value['catalogs']).items():
            value['fingerprints'][oid] = {'nspname': schema, 'relname': name, 'rows': 1,
                                           'sha256': hashlib.sha256(data.encode()).hexdigest()}
        with mock.patch.object(C.database, 'records', side_effect=self.native_records(value)):
            with mock.patch.object(C.database, 'sql', return_value=data) as sql:
                C.snapshot('owned-db')
        self.assertEqual(sql.call_count, 3)
        self.assertIn('FROM ONLY "public"."counter"', '\n'.join(c.args[1] for c in sql.call_args_list))
        self.assertTrue(all('FROM (SELECT * FROM ONLY ' in c.args[1] for c in sql.call_args_list))

    def test_old_157_baseline_can_be_read_but_cannot_be_applied(self):
        value = fixture()
        value['identity'].update(version='150007', server_version='15.7 (Debian)')
        for entry in value['collations']:
            entry['actual'] = entry['row']['collversion']
        data = '{}\n{}\n'
        value['fingerprints']['20001']['sha256'] = hashlib.sha256(data.encode()).hexdigest()
        with mock.patch.object(C.database, 'records', side_effect=self.native_records(value)):
            with mock.patch.object(C.database, 'sql', return_value=data):
                actual = C.snapshot('owned-db')
        self.assertEqual(candidates(actual), [])
        with self.assertRaises(C.MaintenanceError):
            C.classify(actual, [])

    def test_native_dependency_multiset_is_preserved_without_weakening_oid_identity(self):
        value = fixture()
        edge = deepcopy(value['catalogs']['pg_depend'][0])
        value['catalogs']['pg_depend'].append(edge)
        value['catalogs']['pg_depend'].sort(key=C.encoded)
        data = '{}\n{}\n'
        value['fingerprints']['20001']['sha256'] = hashlib.sha256(data.encode()).hexdigest()
        with mock.patch.object(C.database, 'records', side_effect=self.native_records(value)):
            with mock.patch.object(C.database, 'sql', return_value=data):
                actual = C.snapshot('owned-db')
        self.assertEqual(actual['catalogs']['pg_depend'].count(edge), 2)
        expected = C.expected_delta(actual, candidates(actual))
        self.assertEqual(expected['catalogs']['pg_depend'], actual['catalogs']['pg_depend'])
        deduplicated = deepcopy(actual)
        deduplicated['catalogs']['pg_depend'].remove(edge)
        self.assertFalse(C.exact(actual, deduplicated))
        actual['catalogs']['pg_authid'].append(deepcopy(actual['catalogs']['pg_authid'][0]))
        with self.assertRaises(C.MaintenanceError):
            C.validate(actual)

    def test_native_include_index_preserves_key_only_vector(self):
        value = fixture()
        value['catalogs']['pg_index'][0].update(indnatts=2, indnkeyatts=1)
        sync(value)
        data = '{}\n{}\n'
        value['fingerprints']['20001']['sha256'] = hashlib.sha256(data.encode()).hexdigest()
        with mock.patch.object(C.database, 'records', side_effect=self.native_records(value)):
            with mock.patch.object(C.database, 'sql', return_value=data):
                actual = C.snapshot('owned-db')
        self.assertEqual(actual['indexes'][0]['collation_oids'], [100])
        self.assertEqual(C.classify(actual, candidates(actual)), candidates(actual))

    def test_empty_identity_inventory_and_unsupported_relations_refuse(self):
        with mock.patch.object(C.database, 'records', return_value=[]), mock.patch.object(C.database, 'sql') as sql:
            with self.assertRaises(C.MaintenanceError):
                C.snapshot('owned-db')
            sql.assert_not_called()
        for kind, namespace in [('f', 2200), ('r', 2300)]:
            value = fixture()
            value['catalogs']['pg_namespace'].append({'oid': 2300, 'nspname': 'pg_temp_3'})
            value['catalogs']['pg_class'].append({'oid': 20003, 'relname': 'unsupported',
                                                 'relnamespace': namespace, 'relkind': kind})
            sync(value)
            with mock.patch.object(C.database, 'records', side_effect=self.native_records(value)):
                with mock.patch.object(C.database, 'sql') as sql:
                    with self.assertRaises(C.MaintenanceError):
                        C.snapshot('owned-db')
                    sql.assert_not_called()


class NativeApplyTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name) / 'reviewed-icu-attempt-01.json'
        self.before = fixture()
        self.rows = candidates(self.before)
        self.after = C.expected_delta(self.before, self.rows)

    def apply(self, **kwargs):
        inputs = dict(attempt_path=self.path, lock_held=True)
        inputs.update(kwargs)
        return C.apply('owned-db', self.before, self.rows, **inputs)

    def test_one_transaction_only_refreshes_exact_quoted_candidates_after_durable_journal(self):
        def write(container, query):
            self.assertTrue(self.path.is_file())
            journal = json.loads(self.path.read_text())
            self.assertEqual(journal['candidates'], self.rows)
            self.assertEqual(journal['status'], 'attempted-not-verified')
            self.assertFalse(journal['automatic_retry'])
            self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o600)
            self.assertEqual(journal['before_sha256'], hashlib.sha256(C.encoded(self.before).encode()).hexdigest())
            self.assertEqual(journal['expected_after_sha256'], hashlib.sha256(C.encoded(self.after).encode()).hexdigest())
            self.assertEqual(query, 'BEGIN; SET LOCAL search_path=pg_catalog;\n'
                             'ALTER COLLATION "pg_catalog"."en-x-icu" REFRESH VERSION;\n'
                             'ALTER COLLATION "pg_catalog"."fr-x-icu" REFRESH VERSION;\nCOMMIT;')
        with mock.patch.object(C, 'snapshot', side_effect=[self.before, self.after]) as snapshot:
            with mock.patch.object(C.database, 'sql', side_effect=write) as sql:
                with mock.patch.object(C.os, 'fsync', wraps=os.fsync) as fsync:
                    result = self.apply()
        self.assertEqual(snapshot.call_count, 2)
        sql.assert_called_once()
        self.assertEqual(fsync.call_count, 2)
        self.assertEqual(result['refreshed_oids'], [12000, 12001])
        self.assertTrue(result['exact_delta_verified'])

    def test_lock_path_and_unreviewed_inputs_refuse_before_any_native_read_or_write(self):
        with mock.patch.object(C, 'snapshot') as snapshot, mock.patch.object(C.database, 'sql') as sql:
            for held in [False, None, 1, 'true']:
                with self.subTest(held=held), self.assertRaises(C.MaintenanceError):
                    self.apply(lock_held=held)
            for path in [str(self.path), Path('relative.json'), self.path.with_suffix('.txt')]:
                with self.subTest(path=path), self.assertRaises(C.MaintenanceError):
                    self.apply(attempt_path=path)
            with self.assertRaises(C.MaintenanceError):
                C.apply('different-db', self.before, self.rows, attempt_path=self.path, lock_held=True)
            self.rows.clear()
            with self.assertRaises(C.MaintenanceError):
                self.apply()
            snapshot.assert_not_called()
            sql.assert_not_called()
        self.assertFalse(self.path.exists())

    def test_fresh_dependency_column_index_database_oid_and_fingerprint_mutations_refuse_without_write(self):
        mutations = [lambda v: v['catalogs']['pg_depend'][0].update(deptype='a'),
                     lambda v: v['catalogs']['pg_attribute'][0].update(attcollation=12000),
                     lambda v: v['indexes'][0].update(collation_oids=[12000]),
                     lambda v: v['databases'][0].update(actual='2.37'),
                     lambda v: v['collations'][2]['row'].update(oid=12099),
                     lambda v: v['fingerprints']['20001'].update(sha256='b' * 64),
                     lambda v: v['identity'].update(server_version='15.19 changed binary')]
        for mutation in mutations:
            fresh = deepcopy(self.before)
            mutation(fresh)
            with mock.patch.object(C, 'snapshot', return_value=fresh), mock.patch.object(C.database, 'sql') as sql:
                with self.assertRaises(C.MaintenanceError):
                    self.apply()
                sql.assert_not_called()
            self.assertFalse(self.path.exists())

    def test_post_state_requires_exact_delta_including_catalogs_versions_and_user_data(self):
        mutations = [lambda v: v['catalogs']['pg_depend'][0].update(deptype='a'),
                     lambda v: v['catalogs']['pg_class'][0].update(relname='changed'),
                     lambda v: v['catalogs']['pg_authid'][0].update(rolname='changed'),
                     lambda v: v['catalogs']['pg_constraint'].append({'changed': True}),
                     lambda v: v['collations'][2].update(actual='153.129'),
                     lambda v: v['catalogs']['pg_collation'][2].update(collversion='153.129'),
                     lambda v: v['fingerprints']['20001'].update(rows=3),
                     lambda v: v['fingerprints']['20001'].update(sha256='b' * 64),
                     lambda v: v['identity'].update(version='150020')]
        for number, mutation in enumerate(mutations):
            path = Path(self.folder.name) / ('post-delta-%d.json' % number)
            after = deepcopy(self.after)
            mutation(after)
            with mock.patch.object(C, 'snapshot', side_effect=[self.before, after]):
                with mock.patch.object(C.database, 'sql') as sql:
                    with self.assertRaises(C.MaintenanceError):
                        self.apply(attempt_path=path)
                    sql.assert_called_once()
            self.assertTrue(path.exists())

    def test_attempt_reuse_and_symlink_cannot_authorize_ddl(self):
        self.path.touch()
        with mock.patch.object(C, 'snapshot', return_value=self.before), mock.patch.object(C.database, 'sql') as sql:
            with self.assertRaises(C.MaintenanceError):
                self.apply()
            sql.assert_not_called()
        symlink = Path(self.folder.name) / 'symlink-attempt.json'
        symlink.symlink_to(self.path)
        with mock.patch.object(C, 'snapshot', return_value=self.before), mock.patch.object(C.database, 'sql') as sql:
            with self.assertRaises(C.MaintenanceError):
                self.apply(attempt_path=symlink)
            sql.assert_not_called()

    def test_journal_durability_failure_prevents_ddl_and_preserves_attempt(self):
        with mock.patch.object(C, 'snapshot', return_value=self.before), mock.patch.object(C.database, 'sql') as sql:
            with mock.patch.object(C.os, 'fsync', side_effect=OSError('durability failure')):
                with self.assertRaises(C.MaintenanceError):
                    self.apply()
            sql.assert_not_called()
        self.assertTrue(self.path.exists())

    def test_native_failure_is_not_retried_and_attempt_blocks_blind_reuse(self):
        with mock.patch.object(C, 'snapshot', return_value=self.before) as snapshot:
            with mock.patch.object(C.database, 'sql', side_effect=C.MaintenanceError('native failure')) as sql:
                with self.assertRaises(C.MaintenanceError):
                    self.apply()
                self.assertEqual(snapshot.call_count, 1)
                sql.assert_called_once()
        with mock.patch.object(C, 'snapshot', return_value=self.before), mock.patch.object(C.database, 'sql') as sql:
            with self.assertRaises(C.MaintenanceError):
                self.apply()
            sql.assert_not_called()

    def test_quoted_native_collation_names_cannot_inject_ddl(self):
        target = next(r for r in self.before['catalogs']['pg_collation'] if r['oid'] == 12000)
        target['collname'] = 'en"; DROP TABLE public.items; --'
        sync(self.before)
        self.rows = candidates(self.before)
        self.after = C.expected_delta(self.before, self.rows)
        with mock.patch.object(C, 'snapshot', side_effect=[self.before, self.after]):
            with mock.patch.object(C.database, 'sql') as sql:
                self.apply()
        self.assertIn('"pg_catalog"."en""; DROP TABLE public.items; --" REFRESH VERSION;', sql.call_args.args[1])


if __name__ == '__main__':
    unittest.main()
