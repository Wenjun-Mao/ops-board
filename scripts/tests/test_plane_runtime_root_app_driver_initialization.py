"""Source/Engine-bound selected first-start serialization; no native execution."""

import copy
import json
import unittest

from test_plane_runtime_root_app_driver_initialization_fixtures import InitializationFixture, C, I
from test_plane_runtime_root_app_driver_fixtures import DriverFixture, D
from test_plane_runtime_root_app_fixtures import changed
from common import MaintenanceError


class InitializationContractTests(unittest.TestCase):
    def test_every_created_target_initializes_exact_fields_once_and_retains_source_infra(self):
        f = InitializationFixture()
        record = f.begin()
        initial_infra = {role: copy.deepcopy(f.actor(f.rows, role)) for role in C.INFRA_ORDER}
        while record.review()['phase'] != C.PHASES[-1]:
            before = record
            record = f.step(record)
            phase = record.review()['phase']
            starts = C.PHASE_STARTS[phase]
            new_changes = record.review()['default_initializations'][len(before.review()['default_initializations']):]
            if starts and starts[0] in C.APPS:
                role = starts[0]
                self.assertEqual({change['role'] for change in new_changes}, {role})
                self.assertEqual({change['field'] for change in new_changes},
                    I.PATH_FIELDS | {'OomKillDisable', 'NetworkSettings.Networks.ops-board_default.NetworkID',
                                     'NetworkSettings.Networks.ops-board_default.DNSNames'})
                row = f.actor(f.rows, role)
                self.assertEqual(row['HostnamePath'], '/var/lib/docker/containers/' + row['Id'] + '/hostname')
                self.assertEqual(json.loads(record._payload)['statics'][role], C.H.raw_static(row))
        data = json.loads(record._payload)
        for role in C.INFRA_ORDER:
            for key in I.PATH_FIELDS:
                self.assertEqual(data['raw'][role][key], initial_infra[role][key])
            self.assertEqual(data['raw'][role]['NetworkSettings']['Networks'], initial_infra[role]['NetworkSettings']['Networks'])
        self.assertEqual(data['initialization_context'], f.context)

    def test_wrong_selected_generated_paths_profile_network_and_dns_refused(self):
        f = InitializationFixture()
        ready = f.through('infrastructure-ready')
        f.step(ready)
        changes = [(None, key, '/var/lib/docker/containers/' + 'f' * 64 + '/hostname') for key in I.PATH_FIELDS]
        changes += [(None, 'AppArmorProfile', ''), (None, 'AppArmorProfile', 'custom-profile'),
                    (None, 'HostnamePath', '/etc/hostname'), (None, 'LogPath', '/tmp/log'),
                    (None, 'UnknownStatic', True), ('HostConfig', 'LogConfig', {'Type': 'local', 'Config': {}}),
                    ('HostConfig', 'SecurityOpt', ['apparmor=custom'])]
        for section, key, value in changes:
            with self.subTest(key=key, value=value), self.assertRaises(MaintenanceError):
                ready.advance(changed(f.rows, 'migrator', section, key, value), **f.arguments(ready))
        for key, value in [('NetworkID', ''), ('NetworkID', 'e' * 64), ('DNSNames', None),
                           ('DNSNames', ['admin']), ('DNSNames', ['plane-migrator', 'migrator', 'invented'])]:
            rows = copy.deepcopy(f.rows)
            f.actor(rows, 'migrator')['NetworkSettings']['Networks']['ops-board_default'][key] = value
            with self.subTest(key=key, value=value), self.assertRaises(MaintenanceError):
                ready.advance(rows, **f.arguments(ready))

    def test_nonselected_created_apps_and_existing_initialized_infra_may_not_initialize_or_drift(self):
        f = InitializationFixture()
        ready = f.through('infrastructure-ready')
        f.step(ready)
        for role in C.APPS - {'migrator'}:
            rows = copy.deepcopy(f.rows)
            f.initialize(f.actor(rows, role))
            with self.subTest(role=role), self.assertRaises(MaintenanceError):
                ready.advance(rows, **f.arguments(ready))
        for role in C.INFRA_ORDER:
            for key in I.PATH_FIELDS:
                with self.subTest(role=role, key=key), self.assertRaises(MaintenanceError):
                    ready.advance(changed(f.rows, role, None, key, ''), **f.arguments(ready))

    def test_poststart_initialized_statics_cannot_change_even_to_another_generated_path(self):
        f = InitializationFixture()
        record = f.through('api-running')
        f.step(record)
        for key in I.PATH_FIELDS:
            with self.subTest(key=key), self.assertRaises(MaintenanceError):
                record.advance(changed(f.rows, 'api', None, key, ''), **f.arguments(record))
        for key, value in [('NetworkID', 'e' * 64), ('DNSNames', ['plane-api', 'api', 'foreign'])]:
            rows = copy.deepcopy(f.rows)
            f.actor(rows, 'api')['NetworkSettings']['Networks']['ops-board_default'][key] = value
            with self.subTest(key=key), self.assertRaises(MaintenanceError):
                record.advance(rows, **f.arguments(record))

    def test_fast_completed_job_has_same_selected_init_contract_no_fake_running(self):
        f = InitializationFixture()
        ready = f.through('infrastructure-ready')
        intent = f.intent(ready, 'migrator')
        running = f.step(ready)
        f.step(running)
        completed = ready.admit_genuine_fast_completion(f.rows, start_intent=intent)
        self.assertEqual(completed.review()['job_completion_admission'], 'genuine-created-to-exited')
        data = json.loads(completed._payload)
        self.assertEqual(data['raw']['migrator'], f.actor(f.rows, 'migrator'))
        for key in I.PATH_FIELDS:
            with self.subTest(key=key), self.assertRaises(MaintenanceError):
                ready.admit_genuine_fast_completion(changed(f.rows, 'migrator', None, key, ''), start_intent=intent)

    def test_security_options_actual_profile_and_legacy_name_only_raw_retained(self):
        f = InitializationFixture()
        for option in ['name=apparmor,profile=default', 'name=apparmor']:
            context = copy.deepcopy(f.context)
            context['engine']['SecurityOptions'][0] = option
            record = C.admit_app_prestart(f.transition, f.prestart, f.rows, initialization_context=context)
            self.assertEqual(json.loads(record._payload)['initialization_context']['engine']['SecurityOptions'][0], option)
        invalid = [['name=apparmor,profile=custom'], ['name=apparmor,name=apparmor'],
                   ['name=apparmor,profile=default,profile=default'], ['name=apparmor', 'name=apparmor,profile=default'],
                   ['name=apparmor,profile='], ['apparmor'], ['name=apparmor,profile=default,'],
                   ['name=apparmor,profile=default=extra'], [' name=apparmor'], ['name=apparmor, profile=default'],
                   ['name=apparmor,profile=default,unexpected=1'], [], [None]]
        for options in invalid:
            context = copy.deepcopy(f.context)
            context['engine']['SecurityOptions'] = options
            with self.subTest(options=options), self.assertRaises(MaintenanceError):
                C.admit_app_prestart(f.transition, f.prestart, f.rows, initialization_context=context)

    def test_context_requires_source_owned_networks_and_supported_security_log_daemon_defaults(self):
        f = InitializationFixture()
        contexts = [None, {}, f.context | {'apparmor_default': 'custom'}]
        for key, value in [('DockerRootDir', 'relative'), ('DockerRootDir', '/var/../lib/docker'),
                           ('LoggingDriver', 'local')]:
            context = copy.deepcopy(f.context)
            context['engine'][key] = value
            contexts.append(context)
        for key, value in [('Id', 'bad'), ('Name', 'foreign'), ('Driver', 'overlay'), ('Options', {'foreign': 'yes'}),
                           ('Scope', 'swarm'), ('Labels', {I.R.PREFIX + 'project': 'foreign'})]:
            context = copy.deepcopy(f.context)
            context['networks']['ops-board_default'][key] = value
            contexts.append(context)
        for context in contexts:
            if context is None:
                continue  # Legacy pure validation has no default-initialization permission.
            with self.subTest(context=context), self.assertRaises(MaintenanceError):
                C.admit_app_prestart(f.transition, f.prestart, f.rows, initialization_context=context)
        ready = f.through('infrastructure-ready')
        payload = json.loads(ready._payload)
        payload['initialization_context'] = None
        unbound = C.RootAppPhase(I.R.frozen(payload))
        f.step(ready)
        with self.assertRaises(MaintenanceError):
            unbound.advance(f.rows, **f.arguments(ready))


