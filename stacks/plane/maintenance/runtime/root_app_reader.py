"""Phase-specific readonly clients and bounded, fenced native app queries.

Old models are used only before the real new migrator; after its completion,
use the current raw API environment and exact new backend. No RootBackupBoundary
or Family lifecycle disguise. All native queries fence the full driver context.
Read scripts remain trusted caller-reviewed programs, not a SQL sandbox; PGOPTIONS
precedes Django setup and SHOW verifies the transaction default before reads.
"""

import json
import time
import uuid

import application as A
from common import MaintenanceError, docker_json
from credentials import environment_values
import root_app_contract as C
import root_app_contract_helpers as H
from root_app_driver import RootAppDriver, private_record
import root_family as R


class AppReadonlyReader:
    """Single mount-free client, no app writers or DDL concurrently running."""

    def __init__(self, driver):
        R.require(type(driver) is RootAppDriver, 'Readonly reader requires exact Root app driver')
        self.driver = driver

    def read(self, script, *, models):
        driver = self.driver
        try:
            R.require(type(script) is str and models in {'old', 'new'}, 'Explicit reviewed read/models required')
            R.require(not (driver.folder / (models + '-readonly.json')).exists(),
                      'This model read was already captured; no automatic retry')
            values = driver.inspect()
            phase = driver.current_phase().review()['phase']
            allowed = {C.INFRA_PHASES[-1], 'infrastructure-ready'} if models == 'old' else {'migrator-completed'}
            R.require(phase in allowed and all(values[n]['State']['Running'] is False for n in C.APPS),
                      'Readonly model client refuses DDL or running new application writers')
            api = values['api']
            config, image = api['Config'], api['Image']
            if models == 'old':
                source = driver._recreation._old_capture['contracts']['api']
                image, config = source['image'], source['config']
            driver._check()
            try:
                metadata = docker_json('image', 'inspect', image)[0]
            finally:
                driver._check()
            R.require(metadata['Id'] == image and not metadata['Config'].get('Volumes'),
                      'Readonly client requires exact backend without image data volumes')
            H.same(metadata, json.loads(driver._transition._payload)['metadata'][image],
                   'Readonly backend metadata differs from reviewed source/target')
            networks = api['NetworkSettings']['Networks']
            R.require(len(networks) == 1, 'Readonly client requires single owned API network')
            environment = dict(environment_values(config['Env']))
            environment['PGOPTIONS'] = (environment.get('PGOPTIONS', '') + ' -c default_transaction_read_only=on').strip()
            name = 'ops-board-root-app-reader-' + uuid.uuid4().hex
            driver._client = (name, image)
            command = ['docker', 'run', '--name', name, '--rm', '--pull', 'never', '--read-only',
                       '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges:true',
                       '--tmpfs', '/tmp:rw,mode=1777', '--tmpfs', '/code/plane/logs:rw,mode=1777',
                       '--network', next(iter(networks)), '--user', config.get('User') or '0',
                       '--workdir', config.get('WorkingDir') or '/', '--label',
                       'ops-board.root-app-reader=' + name, '--entrypoint', 'python']
            for key, value in sorted(environment.items()):
                command += ['--env', key + '=' + value]
            readonly = ("from django.db import connection;c=connection.cursor();"
                        "c.execute('SHOW default_transaction_read_only');assert c.fetchone()==('on',);"
                        "c.execute('SHOW transaction_read_only');assert c.fetchone()==('on',);c.close();\n")
            wrapper = ("import signal,sys,runpy;signal.alarm(105);sys.argv=['manage.py','shell','-c',"
                       + repr(readonly + script) + "];runpy.run_path('manage.py',run_name='__main__')")
            try:
                output = driver._native_call(command + [image, '-c', wrapper], timeout=120)
                result = json.loads(next(line for line in reversed(output.splitlines()) if line.startswith('{')))
                R.require(type(result) is dict, 'Readonly read must return structured mapping')
            finally:
                driver._settle_reader()
            private_record(driver.folder / (models + '-readonly.json'), result)
            driver._gates.add(models + '-read')
            return result
        except Exception as error:
            driver._held = True
            try:
                from root_diagnostics import private_failure
                private_failure(driver.folder, 'reader-refusal.json', error)
                driver._snapshot('reader-held')
            except Exception:
                pass
            raise MaintenanceError('Root app readonly client held; private retention attempted; operator review required') from None


