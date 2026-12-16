"""One-attempt Root canary transport; caller holds the maintenance lock.

RootBrokerFixture(guard).publish(label) / consume(proof) require held writers.
RootColdCopyBrokerFixture(family, checkpoint, expected_manifest=...,
    fixture_sidecar=..., expected_fixture_sha256=...).consume(proof) admits only
a registered, imported Root cold copy. It cannot publish or impersonate Root.
The caller privately preserves the original publish proof as that sidecar.
Foundation restore preserves captured MQ hostname/environment but replaces its
network with the actor recovery network. Copy identity binds that sealed source;
only live Root admission requires the rollout's original literal hostname/node.

Root cannot satisfy broker_fixture's isolated-project admission. Keep that
contract unchanged: reuse its fixed version-bound codec/probe and inventory,
with separate native admission and a distinct Root-owned naming contract here.
Intent files are exclusive and never removed, including failed/timeout attempts.
Private return values are transport evidence, not lifecycle/stage acceptance.
"""

import base64
import copy
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
from urllib.parse import unquote, urlsplit
import uuid

from archives import sha256
from common import MaintenanceError, docker_json, run
from configuration import BACKENDS
from credentials import environment_values
from deployment import GROUPS
from family import Family, INFRA, load
from root_boundary import held
from root_family import RootFamily, clean_exit, frozen, require
import broker_fixture as B
import broker_state as Q
import root_checkpoint as K

IMAGE = 'sha256:56f9b3452d90b719aecf094639110ff120345e85519a50bffa0fa7a5757594ad'
LABEL = 'ops-board.root-broker-fixture'
TMPFS = '/tmp:rw,noexec,nosuid,nodev,size=16m,mode=1777'


def name(label):
    require(type(label) is str and re.fullmatch(B.SAFE, label) is not None,
            'Root broker label is not safe')
    return 'ops-board-root-broker-fixture-' + label


def validate(proof):
    """Exact fixed-codec fields, typed properties and original body integrity."""
    try:
        require(type(proof) is dict and set(proof) == {
            'contract', 'source_project', 'label', 'nonce', 'queue', 'exchange',
            'routing_key', 'vhost', 'body_base64', 'body_sha256', 'body_length',
            'content_type', 'content_encoding', 'payload', 'headers', 'properties', 'confirmed'},
            'Root broker proof fields differ')
        nonce = proof['nonce']
        require(type(nonce) is str and str(uuid.UUID(nonce)) == nonce and uuid.UUID(nonce).version == 4,
                'Root broker nonce differs')
        expected = B.payload('ops-board', proof['label'], nonce)
        require(all(proof[k] == v for k, v in expected.items()) and proof['confirmed'] is True
                and all(proof[k] == name(proof['label']) for k in ['queue', 'exchange', 'routing_key'])
                and proof['vhost'] == 'plane' and proof['content_type'] == 'application/json'
                and proof['content_encoding'] == 'utf-8', 'Root broker identity/codec differs')
        require(type(proof['body_base64']) is str, 'Root broker body is not encoded bytes')
        body = base64.b64decode(proof['body_base64'], validate=True)
        require(type(proof['body_length']) is int and proof['body_length'] == len(body)
                and proof['body_sha256'] == hashlib.sha256(body).hexdigest()
                and frozen(json.loads(body)) == frozen(expected) and frozen(proof['payload']) == frozen(expected)
                and frozen(proof['properties']) == frozen(B.properties(nonce))
                and frozen(proof['headers']) == frozen({'ops_board_fixture_nonce': nonce}),
                'Root broker bytes/properties differ')
        return proof
    except Exception:
        raise MaintenanceError('Root broker proof rejected; no process execution or retry') from None


def private_file(path):
    path = Path(path)
    require(path.is_absolute() and not path.is_symlink() and path.is_file()
            and not path.stat().st_mode & 0o077, 'Root broker sidecar must be a private regular file')
    return path


