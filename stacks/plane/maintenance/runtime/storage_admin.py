"""Private, read-only IAM inventory from the frozen Silo image's bundled mcli.

Caller holds the shared maintenance lock. Returned records are private in-memory
readback, not an IAM backup or a normalized equality claim. No evidence is written.
Only user/group/policy lists and explicit private config export are admitted.
No mutation is admitted. Configuration exports can contain secrets.
"""

import base64
import json
import os
from pathlib import PurePosixPath
import re
import tempfile
from urllib.parse import urlsplit
import uuid

from common import MaintenanceError, docker_json, run
from credentials import environment_values
from family import Family

SILO_IMAGE = 'sha256:983b34aec255b1ef414506989ec0106b319aef815a4f6fbaddd57e4d2bf2494f'
ALIAS = 'opsboard'
LABEL = 'ops-board.storage-admin'
READS = {'users': 'user', 'groups': 'group', 'policies': 'policy'}
CONFIG_WRITER = ('umask 077; mkdir -p /tmp/ops-board-mcli; '
                 'cat > /tmp/ops-board-mcli/config.json; '
                 'exec mcli --config-dir /tmp/ops-board-mcli --json "$@"')


def _provider(config, storage, project):
    values = environment_values(config['services']['api'].get('environment'))
    endpoint = values.get('AWS_S3_ENDPOINT_URL')
    user, password = values.get('AWS_ACCESS_KEY_ID'), values.get('AWS_SECRET_ACCESS_KEY')
    if any(not isinstance(v, str) or not v or '\x00' in v for v in (endpoint, user, password)):
        raise MaintenanceError('Captured API storage provider is incomplete')
    if values.get('AWS_SESSION_TOKEN'):
        raise MaintenanceError('Session-token provider is outside the admitted IAM contract')
    try:
        target = urlsplit(endpoint)
        port = target.port
        network = storage['NetworkSettings']['Networks'][project + '_recovery']
        hosts = {'plane-minio', storage['Config']['Hostname'], network.get('IPAddress')}
        hosts.update(network.get('Aliases') or [])
        valid = (target.scheme in {'http', 'https'} and bool(target.hostname) and target.hostname in hosts
                 and target.username is None and target.password is None
                 and target.path in {'', '/'} and not target.query and not target.fragment
                 and '?' not in endpoint and '#' not in endpoint
                 and (port is None or 1 <= port <= 65535)
                 and not any(c.isspace() or ord(c) < 32 for c in endpoint))
    except (ValueError, KeyError, TypeError):
        valid = False
    if not valid:
        raise MaintenanceError('Captured storage endpoint is not the owned recovery provider')
    return {'version': '10', 'aliases': {ALIAS: {
        'url': endpoint, 'accessKey': user, 'secretKey': password,
        'api': 'S3v4', 'path': 'auto'}}}


def _tmpfs(info):
    volumes = info['Config'].get('Volumes') or {}
    if not isinstance(volumes, dict):
        raise MaintenanceError('Frozen helper image has invalid volume declarations')
    paths = {'/tmp'}
    for path in volumes:
        if (not isinstance(path, str) or not path.startswith('/') or path == '/'
                or str(PurePosixPath(path)) != path or '..' in PurePosixPath(path).parts
                or re.search(r'[\s:,\x00-\x1f\x7f]', path)
                or any(path == p or path.startswith(p + '/') for p in ('/dev', '/proc', '/sys', '/usr', '/bin', '/sbin', '/lib', '/lib64'))):
            raise MaintenanceError('Frozen helper image has an unsafe tmpfs volume target')
        paths.add(path)
    return sorted(paths)


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate JSON key')
        result[key] = value
    return result


def _invalid_constant(value):
    raise ValueError('Nonfinite JSON value')


