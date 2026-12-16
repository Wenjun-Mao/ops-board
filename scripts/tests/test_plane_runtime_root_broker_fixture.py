"""Daemon-free Root admission/transport tests; not native rollout evidence."""

import base64
import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'scripts/maintenance'), str(ROOT / 'stacks/plane/maintenance/runtime'),
               str(ROOT / 'scripts/tests')]
import root_broker_fixture as R
import root_restore
from restore import isolated_config
from root_family import ROLES
import test_plane_runtime_broker_fixture as T
from test_plane_runtime_broker_state import fixture as broker_state_fixture

URL = T.URL
CID = 'b' * 64
NETWORK = 'ops-board_plane'


def proof():
    seed = T.seed()
    nonce = seed['nonce']
    seed.update(R.B.payload('ops-board', 'persistent', nonce))
    seed['payload'] = R.B.payload('ops-board', 'persistent', nonce)
    seed.update({k: R.name('persistent') for k in ['queue', 'exchange', 'routing_key']})
    result = T.probe({'operation': 'publish', 'url': URL, 'proof': seed})
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


class RootBrokerTests(unittest.TestCase):
    def setUp(self):
        self.private = tempfile.TemporaryDirectory()
        self.addCleanup(self.private.cleanup)
        self.guard = mock.Mock(spec=R.RootFamily)
        self.guard.folder = Path(self.private.name).resolve()
        self.values = {}
        for i, n in enumerate(sorted(ROLES)):
            running = n in R.INFRA
            self.values[n] = {'Id': format(i + 1, '064x'), 'Image': R.IMAGE,
                'State': {'Running': running, 'Status': 'running' if running else 'exited',
                          'ExitCode': 0, 'OOMKilled': False},
                'Config': {'Hostname': '3bb3429c1ce3' if n == 'plane-mq' else n, 'Env': ['AMQP_URL=' + URL]},
                'NetworkSettings': {'Networks': {NETWORK: {'Aliases': [n], 'IPAddress': '172.19.0.4'}}}}
        self.config = {'services': {n: {'image': R.IMAGE, 'hostname': self.values[n]['Config']['Hostname'],
            'environment': {'AMQP_URL': URL}} for n in ROLES}}
        for n in R.BACKENDS:
            self.config['services'][n]['environment'].update(
                WEB_URL='http://hp-15:8082', CORS_ALLOWED_ORIGINS='http://hp-15:8082')
            self.values[n]['Config']['Env'] = [k + '=' + v for k, v in self.config['services'][n]['environment'].items()]
        self.guard.inspect.side_effect = lambda **kw: copy.deepcopy(self.values)
        self.guard.config.side_effect = lambda: copy.deepcopy(self.config)
        self.guard.reviewed_outside.return_value = {}
        self.adapter = R.RootBrokerFixture(self.guard)
        self.commands, self.payloads, self.helpers = [], [], {}
        self.failure = False
        self.addCleanup(mock.patch.stopall)
        mock.patch.object(R, 'docker_json', side_effect=self.docker).start()
        mock.patch.object(R, 'run', side_effect=self.fake_run).start()
        self.inventory = mock.patch.object(R.B, 'inventory').start()
        self.topology = mock.patch.object(R.B, 'topology').start()

    def docker(self, *args, **kw):
        if args[:2] == ('image', 'inspect'):
            return [{'Id': R.IMAGE, 'Os': 'linux', 'Architecture': 'amd64', 'Config': {}}]
        if args[:2] == ('network', 'inspect'):
            network = next(iter(self.values['plane-mq']['NetworkSettings']['Networks']))
            return [{'Name': network, 'Labels': {'com.docker.compose.project': self.adapter.project},
                     'Containers': {c['Id']: {} for c in self.values.values()}}]
        if args[0] == 'inspect':
            return list(self.helpers.values())
        if args[0] == 'exec':
            self.assertEqual(args[1], self.values['plane-mq']['Id'])
            if args[2] == 'rabbitmq-diagnostics':
                mq = self.values['plane-mq']['Config']
                node = R.environment_values(mq['Env']).get('RABBITMQ_NODENAME') or 'rabbit@' + mq['Hostname']
                self.assertIn(node, args)
                return ({'message': 'RabbitMQ on node ' + node + ' is fully booted and running'}
                        if args[-1] == 'check_running' else {'result': 'ok'})
            return [{'name': 'plane'}]
        self.fail(str(args))

    def helper(self, name):
        return {'Id': CID, 'Name': '/' + name, 'Image': R.IMAGE,
                'Config': {'Labels': {R.LABEL: self.adapter.project}},
                'HostConfig': {'ReadonlyRootfs': True, 'AutoRemove': True, 'CapDrop': ['ALL'],
                    'SecurityOpt': ['no-new-privileges:true'], 'Tmpfs': {'/tmp': R.TMPFS.split(':', 1)[1]}},
                'Mounts': [{'Type': 'tmpfs', 'Destination': '/tmp'}],
                'NetworkSettings': {'Networks': {
                    next(iter(self.values['plane-mq']['NetworkSettings']['Networks'])): {}}, 'Ports': {}}}

    def fake_run(self, command, **kw):
        self.commands.append(command)
        if command[:2] == ['docker', 'run']:
            request = json.loads(kw['input_file'].read())
            self.payloads.append(request)
            name = command[command.index('--name') + 1]
            self.helpers[name] = self.helper(name)
            self.assertEqual(command[-1], R.B.PROBE)
            self.assertEqual(kw['timeout'], 60)
            self.assertFalse(any(k.startswith(('MC_', 'MCLI_')) for k in kw['env']))
            if self.failure:
                raise R.MaintenanceError('private failure') from subprocess.TimeoutExpired(command, 60, output=URL)
            result = T.probe(request)
            self.assertEqual(result.returncode, 0, result.stderr)
            return result.stdout
        if command[:2] == ['docker', 'ps']:
            return '\n'.join(r['Id'] for r in self.helpers.values())
        if command[:3] == ['docker', 'rm', '--force']:
            self.helpers.clear()
            return ''
        self.fail(str(command))

    def test_root_publish_consume_fixed_codec_private_stdin_and_exact_cleanup(self):
        evidence = []
        with mock.patch.dict(R.os.environ, {'MC_HOST_secret': URL, 'UNRELATED_SECRET': URL}):
            p = self.adapter.publish('persistent', evidence=evidence)
        R.validate(p)
        self.assertEqual(p['source_project'], 'ops-board')
        self.assertEqual(p['queue'], R.name('persistent'))
        result = self.adapter.consume(p)
        self.assertIs(result['acknowledged'], True)
        self.assertEqual(result['body_base64'], p['body_base64'])
        self.assertEqual(self.payloads[0]['url'], URL)
        command = self.commands[0]
        self.assertNotIn(URL, ' '.join(command))
        self.assertEqual(command[command.index('--network') + 1], NETWORK)
        self.assertEqual(command[command.index('--entrypoint') + 2], R.IMAGE)
        for option in ['--mount', '--volume', '-v', '--env', '-e', '--env-file', '-p', '--publish', '--privileged']:
            self.assertNotIn(option, command)
        self.assertFalse(self.helpers)
        self.assertEqual(evidence, [{'operation': 'publish', 'transport_verified': True, 'acceptance': False}])
        self.guard.check_outside.assert_called()
        self.assertNotEqual(R.name('persistent'), R.name('other'))
        self.assertNotEqual(R.name('persistent'), R.B.name(T.PROJECT, 'persistent'))

    def test_native_selection_and_immutable_backend_network_vhost_node_refusals(self):
        for guard in [object(), mock.Mock(spec=R.Family)]:
            with self.assertRaises(R.MaintenanceError):
                R.RootBrokerFixture(guard)
        mutations = [lambda: self.values['api']['State'].update(Running=True),
            lambda: self.values['migrator']['State'].update(ExitCode=1),
            lambda: self.values['plane-db']['State'].update(Running=False),
            lambda: self.values['worker'].update(Image='sha256:' + 'a' * 64),
            lambda: self.config['services']['migrator'].update(image='sha256:' + 'a' * 64),
            lambda: self.values['api']['NetworkSettings']['Networks'].update(foreign={}),
            lambda: self.values['plane-mq']['Config'].update(Hostname='foreign'),
            lambda: self.values['worker']['Config'].update(Env=['AMQP_URL=foreign'])]
        for mutation in mutations:
            values, config = copy.deepcopy(self.values), copy.deepcopy(self.config)
            mutation()
            with self.assertRaises(R.MaintenanceError): self.adapter._state()
            self.values, self.config = values, config
        for url in [URL.replace('/plane', '/'), URL.replace('plane-mq:', 'external:'),
                    URL.replace('amqp:', 'amqps:'), URL.replace('5672', '5673'), URL + '?x=1']:
            for n in R.BACKENDS:
                self.config['services'][n]['environment']['AMQP_URL'] = url
                self.values[n]['Config']['Env'] = ['AMQP_URL=' + url]
            with self.assertRaises(R.MaintenanceError): self.adapter._state()
        self.assertFalse(self.commands)

    def test_native_image_network_and_actual_vhost_not_inferred(self):
        for selector, change in [('image', lambda r: r['Config'].update(Volumes={'/data': {}})),
                                 ('image', lambda r: r.update(Architecture='arm64')),
                                 ('network', lambda r: r['Labels'].clear()),
                                 ('network', lambda r: r['Containers'].update(foreign={})),
                                 ('exec', lambda r: r.update(name='/'))]:
            def altered(*args, **kw):
                rows = self.docker(*args, **kw)
                if args[0] == selector and isinstance(rows, list): change(rows[0])
                return rows
            with mock.patch.object(R, 'docker_json', side_effect=altered), self.assertRaises(R.MaintenanceError):
                self.adapter._state()

    def test_root_shared_network_only_admits_recorded_unselected_root_members(self):
        peer = 'f' * 64
        self.guard.reviewed_outside.return_value = {peer: {
            'project': 'ops-board', 'service': 'homepage'}}
        def shared(*args, **kwargs):
            rows = self.docker(*args, **kwargs)
            if args[:2] == ('network', 'inspect'):
                rows[0]['Containers'][peer] = {}
            return rows
        with mock.patch.object(R, 'docker_json', side_effect=shared):
            self.adapter._state()
            self.guard.reviewed_outside.return_value[peer]['project'] = 'foreign'
            with self.assertRaises(R.MaintenanceError):
                self.adapter._state()
            self.guard.reviewed_outside.return_value = {}
            with self.assertRaises(R.MaintenanceError):
                self.adapter._state()

    def test_proof_forgery_full_fields_and_typed_properties_before_process(self):
        p = proof()
        for key, value in [('nonce', 'bad'), ('source_project', T.PROJECT), ('queue', 'celery'),
                           ('body_length', True), ('body_sha256', 'wrong'), ('confirmed', 1),
                           ('vhost', '/'), ('content_encoding', 'ascii'), ('content_type', 'pickle'),
                           ('body_base64', '!!'), ('headers', {'ops_board_fixture_nonce': 1})]:
            with self.assertRaises(R.MaintenanceError): self.adapter.consume({**p, key: value})
        for field in ['properties', 'payload', 'headers']:
            changed = copy.deepcopy(p); changed[field]['extra'] = True
            with self.assertRaises(R.MaintenanceError): self.adapter.consume(changed)
        changed = copy.deepcopy(p); changed['properties']['priority'] = False
        with self.assertRaises(R.MaintenanceError): self.adapter.consume(changed)
        with self.assertRaises(R.MaintenanceError): self.adapter.consume({**p, 'extra': 1})
        self.assertFalse(self.commands)

    def test_actual_fixed_probe_mismatches_never_ack(self):
        for fault in ['body', 'mime', 'encoding', 'properties', 'extra-property', 'property-type',
                      'headers', 'payload', 'route']:
            result = T.probe({'operation': 'consume', 'url': URL, 'proof': proof(), 'fault': fault})
            self.assertEqual(result.returncode, 1)
            self.assertFalse(json.loads(result.stderr.splitlines()[0])['acked'])

    def test_root_consume_binds_original_publication_not_only_logical_payload(self):
        p = self.adapter.publish('persistent')
        changed = copy.deepcopy(p)
        body = base64.b64decode(changed['body_base64']) + b' '
        changed.update(body_base64=base64.b64encode(body).decode(), body_length=len(body),
                       body_sha256=R.hashlib.sha256(body).hexdigest())
        R.validate(changed)
        count = len(self.payloads)
        with self.assertRaises(R.MaintenanceError): self.adapter.consume(changed)
        self.assertEqual(len(self.payloads), count)

    def test_repeat_publish_consume_and_failed_attempt_are_exclusively_blocked(self):
        p = self.adapter.publish('persistent')
        self.adapter.consume(p)
        count = len(self.payloads)
        for operation in [lambda: self.adapter.publish('persistent'), lambda: self.adapter.consume(p)]:
            with self.assertRaises(R.MaintenanceError): operation()
        self.assertEqual(len(self.payloads), count)
        self.failure = True
        evidence = []
        with self.assertRaises(R.MaintenanceError) as caught:
            self.adapter.publish('timeout', evidence=evidence)
        self.assertNotIn(URL, str(caught.exception))
        self.assertNotIn(URL, json.dumps(evidence))
        self.assertFalse(self.helpers)
        count = len(self.payloads)
        with self.assertRaises(R.MaintenanceError): self.adapter.publish('timeout')
        self.assertEqual(len(self.payloads), count)
        self.assertTrue((self.guard.folder / 'root-broker-timeout-publish-intent.json').exists())

    def test_cleanup_refuses_foreign_identity_security_network_mounts_or_ports(self):
        for corrupt in [lambda r: r.update(Image='foreign'), lambda r: r.update(Name='/foreign'),
            lambda r: r['Config']['Labels'].clear(), lambda r: r['NetworkSettings']['Networks'].update(foreign={}),
            lambda r: r.update(Mounts=[{'Type': 'volume', 'Destination': '/data'}]),
            lambda r: r['HostConfig'].update(CapDrop=[]), lambda r: r['HostConfig'].update(Privileged=True),
            lambda r: r['HostConfig'].update(PortBindings={'80/tcp': [{'HostPort': '80'}]})]:
            self.helpers = {'helper': self.helper('helper')}; corrupt(self.helpers['helper'])
            self.commands.clear()
            with self.assertRaises(R.MaintenanceError): self.adapter._cleanup('helper', NETWORK)
            self.assertFalse(any(c[:3] == ['docker', 'rm', '--force'] for c in self.commands))

    def test_cleanup_precedes_final_full_guard_and_outside_even_timeout(self):
        events = []
        self.failure = True
        original = self.adapter._cleanup
        def cleanup(*args):
            events.append('cleanup'); original(*args)
        with mock.patch.object(self.adapter, '_cleanup', side_effect=cleanup), \
             mock.patch.object(self.adapter, '_context', wraps=self.adapter._context) as context:
            self.guard.inspect.side_effect = lambda **kw: (events.append('guard') or copy.deepcopy(self.values))
            self.guard.check_outside.side_effect = lambda: events.append('outside')
            with self.assertRaises(R.MaintenanceError): self.adapter.publish('timeout')
        self.assertEqual(events[-3:], ['cleanup', 'guard', 'outside'])
        self.assertGreaterEqual(context.call_count, 2)

    def test_cleanup_refusal_still_runs_final_guard_and_outside(self):
        self.failure = True
        original = self.adapter._cleanup
        def refuse(helper, network):
            self.helpers[helper]['Image'] = 'foreign'
            original(helper, network)
        with mock.patch.object(self.adapter, '_cleanup', side_effect=refuse):
            with self.assertRaises(R.MaintenanceError): self.adapter.publish('timeout')
        self.assertTrue(self.helpers)
        self.guard.check_outside.assert_called_once()
        self.assertGreaterEqual(self.guard.inspect.call_count, 2)
        self.assertFalse(any(c[:3] == ['docker', 'rm', '--force'] for c in self.commands))

    def cold_copy(self, *, hostname='3bb3429c1ce3', node=None, longname=False):
        folder = Path(self.private.name).resolve()
        checkpoint = folder / 'source'; checkpoint.mkdir(mode=0o700)
        actor = folder / 'restore'; actor.mkdir(mode=0o700)
        self.values['plane-mq']['Config']['Hostname'] = hostname
        mq = self.config['services']['plane-mq']
        mq['hostname'] = hostname
        if node is not None:
            mq['environment']['RABBITMQ_NODENAME'] = node
        if longname:
            mq['environment']['RABBITMQ_USE_LONGNAME'] = 'true'
        self.values['plane-mq']['Config']['Env'] = [k + '=' + v for k, v in mq['environment'].items()]
        self.config['volumes'] = {'volume-' + str(i): {} for i in range(11)}
        R.exclusive(checkpoint / 'compose.json', self.config)
        containers = copy.deepcopy(list(self.values.values()))
        for n, container in zip(self.values, containers):
            container['Config']['Labels'] = {'com.docker.compose.service': n}
        # Use the real pure restore transformations, not a Root-shaped mock copy.
        copied = isolated_config(self.config, containers, {'source_root': str(ROOT), 'services': list(ROLES),
            'volumes': self.config['volumes']}, actor, T.PROJECT)
        self.config = root_restore.browser_config(copied, 'http://localhost:18108', 'http://hp-15:8082')
        R.exclusive(checkpoint / 'manifest.json', {})
        checksum = R.sha256(checkpoint / 'manifest.json')
        R.exclusive(folder / 'fixture.json', proof())
        R.exclusive(actor / 'prepared-inputs.json', {'checkpoint': str(checkpoint),
            'source_manifest_sha256': checksum, 'foundation_manifest_sha256': 'a' * 64,
            'no_schema_or_writer_start': True})
        R.exclusive(actor / 'import.json', {'source_manifest_sha256': checksum, 'volumes': {
            n: {'files_metadata_exact': True, 'source_sha256': 'b' * 64, 'restored_sha256': 'c' * 64}
            for n in self.config['volumes']}})
        family = mock.Mock(spec=R.Family)
        family.root, family.folder, family.project, family.actor = folder, actor, T.PROJECT, 'restore'
        family.registry = {'kind': 'plane-reviewed-run-1', 'projects': {'restore': T.PROJECT},
            'root_sources': {str(checkpoint): {'manifest_sha256': checksum, 'foundation_manifest_sha256': 'a' * 64}}}
        family.config.side_effect = lambda: copy.deepcopy(self.config)
        self.values = {n: v for n, v in self.values.items() if n in R.INFRA}
        for n, value in self.values.items():
            value['NetworkSettings']['Networks'] = {T.PROJECT + '_recovery': {'Aliases': [n], 'IPAddress': '172.16.254.4'}}
        family.inspect.side_effect = lambda: copy.deepcopy(self.values)
        mock.patch.object(R.K, 'validate', return_value={'foundation_manifest_sha256': 'a' * 64}).start()
        self.adapter = R.RootColdCopyBrokerFixture(family, checkpoint, expected_manifest=checksum,
            fixture_sidecar=folder / 'fixture.json', expected_fixture_sha256=R.sha256(folder / 'fixture.json'))
        return family, checkpoint

    def test_registered_root_cold_copy_consumes_original_not_source_spoof(self):
        family, _ = self.cold_copy(hostname='copied-mq')
        p = proof()
        self.assertTrue(self.adapter.consume(p)['acknowledged'])
        self.assertEqual(self.payloads[0]['proof']['source_project'], 'ops-board')
        self.assertEqual(family.project, T.PROJECT)
        self.assertEqual(self.commands[0][self.commands[0].index('--network') + 1], T.PROJECT + '_recovery')
        self.assertEqual(self.commands[0][self.commands[0].index('--label') + 1], R.LABEL + '=' + T.PROJECT)
        with self.assertRaises(R.MaintenanceError): self.adapter.publish('new')
        with self.assertRaises(R.MaintenanceError): self.adapter.consume(p)
        self.assertEqual(len(self.payloads), 1)

    def test_root_index_import_sidecar_and_source_credentials_are_required(self):
        family, checkpoint = self.cold_copy()
        entry = family.registry['root_sources'][str(checkpoint)]
        family.registry['root_sources'].clear()
        with self.assertRaises(R.MaintenanceError): self.adapter.consume(proof())
        family.registry['root_sources'][str(checkpoint)] = {**entry, 'manifest_sha256': 'd' * 64}
        with self.assertRaises(R.MaintenanceError): self.adapter.consume(proof())
        family.registry['root_sources'][str(checkpoint)] = entry
        self.config['services']['api']['environment']['AMQP_URL'] = URL.replace('old-user', 'fake-account')
        with self.assertRaises(R.MaintenanceError): self.adapter.consume(proof())
        self.config['services']['api']['environment']['AMQP_URL'] = URL
        prepared = family.folder / 'prepared-inputs.json'
        data = R.load(prepared); data['source_manifest_sha256'] = 'd' * 64
        prepared.unlink(); R.exclusive(prepared, data)
        with self.assertRaises(R.MaintenanceError): self.adapter.consume(proof())
        data['source_manifest_sha256'] = entry['manifest_sha256']
        prepared.unlink(); R.exclusive(prepared, data)
        self.adapter.sidecar.chmod(0o644)
        with self.assertRaises(R.MaintenanceError): self.adapter.consume(proof())
        self.assertFalse(self.commands)

    def test_copy_captured_hostname_node_and_longnames_not_live_root_literals(self):
        family, _ = self.cold_copy(hostname='captured-mq.test', node='broker@captured-mq.test', longname=True)
        with mock.patch.object(R, 'docker_json', wraps=self.docker) as native:
            self.assertTrue(self.adapter.consume(proof())['acknowledged'])
        diagnostic = [call.args for call in native.call_args_list if len(call.args) > 2
                      and call.args[2] == 'rabbitmq-diagnostics']
        self.assertTrue(diagnostic)
        self.assertTrue(all('broker@captured-mq.test' in args and '--longnames' in args for args in diagnostic))
        self.assertFalse(self.helpers)
        family.check_outside.assert_called()

    def test_copy_refuses_root_network_or_unsealed_hostname_environment(self):
        self.cold_copy()
        values, config = copy.deepcopy(self.values), copy.deepcopy(self.config)
        for mutation in [lambda: [v['NetworkSettings'].update(Networks={NETWORK: {'Aliases': [n]}})
                                 for n, v in self.values.items()],
            lambda: self.values['plane-mq']['Config'].update(Hostname='other'),
            lambda: self.config['services']['plane-mq'].update(hostname='other'),
            lambda: self.values['plane-mq']['Config']['Env'].append('RABBITMQ_NODENAME=foreign@3bb3429c1ce3'),
            lambda: self.config['services']['plane-mq']['environment'].update(RABBITMQ_DEFAULT_USER='fake')]:
            mutation()
            with self.assertRaises(R.MaintenanceError): self.adapter.consume(proof())
            self.values, self.config = copy.deepcopy(values), copy.deepcopy(config)
        self.assertFalse(self.commands)

    def test_copy_timeout_cleanup_uses_actor_network_label_and_final_fences(self):
        family, _ = self.cold_copy()
        self.failure = True
        with self.assertRaises(R.MaintenanceError): self.adapter.consume(proof())
        self.assertFalse(self.helpers)
        self.assertTrue(any(c[:3] == ['docker', 'rm', '--force'] for c in self.commands))
        family.check_outside.assert_called_once()
        helper = self.helper('helper')
        for mutate in [lambda r: r['Config']['Labels'].update({R.LABEL: 'ops-board'}),
                       lambda r: r['NetworkSettings'].update(Networks={NETWORK: {}})]:
            self.helpers = {'helper': copy.deepcopy(helper)}; mutate(self.helpers['helper'])
            self.commands.clear()
            with self.assertRaises(R.MaintenanceError):
                self.adapter._cleanup('helper', T.PROJECT + '_recovery')
            self.assertFalse(any(c[:3] == ['docker', 'rm', '--force'] for c in self.commands))

    def test_cold_copy_rejects_writers_or_changed_original_bytes_even_valid_hash(self):
        self.cold_copy()
        self.values['api'] = copy.deepcopy(self.values['plane-db'])
        with self.assertRaises(R.MaintenanceError): self.adapter.consume(proof())
        del self.values['api']
        changed = proof()
        body = base64.b64decode(changed['body_base64']) + b' '
        changed.update(body_base64=base64.b64encode(body).decode(), body_length=len(body),
                       body_sha256=R.hashlib.sha256(body).hexdigest())
        R.validate(changed)
        with self.assertRaises(R.MaintenanceError): self.adapter.consume(changed)
        self.assertFalse(self.commands)


