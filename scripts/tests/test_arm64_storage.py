"""No live disk operations or signals. Check the ARM budget and readiness boundaries."""

from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/maintenance"))
import arm_host as host
import arm_storage as storage
from common import MaintenanceError
import kuma_online
import verify


class DiskTests(unittest.TestCase):
    def test_tailnet_only(self):
        host.identity("host-1", "100.64.0.1")
        for name, ip in [("localhost", "100.64.0.1"), ("x:99", "100.64.0.1"), ("x", "0.0.0.0"),
                         ("x", "::"), ("x", "100.128.0.1"), ("x", "192.168.0.1")]:
            with self.assertRaises(MaintenanceError):
                host.identity(name, ip)

    def test_space_and_real_mount_are_both_required(self):
        with tempfile.TemporaryDirectory() as tmp:
            mount = Path(tmp).resolve()
            with self.assertRaisesRegex(MaintenanceError, "mounted"):
                host.check_space(mount, [mount / "src"], 0)
            original = Path.stat
            def fake_stat(path, **kwargs):
                if path == Path("/"):
                    return SimpleNamespace(st_dev=-1)
                return original(path, **kwargs)
            boundary = host.FLOOR + host.PEAK
            with patch.object(Path, "is_mount", return_value=True), patch.object(Path, "stat", fake_stat), \
                 patch("arm_host.shutil.disk_usage") as usage:
                usage.return_value.free = boundary
                self.assertEqual(host.check_space(mount, [mount / "src"], host.PEAK), boundary)
                with self.assertRaises(MaintenanceError):
                    host.check_space(mount, [mount.parent / "src"], host.PEAK)
                link = mount / "link"
                link.symlink_to(mount.parent)
                with self.assertRaises(MaintenanceError):
                    host.check_space(mount, [link / "backup"], host.PEAK)
                usage.return_value.free -= 1
                with self.assertRaisesRegex(MaintenanceError, "reserve"):
                    host.check_space(mount, [mount / "src"], host.PEAK)

    def test_backup_includes_transient_files_above_reserve(self):
        db = SimpleNamespace(identity="id", timeout=60, query=lambda _: ["100"])
        with patch("kuma_online.run", return_value="200\tupload\n"), patch("kuma_online.check_space") as check:
            kuma_online.capacity(db, ["upload"], ROOT, mount=Path("/disk"))
            check.assert_called_once_with(Path("/disk"), [ROOT], 512 * 1024**2 + 600 + 600)

    def test_stack_budget_excludes_foreign_volumes_and_duplicate_base(self):
        cfg = {"services": {n: {} for n in range(21)}, "volumes": {"data": {"name": "owned"}}}
        base = {"Id": storage.PINS["plane-backend"]["id"], "Size": 300}
        summary = {"Volumes": [{"Name": "owned", "Size": "1.2MB"}, {"Name": "other", "Size": "1TB"}]}
        with patch("arm_storage.docker_json", side_effect=[summary, [{"SizeRw": 11}]]), \
             patch("arm_storage.run", side_effect=["id", "100\tpath", "200\tpath"]):
            totals = storage.usage(ROOT, ROOT, cfg, [base, {"Id": "derived", "Size": 302}])
        self.assertEqual(totals, {"images": 302, "volumes": 1200000, "writable": 11,
                                  "checkout+state": 300, "logs": 734 * 1024**2})
        with self.assertRaises(MaintenanceError):
            storage.size("unknown")
        with patch("arm_storage.usage", return_value={"x": host.TARGET + 1}), patch("builtins.print"), \
             self.assertRaises(MaintenanceError):
            storage.report(ROOT, ROOT, cfg, [])

    def test_effective_ttl_and_live_tables_both_checked(self):
        xml = (ROOT / "stacks/signoz/maintenance/arm64-diagnostics.xml").read_text()
        doc = ElementTree.fromstring(xml)
        self.assertEqual(len(doc.findall("./*/ttl")), 9)
        self.assertEqual(doc.findtext("logger/size"), "10M")
        self.assertEqual(doc.findtext("logger/count"), "3")
        self.assertTrue(all(tag.tag.endswith("_log") or tag.tag == "logger" for tag in doc))
        self.assertTrue(all(n.text == "event_date + INTERVAL 7 DAY DELETE" for n in doc.findall("./*/ttl")))
        rows = ("query_log\tevent_date\tTTL event_date + toIntervalDay(7)\n"
                "metric_log\tevent_date\tTTL event_date + toIntervalDay(7) SETTINGS "
                "enable_vertical_merge_algorithm = 1, vertical_merge_algorithm_min_rows_to_activate = 0, "
                "vertical_merge_algorithm_min_bytes_to_activate = 0")
        with patch("arm_storage.run", side_effect=[rows, xml]), patch("builtins.print"):
            storage.check_diagnostics("id")
        for actual, effective in ((rows, xml.replace("INTERVAL 7", "INTERVAL 8")),
                                  (rows, xml.replace("10M", "1000M")), (rows.replace("Day(7)", "Day(30)"), xml),
                                  (rows.replace("_bytes_to_activate = 0", "_bytes_to_activate = 1"), xml),
                                  ("", xml)):
            with patch("arm_storage.run", side_effect=[actual, effective]), self.assertRaises(MaintenanceError):
                storage.check_diagnostics("id")

    def test_no_green_when_health_only_or_jobs_absent(self):
        d = SimpleNamespace(services=["otel-collector"], containers=[
            {"Config": {"Labels": {"com.docker.compose.service": "otel-collector"}}}],
            arm_settings={"OPS_BOARD_TAILNET_IP": "100.64.0.2"})
        with patch("verify.socket.create_connection", side_effect=ConnectionRefusedError), \
             self.assertRaisesRegex(MaintenanceError, "OpAMP"):
            verify.check_arm(d, 70)
        d.services.append("migrator")
        with self.assertRaisesRegex(MaintenanceError, "job evidence"):
            verify.check_arm(d, 70)
