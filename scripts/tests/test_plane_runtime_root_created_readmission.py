"""Explicit postcreate re-admission never re-runs native lifecycle commands."""

import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from test_plane_runtime_root_stage_fixtures import R, S, StageFixture
from common import MaintenanceError, write_json
from deployment import Deployment
import root_recreation as C
import root_created_readmission as M


class CreatedReadmissionTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.f = StageFixture()
        self.inputs = self.f.inputs('4-app')
        self.transition = S.plan_stage_transition(**self.inputs)
        self.native, self.ids = self.f.recreate(self.transition)
        self.guard = object.__new__(R.RootFamily)
        self.guard._expected, self.guard._outside = R.frozen(self.f.old), R.frozen({})
        self.guard.check_outside = mock.Mock()
        self.dep = mock.Mock(spec=Deployment)
        self.dep.root, self.dep.project, self.dep.stack, self.dep.context = C.REPO, 'ops-board', 'plane', 'root'
        self.dep.services = list(R.ROLES)
        self.dep.compose_inputs = [Path(p) for p in self.inputs['config_files']]
        self.dep.resolve_config.return_value = self.inputs['candidate_declared']
        self.hashes = {'sources': {'source': 'sealed'}}
        self.folder, self.index = self.root / 'attempt', self.root / 'index'
        self.folder.mkdir(mode=0o700)
        self.index.mkdir(mode=0o700)
        self.evidence = self.root / 'review.json'
        write_json(self.evidence, {'diagnosed': True})
        write_json(self.index / 'root-contracts.json', self.f.old)
        write_json(self.index / 'containers.json', self.f.containers)
        write_json(self.folder / 'create-attempt.json', {'attempted': True, 'automatic_retry': False})
        write_json(self.folder / 'creation-refusal.json', {'error_type': 'MaintenanceError'})
        write_json(self.folder / 'intent.json', {'kind': 'root-recreation-no-start', 'stage': '4-app',
            'checkpoint': str(self.index), 'checkpoint_sha256': 'sealed', 'source_hashes': self.hashes,
            'review': self.transition.review(), 'starts_containers': False, 'automatic_retry': False})
        patches = [mock.patch.object(M.K, 'validate', return_value={}),
                   mock.patch.object(M, 'sha256', return_value='sealed'),
                   mock.patch.object(M, 'selected', side_effect=lambda *a: copy.deepcopy(self.native)),
                   mock.patch.object(C, 'source_hashes', return_value=self.hashes),
                   mock.patch.object(C, 'creation_provenance', return_value=self.inputs['creation_provenance']),
                   mock.patch.object(C, 'sha256', return_value='sealed'),
                   mock.patch.object(C, 'docker_json', side_effect=lambda *a: [self.f.images[a[2]]])]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def admit(self, **changes):
        kwargs = {'expected_checkpoint': 'sealed', 'reviewed_source_hashes': self.hashes,
                  'lock_held': True, 'review_evidence': self.evidence}
        kwargs.update(changes)
        return C.RootRecreation.review_completed_creation(self.guard, self.dep, self.transition,
                                                          self.index, self.folder, **kwargs)

    def test_same_genuine_created_replacements_admitted_once_no_cli_or_start(self):
        with mock.patch.object(C, 'run') as native:
            result = self.admit()
        native.assert_not_called()
        self.assertIs(type(result), C.RootRecreation)
        self.assertEqual(result._old_capture, self.f.old)
        self.assertEqual(json.loads((self.folder / 'prestart.json').read_text())['recreations'],
            {r: {'old_id': self.f.old['contracts'][r]['id'], 'new_id': self.ids[r]} for r in self.ids})
        self.guard.check_outside.assert_called_once()
        with self.assertRaises(MaintenanceError):
            self.admit()

    def test_started_target_and_changed_cold_infrastructure_refused_without_admission(self):
        for role, key, value in [('api', 'Running', True), ('api', 'StartedAt', '2026-10-12T15:00:00Z'),
                                 ('plane-db', 'FinishedAt', '2026-10-12T15:00:00Z')]:
            original = copy.deepcopy(self.native)
            self.f.actor(self.native, role)['State'][key] = value
            with self.subTest(role=role, key=key), self.assertRaises(MaintenanceError):
                self.admit()
            self.assertFalse((self.folder / 'prestart.json').exists())
            self.native = original

    def test_loading_exact_completed_creation_is_readonly_not_partial_driver_resume(self):
        self.admit()
        before = {p.name: p.read_bytes() for p in self.folder.iterdir()}
        with mock.patch.object(C, 'run') as native:
            loaded = C.RootRecreation.load_admitted_created_cohort(self.guard, self.dep, self.transition,
                self.index, self.folder, expected_checkpoint='sealed', reviewed_source_hashes=self.hashes,
                lock_held=True, review_evidence=self.evidence)
        native.assert_not_called()
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.folder.iterdir()})
        self.assertIs(type(loaded), C.RootRecreation)
        self.f.actor(self.native, 'api')['State']['StartedAt'] = '2026-10-12T15:00:00Z'
        with self.assertRaises(MaintenanceError):
            C.RootRecreation.load_admitted_created_cohort(self.guard, self.dep, self.transition,
                self.index, self.folder, expected_checkpoint='sealed', reviewed_source_hashes=self.hashes,
                lock_held=True, review_evidence=self.evidence)

    def test_stale_missing_modified_original_evidence_and_binding_refused(self):
        for changes in [{'lock_held': False}, {'expected_checkpoint': 'changed'},
                        {'reviewed_source_hashes': {'changed': True}}]:
            with self.subTest(changes=changes), self.assertRaises(MaintenanceError):
                self.admit(**changes)
        self.evidence.chmod(0o644)
        with self.assertRaises(MaintenanceError):
            self.admit()
        self.evidence.chmod(0o600)
        write_json(self.folder / 'create-attempt.json', {'attempted': False, 'automatic_retry': False})
        with self.assertRaises(MaintenanceError):
            self.admit()
        self.assertFalse((self.folder / 'prestart.json').exists())


if __name__ == '__main__':
    unittest.main()
