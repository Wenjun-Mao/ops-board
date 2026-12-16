"""Mounted runtime bytes/permissions and secret-file identity are not just paths."""

from pathlib import Path
import tempfile
import unittest

from test_plane_runtime_root_stage_fixtures import R
from common import MaintenanceError
from root_runtime_files import runtime_hashes


class RuntimeFileTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.launcher = self.root / 'launch.sh'
        self.launcher.write_text('exec celery original\n')
        self.secret = self.root / 'secret'
        self.secret.write_text('not-public')
        self.secret.chmod(0o600)
        self.config = {'services': {'worker': {'volumes': [{'type': 'bind', 'source': str(self.launcher),
                       'target': '/launch.sh', 'read_only': True}]}}, 'secrets': {'owned': {'file': str(self.secret)}}}

    def test_launcher_content_and_secret_content_changes_have_distinct_hashes(self):
        before = runtime_hashes(self.config)
        self.assertNotIn('not-public', str(before))
        self.launcher.write_text('exec unexpected-runtime\n')
        self.assertNotEqual(before, runtime_hashes(self.config))
        after = runtime_hashes(self.config)
        self.secret.write_text('different-secret')
        self.assertNotEqual(after, runtime_hashes(self.config))

    def test_permissions_and_directory_membership_are_bound(self):
        before = runtime_hashes(self.config)
        self.secret.chmod(0o644)
        self.assertNotEqual(before, runtime_hashes(self.config))
        directory = self.root / 'runtime'
        directory.mkdir()
        self.config['services']['worker']['volumes'][0]['source'] = str(directory)
        before = runtime_hashes(self.config)
        (directory / 'new-code').write_text('new executable content')
        self.assertNotEqual(before, runtime_hashes(self.config))

    def test_writable_missing_symlink_or_external_inputs_refuse(self):
        mount = self.config['services']['worker']['volumes'][0]
        mount['read_only'] = False
        with self.assertRaises(MaintenanceError):
            runtime_hashes(self.config)
        mount['read_only'] = True
        self.launcher.unlink()
        with self.assertRaises(MaintenanceError):
            runtime_hashes(self.config)
        self.launcher.symlink_to(self.secret)
        with self.assertRaises(MaintenanceError):
            runtime_hashes(self.config)
        self.config['services']['worker']['volumes'] = []
        self.config['secrets'] = {'foreign': {'external': True}}
        with self.assertRaises(MaintenanceError):
            runtime_hashes(self.config)


if __name__ == '__main__':
    unittest.main()
