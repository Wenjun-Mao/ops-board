"""Synthetic Engine/context and initialized frames, not native evidence."""

import copy

from test_plane_runtime_root_app_fixtures import AppFixture, R, S
import root_app_contract as C
import root_app_initialization as I


class InitializationFixture(AppFixture):
    def __init__(self):
        super().__init__()
        self.context = {'kind': 'operator-reviewed-root-app-first-start-defaults',
            'engine': {'DockerRootDir': '/var/lib/docker', 'LoggingDriver': 'json-file',
                       'SecurityOptions': ['name=apparmor,profile=default', 'name=seccomp,profile=builtin', 'name=cgroupns']},
            'apparmor_default': 'docker-default',
            'networks': {'ops-board_default': {'Name': 'ops-board_default', 'Id': 'd' * 64,
                'Driver': 'bridge', 'Scope': 'local', 'Options': {}, 'Internal': False,
                'Attachable': False, 'Ingress': False, 'IPAM': {'Driver': 'default'},
                'Labels': {R.PREFIX + 'project': 'ops-board', R.PREFIX + 'network': 'default'}}}}
        for row in self.containers:
            row['HostConfig']['LogConfig'] = {'Type': 'json-file', 'Config': {}}
            self.initialize(row)
        self.old = R.capture_contracts(self.containers, self.old['declared'], self.images,
            config_files=self.old['config_files'], role_config_files=self.old['role_config_files'])
        inputs = self.inputs()
        backend = self.images[inputs['approved_backend']]
        self.images.pop(backend['Id'])
        backend['Id'] = C.BACKEND_ID
        self.images[C.BACKEND_ID] = backend
        self.transition = S.plan_stage_transition(**inputs)
        self.rows, self.ids = self.recreate(self.transition)
        for row in self.rows:
            if row['Config']['Labels'][R.PREFIX + 'service'] in C.APPS:
                for key in I.PATH_FIELDS:
                    row[key] = ''
                for details in row['NetworkSettings']['Networks'].values():
                    details.update(NetworkID='', DNSNames=None)
        self.prestart = self.transition.admit_prestart(self.rows, recreated_ids=self.ids)

    def initialize(self, row):
        base = self.context['engine']['DockerRootDir'] + '/containers/' + row['Id'] + '/'
        row.update({key: base + suffix for key, suffix in I.PATH_SUFFIXES.items()})
        row.update(LogPath=base + row['Id'] + '-json.log', AppArmorProfile='docker-default')
        role = row['Config']['Labels'][R.PREFIX + 'service']
        for name, details in row['NetworkSettings']['Networks'].items():
            details.update(NetworkID=self.context['networks'][name]['Id'],
                           DNSNames=list(dict.fromkeys([row['Name'].removeprefix('/'), role, row['Id'][:12]])))

    def begin(self):
        return C.admit_app_prestart(self.transition, self.prestart, self.rows,
                                   initialization_context=copy.deepcopy(self.context))

    def step(self, record, **kwargs):
        phase = C.PHASES[C.PHASES.index(record.review()['phase']) + 1]
        for role in C.PHASE_STARTS[phase]:
            if role in C.APPS:
                self.initialize(self.actor(self.rows, role))
        return super().step(record, **kwargs)
