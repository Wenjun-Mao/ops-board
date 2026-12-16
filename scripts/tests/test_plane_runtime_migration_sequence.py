"""Only the native cursor for the preserved appended migration ledger may move."""

import copy
import sys
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'scripts/maintenance'), str(ROOT / 'stacks/plane/maintenance/runtime')]
from common import MaintenanceError
from migration_sequence import prove


class MigrationSequenceTests(unittest.TestCase):
    def setUp(self):
        self.old = {'django_migrations': [{'id': 162, 'app': 'db', 'name': 'old', 'applied': 'old-time'}]}
        self.new = {'django_migrations': self.old['django_migrations'] + [
            {'id': 163, 'app': 'db', 'name': 'new-one'}, {'id': 164, 'app': 'db', 'name': 'new-two'}]}
        self.before = {'sequence:django_migrations_id_seq': {'sha256': 'before'}, 'sequence:other': {'sha256': 'unchanged'}}
        self.after = self.before | {'sequence:django_migrations_id_seq': {'sha256': 'after'}}
        self.sequence = [{'last_value': 164, 'log_cnt': 31, 'is_called': True}]

    def test_exact_prior_ledger_two_appends_native_cursor_and_other_sequences(self):
        result = prove(self.before, self.after, self.old, self.new, self.sequence)
        self.assertEqual(result['appended_migrations'], 2)
        self.assertEqual(result['native_ledger_cursor'], 164)

    def test_other_sequence_changes_and_wrong_ledger_or_native_cursor_refused(self):
        for problem in ['other', 'old-row', 'duplicate', 'gap', 'cursor', 'called', 'negative-log']:
            after, rows, sequence = copy.deepcopy(self.after), copy.deepcopy(self.new), copy.deepcopy(self.sequence)
            if problem == 'other': after['sequence:other']['sha256'] = 'changed'
            if problem == 'old-row': rows['django_migrations'][0]['applied'] = 'changed'
            if problem == 'duplicate': rows['django_migrations'].append(rows['django_migrations'][0])
            if problem == 'gap': rows['django_migrations'][-1]['id'] = 165
            if problem == 'cursor': sequence[0]['last_value'] = 165
            if problem == 'called': sequence[0]['is_called'] = False
            if problem == 'negative-log': sequence[0]['log_cnt'] = -1
            with self.subTest(problem=problem), self.assertRaises(MaintenanceError):
                prove(self.before, after, self.old, rows, sequence)


if __name__ == '__main__':
    unittest.main()
