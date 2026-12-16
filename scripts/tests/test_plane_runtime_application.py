"""Prepared-actor migration and safe job ordering contracts; no Docker calls."""

import copy
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/maintenance"))
sys.path.insert(0, str(ROOT / "stacks/plane/maintenance/runtime"))
spec = importlib.util.spec_from_file_location("plane_runtime_application", ROOT / "stacks/plane/maintenance/runtime/application.py")
A = importlib.util.module_from_spec(spec)
spec.loader.exec_module(A)
from common import MaintenanceError, write_json

IMAGE = "sha256:" + "b" * 64


def container(name, status="running", code=0, oom=False):
    return {"Id": name + "-id", "Image": IMAGE, "Config": {"Hostname": name}, "State": {
        "Running": status == "running", "Status": status, "ExitCode": code, "OOMKilled": oom,
        "StartedAt": "2026-10-12T01:00:00Z", "FinishedAt": "2026-10-12T01:01:00Z"}}


def safe_preflight():
    return {"soft_deleted": {"db.Issue": 0}, "mail_models": {"db.Email": 0},
            "webhooks": 0, "telemetry_enabled": False, "unuploaded_assets": 0}


class ApplicationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.family = mock.Mock()
        self.family.folder = Path(self.temp.name)
        self.family.project = "ops-board-rehearsal-app-test"
        self.family.actor = "app-test"
        self.family.registry = {"app_targets": {name: IMAGE for name in A.APPS}, "source_manifest_sha256": "checkpoint"}
        self.config = {"services": {name: {"image": IMAGE} for name in A.APPS},
                       "volumes": {str(n): {} for n in range(11)}}
        self.family.config.return_value = self.config
        self.values = {name: container(name) for name in A.INFRA}
        self.family.inspect.side_effect = lambda: copy.deepcopy(self.values)
        write_json(self.family.folder / "import.json", {"source_manifest_sha256": "checkpoint",
                   "volumes": {name: {"files_metadata_exact": True} for name in self.config["volumes"]}})
        self.logs = self.patch(A.subprocess, "run", return_value=mock.Mock(returncode=0))
        self.cache = self.patch(A.cache, "pre_writer", return_value={})
        self.sleep = self.patch(A.time, "sleep")

    def patch(self, owner, name, **kwargs):
        patcher = mock.patch.object(owner, name, **kwargs)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def migrated(self):
        self.values["migrator"] = container("migrator", "exited")
        write_json(self.family.folder / "migration.json", {"passed": True, **A.completion(self.values["migrator"])})

    def test_explicit_warm_restart_same_cohort_order_without_schema_job(self):
        self.migrated()
        self.values.update({name: container(name, 'exited') for name in A.CORE - set(A.INFRA)})
        events = []
        self.family.compose.side_effect = lambda *args: events.append('up:' + ','.join(args[5:]))
        self.patch(A, 'readback', side_effect=lambda *args: events.append('readback'))
        self.patch(A, 'scheduler_safety', side_effect=lambda *args: events.append('safety'))
        self.patch(A, 'wait_pid1', side_effect=lambda family, name: events.append(name + '-pid') or {'pid': 1})
        self.patch(A, 'wait_worker', side_effect=lambda *args: events.append('ping'))
        self.patch(A, 'drain', side_effect=lambda *args: events.append('drain') or {})
        self.patch(A, 'capture_logs')
        result = A.restart_writers(self.family, {'counts': {}})
        self.assertEqual(events, ['up:' + ','.join(A.INTERACTIVE), 'readback', 'safety',
                                 'up:worker', 'worker-pid', 'ping', 'drain', 'safety',
                                 'up:beat-worker', 'beat-worker-pid', 'drain'])
        self.assertFalse(result['schema_job_rerun'])
        self.assertTrue(result['same_cohort'])

    def test_warm_restart_refuses_missing_running_created_or_unclean_role(self):
        self.migrated()
        base = {name: container(name, 'exited') for name in A.CORE - set(A.INFRA)}
        for state in [None, container('worker'), container('worker', 'created'),
                      container('worker', 'exited', 1), container('worker', 'exited', False),
                      container('worker', 'exited', 0, True)]:
            self.values.update(copy.deepcopy(base))
            if state is None:
                del self.values['worker']
            else:
                self.values['worker'] = state
            with self.assertRaises(MaintenanceError):
                A.restart_writers(self.family, {})
            self.family.compose.assert_not_called()

    def test_migration_from_running_infra_once_actual_exit_zero_and_private_logs(self):
        self.family.compose.side_effect = lambda *args, **kwargs: self.values.update(migrator=container("migrator", "exited"))
        result = A.migrate(self.family)
        self.assertEqual(result["exit_code"], 0)
        args = self.family.compose.call_args.args
        self.assertEqual(args, ("up", "-d", "--no-deps", "--pull", "never", "migrator"))
        self.cache.assert_called_once_with(self.family)
        self.assertEqual(json.loads((self.family.folder / "migration.json").read_text()), {"passed": True, **result})
        for name in ["migration-attempt.json", "migration-migrator.log", "migration.json"]:
            self.assertEqual((self.family.folder / name).stat().st_mode & 0o777, 0o600)
        self.assertIs(self.logs.call_args.kwargs["stderr"], subprocess.STDOUT)
        with self.assertRaisesRegex(MaintenanceError, "blind rerun"):
            A.migrate(self.family)
        self.assertEqual(self.family.compose.call_count, 1)

    def test_migration_refuses_existing_job_writer_missing_infra_and_wrong_image(self):
        for name in ["api", "worker", "beat-worker", "migrator"]:
            self.values[name] = container(name, "exited")
            with self.assertRaises(MaintenanceError):
                A.migrate(self.family)
            del self.values[name]
        self.values["plane-db"]["State"]["Running"] = False
        with self.assertRaises(MaintenanceError):
            A.migrate(self.family)
        self.values["plane-db"]["State"]["Running"] = True
        self.family.registry["app_targets"]["beat-worker"] = "other"
        with self.assertRaises(MaintenanceError):
            A.migrate(self.family)
        self.family.compose.assert_not_called()

    def test_actor_cohort_controls_migration_attempt_without_replacing_global_targets(self):
        legacy = "sha256:" + "c" * 64
        global_targets = copy.deepcopy(self.family.registry["app_targets"])
        self.family.registry["app_cohorts"] = {self.family.actor: {name: legacy for name in A.APPS}}
        for service in self.config["services"].values():
            service["image"] = legacy
        def completed_job(*args, **kwargs):
            self.values["migrator"] = container("migrator", "exited") | {"Image": legacy}
        self.family.compose.side_effect = completed_job
        self.assertEqual(A.migrate(self.family)["image"], legacy)
        attempt = json.loads((self.family.folder / "migration-attempt.json").read_text())
        self.assertEqual(attempt, {"project": self.family.project, "image": legacy})
        self.assertEqual(self.family.registry["app_targets"], global_targets)

    def test_explicit_cohort_keeps_exact_config_equality_and_missing_actor_refusal(self):
        self.family.registry["app_cohorts"] = {self.family.actor: {name: IMAGE for name in A.APPS}}
        for name in ["api", "web"]:
            self.config["services"][name]["image"] = "sha256:" + "c" * 64
            with self.subTest(name=name), self.assertRaisesRegex(MaintenanceError, "registered targets"):
                A.migrate(self.family)
            self.config["services"][name]["image"] = IMAGE
        self.family.actor = "unknown"
        with self.assertRaisesRegex(MaintenanceError, "no global fallback"):
            A.migrate(self.family)
        self.family.compose.assert_not_called()
        self.cache.assert_not_called()
        self.assertFalse((self.family.folder / "migration-attempt.json").exists())

    def test_import_and_attempt_fences_precede_any_migration(self):
        imported = self.family.folder / "import.json"
        write_json(imported, {"volumes": {}})
        with self.assertRaisesRegex(MaintenanceError, "eleven"):
            A.migrate(self.family)
        self.family.compose.assert_not_called()
        self.setUp_import()
        (self.family.folder / "migration-attempt.json").write_text('{}')
        with self.assertRaisesRegex(MaintenanceError, "review before retry"):
            A.migrate(self.family)
        self.cache.assert_not_called()

    def setUp_import(self):
        write_json(self.family.folder / "import.json", {"source_manifest_sha256": "checkpoint",
                   "volumes": {name: {"files_metadata_exact": True} for name in self.config["volumes"]}})

    def test_nonzero_oom_or_created_job_never_becomes_success(self):
        for status, code, oom in [("exited", 1, False), ("exited", False, False), ("exited", 0, True), ("created", 0, False)]:
            with self.assertRaises(MaintenanceError):
                A.completion(container("migrator", status, code, oom))
        self.family.compose.side_effect = lambda *args, **kwargs: self.values.update(migrator=container("migrator", "exited", 1))
        with self.assertRaisesRegex(MaintenanceError, "exited zero"):
            A.migrate(self.family)
        self.assertTrue((self.family.folder / "migration-migrator.log").exists())
        self.assertFalse((self.family.folder / "migration.json").exists())
        self.family.quiesce.assert_not_called()
        self.assertEqual(self.family.compose.call_count, 1)

    def test_timeout_keeps_attempt_no_rerun_or_automatic_stop(self):
        self.family.compose.side_effect = lambda *args, **kwargs: self.values.update(migrator=container("migrator"))
        clock = self.patch(A.time, "monotonic", return_value=0)
        self.sleep.side_effect = lambda delay: setattr(clock, "return_value", 2)
        with self.assertRaisesRegex(MaintenanceError, "migration wait expired"):
            A.migrate(self.family, timeout=1)
        self.assertFalse((self.family.folder / "migration.json").exists())
        self.assertTrue(self.values["migrator"]["State"]["Running"])
        self.family.quiesce.assert_not_called()
        self.assertEqual(self.family.compose.call_count, 1)

    def test_client_failure_is_not_converted_to_success_even_if_job_later_exits_zero(self):
        def failed_client(*args, **kwargs):
            self.values["migrator"] = container("migrator", "exited")
            raise MaintenanceError("compose client failed")
        self.family.compose.side_effect = failed_client
        with self.assertRaisesRegex(MaintenanceError, "client failed"):
            A.migrate(self.family)
        self.assertFalse((self.family.folder / "migration.json").exists())
        self.assertTrue((self.family.folder / "migration-migrator.log").exists())

    def test_writer_appearing_during_migration_refuses_completion(self):
        def unexpected_writer(*args, **kwargs):
            self.values.update(migrator=container("migrator", "exited"), api=container("api"))
        self.family.compose.side_effect = unexpected_writer
        with self.assertRaisesRegex(MaintenanceError, "writers appeared"):
            A.migrate(self.family)
        self.assertFalse((self.family.folder / "migration.json").exists())

    def test_interactive_start_requires_matching_real_migration_and_no_existing_writers(self):
        with self.assertRaisesRegex(MaintenanceError, "actual completed migrator"):
            A.start_interactive(self.family)
        self.migrated()
        self.values["migrator"]["State"]["StartedAt"] = "changed"
        with self.assertRaisesRegex(MaintenanceError, "recorded attempt"):
            A.start_interactive(self.family)
        self.migrated()
        self.values["api"] = container("api", "exited")
        with self.assertRaisesRegex(MaintenanceError, "existing writers"):
            A.start_interactive(self.family)
        self.family.compose.assert_not_called()

    def test_readback_requires_real_api_and_exact_prior_counts_and_object_inventory(self):
        self.values.update({name: container(name) for name in ["api", "proxy"]})
        expected = {"counts": {"users": 2}, "objects": [{"key": "unicode file.txt", "bytes": 8, "sha256": "old", "content_type": "text/plain"}]}
        self.family.shell.return_value = expected
        self.assertEqual(A.readback(self.family, expected), expected)
        self.family.wait_api.assert_called_once()
        for actual in [{"counts": {"users": 1}, "objects": expected["objects"]},
                       {"counts": expected["counts"], "objects": []}]:
            self.family.shell.return_value = actual
            with self.assertRaisesRegex(MaintenanceError, "inventory changed"):
                A.readback(self.family, expected)
            self.assertEqual(json.loads((self.family.folder / "application-readback.json").read_text()), actual)

    def test_preflight_registry_base_managers_and_every_hazard_refuses_start(self):
        self.migrated()
        self.values["api"] = container("api")
        self.assertIn("apps.get_model('license','Instance')", A.PREFLIGHT)
        self.assertIn("m._base_manager.filter(deleted_at__isnull=False)", A.PREFLIGHT)
        self.assertNotIn(".objects", A.PREFLIGHT)
        self.family.shell.return_value = safe_preflight()
        self.assertEqual(A.scheduler_preflight(self.family), safe_preflight())
        for field in ["soft_deleted", "mail_models", "webhooks", "unuploaded_assets", "telemetry_enabled"]:
            value = safe_preflight()
            value[field] = {"db.Unsafe": 1} if isinstance(value[field], dict) else True if field == "telemetry_enabled" else 1
            self.family.shell.return_value = value
            with self.assertRaisesRegex(MaintenanceError, "Unsafe scheduler"):
                A.start_jobs(self.family)
        self.family.compose.assert_not_called()

    def test_worker_pid1_and_real_drain_precede_beat_start(self):
        events = []
        self.patch(A, "scheduler_preflight", side_effect=lambda f: events.append("preflight"))
        self.patch(A, "scheduler_safety", side_effect=lambda f: events.append("safety-recheck"))
        self.patch(A, "wait_pid1", side_effect=lambda f, name: events.append("pid1:" + name))
        self.patch(A, "wait_worker", side_effect=lambda f: events.append("worker-ready"))
        self.patch(A, "drain", side_effect=lambda f: events.append("drain"))
        self.family.compose.side_effect = lambda *args: events.append("start:" + args[-1])
        A.start_jobs(self.family)
        self.assertEqual(events, ["preflight", "start:worker", "pid1:worker", "worker-ready", "drain", "safety-recheck", "start:beat-worker", "pid1:beat-worker", "drain"])
        for call in self.family.compose.call_args_list:
            self.assertEqual(call.args[:5], ("up", "-d", "--no-deps", "--pull", "never"))

    def test_failed_worker_drain_refuses_beat_and_preserves_logs(self):
        self.patch(A, "scheduler_preflight")
        self.patch(A, "wait_pid1")
        self.patch(A, "wait_worker")
        self.patch(A, "drain", side_effect=MaintenanceError("drain failed"))
        self.family.compose.side_effect = lambda *args: self.values.update(worker=container("worker"))
        with self.assertRaisesRegex(MaintenanceError, "drain failed"):
            A.start_jobs(self.family)
        self.assertEqual(self.family.compose.call_args.args[-1], "worker")
        self.assertEqual(self.family.compose.call_count, 1)
        self.assertTrue((self.family.folder / "jobs-worker.log").exists())

    def test_worker_rpc_retries_only_the_native_not_ready_diagnostic(self):
        self.values["worker"] = container("worker")
        cause = subprocess.CalledProcessError(69, ["celery"], output=b"", stderr=b"Error: No nodes replied within time constraint\n")
        transient = MaintenanceError("rpc not ready")
        transient.__cause__ = cause
        self.sleep.side_effect = None
        with mock.patch.object(A, "docker_json", side_effect=[transient, {"celery@worker": {"ok": "pong"}}]):
            self.assertTrue(A.wait_worker(self.family)["owned_control_channel_ready"])
        for reply in [{}, {"celery@foreign": {"ok": "pong"}}, {"celery@worker": {"ok": "wrong"}}]:
            with mock.patch.object(A, "docker_json", return_value=reply), self.assertRaises(MaintenanceError):
                A.wait_worker(self.family)
        for code, stderr in [(1, b"connection failed"), (69, b"access refused")]:
            failure = MaintenanceError("rpc error")
            failure.__cause__ = subprocess.CalledProcessError(code, ["celery"], output=b"", stderr=stderr)
            with mock.patch.object(A, "docker_json", side_effect=failure), self.assertRaises(MaintenanceError):
                A.wait_worker(self.family)

    def test_pid1_exec_and_titled_celery_pass_shell_and_wrong_role_refuse(self):
        self.values["worker"] = container("worker")
        commands = [["/usr/local/bin/python", "/usr/local/bin/celery", "-A", "plane", "worker", "-l", "info"],
                    ["/usr/local/bin/celery", "-A", "plane", "worker", "-l", "info"],
                    ["celeryd: celery@worker:MainProcess"]]
        for argv in commands:
            with mock.patch.object(A, "run", return_value=json.dumps({"argv": argv, "exe": "/usr/local/bin/python3.12"})):
                self.assertTrue(A.wait_pid1(self.family, "worker")["celery_pid1"])
        for argv, exe in [(["bash", "launch-celery.sh", "worker"], "/bin/bash"),
                          (["celery", "-A", "plane", "beat"], "/usr/local/bin/python")]:
            with mock.patch.object(A, "run", return_value=json.dumps({"argv": argv, "exe": exe})), \
                    mock.patch.object(A.time, "monotonic", return_value=0) as clock:
                self.sleep.side_effect = lambda delay: setattr(clock, "return_value", 2)
                with self.assertRaisesRegex(MaintenanceError, "PID-1 readiness"):
                    A.wait_pid1(self.family, "worker", timeout=1)

    def test_drain_checks_owned_celery_and_every_actual_vhost(self):
        self.values["worker"] = container("worker")
        calls = []
        def response(*args, **kwargs):
            calls.append(args)
            if "celery" in args:
                return {"celery@worker": []}
            if "list_vhosts" in args:
                return [{"name": "/"}, {"name": "plane"}]
            return [{"name": "celery", "messages_ready": 0, "messages_unacknowledged": 0, "consumers": 1}]
        self.patch(A, "docker_json", side_effect=response)
        result = A.drain(self.family)
        self.assertEqual(result["vhosts"], ["/", "plane"])
        self.assertEqual([call[call.index("--vhost") + 1] for call in calls if "--vhost" in call], ["/", "plane"])
        with mock.patch.object(A, "docker_json", return_value={"celery@foreign": []}):
            with self.assertRaisesRegex(MaintenanceError, "owned Celery"):
                A.drain(self.family)

    def test_busy_celery_or_broker_never_proves_drain(self):
        self.values["worker"] = container("worker")
        for active, ready, unacked in [([{"id": "real-task"}], 0, 0), ([], 1, 0), ([], 0, 1)]:
            with mock.patch.object(A, "docker_json", return_value={"celery@worker": active}), \
                    mock.patch.object(A, "broker_inventory", return_value={"vhosts": ["plane"], "queues": [
                        {"messages_ready": ready, "messages_unacknowledged": unacked}]}), \
                    mock.patch.object(A.time, "monotonic", return_value=0) as clock:
                self.sleep.side_effect = lambda delay: setattr(clock, "return_value", 2)
                with self.assertRaisesRegex(MaintenanceError, "did not drain"):
                    A.drain(self.family, timeout=1)

    def test_changed_safety_after_worker_drain_refuses_beat(self):
        self.patch(A, "scheduler_preflight")
        self.patch(A, "scheduler_safety", side_effect=MaintenanceError("new unsafe scheduler state"))
        self.patch(A, "wait_pid1")
        self.patch(A, "wait_worker")
        self.patch(A, "drain")
        self.family.compose.side_effect = lambda *args: self.values.update(worker=container("worker"))
        with self.assertRaisesRegex(MaintenanceError, "unsafe scheduler"):
            A.start_jobs(self.family)
        self.assertEqual(self.family.compose.call_args.args[-1], "worker")
        self.assertEqual(self.family.compose.call_count, 1)

    def test_preflight_script_reads_registry_and_hidden_soft_deleted_base_rows(self):
        def model(name, label, deleted=0):
            manager = mock.Mock()
            manager.filter.return_value.count.return_value = deleted
            manager.count.return_value = 0
            manager.values_list.return_value = [False]
            return type(name, (), {"_meta": types.SimpleNamespace(label=label, fields=[types.SimpleNamespace(name="deleted_at")]),
                                   "_base_manager": manager})
        issue = model("Issue", "db.Issue", deleted=2)
        asset, webhook, mail, instance = [model(name, "db." + name) for name in ["FileAsset", "Webhook", "EmailLog", "Instance"]]
        apps = mock.Mock()
        apps.get_model.return_value = instance
        apps.get_models.return_value = [issue, asset, webhook, mail]
        modules = {"django.apps": types.SimpleNamespace(apps=apps),
                   "plane.db.models": types.SimpleNamespace(Webhook=webhook, FileAsset=asset)}
        with mock.patch.dict(sys.modules, modules), mock.patch("builtins.print") as output:
            exec(A.PREFLIGHT, {})
        value = json.loads(output.call_args.args[0])
        apps.get_model.assert_called_once_with("license", "Instance")
        self.assertEqual(value["soft_deleted"]["db.Issue"], 2)
        self.assertFalse(value["telemetry_enabled"])
        self.assertEqual(value["mail_models"], {"db.EmailLog": 0})

    def test_unbounded_waits_invalid_counts_and_symlink_private_paths_refused(self):
        for timeout in [0, 601, True, 1.5]:
            with self.assertRaises(MaintenanceError):
                A.migrate(self.family, timeout=timeout)
        target = self.family.folder / "target"
        target.write_text("retained")
        link = self.family.folder / "symlink"
        link.symlink_to(target)
        with self.assertRaises(MaintenanceError):
            A.private_file(link)
        self.assertEqual(target.read_text(), "retained")
        with mock.patch.object(A, "docker_json", side_effect=[[{"name": "plane"}], [{"messages_ready": True, "messages_unacknowledged": 0, "consumers": 0}]]):
            with self.assertRaisesRegex(MaintenanceError, "counts are invalid"):
                A.broker_inventory("owned", A.time.monotonic() + 10)


if __name__ == "__main__":
    unittest.main()
