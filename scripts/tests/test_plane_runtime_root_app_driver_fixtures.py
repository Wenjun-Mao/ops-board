"""Synthetic completed recreation/session IO; never native Docker or owner data."""

import copy
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
from unittest import mock

from test_plane_runtime_root_app_driver_initialization_fixtures import InitializationFixture
from deployment import Deployment
import root_app_driver as D
import root_app_reader as Q


class DriverFixture:
    def __init__(self, case):
        temporary = tempfile.TemporaryDirectory()
        case.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.f = InitializationFixture()
        self.native_context = copy.deepcopy(self.f.context)
        self.commands = []
        self.application = {'counts': {'users': 1}, 'objects': []}
        self.hazards = {'soft_deleted': {}, 'mail_models': {}, 'webhooks': 0,
                        'unuploaded_assets': 0, 'telemetry_enabled': False}
        self.native_failure = None
        self.fast_job = False
        self.full = copy.deepcopy(self.f.transition.review()['declared'])
        self.full['services']['outside-service'] = {'image': 'unchanged'}
        self.hashes = {'sources': {'source': 'sealed'}, 'runtime_inputs': {'secret': 'sealed'}}
        self.recreation = object.__new__(D.RootRecreation)
        operation = self.recreation
        operation.transition, operation.review = self.f.transition, self.f.transition.review()
        operation._candidate, operation.hashes = self.full, self.hashes
        operation._runtime, operation._old_capture = self.f.old['config'], self.f.old
        operation._checkpoint, operation._checkpoint_hash = self.root / 'index', 'index-seal'
        operation.folder = self.root / 'recreation'
        operation.folder.mkdir(mode=0o700)
        D.private_record(operation.folder / 'prestart.json', self.f.prestart)
        D.private_record(operation.folder / 'create-attempt.json', {'attempted': True})
        operation.source = SimpleNamespace(_outside=D.R.frozen({}))
        deployment = mock.Mock(spec=Deployment)
        deployment.root, deployment.project, deployment.stack, deployment.context = D.REPO, 'ops-board', 'plane', 'root'
        deployment.services = list(D.R.ROLES)
        deployment.resolve_config.side_effect = lambda: copy.deepcopy(self.full)
        operation.deployment = deployment
        self.manifest = {'foundation_manifest_sha256': 'foundation-seal'}
        self.metadata = json.loads(self.f.transition._payload)['metadata']
        def load(path):
            if path.name == 'root-contracts.json':
                return copy.deepcopy(self.f.old)
            if path.name == 'containers.json':
                return copy.deepcopy(self.f.containers)
            return json.loads(path.read_text())
        actual_sha = D.sha256
        self.patches = [mock.patch.object(D, 'source_hashes', side_effect=lambda *a: copy.deepcopy(self.hashes)),
                        mock.patch.object(D, 'creation_provenance', return_value=operation.review['creation_provenance']),
                        mock.patch.object(D.K, 'validate', side_effect=lambda *a: copy.deepcopy(self.manifest)),
                        mock.patch.object(D.K, 'load', side_effect=load),
                        mock.patch.object(D, 'sha256', side_effect=lambda p: 'index-seal' if p.name == 'manifest.json' else actual_sha(p)),
                        mock.patch.object(D, 'docker_json', side_effect=self.docker_json),
                        mock.patch.object(Q, 'docker_json', side_effect=self.docker_json),
                        mock.patch.object(D.I, 'docker_json', side_effect=self.docker_json),
                        mock.patch.object(D, 'run', side_effect=self.run)]
        for patch in self.patches:
            patch.start()
            case.addCleanup(patch.stop)
        self.driver = D.RootAppDriver(operation, self.root / 'driver', lock_held=True,
                                      reviewed_initialization_context=self.f.context)

    def docker_json(self, *args, **kwargs):
        if args == ('info',):
            return copy.deepcopy(self.native_context['engine'])
        if args[:2] == ('network', 'inspect'):
            return copy.deepcopy(list(self.native_context['networks'].values()))
        if args[:2] == ('image', 'inspect'):
            return [copy.deepcopy(self.metadata[args[2]])]
        if args[0] == 'inspect':
            return copy.deepcopy(self.f.rows)
        raise AssertionError('Unexpected synthetic Docker JSON call')

    def run(self, command, **kwargs):
        self.commands.append(command)
        if command[:3] == ['docker', 'ps', '-aq']:
            return '' if '--filter' in command else ' '.join(row['Id'] for row in self.f.rows)
        if self.native_failure is not None:
            raise self.native_failure
        if command[:2] == ['docker', 'start']:
            self.f.step(self.driver.current_phase())
            if self.fast_job:
                row = self.f.actor(self.f.rows, 'migrator')
                row['State'].update(Status='exited', Running=False, Pid=0,
                                    FinishedAt='2026-10-12T13:00:05.123456790Z')
            return command[2]
        if command[:2] == ['docker', 'run']:
            return '{"native":true}\n'
        if command[:2] == ['docker', 'exec']:
            if '/proc/1/cmdline' in command[-1]:
                row = next(row for row in self.f.rows if row['Id'] == command[2])
                role = row['Config']['Labels'][D.R.PREFIX + 'service']
                return json.dumps({'argv': ['celery', '-A', 'plane', 'worker' if role == 'worker' else 'beat'], 'exe': '/usr/bin/python'})
            if 'http://127.0.0.1:8000/api/instances/' in command[-1]:
                return '{"ready":true}'
            if 'soft_deleted' in command[-1]:
                return json.dumps(self.hazards)
            if 'uploaded_assets' in command[-1]:
                return json.dumps(self.application)
            worker = self.f.actor(self.f.rows, 'worker')
            hostname = 'celery@' + worker['Config']['Hostname']
            if 'ping' in command:
                return json.dumps({hostname: {'ok': 'pong'}})
            if any(kind in command for kind in ['active', 'reserved', 'scheduled']):
                return json.dumps({hostname: []})
            if 'list_vhosts' in command:
                return '[{"name":"/"},{"name":"plane"}]'
            if 'list_queues' in command:
                return '[]'
        raise AssertionError('Unexpected synthetic native call')

    def through_infra(self):
        for role in D.C.INFRA_ORDER:
            self.driver.start(role)
        Q.AppReadonlyReader(self.driver).read('print("reviewed")', models='old')
        self.driver.admit_infrastructure(self.f.ready_gate())

    def through_preservation(self):
        self.through_infra()
        self.driver.start('migrator')
        self.f.step(self.driver.current_phase())
        self.driver.observe_job()
        Q.AppReadonlyReader(self.driver).read('print("reviewed")', models='new')
        self.driver.admit_preservation(self.f.gate(self.driver.current_phase()))

    def starts(self):
        return [command for command in self.commands if command[:2] == ['docker', 'start']]
