"""Pure Phase-4 source convergence, never acceptance, IO or apply permission.

Decision: source promotion consumes an operator's explicit technically accepted
LIVE stage, not a prepared release, initial-start readback or rehearsal receipt.
Each gate must say passed and bind the SAME stage/checkpoint/observation/capture.
The record binds the full baseline, all thirteen native contracts, eleven volume
names, exact target image/native version tuple, and complete outside snapshots.
Opaque evidence hashes reference privately retained proofs; this module cannot
authenticate those proofs or establish freshness. The operator must supply a
fresh observed capture and review the evidence before invoking this calculation.
Per-role historical creation paths remain independent of current source inputs;
source convergence must not rewrite the provenance of existing containers.

Acceptance schema 1: kind='accepted-live-root-infrastructure-stage', project,
stage_id, checkpoint_id, observation_id, capture_sha256, current_config_sha256,
outside_baseline_sha256 (complete pre-stage outside_snapshot() binding),
target_images (same as intent), checkpoint={id, stage_id, capture_sha256,
image_ids, volume_names}, gates={native_readiness, preservation, browser_task,
own_restart, full11_cold_recovery, outside_exact}. Every gate has status, scope,
stage_id, checkpoint_id, observation_id, capture_sha256, evidence_sha256.
outside_exact additionally has before/after outside_snapshot() records.

Intent: stage_id, version_key, old_value, new_value, checkpoint_id,
observation_id, target_images={role: {reference, image_id, native_version}}.
Only infrastructure image/default convergence and the accepted Silo command or
Rabbit hostname may change; unrelated full-Root declarations/resources stay
exact. App promotion requires a separate derived-backend source contract.
An inherited persistent volume may become explicit only at its captured name
and target; this is source representation convergence, never new storage.
Capture/inputs/dotenv results are private and potentially secret-bearing; errors
and the returned promotion summary never include their values. Evidence is
technical acceptance only; owner acceptance remains a separate operator gate.
"""

import copy
import hashlib
from pathlib import PurePosixPath
import re

from common import MaintenanceError
from configuration import image_contract
from credentials import environment_values, validate_environment
from deployment import GROUPS
import root_family as R
from root_stage_contract import CAPTURE_KEYS, _image, _stage

VERSIONS = {
    '3-db': ('PLANE_POSTGRES_VERSION', '15.19-alpine', '15.19', 'plane-db'),
    '3-cache': ('PLANE_VALKEY_VERSION', '7.2.14-alpine', '7.2.14', 'plane-redis'),
    '5-storage': ('PLANE_STORAGE_IMAGE', 'pgsty/silo:RELEASE.2026-09-16T00-00-00Z',
                  'RELEASE.2026-09-16T00-00-00Z', 'plane-minio'),
    '6-rabbit-bridge': ('PLANE_RABBITMQ_VERSION', '4.2.9-management-alpine', '4.2.9', 'plane-mq'),
}
GATES = {'native_readiness', 'preservation', 'browser_task', 'own_restart',
         'full11_cold_recovery', 'outside_exact'}
TOKEN = r'[A-Za-z0-9_.:/@-]+'
SHA = r'[a-f0-9]{64}'


def fingerprint(value):
    """Canonical content binding; never inspect paths or consult live state."""
    try:
        return hashlib.sha256(R.frozen(value).encode('utf-8')).hexdigest()
    except (TypeError, ValueError, UnicodeError):
        raise MaintenanceError('Invalid promotion fingerprint input') from None


def _same(before, after):
    return R.frozen(before) == R.frozen(after)


