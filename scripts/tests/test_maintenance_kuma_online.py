"""Daemon-free tests for online snapshots and non-destructive restore verification."""

from contextlib import contextmanager, nullcontext
import io
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "maintenance"))
from common import MaintenanceError
import kuma_online as online
import kuma_database as db
import kuma_bundle as bundle
from test_maintenance_kuma_bundle import report, payload


class OnlineTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.repo = self.root / "repo"
        self.repo.mkdir()
        self.base = self.root / "backups"
        self.folder = bundle.destination(self.base, self.repo, create=True)
        self.container = {"Id": "live", "Image": bundle.IMAGE, "State": {"Running": True, "StartedAt": "start",
                          "Health": {"Status": "healthy"}}, "Config": {"Env": [
                              "UPTIME_KUMA_DB_TYPE=embedded-mariadb", "UPTIME_KUMA_ENABLE_EMBEDDED_MARIADB=1"]},
                          "RestartCount": 0, "Mounts": [
                              {"Type": "volume", "Name": "uptime-kuma-data", "Destination": "/app/data"}]}
        self.deploy = SimpleNamespace(project="ops-board", services=["uptime-kuma"], inspect=Mock(),
                                      containers=[self.container], config={
                                          "services": {"uptime-kuma": {
                                              "image": "louislam/uptime-kuma:2.5.5",
                                              "environment": {"UPTIME_KUMA_DB_TYPE": "embedded-mariadb",
                                                              "UPTIME_KUMA_ENABLE_EMBEDDED_MARIADB": "1"}}}})
        self.mock(online, "Deployment", return_value=self.deploy)
        self.mock(online, "docker_json", return_value=[{"Id": bundle.IMAGE}])
        self.mock(online, "preflight")
        self.mock(online, "capacity")
        self.mock(online, "data_paths", return_value=sorted(bundle.DATA))
        self.mock(online, "run", return_value="b" * 40)
        self.mock(online, "capture", side_effect=self.capture)
        self.mock(online, "verifier", side_effect=self.verifier)
        self.retire = self.mock(bundle, "retire", wraps=bundle.retire)
        self.mock("builtins", "print")
        self.lifecycle = []
        self.result = report()
        self.failure = None
        self.cleanup_error = False

    def mock(self, module, name, **kwargs):
        ctx = patch(f"{module}.{name}", **kwargs) if isinstance(module, str) else patch.object(module, name, **kwargs)
        self.addCleanup(ctx.stop)
        return ctx.start()

    def capture(self, root, work, source, paths):
        self.assertEqual(source.identity, "live")
        self.assertFalse(source.isolated)
        payload(work)
        self.lifecycle.append("capture")
        return report(), {**report(), "heartbeats": 1002, "last_heartbeat": 1203}

    @contextmanager
    def verifier(self, folder, timeout):
        self.lifecycle.append("enter")
        try:
            yield SimpleNamespace(restore=Mock(return_value=self.result, side_effect=self.failure))
        finally:
            self.lifecycle.append("cleanup")
            if self.cleanup_error:
                raise MaintenanceError("cleanup failed")

    def create(self):
        return online.create(self.repo, self.base, 7, 180)

    def test_matching_conditions_and_ongoing_heartbeats(self):
        self.result.update(heartbeats=1000, last_heartbeat=1201)
        saved = self.create()
        self.assertEqual(self.lifecycle, ["capture", "enter", "cleanup"])
        self.retire.assert_called_once_with(self.folder, saved, 7)
        self.assertEqual(bundle.validate(saved)["verification"], self.result)
        online.recheck(self.repo, self.base, saved, 180)
        self.assertEqual(self.deploy.inspect.call_count, 2)  # saved verification never needs live Kuma
        self.retire.assert_called_once()
        self.assertEqual(set(self.folder.iterdir()), {saved})

    def test_default_and_dry_run_only_preview_no_capture(self):
        with patch.object(online, "ROOT", self.repo), patch.object(online, "lock", return_value=nullcontext()), \
             patch.object(db.Database, "check_contract") as contract, \
             patch.object(bundle, "kuma_env"), patch.object(bundle, "config_names", return_value=set()):
            for args in ([], ["preview"], ["create", "--dry-run"]):
                online.main([*args, "--backup-root", str(self.base)])
            self.assertEqual(contract.call_count, 3)
            contract.side_effect = MaintenanceError("changed schema")
            with self.assertRaisesRegex(MaintenanceError, "changed schema"):
                online.main(["preview", "--backup-root", str(self.base)])
        self.assertFalse(self.lifecycle)
        self.retire.assert_not_called()
        self.assertFalse(list(self.folder.iterdir()))

    def test_no_create_on_invalid_scope_or_image_db_health_or_retention(self):
        for key, value in (("Image", "new"), ("Config", {"Env": []}), ("State", {"Running": False}),
                           ("Mounts", [])):
            with self.subTest(key=key), patch.dict(self.container, {key: value}), self.assertRaises(MaintenanceError):
                self.create()
        with patch.object(self.deploy, "project", "standalone"), self.assertRaises(MaintenanceError):
            self.create()
        env = self.deploy.config["services"]["uptime-kuma"]["environment"]
        with patch.dict(env, UPTIME_KUMA_DB_TYPE="sqlite"), self.assertRaises(MaintenanceError):
            self.create()
        for keep in (1, 0, -1, 91):
            with self.subTest(keep=keep), self.assertRaises(MaintenanceError):
                online.create(self.repo, self.base, keep, 180)
        self.assertFalse(self.lifecycle)
        self.assertFalse(list(self.folder.iterdir()))

    def test_no_rotation_after_import_or_cleanup_failure(self):
        previous = self.create()
        self.retire.reset_mock()
        self.failure = MaintenanceError("import failed")
        with self.assertRaisesRegex(MaintenanceError, "import failed"):
            self.create()
        self.failure, self.cleanup_error = None, True
        with self.assertRaisesRegex(MaintenanceError, "cleanup failed"):
            self.create()
        self.assertEqual(self.lifecycle.count("cleanup"), 3)
        self.retire.assert_not_called()
        self.assertEqual(list(self.folder.iterdir()), [previous])

    def test_refuse_config_or_history_drift_and_changed_source(self):
        for key, value in (("fingerprint", "different"), ("bindings", 0), ("monitors", 10),
                           ("last_heartbeat", 1199), ("last_heartbeat", 1204)):
            with self.subTest(key=key), patch.dict(self.result, {key: value}), self.assertRaises(MaintenanceError):
                self.create()
        def restart():
            self.container["RestartCount"] += 1
        self.deploy.inspect.side_effect = restart
        with self.assertRaisesRegex(MaintenanceError, "Live Kuma changed"):
            self.create()
        self.assertFalse(list(self.folder.iterdir()))
        self.retire.assert_not_called()

    def test_cannot_verify_outside_or_damaged_bundle_or_change_retention(self):
        saved = self.create()
        self.retire.reset_mock()
        self.lifecycle.clear()
        (saved / "data.tar").unlink()
        for path in (saved, self.base / saved.name, self.repo / "manual", None):
            with self.subTest(path=path), self.assertRaises(MaintenanceError):
                online.recheck(self.repo, self.base, path, 180)
        self.assertFalse(self.lifecycle)
        self.retire.assert_not_called()

    def test_cli_refuses_confusing_operation_combinations(self):
        for flags in (["create", "--backup", "source"], ["verify", "--dry-run"], ["verify", "--keep", "4"],
                      ["--timeout-sec", "0"]):
            with self.subTest(flags=flags), self.assertRaises(MaintenanceError):
                online.main(flags)


