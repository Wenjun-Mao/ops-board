"""Private persistent canary, not Plane task acceptance or checkpoint authority.

Caller holds the maintenance lock. publish(family, label, *, evidence=None) and
consume(family, proof, *, evidence=None) return private JSON-safe proofs. Optional
empty evidence lists retain secret-bearing failed streams; never log them. No
retry, purge, deletion, credentials change, or caller-provided code is admitted.
Queue/exchange/routing names bind the original actor project and safe label; a
restored actor may consume only a source project in its same frozen registry.
Kombu 5.5.4 is required from the shared frozen v1.4.2 backend image, never installed.
"""

import base64
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
from urllib.parse import unquote, urlsplit
import uuid

from common import MaintenanceError, docker_json, run
from configuration import APPS, BACKENDS
from credentials import environment_values
from family import Family

LABEL = 'ops-board.broker-fixture'
PROJECT = r'ops-board-rehearsal-[a-z0-9][a-z0-9-]{0,30}'
SAFE = r'[a-z0-9][a-z0-9-]{0,31}'


def require(condition):
    if not condition:
        raise MaintenanceError('Private broker fixture contract failed; review evidence, no retry')


def name(project, label):
    require(type(project) is str and re.fullmatch(PROJECT, project) is not None)
    require(type(label) is str and re.fullmatch(SAFE, label) is not None)
    return 'ops-board-maintenance-' + project.removeprefix('ops-board-rehearsal-') + '-' + label


def payload(project, label, nonce):
    return {'contract': 'ops-board-broker-fixture-1', 'source_project': project,
            'label': label, 'nonce': nonce}


def properties(nonce):
    return {'delivery_mode': 2, 'priority': 0, 'message_id': nonce,
            'correlation_id': nonce, 'type': 'ops-board-broker-fixture-1',
            'app_id': 'ops-board-maintenance'}


def validate(proof, projects):
    require(type(proof) is dict and set(proof) == {
        'contract', 'source_project', 'label', 'nonce', 'queue', 'exchange',
        'routing_key', 'vhost', 'body_base64', 'body_sha256', 'body_length',
        'content_type', 'content_encoding', 'payload', 'headers', 'properties', 'confirmed'})
    project, label, nonce = (proof[k] for k in ('source_project', 'label', 'nonce'))
    require(project in projects and type(nonce) is str and str(uuid.UUID(nonce)) == nonce
            and uuid.UUID(nonce).version == 4)
    require(proof['contract'] == 'ops-board-broker-fixture-1' and proof['confirmed'] is True)
    require(all(proof[k] == name(project, label) for k in ('queue', 'exchange', 'routing_key')))
    require(type(proof['vhost']) is str and bool(proof['vhost']))
    require(proof['content_type'] == 'application/json' and proof['content_encoding'] == 'utf-8')
    require(type(proof['body_base64']) is str)
    body = base64.b64decode(proof['body_base64'], validate=True)
    require(type(proof['body_length']) is int and proof['body_length'] == len(body)
            and proof['body_sha256'] == hashlib.sha256(body).hexdigest())
    expected = payload(project, label, nonce)
    require(json.dumps(proof['payload'], sort_keys=True) == json.dumps(expected, sort_keys=True)
            and json.loads(body) == expected)
    require(proof['headers'] == {'ops_board_fixture_nonce': nonce})
    require(json.dumps(proof['properties'], sort_keys=True) == json.dumps(properties(nonce), sort_keys=True))
    return proof