def _intent(intent):
    R.require(type(intent) is dict and set(intent) == {
        'stage_id', 'version_key', 'old_value', 'new_value', 'checkpoint_id',
        'observation_id', 'target_images'}, 'Exact stage version-update intent required')
    stage = intent['stage_id']
    R.require(type(stage) is str, 'Invalid stage intent')
    R.require(stage != '4-app', 'App promotion needs a separate derived-backend source contract')
    R.require(stage in VERSIONS, 'Unknown or deferred stage cannot be promoted')
    key, version, native, role = VERSIONS[stage]
    R.require(intent['version_key'] == key and intent['new_value'] == version,
              'Version key/value differs from the active stage')
    R.require(type(intent['old_value']) is str and re.fullmatch(TOKEN, intent['old_value'])
              and intent['old_value'] != version, 'Explicit distinct previous version required')
    for key in ['checkpoint_id', 'observation_id']:
        R.require(type(intent[key]) is str and re.fullmatch(TOKEN, intent[key]),
                  'Explicit checkpoint and fresh observation identities required')
    targets = intent['target_images']
    R.require(type(targets) is dict and set(targets) == {role}, 'Exact stage target tuple required')
    target = targets[role]
    R.require(type(target) is dict and set(target) == {'reference', 'image_id', 'native_version'}
              and type(target['reference']) is str
              and type(target['image_id']) is str and re.fullmatch('sha256:' + SHA, target['image_id'])
              and target['native_version'] == native, 'Accepted immutable image/native version tuple differs')
    return stage, role, target


def _paths(paths):
    # Lexical provenance only. Symlink/file/hash checks remain operator gates;
    # Path.resolve() would make this otherwise pure calculation consult disk.
    R.require(type(paths) is list and paths, 'Explicit Root creation provenance required')
    root = PurePosixPath(str(R.REPO))
    for value in paths:
        R.require(type(value) is str, 'Invalid Root creation provenance')
        path = PurePosixPath(value)
        R.require(path.is_absolute() and str(path) == value and '..' not in path.parts
                  and path.is_relative_to(root), 'Foreign or noncanonical Root provenance')
    R.require(paths[0] == str(root / 'compose.yaml') and len(set(paths)) == len(paths),
              'Root compose must lead distinct creation provenance')


def _native(contract):
    """Project existing contract fields for pure validation, not new containers."""
    return {'Id': contract['id'], 'Image': contract['image'], 'Config': contract['config'],
            'HostConfig': contract['host'], 'Mounts': list(contract['mounts'].values()),
            'NetworkSettings': {'Networks': {name: {} for name in contract['networks']}},
            'State': contract.get('job_timestamps', {})}


def _capture(capture, images):
    R.require(type(capture) is dict and set(capture) == CAPTURE_KEYS,
              'Explicit accepted Root capture required')
    R.require(set(capture['contracts']) == R.ROLES
              and set(capture['config']['services']) == R.ROLES
              and set(capture['declared']['services']) == R.ROLES,
              'All thirteen accepted Root roles required')
    _paths(capture['config_files'])
    R.require(set(capture['role_config_files']) == R.ROLES, 'All role creation paths required')
    R.require(R.scope(capture['declared']) == capture['declared']
              and R.scope(capture['config']) == capture['config'], 'Capture is not exact Root scope')
    ids, volumes = set(), set()
    for role in sorted(R.ROLES):
        paths, contract = capture['role_config_files'][role], capture['contracts'][role]
        _paths(paths)
        native = _native(contract)
        R.require(_same(R.contract(native), contract) and contract['id'] not in ids,
                  'Accepted native contract is inconsistent or duplicated')
        ids.add(contract['id'])
        labels = contract['config'].get('Labels') or {}
        expected = {'project': 'ops-board', 'service': role, 'project.working_dir': str(R.REPO),
                    'project.config_files': ','.join(paths)}
        R.require(all(labels.get(R.PREFIX + key) == value for key, value in expected.items())
                  and labels.get(R.PREFIX + 'oneoff', 'False').lower() == 'false'
                  and labels.get(R.PREFIX + 'container-number', '1') == '1',
                  'Accepted native Root ownership/provenance differs')
        image = _image(images, capture['declared']['services'][role]['image'], contract['image'])
        R.require(capture['config']['services'][role]['image'] == image['Id'],
                  'Accepted normalized immutable image differs')
        R.validate_service(native, capture['declared']['services'][role], capture['declared'], image)
        normalized = copy.deepcopy(capture['config']['services'][role])
        R.require(_same(normalized['environment'], contract['config']['Env']),
                  'Accepted expanded native environment differs')
        # Captures contain actual expanded env, not authored unset markers.
        # Restore tombstones only in this validation projection so defaults
        # cannot resurrect a deliberately absent variable.
        for key in environment_values(image['Config'].get('Env')):
            normalized['environment'].setdefault(key, None)
        R.validate_service(native, normalized, capture['config'], image)
        volumes.update(m['Name'] for m in contract['mounts'].values() if m['Type'] == 'volume')
    R.require(len(volumes) == 11, 'Accepted Root must retain all eleven persistent volumes')
    return sorted(volumes)


