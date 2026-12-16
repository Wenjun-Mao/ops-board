"""Readonly model phases, transient ownership and secret-failure boundaries."""

import copy
import json
import subprocess
import unittest
from unittest import mock

from test_plane_runtime_root_app_driver_fixtures import DriverFixture, D, Q
from common import MaintenanceError


class ReaderTests(unittest.TestCase):
    def test_old_only_before_ddl_and_new_only_after_real_completed_job(self):
        f = DriverFixture(self)
        f.through_infra()
        old = next(command for command in f.commands if command[:2] == ['docker', 'run'])
        self.assertEqual(old[-3], f.f.old['contracts']['api']['image'])
        f.driver.start('migrator')
        for models in ['old', 'new']:
            g = DriverFixture(self)
            g.through_infra()
            g.driver.start('migrator')
            before = len([c for c in g.commands if c[:2] == ['docker', 'run']])
            with self.subTest(models=models), self.assertRaises(MaintenanceError):
                Q.AppReadonlyReader(g.driver).read('print("no")', models=models)
            self.assertEqual(before, len([c for c in g.commands if c[:2] == ['docker', 'run']]))
        f = DriverFixture(self)
        f.through_infra()
        f.driver.start('migrator')
        f.f.step(f.driver.current_phase())
        f.driver.observe_job()
        Q.AppReadonlyReader(f.driver).read('print("new")', models='new')
        new = [c for c in f.commands if c[:2] == ['docker', 'run']][-1]
        self.assertEqual(new[-3], D.C.BACKEND_ID)
        raw = f.f.actor(f.f.rows, 'api')['Config']['Env']
        for item in raw:
            if not item.startswith('PGOPTIONS='):
                self.assertIn(item, new)

    def test_client_sandbox_no_data_mount_pgoptions_pre_setup_show_before_read(self):
        f = DriverFixture(self)
        f.through_infra()
        command = next(c for c in f.commands if c[:2] == ['docker', 'run'])
        for option in ['--read-only', '--rm', '--cap-drop', 'ALL', 'no-new-privileges:true',
                       '/tmp:rw,mode=1777', '/code/plane/logs:rw,mode=1777']:
            self.assertIn(option, command)
        self.assertNotIn('--volume', command)
        self.assertNotIn('--mount', command)
        self.assertIn('PGOPTIONS=-c default_transaction_read_only=on', command)
        wrapper = command[-1]
        self.assertLess(wrapper.index('SHOW default_transaction_read_only'), wrapper.index('reviewed'))
        self.assertLess(wrapper.index('SHOW transaction_read_only'), wrapper.index('reviewed'))
        self.assertIn('signal.alarm(105)', wrapper)
        self.assertIn("run_name='__main__'", wrapper)
        self.assertIsNone(f.driver._client)

    def test_readonly_reader_type_phase_failures_no_boundary_forgery(self):
        for source in [{}, object(), mock.Mock(spec=D.RootAppDriver), mock.Mock(spec=D.R.RootFamily)]:
            with self.subTest(source=type(source).__name__), self.assertRaises(MaintenanceError):
                Q.AppReadonlyReader(source)
        f = DriverFixture(self)
        with self.assertRaises(MaintenanceError):
            Q.AppReadonlyReader(f.driver).read('print("bad")', models='old')
        self.assertFalse(any(c[:2] == ['docker', 'run'] for c in f.commands))

    def test_existing_image_data_volumes_refused_before_read(self):
        f = DriverFixture(self)
        for role in D.C.INFRA_ORDER:
            f.driver.start(role)
        image = f.f.old['contracts']['api']['image']
        f.metadata[image]['Config']['Volumes'] = {'/data': {}}
        with self.assertRaises(MaintenanceError):
            Q.AppReadonlyReader(f.driver).read('print("bad")', models='old')
        self.assertFalse(any(c[:2] == ['docker', 'run'] for c in f.commands))

    def test_read_failure_oserror_settles_exact_owned_client_and_hides_cleanup_errors(self):
        for cleanup_error in [None, OSError('secret=cleanup-io')]:
            f = DriverFixture(self)
            for role in D.C.INFRA_ORDER:
                f.driver.start(role)
            client = []
            def command(args, **kwargs):
                if args[:2] == ['docker', 'run']:
                    name = args[args.index('--name') + 1]
                    client.append({'Id': 'e' * 64, 'Name': '/' + name, 'Image': args[-3],
                                   'Config': {'Labels': {'ops-board.root-app-reader': name}}})
                    raise OSError('secret=read-io')
                if '--filter' in args:
                    return 'e' * 64
                if args[:2] == ['docker', 'rm']:
                    self.assertEqual(args, ['docker', 'rm', '-f', 'e' * 64])
                    if cleanup_error is not None:
                        raise cleanup_error
                    client.clear()
                    return ''
                return f.run(args, **kwargs)
            def inspect(*args, **kwargs):
                if args[0] == 'inspect' and len(args) == 2 and args[1] == 'e' * 64:
                    return copy.deepcopy(client)
                return f.docker_json(*args, **kwargs)
            with mock.patch.object(D, 'run', side_effect=command), \
                 mock.patch.object(D, 'docker_json', side_effect=inspect), \
                 mock.patch.object(D, 'private_failure', side_effect=OSError('secret=diagnostic')), \
                 self.subTest(cleanup_error=cleanup_error), self.assertRaises(MaintenanceError) as caught:
                Q.AppReadonlyReader(f.driver).read('print("reviewed")', models='old')
            self.assertIsNone(caught.exception.__cause__)
            self.assertTrue(caught.exception.__suppress_context__)
            self.assertNotIn('secret=', str(caught.exception))
            self.assertIsNone(f.driver._client)
            self.assertTrue(f.driver.session_snapshot()['held'])

    def test_native_read_parse_failure_sanitized_and_holds_session(self):
        f = DriverFixture(self)
        f.through_preservation()
        f.driver.start('api')
        with mock.patch.object(D, 'run', side_effect=lambda command, **kwargs:
                               'secret=not-json' if command[:2] == ['docker', 'exec'] else f.run(command, **kwargs)), \
             self.assertRaises(MaintenanceError) as caught:
            Q.AppNativeRootView(f.driver).shell('print("reviewed")')
        self.assertIsNone(caught.exception.__cause__)
        self.assertTrue(caught.exception.__suppress_context__)
        self.assertNotIn('secret=', str(caught.exception))

    def test_hazard_revalidated_immediately_before_each_scheduler_start(self):
        f = DriverFixture(self)
        f.through_preservation()
        for role in ['api', 'live', 'web', 'space', 'admin']:
            f.driver.start(role)
        view = Q.AppNativeRootView(f.driver)
        view.interactive_gate(f.application)
        f.hazards['webhooks'] = 1
        with self.assertRaises(MaintenanceError):
            f.driver.start('worker')
        self.assertEqual(len(f.starts()), 10)

    def test_transient_cleanup_refuses_same_name_foreign_label(self):
        f = DriverFixture(self)
        for role in D.C.INFRA_ORDER:
            f.driver.start(role)
        f.driver._client = ('exact-name', D.C.BACKEND_ID)
        with mock.patch.object(D, 'run', side_effect=lambda args, **kwargs:
                               'e' * 64 if '--filter' in args else f.run(args, **kwargs)) as run, \
             mock.patch.object(D, 'docker_json', side_effect=lambda *args, **kwargs:
                 [{'Id': 'e' * 64, 'Name': '/exact-name', 'Image': D.C.BACKEND_ID,
                   'Config': {'Labels': {'ops-board.root-app-reader': 'foreign'}}}]
                 if args == ('inspect', 'e' * 64) else f.docker_json(*args, **kwargs)), \
             self.assertRaises(MaintenanceError):
            f.driver._settle_reader()
        self.assertFalse(any(call.args[0][:2] == ['docker', 'rm'] for call in run.call_args_list))


if __name__ == '__main__':
    unittest.main()
