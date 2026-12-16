"""Pure, bounded v1.3.1 -> v1.4.2 application source convergence, not deployment.

Decision: infrastructure promotion retains its one-role contract and exceptions.
This separate contract consumes fresh accepted-live-root-application-stage schema
1 evidence, never initial-ready, phase readback, or rehearsal. It preserves all
13 native contracts/creation labels and the current-stage 11-volume checkpoint,
with exact outside inventory and the six infrastructure-style binding gates.
Only nine images, backend AUTHENTICATION_RATE_LIMIT, and the migrator's manual
profile/nonretry condition may differ from baseline source. No broker hostname,
storage command, persistent resource or lifecycle exception is inherited.

Entrypoint: plan_root_app_promotion(capture, full_current, full_source, images,
manifest=..., intent=..., acceptance=...). Intent has the infrastructure planner's
seven fields plus old_backend_reference/new_backend_reference; APP_RELEASE must
change v1.3.1 -> v1.4.2 and all four new backend references are BACKEND_ID. GUI
target_images use exact official references and all nine native_version values
are v1.4.2. Images contains frozen locally inspected reference AND ID metadata;
missing derived bytes/metadata fails, never falls back to upstream.

Acceptance has the existing baseline/checkpoint/outside/target bindings, but kind
accepted-live-root-application-stage and eight gates. All gates carry status,
scope, stage_id, checkpoint_id, observation_id, capture_sha256, evidence_sha256.
schema_job additionally has native={Id, Image, State, RestartCount} (State is the
exact STATE_KEYS projection of actual inspect), and native_preservation. That
proof has the same gate binding, kind=operator-reviewed-native-preservation,
migrator_id, image_id, job_timestamps, and all PRESERVATION_FLAGS=True; its hash
must equal the preservation gate hash. attachment_policy additionally has all
ATTACHMENT_FLAGS=True, broad_mime_enabled=False and proofs={flag: bound gate}.
Each proof must bind genuine LIVE browser/native policy evidence, not fixtures.

Only exact x-required-app-env may retire on Root include convergence. Its ten
entries must equal every accepted authored/expanded and planned backend env.
All other top fields/extensions and every unselected service remain exact.

Hashes/explicit flags bind operator assertions, not authenticated evidence. Pure
code cannot prove freshness, actual bytes, genuine job execution, outside census
completeness or browser policy results from opaque hashes. The operator must
review fresh captures and authenticate privately retained proofs separately.
Outputs are detached, secret-free plans with NO apply/owner-acceptance authority.
"""

import copy
import re

from common import MaintenanceError
from configuration import APPS, BACKENDS, image_contract
from credentials import environment_values, validate_environment
from deployment import GROUPS
import root_family as R
import root_promotion as P
from root_stage_contract import _image, _stage
from root_app_contract_helpers import state as clean_state

BACKEND_ID = 'sha256:56f9b3452d90b719aecf094639110ff120345e85519a50bffa0fa7a5757594ad'
BACKEND_TAG = 'ops-board/plane-backend:v1.4.2-txt-patch-1'
EXTENSION = 'x-required-app-env'
RATE = 'AUTHENTICATION_RATE_LIMIT'
REQUIRED_ENV = {'SECRET_KEY', 'LIVE_SERVER_SECRET_KEY', 'POSTGRES_PASSWORD',
                'DATABASE_URL', 'AMQP_URL', 'MINIO_ROOT_USER', 'MINIO_ROOT_PASSWORD',
                'AWS_ACCESS_KEY_ID', 'AWS_SECRET_ACCESS_KEY', RATE}
GATES = P.GATES | {'schema_job', 'attachment_policy'}
BINDING_KEYS = {'stage_id', 'checkpoint_id', 'observation_id', 'capture_sha256'}
GATE_KEYS = BINDING_KEYS | {'status', 'scope', 'evidence_sha256'}
PRESERVATION_FLAGS = {'prior_rows_preserved', 'roles_preserved', 'sequences_preserved',
                      'migration_ledger_preserved', 'dynamic_row_changes_reviewed'}
ATTACHMENT_FLAGS = {'genuine_empty_mime_txt_fallback', 'png_roundtrip', 'task_owner_binding',
                    'content_hash_verified', 'negative_policy_denied', 'anonymous_access_denied'}
STATE_KEYS = {'Status', 'Running', 'Paused', 'Restarting', 'Dead', 'OOMKilled',
              'ExitCode', 'Pid', 'Error', 'StartedAt', 'FinishedAt'}


def _official(role, version):
    return 'makeplane/plane-' + ('backend' if role in BACKENDS else
                                 {'web': 'frontend'}.get(role, role)) + ':' + version