# Fixed code only: stdin carries existing URL and structured operation, not code.
PROBE = r'''
import base64,hashlib,json,signal,socket,sys,traceback
signal.alarm(45)
socket.setdefaulttimeout(10)
def check(ok):
    if not ok: raise RuntimeError('fixture contract')
try:
    import kombu
    from kombu import Connection,Exchange,Queue,Producer
    from kombu.serialization import dumps
    check(kombu.__version__ == '5.5.4')
    class SingleConnection(Connection):
        # Kombu connect/channel properties otherwise allow one implicit retry.
        def _ensure_connection(self,*args,**kwargs):
            kwargs['max_retries']=0
            return super()._ensure_connection(*args,**kwargs)
    request=json.load(sys.stdin)
    p=request['proof']
    with SingleConnection(request['url'],transport='pyamqp',ssl=False,connect_timeout=10,
                    transport_options={'confirm_publish':True,'read_timeout':10,'write_timeout':10}) as conn:
        conn.connect()
        check(conn.virtual_host == p['vhost'])
        channel=conn.channel()
        channel.auto_decode=False
        exchange=Exchange(p['exchange'],type='direct',durable=True,auto_delete=False)
        queue=Queue(p['queue'],exchange=exchange,routing_key=p['routing_key'],
                    durable=True,exclusive=False,auto_delete=False,
                    queue_arguments={'x-queue-type':'classic'},channel=channel)
        if request['operation'] == 'publish':
            queue.declare()
            _,count,consumers=queue.queue_declare(passive=True)
            check(count == 0 and consumers == 0)
            mime,encoding,body=dumps(p['payload'],serializer='json')
            body=body.encode(encoding) if isinstance(body,str) else body
            p.update(body_base64=base64.b64encode(body).decode(),
                     body_sha256=hashlib.sha256(body).hexdigest(),body_length=len(body),
                     content_type=mime,content_encoding=encoding)
            Producer(channel,auto_declare=False).publish(body,exchange=exchange,
                routing_key=p['routing_key'],serializer='json',content_type=mime,
                content_encoding=encoding,headers=p['headers'],retry=False,
                timeout=10,confirm_timeout=10,**p['properties'])
            p['confirmed']=True
            print(json.dumps(p))
        else:
            check(request['operation'] == 'consume')
            _,count,consumers=queue.queue_declare(passive=True)
            check(count == 1 and consumers == 0)
            message=queue.get(no_ack=False,accept=['json'])
            check(message is not None)
            body=message.body
            check(isinstance(body,bytes))
            check(body == base64.b64decode(p['body_base64'],validate=True)
                  and hashlib.sha256(body).hexdigest() == p['body_sha256']
                  and len(body) == p['body_length'])
            check(message.content_type == p['content_type'] and message.content_encoding == p['content_encoding'])
            check(message.headers == p['headers'])
            actual=dict(message.properties)
            # py-amqp properties separate these three fields in Kombu Message.
            for key in ('content_type','content_encoding','application_headers'):
                actual.pop(key,None)
            check(json.dumps(actual,sort_keys=True) == json.dumps(p['properties'],sort_keys=True))
            check(message.delivery_info['exchange'] == p['exchange']
                  and message.delivery_info['routing_key'] == p['routing_key'])
            check(message.payload == p['payload'])
            message.ack()
            print(json.dumps({'proof':p,'acknowledged':True,'body_base64':base64.b64encode(body).decode(),
                              'properties':actual,'headers':message.headers}))
except Exception as error:
    # No secret-bearing traceback or exception repr crosses the private boundary.
    print(json.dumps({'error_type':type(error).__name__,'frames':[
        {'file':frame.filename,'line':frame.lineno}
        for frame in traceback.extract_tb(error.__traceback__)]}),file=sys.stderr)
    sys.exit(1)
'''


def admit(family):
    require(isinstance(family, Family))
    require(family.registry.get('kind') == 'plane-reviewed-run-1'
            and family.registry['projects'].get(family.actor) == family.project)
    name(family.project, 'admission')
    actors, config = family.inspect(), family.config()
    require(not any(c['State']['Running'] for n, c in actors.items() if n in APPS))
    broker = actors['plane-mq']
    state = broker['State']
    require(state['Running'] is True and state['Status'] == 'running'
            and state['OOMKilled'] is False and state.get('Health', {}).get('Status') in {None, 'healthy'})
    image = family.registry['app_targets']['api']
    require(type(image) is str and re.fullmatch(r'sha256:[0-9a-f]{64}', image) is not None)
    require(all(family.registry['app_targets'][n] == image and config['services'][n]['image'] == image
                for n in BACKENDS))
    info = docker_json('image', 'inspect', image, timeout=20)
    require(len(info) == 1 and info[0]['Id'] == image and not info[0]['Config'].get('Volumes'))
    urls = [environment_values(config['services'][n]['environment']).get('AMQP_URL') for n in BACKENDS]
    require(all(type(u) is str and u == urls[0] and u for u in urls))
    url = urls[0]
    target = urlsplit(url)
    network = broker['NetworkSettings']['Networks'][family.project + '_recovery']
    hosts = {broker['Config']['Hostname'], network.get('IPAddress'), network.get('GlobalIPv6Address')}
    hosts.update(network.get('Aliases') or [])
    require(target.scheme == 'amqp' and target.hostname and target.hostname in hosts
            and bool(target.username) and bool(target.password)
            and (target.port is None or 1 <= target.port <= 65535)
            and '?' not in url and '#' not in url and ';' not in url
            and not any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in url))
    vhost = unquote(target.path[1:]) if target.path.startswith('/') else '/'
    vhost = vhost or '/'
    require(not any(ord(c) < 32 or ord(c) == 127 for c in vhost))
    runtime = environment_values(broker['Config'].get('Env'))
    node = runtime.get('RABBITMQ_NODENAME') or 'rabbit@' + broker['Config']['Hostname']
    require(re.fullmatch(r'[A-Za-z0-9_-]+@' + re.escape(broker['Config']['Hostname']), node) is not None)
    diagnostic = ['exec', broker['Id'], 'rabbitmq-diagnostics', '-q', '-n', node,
                  '--timeout', '15', '--formatter=json']
    if runtime.get('RABBITMQ_USE_LONGNAME') == 'true':
        diagnostic.append('--longnames')
    require(docker_json(*diagnostic, 'check_running', timeout=20) == {
        'message': 'RabbitMQ on node ' + node + ' is fully booted and running'})
    require(docker_json(*diagnostic, 'check_local_alarms', timeout=20) == {'result': 'ok'})
    return image, broker['Id'], url, vhost


