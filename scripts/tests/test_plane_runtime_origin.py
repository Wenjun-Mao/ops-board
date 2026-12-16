"""Recovery origins separate browser storage without weakening app access."""

import importlib.util
from pathlib import Path
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts/maintenance'))
sys.path.insert(0, str(ROOT / 'stacks/plane/maintenance/runtime'))
spec = importlib.util.spec_from_file_location('plane_runtime_origin', ROOT / 'stacks/plane/maintenance/runtime/browser_origin.py')
O = importlib.util.module_from_spec(spec)
spec.loader.exec_module(O)
from common import MaintenanceError


class OriginTests(unittest.TestCase):
    def test_construction_never_starts_dependencies_jobs_or_migrator(self):
        family = mock.Mock(file=Path('/private/actor/compose.json'))
        state = {'Running': False, 'Status': 'exited', 'ExitCode': 0, 'OOMKilled': False}
        previous = {'migrator': {'Id': 'historical-job', 'State': state}}
        family.inspect.return_value = previous
        with mock.patch.object(O, 'run') as run:
            result = O.create_stopped_roles(family, previous, 'http://localhost:18084')
        args = run.call_args.args[0]
        self.assertEqual(args[-8:], ['up', '--no-start', '--no-deps', '--pull', 'never', 'api', 'worker', 'beat-worker'])
        self.assertNotIn('migrator', args)
        self.assertTrue(result['schema_job_untouched'])
        family.inspect.return_value = {'migrator': {'Id': 'changed', 'State': state}}
        with mock.patch.object(O, 'run'), self.assertRaises(MaintenanceError):
            O.create_stopped_roles(family, previous, 'http://localhost:18084')

    def test_only_exact_localhost_origin_and_two_named_fields_change(self):
        config = {'services': {n: {'image': 'frozen', 'environment': {
            'WEB_URL': 'http://localhost:18082', 'CORS_ALLOWED_ORIGINS': 'http://localhost:18082',
            'SECRET_KEY': 'preserved', 'DATABASE_URL': 'preserved'}} for n in O.BACKENDS}}
        new = O.configure(config, 'http://localhost:18084', roles={'api', 'worker', 'beat-worker'})
        for name in O.BACKENDS:
            self.assertEqual(new['services'][name]['image'], 'frozen')
            self.assertEqual(new['services'][name]['environment']['SECRET_KEY'], 'preserved')
            self.assertEqual(new['services'][name]['environment']['WEB_URL'],
                             'http://localhost:18082' if name == 'migrator' else 'http://localhost:18084')
        self.assertEqual(config['services']['api']['environment']['WEB_URL'], 'http://localhost:18082')
        config['services']['api']['environment']['CORS_ALLOWED_ORIGINS'] += ',http://another-host'
        with self.assertRaises(MaintenanceError):
            O.configure(config, 'http://localhost:18084')

    def test_foreign_host_credentials_and_nonreviewed_ports_refused(self):
        for origin in ['http://hp-15:18084', 'http://user@localhost:18084', 'http://localhost:18084/',
                       'http://localhost:3001', 'https://localhost:18084', 'http://127.0.0.1:18084']:
            with self.assertRaises(MaintenanceError):
                O.validate(origin)


if __name__ == '__main__':
    unittest.main()
