"""Daemon-free process-boundary tests for private, owned mcli IAM reads."""

import base64
import copy
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts/maintenance'))
sys.path.insert(0, str(ROOT / 'stacks/plane/maintenance/runtime'))
spec = importlib.util.spec_from_file_location('plane_storage_admin', ROOT / 'stacks/plane/maintenance/runtime/storage_admin.py')
S = importlib.util.module_from_spec(spec)
spec.loader.exec_module(S)
from common import MaintenanceError


class AdminTests(unittest.TestCase):
    def setUp(self):
        self.family = mock.Mock(spec=S.Family)
        self.family.project = 'ops-board-rehearsal-iam'
        self.env = {'AWS_S3_ENDPOINT_URL': 'http://plane-minio:9000',
                    'AWS_ACCESS_KEY_ID': 'existing', 'AWS_SECRET_ACCESS_KEY': 'private',
                    'DATABASE_URL': 'must-not-pass', 'AWS_REGION': ''}
        self.config = {'services': {'api': {'environment': self.env}}}
        self.storage = {'State': {'Running': True}, 'Config': {'Hostname': 'owned-storage'},
                        'NetworkSettings': {'Networks': {self.family.project + '_recovery': {
                            'Aliases': ['plane-minio'], 'IPAddress': '172.16.243.4'}}}}
        self.family.config.return_value = self.config
        self.family.inspect.return_value = {'plane-minio': self.storage}
        self.image = {'Id': S.SILO_IMAGE, 'Architecture': 'amd64', 'Os': 'linux',
                      'Config': {'Volumes': {'/data': {}}}}
        self.responses = {'user': '', 'group': '{\n "status": "success"\n}\n',
                          'policy': json.dumps({'status': 'success', 'policy': 'readonly',
                                                'policyInfo': {}, 'isGroup': False}, indent=1)}
        self.commands, self.events = [], []
        self.helpers = {}
        self.failure = None
        self.remove_failure = False
        self.family.inspect.side_effect = lambda: self.events.append('family') or {'plane-minio': self.storage}
        self.family.check_outside.side_effect = lambda: self.events.append('outside')
        self.process = mock.patch('common.subprocess.run', side_effect=self.execute).start()
        self.addCleanup(mock.patch.stopall)

    def execute(self, args, **kwargs):
        captured = dict(kwargs)
        if kwargs.get('env') is not None:
            captured['env'] = dict(kwargs['env'])
        if kwargs.get('stdin') is not None:
            captured['provider'] = json.load(kwargs['stdin'])
        self.commands.append((args, captured))
        self.assertGreater(kwargs['timeout'], 0)
        self.assertLessEqual(kwargs['timeout'], 120)
        self.assertTrue(kwargs['check'])
        self.assertEqual(args[0], 'docker')
        if args[1:3] == ['image', 'inspect']:
            self.assertEqual(args[3:], [S.SILO_IMAGE])
            return subprocess.CompletedProcess(args, 0, json.dumps([self.image]).encode())
        if args[1] == 'run':
            name = args[args.index('--name') + 1]
            identifier = 'b' * 64
            self.helpers[name] = {'Id': identifier, 'Name': '/' + name, 'Image': S.SILO_IMAGE,
                                  'Config': {'Labels': {S.LABEL: self.family.project}},
                                  'Mounts': [{'Type': 'tmpfs', 'Destination': '/data'}],
                                  'NetworkSettings': {'Networks': {self.family.project + '_recovery': {}}}}
            self.events.append('run')
            if self.failure:
                raise self.failure(args)
            del self.helpers[name]  # --rm on a successful foreground process.
            kind = args[-3]
            return subprocess.CompletedProcess(args, 0, self.responses[kind].encode())
        if args[1] == 'ps':
            return subprocess.CompletedProcess(args, 0, ('\n'.join(h['Id'] for h in self.helpers.values())).encode())
        if args[1] == 'inspect':
            return subprocess.CompletedProcess(args, 0, json.dumps(list(self.helpers.values())).encode())
        if args[1:3] == ['rm', '--force']:
            self.events.append('remove')
            if self.remove_failure:
                raise subprocess.CalledProcessError(1, args, stderr=b'private')
            self.helpers.clear()
            return subprocess.CompletedProcess(args, 0, b'')
        self.fail('Unexpected process operation: ' + repr(args))

    def inventory(self):
        return S.inspect_iam(self.family, S.SILO_IMAGE)

    def run_commands(self):
        return [(a, k) for a, k in self.commands if a[1] == 'run']

    def test_exact_read_methods_private_environment_and_no_actor_data_mounts(self):
        with mock.patch.dict(os.environ, {'MC_HOST_unowned': 'danger', 'MC_CONFIG_ENV_FILE': '/private',
                                         'MCLI_DEBUG': '1', 'DOCKER_HOST': 'unix:///owned/docker.sock'}):
            result = self.inventory()
        self.assertEqual(result['users'], [])
        self.assertEqual(result['groups'], [{'status': 'success'}])
        calls = self.run_commands()
        self.assertEqual([a[-4:] for a, _ in calls], [
            ['admin', kind, 'list', S.ALIAS] for kind in ['user', 'group', 'policy']])
        for args, kwargs in calls:
            self.assertIn('--rm', args)
            self.assertIn('--read-only', args)
            self.assertEqual(args[args.index('--pull') + 1], 'never')
            self.assertEqual(args[args.index('--network') + 1], self.family.project + '_recovery')
            self.assertEqual(args[args.index('--entrypoint') + 1], '/bin/sh')
            self.assertIn(S.SILO_IMAGE, args)
            self.assertIn(S.CONFIG_WRITER, args)
            self.assertIn('-i', args)
            self.assertNotIn('--env', args)
            self.assertEqual(kwargs['provider'], {'version': '10', 'aliases': {S.ALIAS: {
                'url': 'http://plane-minio:9000', 'accessKey': 'existing',
                'secretKey': 'private', 'api': 'S3v4', 'path': 'auto'}}})
            self.assertEqual(kwargs['env']['DOCKER_HOST'], 'unix:///owned/docker.sock')
            for key in ['MC_HOST_unowned', 'MC_CONFIG_ENV_FILE', 'MCLI_DEBUG', 'DATABASE_URL']:
                self.assertNotIn(key, kwargs['env'])
            for secret in ['existing', 'private', 'must-not-pass']:
                self.assertNotIn(secret, ' '.join(args))
            for forbidden in ['--mount', '--volume', '-v', '--volumes-from', '--env-file', '--privileged', '-p']:
                self.assertNotIn(forbidden, args)
            paths = [args[i + 1].split(':')[0] for i, v in enumerate(args) if v == '--tmpfs']
            self.assertEqual(paths, ['/data', '/tmp'])
        self.assertEqual(self.events[-2:], ['family', 'outside'])
        self.assertEqual(self.family.inspect.call_count, 5)

    def test_exact_json_credentials_with_reserved_characters_and_unicode(self):
        self.env['AWS_ACCESS_KEY_ID'] = 'user:@/ %\u00e9'
        self.env['AWS_SECRET_ACCESS_KEY'] = 'secret:?#@/%+\u96ea'
        self.inventory()
        for args, kwargs in self.run_commands():
            alias = kwargs['provider']['aliases'][S.ALIAS]
            self.assertEqual(alias['accessKey'], self.env['AWS_ACCESS_KEY_ID'])
            self.assertEqual(alias['secretKey'], self.env['AWS_SECRET_ACCESS_KEY'])
            self.assertNotIn(self.env['AWS_SECRET_ACCESS_KEY'], ' '.join(args))
            self.assertFalse(any(k.startswith(('MC_', 'MCLI_')) for k in kwargs['env']))

    def test_preserves_multiline_records_status_and_timestamp_fields_exactly(self):
        users = [{'status': 'success', 'accessKey': name, 'userStatus': 'enabled',
                  'memberOf': [{'name': 'readers', 'policies': ['readonly']}],
                  'time': '2026-10-12T00:00:00Z', 'lastUpdated': 'unchanged'} for name in ['first', 'second']]
        self.responses['user'] = '\n'.join(json.dumps(v, indent=2) for v in users)
        self.assertEqual(self.inventory()['users'], users)
        changed = copy.deepcopy(users)
        changed[0]['time'] = 'different'
        self.assertNotEqual(S._records(self.responses['user'], 'users'), changed)

    def test_empty_users_and_policies_are_valid_but_group_requires_success_record(self):
        self.assertEqual(S._records(' \n\t', 'users'), [])
        self.assertEqual(S._records('', 'policies'), [])
        self.assertEqual(S._records('{"status":"success","groups":[]}', 'groups'),
                         [{'status': 'success', 'groups': []}])
        with self.assertRaises(MaintenanceError):
            S._records('', 'groups')

    def test_explicit_configuration_export_is_private_and_read_only(self):
        raw = {'status': 'success', 'value': base64.b64encode(
            b'identity_openid config_url="" client_secret="private"\n').decode()}
        self.responses['config'] = json.dumps(raw)
        result = S.inspect_iam(self.family, S.SILO_IMAGE, configuration=True)
        self.assertEqual(result['configuration'], raw)
        args, kwargs = self.run_commands()[-1]
        self.assertEqual(args[-4:], ['admin', 'config', 'export', S.ALIAS])
        self.assertNotIn('private', ' '.join(args))
        self.assertFalse(any(k.startswith(('MC_', 'MCLI_')) for k in kwargs['env']))
        for value in [1, 'yes', None]:
            with self.assertRaises(MaintenanceError):
                S.inspect_iam(self.family, S.SILO_IMAGE, configuration=value)

    def test_configuration_export_requires_exact_native_shape_and_valid_bytes(self):
        for raw in [{'status': 'success', 'value': 'not-base64'},
                    {'status': 'success', 'value': ''},
                    {'status': 'success', 'value': '/w=='},
                    {'status': 'error', 'value': 'YQ=='},
                    {'status': 'success', 'value': 'YQ==', 'unknown': True}]:
            self.responses['config'] = json.dumps(raw)
            with self.subTest(raw=raw), self.assertRaises(MaintenanceError):
                S.inspect_iam(self.family, S.SILO_IMAGE, configuration=True)
            self.assertFalse(self.helpers)

    def test_listing_comparison_allows_only_identity_order_not_field_changes(self):
        old = {'users': [], 'groups': [{'status': 'success'}], 'policies': [
            {'policy': 'readwrite', 'status': 'success', 'time': 'unchanged'},
            {'policy': 'readonly', 'status': 'success'}]}
        new = copy.deepcopy(old)
        new['policies'].reverse()
        self.assertTrue(S.match_listings(old, new)['iam_listing_fields_exact_by_identity'])
        for change in [lambda v: v['policies'][1].update(time='changed'),
                       lambda v: v['policies'][0].update(status='error'),
                       lambda v: v['policies'].append(v['policies'][0]),
                       lambda v: v['groups'][0].update(groups=[]),
                       lambda v: v.pop('users')]:
            value = copy.deepcopy(new)
            change(value)
            with self.assertRaises(MaintenanceError):
                S.match_listings(old, value)

    def test_rejects_invalid_error_mixed_duplicate_and_nonfinite_json(self):
        invalid = ['not-json-private', '[]', 'null', '{"status":"error","error":"private"}',
                   '{"status":"success","error":null}', '{"accessKey":"one","userStatus":"enabled"}',
                   '{"status":"success","accessKey":"one"}',
                   '{"status":"success","accessKey":"one","userStatus":"unknown"}',
                   '{"status":"error","status":"success"}',
                   '{"status":"success","time":NaN}',
                   '{"status":"success"} trailing-private']
        for output in invalid:
            with self.subTest(output=output), self.assertRaises(MaintenanceError) as caught:
                S._records(output, 'users')
            self.assertNotIn('private', str(caught.exception))
        for output in ['{"status":"success","groups":null}', '{"status":"success","groups":[1]}',
                       '{"status":"success"}\n{"status":"success"}',
                       '{"status":"success","groupName":"readers"}',
                       '{"status":"success","accessKey":"one","userStatus":"enabled"}']:
            with self.subTest(output=output), self.assertRaises(MaintenanceError):
                S._records(output, 'groups')
        with self.assertRaises(MaintenanceError):
            S._records('{"status":"success"}', 'policies')
        with self.assertRaises(MaintenanceError):
            S._records('{"status":"success","accessKey":"one","userStatus":"enabled","secretKey":"private"}', 'users')

    def test_invalid_readback_still_cleans_and_checks_fences(self):
        self.responses['user'] = '{"status":"error","error":"private"}'
        with self.assertRaises(MaintenanceError) as caught:
            self.inventory()
        self.assertNotIn('private', str(caught.exception))
        self.assertEqual(len(self.run_commands()), 1)
        self.assertFalse(self.helpers)
        self.assertEqual(self.events[-2:], ['family', 'outside'])

    def test_process_failure_and_timeout_remove_helper_before_final_fences(self):
        for failure in [lambda a: subprocess.CalledProcessError(1, a, output=b'private', stderr=b'private'),
                        lambda a: subprocess.TimeoutExpired(a, 120, output=b'private', stderr=b'private')]:
            with self.subTest(failure=failure):
                self.failure = failure
                with self.assertRaises(MaintenanceError) as caught:
                    self.inventory()
                self.assertNotIn('private', str(caught.exception))
                self.assertTrue(caught.exception.__suppress_context__)
                self.assertFalse(self.helpers)
                self.assertEqual(self.events[-3:], ['remove', 'family', 'outside'])

    def test_cleanup_failure_does_not_skip_final_fences(self):
        self.failure = lambda a: subprocess.TimeoutExpired(a, 120)
        self.remove_failure = True
        with self.assertRaises(MaintenanceError):
            self.inventory()
        self.assertEqual(self.events[-3:], ['remove', 'family', 'outside'])

    def test_cleanup_refuses_foreign_helper_or_any_disk_mount(self):
        for change in [lambda h: h.update(Image='wrong'),
                       lambda h: h['Config']['Labels'].clear(),
                       lambda h: h['NetworkSettings']['Networks'].update(foreign={}),
                       lambda h: h.update(Mounts=[{'Type': 'volume', 'Name': 'actor-data'}])]:
            self.helpers.clear()
            self.commands.clear()
            self.failure = lambda a: subprocess.TimeoutExpired(a, 120)
            original = self.execute
            def corrupt(args, **kwargs):
                if args[1] == 'inspect':
                    change(next(iter(self.helpers.values())))
                return original(args, **kwargs)
            self.process.side_effect = corrupt
            with self.subTest(change=change), self.assertRaises(MaintenanceError):
                self.inventory()
            self.assertFalse(any(a[1] == 'rm' for a, _ in self.commands))
            self.assertEqual(self.events[-2:], ['family', 'outside'])
        self.process.side_effect = self.execute

    def test_refuses_unfrozen_image_tags_ids_and_platform_before_run(self):
        for identifier in ['pgsty/silo:latest', 'sha256:' + 'a' * 64, 'sha256:bad', None]:
            with self.subTest(identifier=identifier), self.assertRaises(MaintenanceError):
                S.inspect_iam(self.family, identifier)
        self.process.assert_not_called()
        for field, value in [('Id', 'wrong'), ('Architecture', 'arm64'), ('Os', 'windows')]:
            original = self.image[field]
            self.image[field] = value
            with self.subTest(field=field), self.assertRaises(MaintenanceError):
                self.inventory()
            self.image[field] = original
        self.assertFalse(self.run_commands())

    def test_refuses_missing_engine_unowned_family_or_project(self):
        with self.assertRaises(MaintenanceError):
            S.inspect_iam(object(), S.SILO_IMAGE)
        self.family.project = 'ops-board'
        with self.assertRaises(MaintenanceError):
            self.inventory()
        self.family.project = 'ops-board-rehearsal-iam'
        self.storage['State']['Running'] = False
        with self.assertRaises(MaintenanceError):
            self.inventory()
        self.process.assert_not_called()

    def test_endpoint_provider_validation_before_helper_process(self):
        for endpoint in ['http://outside:9000', 'http://127.0.0.1:9000', 'file:///data',
                         'http://u:p@plane-minio:9000', 'http://plane-minio:bad',
                         'http://plane-minio:0', 'http://plane-minio:65536',
                         'http://plane-minio:9000/path', 'http://plane-minio:9000?key=private',
                         'http://plane-minio:9000#', 'http://plane-minio:9000?',
                         'http://plane-minio:9000\n', '', None]:
            self.env['AWS_S3_ENDPOINT_URL'] = endpoint
            with self.subTest(endpoint=endpoint), self.assertRaises(MaintenanceError):
                self.inventory()
        self.process.assert_not_called()

    def test_missing_endpoint_hostname_never_matches_absent_network_metadata(self):
        self.storage['Config']['Hostname'] = None
        network = self.storage['NetworkSettings']['Networks'][self.family.project + '_recovery']
        network.pop('IPAddress')
        self.env['AWS_S3_ENDPOINT_URL'] = 'http://'
        with self.assertRaises(MaintenanceError):
            self.inventory()
        self.process.assert_not_called()

    def test_owned_storage_hostname_ip_https_and_environment_list_are_admitted(self):
        for endpoint in ['http://owned-storage:9000', 'http://172.16.243.4:9000/',
                         'https://plane-minio:9000']:
            self.env['AWS_S3_ENDPOINT_URL'] = endpoint
            self.config['services']['api']['environment'] = [k + '=' + str(v) for k, v in self.env.items()]
            self.inventory()

    def test_missing_credentials_and_session_tokens_are_refused_before_process(self):
        for key in ['AWS_ACCESS_KEY_ID', 'AWS_SECRET_ACCESS_KEY']:
            original = self.env[key]
            for value in ['', None, 'invalid\x00value']:
                self.env[key] = value
                with self.assertRaises(MaintenanceError):
                    self.inventory()
            self.env[key] = original
        self.env['AWS_SESSION_TOKEN'] = 'private'
        with self.assertRaises(MaintenanceError):
            self.inventory()
        self.process.assert_not_called()

    def test_all_image_default_volumes_are_covered_without_duplicate_tmp(self):
        self.image['Config']['Volumes'] = {'/data': {}, '/tmp': {}, '/cache': {}}
        self.inventory()
        args = self.run_commands()[0][0]
        self.assertEqual([args[i + 1].split(':')[0] for i, v in enumerate(args) if v == '--tmpfs'],
                         ['/cache', '/data', '/tmp'])
        for path in ['/', '/data:rw', '/data,foo', '/data/../actor', '/data//nested',
                     '/data\n', '/usr', '/proc/data']:
            self.image['Config']['Volumes'] = {path: {}}
            before = len(self.run_commands())
            with self.subTest(path=path), self.assertRaises(MaintenanceError):
                self.inventory()
            self.assertEqual(len(self.run_commands()), before)

    def test_final_outside_fence_runs_even_if_family_fence_fails(self):
        self.family.inspect.side_effect = MaintenanceError('Family refusal')
        with self.assertRaises(MaintenanceError):
            self.inventory()
        self.family.check_outside.assert_called_once()
        self.process.assert_not_called()


if __name__ == '__main__':
    unittest.main()
