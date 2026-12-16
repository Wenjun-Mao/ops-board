"""Exact storage state and empty-region discovery measurement contracts."""

import importlib.util
import json
import os
from pathlib import Path
import sys
import types
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts/maintenance'))
sys.path.insert(0, str(ROOT / 'stacks/plane/maintenance/runtime'))
spec = importlib.util.spec_from_file_location('plane_storage_inventory', ROOT / 'stacks/plane/maintenance/runtime/storage_inventory.py')
S = importlib.util.module_from_spec(spec)
spec.loader.exec_module(S)
from common import MaintenanceError


class InventoryTests(unittest.TestCase):
    def test_empty_region_uses_discovery_default_without_changing_input(self):
        client = mock.Mock(meta=types.SimpleNamespace(region_name='us-east-1'))
        client.list_buckets.return_value = {'Buckets': []}
        boto = types.SimpleNamespace(client=mock.Mock(return_value=client), session=types.SimpleNamespace(Config=mock.Mock()))
        modules = {'boto3': boto, 'botocore.exceptions': types.SimpleNamespace(ClientError=Exception)}
        env = {'AWS_REGION': '', 'AWS_S3_ENDPOINT_URL': 'http://owned-storage:9000',
               'AWS_ACCESS_KEY_ID': 'existing', 'AWS_SECRET_ACCESS_KEY': 'private'}
        with mock.patch.dict(sys.modules, modules), mock.patch.dict(os.environ, {}, clear=True), \
                mock.patch('sys.stdin', mock.Mock(read=lambda: json.dumps(env))), \
                mock.patch('signal.alarm'), mock.patch('builtins.print') as output:
            exec(S.AUDIT, {})
            self.assertEqual(os.environ['AWS_REGION'], '')
        self.assertIsNone(boto.client.call_args.kwargs['region_name'])
        self.assertEqual(json.loads(output.call_args.args[0]), {'buckets': [], 'configured_region': '', 'discovery_region': 'us-east-1'})

    def test_transport_free_metadata_contents_and_version_state_are_exact(self):
        value = {'buckets': [{'bucket': {'Name': 'uploads'}, 'objects': [{'key': 'one', 'sha256': 'same'}],
                             'configuration': {'versioning': {}}, 'multipart': [], 'delete_markers': []}]}
        self.assertEqual(S.match(value, value)['objects'], 1)
        changed = json.loads(json.dumps(value))
        changed['buckets'][0]['objects'][0]['sha256'] = 'different'
        with self.assertRaises(MaintenanceError):
            S.match(value, changed)


if __name__ == '__main__':
    unittest.main()
