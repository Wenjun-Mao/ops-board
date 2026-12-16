"""Native command/strict comparison contracts, with no Docker or network access."""

import copy
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import traceback
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts/maintenance'))
SPEC = importlib.util.spec_from_file_location(
    'plane_runtime_broker_state', ROOT / 'stacks/plane/maintenance/runtime/broker_state.py')
broker = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(broker)


def fixture():
    state = {'hostname': 'plane-mq', 'node': 'rabbit@plane-mq',
             'cookie_hash': 'YWJjZGVmZ2hpamtsbW5vcA==', 'rabbitmq_version': '3.13.6', 'default_queue_type': 'classic',
             'erlang_version': 'Erlang/OTP 26 [erts-14.2.5.2] [source] [64-bit]',
             'vhosts': [{'name': 'plane'}, {'name': '/'}],
             'users': [{'user': 'plane', 'tags': ['management', 'administrator']}],
             'flags': [{'name': 'classic_queue_type_delivery_support', 'state': 'enabled',
                        'stability': 'stable', 'provided_by': 'rabbit', 'desc': 'delivery', 'doc_url': ''}]}
    for category in broker.SCOPED:
        state[category] = []
    for vhost in ('plane', '/'):
        state['exchanges'].append({'vhost': vhost, 'name': '', 'type': 'direct', 'durable': True,
                                   'auto_delete': False, 'internal': False, 'arguments': []})
        state['permissions'].append({'vhost': vhost, 'user': 'plane', 'configure': '.*', 'write': '.*', 'read': '.*'})
        state['topic_permissions'].append({'vhost': vhost, 'user': 'plane', 'exchange': 'events', 'write': '.*', 'read': '.*'})
        state['queues'].append({'vhost': vhost, 'name': 'celery', 'type': 'classic', 'durable': True,
                                'auto_delete': False, 'exclusive': False, 'arguments': [],
                                'policy': '', 'operator_policy': '', 'state': 'running',
                                **{key: 0 for key in broker.COUNTS}})
        state['bindings'].append({'vhost': vhost, 'source_name': '', 'source_kind': 'exchange',
                                  'destination_name': 'celery', 'destination_kind': 'queue',
                                  'routing_key': 'celery', 'arguments': []})
        for category in ('policies', 'operator_policies'):
            state[category].append({'vhost': vhost, 'name': 'keep', 'pattern': 'celery',
                                    'apply-to': 'queues', 'priority': 1, 'definition': '{"max-length":100}'})
    definitions = {key: [] for key in broker.DEF_IDENTITIES}
    definitions.update(rabbit_version='3.13.6', rabbitmq_version='3.13.6',
                       users=[{'name': 'plane', 'password_hash': 'cHJpdmF0ZS1oYXNo',
                               'hashing_algorithm': 'rabbit_password_hashing_sha256',
                               'tags': ['management', 'administrator'], 'limits': {}}],
                       vhosts=[{'name': 'plane', 'limits': [], 'metadata': {}},
                               {'name': '/', 'limits': [], 'metadata': {}}])
    definitions['permissions'] = copy.deepcopy(state['permissions'])
    definitions['topic_permissions'] = copy.deepcopy(state['topic_permissions'])
    definitions['queues'] = [{key: row[key] for key in ('vhost', 'name', 'durable', 'auto_delete')}
                             | {'arguments': {}} for row in state['queues']]
    state['definitions'] = definitions
    return state


