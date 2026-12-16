"""Network configuration is fixed; validated endpoint/IP usage counters are not."""

import copy
import unittest
from unittest import mock

from test_plane_runtime_root_app_driver_initialization_fixtures import InitializationFixture, I
from common import MaintenanceError


class NetworkStatusTests(unittest.TestCase):
    def setUp(self):
        self.f = InitializationFixture()
        self.old = copy.deepcopy(self.f.context)
        self.row = self.old['networks']['ops-board_default']
        self.row['Status'] = {'IPAM': {'Subnets': {'172.20.0.0/16': {
            'IPsInUse': 17, 'DynamicIPsAvailable': 65519, 'unknown_static': 'retained'}}}}

    def test_actual_reconciled_usage_changes_without_definition_or_raw_context_rewrite(self):
        actual = copy.deepcopy(self.row)
        values = actual['Status']['IPAM']['Subnets']['172.20.0.0/16']
        values.update(IPsInUse=5, DynamicIPsAvailable=65531)
        self.assertEqual(I.network_static(actual), I.network_static(self.row))
        self.assertEqual(self.row['Status']['IPAM']['Subnets']['172.20.0.0/16']['IPsInUse'], 17)
        def inspect(*args):
            return self.old['engine'] if args == ('info',) else [actual]
        with mock.patch.object(I, 'docker_json', side_effect=inspect):
            I.recheck_native(self.old)
            normalized = copy.deepcopy(self.old)
            normalized['networks']['ops-board_default'] = I.network_static(self.row)
            I.validate_context(normalized, self.f.transition.review()['declared'])
            I.recheck_native(normalized)

    def test_invalid_usage_and_changed_unknown_definition_or_subnet_refused(self):
        for changes in [{'IPsInUse': True}, {'IPsInUse': -1}, {'DynamicIPsAvailable': 0}]:
            row = copy.deepcopy(self.row)
            row['Status']['IPAM']['Subnets']['172.20.0.0/16'].update(changes)
            with self.assertRaises(MaintenanceError):
                I.network_static(row)
        actual = copy.deepcopy(self.row)
        actual['Status']['IPAM']['Subnets']['172.20.0.0/16']['unknown_static'] = 'changed'
        with mock.patch.object(I, 'docker_json', side_effect=lambda *args: self.old['engine'] if args == ('info',) else [actual]), \
             self.assertRaises(MaintenanceError):
            I.recheck_native(self.old)


if __name__ == '__main__':
    unittest.main()