def retained(state, proof):
    """Pure Root retained-message fence, not checkpoint/lifecycle acceptance."""
    validate(proof)
    state = Q.validate(copy.deepcopy(state))
    found = [q for q in state['queues'] if (q['vhost'], q['name']) == (proof['vhost'], proof['queue'])]
    require(len(found) == 1, 'Root retained fixture requires one exact native queue')
    queue = found[0]
    expected = {'messages': 1, 'messages_ready': 1, 'messages_unacknowledged': 0,
        'messages_persistent': 1, 'consumers': 0, 'message_bytes': proof['body_length'],
        'message_bytes_ready': proof['body_length'], 'message_bytes_unacknowledged': 0,
        'type': 'classic', 'durable': True, 'auto_delete': False, 'exclusive': False,
        'policy': '', 'operator_policy': '', 'arguments': [['x-queue-type', 'longstr', 'classic']]}
    require(all(type(queue[k]) is type(v) and queue[k] == v for k, v in expected.items()),
            'Root retained native counts/bytes/topology differ from proof')
    require(not any(q['messages'] or q['consumers'] for q in state['queues'] if q is not queue),
            'Non-fixture work/consumers refuse Root retained-message fence')
    return {'one_confirmed_owned_fixture_retained': True, 'all_other_queues_empty_without_consumers': True}


def exclusive(path, value):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'w') as stream:
        json.dump(value, stream)


