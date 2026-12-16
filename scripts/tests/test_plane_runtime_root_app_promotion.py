"""App source convergence: exact source/native image/env/runtime boundaries."""

import copy
from pathlib import Path
import unittest
from unittest import mock

from test_plane_runtime_root_app_promotion_fixtures import AppPromotionFixture
from common import MaintenanceError
import root_family as R
import root_promotion as P
import root_app_promotion as A


class RootAppPromotionTests(unittest.TestCase):
    def test_exact_nine_role_convergence_is_pure_detached_and_secret_free(self):
        f = AppPromotionFixture()
        before = copy.deepcopy(vars(f))
        with mock.patch.object(R, 'run', side_effect=AssertionError('IO forbidden')), \
             mock.patch.object(R, 'docker_json', side_effect=AssertionError('Docker forbidden')), \
             mock.patch.object(Path, 'resolve', side_effect=AssertionError('filesystem forbidden')), \
             mock.patch.object(Path, 'write_text', side_effect=AssertionError('write forbidden')), \
             mock.patch('builtins.open', side_effect=AssertionError('open forbidden')):
            plan = f.plan()
        self.assertEqual(plan['kind'], 'planned-root-source-promotion')
        self.assertEqual(plan['stage_id'], '4-app')
        self.assertEqual(set(plan['target_images']), A.APPS)
        self.assertFalse(plan['permission_to_apply'])
        self.assertFalse(plan['native_proof_authenticated'])
        self.assertTrue(plan['owner_acceptance_pending'])
        for key in ['capture', 'current', 'source', 'intent', 'acceptance', 'rows']:
            self.assertEqual(getattr(f, key), before[key])
        self.assertEqual(f.fixture.images, before['fixture'].images)
        self.assertNotIn('fixture-owned-secret', str(plan))
        self.assertNotIn('outside-private', str(plan))
        self.assertNotIn('environment', str(plan))
        plan['target_images']['api']['image_id'] = 'changed'
        self.assertEqual(f.intent['target_images']['api']['image_id'], A.BACKEND_ID)

    def test_mixed_historical_creation_paths_and_labels_are_retained_verbatim(self):
        f = AppPromotionFixture()
        self.assertNotEqual(f.capture['role_config_files']['plane-db'], f.capture['role_config_files']['api'])
        self.assertNotEqual(f.capture['role_config_files']['plane-mq'], f.capture['role_config_files']['api'])
        before = copy.deepcopy(f.capture)
        f.plan()
        self.assertEqual(f.capture, before)
        f.capture['role_config_files']['api'] = f.capture['config_files'][:1]
        f.rebind()
        with self.assertRaises(MaintenanceError):
            f.plan()

    def test_exact_intent_roles_versions_selectors_and_references_required(self):
        changes = {'stage_id': '3-cache', 'version_key': 'PLANE_APP_TARGET_RELEASE',
                   'old_value': 'v1.2.0', 'new_value': 'v1.4.3', 'old_backend_reference': A.BACKEND_TAG,
                   'new_backend_reference': 'makeplane/plane-backend:v1.4.2',
                   'checkpoint_id': '', 'observation_id': None}
        for key, value in changes.items():
            with self.subTest(key=key), self.assertRaises(MaintenanceError):
                f = AppPromotionFixture()
                f.intent[key] = value
                f.plan()
        for role in A.APPS:
            for key, value in [('reference', 'makeplane/plane-backend:v1.4.2'),
                               ('image_id', 'sha256:' + 'f' * 64), ('native_version', 'v1.3.1')]:
                with self.subTest(role=role, key=key), self.assertRaises(MaintenanceError):
                    f = AppPromotionFixture()
                    f.intent['target_images'][role][key] = value
                    f.acceptance['target_images'] = copy.deepcopy(f.intent['target_images'])
                    f.plan()
        for mutation in ['missing-role', 'extra-role', 'missing-field', 'extra-field']:
            with self.subTest(mutation=mutation), self.assertRaises(MaintenanceError):
                f = AppPromotionFixture()
                if mutation == 'missing-role':
                    f.intent['target_images'].pop('api')
                elif mutation == 'extra-role':
                    f.intent['target_images']['plane-db'] = copy.deepcopy(f.intent['target_images']['api'])
                elif mutation == 'missing-field':
                    f.intent.pop('old_backend_reference')
                else:
                    f.intent['extra'] = 'unapproved'
                f.plan()

    def test_missing_derived_metadata_platform_or_provenance_never_falls_back(self):
        for mutation in ['missing-derived', 'missing-tag', 'missing-old', 'platform', 'os',
                         'reference-id-config', 'upload-label', 'release-label', 'same-old-bytes']:
            with self.subTest(mutation=mutation), self.assertRaises(MaintenanceError):
                f = AppPromotionFixture()
                images = f.fixture.images
                if mutation.startswith('missing'):
                    key = {'missing-derived': A.BACKEND_ID, 'missing-tag': A.BACKEND_TAG,
                           'missing-old': f.current['services']['api']['image']}[mutation]
                    images.pop(key)
                elif mutation == 'platform':
                    images[A.BACKEND_ID]['Architecture'] = 'arm64'
                elif mutation == 'os':
                    images[A.BACKEND_ID]['Os'] = 'windows'
                elif mutation == 'reference-id-config':
                    images[A.BACKEND_TAG] = copy.deepcopy(images[A.BACKEND_TAG])
                    images[A.BACKEND_TAG]['Config']['Cmd'] = ['wrong']
                elif mutation.endswith('label'):
                    key = 'org.ops-board.upload-contract' if mutation == 'upload-label' else 'org.ops-board.upstream-release'
                    images[A.BACKEND_ID]['Config']['Labels'][key] = 'wrong'
                else:
                    images[f.current['services']['api']['image']] = images[A.BACKEND_ID]
                f.plan()

    def test_backend_tag_or_official_substitution_in_planned_source_refused(self):
        for role in A.BACKENDS:
            for ref in [A.BACKEND_TAG, 'makeplane/plane-backend:v1.4.2', 'sha256:' + 'f' * 64]:
                with self.subTest(role=role, ref=ref), self.assertRaises(MaintenanceError):
                    f = AppPromotionFixture()
                    f.source['services'][role]['image'] = ref
                    f.plan()

    def test_full_root_exact_services_resources_extensions_and_outside_roles(self):
        for config_name in ['current', 'source']:
            for mutation in ['foreign-name', 'scoped', 'missing-app', 'extra-service']:
                with self.subTest(config=config_name, mutation=mutation), self.assertRaises(MaintenanceError):
                    f = AppPromotionFixture()
                    config = getattr(f, config_name)
                    if mutation == 'foreign-name':
                        config['name'] = 'ops-board-rehearsal'
                    elif mutation == 'scoped':
                        config['services'] = {k: v for k, v in config['services'].items() if k in R.ROLES}
                    elif mutation == 'missing-app':
                        config['services'].pop('migrator')
                    else:
                        config['services']['extra'] = copy.deepcopy(config['services']['api'])
                    f.plan()
        for section in ['volumes', 'networks', 'secrets', 'configs', 'x-unknown', 'unknown']:
            with self.subTest(section=section), self.assertRaises(MaintenanceError):
                f = AppPromotionFixture()
                f.source.setdefault(section, {})['extra'] = {'name': 'foreign'}
                f.plan()
        for role in (R.ROLES - A.APPS) | {'homepage', 'clickhouse'}:
            for key, value in [('image', 'wrong'), ('hostname', 'wrong'), ('command', ['changed']),
                               ('environment', {'PRIVATE': 'never-print'}),
                               ('volumes', [{'type': 'volume', 'source': 'outside-data', 'target': '/foreign'}])]:
                with self.subTest(role=role, field=key), self.assertRaises(MaintenanceError):
                    f = AppPromotionFixture()
                    f.source['services'][role][key] = value
                    f.plan()

    def test_all_app_commands_mounts_env_security_and_resources_are_protected(self):
        changes = {'command': ['changed'], 'entrypoint': ['changed'], 'volumes': [], 'runtime': 'runsc',
                   'privileged': True, 'ports': [{'target': 8000, 'published': '9999'}],
                   'networks': {'foreign': None}, 'secrets': ['foreign'], 'user': '0',
                   'working_dir': '/foreign', 'hostname': 'foreign', 'healthcheck': {'test': ['false']},
                   'depends_on': {'foreign': {'condition': 'service_started'}}, 'restart': 'no',
                   'deploy': {'replicas': 2}, 'profiles': ['other'], 'mem_limit': 1}
        for role in A.APPS:
            for field, value in changes.items():
                if field == 'volumes' and not f_has_volume(role):
                    value = [{'type': 'volume', 'source': 'outside-data', 'target': '/new'}]
                with self.subTest(role=role, field=field), self.assertRaises(MaintenanceError):
                    f = AppPromotionFixture()
                    f.source['services'][role][field] = value
                    f.plan()
            for key in ['SECRET_KEY', 'DATABASE_URL', 'UNRELATED', A.RATE]:
                with self.subTest(role=role, env=key), self.assertRaises(MaintenanceError) as error:
                    f = AppPromotionFixture()
                    f.source['services'][role]['environment'][key] = 'private-do-not-print'
                    f.plan()
                self.assertNotIn('private-do-not-print', str(error.exception))

    def test_exact_extension_retirement_is_optional_and_not_a_broad_x_ignore(self):
        f = AppPromotionFixture()
        self.assertNotIn(A.EXTENSION, f.source)
        self.assertIn(A.EXTENSION, f.capture['declared'])
        f.plan()
        f.current[A.EXTENSION] = copy.deepcopy(f.capture['declared'][A.EXTENSION])
        f.rebind()
        f.plan()
        f.source[A.EXTENSION] = copy.deepcopy(f.current[A.EXTENSION])
        f.plan()
        f = AppPromotionFixture()
        for config in [f.capture['declared'], f.capture['config']]:
            config.pop(A.EXTENSION)
        f.rebind()
        f.plan()
        for section in ['declared', 'config']:
            for key in A.REQUIRED_ENV:
                for mutation in ['missing', 'changed', 'empty', 'null']:
                    with self.subTest(section=section, key=key, mutation=mutation), self.assertRaises(MaintenanceError):
                        f = AppPromotionFixture()
                        value = f.capture[section][A.EXTENSION]
                        if mutation == 'missing':
                            value.pop(key)
                        else:
                            value[key] = {'changed': 'private-do-not-print', 'empty': '', 'null': None}[mutation]
                        f.rebind()
                        f.plan()
        for config_name in ['current', 'source']:
            with self.subTest(config=config_name), self.assertRaises(MaintenanceError):
                f = AppPromotionFixture()
                getattr(f, config_name)[A.EXTENSION] = copy.deepcopy(f.capture['declared'][A.EXTENSION]) | {'extra': 'secret'}
                f.rebind()
                f.plan()
        f = AppPromotionFixture()
        f.capture['declared']['x-unknown'] = {'private': 'never-print'}
        f.capture['config']['x-unknown'] = {'private': 'never-print'}
        f.rebind()
        with self.assertRaises(MaintenanceError):
            f.plan()

    def test_rate_requires_only_exact_accepted_addition_and_no_policy_change(self):
        f = AppPromotionFixture()
        for role in A.BACKENDS:
            f.current['services'][role]['environment'][A.RATE] = '10/minute'
        f.rebind()
        f.plan()
        for role in A.BACKENDS:
            f = AppPromotionFixture()
            f.current['services'][role]['environment'][A.RATE] = '5/minute'
            f.rebind()
            with self.assertRaises(MaintenanceError):
                f.plan()
        f = AppPromotionFixture()
        for config in [f.capture['declared'], f.capture['config'], f.source]:
            for role in A.BACKENDS:
                config['services'][role]['environment'][A.RATE] = '5/minute'
            if A.EXTENSION in config:
                config[A.EXTENSION][A.RATE] = '5/minute'
        for role in A.BACKENDS:
            f.capture['contracts'][role]['config']['Env'][A.RATE] = '5/minute'
        f.rebind()
        with self.assertRaises(MaintenanceError):
            f.plan()

    def test_infrastructure_public_planner_still_refuses_app_intent(self):
        f = AppPromotionFixture()
        intent = {k: v for k, v in f.intent.items() if not k.endswith('backend_reference')}
        with self.assertRaisesRegex(MaintenanceError, 'separate derived-backend'):
            P.plan_root_promotion(f.capture, f.current, f.source, f.fixture.images,
                                 manifest=f.fixture.manifest, intent=intent, acceptance=f.acceptance)


def f_has_volume(role):
    return role not in {'proxy', 'beat-worker'}


if __name__ == '__main__':
    unittest.main()
