"""Bounded driver regression gates, real pure model and mocked native IO only."""

import copy
import json
import subprocess
import unittest
from unittest import mock

from test_plane_runtime_root_app_driver_fixtures import DriverFixture, D, Q
from common import MaintenanceError


class RootAppDriverTests(unittest.TestCase):
    def test_exact_sequential_first_starts_and_native_gates_no_bulk_resume(self):
        f = DriverFixture(self)
        f.through_preservation()
        for role in ['api', 'live', 'web', 'space', 'admin']:
            f.driver.start(role)
        view = Q.AppNativeRootView(f.driver)
        view.interactive_gate(f.application)
        f.driver.start('worker')
        worker = view.worker_gate()
        self.assertEqual(worker['drain']['vhosts'], ['/', 'plane'])
        f.driver.start('beat-worker')
        view.beat_gate()
        f.driver.start('proxy')
        self.assertEqual([next(row['Config']['Labels'][D.R.PREFIX + 'service'] for row in f.f.rows
                              if row['Id'] == command[2]) for command in f.starts()],
                         list(D.C.INFRA_ORDER) + ['migrator'] + list(D.C.START_ORDER))
        self.assertEqual(len(f.starts()), 13)
        self.assertIn('final_capture', f.driver.current_phase().review())
        self.assertFalse(hasattr(f.driver, 'resume'))
        self.assertFalse(hasattr(view, 'compose'))
        self.assertFalse(isinstance(f.driver, D.R.RootFamily))
        for path in f.driver.folder.iterdir():
            self.assertEqual(path.stat().st_mode & 0o077, 0)

    def test_constructor_no_unreviewed_phase_or_restart_from_evidence(self):
        f = DriverFixture(self)
        for source, lock in [(f.recreation, False), (f.driver.current_phase(), True), ({}, True)]:
            with self.subTest(source=type(source).__name__, lock=lock), self.assertRaises(MaintenanceError):
                D.RootAppDriver(source, f.root / 'refused', lock_held=lock)
        with self.assertRaises(MaintenanceError):
            D.RootAppDriver(f.recreation, f.driver.folder, lock_held=True)
        self.assertEqual(f.starts(), [])

    def test_no_arbitrary_roles_skips_bulk_start_or_gate_manufacture(self):
        for role in ['api', 'migrator', 'foreign', 'plane-db plane-redis']:
            f = DriverFixture(self)
            with self.subTest(role=role), self.assertRaises(MaintenanceError):
                f.driver.start(role)
            self.assertEqual(f.starts(), [])
            self.assertTrue(f.driver.session_snapshot()['held'])
        f = DriverFixture(self)
        for role in D.C.INFRA_ORDER:
            f.driver.start(role)
        with self.assertRaises(MaintenanceError):
            f.driver.admit_infrastructure(f.f.ready_gate())
        self.assertEqual(len(f.starts()), 4)

    def test_full_candidate_hashes_both_seals_and_outside_drift_hold_before_call(self):
        changes = ['candidate-outside', 'hashes', 'foundation', 'index', 'outside', 'image']
        for change in changes:
            f = DriverFixture(self)
            if change == 'candidate-outside':
                f.full['services']['outside-service']['image'] = 'changed'
            if change == 'hashes':
                f.hashes['runtime_inputs']['secret'] = 'changed'
            if change == 'foundation':
                f.manifest['foundation_manifest_sha256'] = 'changed'
            if change == 'index':
                f.driver._index_sha = 'different-reviewed-seal'
            if change == 'outside':
                f.driver._outside = D.R.frozen({'foreign': {}})
            if change == 'image':
                target = next(iter(f.metadata.values()))
                target['Config']['Env'] = ['changed=1']
                for value in f.metadata.values():
                    value['Config']['Env'] = ['changed=1']
            with self.subTest(change=change), self.assertRaises(MaintenanceError):
                f.driver.start('plane-db')
            self.assertEqual(f.starts(), [])

    def test_raw_drift_all_thirteen_unknown_static_network_and_pid_fenced(self):
        for role in D.R.ROLES:
            f = DriverFixture(self)
            row = f.f.actor(f.f.rows, role)
            row['Driver'] = 'unknown-change'
            with self.subTest(role=role), self.assertRaises(MaintenanceError):
                f.driver.start('plane-db')
            self.assertEqual(f.starts(), [])
        f = DriverFixture(self)
        f.driver.start('plane-db')
        f.f.actor(f.f.rows, 'plane-db')['State']['Pid'] = 99
        with self.assertRaises(MaintenanceError):
            f.driver.start('plane-redis')
        self.assertEqual(len(f.starts()), 1)

    def test_failed_start_intent_durable_one_attempt_even_diagnostic_ioerror(self):
        f = DriverFixture(self)
        f.native_failure = subprocess.CalledProcessError(1, ['password=private'], stderr=b'private')
        with mock.patch.object(D, 'private_failure', side_effect=OSError('diagnostic write failed')), \
             self.assertRaises(MaintenanceError) as caught:
            f.driver.start('plane-db')
        self.assertIsNone(caught.exception.__cause__)
        self.assertTrue(caught.exception.__suppress_context__)
        self.assertNotIn('password', str(caught.exception))
        self.assertTrue((f.driver.folder / 'plane-db-start-intent.json').exists())
        with self.assertRaises(MaintenanceError):
            f.driver.start('plane-db')
        self.assertEqual(len(f.starts()), 1)
        self.assertFalse(any(c[:2] == ['docker', 'rm'] for c in f.commands))

    def test_fast_job_exit_named_admission_not_forged_and_never_rerun(self):
        f = DriverFixture(self)
        f.through_infra()
        f.fast_job = True
        f.driver.start('migrator')
        snapshot = f.driver.session_snapshot()
        self.assertFalse(snapshot['held'])
        self.assertEqual(f.driver.current_phase().review()['phase'], 'migrator-completed')
        self.assertEqual(f.driver.current_phase().review()['job_completion_admission'], 'genuine-created-to-exited')
        row = f.f.actor(snapshot['actual_rows'], 'migrator')
        self.assertEqual(row['State']['Status'], 'exited')
        self.assertNotEqual(row['State']['StartedAt'], D.C.H.S.ZERO_TIME)
        phases = [json.loads(json.loads(p.read_text())['phase_payload'])['phase']
                  for p in f.driver.folder.glob('session-*.json')]
        self.assertNotIn('migrator-running', phases)
        with self.assertRaises(MaintenanceError):
            f.driver.start('migrator')
        self.assertEqual(len(f.starts()), 5)

    def test_final_family_only_after_new_genuine_job_fully_running_and_native_gates(self):
        f = DriverFixture(self)
        with mock.patch.object(D.R, 'RootFamily') as family, self.assertRaises(MaintenanceError):
            f.driver.final_family()
        family.assert_not_called()

    def test_exclusive_start_intent_tampering_and_postcall_drift_hold_without_second_start(self):
        for fault in ['intent', 'outside']:
            f = DriverFixture(self)
            def mutate(command, **kwargs):
                result = f.run(command, **kwargs)
                if command[:2] == ['docker', 'start']:
                    if fault == 'intent':
                        (f.driver.folder / 'plane-db-start-intent.json').write_text('{}')
                    else:
                        f.driver._outside = D.R.frozen({'drift': {}})
                return result
            with mock.patch.object(D, 'run', side_effect=mutate), self.subTest(fault=fault), self.assertRaises(MaintenanceError):
                f.driver.start('plane-db')
            with self.assertRaises(MaintenanceError):
                f.driver.start('plane-db')
            self.assertEqual(len(f.starts()), 1)
            self.assertTrue(f.driver.session_snapshot()['held'])

    def test_native_readiness_inventory_hazards_gate_workers_and_ingress(self):
        for problem in ['inventory', 'hazards']:
            f = DriverFixture(self)
            f.through_preservation()
            for role in ['api', 'live', 'web', 'space', 'admin']:
                f.driver.start(role)
            expected = copy.deepcopy(f.application)
            if problem == 'inventory':
                f.application['counts']['users'] = 2
            else:
                f.hazards['webhooks'] = 1
            with self.subTest(problem=problem), self.assertRaises(MaintenanceError):
                Q.AppNativeRootView(f.driver).interactive_gate(expected)
            self.assertEqual(len(f.starts()), 10)
            self.assertFalse(f.f.actor(f.f.rows, 'worker')['State']['Running'])


if __name__ == '__main__':
    unittest.main()
