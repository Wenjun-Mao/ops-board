"""Safety boundaries and ordering for the cross-architecture, synthetic-only drill."""

from contextlib import contextmanager
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "maintenance"))
from common import MaintenanceError
import kuma_bundle as bundle
import kuma_drill_host as H
import kuma_lab as L
import kuma_rehearsal as R


class GuardTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.folder = Path(work.name).resolve()
        self.lab = L.Lab(self.folder, "target")

    def test_only_specific_rehearsal_projects(self):
        for bad in ("ops-board", "ops-board-rehearsal-live", self.lab.project + "-extra"):
            with self.assertRaises(MaintenanceError):
                L.check_project(bad)
        L.check_project(self.lab.project)

    def test_services_have_no_network_ports_or_production_mounts(self):
        spec = L.spec(True)
        self.assertEqual(spec["volumes"], {"scratch": {}})
        for service in spec["services"].values():
            self.assertFalse(set(service) & {"ports", "networks", "env_file", "volumes_from"})
            self.assertEqual(service["network_mode"], "none")
            self.assertEqual(service["restart"], "no")
            self.assertEqual(service["pull_policy"], "never")
            self.assertEqual(service["volumes"], [
                {"type": "volume", "source": "scratch", "target": L.DATA, "volume": {"nocopy": True}}
            ])
        self.assertIn("ls -A /app/data", L.INIT)
        self.assertIn("--skip-networking", L.INIT)
        self.assertEqual(set(spec["services"][L.APP]["extra_hosts"].values()), {"127.0.0.1"})

    def test_occupied_volume_never_created_or_cleaned(self):
        with patch.object(L.verifier, "containers", return_value=[]), \
             patch.object(L, "run", return_value=self.lab.volume) as run, \
             patch.object(L, "write_json") as write, patch.object(L, "Lab", return_value=self.lab), \
             patch.object(self.lab, "close") as close:
            with self.assertRaises(MaintenanceError), L.environment(self.folder, "target"):
                self.fail("occupied target was offered")
            run.assert_called_once_with(["docker", "volume", "ls", "-q"])
            write.assert_not_called()
            close.assert_not_called()

    def test_cannot_restart_loader_or_admit_two_writers(self):
        self.lab.ids = {L.APP: "app", L.LOADER: "loader"}

        def state(status):
            return {"State": {"Status": status, "ExitCode": 0}}

        with patch.object(self.lab, "inspect", side_effect=[state("exited"), state("created"),
                                                           state("running")]), patch.object(L, "run") as run:
            with self.assertRaises(MaintenanceError):
                self.lab.start(L.LOADER, restart=True)
            with self.assertRaises(MaintenanceError):
                self.lab.start(L.APP)
            run.assert_not_called()

    def test_cleanup_even_if_import_fails(self):
        self.lab.created = True
        with patch.object(L, "Lab", return_value=self.lab), patch.object(self.lab, "create"), \
             patch.object(self.lab, "close") as close:
            with self.assertRaisesRegex(MaintenanceError, "import failed"):
                with L.environment(self.folder, "target"):
                    raise MaintenanceError("import failed")
            close.assert_called_once_with()

    def test_inventory_drift_blocks_success_without_exposing_resource_names(self):
        before = {"containers": {"old": "up", "gone": "up"}}
        after = {"containers": {"old": "restarted", "unrelated": "added"}}
        with self.assertRaisesRegex(MaintenanceError, "1 added, 1 removed, 1 changed") as error:
            H.compare_inventory(before, after)
        self.assertNotIn("unrelated", str(error.exception))

    def test_changed_schema_or_watermark_blocks_a_frozen_bundle(self):
        report = {"monitors": 9, "users": 1, "heartbeats": 27, "last_heartbeat": 27}
        with patch.object(H.verifier, "verifier") as verifier:
            verifier.return_value.__enter__.return_value.restore.return_value = report
            with self.assertRaisesRegex(MaintenanceError, "moved while fenced"):
                H.verify_dump(self.folder, report, dict(report, heartbeats=28, last_heartbeat=28))
            with self.assertRaisesRegex(MaintenanceError, "configuration differs"):
                H.verify_dump(self.folder, report, dict(report, monitors=8))

    def test_source_and_destination_image_are_not_interchangeable(self):
        cfg = {"monitors": [], "password": "test", "pair": {}, "owner": {"project": "fake"},
               "alias": "fixture", "user": "test"}
        amd = H.inputs(cfg, bundle.IMAGE)
        arm = H.inputs(cfg, bundle.ARM_IMAGE)
        self.assertEqual(set(amd), bundle.CONFIG | bundle.TELEGRAM)
        self.assertEqual([k for k in amd if amd[k] != arm[k]], [bundle.KUMA + "/compose.yaml"])
        self.assertIn(bundle.IMAGE.encode(), amd[bundle.KUMA + "/compose.yaml"])
        self.assertIn(bundle.ARM_IMAGE.encode(), arm[bundle.KUMA + "/compose.yaml"])

    def test_archive_names_and_credential_files_are_not_transport_inputs(self):
        files = R.code()
        self.assertTrue(all(Path(name).suffix in {".py", ".cjs", ".json"} for name in files))
        self.assertEqual([name for name in files if name.endswith(".json")], ["arm64-images.json"])
        for name in ("../../kuma-20261217T120000Z-1234567890ab", "/tmp/live", "live"):
            with self.assertRaises(MaintenanceError):
                H.unpack(self.folder, {"name": name, "files": {}}, {}, bundle.IMAGE)
        self.assertFalse(list(self.folder.iterdir()))


class HandoffTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.lost = None
        self.engines = {"source": "amd", "target": "arm"}

    @contextmanager
    def worker(self, name, role):
        beats = []

        def ask(op, **kwargs):
            self.calls.append((role, op))
            if op == "check":
                return {"beats": [-1] if role == self.lost else list(beats)}
            total = {"source": 27, "target": 171, "rollback": 315}[op]
            if op != "source":
                self.assertEqual(kwargs["packet"]["beats"], total - 144)
            beats.append(total)
            return {"beats": total}

        yield self.engines[role], ask

    def drill(self, run=True):
        with patch.object(R, "synthetic", return_value={}), patch.object(R, "worker", self.worker):
            R.rehearse("left", "right", run=run)

    def test_preview_and_wrong_engine_do_not_create_anything(self):
        self.drill(False)
        self.engines["source"] = self.engines["target"]
        with self.assertRaises(MaintenanceError):
            self.drill()
        self.assertEqual(self.calls, [])

    def test_moving_watermark_stops_next_activation(self):
        for role, forbidden in (("source", "target"), ("target", "rollback")):
            self.calls.clear()
            self.lost = role
            with self.assertRaises(MaintenanceError):
                self.drill()
            self.assertNotIn(forbidden, [op for _, op in self.calls])

    def test_both_copies_rechecked_after_each_handoff(self):
        self.drill()
        self.assertEqual(self.calls, [
            ("source", "source"), ("source", "check"), ("target", "target"),
            ("source", "check"), ("target", "check"), ("source", "rollback"),
            ("target", "check"), ("source", "check")
        ])