class AppNativeRootView:
    """Cohort-checked NativeRootView interface, with no Family lifecycle methods."""

    def __init__(self, driver):
        R.require(type(driver) is RootAppDriver, 'Native app view requires exact Root app driver')
        self.guard, self.folder, self.actor = driver, driver.folder, 'root-app'
        self.registry = {'app_cohorts': {self.actor: {
            name: driver._review['config']['services'][name]['image'] for name in C.APPS}}}

    def config(self):
        return json.loads(self.guard.current_phase()._payload)['prestart']['capture']['config']

    def inspect(self):
        values = self.guard.inspect()
        config = self.config()
        targets = self.registry['app_cohorts'][self.actor]
        R.require(all(values[name]['Image'] == targets[name] == config['services'][name]['image']
                      for name in C.APPS), 'Explicit Root app cohort differs')
        return values

    def check_outside(self):
        self.guard.inspect()

    def shell(self, script):
        try:
            return self._shell(script)
        except Exception as error:
            self.guard._held = True
            try:
                from root_diagnostics import private_failure
                private_failure(self.folder, 'native-read-refusal.json', error)
            except Exception:
                pass
            raise MaintenanceError('Root app native read held; operator review required') from None

    def _shell(self, script):
        values = self.inspect()
        phase = self.guard.current_phase().review()['phase']
        R.require(phase in C.APP_PHASES and values['api']['State']['Running'],
                  'Native queries require genuine job/preservation and owned running new API')
        environment = environment_values(values['api']['Config']['Env'])
        options = (environment.get('PGOPTIONS', '') + ' -c default_transaction_read_only=on').strip()
        readonly = ("from django.db import connection;c=connection.cursor();"
                    "c.execute('SHOW default_transaction_read_only');assert c.fetchone()==('on',);"
                    "c.execute('SHOW transaction_read_only');assert c.fetchone()==('on',);c.close();\n")
        output = self.guard._native_call(['docker', 'exec', '--env', 'PGOPTIONS=' + options,
                                         values['api']['Id'], 'python', 'manage.py', 'shell', '-c', readonly + script])
        return json.loads(next(line for line in reversed(output.splitlines()) if line.startswith('{')))

    def _json(self, args, deadline):
        return json.loads(self.guard._native_call(['docker', 'exec', *args], timeout=A.remaining(deadline, 15)))

    def _hazards(self):
        value = self.shell(A.PREFLIGHT)
        counts = [*value['soft_deleted'].values(), *value['mail_models'].values(),
                  value['webhooks'], value['unuploaded_assets']]
        R.require(all(type(count) is int and count == 0 for count in counts)
                  and value['telemetry_enabled'] is False, 'Scheduler hazards must all be zero')
        return value

    def _pid1(self, name, deadline):
        role = 'worker' if name == 'worker' else 'beat'
        while True:
            row = self.inspect()[name]
            process = self._json([row['Id'], 'python', '-c',
                "import json,os;print(json.dumps({'argv':open('/proc/1/cmdline','rb').read().decode().split('\\0'),'exe':os.readlink('/proc/1/exe')}))"], deadline)
            argv = [item for item in process['argv'] if item]
            direct = any(item.rsplit('/', 1)[-1] == 'celery' and argv[i+1:i+4] == ['-A', 'plane', role]
                         for i, item in enumerate(argv[:2]))
            title = ' '.join(argv)
            titled = title.startswith('celeryd: celery@' + row['Config']['Hostname'] + ':') if role == 'worker' else title.startswith('celery beat')
            if (direct or titled) and process['exe'].rsplit('/', 1)[-1].startswith('python') and not any('launch-celery' in item for item in argv):
                return {'container_id': row['Id'], 'celery_pid1': True, 'role': role}
            self._pause(deadline)

    @staticmethod
    def _pause(deadline):
        time.sleep(min(2, A.remaining(deadline)))

    def _drain(self, deadline):
        while True:
            values = self.inspect()
            worker, broker = values['worker'], values['plane-mq']
            expected = 'celery@' + worker['Config']['Hostname']
            tasks = {kind: self._json([worker['Id'], 'celery', '-A', 'plane', 'inspect', kind,
                                      '--json', '--timeout', '3'], deadline)
                     for kind in ['active', 'reserved', 'scheduled']}
            R.require(all(set(response) == {expected} and type(response[expected]) is list
                          for response in tasks.values()), 'Exactly one owned Celery responder required')
            vhosts = self._json([broker['Id'], 'rabbitmqctl', 'list_vhosts', 'name', '--formatter=json'], deadline)
            R.require(type(vhosts) is list and vhosts and len({v['name'] for v in vhosts}) == len(vhosts),
                      'Unique actual broker vhosts required')
            queues = []
            for vhost in vhosts:
                rows = self._json([broker['Id'], 'rabbitmqctl', 'list_queues', '--vhost', vhost['name'],
                                   'name', 'messages_ready', 'messages_unacknowledged', 'consumers', '--formatter=json'], deadline)
                R.require(type(rows) is list and all(type(row[k]) is int and row[k] >= 0 for row in rows
                          for k in ['messages_ready', 'messages_unacknowledged', 'consumers']), 'Typed broker queues required')
                queues.extend(row | {'vhost': vhost['name']} for row in rows)
            if all(not response[expected] for response in tasks.values()) and all(
                    row['messages_ready'] == row['messages_unacknowledged'] == 0 for row in queues):
                return {'celery': tasks, 'vhosts': [v['name'] for v in vhosts], 'queues': queues}
            self._pause(deadline)

    def _gate(self, name, function):
        try:
            result = function()
            self.inspect()
            private_record(self.folder / (name + '-native-gate.json'), result)
            self.guard._gates.add(name)
            return result
        except Exception as error:
            self.guard._held = True
            try:
                from root_diagnostics import private_failure
                private_failure(self.folder, name + '-gate-refusal.json', error)
                self.guard._snapshot('native-gate-held')
            except Exception:
                pass
            raise MaintenanceError('Root app native gate held; operator review required') from None

    def interactive_gate(self, expected_application, *, timeout=120):
        def measure():
            R.require(self.guard.current_phase().review()['phase'] == 'admin-running', 'All five interactive roles must precede readiness')
            deadline = A.bounded(timeout, 120)
            row = self.inspect()['api']
            script = ("import json,urllib.request,urllib.error\ntry:\n r=urllib.request.urlopen('http://127.0.0.1:8000/api/instances/',timeout=8);print(json.dumps({'ready':r.status==200}))\n"
                      "except (urllib.error.URLError,TimeoutError):print(json.dumps({'ready':False}))")
            while not self._json([row['Id'], 'python', '-c', script], deadline)['ready']:
                self._pause(deadline)
            actual = self.shell(A.APP_READ)
            R.require(actual == expected_application, 'Native application inventory changed')
            return {'owned_api_1278000_ready': True, 'application': actual, 'hazards': self._hazards()}
        return self._gate('interactive', measure)

    def worker_gate(self, *, timeout=120):
        def measure():
            R.require(self.guard.current_phase().review()['phase'] == 'worker-running', 'Only worker phase admits its control/drain gate')
            deadline = A.bounded(timeout, 120)
            pid = self._pid1('worker', deadline)
            row = self.inspect()['worker']
            reply = self._json([row['Id'], 'celery', '-A', 'plane', 'inspect', 'ping', '--json', '--timeout', '3'], deadline)
            R.require(reply == {'celery@' + row['Config']['Hostname']: {'ok': 'pong'}}, 'Owned worker control response required')
            return {'pid1': pid, 'control': reply, 'drain': self._drain(deadline), 'hazards': self._hazards()}
        return self._gate('worker', measure)

    def beat_gate(self, *, timeout=120):
        def measure():
            R.require(self.guard.current_phase().review()['phase'] == 'beat-worker-running', 'Only beat phase admits its PID1/drain gate')
            deadline = A.bounded(timeout, 120)
            return {'pid1': self._pid1('beat-worker', deadline), 'drain': self._drain(deadline)}
        return self._gate('beat', measure)
