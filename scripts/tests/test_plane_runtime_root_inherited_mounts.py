"""Frozen source/physical retention proof, synthetic inputs and no lifecycle."""

import copy
import json
from pathlib import Path
import unittest
from unittest import mock

from test_plane_runtime_root_stage_fixtures import R, S, StageFixture
from common import MaintenanceError
from root_stage_start_contract import effective_declaration


class InheritedMountTests(unittest.TestCase):
    def setUp(self):
        self.f = StageFixture()
        self.inputs = self.f.inputs('5-storage')
        self.transition = S.plan_stage_transition(**self.inputs)
        self.data = json.loads(self.transition._payload)

    def proof(self, data):
        return S.RootStageTransition(R.frozen(data)).creation_declaration()

    def reject_changes(self, mutations):
        for name, mutate in mutations:
            data = copy.deepcopy(self.data)
            mutate(data)
            with self.subTest(change=name), self.assertRaises(MaintenanceError):
                self.proof(data)

    def test_implicit_source_retains_exact_physical_alias_and_returns_detached_source(self):
        before = R.frozen(self.data)
        result = self.transition.creation_declaration()
        review = self.transition.review()
        self.assertEqual(result, review['declared'])
        self.assertEqual(result['services']['plane-minio']['volumes'],
                         [{'type': 'volume', 'source': 'uploads', 'target': '/export'}])
        retained = next(m for m in review['creation_sources']['services']['plane-minio']['volumes']
                        if m['target'] == '/data')
        alias = retained['source']
        self.assertEqual(review['config']['volumes'][alias], {'name': 'c' * 64})
        self.assertNotIn(alias, result['volumes'])
        self.assertNotEqual(effective_declaration(review), result)
        self.assertEqual(R.frozen(self.data), before)
        result['services']['plane-minio']['volumes'].clear()
        self.assertEqual(self.transition.creation_declaration(), review['declared'])
        self.assertFalse(review['permission_to_start'])

    def test_proof_is_generic_for_another_image_inherited_infrastructure_target(self):
        f = StageFixture()
        role = 'plane-redis'
        f.declared['services'][role]['volumes'] = []
        del f.declared['volumes'][role + '-data']
        row = f.actor(f.containers, role)
        f.images[row['Image']]['Config']['Volumes'] = {'/data': {}}
        row['Config']['Volumes'] = {'/data': {}}
        row['Mounts'][0].update(Name='a' * 64, Source='/var/lib/docker/volumes/' + 'a' * 64 + '/_data', Mode='')
        f.old = R.capture_contracts(f.containers, f.declared, f.images)
        inputs = f.inputs('3-cache')
        f.images[inputs['approved_images'][role]]['Config']['Volumes'] = {'/data': {}}
        transition = S.plan_stage_transition(**inputs)
        self.assertEqual(transition.creation_declaration(), transition.review()['declared'])

    def test_explicit_authored_equivalent_preserves_syntax_even_without_target_volume_default(self):
        f = StageFixture()
        retained = next(m for m in f.old['config']['services']['plane-minio']['volumes'] if m['target'] == '/data')
        alias = retained['source']
        f.declared['volumes'][alias] = copy.deepcopy(f.old['config']['volumes'][alias])
        authored = retained | {'volume': {'nocopy': True}}
        f.declared['services']['plane-minio']['volumes'].append(authored)
        f.old = R.capture_contracts(f.containers, f.declared, f.images)
        inputs = f.inputs('5-storage')
        f.images[inputs['approved_images']['plane-minio']]['Config']['Volumes'] = {}
        transition = S.plan_stage_transition(**inputs)
        result = transition.creation_declaration()
        self.assertEqual(result, transition.review()['declared'])
        self.assertIn(authored, result['services']['plane-minio']['volumes'])
        self.assertEqual(effective_declaration(transition.review()), result)
        rows, ids = f.recreate(transition)
        transition.admit_prestart(rows, recreated_ids=ids)
        data = json.loads(transition._payload)
        data['review']['declared']['services']['plane-minio']['volumes'] = [
            m for m in data['review']['declared']['services']['plane-minio']['volumes'] if m['target'] != '/data']
        with self.assertRaises(MaintenanceError):
            self.proof(data)

    def test_exact_reference_id_config_and_platform_metadata_are_required(self):
        old_ref = self.data['old']['declared']['services']['plane-minio']['image']
        new_ref = self.data['review']['declared']['services']['plane-minio']['image']
        mutations = []
        for ref in [old_ref, new_ref]:
            identifier = self.data['metadata'][ref]['Id']
            mutations.extend([
                (ref + ' missing reference', lambda d, r=ref: d['metadata'].pop(r)),
                (ref + ' missing ID', lambda d, i=identifier: d['metadata'].pop(i)),
                (ref + ' ref ID', lambda d, r=ref: d['metadata'][r].update(Id='sha256:' + 'f' * 64)),
                (ref + ' ID ID', lambda d, i=identifier: d['metadata'][i].update(Id='sha256:' + 'f' * 64)),
                (ref + ' config', lambda d, r=ref: d['metadata'][r]['Config'].update(User='foreign')),
                (ref + ' OS', lambda d, r=ref: d['metadata'][r].update(Os='windows')),
                (ref + ' ID arch', lambda d, i=identifier: d['metadata'][i].update(Architecture='arm64'))])
        mutations.extend([
            ('target binding ID', lambda d: d['review']['target_images']['plane-minio'].update(id='sha256:' + 'f' * 64)),
            ('target binding ref', lambda d: d['review']['target_images']['plane-minio'].update(reference='foreign')),
            ('source image ref', lambda d: d['old']['declared']['services']['plane-minio'].update(image='foreign')),
            ('candidate image ref', lambda d: d['review']['declared']['services']['plane-minio'].update(image='foreign'))])
        self.reject_changes(mutations)

    def test_optional_volume_metadata_can_be_absent_on_images_without_inherited_mounts(self):
        data = copy.deepcopy(self.data)
        for image in data['metadata'].values():
            if image['Config'].get('Volumes') == {}:
                image['Config'].pop('Volumes', None)
        self.assertEqual(self.proof(data), self.data['review']['declared'])

    def test_missing_or_malformed_whole_image_config_still_refuses(self):
        ref = self.data['old']['declared']['services']['admin']['image']
        identifier = self.data['metadata'][ref]['Id']
        for value in [None, [], '']:
            data = copy.deepcopy(self.data)
            for key in [ref, identifier]:
                data['metadata'][key]['Config'] = value
            with self.subTest(config=value), self.assertRaises(MaintenanceError):
                self.proof(data)
        data = copy.deepcopy(self.data)
        for key in [ref, identifier]:
            data['metadata'][key].pop('Config')
        with self.assertRaises(MaintenanceError):
            self.proof(data)

    def test_missing_old_or_target_volume_and_malformed_volume_metadata_refuse(self):
        mutations = []
        for key in ['old', 'review']:
            ref = self.data[key]['declared']['services']['plane-minio']['image']
            identifier = self.data['metadata'][ref]['Id']
            for value in [{}, None, [], ['/data'], {'/data': None}, {'/data': {'unexpected': True}},
                          {'relative': {}}, {'/data/': {}}, {'//data': {}}, {'/data': {}, '/new': {}}]:
                def mutate(d, r=ref, i=identifier, v=value):
                    for meta in [d['metadata'][r], d['metadata'][i]]:
                        meta['Config']['Volumes'] = copy.deepcopy(v)
                mutations.append((key + ' Volumes ' + repr(value), mutate))
            def missing(d, r=ref, i=identifier):
                for meta in [d['metadata'][r], d['metadata'][i]]:
                    meta['Config'].pop('Volumes')
            mutations.append((key + ' missing Volumes', missing))
        self.reject_changes(mutations)

    def test_old_inherited_physical_mount_is_canonical_and_exact(self):
        changes = [{'Name': 'named'}, {'Name': 'C' * 64}, {'Destination': '/other'}, {'RW': False}, {'RW': 1},
                   {'Driver': 'foreign'}, {'Mode': 'ro'}, {'Propagation': 'rprivate'}, {'Type': 'bind'},
                   {'Source': '/foreign'}, {'Source': '/var/lib/docker/volumes/../' + 'c' * 64 + '/_data'},
                   {'unknown': True}]
        self.reject_changes([(repr(value), lambda d, v=value: d['old']['contracts']['plane-minio']['mounts']['/data'].update(v))
                             for value in changes])

    def test_normalized_creation_graph_cannot_drift_or_collide(self):
        def retained(d, section):
            return next(m for m in d['review'][section]['services']['plane-minio']['volumes'] if m['target'] == '/data')
        mutations = []
        for section in ['config', 'creation_sources']:
            for change in [{'target': '/new'}, {'source': 'uploads'}, {'read_only': True}, {'read_only': 0},
                           {'type': 'bind'}, {'volume': {'nocopy': True}}, {'unknown': 'field'}]:
                mutations.append((section + repr(change), lambda d, s=section, c=change: retained(d, s).update(c)))
            mutations.append((section + ' duplicate', lambda d, s=section:
                              d['review'][s]['services']['plane-minio']['volumes'].append(copy.deepcopy(retained(d, s)))))
            mutations.append((section + ' alias name', lambda d, s=section:
                              d['review'][s]['volumes'][retained(d, s)['source']].update(name='f' * 64)))
            mutations.append((section + ' alias options', lambda d, s=section:
                              d['review'][s]['volumes'][retained(d, s)['source']].update(external=True)))
            mutations.append((section + ' extra alias', lambda d, s=section:
                              d['review'][s]['volumes'].update(extra={'name': 'f' * 64})))
            mutations.append((section + ' foreign mount', lambda d, s=section:
                              d['review'][s]['services']['plane-minio']['volumes'].append(
                                  {'type': 'volume', 'source': 'uploads', 'target': '/new', 'read_only': False})))
        alias = retained(self.data, 'config')['source']
        mutations.extend([
            ('old alias collision', lambda d: d['old']['config']['volumes'][alias].update(name='plane_uploads')),
            ('old alias options', lambda d: d['old']['config']['volumes'][alias].update(unknown=True)),
            ('creation unknown field', lambda d: d['review']['creation_sources'].update(unknown=True)),
            ('review unknown field', lambda d: d['review'].update(unknown=True))])
        self.reject_changes(mutations)

    def test_authored_mounts_secrets_untouched_roles_and_protected_source_remain_exact(self):
        role = self.data['review']['declared']['services']['plane-minio']
        self.assertEqual(len(role['volumes']), 1)
        mutations = [
            ('authored RW', lambda d: d['review']['declared']['services']['plane-minio']['volumes'][0].update(read_only=True)),
            ('authored options', lambda d: d['review']['declared']['services']['plane-minio']['volumes'][0].update(volume={'nocopy': True})),
            ('authored missing source', lambda d: d['review']['declared']['services']['plane-minio']['volumes'][0].pop('source')),
            ('authored extra', lambda d: d['review']['declared']['services']['plane-minio']['volumes'].append(
                {'type': 'volume', 'source': 'uploads', 'target': '/data'})),
            ('authored duplicate', lambda d: d['review']['declared']['services']['plane-minio']['volumes'].append(copy.deepcopy(role['volumes'][0]))),
            ('secret target collision', lambda d: d['review']['declared']['services']['plane-minio'].update(
                secrets=[{'source': 'owned', 'target': '/data'}])),
            ('secret authority', lambda d: d['review']['declared']['secrets']['owned'].update(file='/foreign')),
            ('untouched source', lambda d: d['review']['declared']['services']['api'].update(user='foreign')),
            ('untouched normalized', lambda d: d['review']['config']['services']['api'].update(user='foreign')),
            ('protected source', lambda d: d['review']['declared']['services']['plane-minio'].update(privileged=True)),
            ('protected unknown null', lambda d: d['review']['declared']['services']['plane-minio'].update(unknown=None)),
            ('protected replicas bool', lambda d: d['review']['declared']['services']['plane-minio']['deploy'].update(replicas=True)),
            ('source resource', lambda d: d['review']['declared']['volumes']['uploads'].update(name='foreign')),
            ('permission', lambda d: d['review'].update(permission_to_start=True)),
            ('old IDs', lambda d: d['review']['old_ids'].update(**{'plane-minio': 'f' * 64})),
            ('creation paths', lambda d: d['review']['config_files'].append('/foreign'))]
        self.reject_changes(mutations)

    def test_authored_secret_collision_in_old_capture_refuses(self):
        f = StageFixture()
        f.declared['services']['plane-minio']['secrets'] = [{'source': 'owned', 'target': '/data'}]
        # Mutating the frozen payload rather than capturing an invalid native graph.
        data = copy.deepcopy(self.data)
        data['old']['declared'] = f.declared
        with self.assertRaises(MaintenanceError):
            self.proof(data)

    def test_proof_never_resolves_sources_or_invokes_native_io(self):
        with mock.patch.object(R, 'run', side_effect=AssertionError('native IO forbidden')), \
             mock.patch.object(R, 'docker_json', side_effect=AssertionError('Docker forbidden')), \
             mock.patch.object(R, 'config_paths', side_effect=AssertionError('path IO forbidden')), \
             mock.patch.object(Path, 'resolve', side_effect=AssertionError('path resolution forbidden')), \
             mock.patch.object(Path, 'read_text', side_effect=AssertionError('file read forbidden')), \
             mock.patch.object(R.Deployment, 'resolve_config', side_effect=AssertionError('source IO forbidden')):
            self.transition.creation_declaration()

    def test_initial_infrastructure_start_keeps_raw_source_and_normalized_physical_identity(self):
        rows, ids = self.f.recreate(self.transition)
        prestart = self.transition.admit_prestart(rows, recreated_ids=ids)
        row = self.f.actor(rows, 'plane-minio')
        row['State'].update(Status='running', Running=True, Pid=123, StartedAt='2026-10-12T20:00:00Z')
        result = self.transition.admit_started_infrastructure(prestart, rows)
        review = self.transition.review()
        self.assertEqual(result['capture']['declared'], review['declared'])
        self.assertEqual(result['capture']['config']['volumes'], self.f.old['config']['volumes'])
        self.assertEqual(result['capture']['contracts']['plane-minio']['mounts'],
                         self.f.old['contracts']['plane-minio']['mounts'])
        self.assertEqual(prestart['capture']['declared'], review['declared'])
        self.assertFalse(result['permission_to_resume_writers'])
        for target in ['/data', '/export']:
            wrong = copy.deepcopy(rows)
            physical = next(m for m in self.f.actor(wrong, 'plane-minio')['Mounts'] if m['Destination'] == target)
            physical.update(Name='f' * 64, Source='/var/lib/docker/volumes/' + 'f' * 64 + '/_data')
            with self.subTest(target=target), self.assertRaises(MaintenanceError):
                self.transition.admit_started_infrastructure(prestart, wrong)

    def test_native_postcreate_wrong_physical_name_source_target_rw_and_options_refuse(self):
        rows, ids = self.f.recreate(self.transition)
        for target in ['/data', '/export']:
            for changes in [{'Name': 'f' * 64}, {'Source': '/foreign'}, {'Destination': '/foreign'},
                            {'RW': False}, {'Mode': 'ro'}, {'unknown': True}]:
                wrong = copy.deepcopy(rows)
                physical = next(m for m in self.f.actor(wrong, 'plane-minio')['Mounts'] if m['Destination'] == target)
                physical.update(changes)
                with self.subTest(target=target, changes=changes), self.assertRaises(MaintenanceError):
                    self.transition.admit_prestart(wrong, recreated_ids=ids)


if __name__ == '__main__':
    unittest.main()
