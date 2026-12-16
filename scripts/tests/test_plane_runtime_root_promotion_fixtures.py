"""Synthetic promotion evidence only; never receipts for actual Root acceptance."""

import copy

from test_plane_runtime_root_stage_fixtures import StageFixture, native_id
from deployment import GROUPS
import root_family as R
import root_stage_contract as S
import root_promotion as P
from root_stage_start_contract import effective_declaration


class PromotionFixture:
    def __init__(self, stage='3-db'):
        self.fixture = fixture = StageFixture()
        self.inputs = fixture.inputs(stage)
        transition = S.plan_stage_transition(**self.inputs)
        containers, _ = fixture.recreate(transition)
        self.containers = containers
        for actual in containers:
            if actual['Config']['Labels'][R.PREFIX + 'service'] != 'migrator':
                actual['State'].update(Status='running', Running=True, Pid=123, FinishedAt='')
                actual['State']['Health'] = {'Status': 'healthy'}
        review = transition.review()
        # Legacy promotion tests make retention explicit without rewriting
        # the authored /export declaration into normalized physical syntax.
        declared = effective_declaration(review) if stage == '5-storage' else review['declared']
        self.capture = R.capture_contracts(containers, declared, fixture.images,
            config_files=review['config_files'], role_config_files=review['role_config_files'])
        self.current = copy.deepcopy(fixture.declared)
        self.source = copy.deepcopy(declared)
        outside = {}
        for role in sorted({name for group in GROUPS.values() for name in group} - R.ROLES):
            service = {'image': 'outside-' + role, 'environment': {'OWNED_SECRET': 'outside-private'},
                       'command': ['exact-command'], 'volumes': [], 'networks': {'default': None}}
            for config in [self.current, self.source]:
                config['services'][role] = copy.deepcopy(service)
            outside[native_id('outside-' + role)] = {'image': 'sha256:' + native_id('outside-image-' + role),
                'started': '2026-10-12T12:00:00Z', 'running': True, 'restarts': 0,
                'project': 'ops-board', 'service': role}
        # Non-Plane resources must be protected before scoping.
        for config in [self.current, self.source]:
            config['volumes']['outside-data'] = {'name': 'ops-board_outside-data'}
            config['secrets']['outside-secret'] = {'file': '/fixture/owned-secret'}
            config['networks']['outside-net'] = {'name': 'ops-board_outside-net'}
        key, new, native, role = P.VERSIONS[stage]
        old = fixture.manifest['baseline'][key]
        if stage == '5-storage':
            old = fixture.declared['services'][role]['image']
        target = {'reference': self.inputs['approved_images'][role],
                  'image_id': self.capture['contracts'][role]['image'], 'native_version': native}
        self.intent = {'stage_id': stage, 'version_key': key, 'old_value': old, 'new_value': new,
                       'checkpoint_id': 'synthetic-checkpoint-' + stage, 'observation_id': 'synthetic-observation',
                       'target_images': {role: target}}
        self.acceptance = {'schema_version': 1, 'kind': 'accepted-live-root-infrastructure-stage',
                           'project': 'ops-board', 'target_images': copy.deepcopy(self.intent['target_images'])}
        self.acceptance.update({key: self.intent[key] for key in ['stage_id', 'checkpoint_id', 'observation_id']})
        self.acceptance['capture_sha256'] = P.fingerprint(self.capture)
        self.acceptance['current_config_sha256'] = P.fingerprint(self.current)
        self.acceptance['checkpoint'] = {'id': self.intent['checkpoint_id'], 'stage_id': stage,
            'capture_sha256': self.acceptance['capture_sha256'],
            'image_ids': {name: c['image'] for name, c in self.capture['contracts'].items()},
            'volume_names': sorted({m['Name'] for c in self.capture['contracts'].values()
                                    for m in c['mounts'].values() if m['Type'] == 'volume'})}
        self.acceptance['gates'] = {name: dict(status='passed', scope='live-root', evidence_sha256=native_id(name),
            **{key: self.acceptance[key] for key in ['stage_id', 'checkpoint_id', 'observation_id', 'capture_sha256']})
            for name in P.GATES}
        self.acceptance['gates']['outside_exact'].update(before=outside, after=copy.deepcopy(outside))
        self.acceptance['outside_baseline_sha256'] = P.fingerprint(outside)

    def plan(self):
        return P.plan_root_promotion(self.capture, self.current, self.source, self.fixture.images,
            manifest=self.fixture.manifest, intent=self.intent, acceptance=self.acceptance)

    def rebind_capture(self):
        """Rebind synthetic attestations only to exercise deeper validation."""
        digest = P.fingerprint(self.capture)
        self.acceptance['capture_sha256'] = digest
        self.acceptance['checkpoint']['capture_sha256'] = digest
        for gate in self.acceptance['gates'].values():
            gate['capture_sha256'] = digest
