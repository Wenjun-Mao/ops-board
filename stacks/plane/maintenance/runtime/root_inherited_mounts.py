"""Pure source/image retention proof; this grants no lifecycle authority.

Decision: authored declarations and normalized physical captures are distinct
authorities. An omitted mount is creatable only when both pinned images define
that target and the old capture proves a canonical retained anonymous volume.
Rewriting source with generated aliases, or dropping the equality guard without
this proof, would lose source authority. Images without that VOLUME still need
explicit authored retention. Native postcreate identity checks remain mandatory.
The legacy effective-declaration model remains for separately admitted callers.
"""

import copy
import hashlib
import posixpath
import re
from types import SimpleNamespace

from common import MaintenanceError
from credentials import environment_values
from overlays import validate_contract
import root_family as R


def _same(left, right, message):
    R.require(R.frozen(left) == R.frozen(right), message)


def _target(value):
    R.require(type(value) is str and value.startswith('/') and value != '/'
              and not value.startswith('//') and posixpath.normpath(value) == value,
              'Inherited mount target must be a canonical absolute path')
    return value


def _image_volumes(image):
    config = image['Config']
    R.require(type(config) is dict,
              'Pinned image volume metadata is missing')
    # Docker image configs omit optional Volumes when no VOLUME is declared.
    volumes = config.get('Volumes')
    if volumes is None:
        return {}
    R.require(type(volumes) is dict, 'Malformed pinned image Volumes declaration')
    for target, value in volumes.items():
        _target(target)
        R.require(type(value) is dict and not value, 'Malformed pinned image VOLUME options')
    return volumes


def _authored_targets(service):
    mounts = service.get('volumes', [])
    R.require(type(mounts) is list, 'Authored mounts must be a list')
    targets = set()
    for mount in mounts:
        R.require(type(mount) is dict and type(mount.get('source')) is str and mount['source'],
                  'Authored mounts require explicit source authority')
        target = _target(mount['target'])
        R.require(target not in targets and mount['type'] in {'bind', 'volume'}
                  and type(mount.get('read_only', False)) is bool,
                  'Duplicate or malformed authored mount')
        targets.add(target)
    for secret in service.get('secrets', []):
        secret = {'source': secret} if isinstance(secret, str) else secret
        target = secret.get('target', secret['source'])
        target = _target(target if target.startswith('/') else '/run/secrets/' + target)
        R.require(target not in targets, 'Authored mount/secret targets collide')
        targets.add(target)
    return targets


def _canonical_inherited(mount, target):
    name = mount.get('Name')
    R.require(type(name) is str and re.fullmatch(r'[a-f0-9]{64}', name),
              'Inherited physical mount must retain a native anonymous name')
    R.require(set(mount) == {'Type', 'Name', 'Source', 'Destination', 'Driver', 'Mode', 'RW', 'Propagation'}
              and mount['Type'] == 'volume' and mount['Destination'] == target
              and mount['RW'] is True and mount['Driver'] == 'local'
              and mount['Mode'] in {'', 'z'} and mount['Propagation'] == '',
              'Inherited physical mount has noncanonical target/RW/options')
    source = _target(mount['Source'])
    R.require(source.endswith('/' + name + '/_data'), 'Inherited physical mount source/name differs')


def _old_config(old, images, image_lookup):
    """Replay captured normalization in memory, without provenance/path IO."""
    source = old['declared']
    _same(R.scope(source), source, 'Old source scope is not exact')
    R.require(set(old) == {'declared', 'config', 'contracts', 'config_files', 'role_config_files'}
              and set(old['contracts']) == R.ROLES and set(source['services']) == R.ROLES
              and set(old['role_config_files']) == R.ROLES, 'Old capture scope differs')
    normalized = copy.deepcopy(source)
    ids = set()
    inherited_names = set()
    for role in sorted(R.ROLES):
        service, prior = source['services'][role], old['contracts'][role]
        image = image_lookup(images, service['image'], prior['image'])
        volumes = _image_volumes(image)
        R.require(volumes.keys() <= prior['mounts'].keys(), 'Old image declares an uncaptured physical VOLUME')
        authored = _authored_targets(service)
        R.require(prior['id'] not in ids, 'Duplicated old container identity')
        ids.add(prior['id'])
        row = {'Id': prior['id'], 'Image': prior['image'], 'Config': prior['config'],
               'HostConfig': prior['host'], 'Mounts': list(prior['mounts'].values()),
               'NetworkSettings': {'Networks': {n: {} for n in prior['networks']}},
               'State': prior.get('job_timestamps', {})}
        _same(R.contract(row), prior, 'Old native contract is inconsistent')
        R.validate_service(row, service, source, image)
        target = normalized['services'][role]
        runtime = prior['config']
        target.update(image=prior['image'], environment=environment_values(runtime['Env']),
                      hostname=runtime['Hostname'], command=runtime.get('Cmd') or [],
                      entrypoint=runtime.get('Entrypoint') or [], user=runtime.get('User', ''),
                      working_dir=runtime.get('WorkingDir', ''))
        target['volumes'] = []
        for destination, mount in sorted(prior['mounts'].items()):
            _target(destination)
            R.require(destination == mount['Destination'], 'Captured mount target key differs')
            if destination not in authored:
                R.require(destination in volumes, 'Old mount was not genuinely image-inherited')
                _canonical_inherited(mount, destination)
                R.require(mount['Name'] not in inherited_names and all(
                    value['name'] != mount['Name'] for value in source['volumes'].values()),
                    'Inherited physical volume collides with another mount/source')
                inherited_names.add(mount['Name'])
            alias = mount['Source']
            if mount['Type'] == 'volume':
                alias = next((key for key, value in normalized['volumes'].items()
                              if value['name'] == mount['Name']),
                             'anonymous-' + hashlib.sha256(mount['Name'].encode()).hexdigest()[:16])
                definition = {'name': mount['Name']}
                R.require(alias not in normalized['volumes'] or normalized['volumes'][alias]['name'] == mount['Name'],
                          'Retained physical volume alias collides')
                normalized['volumes'].setdefault(alias, definition)
            target['volumes'].append({'type': mount['Type'], 'source': alias,
                                      'target': destination, 'read_only': not mount['RW']})
    names = [value['name'] for value in normalized['volumes'].values()]
    R.require(len(names) == len(set(names)), 'Duplicate physical volume aliases')
    _same(normalized, old['config'], 'Old normalized physical capture differs')
    return normalized