class RootBrokerFixture:
    def __init__(self, guard):
        require(isinstance(guard, RootFamily), 'Root broker requires native Root admission, not isolated Family')
        self.guard, self.folder, self.project = guard, guard.folder, 'ops-board'

    def _context(self):
        values = self.guard.inspect()
        held(values)
        require(clean_exit(values['migrator']['State']), 'Root broker schema job is not cleanly held')
        return values, self.guard.config()

    def _network_identity(self, network):
        # RootFamily already binds the actual network to its reviewed capture.
        require(self.project == 'ops-board', 'Root broker project differs')

    def _network_members(self, values):
        allowed = {c['Id'] for c in values.values()}
        unselected = {role for roles in GROUPS.values() for role in roles} - set(values)
        baseline = self.guard.reviewed_outside()
        require(type(baseline) is dict, 'Root shared network requires its reviewed outside baseline')
        allowed.update(identifier for identifier, row in baseline.items()
                       if row['project'] == self.project and row['service'] in unselected)
        return allowed

    def _broker_identity(self, broker, config):
        runtime = environment_values(broker['Config'].get('Env'))
        node = runtime.get('RABBITMQ_NODENAME') or 'rabbit@' + broker['Config']['Hostname']
        require(broker['Config']['Hostname'] == '3bb3429c1ce3' and node == 'rabbit@3bb3429c1ce3',
                'Root broker original hostname/node differs')
        return node, runtime.get('RABBITMQ_USE_LONGNAME') == 'true'

    def _state(self):
        values, config = self._context()
        require(all(config['services'][n]['image'] == IMAGE for n in BACKENDS)
                and all(values[n]['Image'] == IMAGE for n in BACKENDS if n in values),
                'Root broker requires the immutable shared four-role backend')
        networks = set(values['plane-mq']['NetworkSettings']['Networks'])
        require(len(networks) == 1 and all(set(c['NetworkSettings']['Networks']) == networks for c in values.values()),
                'Root broker requires one shared owned network')
        network = next(iter(networks))
        self._network_identity(network)
        metadata = docker_json('network', 'inspect', network, timeout=20)
        require(len(metadata) == 1 and metadata[0]['Name'] == network
                and metadata[0].get('Labels', {}).get('com.docker.compose.project') == self.project
                and set(metadata[0].get('Containers', {})) <= self._network_members(values),
                'Root broker network ownership differs')
        image = docker_json('image', 'inspect', IMAGE, timeout=20)
        require(len(image) == 1 and image[0]['Id'] == IMAGE and image[0]['Os'] == 'linux'
                and image[0]['Architecture'] == 'amd64' and not image[0]['Config'].get('Volumes'),
                'Root broker helper immutable image/platform/data volumes differ')
        urls = [environment_values(config['services'][n]['environment']).get('AMQP_URL') for n in BACKENDS]
        require(all(type(u) is str and u and u == urls[0] for u in urls)
                and all(environment_values(values[n]['Config']['Env']).get('AMQP_URL') == urls[0]
                        for n in BACKENDS if n in values), 'Root broker shared existing credentials differ')
        url, broker = urls[0], values['plane-mq']
        target = urlsplit(url)
        native = broker['NetworkSettings']['Networks'][network]
        hosts = set(native.get('Aliases') or []) | {broker['Config']['Hostname'], native.get('IPAddress'),
                                                  native.get('GlobalIPv6Address')}
        require(target.scheme == 'amqp' and target.hostname and target.hostname in hosts
                and target.username and target.password and target.port in {None, 5672}
                and not any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in url)
                and not any(c in url for c in '?#;') and target.path.startswith('/')
                and unquote(target.path[1:]) == 'plane', 'Root broker URL is not its actual MQ/vhost')
        node, longname = self._broker_identity(broker, config)
        diagnostic = ['exec', broker['Id'], 'rabbitmq-diagnostics', '-q', '-n', node,
                      '--timeout', '15', '--formatter=json']
        if longname:
            diagnostic.append('--longnames')
        require(docker_json(*diagnostic, 'check_running', timeout=20) == {
            'message': 'RabbitMQ on node ' + node + ' is fully booted and running'}
            and docker_json(*diagnostic, 'check_local_alarms', timeout=20) == {'result': 'ok'}
            and {'name': 'plane'} in docker_json('exec', broker['Id'], 'rabbitmqctl',
                'list_vhosts', 'name', '--formatter=json', timeout=20), 'Root broker native readiness/vhost differs')
        return network, broker['Id'], url

    def _cleanup(self, helper, network):
        self._network_identity(network)
        ids = run(['docker', 'ps', '-aq', '--no-trunc', '--filter', 'name=^/' + helper + '$'], timeout=20).split()
        if not ids:
            return
        require(len(ids) == 1 and re.fullmatch(r'[0-9a-f]{64}', ids[0]), 'Ambiguous Root broker helper')
        rows = docker_json('inspect', ids[0], timeout=20)
        require(len(rows) == 1, 'Ambiguous Root broker helper inspection')
        row = rows[0]
        host = row['HostConfig']
        require(row['Id'] == ids[0] and row['Name'] == '/' + helper and row['Image'] == IMAGE
                and row['Config'].get('Labels', {}).get(LABEL) == self.project
                and set(row['NetworkSettings']['Networks']) == {network}
                and host.get('ReadonlyRootfs') is True and host.get('AutoRemove') is True
                and host.get('CapDrop') == ['ALL'] and not host.get('CapAdd') and not host.get('Privileged')
                and host.get('SecurityOpt') == ['no-new-privileges:true']
                and host.get('Tmpfs') == {'/tmp': TMPFS.split(':', 1)[1]}
                and not host.get('Binds') and not host.get('PortBindings') and not host.get('PublishAllPorts')
                and not any(row['NetworkSettings'].get('Ports', {}).values())
                and all(m.get('Type') == 'tmpfs' and m.get('Destination') == '/tmp' for m in row['Mounts']),
                'Refusing cleanup of unowned/unsafe Root broker helper')
        run(['docker', 'rm', '--force', ids[0]], timeout=20)
        require(not run(['docker', 'ps', '-aq', '--filter', 'name=^/' + helper + '$'], timeout=20).strip(),
                'Root broker helper remained')

    def _execute(self, operation, proof, evidence):
        require(type(evidence) is list and not evidence, 'Root broker evidence must be empty/private')
        try:
            network, container, url = self._state()
            self.folder.mkdir(mode=0o700, exist_ok=True)
            require(not self.folder.is_symlink() and not self.folder.stat().st_mode & 0o077,
                    'Root broker intent folder must be private')
            intent = self.folder / ('root-broker-' + proof['label'] + '-' + operation + '-intent.json')
            exclusive(intent, {'operation': operation, 'project': self.project, 'proof': proof})
            B.inventory(container, proof, 0 if operation == 'publish' else 1, allow_missing=operation == 'publish')
            B.topology(container, proof, allow_missing=operation == 'publish')
            helper = 'ops-board-root-broker-' + uuid.uuid4().hex
            command = ['docker', 'run', '--rm', '-i', '--name', helper, '--pull', 'never', '--read-only',
                '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges:true', '--network', network,
                '--label', LABEL + '=' + self.project, '--tmpfs', TMPFS, '--entrypoint', 'python', IMAGE, '-c', B.PROBE]
            try:
                with tempfile.TemporaryFile() as stream:
                    stream.write(json.dumps({'operation': operation, 'url': url, 'proof': proof}).encode())
                    stream.seek(0)
                    env = {k: v for k, v in os.environ.items() if k in {'PATH', 'HOME', 'DOCKER_HOST',
                        'DOCKER_CONTEXT', 'DOCKER_CONFIG', 'DOCKER_TLS_VERIFY', 'DOCKER_CERT_PATH'}}
                    result = json.loads(run(command, timeout=60, input_file=stream, env=env))
            finally:
                self._cleanup(helper, network)
            if operation == 'publish':
                validate(result)
                require(all(frozen(result[k]) == frozen(v) for k, v in proof.items()), 'Root publish proof differs')
            else:
                require(frozen(result) == frozen({'proof': proof, 'acknowledged': True,
                    'body_base64': proof['body_base64'], 'properties': proof['properties'], 'headers': proof['headers']}),
                    'Root consumption result differs')
            require(self._state() == (network, container, url), 'Root broker transport context changed')
            B.inventory(container, proof, 1 if operation == 'publish' else 0)
            B.topology(container, proof)
            if operation == 'publish':
                exclusive(self.folder / ('root-broker-' + proof['label'] + '-published.json'), result)
            evidence.append({'operation': operation, 'transport_verified': True, 'acceptance': False})
            return result
        except Exception:
            evidence.append({'operation': operation, 'failed': True, 'retry_allowed': False})
            raise MaintenanceError('Root broker fixture failed; retain private intent, no retry') from None
        finally:
            try:
                self._context()
            finally:
                self.guard.check_outside()

    def publish(self, label, *, evidence=None):
        queue, nonce = name(label), str(uuid.uuid4())
        payload = B.payload('ops-board', label, nonce)
        proof = {**payload, 'queue': queue, 'exchange': queue, 'routing_key': queue, 'vhost': 'plane',
                 'payload': payload, 'headers': {'ops_board_fixture_nonce': nonce}, 'properties': B.properties(nonce)}
        return self._execute('publish', proof, [] if evidence is None else evidence)

    def consume(self, proof, *, evidence=None):
        validate(proof)
        self._consume_proof(proof)
        return self._execute('consume', json.loads(frozen(proof)), [] if evidence is None else evidence)

    def _consume_proof(self, proof):
        try:
            original = load(private_file(self.folder / ('root-broker-' + proof['label'] + '-published.json')))
            require(frozen(validate(original)) == frozen(proof), 'Root broker proof differs from original publication')
        except Exception:
            raise MaintenanceError('Root broker original publication proof rejected') from None