def _full_root(current, source, role, capture):
    required = {name for group in GROUPS.values() for name in group}
    for value in [current, source]:
        R.require(type(value) is dict and value.get('name') == 'ops-board'
                  and required <= value.get('services', {}).keys(), 'Resolved full Root configuration required')
    R.require(set(current) == set(source), 'Full Root top-level shape changed')
    R.require(set(current['services']) == set(source['services']), 'Full Root service set changed')
    for key in current.keys() - {'services', 'volumes'}:
        R.require(_same(current[key], source[key]), 'Unselected full Root resource/metadata changed')
    old_volumes, new_volumes = current.get('volumes', {}), source.get('volumes', {})
    R.require(old_volumes.keys() <= new_volumes.keys() and all(
        _same(value, new_volumes[key]) for key, value in old_volumes.items()),
        'Existing full Root volume resource changed')
    additions = new_volumes.keys() - old_volumes.keys()
    target_mounts = capture['contracts'][role]['mounts']
    planned_mounts = {mount['target']: mount for mount in source['services'][role].get('volumes', [])}
    R.require(len(planned_mounts) == len(source['services'][role].get('volumes', [])),
              'Duplicated target source mount')
    for key in additions:
        volume = new_volumes[key]
        explicit = [m for m in planned_mounts.values() if m.get('type') == 'volume' and m.get('source') == key]
        R.require(_same(volume, capture['config']['volumes'].get(key)) and len(explicit) == 1
                  and target_mounts.get(explicit[0]['target'], {}).get('Name') == volume.get('name')
                  and all(not any(m.get('source') == key for m in service.get('volumes', []))
                          for name, service in source['services'].items() if name != role),
                  'New resource is not exactly a captured target persistent volume')
    for name, before in current['services'].items():
        after = source['services'][name]
        if name != role:
            R.require(_same(before, after), 'Unselected full Root service changed')
            continue
        allowed = {'image', 'environment'}
        if additions:
            allowed.add('volumes')
            old_mounts = {m['target']: m for m in before.get('volumes', [])}
            R.require(len(old_mounts) == len(before.get('volumes', [])) and
                      all(_same(mount, planned_mounts.get(target)) for target, mount in old_mounts.items())
                      and all(m.get('type') == 'volume' and m.get('source') in additions
                              for target, m in planned_mounts.items() if target not in old_mounts),
                      'Target source changes existing mounts rather than making captured volumes explicit')
        if role == 'plane-minio':
            allowed.add('command')
        if role == 'plane-mq':
            allowed.add('hostname')
        R.require(_same({k: v for k, v in before.items() if k not in allowed},
                        {k: v for k, v in after.items() if k not in allowed}),
                  'Target protected mount/command/runtime declaration changed')
        validate_environment('plane', before, after)


