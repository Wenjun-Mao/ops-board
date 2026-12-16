"""Application version replacement preserves all credential/configuration bytes."""

import unittest

from test_plane_runtime_root_app_promotion_fixtures import AppPromotionFixture
from common import MaintenanceError
from root_app_promotion import plan_app_dotenv_update


class AppDotenvTests(unittest.TestCase):
    def test_only_existing_version_value_changes(self):
        intent = AppPromotionFixture().intent
        for quote in ['', "'", '"']:
            for ending in ['\n', '\r\n', '']:
                with self.subTest(quote=quote, ending=repr(ending)):
                    before = 'SECRET_KEY=private-do-not-print\r\n' + 'APP_RELEASE=' + quote + 'v1.3.1' + quote + ' # retained' + ending
                    after = plan_app_dotenv_update(before, intent)
                    self.assertEqual(after, before.replace('v1.3.1', 'v1.4.2'))

    def test_missing_duplicate_ambiguous_stale_or_other_intent_fails(self):
        valid = AppPromotionFixture().intent
        for text in ['', 'OTHER=v1.3.1\n', 'APP_RELEASE=v1.3.1\nAPP_RELEASE=v1.3.1\n',
                     'export APP_RELEASE=v1.3.1\n', ' APP_RELEASE=v1.3.1\n',
                     'APP_RELEASE =v1.3.1\n', 'APP_RELEASE=v1.4.2\n',
                     'OTHER="multiline\nAPP_RELEASE=v1.3.1\n']:
            with self.subTest(text=text), self.assertRaises(MaintenanceError):
                plan_app_dotenv_update(text, valid)
        with self.assertRaises(MaintenanceError):
            plan_app_dotenv_update('APP_RELEASE=v1.3.1\n', valid | {'new_value': 'v1.4.3'})


if __name__ == '__main__':
    unittest.main()