def _records(output, kind):
    decoder = json.JSONDecoder(object_pairs_hook=_unique_object, parse_constant=_invalid_constant)
    records, offset = [], 0
    try:
        while offset < len(output):
            if output[offset].isspace():
                offset += 1
                continue
            value, offset = decoder.raw_decode(output, offset)
            if not isinstance(value, dict) or value.get('status') != 'success' or 'error' in value:
                raise ValueError('Not a success record')
            if 'secretKey' in value or any(k in value for k in ('groupName', 'members', 'groupStatus', 'groupPolicy')):
                raise ValueError('Record is not from an admitted list operation')
            if kind == 'users':
                if 'groups' in value or 'policy' in value:
                    raise ValueError('Not a user list record')
                if not isinstance(value.get('accessKey'), str) or not value['accessKey']:
                    raise ValueError('Missing user identity')
                if value.get('userStatus') not in {'enabled', 'disabled'}:
                    raise ValueError('Missing user state')
            elif kind == 'policies':
                if 'accessKey' in value or 'groups' in value:
                    raise ValueError('Not a policy list record')
                if not isinstance(value.get('policy'), str) or not value['policy']:
                    raise ValueError('Missing policy identity')
            else:
                if 'accessKey' in value or 'userStatus' in value or 'policy' in value:
                    raise ValueError('Not a group list record')
                groups = value.get('groups', [])  # Tagged mcli omits the empty list.
                if not isinstance(groups, list) or any(not isinstance(g, str) or not g for g in groups):
                    raise ValueError('Invalid group inventory')
            records.append(value)
        if kind == 'groups' and len(records) != 1:
            raise ValueError('Expected one group list record')
    except (ValueError, TypeError, RecursionError):
        raise MaintenanceError('mcli readback is not strictly success-shaped JSON') from None
    return records


def match_listings(before, after):
    """Compare list records by unique identity, without hiding any field changes.

    mcli's policy listing follows server map iteration, not a stable sort order.
    Raw captures remain unchanged; only user/policy list order is nonsemantic.
    Group records (including their member order) remain fully exact.
    """
    if set(before) != set(READS) or set(after) != set(READS):
        raise MaintenanceError('Incomplete native IAM listing inventory')
    def index(records, field):
        result = {}
        for record in records:
            name = record.get(field)
            if not isinstance(name, str) or not name or name in result:
                raise MaintenanceError('Native IAM listing identity is missing/duplicated')
            result[name] = record
        return result
    if (before['groups'] != after['groups'] or any(
            index(before[kind], field) != index(after[kind], field)
            for kind, field in [('users', 'accessKey'), ('policies', 'policy')])):
        raise MaintenanceError('Native IAM listing fields or identities changed')
    return {'iam_listing_fields_exact_by_identity': True,
            'users': len(before['users']), 'policies': len(before['policies'])}


def _remove_helper(name, image, project):
    ids = run(['docker', 'ps', '-aq', '--no-trunc', '--filter', 'name=^/' + name + '$'], timeout=30).split()
    if not ids:
        return
    if len(ids) != 1:
        raise MaintenanceError('Ambiguous ephemeral storage helper identity')
    info = docker_json('inspect', ids[0], timeout=30)[0]
    if (info['Id'] != ids[0] or info['Name'] != '/' + name or info['Image'] != image
            or info['Config'].get('Labels', {}).get(LABEL) != project
            or set(info['NetworkSettings']['Networks']) != {project + '_recovery'}
            or any(m.get('Type') != 'tmpfs' for m in info.get('Mounts', []))):
        raise MaintenanceError('Refusing cleanup of an unowned or data-mounted storage helper')
    run(['docker', 'rm', '--force', ids[0]], timeout=30)
    if run(['docker', 'ps', '-aq', '--filter', 'name=^/' + name + '$'], timeout=30).strip():
        raise MaintenanceError('Ephemeral storage helper remained after cleanup')