def _intent(intent):
    R.require(type(intent) is dict and set(intent) == {
        'stage_id', 'version_key', 'old_value', 'new_value', 'checkpoint_id',
        'observation_id', 'target_images', 'old_backend_reference', 'new_backend_reference'},
        'Exact application source-update intent required')
    R.require(intent['stage_id'] == '4-app' and intent['version_key'] == 'APP_RELEASE'
              and intent['old_value'] == 'v1.3.1' and intent['new_value'] == 'v1.4.2'
              and intent['old_backend_reference'] == _official('api', intent['old_value'])
              and intent['new_backend_reference'] == BACKEND_ID,
              'Application release/backend selector differs from bounded convergence')
    for key in ['checkpoint_id', 'observation_id']:
        R.require(type(intent[key]) is str and re.fullmatch(P.TOKEN, intent[key]),
                  'Explicit current checkpoint and fresh observation identities required')
    targets = intent['target_images']
    R.require(type(targets) is dict and set(targets) == APPS, 'Exactly nine application targets required')
    for role, target in targets.items():
        ref = BACKEND_ID if role in BACKENDS else _official(role, 'v1.4.2')
        R.require(type(target) is dict and set(target) == {'reference', 'image_id', 'native_version'}
                  and target['reference'] == ref and target['native_version'] == 'v1.4.2'
                  and type(target['image_id']) is str and re.fullmatch('sha256:' + P.SHA, target['image_id'])
                  and (role not in BACKENDS or target['image_id'] == BACKEND_ID),
                  'Application target immutable release tuple differs')


def _extension(capture, current, source):
    accepted = capture['declared']
    R.require((EXTENSION in accepted) == (EXTENSION in capture['config']),
              'Accepted extension metadata shape differs')
    envs = [environment_values(config['services'][role].get('environment'))
            for config in [accepted, source, capture['config']] for role in BACKENDS]
    for config in [accepted, capture['config'], current, source]:
        if EXTENSION not in config:
            continue
        value = config[EXTENSION]
        R.require(type(value) is dict and set(value) == REQUIRED_ENV
                  and all(type(v) is str and bool(v) for v in value.values())
                  and all(all(env.get(k) == v for k, v in value.items()) for env in envs),
                  'Required application extension must exactly bind ten accepted backend values')
    R.require(not (EXTENSION in source and EXTENSION not in current),
              'Source cannot introduce application extension metadata')
    R.require(not (EXTENSION in current and EXTENSION not in accepted),
              'Extension retirement requires accepted metadata')


def _full_root(current, source, capture, intent):
    required = {role for group in GROUPS.values() for role in group}
    for config in [current, source]:
        R.require(type(config) is dict and config.get('name') == 'ops-board'
                  and required <= config.get('services', {}).keys(), 'Resolved full Root configuration required')
    _extension(capture, current, source)
    R.require(P._same({k: v for k, v in current.items() if k not in {'services', EXTENSION}},
                      {k: v for k, v in source.items() if k not in {'services', EXTENSION}}),
              'Full Root resource or unknown metadata changed')
    R.require(set(current['services']) == set(source['services']), 'Full Root service set changed')
    for role, before in current['services'].items():
        after = source['services'][role]
        if role not in APPS:
            R.require(P._same(before, after), 'Unselected full Root service changed')
            continue
        R.require(before['image'] == (intent['old_backend_reference'] if role in BACKENDS else
                                     _official(role, intent['old_value'])), 'Baseline application reference differs')
        expected = copy.deepcopy(before)
        expected['image'] = intent['target_images'][role]['reference']
        if role in BACKENDS:
            accepted_env = capture['declared']['services'][role]['environment']
            R.require(type(accepted_env.get(RATE)) is str and accepted_env[RATE] == '10/minute',
                      'Accepted authentication rate differs from explicit application contract')
            env = environment_values(before.get('environment'))
            R.require(RATE not in env or env[RATE] == accepted_env[RATE],
                      'Authentication rate cannot be changed from an existing explicit value')
            expected['environment'] = dict(env) | {RATE: accepted_env[RATE]}
        if role == 'migrator':
            expected['profiles'] = ['manual-jobs']
            expected.setdefault('deploy', {}).setdefault('restart_policy', {})['condition'] = 'none'
        R.require(P._same(expected, after), 'Protected application declaration changed beyond source convergence')
        validate_environment('plane', before, after)


def _bound_proof(proof, binding):
    R.require(type(proof) is dict and proof.get('status') == 'passed' and proof.get('scope') == 'live-root'
              and all(proof.get(k) == v for k, v in binding.items())
              and type(proof.get('evidence_sha256')) is str and re.fullmatch(P.SHA, proof['evidence_sha256']),
              'Native proof unresolved or bound to stale/non-live evidence')