class InitializationDriverTests(unittest.TestCase):
    def test_native_engine_raw_security_network_id_and_unknown_network_metadata_rechecked(self):
        for fault in ['root', 'security-raw', 'logging', 'network-id', 'unknown-network-static']:
            f = DriverFixture(self)
            if fault == 'root':
                f.native_context['engine']['DockerRootDir'] = '/different-root'
            if fault == 'security-raw':
                f.native_context['engine']['SecurityOptions'][0] = 'name=apparmor'
            if fault == 'logging':
                f.native_context['engine']['LoggingDriver'] = 'local'
            if fault == 'network-id':
                f.native_context['networks']['ops-board_default']['Id'] = 'e' * 64
            if fault == 'unknown-network-static':
                f.native_context['networks']['ops-board_default']['UnknownStatic'] = 'changed'
            with self.subTest(fault=fault), self.assertRaises(MaintenanceError):
                f.driver.start('plane-db')
            self.assertEqual(f.starts(), [])

    def test_driver_requires_reviewed_context_not_automatic_native_default_capture(self):
        f = DriverFixture(self)
        with self.assertRaises(MaintenanceError):
            D.RootAppDriver(f.recreation, f.root / 'missing-context', lock_held=True)
        self.assertEqual(f.starts(), [])


if __name__ == '__main__':
    unittest.main()
