"""Strict native config-export parsing without Docker or secret disclosure."""

import base64
import importlib.util
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts/maintenance'))
spec = importlib.util.spec_from_file_location('storage_config', ROOT / 'stacks/plane/maintenance/runtime/storage_config.py')
C = importlib.util.module_from_spec(spec)
spec.loader.exec_module(C)


def record(text):
    return {'status': 'success', 'value': base64.b64encode(text.encode()).decode()}


class ConfigTests(unittest.TestCase):
    def test_exact_active_values_comments_and_named_subsystems(self):
        value = C.active(record('# identity_openid config_url=""\n# MINIO_PRIVATE=private\n'
                                'site name="café 中文" region=""\n'
                                'identity_openid:owned config_url="https://owned" client_secret="private:@"\n'))
        self.assertEqual(value, {'site': {'name': 'café 中文', 'region': ''},
                                 'identity_openid:owned': {'config_url': 'https://owned', 'client_secret': 'private:@'}})

    def test_rejects_unknown_shape_and_duplicate_declarations(self):
        for text in ['', '# inactive only', 'identity_openid key="unterminated',
                     'site a=1 a=2', 'site a=1\nsite a=1', 'site malformed',
                     'site =private', 'site', 'unexpected/subsystem a=1']:
            with self.subTest(text=text), self.assertRaises(C.MaintenanceError):
                C.active(record(text))
        for value in [{'status': 'error', 'value': 'YQ=='},
                      {'status': 'success', 'value': '/w=='},
                      {'status': 'success', 'value': 'bad'},
                      {'status': 'success', 'value': 'YQ==', 'extra': True}]:
            with self.assertRaises(C.MaintenanceError) as error:
                C.active(value)
            self.assertEqual(str(error.exception), 'Native private storage config export is unsupported')


if __name__ == '__main__':
    unittest.main()