def inventory(container, proof, ready, *, allow_missing=False):
    rows = docker_json('exec', container, 'rabbitmqctl', 'list_queues', '--vhost', proof['vhost'],
                       'name', 'messages_ready', 'messages_unacknowledged', 'consumers',
                       'type', 'durable', 'auto_delete', 'exclusive', 'arguments', 'policy', 'operator_policy',
                       '--formatter=json', timeout=20)
    found = [r for r in rows if r['name'] == proof['queue']]
    require(len(found) <= 1)
    if not found:
        require(allow_missing and ready == 0)
        return
    require(all(type(found[0][key]) is int and found[0][key] == value for key, value in
                [('messages_ready', ready), ('messages_unacknowledged', 0), ('consumers', 0)]))
    row = found[0]
    require(row['type'] == 'classic' and row['durable'] is True and row['auto_delete'] is False
            and row['exclusive'] is False and row['policy'] == row['operator_policy'] == ''
            and row['arguments'] == [['x-queue-type', 'longstr', 'classic']])


def topology(container, proof, *, allow_missing=False):
    """Never add a binding to an existing exchange with foreign destinations."""
    exchanges = docker_json('exec', container, 'rabbitmqctl', 'list_exchanges', '--vhost', proof['vhost'],
                           'name', 'type', 'durable', 'auto_delete', 'internal', 'arguments',
                           '--formatter=json', timeout=20)
    own = [r for r in exchanges if r['name'] == proof['exchange']]
    require(len(own) <= 1)
    require(own or allow_missing)
    if own:
        require(json.dumps(own[0], sort_keys=True) == json.dumps({
            'name': proof['exchange'], 'type': 'direct', 'durable': True,
            'auto_delete': False, 'internal': False, 'arguments': []}, sort_keys=True))
    bindings = docker_json('exec', container, 'rabbitmqctl', 'list_bindings', '--vhost', proof['vhost'],
                          'source_name', 'source_kind', 'destination_name', 'destination_kind',
                          'routing_key', 'arguments', '--formatter=json', timeout=20)
    bound = False
    for row in bindings:
        if row['source_name'] == proof['exchange'] or row['destination_name'] == proof['queue']:
            require(row['source_name'] in {'', proof['exchange']} and row['source_kind'] == 'exchange'
                    and row['destination_name'] == proof['queue'] and row['destination_kind'] == 'queue'
                    and row['routing_key'] == proof['routing_key'] and row['arguments'] == [])
            bound |= row['source_name'] == proof['exchange']
    require(bound or allow_missing)


def cleanup(cidfile, image, project, helper):
    if not cidfile.exists():
        return
    cid = cidfile.read_text().strip()
    require(re.fullmatch(r'[0-9a-f]{64}', cid) is not None)
    ids = run(['docker', 'ps', '-aq', '--no-trunc', '--filter', 'id=' + cid], timeout=20).split()
    if not ids:
        return
    require(ids == [cid])
    info = docker_json('inspect', cid, timeout=20)[0]
    require(info['Id'] == cid and info['Image'] == image and info['Name'] == '/' + helper
            and info['Config'].get('Labels', {}).get(LABEL) == project
            and set(info['NetworkSettings']['Networks']) == {project + '_recovery'}
            and info['HostConfig']['ReadonlyRootfs'] is True
            and info['HostConfig'].get('AutoRemove') is True
            and info['HostConfig'].get('CapDrop') == ['ALL']
            and info['HostConfig'].get('SecurityOpt') == ['no-new-privileges:true']
            and info['HostConfig'].get('Tmpfs') == {'/tmp': 'rw,noexec,nosuid,nodev,size=16m,mode=1777'}
            and all(m['Type'] == 'tmpfs' and m['Destination'] == '/tmp' for m in info['Mounts']))
    run(['docker', 'rm', '--force', cid], timeout=20)
    require(not run(['docker', 'ps', '-aq', '--no-trunc', '--filter', 'id=' + cid], timeout=20).strip())