def _creation_declaration(data):
    from root_stage_contract import STAGES, _image, _target_service

    R.require(type(data) is dict and set(data) == {'old', 'review', 'metadata'},
              'Exact frozen transition payload required')
    old, review, images = data['old'], data['review'], data['metadata']
    targets = review['target_services']
    overlay, _, version, roles = STAGES[review['stage_id']]
    R.require(type(targets) is list and targets == sorted(roles), 'Creation target scope differs')
    declared = review['declared']
    _same(R.scope(declared), declared, 'Creation authored scope differs')
    config = _old_config(old, images, _image)
    validate_contract(old['declared'], declared, SimpleNamespace(
        project='ops-board', stack='plane', root=R.REPO, services=targets))
    _same({k: v for k, v in old['declared'].items() if k != 'services'},
          {k: v for k, v in declared.items() if k != 'services'}, 'Authored resource declarations changed')
    paths = old['config_files'] + [str(R.REPO / 'stacks/plane/maintenance' / overlay)]
    provenance = copy.deepcopy(old['role_config_files'])
    target_images = {}
    for role in sorted(R.ROLES):
        before, after = old['declared']['services'][role], declared['services'][role]
        _authored_targets(after)
        mutable = {'image', 'command', 'environment', 'profiles'} if role in targets else set()
        if role == 'migrator' and role in targets:
            mutable |= {'restart', 'deploy'}
        if role == 'plane-mq' and role in targets:
            mutable.add('hostname')
        _same({k: v for k, v in before.items() if k not in mutable},
              {k: v for k, v in after.items() if k not in mutable}, 'Protected authored service declarations changed')
        _same(before.get('volumes', []), after.get('volumes', []), 'Authored mount declarations changed')
        _same(before.get('secrets', []), after.get('secrets', []), 'Authored secret declarations changed')
        if role not in targets:
            continue
        prior = old['contracts'][role]
        binding = review['target_images'][role]
        R.require(binding['reference'] == after['image'], 'Reviewed target image reference differs')
        expected_ref = {'plane-db': 'postgres:' + version, 'plane-redis': 'valkey/valkey:' + version,
                        'plane-minio': version, 'plane-mq': 'rabbitmq:' + version}.get(role)
        if expected_ref is not None:
            R.require(after['image'] == expected_ref, 'Target differs from approved stage image')
        previous = _image(images, before['image'], prior['image'])
        image = _image(images, after['image'], binding['id'])
        inherited = set(prior['mounts']) - _authored_targets(before)
        target_volumes = _image_volumes(image)
        R.require(inherited <= target_volumes.keys(),
                  'Target image lacks VOLUME; retained inherited mount requires explicit source representation')
        R.require(target_volumes.keys() <= prior['mounts'].keys(),
                  'Target image introduces an uncaptured physical VOLUME')
        R.require(image['Id'] != prior['image'], 'Creation needs a new immutable image')
        _same(before.get('healthcheck'), after.get('healthcheck'), 'Healthcheck declaration changed')
        config['services'][role] = _target_service(config['services'][role], before, after, previous, image, role)
        provenance[role] = paths.copy()
        target_images[role] = {'reference': after['image'], 'id': image['Id']}
    creation = copy.deepcopy(declared)
    creation['volumes'] = copy.deepcopy(config['volumes'])
    for role in targets:
        creation['services'][role]['volumes'] = copy.deepcopy(config['services'][role]['volumes'])
    native = review['creation_provenance']
    R.require(type(native['compose_version']) is str and re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', native['compose_version']),
              'Reviewed native Compose version is missing')
    _same(native, {'compose_version': native['compose_version'],
                  'environment_files': [str(R.REPO / '.env'), str(R.REPO / 'stacks/plane/plane.env')],
                  'replacement_labels': {r: old['declared']['services'][r].get('container_name') or r + '-1' for r in targets}},
          'Creation provenance differs')
    expected = {'kind': 'planned-root-prestart', 'stage_id': review['stage_id'], 'target_services': targets,
                'creation_provenance': native, 'declared': declared, 'config': config, 'creation_sources': creation,
                'config_files': paths, 'role_config_files': provenance, 'target_images': target_images,
                'old_ids': {r: old['contracts'][r]['id'] for r in targets},
                'archived_migrator': old['contracts']['migrator'], 'permission_to_start': False,
                'next_root_capture_required': True}
    _same(review, expected, 'Frozen source/physical creation transition differs')
    return copy.deepcopy(declared)


def creation_declaration(data):
    """Return original source only after proving the complete frozen graph."""
    try:
        return _creation_declaration(data)
    except (KeyError, TypeError, ValueError, AttributeError, IndexError, OverflowError):
        raise MaintenanceError('Malformed inherited mount transition') from None
