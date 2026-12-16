"""Named native default initialization, never broad running-contract tolerance."""

import copy
import unittest

from test_plane_runtime_root_stage_fixtures import S, StageFixture
from common import MaintenanceError
import root_family as R
from root_stage_start_contract import effective_declaration


class StartContractTests(unittest.TestCase):
    def fixture(self, stage='3-db'):
        f = StageFixture()
        transition = S.plan_stage_transition(**f.inputs(stage))
        created, ids = f.recreate(transition)
        role = transition.review()['target_services'][0]
        db = f.actor(created, role)
        db['HostConfig']['OomKillDisable'] = None
        prestart = transition.admit_prestart(created, recreated_ids=ids)
        running = copy.deepcopy(created)
        current = f.actor(running, role)
        current['State'].update(Status='running', Running=True, Pid=123,
                                StartedAt='2026-10-12T20:00:00Z', FinishedAt='')
        current['HostConfig']['OomKillDisable'] = False
        return f, transition, prestart, running

    def test_every_infrastructure_stage_uses_the_same_retained_creation_mount_contract(self):
        for stage in ['3-db', '3-cache', '5-storage', '6-rabbit-bridge']:
            with self.subTest(stage=stage):
                f, transition, prestart, running = self.fixture(stage)
                result = transition.admit_started_infrastructure(prestart, running)
                self.assertEqual(result['capture']['declared'], transition.review()['declared'])
                if stage == '5-storage':
                    old = f.old['contracts']['plane-minio']['mounts']
                    self.assertEqual(result['capture']['contracts']['plane-minio']['mounts'], old)
                    bad = copy.deepcopy(running)
                    f.actor(bad, 'plane-minio')['Mounts'][0]['Name'] = 'f' * 64
                    with self.assertRaises(MaintenanceError):
                        transition.admit_started_infrastructure(prestart, bad)

    def test_authored_mount_syntax_is_not_rewritten_by_generated_defaults(self):
        f = StageFixture()
        inputs = f.inputs('3-cache')
        transition = S.plan_stage_transition(**inputs)
        review = transition.review()
        generated = review['creation_sources']['services']['plane-redis']['volumes'][0]
        generated['read_only'] = False
        generated.pop('volume', None)
        self.assertEqual(effective_declaration(review), review['declared'])
        self.assertEqual(effective_declaration(review)['services']['plane-redis']['volumes'],
                         review['declared']['services']['plane-redis']['volumes'])

    def test_authored_compose_secret_is_not_a_new_inherited_mount(self):
        f = StageFixture()
        review = S.plan_stage_transition(**f.inputs('4-app')).review()
        self.assertEqual(effective_declaration(review), review['declared'])
        secret = next(m for m in review['creation_sources']['services']['api']['volumes']
                      if m['target'] == '/run/secrets/owned')
        for changes in [{'source': '/foreign'}, {'read_only': False}, {'type': 'volume'}]:
            altered = copy.deepcopy(review)
            mount = next(m for m in altered['creation_sources']['services']['api']['volumes']
                         if m['target'] == secret['target'])
            mount.update(changes)
            with self.subTest(changes=changes), self.assertRaises(MaintenanceError):
                effective_declaration(altered)

    def test_only_oom_unset_to_false_is_bound_and_other_roles_remain_exact(self):
        f, transition, prestart, running = self.fixture()
        result = transition.admit_started_infrastructure(prestart, running)
        self.assertEqual(result['default_initializations'], [
            {'role': 'plane-db', 'field': 'OomKillDisable', 'before': None, 'after': False}])
        self.assertIsNone(prestart['capture']['contracts']['plane-db']['host']['OomKillDisable'])
        self.assertFalse(result['permission_to_resume_writers'])
        self.assertTrue(result['native_data_catalog_proof_required'])

    def test_true_oom_other_host_image_id_source_and_retries_refuse(self):
        f, transition, prestart, running = self.fixture()
        for mutate in [lambda c: c['HostConfig'].update(OomKillDisable=True),
                       lambda c: c['HostConfig'].update(Privileged=True),
                       lambda c: c.update(Image='sha256:'+'e'*64),
                       lambda c: c.update(RestartCount=1),
                       lambda c: c['State'].update(Pid=0)]:
            actual = copy.deepcopy(running)
            mutate(f.actor(actual, 'plane-db'))
            with self.assertRaises(MaintenanceError):
                transition.admit_started_infrastructure(prestart, actual)
        actual = copy.deepcopy(running)
        f.actor(actual, 'api')['State'].update(Running=True, Status='running', Pid=456)
        with self.assertRaises(MaintenanceError):
            transition.admit_started_infrastructure(prestart, actual)

    def test_oom_false_to_unset_is_also_only_a_named_default_representation(self):
        f, transition, prestart, running = self.fixture()
        prestart['capture']['contracts']['plane-db']['host']['OomKillDisable'] = False
        f.actor(running, 'plane-db')['HostConfig']['OomKillDisable'] = None
        result = transition.admit_started_infrastructure(prestart, running)
        self.assertEqual(result['default_initializations'], [
            {'role': 'plane-db', 'field': 'OomKillDisable', 'before': False, 'after': None}])


if __name__ == '__main__':
    unittest.main()
