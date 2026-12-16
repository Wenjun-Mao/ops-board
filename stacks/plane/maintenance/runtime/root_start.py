"""Ordered startup of an admitted Root cohort after infrastructure proof.

No creation, image/config mutation, migration, automatic cleanup or rollback.
The caller holds the maintenance lock and proves the infrastructure beforehand.
"""

import json
import os
import time

import application as A
from common import MaintenanceError, outside_repo, run, wait_containers, write_json
from configuration import APPS
from credentials import environment_values
from family import INFRA, REPO
from root_family import RootFamily, clean_exit, require
from root_runtime_files import runtime_hashes
from root_diagnostics import private_failure


class NativeRootView:
    """Reuse native PID1/control/drain queries, never isolated lifecycle methods."""
    def __init__(self, guard, folder):
        self.guard, self.folder = guard, folder
        self.actor = 'root-startup'
        self.registry = {'app_cohorts': {self.actor: {
            role: guard.config()['services'][role]['image'] for role in APPS}}}

    def config(self):
        return self.guard.config()

    def inspect(self):
        return self.guard.inspect()

    def check_outside(self):
        self.guard.check_outside()

    def shell(self, script):
        values = self.guard.inspect()
        require(values['api']['State']['Running'], 'Native Root reader requires its running admitted API')
        environment = environment_values(values['api']['Config']['Env'])
        options = (environment.get('PGOPTIONS', '') + ' -c default_transaction_read_only=on').strip()
        readonly = ("from django.db import connection; c=connection.cursor();"
                    "c.execute('SET default_transaction_read_only=on');"
                    "c.execute('SHOW default_transaction_read_only');"
                    "assert c.fetchone()==('on',);c.close();\n")
        try:
            output = run(['docker', 'exec', '--env', 'PGOPTIONS=' + options,
                          values['api']['Id'], 'python', 'manage.py', 'shell',
                          '-c', readonly + script], timeout=120)
            return json.loads(next(line for line in reversed(output.splitlines()) if line.startswith('{')))
        except Exception:
            raise MaintenanceError('Native Root startup read failed; no automatic restart') from None
        finally:
            self.guard.inspect()


class RootStartup:
    def __init__(self, guard, folder, *, lock_held, reviewed_runtime_hashes):
        require(lock_held is True and isinstance(guard, RootFamily),
                'Root startup requires the admitted Root guard and caller-held lock')
        self.guard = guard
        self.runtime = dict(reviewed_runtime_hashes)
        require(runtime_hashes(guard.config()) == self.runtime, 'Root runtime file contents/permissions changed')
        self.folder = outside_repo(folder, REPO)
        require(not self.folder.exists(), 'Root startup attempt must be fresh')
        values = guard.inspect()
        require(all(clean_exit(c['State']) for n, c in values.items() if n not in INFRA),
                'Root startup requires all application writers held and the actual completed job')
        self.folder.mkdir(mode=0o700)
        self.view = NativeRootView(guard, self.folder)
        write_json(self.folder / 'intent.json', {'ordered_startup': True, 'schema_job_rerun': False,
                   'ids': {n: c['Id'] for n, c in values.items()}, 'automatic_retry': False})

    def _start(self, role):
        require(runtime_hashes(self.guard.config()) == self.runtime,
                'Root runtime file contents/permissions changed')
        require(role in {*INFRA, 'api', 'web', 'space', 'admin', 'live', 'worker', 'beat-worker', 'proxy'},
                'Root startup never starts a schema job or foreign role')
        values = self.guard.inspect()
        value = values[role]
        require(clean_exit(value['State']), 'Root role must be held cleanly stopped before its explicit start')
        path = self.folder / (role + '-start-intent.json')
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        try:
            os.write(fd, json.dumps({'role': role, 'id': value['Id'], 'automatic_retry': False}).encode())
            os.fsync(fd)
        finally:
            os.close(fd)
        try:
            run(['docker', 'start', value['Id']], timeout=60)
            wait_containers([value['Id']], 180)
            self.guard.inspect()
        except Exception:
            raise MaintenanceError('Explicit Root role start failed; retain state and intent for review') from None

    def resume(self, expected_application, *, pre_beat_validation=None):
        """Run an optional reviewed synchronous validation before beat/ingress.

        The zero-argument callable must raise on failed validation; its return
        value is ignored. Failure retains private evidence and leaves current
        state for review without retry or rollback.
        """
        try:
            require(pre_beat_validation is None or callable(pre_beat_validation),
                    'Root pre-beat validation must be a reviewed callable')
            return self._resume(expected_application, pre_beat_validation)
        except Exception as error:
            retained = False
            try:
                retained = private_failure(self.folder, 'startup-refusal.json', error)
            finally:
                message = 'private evidence retained' if retained else 'diagnostic retention unavailable'
                raise MaintenanceError('Root startup refused; ' + message + '; state left for review') from None

    def _resume(self, expected_application, pre_beat_validation=None):
        for role in INFRA:
            if not self.guard.inspect()[role]['State']['Running']:
                self._start(role)
        for role in ['api', 'live', 'web', 'space', 'admin']:
            self._start(role)
        # API readiness and native preservation precede worker/beat and ingress.
        api = self.guard.inspect()['api']['Id']
        script = ("import urllib.request; r=urllib.request.urlopen("
                  "'http://127.0.0.1:8000/api/instances/',timeout=8);assert r.status==200;print(r.status)")
        deadline = A.bounded(120, 120)
        while True:
            try:
                ready = run(['docker', 'exec', api, 'python', '-c', script], timeout=A.remaining(deadline, 15)).strip() == '200'
            except MaintenanceError:
                ready = False
            self.guard.inspect()
            if ready:
                break
            A.remaining(deadline)
            time.sleep(2)
        actual = self.view.shell(A.APP_READ)
        write_json(self.folder / 'application-before-ingress.json', actual)
        require(actual == expected_application, 'Root application inventory differs before ingress')
        A.scheduler_safety(self.view)
        self._start('worker')
        worker = A.wait_pid1(self.view, 'worker')
        A.wait_worker(self.view)
        before_beat = A.drain(self.view)
        if pre_beat_validation is not None:
            pre_beat_validation()
        A.scheduler_safety(self.view)
        self._start('beat-worker')
        beat = A.wait_pid1(self.view, 'beat-worker')
        after_beat = A.drain(self.view)
        self._start('proxy')
        self.guard.inspect(complete=True)
        self.guard.wait_api()
        result = {'ready': True, 'worker': worker, 'beat': beat,
                  'before_beat': before_beat, 'after_beat': after_beat,
                  'ingress_started_last': True, 'schema_job_rerun': False}
        write_json(self.folder / 'startup-ready.json', result)
        return result
