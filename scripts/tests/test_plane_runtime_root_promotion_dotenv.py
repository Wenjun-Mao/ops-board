"""Version-only byte-preserving dotenv plans; no real dotenv files are read."""

import copy
import unittest

from test_plane_runtime_root_promotion_fixtures import PromotionFixture
from common import MaintenanceError
import root_promotion as P


class DotenvPromotionTests(unittest.TestCase):
    def test_preserves_secrets_comments_unrelated_whitespace_quotes_crlf_and_eof(self):
        fixture = PromotionFixture()
        for quote in ['', "'", '"']:
            for newline in ['\n', '\r\n']:
                for end in ['', newline]:
                    with self.subTest(quote=quote, newline=newline, eof=end):
                        prefix = newline.join(['# owned comment  ', 'SECRET_KEY="private#keep=exact"',
                            'DATABASE_URL=postgresql://private:secret@plane-db/plane', 'UNRELATED = unusual  ']) + newline
                        line = 'PLANE_POSTGRES_VERSION=' + quote + '15.7-alpine' + quote + '\t  # retain comment  '
                        suffix = newline + 'PLANE_VALKEY_VERSION=7.2.11-alpine' + end
                        text = prefix + line + suffix
                        result = P.plan_dotenv_update(text, fixture.intent)
                        self.assertEqual(result, prefix + line.replace('15.7-alpine', '15.19-alpine') + suffix)

    def test_each_stage_updates_only_its_existing_named_version_key(self):
        for stage in P.VERSIONS:
            with self.subTest(stage=stage):
                intent = PromotionFixture(stage).intent
                text = 'UNRELATED=private\n' + intent['version_key'] + '=' + intent['old_value'] + '\nTAIL=exact'
                result = P.plan_dotenv_update(text, intent)
                self.assertEqual(result, 'UNRELATED=private\n' + intent['version_key'] + '=' + intent['new_value'] + '\nTAIL=exact')

    def test_missing_duplicate_ambiguous_and_interpolated_assignments_refused(self):
        fixture = PromotionFixture()
        valid = 'PLANE_POSTGRES_VERSION=15.7-alpine\n'
        variants = ['', '# ' + valid, valid + valid, valid + 'export ' + valid,
                    'export ' + valid, ' ' + valid, 'PLANE_POSTGRES_VERSION =15.7-alpine\n',
                    'PLANE_POSTGRES_VERSION= 15.7-alpine\n', 'PLANE_POSTGRES_VERSION=\n',
                    'PLANE_POSTGRES_VERSION=${PRIVATE}\n', 'PLANE_POSTGRES_VERSION="15.7-alpine\n',
                    'PLANE_POSTGRES_VERSION=15.7-alpine#ambiguous\n', 'PLANE_POSTGRES_VERSION\n',
                    'PRIVATE="multiline\n' + valid + 'tail"\n',
                    "PRIVATE='multiline\n" + valid + "tail'\n"]
        for text in variants:
            with self.subTest(text=text), self.assertRaises(MaintenanceError) as error:
                P.plan_dotenv_update(text, fixture.intent)
            self.assertNotIn('PRIVATE', str(error.exception))

    def test_comments_and_similarly_named_keys_are_not_duplicates(self):
        intent = PromotionFixture().intent
        text = '# PLANE_POSTGRES_VERSION=old\nPLANE_POSTGRES_VERSION_MORE=exact\nPLANE_POSTGRES_VERSION=15.7-alpine\n'
        self.assertEqual(P.plan_dotenv_update(text, intent),
                         '# PLANE_POSTGRES_VERSION=old\nPLANE_POSTGRES_VERSION_MORE=exact\nPLANE_POSTGRES_VERSION=15.19-alpine\n')

    def test_non_dotenv_line_separators_are_ambiguous(self):
        intent = PromotionFixture().intent
        for separator in ['\v', '\f', '\x1c', '\x1d', '\x1e', '\x85', '\u2028', '\u2029']:
            with self.subTest(separator=repr(separator)), self.assertRaises(MaintenanceError):
                P.plan_dotenv_update('PRIVATE=exact' + separator + 'PLANE_POSTGRES_VERSION=15.7-alpine', intent)

    def test_secret_key_rotation_wrong_stage_and_stale_values_refused_without_values(self):
        intent = PromotionFixture().intent
        for changes in [{'version_key': 'SECRET_KEY'}, {'stage_id': '4-app'},
                        {'new_value': '4.3.6-management-alpine'}, {'old_value': 'private-do-not-print'}]:
            with self.subTest(changes=changes), self.assertRaises(MaintenanceError) as error:
                changed = copy.deepcopy(intent)
                changed.update(changes)
                P.plan_dotenv_update('SECRET_KEY=private-do-not-print\nPLANE_POSTGRES_VERSION=15.7-alpine', changed)
            self.assertNotIn('private-do-not-print', str(error.exception))


if __name__ == '__main__':
    unittest.main()
