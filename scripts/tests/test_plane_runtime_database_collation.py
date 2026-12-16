"""Pure catalog classification and exact expected-delta guardrails."""

from copy import deepcopy
from pathlib import Path
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts/maintenance'))
sys.path.insert(0, str(ROOT / 'stacks/plane/maintenance/runtime'))
import database_collation as C


def fixture():
    catalogs = {name: [] for name in C.REQUIRED | {'pg_constraint'}}
    ids = {name: 2000 + i for i, name in enumerate(sorted(catalogs))}
    catalogs['pg_class'] = [{'oid': oid, 'relname': name, 'relnamespace': 11, 'relkind': 'r'}
                            for name, oid in ids.items()]
    catalogs['pg_class'] += [{'oid': 20001, 'relname': 'items', 'relnamespace': 2200, 'relkind': 'r'},
                             {'oid': 20002, 'relname': 'items_idx', 'relnamespace': 2200, 'relkind': 'i'}]
    catalogs['pg_namespace'] = [{'oid': 11, 'nspname': 'pg_catalog'}, {'oid': 2200, 'nspname': 'public'}]
    catalogs['pg_authid'] = [{'oid': 10, 'rolname': 'owner', 'rolsuper': True}]
    catalogs['pg_type'] = [{'oid': 25, 'typname': 'text', 'typcollation': 100}]
    for oid, name, provider, recorded in [(100, 'default', 'd', None), (950, 'C', 'c', None),
                                           (12000, 'en-x-icu', 'i', '153.120'), (12001, 'fr-x-icu', 'i', '153.120')]:
        catalogs['pg_collation'].append({'oid': oid, 'collname': name, 'collnamespace': 11,
                                        'collowner': 10, 'collprovider': provider, 'collisdeterministic': True,
                                        'collencoding': -1, 'collcollate': None, 'collctype': None,
                                        'colliculocale': name if provider == 'i' else None, 'collversion': recorded})
    catalogs['pg_database'] = [{'oid': 16384, 'datname': 'plane', 'datlocprovider': 'c',
                                'datistemplate': False, 'datallowconn': True, 'datcollversion': '2.36'}]
    catalogs['pg_attribute'] = [{'attrelid': 20001, 'attnum': 1, 'attname': 'value',
                                 'attcollation': 100, 'attisdropped': False}]
    catalogs['pg_index'] = [{'indexrelid': 20002, 'indrelid': 20001, 'indnatts': 1, 'indnkeyatts': 1,
                             'indcollation': [100], 'indisvalid': True, 'indisready': True}]
    for oid in [12000, 12001]:
        catalogs['pg_depend'].append({'classid': ids['pg_collation'], 'objid': oid, 'objsubid': 0,
                                      'refclassid': ids['pg_namespace'], 'refobjid': 11,
                                      'refobjsubid': 0, 'deptype': 'n'})
    value = {'format': 'plane-pg15-collation-v1', 'container': 'owned-db',
             'identity': {'version': '150019', 'server_version': '15.19 (Debian)',
                          'database': 'plane', 'system_identifier': '7654321'},
             'catalogs': catalogs, 'collations': [], 'databases': [], 'indexes': [],
             'fingerprints': {'20001': {'nspname': 'public', 'relname': 'items', 'rows': 2, 'sha256': 'a' * 64}}}
    sync(value)
    return value


def sync(value):
    """Synthetic test data only; never runtime proof."""
    catalogs = value['catalogs']
    for items in catalogs.values():
        items.sort(key=C.encoded)
    namespaces = {r['oid']: r['nspname'] for r in catalogs['pg_namespace']}
    value['collations'] = [{'row': deepcopy(r), 'nspname': namespaces[r['collnamespace']],
                            'actual': '153.128' if r['collprovider'] == 'i' else r['collversion']}
                           for r in sorted(catalogs['pg_collation'], key=lambda r: r['oid'])]
    value['databases'] = [{'row': deepcopy(r), 'actual': r['datcollversion']} for r in catalogs['pg_database']]
    value['indexes'] = [{'row': deepcopy(r), 'collation_oids': deepcopy(r['indcollation'])}
                       for r in catalogs['pg_index']]
    return value


def candidates(value):
    return deepcopy([e for e in value['collations'] if e['row']['collversion'] != e['actual']])


def catalog_id(value, name):
    return next(r['oid'] for r in value['catalogs']['pg_class'] if r['relname'] == name)


