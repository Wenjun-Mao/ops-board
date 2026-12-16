"""Guarded Root storage reads/probes, without lifecycle or data mounts.

The caller holds the maintenance lock. Credentials enter ephemeral tmpfs or
process memory through stdin, never argv. Every helper is removed before the
Root outside-state fence is checked. Listings are evidence, not an IAM backup.
"""

import base64
import json
import os
from pathlib import Path
import tempfile
from urllib.parse import urlsplit
import uuid

from common import MaintenanceError, docker_json, outside_repo, run, write_json
from credentials import environment_values
from root_boundary import held
from root_diagnostics import private_failure
from root_family import RootFamily, REPO, require
import storage_admin as M
import storage_config
from storage_inventory import AUDIT
from storage_policy import PROBE

LABEL = 'ops-board.root-storage'
PROVIDER_KEYS = {'AWS_ACCESS_KEY_ID', 'AWS_SECRET_ACCESS_KEY', 'AWS_S3_BUCKET_NAME',
    'AWS_REGION', 'AWS_S3_ENDPOINT_URL', 'MINIO_ENDPOINT_URL', 'USE_MINIO',
    'MINIO_ENDPOINT_SSL', 'SIGNED_URL_EXPIRATION'}


class RootStorageReadback:
    def __init__(self, guard, folder, *, phase='running'):
        require(isinstance(guard, RootFamily) and phase in {'running', 'held'},
                'Root storage requires an admitted Root guard and explicit phase')
        self.guard, self.phase = guard, phase
        self.folder = outside_repo(folder, REPO)
        self.folder.mkdir(mode=0o700, exist_ok=True)
        require(not self.folder.is_symlink() and not self.folder.stat().st_mode & 0o077,
                'Root storage evidence must be private')

    def _state(self):
        values = self.guard.inspect(complete=self.phase == 'running')
        if self.phase == 'held':
            held(values)
        api, storage = values['api'], values['plane-minio']
        networks = set(api['NetworkSettings']['Networks'])
        require(len(networks) == 1 and set(storage['NetworkSettings']['Networks']) == networks,
                'Root storage reader requires one exact shared owned network')
        network = next(iter(networks))
        require(storage['State']['Running'], 'Root storage engine is not running')
        env = environment_values(api['Config']['Env'])
        provider = {k: v for k, v in env.items() if k in PROVIDER_KEYS and v is not None}
        require(not env.get('AWS_SESSION_TOKEN'), 'Session-token storage is outside the admitted contract')
        for key in ['AWS_ACCESS_KEY_ID', 'AWS_SECRET_ACCESS_KEY', 'AWS_S3_ENDPOINT_URL', 'AWS_S3_BUCKET_NAME']:
            require(type(provider.get(key)) is str and provider[key] and '\x00' not in provider[key],
                    'Root storage provider is incomplete')
        try:
            endpoint = provider['AWS_S3_ENDPOINT_URL']
            target = urlsplit(endpoint)
            hosts = {'plane-minio', storage['Config']['Hostname']}
            native = storage['NetworkSettings']['Networks'][network]
            hosts.update(native.get('Aliases') or [])
            hosts.add(native.get('IPAddress'))
            valid = (target.scheme in {'http', 'https'} and target.hostname in hosts
                and not target.username and not target.password and target.path in {'', '/'}
                and not target.query and not target.fragment and '?' not in endpoint and '#' not in endpoint
                and (target.port is None or 1 <= target.port <= 65535)
                and not any(c.isspace() or ord(c) < 32 for c in endpoint))
        except (ValueError, TypeError):
            valid = False
        require(valid, 'Root storage endpoint is not its captured owned provider')
        return values, network, provider

    def _cleanup(self, name, image, network):
        ids = run(['docker', 'ps', '-aq', '--no-trunc', '--filter', 'name=^/' + name + '$'], timeout=30).split()
        if not ids:
            return
        require(len(ids) == 1, 'Ambiguous Root storage helper identity')
        row = docker_json('inspect', ids[0], timeout=30)[0]
        require(row['Id'] == ids[0] and row['Name'] == '/' + name and row['Image'] == image
            and row['Config'].get('Labels', {}).get(LABEL) == 'ops-board'
            and set(row['NetworkSettings']['Networks']) == {network}
            and all(m.get('Type') == 'tmpfs' for m in row.get('Mounts', [])),
            'Refusing cleanup of unowned or data-mounted Root storage helper')
        run(['docker', 'rm', '--force', row['Id']], timeout=30)
        require(not run(['docker', 'ps', '-aq', '--filter', 'name=^/' + name + '$'], timeout=30).strip(),
                'Root storage helper remained after cleanup')

    def _run(self, image, entrypoint, arguments, payload):
        _, network, _ = self._state()
        metadata = docker_json('image', 'inspect', image)[0]
        require(metadata['Id'] == image and metadata['Os'] == 'linux' and metadata['Architecture'] == 'amd64',
                'Root storage helper immutable identity/platform differs')
        name = 'ops-board-root-storage-' + uuid.uuid4().hex
        command = ['docker', 'run', '--rm', '-i', '--name', name, '--pull', 'never', '--read-only',
            '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges:true', '--network', network,
            '--label', LABEL + '=ops-board']
        for path in M._tmpfs(metadata):
            command += ['--tmpfs', path + ':rw,noexec,nosuid,nodev,size=16m,mode=1777']
        command += ['--entrypoint', entrypoint, image, *arguments]
        environment = {k: v for k, v in os.environ.items() if not k.startswith(('MC_', 'MCLI_'))}
        try:
            with tempfile.TemporaryFile() as stream:
                stream.write(payload if isinstance(payload, bytes) else json.dumps(payload).encode());stream.seek(0)
                return run(command, timeout=120, env=environment, input_file=stream)
        except Exception as error:
            private_failure(self.folder, name + '-failure.json', error)
            raise MaintenanceError('Root storage helper failed; diagnostic retained privately') from None
        finally:
            try:
                self._cleanup(name, image, network)
            finally:
                try:
                    self._state()
                finally:
                    self.guard.check_outside()

    def python(self, script):
        values, _, provider = self._state()
        image = values['api']['Image']
        require(all(values[n]['Image'] == image for n in ['api', 'worker', 'beat-worker', 'migrator']),
                'Root storage requires the same frozen four-role backend')
        require(not docker_json('image', 'inspect', image)[0]['Config'].get('Volumes'),
                'Root Python storage reader must not inherit data volumes')
        try:
            return json.loads(self._run(image, 'python', ['-c', script], provider))
        except (ValueError, TypeError):
            raise MaintenanceError('Root storage reader did not return structured JSON') from None

    def _mcli(self, arguments, *, root_accounts=False):
        _, _, env = self._state()
        provider = {'version': '10', 'aliases': {M.ALIAS: {'url': env['AWS_S3_ENDPOINT_URL'],
            'accessKey': env['AWS_ACCESS_KEY_ID'], 'secretKey': env['AWS_SECRET_ACCESS_KEY'],
            'api': 'S3v4', 'path': 'auto'}}}
        if root_accounts:
            require(arguments == ['admin', 'user', 'svcacct', 'list', M.ALIAS],
                    'Root-account input is only admitted for service-account listing')
            wrapper = ('umask 077; mkdir -p /tmp/ops-board-mcli; IFS= read -r config; '
                'printf "%s\\n" "$config" > /tmp/ops-board-mcli/config.json; '
                'IFS= read -r encoded; target=$(printf "%s" "$encoded" | base64 -d); '
                'exec mcli --config-dir /tmp/ops-board-mcli --json "$@" "$target"')
            payload = (json.dumps(provider).encode() + b'\n' +
                       base64.b64encode(env['AWS_ACCESS_KEY_ID'].encode()) + b'\n')
        else:
            wrapper, payload = M.CONFIG_WRITER, provider
        return self._run(M.SILO_IMAGE, '/bin/sh', ['-ec', wrapper, 'ops-board-mcli', *arguments], payload)

    def inventory(self):
        return self.python(AUDIT)

    def iam(self):
        result = {kind: M._records(self._mcli(['admin', command, 'list', M.ALIAS]), kind)
                  for kind, command in M.READS.items()}
        raw = self._mcli(['admin', 'config', 'export', M.ALIAS])
        try:
            record = json.loads(raw)
            result['configuration'] = record
            result['active_configuration'] = storage_config.active(record)
            result['policy_bodies'] = {}
            for row in result['policies']:
                name = row['policy']
                require(name not in result['policy_bodies'], 'Duplicate native IAM policy')
                body = json.loads(self._mcli(['admin', 'policy', 'info', M.ALIAS, name]))
                require(type(body) is dict and body.get('status') == 'success' and 'error' not in body,
                        'IAM policy details are not success-shaped')
                result['policy_bodies'][name] = body
            raw = self._mcli(['admin', 'user', 'svcacct', 'list', M.ALIAS], root_accounts=True)
            # The pinned mcli emits no records for an empty service-account list.
            result['root_service_accounts'] = json.loads(raw) if raw.strip() else []
        except (ValueError, TypeError):
            raise MaintenanceError('Root IAM details are unsupported JSON') from None
        return result

    def denied_policies(self):
        before = self.inventory()
        result = self.python(PROBE)
        expected = [('signature', 403, 'SignatureDoesNotMatch'), ('mime', 403, 'AccessDenied'),
            ('oversize', 400, 'EntityTooLarge'), ('empty', 400, 'EntityTooSmall'), ('key', 403, 'AccessDenied')]
        require(result.get('no_probe_objects_created') is True and
            [(r['case'], r['status'], r['code']) for r in result['results']] == expected,
            'Root invalid storage policies were not denied exactly; retain unexpected evidence')
        require(before == self.inventory(), 'Denied Root policies changed storage state')
        return result