def _acceptance(record, capture, current, intent, volume_names, *,
                kind='accepted-live-root-infrastructure-stage', gates_required=GATES):
    R.require(type(record) is dict and type(record.get('schema_version')) is int
              and record['schema_version'] == 1
              and record.get('kind') == kind
              and record.get('project') == 'ops-board', 'Explicit live technical acceptance required')
    digest = fingerprint(capture)
    binding = {key: intent[key] for key in ['stage_id', 'checkpoint_id', 'observation_id']}
    binding['capture_sha256'] = digest
    R.require(all(record.get(key) == value for key, value in binding.items())
              and record.get('current_config_sha256') == fingerprint(current)
              and record.get('target_images') == intent['target_images'],
              'Acceptance stage/observation/baseline/native tuple binding differs')
    checkpoint = {'id': intent['checkpoint_id'], 'stage_id': intent['stage_id'],
                  'capture_sha256': digest, 'volume_names': volume_names,
                  'image_ids': {role: c['image'] for role, c in capture['contracts'].items()}}
    R.require(_same(record.get('checkpoint'), checkpoint), 'Current-stage full11 checkpoint/cohort differs')
    gates = record.get('gates')
    R.require(type(gates) is dict and set(gates) == gates_required, 'Every explicit live technical gate required')
    for gate in gates.values():
        R.require(type(gate) is dict and gate.get('status') == 'passed' and gate.get('scope') == 'live-root'
                  and all(gate.get(key) == value for key, value in binding.items())
                  and type(gate.get('evidence_sha256')) is str and re.fullmatch(SHA, gate['evidence_sha256']),
                  'Gate unresolved, rehearsal-only or bound to a different stage/checkpoint/capture')
    outside = gates['outside_exact']
    before, after = outside.get('before'), outside.get('after')
    R.require(type(before) is dict and _same(before, after)
              and record.get('outside_baseline_sha256') == fingerprint(before),
              'Outside container inventory is not exact or differs from its baseline binding')
    for identifier, row in before.items():
        R.require(type(identifier) is str and re.fullmatch(SHA, identifier) and type(row) is dict
                  and set(row) == {'image', 'started', 'running', 'restarts', 'project', 'service'}
                  and type(row['image']) is str and re.fullmatch('sha256:' + SHA, row['image'])
                  and type(row['started']) is str and row['started']
                  and type(row['running']) is bool and type(row['restarts']) is int and row['restarts'] >= 0
                  and not (row['project'] == 'ops-board' and row['service'] in R.ROLES),
                  'Invalid outside native snapshot')
    # Resolved profiles may declare jobs never created on this host. Bind the
    # actual complete inventory, rather than inventing those native containers.
    return digest


def plan_root_promotion(accepted_capture, current_config, source_config, images, *, manifest, intent, acceptance):
    """Validate one stage and return secret-free bindings; never apply or write.

    images is frozen reference AND ID metadata, as for capture_contracts().
    current_config/source_config must be full resolve_config() outputs, including
    unselected services/resources. A scoped Plane-only input cannot prove their
    preservation. Caller authenticates evidence, provenance and input freshness.
    """
    try:
        stage, role, target = _intent(intent)
        _stage(manifest, stage, [role], {role: target['reference']}, None)
        volume_names = _capture(accepted_capture, images)
        _full_root(current_config, source_config, role, accepted_capture)
        digest = _acceptance(acceptance, accepted_capture, current_config, intent, volume_names)
        source = R.scope(source_config)
        accepted = accepted_capture['declared']
        R.require(all(_same(source[k], accepted[k]) for k in source.keys() - {'services'}),
                  'Source resources differ from accepted Root')
        old_ref = {'3-db': 'postgres:', '3-cache': 'valkey/valkey:',
                   '5-storage': '', '6-rabbit-bridge': 'rabbitmq:'}[stage] + intent['old_value']
        R.require(current_config['services'][role]['image'] == old_ref,
                  'Baseline image does not match explicit previous version')
        R.require(_image(images, old_ref)['Id'] != target['image_id'],
                  'Accepted stage must select a new immutable image')
        for name in sorted(R.ROLES):
            native = _native(accepted_capture['contracts'][name])
            declaration = source['services'][name]
            image = _image(images, declaration['image'], native['Image'])
            if name == role:
                R.require(declaration['image'] == target['reference'] and image['Id'] == target['image_id'],
                          'Source target is not the accepted immutable tuple')
                if role == 'plane-mq':
                    R.require(declaration.get('hostname') == native['Config']['Hostname'],
                              'Broker source must pin the accepted native hostname')
            # Authored env is NOT the expanded image environment. This validates
            # default inheritance, unset env, explicit legacy overrides and CMD.
            R.validate_service(native, declaration, source, image)
            normalized = image_contract(accepted_capture['config']['services'][name], image, image, declaration)
            R.require(_same(normalized['environment'], native['Config']['Env']),
                      'Source changes accepted effective environment')
            fields = {'image', 'environment', 'command', 'entrypoint', 'user', 'working_dir', 'hostname'}
            R.require(_same({k: v for k, v in declaration.items() if k not in fields},
                            {k: v for k, v in accepted['services'][name].items() if k not in fields}),
                      'Source differs from accepted mount/runtime/service contract')
        return {'kind': 'planned-root-source-promotion', 'stage_id': stage,
                'target_images': copy.deepcopy(intent['target_images']), 'capture_sha256': digest,
                'current_config_sha256': fingerprint(current_config), 'source_config_sha256': fingerprint(source_config),
                'intent_sha256': fingerprint(intent), 'acceptance_sha256': fingerprint(acceptance),
                'permission_to_apply': False, 'owner_acceptance_pending': True}
    except (KeyError, TypeError, ValueError, AttributeError, UnicodeError):
        raise MaintenanceError('Malformed Root promotion input; details suppressed') from None


