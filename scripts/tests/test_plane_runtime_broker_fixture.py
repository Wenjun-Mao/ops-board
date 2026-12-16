"""Process fences and fixed-probe behavior only; mocks do not prove transport."""

import base64
import copy
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts/maintenance'))
sys.path.insert(0, str(ROOT / 'stacks/plane/maintenance/runtime'))
spec = importlib.util.spec_from_file_location('broker_fixture', ROOT / 'stacks/plane/maintenance/runtime/broker_fixture.py')
B = importlib.util.module_from_spec(spec)
spec.loader.exec_module(B)
IMAGE = 'sha256:' + 'a' * 64
CID = 'b' * 64
PROJECT = 'ops-board-rehearsal-source'
URL = 'amqp://old-user:private%40password@plane-mq:5672/plane'

# Run the actual fixed probe in a separate Python process with small fake Kombu.
# stderr traces are test-only and never supplied to native execution.
FAKE = r'''
import io,json,sys,types
r=json.load(sys.stdin); sys.stdin=io.StringIO(json.dumps(r))
p=r['proof']; fault=r.get('fault'); trace={'acked':False,'closed':False,'published':False}
class Connection:
    def __init__(self,url,**kw):
        assert kw['transport']=='pyamqp' and kw['transport_options']['confirm_publish'] is True
        self.virtual_host='plane'
    def __enter__(self): return self
    def _ensure_connection(self,**kw): assert kw['max_retries']==0
    def connect(self): self._ensure_connection(max_retries=1)
    def channel(self): return types.SimpleNamespace(auto_decode=True)
    def __exit__(self,*args):
        trace['closed']=True; print(json.dumps(trace),file=sys.stderr)
class Exchange:
    def __init__(self,name,**kw):
        assert kw=={'type':'direct','durable':True,'auto_delete':False}
class Message:
    def __init__(self):
        self.body=__import__('base64').b64decode(p['body_base64'])
        self.content_type=p['content_type']; self.content_encoding=p['content_encoding']
        self.headers=dict(p['headers']); self.properties=dict(p['properties'])
        self.properties.update(content_type=self.content_type,content_encoding=self.content_encoding,
                               application_headers=self.headers)
        self.delivery_info={'exchange':p['exchange'],'routing_key':p['routing_key']}
        self.payload=p['payload']
        if fault=='body': self.body+=b' '
        if fault=='mime': self.content_type='text/plain'
        if fault=='encoding': self.content_encoding='ascii'
        if fault=='properties': self.properties['delivery_mode']=1
        if fault=='extra-property': self.properties['expiration']='1000'
        if fault=='property-type': self.properties['priority']=False
        if fault=='headers': self.headers={'ops_board_fixture_nonce':'wrong'}
        if fault=='payload': self.payload={'wrong':True}
        if fault=='route': self.delivery_info['exchange']='foreign'
    def ack(self): trace['acked']=True
class Queue:
    def __init__(self,name,**kw):
        assert kw['durable'] and not kw['exclusive'] and not kw['auto_delete']
        assert kw['queue_arguments']=={'x-queue-type':'classic'}
        self.channel=kw['channel']
    def declare(self): pass
    def queue_declare(self,**kw):
        assert kw=={'passive':True}
        return p['queue'],(2 if fault=='nonempty' else int(r['operation']=='consume')),(1 if fault=='consumer' else 0)
    def get(self,**kw):
        assert kw=={'no_ack':False,'accept':['json']} and self.channel.auto_decode is False
        return Message()
class Producer:
    def __init__(self,channel,**kw): assert kw=={'auto_declare':False}
    def publish(self,body,**kw):
        assert isinstance(body,bytes) and kw['retry'] is False and kw['delivery_mode']==2
        assert kw['serializer']=='json' and kw['confirm_timeout']==10 and kw['timeout']==10
        trace['published']=True
def dumps(value,serializer):
    assert serializer=='json'
    return 'application/json','utf-8',json.dumps(value)
m=types.ModuleType('kombu'); m.__version__='5.5.4'
m.Connection=Connection; m.Exchange=Exchange; m.Queue=Queue; m.Producer=Producer
s=types.ModuleType('kombu.serialization'); s.dumps=dumps
sys.modules.update({'kombu':m,'kombu.serialization':s})
'''


def probe(request):
    return subprocess.run([sys.executable, '-c', FAKE + B.PROBE], input=json.dumps(request),
                          text=True, capture_output=True, timeout=5)


def seed():
    nonce = '00000000-0000-4000-8000-000000000001'
    queue = B.name(PROJECT, 'persistent')
    return {**B.payload(PROJECT, 'persistent', nonce), 'queue': queue, 'exchange': queue,
            'routing_key': queue, 'vhost': 'plane', 'payload': B.payload(PROJECT, 'persistent', nonce),
            'headers': {'ops_board_fixture_nonce': nonce}, 'properties': B.properties(nonce)}


