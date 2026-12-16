"""Native policy probes are isolated, credential-private and strictly denied."""

import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts/maintenance'))
sys.path.insert(0, str(ROOT / 'stacks/plane/maintenance/runtime'))
spec = importlib.util.spec_from_file_location('plane_storage_policy', ROOT / 'stacks/plane/maintenance/runtime/storage_policy.py')
P = importlib.util.module_from_spec(spec)
spec.loader.exec_module(P)
from common import MaintenanceError

IMAGE = 'sha256:' + 'a' * 64


class PolicyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.family = mock.Mock(folder=Path(self.temp.name), project='ops-board-rehearsal-policy')
        self.family.inspect.return_value = {'plane-minio': {'State': {'Running': True}}}
        self.config = {'services': {n: {'image': IMAGE, 'environment': {'AWS_SECRET_ACCESS_KEY': 'private',
                       'AWS_ACCESS_KEY_ID': 'existing', 'DATABASE_URL': 'excluded'}} for n in P.BACKENDS}}
        self.family.config.return_value = self.config
        self.result = {'no_probe_objects_created': True, 'results': [
            {'case': k, 'status': status, 'code': code} for k, status, code in [
                ('signature', 403, 'SignatureDoesNotMatch'), ('mime', 403, 'AccessDenied'),
                ('oversize', 400, 'EntityTooLarge'), ('empty', 400, 'EntityTooSmall'), ('key', 403, 'AccessDenied')]]}

    def test_only_s3_credentials_pass_privately_to_no_mount_owned_client(self):
        def execute(args, **kwargs):
            self.assertNotIn('private', args)
            self.assertNotIn('--env', args)
            self.assertNotIn('--mount', args)
            self.assertIn('--read-only', args)
            self.assertEqual(args[args.index('--network') + 1], self.family.project + '_recovery')
            self.assertEqual(json.load(kwargs['input_file']), {'AWS_SECRET_ACCESS_KEY': 'private', 'AWS_ACCESS_KEY_ID': 'existing'})
            return json.dumps(self.result)
        with mock.patch.object(P, 'docker_json', return_value=[{'Id': IMAGE, 'Config': {}}]), \
                mock.patch.object(P, 'run', side_effect=execute):
            self.assertEqual(P.verify(self.family), self.result)
        self.assertEqual((self.family.folder / 'native-invalid-storage-policies.json').stat().st_mode & 0o777, 0o600)

    def test_success_wrong_error_or_unexpected_object_is_not_a_denial(self):
        with mock.patch.object(P, 'docker_json', return_value=[{'Id': IMAGE, 'Config': {}}]):
            for mutate in [lambda r: r.update(no_probe_objects_created=False),
                           lambda r: r['results'][0].update(status=204),
                           lambda r: r['results'][0].update(code='wrong')]:
                result = json.loads(json.dumps(self.result))
                mutate(result)
                with mock.patch.object(P, 'run', return_value=json.dumps(result)), self.assertRaises(MaintenanceError):
                    P.verify(self.family)

    def test_cleanup_and_outside_fence_always_run_after_failed_client(self):
        with mock.patch.object(P, 'docker_json', return_value=[{'Id': IMAGE, 'Config': {}}]), \
                mock.patch.object(P, 'run', side_effect=MaintenanceError('failed')), self.assertRaises(MaintenanceError):
            P.verify(self.family)
        self.assertEqual(self.family.inspect.call_count, 2)
        self.family.check_outside.assert_called_once()


if __name__ == '__main__':
    unittest.main()