def plan_dotenv_update(text, intent):
    """Replace exactly one existing version value, preserving every other byte.

    Repo dotenv style is NAME=value (optional single/double quotes). Refuse
    export/indented/spaced assignments, interpolation, multiline ambiguity and
    duplicates. Preserve quotes, trailing whitespace/comments, CRLF and EOF.
    This is a private text plan, NOT a filesystem mutation or promotion proof.
    """
    _intent(intent)
    return _replace_dotenv_value(text, intent['version_key'], intent['old_value'], intent['new_value'])


def _replace_dotenv_value(text, key, old_value, new_value):
    """Shared byte-preserving parser; public callers validate their own intent."""
    R.require(type(key) is str and re.fullmatch(r'[A-Z_][A-Z0-9_]*', key)
              and all(type(value) is str and re.fullmatch(TOKEN, value) for value in [old_value, new_value]),
              'Invalid bounded dotenv replacement')
    R.require(type(text) is str, 'Dotenv input must be text')
    R.require(not any(char in text for char in ['\v', '\f', '\x1c', '\x1d', '\x1e', '\x85', '\u2028', '\u2029']),
              'Ambiguous dotenv line boundaries')
    assignments = []
    offset = 0
    for line in text.splitlines(keepends=True):
        body = line.rstrip('\r\n')
        # Multiline quoted unrelated values could contain a fake version line.
        assignment = re.match(r'^\s*(?:export\s+)?[A-Za-z_][A-Za-z0-9_]*\s*=\s*(.*)$', body)
        if assignment and assignment[1].startswith(('"', "'")):
            quote = assignment[1][0]
            R.require(re.fullmatch(quote + r'(?:[^' + quote + r'\\]|\\.)*' + quote + r'[ \t]*(?:#.*)?', assignment[1]),
                      'Ambiguous multiline dotenv content')
        if re.match(r'^\s*(?:export\s+)?' + re.escape(key) + r'(?:\s*=|\s*$)', body):
            match = re.fullmatch(re.escape(key) + r'=(?P<quote>[\'"]?)(?P<value>' + TOKEN +
                                 r')(?P=quote)(?P<suffix>[ \t]*(?:[ \t]#.*)?)', body)
            R.require(match is not None, 'Ambiguous version assignment; details suppressed')
            assignments.append((offset + match.start('value'), offset + match.end('value'), match['value']))
        offset += len(line)
    R.require(len(assignments) == 1, 'Version key must exist exactly once')
    start, end, value = assignments[0]
    R.require(value == old_value, 'Dotenv previous version differs; details suppressed')
    return text[:start] + new_value + text[end:]
