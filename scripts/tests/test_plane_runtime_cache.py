"""Cache deadline, exact-state and ephemeral-client contracts without Docker."""

import importlib.util
import copy
import json
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/maintenance"))
sys.path.insert(0, str(ROOT / "stacks/plane/maintenance/runtime"))
spec = importlib.util.spec_from_file_location("plane_runtime_cache", ROOT / "stacks/plane/maintenance/runtime/cache.py")
C = importlib.util.module_from_spec(spec)
spec.loader.exec_module(C)
from common import MaintenanceError
from configuration import APPS

IMAGE = "sha256:" + "a" * 64


def state(now=100):
    return {"server_time_ms": now, "configuration": {"databases": "16", "appendonly": "no"},
            "acl": ["user default on nopass ~* &* +@all"], "keys": {
                "0:AA==": {"type": "string", "dump_sha256": "binary", "expires_ms": -1},
                "1:ZXhwaXJ5": {"type": "hash", "dump_sha256": "unicode", "expires_ms": 200},
                "2:c3RyZWFt": {"type": "stream", "dump_sha256": "stream", "expires_ms": -1,
                               "stream": {"entries": [["1-0", {"binary": "AA=="}]],
                                          "groups": [{"name": "group", "pending": 1}],
                                          "pending": [[{"message_id": "1-0", "consumer": "one", "times_delivered": 1}]]}}},
            "persistence": {"loading": 0, "rdb_last_bgsave_status": "ok", "aof_enabled": 0}}


class CacheTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.family = mock.Mock()
        self.family.folder = Path(self.temp.name)
        self.family.project = "ops-board-rehearsal-cache-test"
        self.family.actor = "cache-test"
        self.family.registry = {"app_targets": {name: IMAGE for name in C.BACKENDS}}
        self.family.config.return_value = {"services": {name: {"image": IMAGE} for name in C.BACKENDS}}
        self.family.inspect.return_value = {"plane-redis": {"State": {"Running": True}}}

    def test_hours_old_inventory_allows_only_actually_elapsed_deadlines(self):
        before = state()
        for now in [200, 10000000]:
            after = state(now)
            del after["keys"]["1:ZXhwaXJ5"]
            self.assertEqual(C.preserved(before, after), {"before_keys": 3, "after_keys": 2,
                             "legitimately_expired": 1, "unexpired_keys_exact": True})
        after["keys"].clear()
        with self.assertRaisesRegex(MaintenanceError, "keys/types"):
            C.preserved(before, after)

    def test_lost_unexpired_key_or_extended_deadline_refused(self):
        for change in ["missing", "extended", "persistent"]:
            after = state(199)
            if change == "missing":
                del after["keys"]["1:ZXhwaXJ5"]
            else:
                after["keys"]["1:ZXhwaXJ5"]["expires_ms"] = 300 if change == "extended" else -1
            with self.assertRaises(MaintenanceError):
                C.preserved(state(), after)

    def test_config_acl_dump_type_stream_group_pending_and_extra_key_are_exact(self):
        mutations = [lambda s: s["configuration"].update(appendonly="yes"),
                     lambda s: s["acl"].append("user injected"),
                     lambda s: s["keys"]["0:AA=="].update(type="list"),
                     lambda s: s["keys"]["0:AA=="].update(dump_sha256="changed"),
                     lambda s: s["keys"].update(extra=s["keys"]["0:AA=="]),
                     lambda s: s["keys"]["2:c3RyZWFt"]["stream"]["groups"][0].update(pending=0),
                     lambda s: s["keys"]["2:c3RyZWFt"]["stream"]["pending"][0][0].update(consumer="other"),
                     lambda s: s["keys"]["2:c3RyZWFt"]["stream"]["pending"][0][0].update(times_delivered=2)]
        for mutate in mutations:
            after = state()
            mutate(after)
            with self.assertRaises(MaintenanceError):
                C.preserved(state(), after)

    def test_invalid_clock_deadline_and_missing_fields_refused(self):
        for now in [99, True, "200", -1]:
            with self.assertRaises(MaintenanceError):
                C.preserved(state(), state(now))
        for expiry in [-2, True, "200"]:
            before = state()
            before["keys"]["0:AA=="]["expires_ms"] = expiry
            with self.assertRaises(MaintenanceError):
                C.preserved(before, state())
        with self.assertRaises(MaintenanceError):
            C.preserved({}, state())

    def test_probe_is_frozen_read_only_no_volumes_only_own_network_and_rm(self):
        with mock.patch.object(C, "docker_json", return_value=[{"Id": IMAGE, "Config": {}}]), \
                mock.patch.object(C, "run", return_value='{"ok":true}') as run:
            self.assertEqual(C.probe(self.family, "print('{}')"), {"ok": True})
        args = run.call_args.args[0]
        for flag in ["--rm", "--read-only", "--tmpfs", "--cap-drop"]:
            self.assertIn(flag, args)
        self.assertEqual(args[args.index("--network") + 1], self.family.project + "_recovery")
        self.assertEqual(args[args.index("--pull") + 1], "never")
        self.assertIn(IMAGE, args)
        self.assertNotIn("--volume", args)
        self.assertNotIn("--mount", args)
        self.assertIn("signal.alarm(105)", args[-1])
        self.assertEqual(run.call_args.kwargs["timeout"], 120)
        self.assertEqual(self.family.inspect.call_count, 2)
        self.family.check_outside.assert_called_once()

    def test_probe_checks_cleanup_and_outside_on_failure(self):
        for failure in [MaintenanceError("client failed"), "not json"]:
            with mock.patch.object(C, "docker_json", return_value=[{"Id": IMAGE, "Config": {}}]), \
                    mock.patch.object(C, "run", side_effect=failure if isinstance(failure, Exception) else None,
                                      return_value=failure):
                with self.assertRaises(MaintenanceError):
                    C.probe(self.family, C.PUBSUB)
            self.family.check_outside.assert_called()
        self.family.inspect.side_effect = [self.family.inspect.return_value, MaintenanceError("foreign probe left")]
        self.family.check_outside.reset_mock()
        with mock.patch.object(C, "docker_json", return_value=[{"Id": IMAGE, "Config": {}}]), \
                mock.patch.object(C, "run", return_value='{}'):
            with self.assertRaisesRegex(MaintenanceError, "foreign probe"):
                C.probe(self.family, C.PUBSUB)
        self.family.check_outside.assert_called_once()

    def test_probe_uses_explicit_actor_backend_without_mutating_global(self):
        legacy = "sha256:" + "b" * 64
        global_targets = copy.deepcopy(self.family.registry["app_targets"])
        self.family.registry["app_cohorts"] = {self.family.actor: {name: legacy for name in APPS}}
        for service in self.family.config.return_value["services"].values():
            service["image"] = legacy
        with mock.patch.object(C, "docker_json", return_value=[{"Id": legacy, "Config": {}}]) as inspect, \
                mock.patch.object(C, "run", return_value='{}') as run:
            self.assertEqual(C.probe(self.family, C.PUBSUB), {})
        inspect.assert_called_once_with("image", "inspect", legacy)
        self.assertIn(legacy, run.call_args.args[0])
        self.assertNotIn(IMAGE, run.call_args.args[0])
        self.assertEqual(self.family.registry["app_targets"], global_targets)

    def test_probe_refuses_invalid_unrequested_frontend_unknown_actor_and_config_drift(self):
        self.family.registry["app_cohorts"] = {self.family.actor: {name: IMAGE for name in APPS}}
        targets = self.family.registry["app_cohorts"][self.family.actor]
        with mock.patch.object(C, "docker_json") as inspect, mock.patch.object(C, "run") as run:
            targets["web"] = "plane:latest"
            with self.assertRaisesRegex(MaintenanceError, "SHA256"):
                C.probe(self.family, C.PUBSUB)
            targets["web"] = IMAGE
            self.family.config.return_value["services"]["worker"]["image"] = "sha256:" + "b" * 64
            with self.assertRaisesRegex(MaintenanceError, "frozen backend"):
                C.probe(self.family, C.PUBSUB)
            self.family.config.return_value["services"]["worker"]["image"] = IMAGE
            self.family.actor = "unknown"
            with self.assertRaisesRegex(MaintenanceError, "no global fallback"):
                C.probe(self.family, C.PUBSUB)
            inspect.assert_not_called()
            run.assert_not_called()

    def test_wrong_role_image_implicit_image_volume_or_absent_cache_refused(self):
        with mock.patch.object(C, "run") as run:
            self.family.registry["app_targets"]["worker"] = "other"
            with self.assertRaises(MaintenanceError):
                C.probe(self.family, C.SNAPSHOT)
            self.family.registry["app_targets"]["worker"] = IMAGE
            with mock.patch.object(C, "docker_json", return_value=[{"Id": IMAGE, "Config": {"Volumes": {"/data": {}}}}]):
                with self.assertRaises(MaintenanceError):
                    C.probe(self.family, C.SNAPSHOT)
            self.family.inspect.return_value = {}
            with self.assertRaises(MaintenanceError):
                C.probe(self.family, C.SNAPSHOT)
            run.assert_not_called()

    def test_pre_writer_records_expiry_proof_before_writers_only(self):
        expected, actual = state(), state(300)
        del actual["keys"]["1:ZXhwaXJ5"]
        with mock.patch.object(C, "snapshot", return_value=actual):
            result = C.pre_writer(self.family, expected)
            self.assertEqual(result["preservation"]["legitimately_expired"], 1)
            self.assertEqual(json.loads((self.family.folder / "cache-before-writers.json").read_text()), actual)
            self.family.inspect.return_value["api"] = {"State": {"Running": False}}
            with self.assertRaisesRegex(MaintenanceError, "writers/jobs"):
                C.pre_writer(self.family, expected)

    def test_pubsub_independent_clients_no_key_writes_and_result_gate(self):
        self.assertIn("client.pubsub()", C.PUBSUB)
        self.assertIn("r.publish", C.PUBSUB)
        self.assertNotIn(".set(", C.PUBSUB)
        with mock.patch.object(C, "probe", return_value={"distinct_client_publish_subscribe_passed": True}):
            self.assertTrue(C.pubsub(self.family)["distinct_client_publish_subscribe_passed"])
        with mock.patch.object(C, "probe", return_value={}):
            with self.assertRaises(MaintenanceError):
                C.pubsub(self.family)

    def test_snapshot_stream_pending_is_not_truncated_and_end_expiry_is_filtered(self):
        class Redis:
            def info(self):
                return {"valkey_version": "7.2.14", "loading": 0, "rdb_last_bgsave_status": "ok", "aof_enabled": 0}

            def config_get(self, *args):
                return {"databases": "1"}

            def scan_iter(self):
                return [b"stream", b"expires"]

            def pipeline(self, **kwargs):
                client = mock.Mock()
                client.execute.side_effect = lambda: (b"stream", b"dump", -1) if client.type.call_args.args[0] == b"stream" else (b"string", b"dump", 200)
                return client

            def xinfo_groups(self, key):
                return [{"name": b"group", "pending": 1001}]

            def xpending_range(self, key, group, **kwargs):
                start, end = (0, 1000) if kwargs["min"] == "-" else (1000, 1001)
                return [{"message_id": str(n).encode() + b"-0", "consumer": b"one", "times_delivered": 1,
                         "time_since_delivered": 500} for n in range(start, end)]

            def xrange(self, key):
                return []

            def time(self):
                return (1, 0)

            def acl_list(self):
                return []

        fake = types.SimpleNamespace(Redis=lambda **kwargs: Redis())
        with mock.patch.dict(sys.modules, {"redis": fake}), mock.patch("builtins.print") as output:
            exec(C.SNAPSHOT, {})
        value = json.loads(output.call_args.args[0])
        self.assertEqual(len(value["keys"]), 1)
        stream = next(iter(value["keys"].values()))["stream"]
        self.assertEqual(len(stream["pending"][0]), 1001)
        self.assertNotIn("time_since_delivered", stream["pending"][0][0])


if __name__ == "__main__":
    unittest.main()
