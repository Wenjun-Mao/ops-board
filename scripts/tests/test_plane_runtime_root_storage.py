"""Daemon-free Root storage transport, phase and ownership boundaries."""

import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'scripts/maintenance'), str(ROOT / 'stacks/plane/maintenance/runtime')]
from common import MaintenanceError
import root_storage as S

IMAGE = 'sha256:' + 'a' * 64


class RootStorageTests(unittest.TestCase):
    def setUp(self):
        self.private = tempfile.TemporaryDirectory()
        self.addCleanup(self.private.cleanup)
        self.guard = mock.Mock(spec=S.RootFamily)
        self.env = {'AWS_ACCESS_KEY_ID': 'existing-key', 'AWS_SECRET_ACCESS_KEY': 'private-password',
            'AWS_S3_ENDPOINT_URL': 'http://plane-minio:9000', 'AWS_S3_BUCKET_NAME': 'uploads',
            'DATABASE_URL': 'excluded-secret', 'AWS_REGION': ''}
        self.values = {n: {'Image': IMAGE, 'State': {'Running': True},
            'Config': {'Env': [k + '=' + v for k, v in self.env.items()], 'Hostname': n},
            'NetworkSettings': {'Networks': {'ops-board_plane': {'Aliases': [n], 'IPAddress': '172.19.0.4'}}}}
            for n in ['api', 'worker', 'beat-worker', 'migrator', 'plane-minio']}
        self.guard.inspect.side_effect = lambda **kw: copy.deepcopy(self.values)
        self.reader = S.RootStorageReadback(self.guard, Path(self.private.name))
        self.commands, self.payloads, self.helpers = [], [], {}
        self.failure, self.corrupt = False, None
        self.addCleanup(mock.patch.stopall)
        mock.patch.object(S, 'docker_json', side_effect=self.docker).start()
        mock.patch.object(S, 'run', side_effect=self.fake_run).start()
        self.held = mock.patch.object(S, 'held').start()

    def docker(self, *args, **kw):
        if args[:2] == ('image', 'inspect'):
            image = args[2]
            return [{'Id': image, 'Os': 'linux', 'Architecture': 'amd64',
                'Config': {'Volumes': {'/data': {}} if image == S.M.SILO_IMAGE else None}}]
        if args[0] == 'inspect':
            return list(self.helpers.values())
        self.fail(str(args))

    def fake_run(self, command, **kwargs):
        self.commands.append(command)
        if command[:2] == ['docker', 'run']:
            self.payloads.append(kwargs['input_file'].read())
            if self.failure:
                name = command[command.index('--name') + 1]
                image = command[command.index('--entrypoint') + 2]
                row = {'Id': 'b' * 64, 'Name': '/' + name, 'Image': image,
                    'Config': {'Labels': {S.LABEL: 'ops-board'}}, 'Mounts': [{'Type': 'tmpfs'}],
                    'NetworkSettings': {'Networks': {'ops-board_plane': {}}}}
                if self.corrupt:
                    self.corrupt(row)
                self.helpers[name] = row
                raise MaintenanceError('private-password') from subprocess.TimeoutExpired(command, 120)
            return '{"passed":true}'
        if command[:2] == ['docker', 'ps']:
            return '\n'.join(r['Id'] for r in self.helpers.values())
        if command[:3] == ['docker', 'rm', '--force']:
            self.helpers.clear()
            return ''
        self.fail(str(command))

    def test_provider_only_stdin_no_secret_argv_or_actor_mounts(self):
        self.assertEqual(self.reader.python('read-only script'), {'passed': True})
        command = self.commands[0]
        for secret in self.env.values():
            if secret and secret not in {'uploads', 'http://plane-minio:9000'}:
                self.assertNotIn(secret, ' '.join(command))
        self.assertEqual(command[command.index('--network') + 1], 'ops-board_plane')
        self.assertEqual(command[command.index('--pull') + 1], 'never')
        for option in ['--read-only', '--cap-drop', '--rm', '-i']:
            self.assertIn(option, command)
        for forbidden in ['--mount', '--volume', '--env', '--env-file', '--privileged', '-p']:
            self.assertNotIn(forbidden, command)
        env = json.loads(self.payloads[0])
        self.assertEqual(env['AWS_SECRET_ACCESS_KEY'], 'private-password')
        self.assertNotIn('DATABASE_URL', env)
        self.guard.check_outside.assert_called()

    def test_mcli_inherited_data_volume_uses_tmpfs_and_root_account_stdin(self):
        self.reader._mcli(['admin', 'user', 'svcacct', 'list', S.M.ALIAS], root_accounts=True)
        command = self.commands[0]
        self.assertNotIn('existing-key', ' '.join(command))
        self.assertNotIn('private-password', ' '.join(command))
        paths = [command[i + 1].split(':')[0] for i, arg in enumerate(command) if arg == '--tmpfs']
        self.assertEqual(paths, ['/data', '/tmp'])
        config, account = self.payloads[0].splitlines()
        self.assertEqual(json.loads(config)['aliases'][S.M.ALIAS]['secretKey'], 'private-password')
        self.assertEqual(S.base64.b64decode(account), b'existing-key')

    def test_phase_is_explicit_and_held_reader_never_requires_running_writers(self):
        self.reader._state()
        self.guard.inspect.assert_called_with(complete=True)
        reader = S.RootStorageReadback(self.guard, Path(self.private.name), phase='held')
        reader._state()
        self.guard.inspect.assert_called_with(complete=False)
        self.held.assert_called_once()
        for value in [None, True, 'prestart']:
            with self.assertRaises(MaintenanceError):
                S.RootStorageReadback(self.guard, Path(self.private.name), phase=value)
        with self.assertRaises(MaintenanceError):
            S.RootStorageReadback(object(), Path(self.private.name))

    def test_foreign_endpoint_network_or_session_provider_refuses_before_helper(self):
        for change in [lambda: self.values['api']['Config']['Env'].append('AWS_S3_ENDPOINT_URL=http://external:9000'),
                       lambda: self.values['api']['Config']['Env'].append('AWS_SESSION_TOKEN=foreign'),
                       lambda: self.values['api']['NetworkSettings']['Networks'].update(foreign={}),
                       lambda: self.values['plane-minio']['NetworkSettings']['Networks'].clear()]:
            saved = copy.deepcopy(self.values)
            change()
            with self.assertRaises(MaintenanceError):
                self.reader.python('not run')
            self.assertFalse(self.commands)
            self.values = saved

    def test_failed_helper_cleanup_is_exact_and_secret_safe(self):
        self.failure = True
        with self.assertRaises(MaintenanceError) as caught:
            self.reader.python('read-only script')
        self.assertNotIn('private-password', str(caught.exception))
        self.assertFalse(self.helpers)
        self.assertTrue(any(c[:3] == ['docker', 'rm', '--force'] for c in self.commands))
        self.guard.check_outside.assert_called()

    def test_cleanup_never_removes_foreign_or_data_mounted_helper(self):
        for corrupt in [lambda r: r.update(Image='foreign'),
                        lambda r: r['Config']['Labels'].clear(),
                        lambda r: r['NetworkSettings']['Networks'].update(foreign={}),
                        lambda r: r.update(Mounts=[{'Type': 'volume'}])]:
            self.helpers.clear();self.commands.clear()
            self.failure, self.corrupt = True, corrupt
            with self.assertRaises(MaintenanceError):
                self.reader.python('read-only script')
            self.assertFalse(any(c[:3] == ['docker', 'rm', '--force'] for c in self.commands))
            self.guard.check_outside.assert_called()

    def test_negative_probe_requires_exact_denials_and_unchanged_inventory(self):
        expected = [('signature', 403, 'SignatureDoesNotMatch'), ('mime', 403, 'AccessDenied'),
            ('oversize', 400, 'EntityTooLarge'), ('empty', 400, 'EntityTooSmall'), ('key', 403, 'AccessDenied')]
        result = {'no_probe_objects_created': True, 'results': [dict(case=c, status=s, code=k) for c, s, k in expected]}
        with mock.patch.object(self.reader, 'inventory', side_effect=[{'objects': []}, {'objects': []}]), \
             mock.patch.object(self.reader, 'python', return_value=result):
            self.assertEqual(self.reader.denied_policies(), result)
        with mock.patch.object(self.reader, 'inventory', side_effect=[{'objects': []}, {'objects': ['unexpected']}]), \
             mock.patch.object(self.reader, 'python', return_value=result):
            with self.assertRaises(MaintenanceError):
                self.reader.denied_policies()

    def test_empty_native_service_account_stream_means_no_accounts(self):
        config = {'status': 'success', 'value': S.base64.b64encode(b'api requests_max=0\n').decode()}
        listing = {'status': 'success', 'policy': 'readonly', 'isGroup': False, 'policyInfo': {}}
        with mock.patch.object(self.reader, '_mcli', side_effect=[
            '', '{"status":"success"}', json.dumps(listing), json.dumps(config), json.dumps(listing), ' \n']):
            result = self.reader.iam()
        self.assertEqual(result['root_service_accounts'], [])
        self.assertEqual(result['policy_bodies']['readonly'], listing)


if __name__ == '__main__':
    unittest.main()