def proof():
    result = probe({'operation': 'publish', 'url': URL, 'proof': seed()})
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


class FixtureTests(unittest.TestCase):
    def setUp(self):
        self.family = mock.Mock(spec=B.Family)
        self.family.actor = 'source'
        self.family.project = PROJECT
        self.family.registry = {'kind': 'plane-reviewed-run-1', 'projects': {'source': PROJECT,
                                'restore': 'ops-board-rehearsal-restore'},
                                'app_targets': {n: IMAGE for n in B.BACKENDS}}
        services = {n: {'image': IMAGE, 'environment': {'AMQP_URL': URL}} for n in B.BACKENDS}
        self.family.config.return_value = {'services': services}
        self.broker = {'Id': CID, 'State': {'Running': True, 'Status': 'running', 'OOMKilled': False,
                                         'Health': {'Status': 'healthy'}},
                       'Config': {'Hostname': 'plane-mq'}, 'NetworkSettings': {'Networks': {
                           PROJECT + '_recovery': {'Aliases': ['plane-mq'], 'IPAddress': '10.0.0.2'}}}}
        self.family.inspect.return_value = {'plane-mq': self.broker}

    def docker(self, *args, **kwargs):
        if args[:2] == ('image', 'inspect'):
            return [{'Id': IMAGE, 'Config': {}}]
        if args[0] == 'exec':
            if args[2] == 'rabbitmq-diagnostics':
                return ({'message': 'RabbitMQ on node rabbit@plane-mq is fully booted and running'}
                        if args[-1] == 'check_running' else {'result': 'ok'})
            return []
        raise AssertionError(args)

    def test_static_probe_publish_proof_and_exact_ack_in_separate_process(self):
        p = proof()
        self.assertIs(B.validate(p, [PROJECT]), p)
        self.assertEqual(p['body_length'], len(base64.b64decode(p['body_base64'])))
        result = probe({'operation': 'consume', 'url': URL, 'proof': p})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(json.loads(result.stdout)['acknowledged'])
        self.assertTrue(json.loads(result.stderr)['acked'])

    def test_no_healthcheck_requires_actual_native_readiness_and_alarm_proof(self):
        self.broker['State'].pop('Health')
        with mock.patch.object(B, 'docker_json', side_effect=self.docker):
            self.assertEqual(B.admit(self.family)[1], CID)
        def failed(*args, **kwargs):
            return {'result': 'error'} if args[-1] == 'check_local_alarms' else self.docker(*args, **kwargs)
        with mock.patch.object(B, 'docker_json', side_effect=failed), self.assertRaises(B.MaintenanceError):
            B.admit(self.family)
        for service in self.family.config.return_value['services'].values():
            service['environment']['AMQP_URL'] = URL.replace('amqp:', 'amqps:')
        with mock.patch.object(B, 'docker_json', side_effect=self.docker), self.assertRaises(B.MaintenanceError):
            B.admit(self.family)

    def test_static_probe_mismatches_close_without_ack_or_discard(self):
        p = proof()
        for fault in ('body', 'mime', 'encoding', 'properties', 'extra-property', 'property-type', 'headers', 'payload', 'route'):
            with self.subTest(fault=fault):
                result = probe({'operation': 'consume', 'url': URL, 'proof': p, 'fault': fault})
                self.assertEqual(result.returncode, 1)
                trace = json.loads(result.stderr.splitlines()[0])
                self.assertFalse(trace['acked'])
                self.assertTrue(trace['closed'])
                self.assertNotIn(URL, result.stderr)
        self.assertNotIn('.reject(', B.PROBE)
        self.assertNotIn('.purge(', B.PROBE)

    def test_static_probe_nonempty_or_consumed_refuses_publish(self):
        for fault in ('nonempty', 'consumer'):
            result = probe({'operation': 'publish', 'url': URL, 'proof': seed(), 'fault': fault})
            self.assertEqual(result.returncode, 1)
            self.assertFalse(json.loads(result.stderr.splitlines()[0])['published'])

    def test_static_probe_refuses_unverified_library_version_before_connecting(self):
        request = {'operation': 'publish', 'url': URL, 'proof': seed()}
        source = FAKE.replace("m.__version__='5.5.4'", "m.__version__='5.6.2'") + B.PROBE
        result = subprocess.run([sys.executable, '-c', source], input=json.dumps(request),
                                text=True, capture_output=True, timeout=5)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stderr)['error_type'], 'RuntimeError')
        self.assertNotIn(URL, result.stderr)

    def test_private_fd_command_environment_and_result_contract(self):
        commands = []
        def runner(command, **kwargs):
            commands.append(command)
            self.assertEqual(kwargs['timeout'], 60)
            self.assertNotIn(URL, str(command))
            self.assertNotIn('AMQP_URL', kwargs['env'])
            stream = kwargs['input_file']
            self.assertEqual(Path('/dev/fd/' + str(stream.fileno())).stat().st_mode & 0o777, 0o600)
            request = json.load(stream)
            self.assertEqual(request['url'], URL)
            result = probe(request)
            self.assertEqual(result.returncode, 0, result.stderr)
            return result.stdout
        with mock.patch.object(B, 'docker_json', side_effect=self.docker), \
                mock.patch.object(B, 'inventory'), mock.patch.object(B, 'topology'), mock.patch.object(B, 'run', side_effect=runner), \
                mock.patch.object(B, 'cleanup') as cleanup:
            p = B.publish(self.family, 'persistent')
            B.consume(self.family, p)
        for command in commands:
            for flag in ('--rm', '-i', '--read-only', '--tmpfs', '--cap-drop', '--security-opt'):
                self.assertIn(flag, command)
            self.assertEqual(command[command.index('--network') + 1], PROJECT + '_recovery')
            self.assertEqual(command[command.index('--pull') + 1], 'never')
            self.assertNotIn('--env', command)
            self.assertNotIn('--mount', command)
            self.assertNotIn('--volume', command)
        self.assertEqual(cleanup.call_count, 2)
        self.family.check_outside.assert_called()

    def test_unsafe_scope_label_url_role_image_volume_before_helper(self):
        changes = [lambda: setattr(self.family, 'project', 'ops-board'),
                   lambda: self.family.registry.update(kind='unknown'),
                   lambda: self.family.registry['projects'].update(source='wrong'),
                   lambda: self.family.registry['app_targets'].update(worker='sha256:' + 'c' * 64),
                   lambda: self.broker['State']['Health'].update(Status='starting'),
                   lambda: self.family.inspect.return_value.update(api={'State': {'Running': True}})]
        for change in changes:
            self.setUp(); change()
            with mock.patch.object(B, 'docker_json', side_effect=self.docker), mock.patch.object(B, 'run') as run:
                with self.assertRaises(B.MaintenanceError): B.publish(self.family, 'persistent')
                run.assert_not_called()
        self.setUp()
        for label in ('X', '../x', 'space name', 'caf\u00e9', '', 'a' * 33):
            with mock.patch.object(B, 'run') as run:
                with self.assertRaises(B.MaintenanceError): B.publish(self.family, label)
                run.assert_not_called()
        for url in ('redis://old-user:pw@plane-mq/plane', 'amqp://user:pw@foreign/plane',
                    URL + '?', URL + '#', URL + '?heartbeat=10', URL + '\n',
                    'amqp://user:pw@plane-mq:99999/plane', URL + ';amqp://user:pw@foreign/plane'):
            for s in self.family.config.return_value['services'].values(): s['environment']['AMQP_URL'] = url
            with mock.patch.object(B, 'docker_json', side_effect=self.docker), mock.patch.object(B, 'run') as run:
                with self.assertRaises(B.MaintenanceError): B.publish(self.family, 'persistent')
                run.assert_not_called()
        self.setUp()
        with mock.patch.object(B, 'docker_json', return_value=[{'Id': IMAGE, 'Config': {'Volumes': {'/data': {}}}}]), \
                mock.patch.object(B, 'run') as run:
            with self.assertRaises(B.MaintenanceError): B.publish(self.family, 'persistent')
            run.assert_not_called()

    def test_proof_tampering_rejected_before_process(self):
        p = proof()
        for field, value in [('nonce', 'invalid'), ('source_project', 'ops-board-rehearsal-foreign'),
                             ('queue', 'celery'), ('body_length', True), ('body_sha256', 'wrong'),
                             ('content_type', 'pickle'), ('confirmed', 1), ('vhost', None)]:
            changed = {**p, field: value}
            with mock.patch.object(B, 'run') as run, self.assertRaises(B.MaintenanceError):
                B.consume(self.family, changed)
            run.assert_not_called()
        changed = copy.deepcopy(p); changed['properties']['delivery_mode'] = True
        with self.assertRaises(B.MaintenanceError): B.consume(self.family, changed)

    def test_native_unacked_or_nonempty_gate(self):
        p = proof()
        for field in ('messages_ready', 'messages_unacknowledged', 'consumers'):
            row = {'name': p['queue'], 'messages_ready': 0, 'messages_unacknowledged': 0, 'consumers': 0}
            row[field] = 1
            with mock.patch.object(B, 'docker_json', return_value=[row]), self.assertRaises(B.MaintenanceError):
                B.inventory(CID, p, 0)

    def test_native_exact_queue_and_topology_required_after_publish(self):
        p = proof()
        row = {'name': p['queue'], 'messages_ready': 1, 'messages_unacknowledged': 0, 'consumers': 0,
               'type': 'classic', 'durable': True, 'exclusive': False, 'auto_delete': False,
               'arguments': [['x-queue-type', 'longstr', 'classic']], 'policy': '', 'operator_policy': ''}
        with mock.patch.object(B, 'docker_json', return_value=[row]): B.inventory(CID, p, 1)
        for field, value in [('type', 'quorum'), ('durable', 1), ('policy', 'expiry'), ('arguments', [])]:
            with mock.patch.object(B, 'docker_json', return_value=[{**row, field: value}]), \
                    self.assertRaises(B.MaintenanceError): B.inventory(CID, p, 1)
        with mock.patch.object(B, 'docker_json', return_value=[]):
            B.inventory(CID, p, 0, allow_missing=True)
            with self.assertRaises(B.MaintenanceError): B.inventory(CID, p, 0)
        exchange = {'name': p['exchange'], 'type': 'direct', 'durable': True, 'auto_delete': False,
                    'internal': False, 'arguments': []}
        binding = {'source_name': p['exchange'], 'source_kind': 'exchange', 'destination_name': p['queue'],
                   'destination_kind': 'queue', 'routing_key': p['routing_key'], 'arguments': []}
        with mock.patch.object(B, 'docker_json', side_effect=[[exchange], [binding]]): B.topology(CID, p)
        for changed in ({**binding, 'destination_name': 'celery'}, {**binding, 'source_name': 'celery'},
                        {**binding, 'routing_key': 'wrong'}):
            with mock.patch.object(B, 'docker_json', side_effect=[[exchange], [changed]]), \
                    self.assertRaises(B.MaintenanceError): B.topology(CID, p)
        with mock.patch.object(B, 'docker_json', side_effect=[[exchange], []]), \
                self.assertRaises(B.MaintenanceError): B.topology(CID, p)

    def test_timeout_cleanup_final_fences_and_private_failure_streams(self):
        failure = B.MaintenanceError('suppressed')
        failure.__cause__ = subprocess.TimeoutExpired('docker', 60, output=URL.encode(), stderr=b'private')
        evidence = []
        with mock.patch.object(B, 'docker_json', side_effect=self.docker), mock.patch.object(B, 'inventory'), mock.patch.object(B, 'topology'), \
                mock.patch.object(B, 'run', side_effect=failure), mock.patch.object(B, 'cleanup') as cleanup:
            with self.assertRaises(B.MaintenanceError) as error:
                B.publish(self.family, 'persistent', evidence=evidence)
        self.assertTrue(error.exception.__suppress_context__)
        self.assertEqual(base64.b64decode(evidence[0]['stdout_base64']), URL.encode())
        cleanup.assert_called_once()
        self.family.inspect.assert_called()
        self.family.check_outside.assert_called_once()

    def test_cleanup_only_exact_tracked_id_image_labels_network_tmpfs(self):
        with tempfile.TemporaryDirectory() as folder:
            cidfile = Path(folder) / 'cid'
            cidfile.write_text(CID)
            info = {'Id': CID, 'Image': IMAGE, 'Name': '/helper', 'Config': {'Labels': {B.LABEL: PROJECT}},
                    'NetworkSettings': {'Networks': {PROJECT + '_recovery': {}}},
                    'HostConfig': {'ReadonlyRootfs': True, 'AutoRemove': True, 'CapDrop': ['ALL'],
                                   'SecurityOpt': ['no-new-privileges:true'], 'Tmpfs': {
                        '/tmp': 'rw,noexec,nosuid,nodev,size=16m,mode=1777'}},
                    'Mounts': [{'Type': 'tmpfs', 'Destination': '/tmp'}]}
            for field, value in [('Id', 'c' * 64), ('Image', 'wrong'), ('Mounts', [{'Type': 'volume'}]),
                                 ('Config', {'Labels': {}}), ('NetworkSettings', {'Networks': {'foreign': {}}})]:
                with mock.patch.object(B, 'run', return_value=CID) as run, \
                        mock.patch.object(B, 'docker_json', return_value=[{**info, field: value}]), \
                        self.assertRaises((B.MaintenanceError, KeyError)):
                    B.cleanup(cidfile, IMAGE, PROJECT, 'helper')
                self.assertEqual(run.call_count, 1)
            with mock.patch.object(B, 'run', side_effect=[CID, '', '']) as run, \
                    mock.patch.object(B, 'docker_json', return_value=[info]):
                B.cleanup(cidfile, IMAGE, PROJECT, 'helper')
            self.assertEqual(run.call_args_list[1].args[0], ['docker', 'rm', '--force', CID])


if __name__ == '__main__':
    unittest.main()