def execute(family, operation, proof, evidence):
    require(type(evidence) is list and not evidence)
    try:
        image, container, url, vhost = admit(family)
        require(proof['vhost'] in {None, vhost})
        proof['vhost'] = vhost
        if operation == 'consume':
            validate(proof, family.registry['projects'].values())
        inventory(container, proof, 0 if operation == 'publish' else 1, allow_missing=operation == 'publish')
        topology(container, proof, allow_missing=operation == 'publish')
        helper = 'ops-board-fixture-' + uuid.uuid4().hex
        with tempfile.TemporaryDirectory(prefix='ops-board-fixture-') as folder:
            cidfile = Path(folder) / 'cid'
            command = ['docker', 'run', '--rm', '-i', '--name', helper, '--cidfile', str(cidfile),
                       '--pull', 'never', '--read-only', '--cap-drop', 'ALL',
                       '--security-opt', 'no-new-privileges:true', '--network', family.project + '_recovery',
                       '--label', LABEL + '=' + family.project, '--tmpfs',
                       '/tmp:rw,noexec,nosuid,nodev,size=16m,mode=1777', '--entrypoint', 'python',
                       image, '-c', PROBE]
            try:
                with tempfile.TemporaryFile() as stream:
                    stream.write(json.dumps({'operation': operation, 'url': url, 'proof': proof}).encode())
                    stream.seek(0)
                    environment = {k: v for k, v in os.environ.items() if k in {
                        'PATH', 'HOME', 'DOCKER_HOST', 'DOCKER_CONTEXT', 'DOCKER_CONFIG',
                        'DOCKER_TLS_VERIFY', 'DOCKER_CERT_PATH'}}
                    output = run(command, timeout=60, input_file=stream, env=environment)
                result = json.loads(output)
            except MaintenanceError as error:
                cause = error.__cause__
                if isinstance(cause, (subprocess.CalledProcessError, subprocess.TimeoutExpired)):
                    evidence.append({'command': command, 'failed': True, **{
                        k + '_base64': base64.b64encode((getattr(cause, k, None) or b'')
                            if not isinstance(getattr(cause, k, None), str) else getattr(cause, k).encode()).decode()
                        for k in ('stdout', 'stderr')}})
                raise
            finally:
                cleanup(cidfile, image, family.project, helper)
        if operation == 'publish':
            validate(result, family.registry['projects'].values())
            require(all(result[k] == proof[k] for k in proof if k not in {'confirmed'}))
        else:
            require(type(result) is dict and set(result) == {
                'proof', 'acknowledged', 'body_base64', 'properties', 'headers'}
                and json.dumps(result, sort_keys=True) == json.dumps({
                    'proof': proof, 'acknowledged': True, 'body_base64': proof['body_base64'],
                    'properties': proof['properties'], 'headers': proof['headers']}, sort_keys=True))
        require(admit(family) == (image, container, url, vhost))
        inventory(container, proof, 1 if operation == 'publish' else 0)
        topology(container, proof)
        return result
    except Exception:
        raise MaintenanceError('Private broker fixture failed; retain evidence, no automatic retry') from None
    finally:
        try:
            try:
                family.inspect()
            finally:
                family.check_outside()
        except Exception:
            raise MaintenanceError('Broker fixture final ownership/outside fence failed') from None


def publish(family, label, *, evidence=None):
    """Declare owned durable classic fixture and publish once, confirmed persistent."""
    require(isinstance(family, Family))
    queue = name(family.project, label)
    nonce = str(uuid.uuid4())
    proof = {**payload(family.project, label, nonce), 'queue': queue, 'exchange': queue,
             'routing_key': queue, 'vhost': None, 'payload': payload(family.project, label, nonce),
             'headers': {'ops_board_fixture_nonce': nonce}, 'properties': properties(nonce)}
    return execute(family, 'publish', proof, [] if evidence is None else evidence)


def consume(family, proof, *, evidence=None):
    """Get exactly one owned fixture; mismatch closes unacked, ack only exact bytes."""
    require(isinstance(family, Family))
    try:
        validate(proof, family.registry['projects'].values())
    except Exception:
        raise MaintenanceError('Private broker fixture proof rejected before process execution') from None
    return execute(family, 'consume', json.loads(json.dumps(proof)), [] if evidence is None else evidence)
