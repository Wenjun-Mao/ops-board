"""Typed storage feature admission and strict replacement/restart comparison."""

import copy
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'scripts/maintenance'), str(ROOT / 'stacks/plane/maintenance/runtime')]
from common import MaintenanceError
import storage_preservation as S


def iam(names):
    return {'users': [], 'groups': [{'status': 'success'}], 'root_service_accounts': [],
        'policies': [{'status': 'success', 'policy': n, 'isGroup': False, 'policyInfo': {}} for n in sorted(names)],
        'active_configuration': {'api': {'requests_max': '0'}},
        'policy_bodies': {n: {'status': 'success', 'policy': n, 'isGroup': False,
            'policyInfo': {'PolicyName': n, 'Policy': {'Version': '2012-10-17',
                'Statement': [{'Effect': 'Allow', 'Action': ['s3:GetObject', 's3:ListBucket'],
                    'Resource': ['arn:aws:s3:::owned/*', 'arn:aws:s3:::owned']}]}}} for n in names}}


class StoragePreservationTests(unittest.TestCase):
    def setUp(self):
        self.inventory = {'buckets': [{'bucket': {'Name': 'uploads'}, 'configuration': {
            'versioning': {}, 'policy': None, 'cors': None, 'lifecycle': None, 'encryption': None, 'lock': None},
            'objects': [{'key': 'owned.txt', 'bytes': 3, 'sha256': 'a' * 64, 'head': {'ContentType': 'text/plain'}}],
            'versions': [{'Key': 'owned.txt', 'VersionId': 'null', 'IsLatest': True}],
            'multipart': [], 'delete_markers': []}]}
        self.old, self.new = iam(S.OLD_POLICIES), iam(S.SILO_POLICIES)

    def test_only_named_additional_builtins_are_accepted_without_new_grants(self):
        result = S.preserved(self.inventory, copy.deepcopy(self.inventory), self.old, self.new, replacement=True)
        self.assertEqual(set(result['additional_builtin_policies']), S.SILO_POLICIES - S.OLD_POLICIES)
        self.assertTrue(result['no_new_principal_or_grant'])
        after = copy.deepcopy(self.new)
        after['policies'].reverse()
        self.assertEqual(S.preserved(self.inventory, self.inventory, self.old, after, replacement=True), result)

    def test_restart_accepts_no_policy_or_current_storage_change(self):
        self.assertEqual(S.preserved(self.inventory, self.inventory, self.new, self.new)['additional_builtin_policies'], [])
        after = copy.deepcopy(self.inventory)
        after['buckets'][0]['objects'][0]['bytes'] = True
        with self.assertRaises(MaintenanceError):
            S.preserved(self.inventory, after, self.new, self.new)

    def test_custom_principals_and_policy_body_changes_refuse(self):
        for mutate in [lambda v: v['users'].append({'accessKey': 'custom'}),
                       lambda v: v['groups'][0].update(groups=['custom']),
                       lambda v: v['root_service_accounts'].append({'accessKey': 'custom'}),
                       lambda v: v['policy_bodies']['readonly']['policyInfo'].update(Version='changed'),
                       lambda v: v['policy_bodies']['readonly'].update(isGroup=True),
                       lambda v: v['active_configuration'].update(identity_openid={'enable': 'on'}),
                       lambda v: v['policies'].append({'status': 'success', 'policy': 'foreign'})]:
            after = copy.deepcopy(self.new);mutate(after)
            with self.assertRaises(MaintenanceError):
                S.preserved(self.inventory, self.inventory, self.old, after, replacement=True)

    def test_incomplete_historical_encryption_and_multipart_state_refuse(self):
        for mutate in [lambda b: b['configuration'].update(versioning={'Status': 'Enabled'}),
                       lambda b: b['configuration'].update(encryption={'Rules': []}),
                       lambda b: b['multipart'].append({'Key': 'pending'}),
                       lambda b: b['delete_markers'].append({'Key': 'removed'}),
                       lambda b: b['versions'][0].update(VersionId='historical'),
                       lambda b: b['versions'][0].update(IsLatest=False),
                       lambda b: b['versions'].clear(),
                       lambda b: b['objects'][0]['head'].update(ServerSideEncryption='AES256')]:
            after = copy.deepcopy(self.inventory);mutate(after['buckets'][0])
            with self.assertRaises(MaintenanceError):
                S.supported(after, self.old, engine='minio')

    def test_action_resource_order_is_nonsemantic_without_mutating_native_records(self):
        after = copy.deepcopy(self.old)
        statement = after['policy_bodies']['diagnostics']['policyInfo']['Policy']['Statement'][0]
        statement['Action'].reverse();statement['Resource'].reverse()
        original = copy.deepcopy(after)
        S.match_policy_bodies(self.old['policy_bodies'], after['policy_bodies'], S.OLD_POLICIES)
        self.assertEqual(after, original)
        for change in [lambda s: s['Action'].append('s3:DeleteObject'),
                       lambda s: s['Resource'].append('arn:aws:s3:::foreign/*'),
                       lambda s: s.update(Effect='Deny'),
                       lambda s: s.update(Condition={'StringEquals': {'s3:prefix': ['first', 'second']}}),
                       lambda s: s['Action'].append(s['Action'][0])]:
            modified = copy.deepcopy(after)
            change(modified['policy_bodies']['diagnostics']['policyInfo']['Policy']['Statement'][0])
            with self.assertRaises(MaintenanceError):
                S.match_policy_bodies(self.old['policy_bodies'], modified['policy_bodies'], S.OLD_POLICIES)

    def test_statement_order_and_condition_arrays_are_not_broadly_normalized(self):
        record = copy.deepcopy(self.old['policy_bodies']['readonly'])
        first = record['policyInfo']['Policy']['Statement'][0]
        first['Condition'] = {'StringEquals': {'s3:prefix': ['first', 'second']}}
        other = copy.deepcopy(record)
        other['policyInfo']['Policy']['Statement'][0]['Condition']['StringEquals']['s3:prefix'].reverse()
        with self.assertRaises(MaintenanceError):
            S.match_policy_bodies({'readonly': record}, {'readonly': other}, {'readonly'})

    def test_only_exact_unused_console_admin_tables_extension_can_be_admitted(self):
        new = copy.deepcopy(self.new)
        statements = new['policy_bodies']['consoleAdmin']['policyInfo']['Policy']['Statement']
        statements.append({'Effect': 'Allow', 'Action': ['s3tables:*'], 'Resource': ['arn:aws:s3tables:::*']})
        result = S.preserved(self.inventory, self.inventory, self.old, new, replacement=True)
        self.assertFalse(result['existing_policy_bodies_exact'])
        self.assertTrue(result['no_new_principal_or_grant'])
        with self.assertRaises(MaintenanceError):
            S.match_policy_bodies(self.old['policy_bodies'], new['policy_bodies'], S.OLD_POLICIES)
        for mutation in [lambda v: v['users'].append({'accessKey': 'assigned'}),
                         lambda v: v['policy_bodies']['consoleAdmin']['policyInfo']['Policy']['Statement'][-1]['Action'].append('other:*'),
                         lambda v: v['policy_bodies']['consoleAdmin']['policyInfo']['Policy']['Statement'][0].update(Effect='Deny')]:
            modified = copy.deepcopy(new);mutation(modified)
            with self.assertRaises(MaintenanceError):
                S.preserved(self.inventory, self.inventory, self.old, modified, replacement=True)


if __name__ == '__main__':
    unittest.main()
