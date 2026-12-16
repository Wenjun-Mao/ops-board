"""Native creation dependencies bind the selected resolved graph, not order."""

import copy
import sys
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'scripts/maintenance'), str(ROOT / 'stacks/plane/maintenance/runtime')]
from common import MaintenanceError
from root_creation_dependencies import validate_label


class CreationDependenciesTests(unittest.TestCase):
    def setUp(self):
        self.service = {'depends_on': {'api': {'condition': 'service_started', 'restart': False},
            'web': {'condition': 'service_healthy', 'restart': True},
            'plane-db': {'condition': 'service_healthy', 'restart': False}}}
        self.selected = ['api', 'web', 'proxy']

    def test_unordered_exact_selected_edges_retained_without_global_label_rewrite(self):
        for label in ['api:service_started:false,web:service_healthy:true',
                      'web:service_healthy:true,api:service_started:false']:
            self.assertEqual(validate_label(label, self.service, self.selected), label)
        self.assertEqual(validate_label('', {'depends_on': {'plane-db': self.service['depends_on']['plane-db']}}, self.selected), '')

    def test_missing_extra_changed_duplicate_and_malformed_edges_refused(self):
        invalid = [None, '', 'api:service_started:false',
            'api:service_started:false,web:service_healthy:true,plane-db:service_healthy:false',
            'api:service_started:false,web:service_started:true',
            'api:service_started:true,web:service_healthy:true',
            'api:service_started:false,web:service_healthy:true,api:service_started:false',
            'api:service_started:False,web:service_healthy:true', 'api:service_started:false,web:service_healthy:true,']
        for value in invalid:
            with self.subTest(label=value), self.assertRaises(MaintenanceError):
                validate_label(value, self.service, self.selected)

    def test_bad_source_types_and_selection_refused(self):
        for change in [{'condition': 'unknown'}, {'condition': 'service_started', 'restart': 0}]:
            source = copy.deepcopy(self.service)
            source['depends_on']['api'] = change
            with self.assertRaises(MaintenanceError):
                validate_label('', source, self.selected)
        with self.assertRaises(MaintenanceError):
            validate_label('', {}, ['api', 'api'])


if __name__ == '__main__':
    unittest.main()
