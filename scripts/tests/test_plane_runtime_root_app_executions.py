"""Typed transient native executions are observations, not configuration."""

import copy
import unittest

from test_plane_runtime_root_app_fixtures import AppFixture
import root_app_contract_helpers as H
from common import MaintenanceError


class TransientExecutionTests(unittest.TestCase):
    def test_health_exec_progress_retains_raw_frames_and_unknown_static_fields(self):
        f = AppFixture()
        row = f.actor(f.rows, 'space')
        prior = H.raw_static(row)
        actual = copy.deepcopy(row)
        actual['ExecIDs'] = ['a' * 64]
        self.assertEqual(H.raw_static(actual), prior)
        self.assertEqual(actual['ExecIDs'], ['a' * 64])
        actual['UnknownStatic'] = 'changed'
        self.assertNotEqual(H.raw_static(actual), prior)

    def test_malformed_duplicate_and_nonstrings_refused(self):
        f = AppFixture()
        for value in [True, {}, ['bad'], ['a' * 64, 'a' * 64], [None]]:
            row = copy.deepcopy(f.actor(f.rows, 'space'))
            row['ExecIDs'] = value
            with self.subTest(value=value), self.assertRaises(MaintenanceError):
                H.raw_static(row)


if __name__ == '__main__':
    unittest.main()