class RetainedTests(unittest.TestCase):
    def setUp(self):
        self.proof = proof()
        self.state = broker_state_fixture()
        queue = copy.deepcopy(self.state['queues'][0])
        queue.update(vhost=self.proof['vhost'], name=self.proof['queue'], messages=1,
            messages_ready=1, messages_persistent=1, message_bytes=self.proof['body_length'],
            message_bytes_ready=self.proof['body_length'], arguments=[['x-queue-type', 'longstr', 'classic']])
        self.state['queues'].append(queue)
        self.state['definitions']['queues'].append({k: queue[k] for k in ['vhost', 'name', 'durable', 'auto_delete']}
            | {'arguments': {'x-queue-type': 'classic'}})

    def test_root_retained_is_pure_and_never_calls_isolated_proof_validator(self):
        before = copy.deepcopy(self.state)
        with mock.patch.object(R.B, 'validate', side_effect=AssertionError('isolated admission')), \
             mock.patch.object(R, 'run') as run, mock.patch.object(R, 'docker_json') as docker:
            self.assertEqual(R.retained(self.state, self.proof), {
                'one_confirmed_owned_fixture_retained': True, 'all_other_queues_empty_without_consumers': True})
        run.assert_not_called(); docker.assert_not_called()
        self.assertEqual(self.state, before)

    def test_every_count_requires_int_not_bool_float_and_exact_value(self):
        for field in R.Q.COUNTS:
            original = self.state['queues'][-1][field]
            for value in [bool(original), float(original), original + 1]:
                changed = copy.deepcopy(self.state); changed['queues'][-1][field] = value
                with self.subTest(field=field, value=value), self.assertRaises(R.MaintenanceError):
                    R.retained(changed, self.proof)

    def test_retained_topology_exact_owned_queue_and_root_proof_required(self):
        for field, value in [('type', 'quorum'), ('durable', 1), ('auto_delete', True),
            ('exclusive', True), ('arguments', []), ('policy', 'expiry'), ('operator_policy', 'limit'),
            ('name', 'foreign'), ('vhost', '/')]:
            changed = copy.deepcopy(self.state); changed['queues'][-1][field] = value
            with self.subTest(field=field), self.assertRaises(R.MaintenanceError):
                R.retained(changed, self.proof)
        with self.assertRaises(R.MaintenanceError): R.retained(self.state, T.proof())
        with self.assertRaises(R.MaintenanceError):
            R.retained(self.state, {**self.proof, 'body_length': True})
        duplicate = copy.deepcopy(self.state); duplicate['queues'].append(copy.deepcopy(duplicate['queues'][-1]))
        with self.assertRaises(R.MaintenanceError): R.retained(duplicate, self.proof)

    def test_all_other_queues_in_every_vhost_empty_without_consumers(self):
        for index in [0, 1]:
            for update in [{'consumers': 1}, {'messages': 1, 'messages_ready': 1},
                           {'messages': 1, 'messages_unacknowledged': 1}]:
                changed = copy.deepcopy(self.state); changed['queues'][index].update(update)
                with self.subTest(vhost=changed['queues'][index]['vhost'], update=update), \
                     self.assertRaises(R.MaintenanceError): R.retained(changed, self.proof)


if __name__ == '__main__':
    unittest.main()
