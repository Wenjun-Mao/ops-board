"""Writer-stop measurement boundary and exact backup cleanup, no native calls."""

import copy
import json
from pathlib import Path
import sys
import subprocess
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/maintenance"))
sys.path.insert(0, str(ROOT / "stacks/plane/maintenance/runtime"))
import root_boundary as R
from common import MaintenanceError

IMAGE = "sha256:" + "a" * 64


class BoundaryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name).resolve() / "attempt"
        self.values = {role: {"Id": role, "Image": IMAGE, "State": {"Running": role != "migrator",
            "Status": "exited" if role == "migrator" else "running", "ExitCode": 0, "OOMKilled": False},
            "Config": {"Hostname": "owned-worker", "Env": ["SECRET_KEY=original"], "WorkingDir": "/code", "User": ""},
            "NetworkSettings": {"Networks": {"ops-board_plane": {}}}} for role in R.WRITERS + R.INFRA + ["migrator"]}
        self.guard = mock.Mock(spec=R.RootFamily)
        self.guard.inspect.side_effect = lambda **_: copy.deepcopy(self.values)
        self.boundary = R.RootBackupBoundary(self.guard, self.folder)

    def stop(self, identity):
        self.values[identity]["State"].update(Running=False, Status="exited")
        return copy.deepcopy(self.values[identity]["State"])

    def writer_stop(self):
        with mock.patch.object(R, "stop", side_effect=self.stop) as stop, \
             mock.patch.object(R, "docker_json", return_value={"celery@owned-worker": []}), \
             mock.patch.object(R, "broker_inventory", return_value={"vhosts": ["plane"], "queues": []}):
            result = self.boundary.hold_writers()
        return result, stop

    def test_beat_and_api_stop_before_worker_drain_and_no_migrator_stop(self):
        result, stopped = self.writer_stop()
        self.assertEqual([c.args[0] for c in stopped.call_args_list], R.WRITERS)
        R.held(result)
        self.assertNotIn("migrator", self.boundary.paused)
        self.guard.shell.assert_not_called()
        receipt = json.loads((self.folder / 'stop-intents.json').read_text())
        self.assertEqual(receipt, {'paused': R.WRITERS, 'outstanding': []})

    def test_no_measurement_before_all_writers_stop_and_no_changed_guard(self):
        with mock.patch.object(R, "run") as run, self.assertRaisesRegex(MaintenanceError, "writers held"):
            self.boundary.read("print('{}')")
        run.assert_not_called()
        self.guard.inspect.side_effect = MaintenanceError("changed outside container")
        with mock.patch.object(R, "stop") as stop, self.assertRaisesRegex(MaintenanceError, "outside"):
            self.boundary.stop_role("proxy")
        stop.assert_not_called()

    def test_readonly_client_has_no_mounts_and_verifies_actual_pg_transaction_mode(self):
        self.writer_stop()
        def process(args, **kwargs):
            if args[:2] == ["docker", "run"]:
                return '{"read":true}\n'
            self.assertEqual(args[:3], ["docker", "ps", "-aq"])
            return ""
        with mock.patch.object(R, "docker_json", return_value=[{"Id": IMAGE, "Config": {}}]), \
             mock.patch.object(R, "run", side_effect=process) as run:
            result = self.boundary.read("print('{\"read\":true}')")
        command = run.call_args_list[0].args[0]
        self.assertTrue(result["read"])
        self.assertIn("PGOPTIONS=-c default_transaction_read_only=on", command)
        self.assertIn("--read-only", command)
        self.assertIn("/code/plane/logs:rw,mode=1777", command)
        self.assertNotIn("--mount", command)
        self.assertNotIn("--volume", command)
        self.assertIn("SHOW default_transaction_read_only", command[-1])
        self.assertIn("signal.alarm(105)", command[-1])
        self.assertIn("ops-board_plane", command)

    def test_held_reader_reuses_measurements_without_backup_or_lifecycle_authority(self):
        self.writer_stop()
        reader = R.RootHeldReadback(self.guard, self.folder.parent / "native-pre-writer")
        self.assertFalse(hasattr(reader, "stop_role"))
        self.assertFalse(hasattr(reader, "hold_writers"))
        self.assertFalse(hasattr(reader, "resume_backup_only"))
        with mock.patch.object(R, "docker_json", return_value=[{"Id": IMAGE, "Config": {}}]), \
             mock.patch.object(R, "run", side_effect=lambda args, **_: '{"read":true}\n' if args[:2] == ["docker", "run"] else ""):
            self.assertTrue(reader.read("print('{}')")["read"])
        self.values["api"]["State"].update(Running=True, Status="running")
        with mock.patch.object(R, "run") as run, self.assertRaisesRegex(MaintenanceError, "writers held"):
            reader.read("print('{}')")
        run.assert_not_called()

    def test_held_reader_refuses_foreign_guard_or_public_evidence_folder(self):
        with self.assertRaises(MaintenanceError):
            R.RootHeldReadback(mock.Mock(), self.folder.parent / "foreign")
        public = self.folder.parent / "public"
        public.mkdir()
        # Maintenance commands set umask 077, so mkdir alone can leave this private.
        public.chmod(0o755)
        with self.assertRaises(MaintenanceError):
            R.RootHeldReadback(self.guard, public)

    def test_infrastructure_stops_after_measurements_and_backup_resumes_only_original_ids(self):
        self.writer_stop()
        with mock.patch.object(R, "stop", side_effect=self.stop) as stop:
            self.boundary.stop_infrastructure()
        self.assertEqual([c.args[0] for c in stop.call_args_list], list(reversed(R.INFRA)))
        self.assertEqual(len(self.boundary.paused), 12)
        def resume(paused, outstanding, timeout, prior_running):
            self.assertEqual(set(paused), set(R.WRITERS + R.INFRA))
            self.assertEqual(outstanding, set())
            self.assertEqual(set(prior_running), set(paused))
            for role in paused:
                self.values[role]["State"].update(Running=True, Status="running")
            return {"ready": True}
        with mock.patch.object(R, "resume_after_backup", side_effect=resume):
            self.boundary.resume_backup_only()
        self.guard.wait_api.assert_called_once()

    def test_failed_stop_is_recorded_and_no_automatic_retry_or_source_mutation(self):
        with mock.patch.object(R, "stop", side_effect=MaintenanceError("stop failed")), self.assertRaises(MaintenanceError):
            self.boundary.stop_role("proxy")
        self.assertEqual(self.boundary.paused, ["proxy"])
        self.assertEqual(self.boundary.outstanding, {"proxy"})
        self.assertTrue((self.folder / "stop-intents.json").exists())
        self.guard.shell.assert_not_called()

    def test_failed_cleanup_and_foreign_guard_refuse(self):
        with mock.patch.object(R, "resume_after_backup", return_value={"ready": False}), self.assertRaisesRegex(MaintenanceError, "not certified"):
            self.boundary.resume_backup_only()
        self.guard.wait_api.assert_not_called()
        with self.assertRaisesRegex(MaintenanceError, "separate Root admission"):
            R.RootBackupBoundary(mock.Mock(), self.folder.parent / "foreign")

    def test_client_failure_keeps_diagnostic_private_and_hides_secret_argv_chain(self):
        self.writer_stop()
        def process(args, **kwargs):
            if args[:2] == ["docker", "run"]:
                try:
                    raise subprocess.CalledProcessError(1, ["secret=must-not-print"], stderr=b"private setup error")
                except subprocess.CalledProcessError as cause:
                    raise MaintenanceError("native client failed") from cause
            return ""
        with mock.patch.object(R, "docker_json", return_value=[{"Id": IMAGE, "Config": {}}]), \
             mock.patch.object(R, "run", side_effect=process), self.assertRaises(MaintenanceError) as error:
            self.boundary.read("print('{}')")
        self.assertIsNone(error.exception.__cause__)
        self.assertTrue(error.exception.__suppress_context__)
        self.assertNotIn("must-not-print", str(error.exception))
        diagnostic = next(self.folder.glob("ops-board-root-reader-*-failure.json"))
        self.assertEqual(diagnostic.stat().st_mode & 0o077, 0)


if __name__ == "__main__":
    unittest.main()
