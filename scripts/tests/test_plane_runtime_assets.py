"""Asset acceptance must prove bytes, MIME, ownership and a native task effect."""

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
spec = importlib.util.spec_from_file_location('plane_runtime_assets', ROOT / 'stacks/plane/maintenance/runtime/assets.py')
A = importlib.util.module_from_spec(spec)
spec.loader.exec_module(A)
from common import MaintenanceError


def inventory():
    return {'assets': [{'id': 'asset', 'asset': 'workspace/file.txt', 'created_by': 'owner',
                        'is_uploaded': True, 'attributes': {'name': 'file.txt', 'type': 'text/plain', 'size': 8},
                        'storage_metadata': {'ContentType': 'text/plain', 'ContentLength': 8}}],
            'objects': [{'key': 'workspace/file.txt', 'bytes': 8, 'sha256': 'digest', 'content_type': 'text/plain'}]}


class AssetTests(unittest.TestCase):
    def check(self, value):
        return A.uploaded(value, asset_id='asset', name='file.txt', mime='text/plain', size=8, sha256='digest', owner_id='owner')

    def test_real_metadata_owner_attributes_and_object_are_all_required(self):
        self.assertTrue(self.check(inventory())['real_metadata_task_side_effect'])
        mutations = [lambda v: v['assets'].clear(), lambda v: v['assets'][0].update(created_by='other'),
                     lambda v: v['assets'][0].update(is_uploaded=False),
                     lambda v: v['assets'][0]['attributes'].update(type='application/octet-stream'),
                     lambda v: v['assets'][0].update(storage_metadata={}),
                     lambda v: v['assets'][0]['storage_metadata'].update(ContentLength=9),
                     lambda v: v['objects'][0].update(sha256='wrong'),
                     lambda v: v['objects'][0].update(content_type='text/html')]
        for mutate in mutations:
            value = inventory()
            mutate(value)
            with self.assertRaises(MaintenanceError):
                self.check(value)

    def test_only_additions_preserve_old_objects_duplicates_and_loss_fail(self):
        old = inventory()
        new = copy.deepcopy(old)
        new['objects'].append({'key': 'new', 'bytes': 1, 'sha256': 'new', 'content_type': 'image/png'})
        self.assertEqual(A.preserve_objects(old, new), {'prior_objects_preserved': 1})
        for value in [{'objects': []}, {'objects': old['objects'] * 2}]:
            with self.assertRaises(MaintenanceError):
                A.preserve_objects(old, value)

    def test_denials_are_native_and_never_accept_redirect_or_success(self):
        with tempfile.TemporaryDirectory() as folder:
            family = mock.Mock(folder=Path(folder))
            good = {'anonymous_api_post': 401, 'unsigned_object_get': 403, 'unsigned_proxy_get': 403}
            family.shell.return_value = good
            self.assertEqual(A.deny_anonymous(family, 'asset'), good)
            for key in good:
                family.shell.return_value = good | {key: 200}
                with self.assertRaises(MaintenanceError):
                    A.deny_anonymous(family, 'asset')


if __name__ == '__main__':
    unittest.main()
