"""Pure source convergence must not manufacture or weaken live acceptance."""

import copy
from pathlib import Path
import unittest
from unittest import mock

from test_plane_runtime_root_promotion_fixtures import PromotionFixture
from test_plane_runtime_root_stage_fixtures import native_id
from common import MaintenanceError
import root_family as R
import root_promotion as P


class RootPromotionTests(unittest.TestCase):
    def test_all_four_infrastructure_stages_return_detached_secret_free_plans(self):
        for stage in P.VERSIONS:
            with self.subTest(stage=stage):
                fixture = PromotionFixture(stage)
                before = copy.deepcopy(vars(fixture))
                plan = fixture.plan()
                self.assertEqual(plan['stage_id'], stage)
                self.assertFalse(plan['permission_to_apply'])
                self.assertTrue(plan['owner_acceptance_pending'])
                self.assertNotIn('fixture-owned-secret', str(plan))
                self.assertNotIn('outside-private', str(plan))
                for key in ['capture', 'current', 'source', 'intent', 'acceptance']:
                    self.assertEqual(vars(fixture)[key], before[key])
                plan['target_images'].clear()
                self.assertTrue(fixture.intent['target_images'])

    def test_no_io_or_lifecycle_or_path_resolution(self):
        fixture = PromotionFixture()
        with mock.patch.object(R, 'run', side_effect=AssertionError('IO forbidden')), \
             mock.patch.object(R, 'docker_json', side_effect=AssertionError('Docker forbidden')), \
             mock.patch.object(Path, 'resolve', side_effect=AssertionError('filesystem forbidden')), \
             mock.patch.object(Path, 'write_text', side_effect=AssertionError('write forbidden')), \
             mock.patch('builtins.open', side_effect=AssertionError('open forbidden')):
            fixture.plan()
            P.plan_dotenv_update('PLANE_POSTGRES_VERSION=15.7-alpine\n', fixture.intent)

    def test_each_gate_required_and_must_be_explicit_passed_live_evidence(self):
        for name in P.GATES:
            for mutation in ['missing', 'pending', False, 'rehearsal-only', 'bad-evidence', 'source-preparation']:
                with self.subTest(gate=name, mutation=mutation), self.assertRaises(MaintenanceError):
                    fixture = PromotionFixture()
                    gate = fixture.acceptance['gates'][name]
                    if mutation == 'missing':
                        fixture.acceptance['gates'].pop(name)
                    elif mutation == 'rehearsal-only':
                        gate['scope'] = 'rehearsal'
                    elif mutation == 'bad-evidence':
                        gate['evidence_sha256'] = ''
                    else:
                        gate['status'] = mutation
                    fixture.plan()

    def test_readback_and_source_preparation_are_not_acceptance(self):
        for kind in ['reviewed-root-infrastructure-start', 'prepared-not-deployed', 'rehearsal-passed']:
            with self.subTest(kind=kind), self.assertRaises(MaintenanceError):
                fixture = PromotionFixture()
                fixture.acceptance['kind'] = kind
                fixture.plan()

    def test_old_new_stage_checkpoint_capture_and_observation_mix_refused(self):
        for gate_name in P.GATES:
            for field in ['stage_id', 'checkpoint_id', 'observation_id', 'capture_sha256']:
                with self.subTest(gate=gate_name, field=field), self.assertRaises(MaintenanceError):
                    fixture = PromotionFixture()
                    fixture.acceptance['gates'][gate_name][field] = 'old-stage-evidence'
                    fixture.plan()
        for field in ['id', 'stage_id', 'capture_sha256', 'image_ids', 'volume_names']:
            with self.subTest(checkpoint=field), self.assertRaises(MaintenanceError):
                fixture = PromotionFixture()
                fixture.acceptance['checkpoint'][field] = 'old-checkpoint'
                fixture.plan()

    def test_stale_baseline_capture_intent_and_native_version_bindings_refused(self):
        for field in ['capture_sha256', 'current_config_sha256', 'target_images', 'observation_id']:
            with self.subTest(field=field), self.assertRaises(MaintenanceError):
                fixture = PromotionFixture()
                fixture.acceptance[field] = 'stale'
                fixture.plan()
        fixture = PromotionFixture()
        fixture.intent['target_images']['plane-db']['native_version'] = '15.7'
        with self.assertRaises(MaintenanceError):
            fixture.plan()

    def test_release_schema_two_and_five_active_stages_and_deferred_broker(self):
        for mutation in ['schema', 'extra-stage', 'deferred-active', 'missing-deferred']:
            with self.subTest(mutation=mutation), self.assertRaises(MaintenanceError):
                fixture = PromotionFixture()
                manifest = fixture.fixture.manifest
                if mutation == 'schema':
                    manifest['schema_version'] = 1
                elif mutation == 'extra-stage':
                    manifest['stages'].append(copy.deepcopy(manifest['stages'][0]))
                elif mutation == 'deferred-active':
                    manifest['stages'][-1] = manifest['deferred_stages'][0]
                else:
                    manifest['deferred_stages'] = []
                fixture.plan()
        for stage in ['4-app', '6-rabbit-final', 'unknown']:
            with self.subTest(stage=stage), self.assertRaises(MaintenanceError):
                fixture = PromotionFixture()
                fixture.intent['stage_id'] = stage
                fixture.plan()

    def test_foreign_roots_and_scoped_plane_only_inputs_refused(self):
        for config in ['current', 'source']:
            for mutation in ['name', 'scoped', 'remove-role']:
                with self.subTest(config=config, mutation=mutation), self.assertRaises(MaintenanceError):
                    fixture = PromotionFixture()
                    value = getattr(fixture, config)
                    if mutation == 'name':
                        value['name'] = 'ops-board-rehearsal-copy'
                    elif mutation == 'scoped':
                        value['services'] = {k: v for k, v in value['services'].items() if k in R.ROLES}
                    else:
                        value['services'].pop('migrator')
                    fixture.plan()

    def test_all_unselected_services_and_top_level_resources_stay_exact(self):
        for role in ['api', 'migrator', 'plane-mq', 'homepage', 'clickhouse']:
            for field, value in [('image', 'new-image'), ('command', ['changed']),
                                 ('environment', {'OWNED_SECRET': 'rotated'}), ('runtime', 'nvidia'),
                                 ('volumes', [{'source': 'foreign', 'target': '/data'}])]:
                with self.subTest(role=role, field=field), self.assertRaises(MaintenanceError):
                    fixture = PromotionFixture()
                    fixture.source['services'][role][field] = value
                    fixture.plan()
        for section in ['volumes', 'networks', 'secrets', 'configs', 'x-foreign']:
            with self.subTest(section=section), self.assertRaises(MaintenanceError):
                fixture = PromotionFixture()
                fixture.source.setdefault(section, {})['foreign'] = {'name': 'new'}
                fixture.plan()

    def test_target_mount_runtime_command_ports_secrets_and_networks_protected(self):
        changes = {'command': ['changed'], 'entrypoint': ['changed'], 'runtime': 'nvidia',
                   'privileged': True, 'volumes': [], 'ports': [{'target': 5432, 'published': '9999'}],
                   'networks': {'outside-net': None}, 'restart': 'no', 'secrets': ['outside-secret'],
                   'user': '0', 'working_dir': '/other', 'healthcheck': {'test': ['false']}}
        for field, value in changes.items():
            with self.subTest(field=field), self.assertRaises(MaintenanceError):
                fixture = PromotionFixture()
                fixture.source['services']['plane-db'][field] = value
                fixture.plan()
        for key in ['SECRET_KEY', 'POSTGRES_PASSWORD', 'UNRELATED']:
            with self.subTest(env=key), self.assertRaises(MaintenanceError) as error:
                fixture = PromotionFixture()
                fixture.source['services']['plane-db']['environment'][key] = 'private-do-not-print'
                fixture.plan()
            self.assertNotIn('private-do-not-print', str(error.exception))

    def test_tag_id_metadata_platform_and_actual_provenance_are_bound(self):
        for mutation in ['image-id', 'metadata', 'platform', 'workdir', 'paths', 'role-paths', 'job-history']:
            with self.subTest(mutation=mutation), self.assertRaises(MaintenanceError):
                fixture = PromotionFixture()
                role = 'plane-db'
                ref = fixture.source['services'][role]['image']
                contract = fixture.capture['contracts'][role]
                if mutation == 'image-id':
                    fixture.intent['target_images'][role]['image_id'] = 'sha256:' + 'f' * 64
                elif mutation == 'metadata':
                    fixture.fixture.images[ref] = copy.deepcopy(fixture.fixture.images[ref])
                    fixture.fixture.images[ref]['Config']['Cmd'] = ['wrong']
                elif mutation == 'platform':
                    fixture.fixture.images[ref]['Architecture'] = 'arm64'
                elif mutation == 'workdir':
                    contract['config']['Labels'][R.PREFIX + 'project.working_dir'] = '/foreign'
                elif mutation == 'paths':
                    fixture.capture['config_files'] = ['/foreign/compose.yaml']
                elif mutation == 'role-paths':
                    fixture.capture['role_config_files'][role] = [str(R.REPO / 'compose.yaml'), str(R.REPO / 'foreign.yaml')]
                else:
                    fixture.capture['contracts']['migrator'].pop('job_timestamps')
                fixture.rebind_capture()
                fixture.plan()

    def test_outside_identity_image_start_restart_running_and_completeness(self):
        for field in ['image', 'started', 'running', 'restarts', 'project', 'service', 'identity', 'omit']:
            with self.subTest(field=field), self.assertRaises(MaintenanceError):
                fixture = PromotionFixture()
                outside = fixture.acceptance['gates']['outside_exact']
                identifier = next(iter(outside['after']))
                if field == 'identity':
                    outside['after'][native_id('replacement')] = outside['after'].pop(identifier)
                elif field == 'omit':
                    outside['before'].pop(identifier)
                    outside['after'].pop(identifier)
                else:
                    outside['after'][identifier][field] = 'changed'
                fixture.plan()

    def test_never_created_outside_jobs_are_not_invented_from_source_profiles(self):
        fixture = PromotionFixture()
        outside = fixture.acceptance['gates']['outside_exact']
        for identifier, row in list(outside['before'].items()):
            if row['service'] in {'init-clickhouse', 'signoz-telemetrystore-migrator'}:
                outside['before'].pop(identifier)
                outside['after'].pop(identifier)
        fixture.acceptance['outside_baseline_sha256'] = P.fingerprint(outside['before'])
        fixture.plan()

    def test_defaults_unset_env_legacy_overrides_and_command_equivalence(self):
        fixture = PromotionFixture()
        # Actual IMAGE_VERSION is retained legacy metadata, intentionally not
        # the new image default. Source must express it, not silently lose it.
        for config in [fixture.source, fixture.capture['declared']]:
            config['services']['plane-db']['environment']['IMAGE_VERSION'] = 'old'
        fixture.capture['contracts']['plane-db']['config']['Env']['IMAGE_VERSION'] = 'old'
        fixture.capture['config']['services']['plane-db']['environment']['IMAGE_VERSION'] = 'old'
        fixture.rebind_capture()
        fixture.plan()
        fixture.source['services']['plane-db']['environment'].pop('IMAGE_VERSION')
        with self.assertRaisesRegex(MaintenanceError, 'environment'):
            fixture.plan()
        fixture = PromotionFixture('5-storage')
        fixture.source['services']['plane-minio']['command'] = 'server /export --console-address ":9090"'
        fixture.plan()
        fixture.source['services']['plane-minio']['command'] = ['server', '/foreign']
        with self.assertRaisesRegex(MaintenanceError, 'command'):
            fixture.plan()

    def test_fingerprint_and_malformed_input_errors_are_secret_safe(self):
        for value in [float('nan'), {'private-do-not-print': object()}]:
            with self.assertRaises(MaintenanceError) as error:
                P.fingerprint(value)
            self.assertNotIn('private-do-not-print', str(error.exception))
        fixture = PromotionFixture()
        fixture.capture['contracts']['plane-db'].pop('host')
        with self.assertRaises(MaintenanceError):
            fixture.plan()

    def test_stale_native_changes_refused_for_every_accepted_role(self):
        for role in R.ROLES:
            for field in ['env', 'command', 'runtime', 'provenance', 'mounts', 'networks']:
                with self.subTest(role=role, field=field), self.assertRaises(MaintenanceError):
                    fixture = PromotionFixture()
                    contract = fixture.capture['contracts'][role]
                    if field == 'env':
                        contract['config']['Env']['UNRELATED'] = 'private-do-not-print'
                    elif field == 'command':
                        contract['config']['Cmd'] = ['different']
                    elif field == 'runtime':
                        contract['host']['Runtime'] = 'foreign'
                    elif field == 'provenance':
                        contract['config']['Labels'][R.PREFIX + 'project'] = 'foreign'
                    elif field == 'mounts':
                        contract['mounts']['/foreign'] = {'Destination': '/foreign', 'RW': True, 'Type': 'bind', 'Source': '/foreign'}
                    else:
                        contract['networks'].append('foreign')
                    fixture.plan()

    def test_rebound_native_runtime_mismatch_is_not_source_equivalence(self):
        fixture = PromotionFixture()
        fixture.capture['contracts']['plane-db']['host']['Runtime'] = 'runsc'
        fixture.rebind_capture()
        with self.assertRaisesRegex(MaintenanceError, 'execution runtime'):
            fixture.plan()

    def test_broker_hostname_must_be_explicit_and_exact_when_promoted(self):
        for value in [None, '', 'foreign']:
            with self.subTest(value=value), self.assertRaises(MaintenanceError):
                fixture = PromotionFixture('6-rabbit-bridge')
                fixture.source['services']['plane-mq']['hostname'] = value
                fixture.plan()

    def test_historical_creation_paths_survive_source_convergence(self):
        fixture = PromotionFixture('3-cache')
        paths = [str(R.REPO / 'compose.yaml'), str(R.REPO / 'stacks/plane/maintenance/stage3-db.yaml')]
        fixture.capture['role_config_files']['plane-db'] = paths
        fixture.capture['contracts']['plane-db']['config']['Labels'][R.PREFIX + 'project.config_files'] = ','.join(paths)
        fixture.rebind_capture()
        fixture.plan()
        self.assertEqual(fixture.capture['role_config_files']['plane-db'], paths)

    def test_app_cohort_cannot_change_during_infrastructure_promotion(self):
        for roles in [{'api'}, {'web', 'space', 'admin', 'live', 'api', 'worker', 'beat-worker', 'migrator', 'proxy'}]:
            with self.subTest(roles=roles), self.assertRaises(MaintenanceError):
                fixture = PromotionFixture()
                for role in roles:
                    fixture.source['services'][role]['image'] = 'unapproved-app:v1.4.2'
                fixture.plan()

    def test_storage_can_only_make_the_retained_anonymous_volume_explicit(self):
        fixture = PromotionFixture('5-storage')
        before = fixture.capture['contracts']['plane-minio']['mounts']
        self.assertEqual(fixture.fixture.images[fixture.source['services']['plane-minio']['image']]['Config']['Volumes'], {'/data': {}})
        fixture.plan()
        self.assertEqual(fixture.capture['contracts']['plane-minio']['mounts'], before)
        for mutation in ['name', 'unselected', 'target', 'readonly', 'extra-resource']:
            with self.subTest(mutation=mutation), self.assertRaises(MaintenanceError):
                fixture = PromotionFixture('5-storage')
                key = next(iter(fixture.source['volumes'].keys() - fixture.current['volumes'].keys()))
                mount = fixture.source['services']['plane-minio']['volumes'][0]
                if mutation == 'name':
                    fixture.source['volumes'][key]['name'] = 'foreign'
                elif mutation == 'unselected':
                    fixture.source['services']['api']['volumes'].append(copy.deepcopy(mount))
                elif mutation == 'target':
                    mount['target'] = '/foreign'
                elif mutation == 'readonly':
                    mount['read_only'] = True
                else:
                    fixture.source['volumes']['foreign'] = {'name': 'new'}
                fixture.plan()

    def test_exact_records_do_not_coerce_booleans_to_integers(self):
        fixture = PromotionFixture()
        fixture.source['services']['api']['deploy']['replicas'] = True
        with self.assertRaises(MaintenanceError):
            fixture.plan()
        fixture = PromotionFixture()
        outside = fixture.acceptance['gates']['outside_exact']
        outside['after'][next(iter(outside['after']))]['running'] = 1
        with self.assertRaises(MaintenanceError):
            fixture.plan()


if __name__ == '__main__':
    unittest.main()