class RootColdCopyBrokerFixture(RootBrokerFixture):
    """Concrete Family consumer, never a source-project or credential override."""
    def __init__(self, family, checkpoint, *, expected_manifest, fixture_sidecar, expected_fixture_sha256):
        require(isinstance(family, Family) and not isinstance(family, RootFamily), 'Root cold copy requires isolated Family')
        self.guard, self.folder, self.project = family, family.folder, family.project
        self.checkpoint, self.expected_manifest = Path(checkpoint).resolve(), expected_manifest
        self.sidecar, self.sidecar_hash = private_file(fixture_sidecar), expected_fixture_sha256
        self.original = json.loads(frozen(validate(load(self.sidecar))))
        self._source()

    def _source(self):
        checksum, index = K.approved_source(self.guard, self.checkpoint)
        require(K.digest(self.expected_manifest) and checksum == self.expected_manifest
                and K.digest(self.sidecar_hash) and sha256(private_file(self.sidecar)) == self.sidecar_hash
                and frozen(validate(load(self.sidecar))) == frozen(self.original), 'Root cold-copy index/sidecar differs')
        prepared = load(self.folder / 'prepared-inputs.json')
        imported = load(self.folder / 'import.json')
        source = load(self.checkpoint / 'compose.json')
        actual = self.guard.config()
        require(all(source['services'][n]['image'] == IMAGE and actual['services'][n]['image'] == IMAGE
                and environment_values(source['services'][n]['environment']).get('AMQP_URL') ==
                    environment_values(actual['services'][n]['environment']).get('AMQP_URL') for n in BACKENDS),
                'Root cold-copy backend/existing AMQP credentials differ from source')
        require(prepared['checkpoint'] == str(self.checkpoint) and prepared['source_manifest_sha256'] == checksum
                and prepared['foundation_manifest_sha256'] == index['foundation_manifest_sha256']
                and prepared['no_schema_or_writer_start'] is True and imported['source_manifest_sha256'] == checksum
                and set(imported['volumes']) == set(source['volumes'])
                and len(imported['volumes']) == 11
                and all(v['files_metadata_exact'] is True and K.digest(v['source_sha256'])
                    and K.digest(v['restored_sha256']) for v in imported['volumes'].values()),
                'Root cold-copy import context differs')

    def _context(self):
        self._source()
        require(self.guard.registry.get('kind') == 'plane-reviewed-run-1'
                and self.guard.registry['projects'].get(self.guard.actor) == self.project,
                'Root cold-copy actor is not registered')
        B.name(self.project, 'admission')
        values = self.guard.inspect()
        require(set(values) == set(INFRA) and all(c['State']['Running'] is True
                and c['State']['Status'] == 'running' and c['State']['OOMKilled'] is False
                and c['State'].get('Health', {}).get('Status') in {None, 'healthy'} for c in values.values()),
                'Root cold-copy consumer requires only four running infra')
        return values, self.guard.config()

    def _network_identity(self, network):
        require(network == self.project + '_recovery', 'Root cold-copy network is not its exact recovery network')

    def _network_members(self, values):
        return {c['Id'] for c in values.values()}

    def _broker_identity(self, broker, config):
        source = load(self.checkpoint / 'compose.json')['services']['plane-mq']
        copied = config['services']['plane-mq']
        runtime = environment_values(broker['Config'].get('Env'))
        hostname = broker['Config']['Hostname']
        require(hostname == copied['hostname'] == source['hostname']
                and frozen(runtime) == frozen(environment_values(copied['environment']))
                and frozen(runtime) == frozen(environment_values(source['environment'])),
                'Root cold-copy MQ identity/environment differs from sealed source')
        node = runtime.get('RABBITMQ_NODENAME') or 'rabbit@' + hostname
        require(type(hostname) is str and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9.-]*', hostname)
                and re.fullmatch(r'[A-Za-z0-9_-]+@' + re.escape(hostname), node)
                and runtime.get('RABBITMQ_USE_LONGNAME', 'false') in {'true', 'false'},
                'Root cold-copy MQ node/longname differs')
        return node, runtime.get('RABBITMQ_USE_LONGNAME') == 'true'

    def publish(self, label, *, evidence=None):
        raise MaintenanceError('Root cold-copy adapter cannot publish')

    def _consume_proof(self, proof):
        self._source()
        require(frozen(proof) == frozen(self.original), 'Root cold-copy proof differs from original sidecar')
