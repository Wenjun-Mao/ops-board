"""Manual completed-job replay preserves actual history and starts nothing."""

import copy
import json
import unittest
from unittest import mock

from test_plane_runtime_root_app_driver_fixtures import DriverFixture, D
import root_app_job_hold as J
from common import MaintenanceError


class CompletedJobHoldTests(unittest.TestCase):
    def test_interactive_hold_replays_preservation_and_five_starts_before_fresh_gate(self):
        f = DriverFixture(self)
        f.through_preservation()
        for role in ['api', 'live', 'web', 'space', 'admin']:
            f.driver.start(role)
        f.driver._held = True
        f.driver._snapshot('held')
        evidence = f.root / 'interactive-review.json'
        D.private_record(evidence, {'named_transient_exec_contract_reviewed': True})
        count = len(f.starts())
        with mock.patch.object(J.M, 'admit', return_value=f.recreation):
            restored = D.RootAppDriver.review_interactive_hold(f.recreation.source, f.recreation.deployment,
                f.f.transition, f.recreation._checkpoint, f.recreation.folder, f.driver.folder,
                expected_checkpoint='index-seal', reviewed_source_hashes=f.hashes, lock_held=True,
                review_evidence=evidence, reviewed_initialization_context=f.f.context)
        self.assertEqual(len(f.starts()), count)
        self.assertEqual(restored.current_phase().review()['phase'], 'admin-running')
        self.assertNotIn('interactive', restored._gates)
        self.assertFalse(f.f.actor(f.f.rows, 'worker')['State']['Running'])

    def prepare(self):
        f = DriverFixture(self)
        f.through_infra()
        f.driver.start('migrator')
        f.f.step(f.driver.current_phase())
        f.driver.observe_job()
        self.assertEqual(f.driver.current_phase().review()['phase'], 'migrator-completed')
        evidence = f.root / 'review.json'
        D.private_record(evidence, {'root_cause_reviewed': True})
        return f, evidence

    def review(self, f, evidence):
        with mock.patch.object(J.M, 'admit', return_value=f.recreation):
            return D.RootAppDriver.review_completed_job_hold(f.recreation.source, f.recreation.deployment,
                f.f.transition, f.recreation._checkpoint, f.recreation.folder, f.driver.folder,
                expected_checkpoint='index-seal', reviewed_source_hashes=f.hashes, lock_held=True,
                review_evidence=evidence, reviewed_initialization_context=f.f.context)

    def test_replay_exact_completed_job_hold_no_lifecycle_and_fresh_preservation_still_pending(self):
        f, evidence = self.prepare()
        count = len(f.starts())
        restored = self.review(f, evidence)
        self.assertEqual(len(f.starts()), count)
        self.assertEqual(restored.current_phase().review()['phase'], 'migrator-completed')
        self.assertEqual(restored.current_phase().review()['job_history'], f.driver.current_phase().review()['job_history'])
        self.assertEqual(restored._gates, {'old-read'})
        self.assertIs(type(restored), D.RootAppDriver)
        with self.assertRaises(MaintenanceError):
            self.review(f, evidence)

    def test_partial_started_writer_current_job_drift_and_missing_history_refused(self):
        for problem in ['writer', 'job', 'missing']:
            f, evidence = self.prepare()
            if problem == 'writer': f.f.actor(f.f.rows, 'api')['State']['Running'] = True
            if problem == 'job': f.f.actor(f.f.rows, 'migrator')['State']['FinishedAt'] = '2026-10-12T15:00:00Z'
            if problem == 'missing': (f.driver.folder / 'session-0002.json').unlink()
            count = len(f.starts())
            with self.subTest(problem=problem), self.assertRaises(MaintenanceError):
                self.review(f, evidence)
            self.assertEqual(len(f.starts()), count)

    def test_modified_stored_phase_cannot_supply_permission_or_job_history(self):
        f, evidence = self.prepare()
        path = f.driver.folder / 'session-0007.json'
        record = json.loads(path.read_text())
        phase = json.loads(record['phase_payload'])
        phase['job_history']['FinishedAt'] = '2026-10-12T15:00:00Z'
        record['phase_payload'] = D.R.frozen(phase)
        path.write_text(json.dumps(record))
        count = len(f.starts())
        with self.assertRaises(MaintenanceError):
            self.review(f, evidence)
        self.assertEqual(len(f.starts()), count)


if __name__ == '__main__':
    unittest.main()