class InventoryTests(unittest.TestCase):
    def setUp(self):
        self.state = fixture()
        self.container = {'Id': 'a' * 64, 'Config': {'Hostname': 'plane-mq', 'Env': []},
                          'State': {'Running': True, 'Status': 'running', 'OOMKilled': False,
                                    'StartedAt': '2026-10-12T00:00:00Z'}}
        self.family = mock.Mock()
        self.family.inspect.return_value = {'plane-mq': self.container}
        self.calls = []

    def native(self, argv, **kwargs):
        self.calls.append((argv, kwargs))
        self.assertEqual(argv[:3], ['docker', 'exec', 'a' * 64])
        self.assertEqual(argv[5:7], ['-n', self.state['node']])
        self.assertGreater(kwargs['timeout'], 0)
        self.assertLessEqual(kwargs['timeout'], 35)
        command = next(arg for arg in argv if arg in {
            'eval', 'check_running', 'check_local_alarms', 'status', 'erlang_cookie_hash',
            'export_definitions', 'list_users', 'list_vhosts', 'list_feature_flags',
            *('list_' + key for key in broker.SCOPED)})
        if command == 'eval':
            self.assertEqual(argv[-1], broker.NODE_QUERY)
            value = {'node': self.state['node'], 'result': 'ok', 'value': {
                'node': self.state['node'], 'default_queue_type': self.state['default_queue_type']}}
        elif command == 'check_running':
            value = {'message': 'RabbitMQ on node ' + self.state['node'] + ' is fully booted and running'}
        elif command == 'check_local_alarms':
            value = {'result': 'ok'}
        elif command == 'status':
            value = {key: self.state[key] for key in ('rabbitmq_version', 'erlang_version')}
            value.update(alarms=[], is_under_maintenance=False, uptime=83, pid=22)
        elif command == 'erlang_cookie_hash':
            value = {'result': 'ok', 'value': self.state['cookie_hash']}
        elif command == 'export_definitions':
            self.assertEqual(argv[-1], '-')
            self.assertIn('--format=json', argv)
            self.assertNotIn('--formatter=json', argv)
            value = self.state['definitions']
        elif command in {'list_users', 'list_vhosts', 'list_feature_flags'}:
            key = {'list_users': 'users', 'list_vhosts': 'vhosts', 'list_feature_flags': 'flags'}[command]
            value = self.state[key]
        else:
            key = command.removeprefix('list_')
            vhost = argv[argv.index('--vhost') + 1]
            value = [{field: row[field] for field in broker.SCOPED[key]}
                     for row in self.state[key] if row['vhost'] == vhost]
            columns = broker.SCOPED[key] if key in {'queues', 'bindings', 'exchanges'} else ()
            self.assertEqual(tuple(argv[argv.index('--vhost') + 2:]), columns)
        return json.dumps(value)

    def snapshot(self, **kwargs):
        with mock.patch.object(broker, 'run', side_effect=self.native):
            return broker.snapshot(self.family, **kwargs)

    def test_all_actual_vhosts_private_raw_and_only_read_commands(self):
        evidence = []
        result = self.snapshot(evidence=evidence)
        self.assertIs(result['raw'], evidence)
        self.assertEqual(result['state'], broker.validate(fixture()))
        for category in broker.SCOPED:
            calls = [argv for argv, _ in self.calls if 'list_' + category in argv]
            self.assertEqual({argv[argv.index('--vhost') + 1] for argv in calls}, {'/', 'plane'})
        self.assertEqual(len(evidence), len(self.calls))
        self.assertGreaterEqual(self.family.check_outside.call_count, len(self.calls) + 1)
        self.assertEqual(self.family.inspect.call_count, 2)
        self.family.compose.assert_not_called()
        self.family.shell.assert_not_called()
        self.assertIn('password_hash', evidence[-3]['stdout'])

    def test_custom_actual_node_and_longnames(self):
        self.container['Config'].update(Hostname='mq.example', Env=[
            'RABBITMQ_NODENAME=custom@mq.example', 'RABBITMQ_USE_LONGNAME=true', 'SECRET=not-returned'])
        self.state.update(hostname='mq.example', node='custom@mq.example')
        result = self.snapshot()
        self.assertTrue(all('--longnames' in argv for argv, _ in self.calls))
        self.assertNotIn('not-returned', json.dumps(result))

    def test_wrong_configured_hostname_stopped_unhealthy_and_unknown_node(self):
        for change in ({'Running': False}, {'Running': 1}, {'OOMKilled': True},
                       {'Status': 'created'}, {'Health': {'Status': 'starting'}}):
            with self.subTest(change=change):
                self.container['State'] = {'Running': True, 'Status': 'running', 'OOMKilled': False, **change}
                with mock.patch.object(broker, 'run') as runner, self.assertRaises(broker.MaintenanceError):
                    broker.snapshot(self.family)
                runner.assert_not_called()
        self.setUp()
        self.container['Config']['Env'] = ['RABBITMQ_NODENAME=rabbit@foreign']
        with mock.patch.object(broker, 'run') as runner, self.assertRaises(broker.MaintenanceError):
            broker.snapshot(self.family)
        runner.assert_not_called()
        self.setUp()
        with mock.patch.object(broker, 'run', return_value='{"node":"rabbit@foreign"}'), self.assertRaises(broker.MaintenanceError):
            broker.snapshot(self.family)

    def test_invalid_output_readiness_no_retry_and_partial_evidence(self):
        for output in ('not-json-private', '{"node":"one","node":"two"}', 'NaN',
                       '{"result":"error","message":"private-password"}'):
            evidence = []
            with mock.patch.object(broker, 'run', return_value=output) as runner:
                with self.assertRaises(broker.MaintenanceError) as error:
                    broker.snapshot(self.family, evidence=evidence)
                self.assertEqual(runner.call_count, 1)
                self.assertEqual(evidence[0]['stdout'], output)
                self.assertNotIn('private-password', ''.join(traceback.format_exception(type(error.exception), error.exception, None)))

    def test_eval_requires_native_success_envelope_and_matching_actual_node(self):
        value = {'node': self.state['node'], 'default_queue_type': 'classic'}
        for output in [value, {'node': 'rabbit@foreign', 'result': 'ok', 'value': value},
                       {'node': self.state['node'], 'result': 'error', 'value': value},
                       {'node': self.state['node'], 'result': 'ok', 'value': value, 'unknown': True}]:
            with mock.patch.object(broker, 'run', return_value=json.dumps(output)) as runner:
                with self.assertRaises(broker.MaintenanceError):
                    broker.snapshot(self.family)
                self.assertEqual(runner.call_count, 1)

    def test_process_failure_suppresses_secret_traceback(self):
        cause = subprocess.CalledProcessError(1, ['private-password'], stderr=b'private-password')
        def failed(*args, **kwargs):
            raise broker.MaintenanceError('private-password') from cause
        evidence = []
        with mock.patch.object(broker, 'run', side_effect=failed) as runner:
            with self.assertRaises(broker.MaintenanceError) as error:
                broker.snapshot(self.family, evidence=evidence)
            self.assertNotIn('private-password', ''.join(traceback.format_exception(type(error.exception), error.exception, None)))
            self.assertEqual(runner.call_count, 1)
        self.assertEqual(evidence[0]['stderr_base64'], 'cHJpdmF0ZS1wYXNzd29yZA==')
        self.assertIs(evidence[0]['failed'], True)
        self.family.check_outside.assert_called()

    def test_outside_drift_stops_queries_and_suppresses_exception_chain(self):
        self.family.check_outside.side_effect = broker.MaintenanceError('private-password')
        with self.assertRaises(broker.MaintenanceError) as error:
            self.snapshot()
        self.assertEqual(len(self.calls), 1)
        self.assertNotIn('private-password', ''.join(traceback.format_exception(type(error.exception), error.exception, None)))

    def test_readiness_alarm_failures_stop_without_mutation(self):
        for name, output in (('check_running', {'message': 'not booted'}),
                             ('check_local_alarms', {'result': 'error'}),
                             ('status', {'alarms': ['disk'], 'is_under_maintenance': False})):
            def answer(argv, **kwargs):
                return json.dumps(output) if name in argv else self.native(argv, **kwargs)
            with self.subTest(command=name), mock.patch.object(broker, 'run', side_effect=answer):
                with self.assertRaises(broker.MaintenanceError):
                    broker.snapshot(self.family)
            self.family.compose.assert_not_called()

    def test_subprocess_boundary_uses_common_without_shell(self):
        def process(argv, **kwargs):
            self.assertTrue(kwargs['check'])
            self.assertNotIn('shell', kwargs)
            self.assertIsNone(kwargs['env'])
            return subprocess.CompletedProcess(argv, 0, self.native(argv, timeout=kwargs['timeout']).encode(), b'')
        with mock.patch('common.subprocess.run', side_effect=process):
            result = broker.snapshot(self.family)
        self.assertTrue(result['raw'])

    def test_deadline_invalid_bounds_and_container_replacement(self):
        for timeout in (True, 0, -1, 601, 1.5):
            with mock.patch.object(broker, 'run') as runner, self.assertRaises(broker.MaintenanceError):
                broker.snapshot(self.family, timeout=timeout)
            runner.assert_not_called()
        with mock.patch.object(broker.time, 'monotonic', side_effect=[0, 0, 2]):
            with self.assertRaises(broker.MaintenanceError):
                self.snapshot(timeout=1)
        changed = copy.deepcopy(self.container)
        changed['Id'] = 'b' * 64
        self.family.inspect.side_effect = [{'plane-mq': self.container}, {'plane-mq': changed}]
        with self.assertRaises(broker.MaintenanceError):
            self.snapshot()

    def test_same_container_restart_refused(self):
        changed = copy.deepcopy(self.container)
        changed['State']['StartedAt'] = '2026-10-12T01:00:00Z'
        self.family.inspect.side_effect = [{'plane-mq': self.container}, {'plane-mq': changed}]
        with self.assertRaises(broker.MaintenanceError):
            self.snapshot()


