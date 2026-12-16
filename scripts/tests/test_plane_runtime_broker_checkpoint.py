"""Owned fixture state is a specific checkpoint contract, not ignored work."""

import copy
import importlib.util
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts/maintenance'))
sys.path.insert(0, str(ROOT / 'stacks/plane/maintenance/runtime'))
sys.path.insert(0, str(ROOT / 'scripts/tests'))
from test_plane_runtime_broker_state import fixture
from test_plane_runtime_broker_fixture import proof, PROJECT

spec = importlib.util.spec_from_file_location('broker_checkpoint', ROOT / 'stacks/plane/maintenance/runtime/broker_checkpoint.py')
C = importlib.util.module_from_spec(spec)
spec.loader.exec_module(C)


def state_and_proof():
    state, p = fixture(), proof()
    template = copy.deepcopy(state['queues'][0])
    template.update(vhost=p['vhost'], name=p['queue'], messages=1, messages_ready=1,
                    messages_persistent=1, message_bytes=p['body_length'],
                    message_bytes_ready=p['body_length'], arguments=[['x-queue-type', 'longstr', 'classic']])
    state['queues'].append(template)
    state['definitions']['queues'].append({k: template[k] for k in ['vhost', 'name', 'durable', 'auto_delete']}
                                          | {'arguments': {'x-queue-type': 'classic'}})
    return state, p


class RetainedTests(unittest.TestCase):
    def test_one_exact_proved_message_all_other_actual_vhosts_drained(self):
        state, p = state_and_proof()
        self.assertTrue(C.retained(state, p, [PROJECT])['one_confirmed_owned_fixture_retained'])

    def test_rejects_unproved_bytes_properties_consumers_and_other_work(self):
        for key, value in [('messages_ready', True), ('messages_persistent', 0), ('consumers', 1),
                           ('message_bytes_ready', 0), ('arguments', []), ('durable', False),
                           ('policy', 'unexpected')]:
            state, p = state_and_proof()
            state['queues'][-1][key] = value
            with self.subTest(key=key), self.assertRaises(C.MaintenanceError):
                C.retained(state, p, [PROJECT])
        state, p = state_and_proof()
        state['queues'][0]['consumers'] = 1
        with self.assertRaises(C.MaintenanceError):
            C.retained(state, p, [PROJECT])
        state, p = state_and_proof()
        state['queues'][0].update(messages=1, messages_ready=1)
        with self.assertRaises(C.MaintenanceError):
            C.retained(state, p, [PROJECT])
        with self.assertRaises(C.MaintenanceError):
            C.retained(state, p, [])


class CaptureTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.family = mock.Mock(spec=C.Family)
        self.family.folder = Path(self.temp.name)
        self.family.project = PROJECT
        self.family.registry = {'projects': {'source': PROJECT}, 'helper': 'sha256:' + 'a' * 64}
        self.values = {n: {'Id': n, 'State': {'Running': n in C.INFRA,
                        'Status': 'running' if n in C.INFRA else 'exited',
                        'ExitCode': 0, 'OOMKilled': False}} for n in C.CORE}
        self.family.inspect.return_value = self.values
        self.family.config.return_value = {'services': {'api': {'environment': {'AWS_S3_BUCKET_NAME': 'uploads'}}}}
        state, self.proof = state_and_proof()
        self.events = []
        def patch(owner, name, value, event):
            p = mock.patch.object(owner, name, side_effect=lambda *a, **kw: self.events.append(event) or value)
            self.addCleanup(p.stop)
            return p.start()
        self.snapshot = patch(C.Q, 'snapshot', {'state': state, 'raw': []}, 'broker')
        patch(C.F, 'inventory', None, 'fixture-count')
        patch(C.F, 'topology', None, 'fixture-topology')
        self.db = {table: {'rows': 1} for table in ['users', 'workspaces', 'projects', 'issues', 'file_assets']}
        patch(C.database, 'fingerprints', self.db, 'database')
        patch(C.storage_inventory, 'inventory', {'buckets': [{'bucket': {'Name': 'uploads'}, 'objects': []}]}, 'storage')
        patch(C.cache, 'snapshot', {}, 'cache')
        def stopped(cid):
            self.events.append('stop:' + cid)
            self.values[cid]['State'].update(Running=False, Status='exited')
        p = mock.patch.object(C, 'stop', side_effect=stopped)
        self.addCleanup(p.stop)
        self.stop = p.start()
        self.seal = patch(C.checkpoints, 'capture', 'sealed-hash', 'seal')
        self.app = {'counts': {key: 1 for key in ['users', 'workspaces', 'projects', 'issues', 'assets']},
                    'objects': []}

    def capture(self):
        return C.capture(self.family, self.family.folder / 'checkpoint', self.proof, self.app)

    def test_native_fences_measurements_and_stop_intent_precede_seal(self):
        result = self.capture()
        self.assertEqual(self.events, ['broker', 'fixture-count', 'fixture-topology', 'database',
                                      'storage', 'cache', *('stop:' + n for n in reversed(C.INFRA)), 'seal'])
        self.assertFalse(result['writers_resumed'])
        self.assertEqual(result['manifest_sha256'], 'sealed-hash')
        self.assertTrue(self.seal.call_args.kwargs['broker_fixture']['fence']['one_confirmed_owned_fixture_retained'])
        self.assertEqual((self.family.folder / 'retained-fixture-stop-intent.json').stat().st_mode & 0o777, 0o600)
        self.family.compose.assert_not_called()

    def test_active_created_unclean_roles_or_job_refuse_before_reads_and_stops(self):
        for key, value in [('Running', True), ('Status', 'created'), ('ExitCode', 1),
                           ('ExitCode', False), ('OOMKilled', True)]:
            old = copy.deepcopy(self.values['worker']['State'])
            self.values['worker']['State'][key] = value
            with self.subTest(key=key), self.assertRaises(C.MaintenanceError):
                self.capture()
            self.values['worker']['State'] = old
            self.snapshot.assert_not_called()
            self.stop.assert_not_called()
        self.values['migrator'] = {'State': {'Running': True, 'Status': 'running', 'ExitCode': 0, 'OOMKilled': False}}
        with self.assertRaises(C.MaintenanceError):
            self.capture()
        self.stop.assert_not_called()

    def test_wrong_scope_counts_and_partial_stop_never_resume_or_seal(self):
        self.proof['source_project'] = 'ops-board-rehearsal-foreign'
        with self.assertRaises(C.MaintenanceError):
            self.capture()
        self.proof['source_project'] = PROJECT
        self.db['users']['rows'] = 2
        with self.assertRaises(C.MaintenanceError):
            self.capture()
        self.stop.assert_not_called()
        self.db['users']['rows'] = 1
        self.stop.side_effect = C.MaintenanceError('stop refused')
        with self.assertRaises(C.MaintenanceError):
            self.capture()
        self.seal.assert_not_called()
        self.family.compose.assert_not_called()


if __name__ == '__main__':
    unittest.main()