class MariaDBTests(unittest.TestCase):
    def test_online_dump_and_no_import_on_live(self):
        source = db.Database("live", 180)
        with patch.object(db, "run") as run:
            run.side_effect = lambda argv, **kw: kw["output"].write(b"sample")
            source.export(io.BytesIO())
            cmd = run.call_args.args[0]
            self.assertEqual(cmd[:4], ["docker", "exec", "live", "mariadb-dump"])
            for flag in ("--single-transaction", "--quick", "--skip-lock-tables", "--order-by-primary",
                         "--hex-blob", "--socket=" + db.LIVE_SOCKET):
                self.assertIn(flag, cmd)
            self.assertEqual(cmd[-2:], ["--databases", "kuma"])
            with self.assertRaises(MaintenanceError):
                source.restore(Path("never-open-this"))
            run.assert_called_once()

    def test_unexpected_objects_or_non_transactional_tables_rejected(self):
        source = db.Database("live", 180)
        ok = ["10.11.14-MariaDB\tutf8mb4\tutf8mb4_general_ci\t0\t0\t0"]
        tables = [name + "\tInnoDB\tBASE TABLE" for name in db.TABLES]
        for rows in (tables[:-1], tables + ["extra\tInnoDB\tBASE TABLE"],
                     [row.replace("InnoDB", "MyISAM") for row in tables]):
            with patch.object(source, "query", side_effect=[ok, rows]), self.assertRaises(MaintenanceError):
                source.inspect(None)
        with patch.object(source, "query", return_value=[ok[0][:-1] + "1"]), self.assertRaises(MaintenanceError):
            source.inspect(None)

    def test_check_table_and_sql_roundtrip_are_mandatory(self):
        target = db.Database("isolated", 180, isolated=True)
        with tempfile.TemporaryDirectory() as tmp, patch.object(db, "run"), patch.object(target, "check_telegram"):
            path = Path(tmp) / "database.sql"
            path.write_bytes(b"data")
            with patch.object(target, "query", return_value=[]), self.assertRaisesRegex(MaintenanceError, "table"):
                target.restore(path)
            rows = [f"kuma.{name}\tcheck\tstatus\tOK" for name in db.TABLES]
            with patch.object(target, "query", return_value=rows), patch.object(target, "export"), \
                 self.assertRaisesRegex(MaintenanceError, "reproduce"):
                target.restore(path)

    def test_telegram_ownership_and_private_values_must_match(self):
        pair = {"chat_id": 101, "bot_token": "fixture_dummy"}
        owner = {"id": 1, "name": "sample"}
        target = db.Database("isolated", 180, isolated=True)
        with patch.object(db, "telegram", return_value=(pair, None)), patch.object(target, "query", return_value=[]):
            target.check_telegram(None)
        with patch.object(db, "telegram", return_value=(pair, owner)), \
             patch.object(target, "query", return_value=["1\tbad\tbad\tbad"]), \
             self.assertRaises(MaintenanceError) as ctx:
            target.check_telegram(None)
        self.assertNotIn(pair["bot_token"], str(ctx.exception))