class ClassificationTests(unittest.TestCase):
    def assert_refused(self, value, expected=None):
        with mock.patch.object(C.database, 'records') as records, mock.patch.object(C.database, 'sql') as sql:
            with self.assertRaises(C.MaintenanceError):
                C.classify(value, candidates(value) if expected is None else expected)
            records.assert_not_called()
            sql.assert_not_called()

    def test_pure_classification_returns_exact_rows_without_mutating_inputs(self):
        value = fixture()
        original = deepcopy(value)
        expected = candidates(value)
        with mock.patch.object(C.database, 'sql') as sql:
            result = C.classify(value, expected)
            sql.assert_not_called()
        self.assertEqual(result, expected)
        result[0]['row']['collversion'] = '0.0'
        self.assertEqual(value, original)

    def test_exact_expected_delta_only_changes_both_native_collversion_views(self):
        value = fixture()
        expected = deepcopy(value)
        for row in expected['catalogs']['pg_collation']:
            if row['collprovider'] == 'i':
                row['collversion'] = '153.128'
        for entry in expected['collations']:
            if entry['row']['collprovider'] == 'i':
                entry['row']['collversion'] = '153.128'
        expected['catalogs']['pg_collation'].sort(key=C.encoded)
        self.assertTrue(C.exact(C.expected_delta(value, candidates(value)), expected))
        self.assertTrue(C.exact(value, fixture()))
        self.assertIs(C.validate(expected), expected)

    def test_exact_expected_rows_refuse_missing_extra_different_oid_or_order(self):
        value = fixture()
        for expected in [[], candidates(value)[:1], list(reversed(candidates(value))),
                         candidates(value) + candidates(value)]:
            with self.subTest(expected=expected):
                self.assert_refused(value, expected)
        expected = candidates(value)
        expected[0]['row']['oid'] += 1
        self.assert_refused(value, expected)

    def test_incoming_dependency_refuses_even_auto_or_extension_like_edges(self):
        for kind in ['n', 'a', 'i', 'P', 'S', 'e', 'x']:
            value = fixture()
            value['catalogs']['pg_depend'].append({'classid': catalog_id(value, 'pg_class'), 'objid': 20002,
                                                   'objsubid': 0, 'refclassid': catalog_id(value, 'pg_collation'),
                                                   'refobjid': 12000, 'refobjsubid': 0, 'deptype': kind})
            self.assert_refused(value)

    def test_only_real_normal_namespace_and_extension_membership_edges_are_permitted(self):
        value = fixture()
        value['catalogs']['pg_extension'].append({'oid': 18000, 'extname': 'owned', 'extversion': '1.0'})
        edge = {'classid': catalog_id(value, 'pg_collation'), 'objid': 12000, 'objsubid': 0,
                'refclassid': catalog_id(value, 'pg_extension'), 'refobjid': 18000, 'refobjsubid': 0, 'deptype': 'e'}
        value['catalogs']['pg_depend'].append(edge)
        self.assertEqual(C.classify(value, candidates(value)), candidates(value))
        for field, replacement in [('deptype', 'x'), ('refclassid', catalog_id(value, 'pg_class')),
                                   ('refobjid', 18001), ('objsubid', 1), ('refobjsubid', 1)]:
            changed = deepcopy(value)
            changed['catalogs']['pg_depend'][-1][field] = replacement
            self.assert_refused(changed)
        value = fixture()
        value['catalogs']['pg_depend'][0]['deptype'] = 'a'
        self.assert_refused(value)

    def test_unknown_or_malformed_dependency_edges_fail_closed(self):
        for field, replacement in [('deptype', '?'), ('classid', '2000'), ('refobjid', True), ('objsubid', -1)]:
            value = fixture()
            value['catalogs']['pg_depend'][0][field] = replacement
            self.assert_refused(value)
        value = fixture()
        del value['catalogs']['pg_depend'][0]['refclassid']
        self.assert_refused(value)

    def test_shared_owner_dependency_classified_and_unknown_shared_edges_refused(self):
        value = fixture()
        edge = {'dbid': 16384, 'classid': catalog_id(value, 'pg_collation'), 'objid': 12000,
                'objsubid': 0, 'refclassid': catalog_id(value, 'pg_authid'), 'refobjid': 10, 'deptype': 'o'}
        value['catalogs']['pg_shdepend'].append(edge)
        C.classify(value, candidates(value))
        for field, replacement in [('deptype', '?'), ('deptype', 'a'), ('refobjid', 11), ('refobjid', '10')]:
            changed = deepcopy(value)
            changed['catalogs']['pg_shdepend'][0][field] = replacement
            self.assert_refused(changed)
        edge.update(classid=catalog_id(value, 'pg_class'), objid=20001,
                    refclassid=catalog_id(value, 'pg_collation'), refobjid=12000)
        self.assert_refused(value)

    def test_actual_user_system_and_dropped_columns_all_refuse_candidate_usage(self):
        for relation, dropped in [(20001, False), (catalog_id(fixture(), 'pg_class'), False), (20001, True)]:
            value = fixture()
            value['catalogs']['pg_attribute'][0].update(attrelid=relation, attcollation=12000, attisdropped=dropped)
            self.assert_refused(value)

    def test_actual_type_collation_refuses_even_without_dependency(self):
        value = fixture()
        value['catalogs']['pg_type'][0]['typcollation'] = 12000
        self.assert_refused(value)

    def test_actual_index_usage_vector_tampering_unknown_oid_and_invalid_index_refused(self):
        value = fixture()
        value['catalogs']['pg_index'][0]['indcollation'] = [12000]
        sync(value)
        self.assert_refused(value)
        value = fixture()
        value['indexes'][0]['collation_oids'] = [0]
        self.assert_refused(value)
        for field, replacement in [('indcollation', [98765]), ('indisvalid', False), ('indisready', 1), ('indnatts', True)]:
            value = fixture()
            value['catalogs']['pg_index'][0][field] = replacement
            sync(value)
            self.assert_refused(value)

    def test_include_index_has_key_only_collation_vector_and_still_refuses_usage(self):
        value = fixture()
        value['catalogs']['pg_index'][0].update(indnatts=3, indnkeyatts=1)
        sync(value)
        C.classify(value, candidates(value))
        value['catalogs']['pg_index'][0]['indcollation'] = [12000]
        sync(value)
        self.assert_refused(value)

    def test_include_index_dependency_refuses_even_without_candidate_key_collation(self):
        value = fixture()
        value['catalogs']['pg_index'][0].update(indnatts=2, indnkeyatts=1)
        sync(value)
        value['catalogs']['pg_depend'].append({'classid': catalog_id(value, 'pg_class'), 'objid': 20002,
                                               'objsubid': 0, 'refclassid': catalog_id(value, 'pg_collation'),
                                               'refobjid': 12000, 'refobjsubid': 0, 'deptype': 'n'})
        self.assert_refused(value)

    def test_include_index_malformed_key_count_or_vector_is_not_tolerated(self):
        for keys, total, vector in [(True, 2, [100]), (0, 2, []), (3, 2, [100, 0, 0]),
                                    (1, 2, [100, 0]), (2, 2, [100]), (1, 2, ['100']), (1, 2, '100')]:
            value = fixture()
            value['catalogs']['pg_index'][0].update(indnatts=total, indnkeyatts=keys, indcollation=vector)
            sync(value)
            self.assert_refused(value)

    def test_database_default_mismatch_or_untracked_connectable_database_refused(self):
        for actual in ['2.37', None, '', 'garbage']:
            value = fixture()
            value['databases'][0]['actual'] = actual
            self.assert_refused(value)
        value = fixture()
        value['catalogs']['pg_database'][0]['datcollversion'] = None
        sync(value)
        value['databases'][0]['actual'] = '2.36'
        self.assert_refused(value)

    def test_only_native_initdb_template0_untracked_default_is_recognized(self):
        value = fixture()
        value['catalogs']['pg_database'].append({'oid': 4, 'datname': 'template0', 'datlocprovider': 'c',
                                                'datistemplate': True, 'datallowconn': False, 'datcollversion': None})
        sync(value)
        for entry in value['databases']:
            if entry['row']['oid'] == 4:
                entry['actual'] = '2.36'
        C.classify(value, candidates(value))
        next(r for r in value['catalogs']['pg_database'] if r['oid'] == 4)['datallowconn'] = True
        sync(value)
        for entry in value['databases']:
            if entry['row']['oid'] == 4:
                entry['actual'] = '2.36'
        self.assert_refused(value)

    def test_candidate_versions_provider_owner_oid_and_schema_strictly_checked(self):
        for key, replacement in [('collversion', None), ('collversion', ''), ('collversion', 'garbage'),
                                 ('collprovider', 'x'), ('collprovider', 'c'), ('collencoding', 6),
                                 ('collowner', 11), ('oid', 17000), ('oid', 11999),
                                 ('collisdeterministic', 1), ('collnamespace', 2200)]:
            value = fixture()
            target = next(r for r in value['catalogs']['pg_collation'] if r['oid'] == 12000)
            target[key] = replacement
            sync(value)
            if key == 'collprovider' and replacement == 'c':
                next(e for e in value['collations'] if e['row']['oid'] == 12000)['actual'] = '153.128'
            expected = candidates(value)
            with self.subTest(field=key, replacement=replacement):
                self.assert_refused(value, expected)
        for actual in [None, '', '1', '153..128', '153.128\n', True, ['153.128']]:
            value = fixture()
            value['collations'][2]['actual'] = actual
            self.assert_refused(value)

    def test_empty_missing_unknown_raw_catalog_or_fingerprint_proof_refused(self):
        for section in ['identity', 'catalogs', 'collations', 'databases', 'indexes', 'fingerprints']:
            value = fixture()
            value.pop(section)
            self.assert_refused(value, [])
        for name in ['pg_index', 'pg_attribute', 'pg_depend', 'pg_type']:
            value = fixture()
            value['catalogs'][name].clear()
            sync(value)
            self.assert_refused(value)
        for mutate in [lambda v: v['catalogs'].pop('pg_constraint'),
                       lambda v: v['catalogs']['pg_depend'][0].update(unknown=True),
                       lambda v: v['fingerprints'].clear(),
                       lambda v: v['fingerprints']['20001'].update(rows=True),
                       lambda v: v['catalogs']['pg_class'][0].update(relkind='?'),
                       lambda v: v.update(unknown=True),
                       lambda v: v['identity'].update(version='150007')]:
            value = fixture()
            mutate(value)
            self.assert_refused(value)

    def test_exact_json_comparison_does_not_conflate_boolean_integer_float(self):
        self.assertFalse(C.exact({'count': 1}, {'count': True}))
        self.assertFalse(C.exact({'count': 1}, {'count': 1.0}))


if __name__ == '__main__':
    unittest.main()
