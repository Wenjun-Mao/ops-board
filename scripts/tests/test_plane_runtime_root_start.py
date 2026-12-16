"""Root startup ordering, native-read fences and failure retention without Docker."""

import copy
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from test_plane_runtime_root_stage_fixtures import R, StageFixture
from common import MaintenanceError
import root_start as C


class StartupTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name) / 'startup'
        f = StageFixture()
        self.values = {c['Config']['Labels']['com.docker.compose.service']: copy.deepcopy(c)
                       for c in f.containers}
        self.values['plane-db']['State'].update(Status='running', Running=True)
        self.guard = mock.Mock(spec=R.RootFamily)
        self.guard.inspect.side_effect = lambda **_: copy.deepcopy(self.values)
        self.guard.config.return_value = f.old['config']
        self.started = []
        patch = mock.patch.object(C, 'runtime_hashes', return_value={'launcher': 'same'})
        patch.start()
        self.addCleanup(patch.stop)

    def command(self, args, **kwargs):
        if args[:2] == ['docker', 'start']:
            name = next(n for n, c in self.values.items() if c['Id'] == args[2])
            self.started.append(name)
            self.values[name]['State'].update(Status='running', Running=True)
            return args[2]
        self.assertEqual(args[:2], ['docker', 'exec'])
        self.assertIn('http://127.0.0.1:8000/api/instances/', args[-1])
        return '200'

    def startup(self):
        return C.RootStartup(self.guard, self.folder, lock_held=True,
                             reviewed_runtime_hashes={'launcher': 'same'})

    def test_ordered_resume_preserves_already_proved_database_and_starts_ingress_last(self):
        operation = self.startup()
        with mock.patch.object(C, 'run', side_effect=self.command), \
             mock.patch.object(C, 'wait_containers'), \
             mock.patch.object(C.NativeRootView, 'shell', return_value={'application': 'same'}), \
             mock.patch.object(C.A, 'scheduler_safety') as safety, \
             mock.patch.object(C.A, 'wait_pid1', return_value={'celery_pid1': True}), \
             mock.patch.object(C.A, 'wait_worker') as control, \
             mock.patch.object(C.A, 'drain', return_value={'queues': []}) as drain:
            result = operation.resume({'application': 'same'})
        self.assertEqual(self.started, ['plane-redis', 'plane-minio', 'plane-mq', 'api', 'live',
                                       'web', 'space', 'admin', 'worker', 'beat-worker', 'proxy'])
        self.assertEqual(safety.call_count, 2)
        self.assertEqual(control.call_count, 1)
        self.assertEqual(drain.call_count, 2)
        self.assertTrue(result['ingress_started_last'])
        self.assertFalse(result['schema_job_rerun'])
        self.guard.wait_api.assert_called_once()

    def test_pre_beat_validation_runs_once_after_worker_control_and_drain_before_scheduler(self):
        operation = self.startup()
        events = mock.Mock()
        validation = mock.Mock(return_value={'preserved': True})
        events.attach_mock(validation, 'validation')
        with mock.patch.object(C, 'run', side_effect=self.command), \
             mock.patch.object(C, 'wait_containers'), \
             mock.patch.object(C.NativeRootView, 'shell', return_value={'application': 'same'}), \
             mock.patch.object(operation, '_start', wraps=operation._start) as start, \
             mock.patch.object(C.A, 'scheduler_safety') as safety, \
             mock.patch.object(C.A, 'wait_pid1', return_value={'celery_pid1': True}) as pid1, \
             mock.patch.object(C.A, 'wait_worker') as control, \
             mock.patch.object(C.A, 'drain', return_value={'queues': []}) as drain:
            for name, action in [('start', start), ('safety', safety), ('pid1', pid1),
                                 ('control', control), ('drain', drain)]:
                events.attach_mock(action, name)
            result = operation.resume({'application': 'same'}, pre_beat_validation=validation)
        view = operation.view
        self.assertEqual(events.mock_calls, [
            *[mock.call.start(role) for role in ['plane-redis', 'plane-minio', 'plane-mq',
                                                'api', 'live', 'web', 'space', 'admin']],
            mock.call.safety(view), mock.call.start('worker'), mock.call.pid1(view, 'worker'),
            mock.call.control(view), mock.call.drain(view), mock.call.validation(),
            mock.call.safety(view), mock.call.start('beat-worker'), mock.call.pid1(view, 'beat-worker'),
            mock.call.drain(view), mock.call.start('proxy')])
        validation.assert_called_once_with()
        self.assertTrue(result['ready'])
        self.assertTrue((self.folder / 'startup-ready.json').is_file())

    def test_pre_beat_validation_failure_refuses_privately_without_beat_ingress_or_retry(self):
        import subprocess
        operation = self.startup()
        def failed_validation():
            try:
                raise subprocess.CalledProcessError(1, ['credential=private'], stderr=b'private validation')
            except subprocess.CalledProcessError as cause:
                raise MaintenanceError('broker preservation failed') from cause
        validation = mock.Mock(side_effect=failed_validation)
        with mock.patch.object(C, 'run', side_effect=self.command), \
             mock.patch.object(C, 'wait_containers'), \
             mock.patch.object(C.NativeRootView, 'shell', return_value={'application': 'same'}), \
             mock.patch.object(C.A, 'scheduler_safety') as safety, \
             mock.patch.object(C.A, 'wait_pid1', return_value={'celery_pid1': True}) as pid1, \
             mock.patch.object(C.A, 'wait_worker') as control, \
             mock.patch.object(C.A, 'drain', return_value={'queues': []}) as drain, \
             self.assertRaisesRegex(MaintenanceError, 'startup refused; private evidence retained') as error:
            operation.resume({'application': 'same'}, pre_beat_validation=validation)
        validation.assert_called_once_with()
        safety.assert_called_once_with(operation.view)
        pid1.assert_called_once_with(operation.view, 'worker')
        control.assert_called_once_with(operation.view)
        drain.assert_called_once_with(operation.view)
        self.assertTrue(self.values['worker']['State']['Running'])
        for role in ['beat-worker', 'proxy']:
            self.assertFalse(self.values[role]['State']['Running'])
            self.assertNotIn(role, self.started)
            self.assertFalse((self.folder / (role + '-start-intent.json')).exists())
        self.guard.wait_api.assert_not_called()
        self.assertFalse((self.folder / 'startup-ready.json').exists())
        self.assertIsNone(error.exception.__cause__)
        self.assertTrue(error.exception.__suppress_context__)
        proof = self.folder / 'startup-refusal.json'
        self.assertEqual(proof.stat().st_mode & 0o777, 0o600)
        self.assertIn('private validation', proof.read_text())
        self.assertNotIn('credential=private', proof.read_text())
        self.assertNotIn('private validation', str(error.exception))

    def test_unexpected_pre_beat_validation_exception_also_refuses_before_beat_and_ingress(self):
        operation = self.startup()
        validation = mock.Mock(side_effect=RuntimeError('private callback failure'))
        with mock.patch.object(C, 'run', side_effect=self.command), \
             mock.patch.object(C, 'wait_containers'), \
             mock.patch.object(C.NativeRootView, 'shell', return_value={'application': 'same'}), \
             mock.patch.object(C.A, 'scheduler_safety') as safety, \
             mock.patch.object(C.A, 'wait_pid1', return_value={'celery_pid1': True}), \
             mock.patch.object(C.A, 'wait_worker'), \
             mock.patch.object(C.A, 'drain', return_value={'queues': []}), \
             self.assertRaisesRegex(MaintenanceError, 'startup refused; private evidence retained') as error:
            operation.resume({'application': 'same'}, pre_beat_validation=validation)
        validation.assert_called_once_with()
        safety.assert_called_once_with(operation.view)
        for role in ['beat-worker', 'proxy']:
            self.assertFalse(self.values[role]['State']['Running'])
            self.assertNotIn(role, self.started)
        self.guard.wait_api.assert_not_called()
        self.assertFalse((self.folder / 'startup-ready.json').exists())
        self.assertIsNone(error.exception.__cause__)
        self.assertTrue(error.exception.__suppress_context__)
        self.assertNotIn('private callback failure', str(error.exception))
        self.assertIn('RuntimeError', (self.folder / 'startup-refusal.json').read_text())

    def test_noncallable_pre_beat_validation_refuses_before_any_start(self):
        for index, invalid in enumerate([False, 0, [], {}, 'invalid', {'preserved': True}]):
            with self.subTest(invalid=invalid):
                self.folder = self.folder.with_name('startup-' + str(index))
                operation = self.startup()
                with mock.patch.object(operation, '_resume') as resume, \
                     mock.patch.object(C, 'run') as run, \
                     self.assertRaisesRegex(MaintenanceError, 'startup refused; private evidence retained'):
                    operation.resume({'application': 'same'}, pre_beat_validation=invalid)
                resume.assert_not_called()
                run.assert_not_called()
                self.assertEqual(self.started, [])
                for role in ['worker', 'beat-worker', 'proxy']:
                    self.assertFalse(self.values[role]['State']['Running'])
                self.assertTrue((self.folder / 'startup-refusal.json').is_file())
                self.assertFalse((self.folder / 'startup-ready.json').exists())

    def test_foreign_or_schema_job_start_refuses_before_command(self):
        operation = self.startup()
        for role in ['migrator', 'clickhouse', 'foreign']:
            with self.subTest(role=role), mock.patch.object(C, 'run') as run:
                with self.assertRaises(MaintenanceError):
                    operation._start(role)
                run.assert_not_called()

    def test_lock_and_preexisting_writers_refuse(self):
        with self.assertRaises(MaintenanceError):
            C.RootStartup(self.guard, self.folder, lock_held=False, reviewed_runtime_hashes={'launcher': 'same'})
        self.values['worker']['State'].update(Status='running', Running=True)
        with self.assertRaises(MaintenanceError):
            self.startup()

    def test_native_read_sets_and_verifies_pg_readonly_and_never_runs_lifecycle(self):
        self.values['api']['State'].update(Status='running', Running=True)
        view = C.NativeRootView(self.guard, self.folder)
        with mock.patch.object(C, 'run', return_value='{"passed":true}\n') as run:
            self.assertEqual(view.shell('print("reviewed-read")'), {'passed': True})
        script = run.call_args.args[0][-1]
        self.assertIn('PGOPTIONS=-c default_transaction_read_only=on', run.call_args.args[0])
        self.assertIn('SET default_transaction_read_only=on', script)
        self.assertIn('SHOW default_transaction_read_only', script)
        self.assertLess(script.index('SHOW default_transaction_read_only'), script.index('reviewed-read'))
        self.assertFalse(hasattr(view, 'compose'))

    def test_failed_role_start_has_intent_without_restart_retry_or_exception_leak(self):
        operation = self.startup()
        with mock.patch.object(C, 'run', side_effect=MaintenanceError('secret-bearing-cause')) as run, \
             self.assertRaises(MaintenanceError) as error:
            operation._start('api')
        self.assertEqual(run.call_count, 1)
        self.assertIsNone(error.exception.__cause__)
        self.assertTrue(error.exception.__suppress_context__)
        self.assertTrue((self.folder / 'api-start-intent.json').is_file())
        self.assertFalse((self.folder / 'startup-ready.json').exists())

    def test_changed_application_inventory_keeps_worker_beat_ingress_stopped(self):
        operation = self.startup()
        with mock.patch.object(C, 'run', side_effect=self.command), \
             mock.patch.object(C, 'wait_containers'), \
             mock.patch.object(C.NativeRootView, 'shell', return_value={'application': 'changed'}), \
             mock.patch.object(C.A, 'scheduler_safety') as safety:
            with self.assertRaisesRegex(MaintenanceError, 'startup refused'):
                operation.resume({'application': 'same'})
        for role in ['worker', 'beat-worker', 'proxy']:
            self.assertFalse(self.values[role]['State']['Running'])
        safety.assert_not_called()

    def test_changed_runtime_file_before_any_start_refuses(self):
        operation = self.startup()
        with mock.patch.object(C, 'runtime_hashes', return_value={'launcher': 'changed'}), \
             mock.patch.object(C, 'run') as run, self.assertRaises(MaintenanceError):
            operation.resume({'application': 'same'})
        run.assert_not_called()

    def test_worker_probe_cause_is_private_and_sanitized_without_resuming_beat_or_ingress(self):
        import subprocess
        operation = self.startup()
        def failed_probe(*args, **kwargs):
            try:
                raise subprocess.CalledProcessError(1, ['credential=private'], stderr=b'private diagnostic')
            except subprocess.CalledProcessError as cause:
                raise MaintenanceError('worker probe failed') from cause
        with mock.patch.object(C, 'run', side_effect=self.command), \
             mock.patch.object(C, 'wait_containers'), \
             mock.patch.object(C.NativeRootView, 'shell', return_value={'application': 'same'}), \
             mock.patch.object(C.A, 'scheduler_safety'), \
             mock.patch.object(C.A, 'wait_pid1', side_effect=failed_probe), \
             self.assertRaises(MaintenanceError) as error:
            operation.resume({'application': 'same'})
        self.assertIsNone(error.exception.__cause__)
        self.assertTrue(error.exception.__suppress_context__)
        proof = (operation.folder / 'startup-refusal.json').read_text()
        self.assertIn('private diagnostic', proof)
        self.assertNotIn('credential=private', proof)
        for role in ['beat-worker', 'proxy']:
            self.assertFalse(self.values[role]['State']['Running'])

    def test_diagnostic_failure_cannot_bypass_public_exception_sanitization(self):
        operation = self.startup()
        import subprocess
        def failure(*args):
            try:
                raise subprocess.CalledProcessError(1, ['secret=must-not-print'])
            except subprocess.CalledProcessError as cause:
                raise MaintenanceError('probe failed') from cause
        for diagnostic in [OSError('disk full'), RuntimeError('close failed')]:
            with self.subTest(diagnostic=type(diagnostic).__name__), \
                 mock.patch.object(operation, '_resume', side_effect=failure), \
                 mock.patch.object(C, 'private_failure', side_effect=diagnostic), \
                 self.assertRaises(MaintenanceError) as error:
                operation.resume({})
            self.assertIsNone(error.exception.__cause__)
            self.assertTrue(error.exception.__suppress_context__)
            self.assertNotIn('must-not-print', str(error.exception))


if __name__ == '__main__':
    unittest.main()
