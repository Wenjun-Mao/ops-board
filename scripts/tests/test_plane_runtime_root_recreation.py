"""Root recreation gates without any native Docker or live-state operations."""

import copy
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from test_plane_runtime_root_stage_fixtures import R, S, StageFixture
import root_recreation as C
from common import MaintenanceError
from deployment import Deployment


class RecreationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.fixture = StageFixture()
        self.inputs = self.fixture.inputs('3-db')
        self.transition = S.plan_stage_transition(**self.inputs)
        self.native, self.ids = self.fixture.recreate(self.transition)
        self.guard = mock.Mock(spec=R.RootFamily)
        self.guard.inspect.return_value = {
            c['Config']['Labels']['com.docker.compose.service']: copy.deepcopy(c)
            for c in self.fixture.containers}
        self.guard.reviewed_capture.return_value = self.fixture.old
        self.deployment = mock.Mock(spec=Deployment)
        self.deployment.root, self.deployment.project = C.REPO, 'ops-board'
        self.deployment.stack, self.deployment.context = 'plane', 'root'
        self.deployment.services = list(R.ROLES)
        self.deployment.compose_inputs = [Path(p) for p in self.inputs['config_files']]
        self.deployment.resolve_config.return_value = self.inputs['candidate_declared']
        self.deployment.compose = ['docker', 'compose', '-f', 'reviewed-root', '-f', 'reviewed-stage']
        self.hashes = {'source': 'abc'}
        patches = [mock.patch.object(C, 'source_hashes', return_value=self.hashes),
                   mock.patch.object(C, 'creation_provenance', return_value=self.inputs['creation_provenance']),
                   mock.patch.object(C.root_checkpoint, 'validate', return_value={'source_root': str(C.REPO)}),
                   mock.patch.object(C, 'sha256', return_value='sealed'),
                   mock.patch.object(C.root_checkpoint, 'load', side_effect=lambda p:
                       copy.deepcopy(self.fixture.old if p.name == 'root-contracts.json' else self.fixture.containers)),
                   mock.patch.object(C, 'docker_json', return_value=[{'Id': next(iter(self.transition.review()['target_images'].values()))['id']}]),
                   mock.patch.object(C, 'selected', return_value=self.native)]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def create_attempt(self, **overrides):
        arguments = dict(expected_checkpoint='sealed', reviewed_source_hashes=self.hashes, lock_held=True)
        arguments.update(overrides)
        return C.RootRecreation(self.guard, self.deployment, self.transition,
                                self.root / 'checkpoint', self.root / 'attempt', **arguments)

    def test_create_only_target_and_never_start_or_resume(self):
        operation = self.create_attempt()
        with mock.patch.object(C, 'run', return_value='') as run:
            result = operation.create()
        self.assertEqual(run.call_count, 1)
        command = run.call_args.args[0]
        self.assertEqual(command[-1], 'plane-db')
        self.assertIn('up', command)
        self.assertIn('--no-start', command)
        self.assertIn('--no-deps', command)
        self.assertIn('--no-build', command)
        self.assertNotIn('start', command)
        self.assertNotIn('--detach', command)
        self.assertNotIn('--wait', command)
        self.assertFalse(result['permission_to_start'])
        self.assertTrue((operation.folder / 'create-attempt.json').is_file())
        self.assertEqual((operation.folder / 'create-attempt.json').stat().st_mode & 0o077, 0)
        self.guard.wait_api.assert_not_called()

    def test_unrepresented_retained_storage_mount_refuses_before_native_recreation(self):
        self.inputs = self.fixture.inputs('5-storage')
        ref = self.inputs['approved_images']['plane-minio']
        self.fixture.images[ref]['Config']['Volumes'] = {}
        self.transition = S.plan_stage_transition(**self.inputs)
        self.deployment.compose_inputs = [Path(p) for p in self.inputs['config_files']]
        self.deployment.resolve_config.return_value = self.inputs['candidate_declared']
        with mock.patch.object(C, 'run') as run, self.assertRaisesRegex(MaintenanceError, 'retained inherited mount'):
            self.create_attempt()
        run.assert_not_called()
        self.assertFalse((self.root / 'attempt').exists())

    def test_inherited_storage_source_passes_preflight_and_create_only_retains_actual_volume(self):
        self.inputs = self.fixture.inputs('5-storage')
        self.transition = S.plan_stage_transition(**self.inputs)
        self.native, self.ids = self.fixture.recreate(self.transition)
        self.deployment.compose_inputs = [Path(p) for p in self.inputs['config_files']]
        self.deployment.resolve_config.return_value = self.inputs['candidate_declared']
        with mock.patch.object(C, 'selected', return_value=self.native), \
             mock.patch.object(C, 'creation_provenance', return_value=self.inputs['creation_provenance']), \
             mock.patch.object(C, 'docker_json', return_value=[self.fixture.images[self.inputs['approved_images']['plane-minio']]]), \
             mock.patch.object(C, 'run', return_value='') as run:
            result = self.create_attempt().create()
        self.assertEqual(result['capture']['declared'], self.transition.review()['declared'])
        self.assertEqual(result['capture']['contracts']['plane-minio']['mounts'],
                         self.fixture.old['contracts']['plane-minio']['mounts'])
        self.assertEqual(run.call_count, 1)
        self.assertEqual(run.call_args.args[0][-1], 'plane-minio')
        self.assertIn('--no-start', run.call_args.args[0])
        self.assertNotIn('--renew-anon-volumes', run.call_args.args[0])
        self.assertFalse(result['permission_to_start'])

    def test_lock_hash_checkpoint_candidate_and_source_scope_fail_before_create(self):
        for changes in [dict(lock_held=False), dict(expected_checkpoint='stale'),
                        dict(reviewed_source_hashes={'source': 'changed'})]:
            with self.subTest(changes=changes), mock.patch.object(C, 'run') as run:
                with self.assertRaises(MaintenanceError):
                    self.create_attempt(**changes)
                run.assert_not_called()
        self.deployment.resolve_config.return_value = copy.deepcopy(self.inputs['candidate_declared'])
        self.deployment.resolve_config.return_value['services']['plane-db']['environment']['POSTGRES_PASSWORD'] = 'changed'
        with self.assertRaises(MaintenanceError):
            self.create_attempt()

    def test_old_checkpoint_cannot_represent_a_new_cold_generation(self):
        changed = copy.deepcopy(self.fixture.containers)
        changed[0]['State']['FinishedAt'] = '2026-10-12T22:00:00Z'
        self.guard.inspect.return_value = {c['Config']['Labels']['com.docker.compose.service']: c for c in changed}
        with self.assertRaisesRegex(MaintenanceError, 'cold generation'):
            self.create_attempt()

    def test_no_second_creation_or_changed_inputs_after_review(self):
        operation = self.create_attempt()
        with mock.patch.object(C, 'run', return_value='') as run:
            operation.create()
            with self.assertRaisesRegex(MaintenanceError, 'already attempted'):
                operation.create()
            self.assertEqual(run.call_count, 1)

    def test_reference_drift_outside_change_or_native_creation_failure_never_starts(self):
        operation = self.create_attempt()
        with mock.patch.object(C, 'docker_json', return_value=[{'Id': 'changed'}]), \
             mock.patch.object(C, 'run') as run:
            with self.assertRaisesRegex(MaintenanceError, 'reference changed'):
                operation.create()
            run.assert_not_called()
        self.guard.check_outside.side_effect = MaintenanceError('outside changed')
        with mock.patch.object(C, 'run') as run, self.assertRaises(MaintenanceError):
            operation.create()
        run.assert_not_called()
        self.guard.check_outside.side_effect = None
        with mock.patch.object(C, 'run', side_effect=MaintenanceError('private argv')), \
             self.assertRaises(MaintenanceError) as error:
            operation.create()
        self.assertIsNone(error.exception.__cause__)
        self.assertTrue(error.exception.__suppress_context__)
        self.assertFalse((operation.folder / 'prestart.json').exists())

    def test_source_change_between_review_and_creation_refuses(self):
        operation = self.create_attempt()
        self.deployment.resolve_config.return_value = copy.deepcopy(self.inputs['candidate_declared'])
        self.deployment.resolve_config.return_value['name'] = 'foreign'
        with mock.patch.object(C, 'run') as run, self.assertRaises(MaintenanceError):
            operation.create()
        run.assert_not_called()


if __name__ == '__main__':
    unittest.main()