class ComparisonTests(unittest.TestCase):
    def test_only_unordered_collections_not_nested_parameter_arrays(self):
        before, after = fixture(), fixture()
        for key in ('vhosts', 'queues', 'bindings', 'permissions', 'topic_permissions', 'policies', 'operator_policies'):
            after[key].reverse()
        after['users'][0]['tags'].reverse()
        after['definitions']['vhosts'].reverse()
        self.assertTrue(broker.preserved(before, after)['preserved'])
        self.assertEqual(before, fixture())
        before['definitions']['parameters'] = [{'vhost': '/', 'component': 'custom', 'name': 'order', 'value': [1, 2]}]
        after = copy.deepcopy(before)
        after['definitions']['parameters'][0]['value'].reverse()
        with self.assertRaises(broker.MaintenanceError):
            broker.preserved(before, after)

    def test_exact_auth_cookie_node_topology_queue_protections(self):
        cases = [('cookie_hash', None, 'YWJjZGVmZ2hpamtsbW5vcQ=='), ('node', None, 'other@plane-mq'),
                 ('permissions', 'write', 'none'), ('topic_permissions', 'read', 'none'),
                 ('queues', 'consumers', 1), ('queues', 'messages_persistent', 1),
                 ('queues', 'durable', False), ('queues', 'type', 'quorum'),
                 ('queues', 'name', 'lost'), ('queues', 'arguments', [['ttl', 'long', 10]]),
                 ('bindings', 'routing_key', 'lost'), ('policies', 'priority', 9),
                 ('exchanges', 'internal', True), ('exchanges', 'type', 'fanout'),
                 ('operator_policies', 'definition', '{"max-length":99}')]
        for category, field, value in cases:
            with self.subTest(category=category, field=field):
                before, after = fixture(), fixture()
                if field:
                    after[category][0][field] = value
                else:
                    after[category] = value
                with self.assertRaises(broker.MaintenanceError):
                    broker.preserved(before, after)
        for field in ('password_hash', 'hashing_algorithm', 'limits'):
            before, after = fixture(), fixture()
            after['definitions']['users'][0][field] = {'max-connections': 1} if field == 'limits' else 'changed'
            with self.assertRaises(broker.MaintenanceError):
                broker.preserved(before, after)

    def test_counts_missing_unknown_bool_float_negative_and_duplicates(self):
        for value in (True, False, '0', -1, 0.0, None):
            before = fixture()
            before['queues'][0]['messages_ready'] = value
            with self.subTest(value=value), self.assertRaises(broker.MaintenanceError):
                broker.preserved(before, copy.deepcopy(before))
        for category in ('vhosts', 'users', 'queues', 'flags', 'bindings'):
            before = fixture()
            before[category].append(copy.deepcopy(before[category][0]))
            with self.subTest(category=category), self.assertRaises(broker.MaintenanceError):
                broker.preserved(before, before)
        for edit in ('missing', 'extra', 'unknown'):
            before = fixture()
            if edit == 'missing':
                del before['queues'][0]['messages']
            elif edit == 'extra':
                before['queues'][0]['invented'] = 0
            else:
                before['erlang_version'] = 'unknown'
            with self.assertRaises(broker.MaintenanceError):
                broker.preserved(before, before)
        for arguments in (['unknown'], [['key', 'long']], [['key', 'long', 1], ['key', 'long', 2]]):
            before = fixture()
            before['queues'][0]['arguments'] = arguments
            with self.assertRaises(broker.MaintenanceError):
                broker.preserved(before, before)

    def test_explicit_versions_and_exact_named_flag_changes(self):
        for target in ('4.2.9', '4.3.6'):
            before, after = fixture(), fixture()
            after['rabbitmq_version'] = target
            for key in ('rabbit_version', 'rabbitmq_version'):
                after['definitions'][key] = target
            after['erlang_version'] = 'Erlang/OTP 27 [erts-15.2.7] [source] [64-bit]'
            after['flags'][0]['state'] = 'disabled'
            versions = {key: (before[key], after[key]) for key in ('rabbitmq_version', 'erlang_version')}
            flags = {before['flags'][0]['name']: (before['flags'][0], after['flags'][0])}
            with self.assertRaises(broker.MaintenanceError):
                broker.preserved(before, after, versions=versions)
            self.assertTrue(broker.preserved(before, after, versions=versions, flags=flags)['preserved'])
            with self.assertRaises(broker.MaintenanceError):
                broker.preserved(before, after, versions={**versions, 'cookie_hash': ('old', 'new')}, flags=flags)
            after['definitions']['vhosts'][0]['metadata']['invented'] = True
            with self.assertRaises(broker.MaintenanceError):
                broker.preserved(before, after, versions=versions, flags=flags)

    def test_named_added_deleted_flags_no_broad_allowance(self):
        before, after = fixture(), fixture()
        row = {**before['flags'][0], 'name': 'new_flag'}
        after['flags'].append(row)
        self.assertTrue(broker.preserved(before, after, flags={'new_flag': (None, row)})['preserved'])
        self.assertTrue(broker.preserved(after, before, flags={'new_flag': (row, None)})['preserved'])
        for allowance in ({'new_flag': (None, {**row, 'state': 'disabled'})}, {'missing': (None, None)}):
            with self.assertRaises(broker.MaintenanceError):
                broker.preserved(before, after, flags=allowance)

    def test_valid_message_byte_drift_and_invalid_allowance_types(self):
        before, after = fixture(), fixture()
        after['queues'][0].update(messages=1, messages_ready=1, messages_persistent=1,
                                  message_bytes=4, message_bytes_ready=4)
        with self.assertRaises(broker.MaintenanceError):
            broker.preserved(before, after)
        for kwargs in ({'versions': []}, {'flags': []}, {'vendor': []}):
            with self.assertRaises(broker.MaintenanceError):
                broker.preserved(before, before, **kwargs)

    def test_only_documented_policy_json_representation(self):
        before, after = fixture(), fixture()
        after['policies'][0]['definition'] = {'max-length': 100}
        with self.assertRaises(broker.MaintenanceError):
            broker.preserved(before, after)
        self.assertTrue(broker.preserved(before, after, representations=['policy-definition-json'])['preserved'])
        after['policies'][0]['definition']['max-length'] = True
        with self.assertRaises(broker.MaintenanceError):
            broker.preserved(before, after, representations=['policy-definition-json'])
        with self.assertRaises(broker.MaintenanceError):
            broker.preserved(before, before, representations=['drop-topology'])

    def test_exact_receipt_vendor_changes_with_named_vhosts(self):
        before, after = fixture(), fixture()
        after['rabbitmq_version'] = '4.2.9'
        for key in ('rabbit_version', 'rabbitmq_version'):
            after['definitions'][key] = '4.2.9'
        for row in after['definitions']['vhosts']:
            row.update(limits={}, metadata={'default_queue_type': 'classic'})
        after['definitions']['global_parameters'].append({'name': 'cluster_tags', 'value': []})
        versions = {'rabbitmq_version': ('3.13.6', '4.2.9')}
        vendor = {'empty-vhost-limits': ['plane', '/'], 'explicit-classic-default': ['plane', '/'],
                  'empty-cluster-tags': True}
        with self.assertRaises(broker.MaintenanceError):
            broker.preserved(before, after, versions=versions)
        self.assertTrue(broker.preserved(before, after, versions=versions, vendor=vendor)['preserved'])
        for change in ('tags', 'limits', 'type', 'unknown', 'scope', 'hop', 'default', 'nonempty-old'):
            old, new, rules = copy.deepcopy(before), copy.deepcopy(after), copy.deepcopy(vendor)
            if change == 'tags':
                new['definitions']['global_parameters'][0]['value'] = {'region': 'ca'}
            elif change == 'limits':
                new['definitions']['vhosts'][0]['limits'] = {'max-queues': 1}
            elif change == 'type':
                new['definitions']['vhosts'][0]['metadata']['default_queue_type'] = 'quorum'
            elif change == 'unknown':
                new['definitions']['vhosts'][0]['metadata']['anything'] = True
            elif change == 'scope':
                rules['empty-vhost-limits'] = ['plane']
            elif change == 'hop':
                new['rabbitmq_version'] = '4.3.6'
                for key in ('rabbit_version', 'rabbitmq_version'):
                    new['definitions'][key] = '4.3.6'
            elif change == 'default':
                old['default_queue_type'] = new['default_queue_type'] = 'quorum'
            else:
                old['definitions']['global_parameters'] = [{'name': 'cluster_tags', 'value': {'region': 'ca'}}]
            with self.subTest(change=change), self.assertRaises(broker.MaintenanceError):
                broker.preserved(old, new, versions=versions, vendor=rules)


if __name__ == '__main__':
    unittest.main()