def _read(family, image, paths, provider, kind):
    if kind in READS:
        arguments = ['admin', READS[kind], 'list', ALIAS]
    elif kind == 'configuration':
        arguments = ['admin', 'config', 'export', ALIAS]
    else:
        raise MaintenanceError('Unadmitted storage admin operation')
    name = 'ops-board-mcli-' + uuid.uuid4().hex
    command = ['docker', 'run', '--rm', '-i', '--name', name, '--pull', 'never', '--read-only',
               '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges:true',
               '--network', family.project + '_recovery', '--label', LABEL + '=' + family.project]
    for path in paths:
        command.extend(['--tmpfs', path + ':rw,noexec,nosuid,nodev,size=16m,mode=1777'])
    command.extend(['--entrypoint', '/bin/sh', image, '-ec', CONFIG_WRITER,
                    'ops-board-mcli', *arguments])
    # Inherit Docker connection settings, but no ambient MC aliases/config knobs.
    environment = {k: v for k, v in os.environ.items() if not k.startswith(('MC_', 'MCLI_'))}
    try:
        # MC_HOST parsing does not URL-unescape keys. The documented v10 JSON
        # config preserves exact credentials, privately piped into tmpfs only.
        with tempfile.TemporaryFile() as stream:
            stream.write(json.dumps(provider).encode());stream.seek(0)
            output = run(command, timeout=120, env=environment, input_file=stream)
        if kind == 'configuration':
            try:
                value = json.loads(output, object_pairs_hook=_unique_object,
                                   parse_constant=_invalid_constant)
                if (not isinstance(value, dict) or set(value) != {'status', 'value'}
                        or value['status'] != 'success' or not isinstance(value['value'], str)
                        or not base64.b64decode(value['value'], validate=True).decode('utf-8')):
                    raise ValueError('Invalid configuration export')
                return value
            except (ValueError, TypeError):
                raise MaintenanceError('Private config export shape differs') from None
        return _records(output, kind)
    except (MaintenanceError, OSError, UnicodeError):
        # Docker/mcli diagnostics and exception causes can contain provider secrets.
        raise MaintenanceError('Private mcli IAM read failed; diagnostics suppressed') from None
    finally:
        _remove_helper(name, image, family.project)


def inspect_iam(family, image_id, *, configuration=False):
    """Return actual private users/groups/policies records, without field filtering.

    Requires an owned Family, an already-local exact linux/amd64 Silo image, and
    the caller's shared lock. Native old-MinIO compatibility remains best effort.
    Policy list is names only, not policy bodies or IAM history. Explicit
    configuration=True also returns the unfiltered secret-bearing native export.
    Exact credentials use the documented v10 JSON config through a private
    stdin descriptor into the ephemeral helper's /tmp tmpfs, never MC_HOST.
    """
    if not isinstance(family, Family):
        raise MaintenanceError('IAM inspection requires an owned Family')
    if type(configuration) is not bool:
        raise MaintenanceError('Configuration export selection must be explicit boolean')
    try:
        if image_id != SILO_IMAGE:
            raise MaintenanceError('IAM helper must use the frozen Silo image ID')
        if not re.fullmatch(r'ops-board-rehearsal-[a-z0-9][a-z0-9-]{0,30}', family.project):
            raise MaintenanceError('IAM helper requires an isolated owned project')
        actors, config = family.inspect(), family.config()
        storage = actors.get('plane-minio')
        if not storage or not storage['State']['Running']:
            raise MaintenanceError('IAM inspection requires its owned running storage engine')
        provider = _provider(config, storage, family.project)
        images = docker_json('image', 'inspect', image_id, timeout=30)
        if (len(images) != 1 or images[0]['Id'] != image_id
                or images[0]['Architecture'] != 'amd64' or images[0]['Os'] != 'linux'):
            raise MaintenanceError('Frozen Silo helper image identity/platform differs')
        paths = _tmpfs(images[0])
        result = {}
        for kind in READS:
            family.inspect()
            result[kind] = _read(family, image_id, paths, provider, kind)
        if configuration:
            family.inspect()
            result['configuration'] = _read(family, image_id, paths, provider, 'configuration')
        return result
    finally:
        try:
            family.inspect()
        finally:
            family.check_outside()
