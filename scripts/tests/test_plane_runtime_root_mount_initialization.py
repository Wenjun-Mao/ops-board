"""Explicit inherited default cannot hide physical or access drift."""

import copy
import unittest
from test_plane_runtime_root_stage_fixtures import R, S, StageFixture
from common import MaintenanceError


class MountInitializationTests(unittest.TestCase):
    def setUp(self):
        self.f = StageFixture()
        self.transition = S.plan_stage_transition(**self.f.inputs('5-storage'))
        self.rows, self.ids = self.f.recreate(self.transition)
        self.row = self.f.actor(self.rows, 'plane-minio')
        self.mount = next(m for m in self.row['Mounts'] if m['Destination'] == '/data')
        self.mount['Mode'] = 'z'
        self.context = {'kind': 'reviewed-inherited-volume-mode-default', 'stage_id': '5-storage',
            'compose_version': '5.6.0', 'engine_id': 'fixture-engine',
            'security_options': ['name=apparmor,profile=default', 'name=seccomp,profile=builtin', 'name=cgroupns'],
            'target': '/data', 'old_mode': '', 'new_mode': 'z'}

    def admit(self, context=None):
        return self.transition.admit_prestart(self.rows, recreated_ids=self.ids, mode_context=context)

    def test_default_needs_context_and_retains_actual_raw_mount(self):
        with self.assertRaises(MaintenanceError):
            self.admit()
        result = self.admit(self.context)
        self.assertEqual(result['capture']['contracts']['plane-minio']['mounts']['/data']['Mode'], 'z')
        self.assertEqual(self.f.old['contracts']['plane-minio']['mounts']['/data']['Mode'], '')
        self.assertFalse(result['permission_to_start'])

    def test_selinux_unknown_compose_and_context_drift_refuse(self):
        for change in [{'security_options': ['name=selinux']}, {'security_options': []},
                       {'compose_version': '5.1.4'}, {'new_mode': 'rw'}, {'old_mode': 'rw'},
                       {'target': '/export'}, {'engine_id': ''}, {'stage_id': '6-rabbit-bridge'},
                       {'unexpected': True}]:
            with self.subTest(change=change), self.assertRaises(MaintenanceError):
                self.admit(self.context | change)

    def test_other_physical_identity_access_and_options_stay_exact(self):
        for change in [{'RW': False}, {'RW': 1}, {'Name': 'f' * 64}, {'Source': '/foreign'},
                       {'Driver': 'foreign'}, {'Propagation': 'rprivate'}, {'unknown': True}]:
            saved = copy.deepcopy(self.mount);self.mount.update(change)
            with self.subTest(change=change), self.assertRaises(MaintenanceError):
                self.admit(self.context)
            self.mount.clear();self.mount.update(saved)
        next(m for m in self.row['Mounts'] if m['Destination'] == '/export')['Mode'] = 'changed'
        with self.assertRaises(MaintenanceError):
            self.admit(self.context)

    def test_captured_shared_mode_is_preserved_without_new_initialization(self):
        f = StageFixture()
        next(m for m in f.actor(f.containers, 'plane-minio')['Mounts'] if m['Destination'] == '/data')['Mode'] = 'z'
        f.old = R.capture_contracts(f.containers, f.declared, f.images)
        transition = S.plan_stage_transition(**f.inputs('6-rabbit-bridge'))
        self.assertEqual(transition.creation_declaration(), transition.review()['declared'])

    def test_only_the_exact_retained_anonymous_host_mount_may_be_initialized(self):
        self.row['HostConfig']['Mounts'] = [{'Type': 'volume', 'Source': 'c' * 64, 'Target': '/data'}]
        self.admit(self.context)
        for change in [{'Source': 'f' * 64}, {'Target': '/foreign'}, {'ReadOnly': True},
                       {'Type': 'bind'}, {'VolumeOptions': {'NoCopy': True}}]:
            saved = copy.deepcopy(self.row['HostConfig']['Mounts'])
            self.row['HostConfig']['Mounts'][0].update(change)
            with self.subTest(change=change), self.assertRaises(MaintenanceError):
                self.admit(self.context)
            self.row['HostConfig']['Mounts'] = saved


if __name__ == '__main__':
    unittest.main()
