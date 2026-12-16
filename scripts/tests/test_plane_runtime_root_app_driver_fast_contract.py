"""Named pure fast completion, unchanged strict ordinary phases, no native IO."""

import copy
import json
import unittest

from test_plane_runtime_root_app_fixtures import AppFixture, changed
from common import MaintenanceError
import root_app_contract as C


class FastCompletionTests(unittest.TestCase):
    def fixture(self):
        f = AppFixture()
        record = f.through('infrastructure-ready')
        intent = f.intent(record, 'migrator')
        running = f.step(record)
        f.step(running)
        return f, record, intent

    def test_fast_exact_actual_exited_history_source_archives_and_all_remaining_phases(self):
        f, ready, intent = self.fixture()
        prior = json.loads(ready._payload)
        record = ready.admit_genuine_fast_completion(f.rows, start_intent=intent)
        data = json.loads(record._payload)
        self.assertEqual(record.review()['phase'], 'migrator-completed')
        self.assertEqual(record.review()['job_completion_admission'], 'genuine-created-to-exited')
        for key in ['transition', 'prestart', 'readiness_gate', 'infrastructure_history', 'infrastructure_start_intents']:
            self.assertEqual(data[key], prior[key])
        for role in C.INFRA_ORDER:
            self.assertEqual(data['raw'][role], prior['raw'][role])
        job = f.actor(f.rows, 'migrator')
        self.assertEqual(data['raw']['migrator'], job)
        self.assertEqual(data['job_history'], {key: job['State'][key] for key in ['StartedAt', 'FinishedAt']})
        while record.review()['phase'] != C.PHASES[-1]:
            record = f.step(record)
        self.assertIn('final_capture', record.review())

    def test_ordinary_path_stays_running_then_completed_and_cannot_fast_admit_twice(self):
        f, ready, intent = self.fixture()
        for phase, starts in [('migrator-running', ['migrator']), ('migrator-completed', [])]:
            with self.subTest(phase=phase), self.assertRaises(MaintenanceError):
                ready.advance(f.rows, phase=phase, expected_starting_roles=starts)
        done = ready.admit_genuine_fast_completion(f.rows, start_intent=intent)
        with self.assertRaises(MaintenanceError):
            done.admit_genuine_fast_completion(f.rows, start_intent=intent)
        g = AppFixture()
        running = g.through('migrator-running')
        complete = g.step(running)
        self.assertEqual(complete.review()['phase'], 'migrator-completed')
        self.assertNotIn('job_completion_admission', complete.review())
        with self.assertRaises(MaintenanceError):
            running.admit_genuine_fast_completion(g.rows, start_intent=g.intent(running, 'migrator'))

    def test_missing_wrong_typed_intent_invalid_timestamps_oom_retry_unknown_state(self):
        f, ready, intent = self.fixture()
        invalid = [None, {}, intent | {'automatic_retry': 0}]
        for key in intent:
            invalid.append({k: v for k, v in intent.items() if k != key})
            invalid.append(intent | {key: 'wrong'})
        for value in invalid:
            with self.subTest(intent=value), self.assertRaises(MaintenanceError):
                ready.admit_genuine_fast_completion(f.rows, start_intent=value)
        changes = [('State', 'StartedAt', C.H.S.ZERO_TIME), ('State', 'StartedAt', ''),
                   ('State', 'StartedAt', ready.review()['infrastructure_readiness_gate']['observed_at']),
                   ('State', 'StartedAt', '2026-10-12T13:00:03Z'),
                   ('State', 'FinishedAt', '2026-10-12T13:00:05.123456789Z'),
                   ('State', 'FinishedAt', '2026-10-12T13:00:04Z'),
                   ('State', 'FinishedAt', True), ('State', 'StartedAt', '2026-02-30T00:00:00Z'),
                   ('State', 'ExitCode', False), ('State', 'ExitCode', 1), ('State', 'Pid', 1),
                   ('State', 'Running', 0), ('State', 'OOMKilled', True), ('State', 'Paused', True),
                   ('State', 'Error', 'failed'), ('State', 'unknown', True),
                   (None, 'RestartCount', 1), (None, 'RestartCount', False),
                   ('HostConfig', 'RestartPolicy', {'Name': 'on-failure', 'MaximumRetryCount': 0}),
                   ('HostConfig', 'OomKillDisable', True), ('HostConfig', 'Dns', []),
                   (None, 'Driver', 'invented'), ('State', 'Health', {}), ('State', 'Health', None)]
        for section, key, value in changes:
            with self.subTest(section=section, key=key, value=value), self.assertRaises(MaintenanceError):
                ready.admit_genuine_fast_completion(changed(f.rows, 'migrator', section, key, value), start_intent=intent)

    def test_every_other_role_and_unknown_static_stay_bound(self):
        f, ready, intent = self.fixture()
        for role in C.H.R.ROLES - {'migrator'}:
            for section, key, value in [('State', 'unknown', True), (None, 'Driver', 'changed'),
                                        (None, 'RestartCount', 1), ('HostConfig', 'OomKillDisable', None)]:
                rows = changed(f.rows, role, section, key, value)
                if role in C.INFRA_ORDER and key == 'OomKillDisable':
                    rows = changed(f.rows, role, section, key, True)
                with self.subTest(role=role, key=key), self.assertRaises(MaintenanceError):
                    ready.admit_genuine_fast_completion(rows, start_intent=intent)
        rows = copy.deepcopy(f.rows)
        f.actor(rows, 'api')['State'].update(Status='running', Running=True, Pid=42,
            StartedAt='2026-10-12T13:00:06Z')
        with self.assertRaises(MaintenanceError):
            ready.admit_genuine_fast_completion(rows, start_intent=intent)


if __name__ == '__main__':
    unittest.main()