def _application_gates(record, capture):
    binding = {k: record[k] for k in BINDING_KEYS}
    job = record['gates']['schema_job']
    R.require(set(job) == GATE_KEYS | {'native', 'native_preservation'}, 'Exact schema job gate required')
    native = job['native']
    R.require(type(native) is dict and set(native) == {'Id', 'Image', 'State', 'RestartCount'}
              and type(native['State']) is dict and set(native['State']) == STATE_KEYS,
              'Actual schema job native state projection required')
    contract = capture['contracts']['migrator']
    history = {k: native['State'][k] for k in ['StartedAt', 'FinishedAt']}
    R.require(native['Id'] == contract['id'] and native['Image'] == contract['image'] == BACKEND_ID
              and P._same(history, contract['job_timestamps'])
              and P._same(contract['host']['RestartPolicy'], {'Name': 'no', 'MaximumRetryCount': 0}),
              'Schema job identity/image/history or nonretry contract differs')
    clean_state(native, 'exited')
    proof = job['native_preservation']
    _bound_proof(proof, binding)
    R.require(set(proof) == GATE_KEYS | PRESERVATION_FLAGS | {
        'kind', 'migrator_id', 'image_id', 'job_timestamps'}
        and proof['kind'] == 'operator-reviewed-native-preservation'
        and all(proof[k] is True for k in PRESERVATION_FLAGS)
        and proof['migrator_id'] == native['Id'] and proof['image_id'] == native['Image']
        and P._same(proof['job_timestamps'], history)
        and proof['evidence_sha256'] == record['gates']['preservation']['evidence_sha256'],
        'Native preservation proof pending or bound to a different actual job')
    attachment = record['gates']['attachment_policy']
    R.require(set(attachment) == GATE_KEYS | ATTACHMENT_FLAGS | {'broad_mime_enabled', 'proofs'}
              and all(attachment[k] is True for k in ATTACHMENT_FLAGS)
              and attachment['broad_mime_enabled'] is False
              and type(attachment['proofs']) is dict and set(attachment['proofs']) == ATTACHMENT_FLAGS,
              'Genuine attachment fallback/PNG/owner/hash/denial policy proofs required')
    for proof in attachment['proofs'].values():
        _bound_proof(proof, binding)
        R.require(set(proof) == GATE_KEYS, 'Exact attachment policy evidence binding required')


def plan_root_app_promotion(accepted_capture, current_config, source_config, images, *, manifest, intent, acceptance):
    """Calculate a secret-free plan only; authenticate all opaque proofs outside."""
    try:
        _intent(intent)
        _stage(manifest, '4-app', APPS, {r: t['reference'] for r, t in intent['target_images'].items()}, BACKEND_ID)
        volume_names = P._capture(accepted_capture, images)
        _full_root(current_config, source_config, accepted_capture, intent)
        digest = P._acceptance(acceptance, accepted_capture, current_config, intent, volume_names,
                               kind='accepted-live-root-application-stage', gates_required=GATES)
        _application_gates(acceptance, accepted_capture)
        source, accepted = R.scope(source_config), accepted_capture['declared']
        R.require(P._same({k: v for k, v in source.items() if k not in {'services', EXTENSION}},
                          {k: v for k, v in accepted.items() if k not in {'services', EXTENSION}}),
                  'Source resources or unknown metadata differ from accepted Root')
        for role in sorted(R.ROLES):
            contract = accepted_capture['contracts'][role]
            native, declaration = P._native(contract), source['services'][role]
            image = _image(images, declaration['image'], native['Image'])
            expected = copy.deepcopy(accepted['services'][role])
            if role in APPS:
                target = intent['target_images'][role]
                R.require(image['Id'] == target['image_id'], 'Target native immutable tuple differs')
                old = _image(images, current_config['services'][role]['image'])
                R.require(old['Id'] != image['Id'], 'Application promotion requires distinct old/new image bytes')
                if role in BACKENDS:
                    R.require(expected['image'] in {BACKEND_TAG, BACKEND_ID}, 'Accepted backend reference is not approved')
                    labels = image['Config'].get('Labels') or {}
                    R.require(labels.get('org.ops-board.upload-contract') == 'empty-mime-sanitized-txt-v1'
                              and labels.get('org.ops-board.upstream-release') == 'v1.4.2',
                              'Derived backend provenance metadata differs')
                else:
                    R.require(expected['image'] == target['reference'], 'Accepted official application release differs')
                expected['image'] = target['reference']
            R.require(P._same(expected, declaration), 'Source differs from accepted application/runtime declaration')
            validate_environment('plane', current_config['services'][role], declaration)
            R.validate_service(native, declaration, source, image)
            normalized = image_contract(accepted_capture['config']['services'][role], image, image, declaration)
            R.require(P._same(normalized['environment'], native['Config']['Env']),
                      'Source changes accepted effective environment')
        return {'kind': 'planned-root-source-promotion', 'stage_id': '4-app',
                'target_images': copy.deepcopy(intent['target_images']), 'capture_sha256': digest,
                'current_config_sha256': P.fingerprint(current_config), 'source_config_sha256': P.fingerprint(source_config),
                'intent_sha256': P.fingerprint(intent), 'acceptance_sha256': P.fingerprint(acceptance),
                'native_proof_authenticated': False, 'permission_to_apply': False, 'owner_acceptance_pending': True}
    except (KeyError, TypeError, ValueError, AttributeError, UnicodeError):
        raise MaintenanceError('Malformed Root application promotion input; details suppressed') from None


def plan_app_dotenv_update(text, intent):
    """Replace only the existing approved APP_RELEASE value; never add keys."""
    _intent(intent)
    return P._replace_dotenv_value(text, intent['version_key'], intent['old_value'], intent['new_value'])
