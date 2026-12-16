"""Only exact unbound upstream control exchanges await real redeclaration."""

import copy
import importlib.util
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts/maintenance'))
sys.path.insert(0, str(ROOT / 'stacks/plane/maintenance/runtime'))
sys.path.insert(0, str(ROOT / 'scripts/tests'))
from test_plane_runtime_broker_state import fixture
from test_plane_runtime_broker_checkpoint import state_and_proof

spec = importlib.util.spec_from_file_location('broker_lifecycle', ROOT / 'stacks/plane/maintenance/runtime/broker_lifecycle.py')
L = importlib.util.module_from_spec(spec)
spec.loader.exec_module(L)


def control_pair():
    before = fixture()
    for name, kind in L.CONTROL_TYPES.items():
        row = {'vhost': 'plane', 'name': name, 'type': kind, 'durable': False,
               'auto_delete': False, 'internal': False, 'arguments': []}
        before['exchanges'].append(row)
        before['definitions']['exchanges'].append({k: v for k, v in row.items() if k != 'internal'} | {'arguments': {}})
    return before, fixture()


class LifecycleTests(unittest.TestCase):
    def test_exact_pending_declarations_preserve_raw_inputs_not_full_acceptance(self):
        before, after = control_pair()
        old = copy.deepcopy(before)
        proof = L.before_writers(before, after)
        self.assertEqual(before, old)
        self.assertFalse(proof['full_preservation_completed'])
        self.assertEqual(len(proof['transient_control_redeclarations_pending']), 2)
        self.assertTrue(L.before_writers(before, before)['full_preservation_completed'])

    def test_durable_changed_bound_unknown_and_auth_loss_remain_fatal(self):
        for field, value in [('durable', True), ('auto_delete', True), ('type', 'topic'), ('arguments', [['key', 'longstr', 'x']])]:
            before, after = control_pair()
            before['exchanges'][-1][field] = value
            with self.assertRaises(L.MaintenanceError):
                L.before_writers(before, after)
        before, after = control_pair()
        after['definitions']['users'][0]['password_hash'] = 'bG9zdA=='
        with self.assertRaises(L.MaintenanceError):
            L.before_writers(before, after)
        before, after = control_pair()
        before['bindings'].append({'vhost': 'plane', 'source_name': 'celery.pidbox', 'source_kind': 'exchange',
                                  'destination_name': 'celery', 'destination_kind': 'queue', 'routing_key': '', 'arguments': []})
        with self.assertRaises(L.MaintenanceError):
            L.before_writers(before, after)

    def test_ack_expectation_changes_only_proved_fixture_counts(self):
        before, p = state_and_proof()
        old = copy.deepcopy(before)
        after = L.after_ack(before, p)
        self.assertEqual(before, old)
        self.assertEqual(next(q for q in after['queues'] if q['name'] == p['queue'])['messages'], 0)
        before['queues'][-1]['messages_ready'] = 2
        with self.assertRaises(L.MaintenanceError):
            L.after_ack(before, p)


if __name__ == '__main__':
    unittest.main()
