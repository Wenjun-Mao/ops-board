"""Synthetic source-convergence inputs only, never real maintenance receipts."""

import copy

from test_plane_runtime_root_stage_fixtures import StageFixture, metadata, native_id
from deployment import GROUPS
import root_family as R
import root_stage_contract as S
import root_promotion as P
import root_app_promotion as A


class AppPromotionFixture:
    def __init__(self):
        self.fixture = f = StageFixture()
        required_env = {key: 'fixture-owned-secret-' + key for key in A.REQUIRED_ENV}
        required_env['DATABASE_URL'] = 'postgresql://owned:fixture@plane-db/plane'
        required_env[A.RATE] = '10/minute'
        paths = [str(R.REPO / 'compose.yaml'), str(R.REPO / 'stacks/plane/maintenance/stage3-db.yaml'),
                 str(R.REPO / 'stacks/plane/maintenance/stage3-cache.yaml')]
        provenance = {role: paths if role in {'plane-db', 'plane-redis'} else paths[:1] for role in R.ROLES}
        for role in R.ROLES:
            row = f.actor(f.containers, role)
            row['Config']['Labels'][R.PREFIX + 'project.config_files'] = ','.join(provenance[role])
            if role in S.BACKENDS:
                env = {k: v for k, v in required_env.items() if k != A.RATE}
                f.declared['services'][role]['environment'].update(env)
                row['Config']['Env'].extend(k + '=' + v for k, v in env.items()
                                           if not any(x.startswith(k + '=') for x in row['Config']['Env']))
                row['Config']['Env'] = [x if not x.startswith('SECRET_KEY=') else
                                       'SECRET_KEY=' + env['SECRET_KEY'] for x in row['Config']['Env']]
            if role in {'plane-db', 'plane-redis'}:
                ref = 'postgres:15.19-alpine' if role == 'plane-db' else 'valkey/valkey:7.2.14-alpine'
                image = metadata(ref, 'old')
                f.images[ref] = f.images[image['Id']] = image
                f.declared['services'][role]['image'] = row['Config']['Image'] = ref
                row['Image'] = row['Config']['Labels'][R.PREFIX + 'image'] = image['Id']
        f.old = R.capture_contracts(f.containers, f.declared, f.images, config_files=paths,
                                    role_config_files=provenance)
        inputs = f.inputs('4-app')
        backend = f.images.pop(inputs['approved_backend'])
        f.images.pop(backend['Id'])
        backend['Id'] = A.BACKEND_ID
        backend['Config']['Labels'].update({'org.ops-board.upload-contract': 'empty-mime-sanitized-txt-v1',
                                          'org.ops-board.upstream-release': 'v1.4.2'})
        f.images[A.BACKEND_TAG] = f.images[A.BACKEND_ID] = backend
        inputs['approved_backend'] = A.BACKEND_TAG
        for role in S.BACKENDS:
            inputs['approved_images'][role] = inputs['candidate_declared']['services'][role]['image'] = A.BACKEND_TAG
            inputs['candidate_declared']['services'][role]['environment'][A.RATE] = required_env[A.RATE]
        transition = S.plan_stage_transition(**inputs)
        self.rows, _ = f.recreate(transition)
        for row in self.rows:
            if row['Config']['Labels'][R.PREFIX + 'service'] == 'migrator':
                row['State'].update(Status='exited', Running=False, Pid=0,
                                    StartedAt='2026-10-12T13:00:05.123456789Z',
                                    FinishedAt='2026-10-12T13:00:05.123456790Z')
            else:
                row['State'].update(Status='running', Running=True, Pid=42, FinishedAt='')
        review = transition.review()
        self.capture = R.capture_contracts(self.rows, review['declared'], f.images,
            config_files=review['config_files'], role_config_files=review['role_config_files'])
        for config in [self.capture['declared'], self.capture['config']]:
            config[A.EXTENSION] = copy.deepcopy(required_env)
        self.current = copy.deepcopy(f.declared)
        self.source = copy.deepcopy(review['declared'])
        for role in S.BACKENDS:
            self.source['services'][role]['image'] = A.BACKEND_ID
        outside = {}
        for role in sorted({name for group in GROUPS.values() for name in group} - R.ROLES):
            service = {'image': 'outside-' + role, 'environment': {'OWNED_SECRET': 'outside-private'},
                       'command': ['exact-command'], 'volumes': [], 'networks': {'default': None}}
            for config in [self.current, self.source]:
                config['services'][role] = copy.deepcopy(service)
            outside[native_id('outside-' + role)] = {'image': 'sha256:' + native_id('outside-image-' + role),
                'started': '2026-10-12T12:00:00Z', 'running': True, 'restarts': 0,
                'project': 'ops-board', 'service': role}
        for config in [self.current, self.source]:
            config['volumes']['outside-data'] = {'name': 'ops-board_outside-data'}
            config['secrets']['outside-secret'] = {'file': '/fixture/owned-secret'}
            config['networks']['outside-net'] = {'name': 'ops-board_outside-net'}
        self.intent = {'stage_id': '4-app', 'version_key': 'APP_RELEASE', 'old_value': 'v1.3.1',
                       'new_value': 'v1.4.2', 'old_backend_reference': 'makeplane/plane-backend:v1.3.1',
                       'new_backend_reference': A.BACKEND_ID, 'checkpoint_id': 'synthetic-app-checkpoint',
                       'observation_id': 'synthetic-app-observation', 'target_images': {
                           role: {'reference': self.source['services'][role]['image'],
                                  'image_id': self.capture['contracts'][role]['image'], 'native_version': 'v1.4.2'}
                           for role in A.APPS}}
        self.acceptance = {'schema_version': 1, 'kind': 'accepted-live-root-application-stage',
                           'project': 'ops-board', 'target_images': copy.deepcopy(self.intent['target_images']),
                           'current_config_sha256': P.fingerprint(self.current)}
        self.acceptance.update({key: self.intent[key] for key in ['stage_id', 'checkpoint_id', 'observation_id']})
        self.acceptance['capture_sha256'] = P.fingerprint(self.capture)
        self.acceptance['checkpoint'] = {'id': self.intent['checkpoint_id'], 'stage_id': '4-app',
            'capture_sha256': self.acceptance['capture_sha256'],
            'image_ids': {role: contract['image'] for role, contract in self.capture['contracts'].items()},
            'volume_names': sorted({mount['Name'] for c in self.capture['contracts'].values()
                                   for mount in c['mounts'].values() if mount['Type'] == 'volume'})}
        self.acceptance['gates'] = {key: self.proof(key) for key in A.GATES}
        self.acceptance['gates']['outside_exact'].update(before=outside, after=copy.deepcopy(outside))
        self.acceptance['outside_baseline_sha256'] = P.fingerprint(outside)
        job = f.actor(self.rows, 'migrator')
        self.acceptance['gates']['schema_job'].update(
            native={key: copy.deepcopy(job[key]) for key in ['Id', 'Image', 'RestartCount']}
                   | {'State': {key: job['State'][key] for key in A.STATE_KEYS}},
            native_preservation=self.proof('preservation') | {'kind': 'operator-reviewed-native-preservation',
                'migrator_id': job['Id'], 'image_id': job['Image'],
                'job_timestamps': copy.deepcopy(self.capture['contracts']['migrator']['job_timestamps']),
                **{key: True for key in A.PRESERVATION_FLAGS}})
        self.acceptance['gates']['attachment_policy'].update(
            broad_mime_enabled=False, proofs={key: self.proof(key) for key in A.ATTACHMENT_FLAGS},
            **{key: True for key in A.ATTACHMENT_FLAGS})

    def proof(self, name):
        return {'status': 'passed', 'scope': 'live-root', 'evidence_sha256': native_id('synthetic-' + name),
                **{key: self.acceptance[key] for key in A.BINDING_KEYS}}

    def plan(self):
        return A.plan_root_app_promotion(self.capture, self.current, self.source, self.fixture.images,
            manifest=self.fixture.manifest, intent=self.intent, acceptance=self.acceptance)

    def rebind(self):
        """Rebind synthetic attestations solely for deeper rejection tests."""
        digest = P.fingerprint(self.capture)
        self.acceptance['capture_sha256'] = self.acceptance['checkpoint']['capture_sha256'] = digest
        self.acceptance['current_config_sha256'] = P.fingerprint(self.current)
        for gate in self.acceptance['gates'].values():
            gate['capture_sha256'] = digest
        self.acceptance['gates']['schema_job']['native_preservation']['capture_sha256'] = digest
        for proof in self.acceptance['gates']['attachment_policy']['proofs'].values():
            proof['capture_sha256'] = digest
