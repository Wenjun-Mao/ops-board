"""Synthetic phase/identity/history/provenance guardrails; no native operations."""

import copy
from dataclasses import FrozenInstanceError
import json
from pathlib import Path
import unittest
from unittest import mock

from test_plane_runtime_root_app_fixtures import A, AppFixture, R, S, changed
from common import MaintenanceError
from test_plane_runtime_root_stage_fixtures import StageFixture
import root_app_contract_helpers as H
from family import Family, INFRA
from database import preserved_rows


class RootAppContractTests(unittest.TestCase):
    def test_application_start_chronology_must_follow_job_and_previous_roles(self):
        for previous, role, timestamp in [
                ('preservation-admitted', 'api', '2026-10-12T12:00:00Z'),
                ('api-running', 'live', '2026-10-12T13:00:06Z')]:
            f = AppFixture()
            record = f.through(previous)
            f.step(record)
            rows = changed(f.rows, role, 'State', 'StartedAt', timestamp)
            with self.subTest(role=role), self.assertRaisesRegex(MaintenanceError, 'must follow'):
                record.advance(rows, **f.arguments(record))

    def test_migrator_completion_health_and_unknown_state_fields_fail_closed(self):
        for health in [[], {}, {'Status': 'healthy', 'FailingStreak': False, 'Log': []}]:
            f = AppFixture()
            record = f.through('migrator-running')
            f.step(record)
            with self.subTest(health=health), self.assertRaises(MaintenanceError):
                record.advance(changed(f.rows, 'migrator', 'State', 'Health', health), **f.arguments(record))
        f = AppFixture()
        record = f.through('migrator-running')
        f.step(record)
        with self.assertRaises(MaintenanceError):
            record.advance(changed(f.rows, 'migrator', 'State', 'Unreviewed', True), **f.arguments(record))

    def test_all_phases_preserve_raw_contracts_archive_and_final_actual_source(self):
        f = AppFixture()
        original = R.frozen((f.prestart, f.rows, f.transition.review()))
        record = f.begin()
        self.assertEqual(R.frozen((f.prestart, f.rows, f.transition.review())), original)
        previous = record
        for phase in A.PHASES:
            if phase != "prestart":
                record = f.step(record)
            review = record.review()
            self.assertEqual(review["phase"], phase)
            self.assertEqual(review["expected_starting_roles"], list(A.PHASE_STARTS[phase]))
            self.assertFalse(review["permission_to_start"])
            self.assertFalse(review["permission_to_resume"])
            self.assertFalse(review["permission_to_resume_writers"])
            self.assertFalse(review["native_proof_authenticated"])
            self.assertTrue(review["owner_acceptance_pending"])
            self.assertEqual(review["archived_migrator"], f.old["contracts"]["migrator"])
            self.assertEqual(review["raw_statics"], {role: H.raw_static(row) for role, row in
                             H.owned(f.rows, f.prestart["capture"]["role_config_files"]).items()})
            self.assertEqual("final_capture" in review, phase == A.PHASES[-1])
            previous = record
        final = previous.review()["final_capture"]
        creation = H.effective_declaration(f.transition.review())
        actual = R.capture_contracts(f.rows, creation, f.images, config_files=final["config_files"],
                                     role_config_files=final["role_config_files"])
        self.assertEqual(final, actual)
        self.assertEqual(final["declared"], R.scope(creation))
        for role in INFRA:
            prior = copy.deepcopy(f.old["contracts"][role])
            prior["host"]["OomKillDisable"] = f.actor(f.rows, role)["HostConfig"]["OomKillDisable"]
            self.assertEqual(final["contracts"][role], prior)
        for role in R.ROLES:
            self.assertEqual(final["role_config_files"][role], f.prestart["capture"]["role_config_files"][role])
        self.assertEqual(len(previous.review()["default_initializations"]), 13)
        self.assertNotEqual(previous.review()["job_history"], f.old["contracts"]["migrator"]["job_timestamps"])

    def test_every_role_requires_one_explicit_phase_no_skips_repeats_or_bulk_starts(self):
        for index, phase in enumerate(A.PHASES[:-1]):
            f = AppFixture()
            record = f.through(phase)
            following = A.PHASES[index + 1]
            for wrong in A.PHASES:
                if wrong == following:
                    continue
                with self.subTest(current=phase, wrong=wrong), self.assertRaises(MaintenanceError):
                    record.advance(f.rows, phase=wrong, expected_starting_roles=A.PHASE_STARTS[wrong])
            for roles in [None, set(A.PHASE_STARTS[following]), ["foreign"], ["api", "worker"], [True]]:
                with self.subTest(current=phase, roles=roles), self.assertRaises(MaintenanceError):
                    record.advance(f.rows, phase=following, expected_starting_roles=roles)
        f = AppFixture()
        final = f.through(A.PHASES[-1])
        with self.assertRaises(MaintenanceError):
            final.advance(f.rows, phase="proxy-running", expected_starting_roles=["proxy"])

    def test_every_unstarted_app_must_remain_created_at_every_phase(self):
        for phase in A.PHASES[:-1]:
            f = AppFixture()
            record = f.through(phase)
            following = A.PHASES[A.PHASES.index(phase) + 1]
            f.step(record)
            started = set(record.review()["started_roles"]) | set(A.PHASE_STARTS[following])
            for role in A.APPS - started:
                bad = changed(f.rows, role, "State", "Status", "running")
                with self.subTest(phase=phase, role=role), self.assertRaises(MaintenanceError):
                    record.advance(bad, **f.arguments(record))

    def test_exact_prestart_whole_record_not_a_claimed_subset_or_mutated_capture(self):
        f = AppFixture()
        for key, value in [("kind", "invented"), ("stage_id", "3-db"), ("permission_to_start", 0),
                           ("next_root_capture_required", 1), ("archived_migrator", {}),
                           ("created_states", {}), ("recreations", {}), ("extra", True)]:
            bad = copy.deepcopy(f.prestart)
            bad[key] = value
            with self.subTest(key=key), self.assertRaises(MaintenanceError):
                A.admit_app_prestart(f.transition, bad, f.rows)
        bad = copy.deepcopy(f.prestart)
        bad["capture"]["config"]["services"]["api"]["environment"]["SECRET_KEY"] = "changed"
        with self.assertRaises(MaintenanceError):
            A.admit_app_prestart(f.transition, bad, f.rows)
        f = StageFixture()
        inputs = f.inputs("3-cache")
        t = S.plan_stage_transition(**inputs)
        rows, ids = f.recreate(t)
        with self.assertRaises(MaintenanceError):
            A.admit_app_prestart(t, t.admit_prestart(rows, recreated_ids=ids), rows)

    def test_each_target_rejects_old_id_immutable_image_and_backend_approval_drift(self):
        f = AppFixture()
        for role in A.APPS:
            for key, value in [("Id", f.old["contracts"][role]["id"]), ("Image", "sha256:" + "f" * 64)]:
                with self.subTest(role=role, key=key), self.assertRaises(MaintenanceError):
                    A.admit_app_prestart(f.transition, f.prestart, changed(f.rows, role, None, key, value))
        data = json.loads(f.transition._payload)
        for role in A.BACKENDS:
            bad = copy.deepcopy(data)
            bad["review"]["target_images"][role]["id"] = "sha256:" + "a" * 64
            bad["review"]["config"]["services"][role]["image"] = "sha256:" + "a" * 64
            with self.subTest(backend=role), self.assertRaises(MaintenanceError):
                A.admit_app_prestart(S.RootStageTransition(R.frozen(bad)), f.prestart, f.rows)

    def test_typed_native_states_and_no_retries_for_every_new_first_start(self):
        changes = [("Running", 1), ("Paused", 0), ("Restarting", 0), ("Dead", 0), ("OOMKilled", 0),
                   ("OOMKilled", True), ("ExitCode", False), ("ExitCode", 1), ("Pid", True),
                   ("Pid", 0), ("Error", "failed"), ("Status", "exited"),
                   ("StartedAt", ""), ("StartedAt", S.ZERO_TIME), ("StartedAt", "2026-10-12T13:00:00"),
                   ("StartedAt", "2026-10-12T13:00:00-04:00"), ("StartedAt", "2026-02-30T00:00:00Z"),
                   ("FinishedAt", "2026-10-12T13:00:00Z")]
        for role in ("migrator",) + A.START_ORDER:
            index = A.PHASES.index(role + "-running")
            f = AppFixture()
            record = f.through(A.PHASES[index - 1])
            f.step(record)
            for key, value in changes:
                with self.subTest(role=role, key=key, value=value), self.assertRaises(MaintenanceError):
                    record.advance(changed(f.rows, role, "State", key, value), phase=role + "-running", expected_starting_roles=[role])
            for count in [True, 1, "0", -1]:
                with self.subTest(role=role, count=count), self.assertRaises(MaintenanceError):
                    record.advance(changed(f.rows, role, None, "RestartCount", count), phase=role + "-running", expected_starting_roles=[role])

    def test_job_requires_observed_running_then_typed_genuine_completed_new_history(self):
        f = AppFixture()
        record = f.through("migrator-running")
        f.step(record)
        for key, value in [("ExitCode", False), ("ExitCode", 1), ("OOMKilled", True), ("Running", 0),
                           ("StartedAt", f.old["contracts"]["migrator"]["job_timestamps"]["StartedAt"]),
                           ("FinishedAt", ""), ("FinishedAt", S.ZERO_TIME),
                           ("FinishedAt", "2026-10-12T13:00:00.123456789Z"),
                           ("FinishedAt", "2026-10-12T13:00:00.123456788Z")]:
            with self.subTest(key=key), self.assertRaises(MaintenanceError):
                record.advance(changed(f.rows, "migrator", "State", key, value), phase="migrator-completed", expected_starting_roles=[])
        complete = record.advance(f.rows, phase="migrator-completed", expected_starting_roles=[])
        for key, value in [("FinishedAt", "2026-10-12T13:01:00Z"), ("Status", "running"), ("Pid", True)]:
            with self.subTest(key=key), self.assertRaises(MaintenanceError):
                complete.advance(changed(f.rows, "migrator", "State", key, value), phase="preservation-admitted",
                                 expected_starting_roles=[], preservation_gate=f.gate(complete))

    def test_explicit_native_gate_is_separate_bound_and_not_manufactured(self):
        f = AppFixture()
        record = f.through("migrator-completed")
        valid = f.gate(record)
        gates = [None, {}, True]
        for key in valid:
            bad = copy.deepcopy(valid)
            bad.pop(key)
            gates.append(bad)
        for key, value in [("migrator_id", f.old["contracts"]["migrator"]["id"]),
                           ("job_timestamps", f.old["contracts"]["migrator"]["job_timestamps"]),
                           ("preserved_rows", {"users": "changed"}), ("preserved_rows", []),
                           ("evidence_ref", " "), ("kind", "inferred-native-proof")]:
            gates.append(valid | {key: value})
        for key in A.GATE_FLAGS:
            gates.extend([valid | {key: value} for value in [False, 1, None, "true"]])
        for gate in gates:
            with self.subTest(gate=gate), self.assertRaises(MaintenanceError):
                record.advance(f.rows, phase="preservation-admitted", expected_starting_roles=[], preservation_gate=gate)
        for phase in ["prestart", "migrator-running", "preservation-admitted"]:
            f = AppFixture()
            record = f.through(phase)
            next_phase = A.PHASES[A.PHASES.index(phase) + 1]
            f.step(record)
            with self.assertRaises(MaintenanceError):
                record.advance(f.rows, phase=next_phase, expected_starting_roles=A.PHASE_STARTS[next_phase], preservation_gate=valid)

    def test_no_raw_static_drift_for_any_role_including_env_mount_provenance_security(self):
        f = AppFixture()
        record = f.through("infrastructure-ready")
        f.step(record)
        for role in R.ROLES:
            for section, key, value in [("Config", "Env", ["SECRET_KEY=changed"]),
                    ("Config", "Cmd", ["changed"]), ("Config", "Entrypoint", []),
                    ("Config", "User", "999"), ("Config", "WorkingDir", "/changed"),
                    ("Config", "Hostname", "changed"), ("HostConfig", "Privileged", True),
                    ("HostConfig", "Dns", None), ("HostConfig", "SecurityOpt", ["unconfined"]),
                    ("HostConfig", "extra", True), (None, "Image", "sha256:" + "f" * 64),
                    (None, "Name", "/changed"), (None, "Mounts", []), (None, "extra", True)]:
                if key == "Mounts" and not f.actor(f.rows, role)["Mounts"]:
                    value = [{"Destination": "/extra", "Type": "volume", "RW": True}]
                with self.subTest(role=role, section=section, key=key), self.assertRaises(MaintenanceError):
                    record.advance(changed(f.rows, role, section, key, value), phase="migrator-running", expected_starting_roles=["migrator"])
            for label in ["project", "service", "project.config_files", "project.environment_file", "image", "config-hash"]:
                bad = copy.deepcopy(f.rows)
                f.actor(bad, role)["Config"]["Labels"][R.PREFIX + label] = "changed"
                with self.subTest(role=role, label=label), self.assertRaises(MaintenanceError):
                    record.advance(bad, phase="migrator-running", expected_starting_roles=["migrator"])

    def test_named_oom_initialization_only_on_first_started_role_never_global_normalization(self):
        for before, after in [(False, None), (None, False), (False, False), (None, None)]:
            f = AppFixture()
            f.actor(f.rows, "migrator")["HostConfig"]["OomKillDisable"] = before
            f.prestart = f.transition.admit_prestart(f.rows, recreated_ids=f.ids)
            record = f.through("infrastructure-ready")
            f.step(record, oom=False)
            f.actor(f.rows, "migrator")["HostConfig"]["OomKillDisable"] = after
            record.advance(f.rows, phase="migrator-running", expected_starting_roles=["migrator"])
        f = AppFixture()
        record = f.through("infrastructure-ready")
        f.step(record)
        for role in R.ROLES:
            current = f.actor(f.rows, role)["HostConfig"]["OomKillDisable"]
            for value in [0, True, "false", "missing"] if role == "migrator" else [False if current is None else None]:
                bad = changed(f.rows, role, "HostConfig", "OomKillDisable", value)
                with self.subTest(role=role, value=value), self.assertRaises(MaintenanceError):
                    record.advance(bad, phase="migrator-running", expected_starting_roles=["migrator"])
        started = record.advance(f.rows, phase="migrator-running", expected_starting_roles=["migrator"])
        f.step(started)
        with self.assertRaises(MaintenanceError):
            started.advance(changed(f.rows, "migrator", "HostConfig", "OomKillDisable", False),
                            phase="migrator-completed", expected_starting_roles=[])

    def test_infrastructure_full_history_exact_and_previously_started_apps_cannot_restart(self):
        f = AppFixture()
        record = f.through("infrastructure-ready")
        f.step(record)
        for role in INFRA:
            for key, value in [("StartedAt", "2026-10-12T13:00:00Z"), ("FinishedAt", ""),
                               ("Running", False), ("Health", {"Status": "healthy"})]:
                with self.subTest(role=role, key=key), self.assertRaises(MaintenanceError):
                    record.advance(changed(f.rows, role, "State", key, value), phase="migrator-running", expected_starting_roles=["migrator"])
        for role in A.START_ORDER[:-1]:
            f = AppFixture()
            record = f.through(role + "-running")
            phase = A.PHASES[A.PHASES.index(record.review()["phase"]) + 1]
            f.step(record)
            for section, key, value in [("State", "StartedAt", "2026-10-12T13:01:00Z"),
                                        ("State", "Pid", 43), (None, "RestartCount", 1)]:
                with self.subTest(role=role, key=key), self.assertRaises(MaintenanceError):
                    record.advance(changed(f.rows, role, section, key, value), phase=phase, expected_starting_roles=A.PHASE_STARTS[phase])

    def test_structural_malformed_missing_duplicate_foreign_rows_and_duplicate_environment(self):
        f = AppFixture()
        record = f.through("infrastructure-ready")
        f.step(record)
        inputs = [None, {}, [], f.rows[:-1], f.rows + [f.rows[0]], f.rows[:-1] + [f.rows[0]]]
        for role in R.ROLES:
            for section, key, value in [(None, "Config", None), (None, "State", []), (None, "HostConfig", []),
                    (None, "Mounts", {}), (None, "NetworkSettings", None), (None, "Id", True),
                    ("Config", "Labels", None), ("Config", "Env", {}), ("Config", "Env", [True]),
                    ("Config", "Env", ["A=1", "A=2"])]:
                inputs.append(changed(f.rows, role, section, key, value))
            for key in ["State", "Config", "HostConfig", "RestartCount", "NetworkSettings", "Id", "Mounts"]:
                bad = copy.deepcopy(f.rows)
                f.actor(bad, role).pop(key)
                inputs.append(bad)
        for rows in inputs:
            with self.subTest(index=inputs.index(rows)), self.assertRaises(MaintenanceError):
                record.advance(rows, phase="migrator-running", expected_starting_roles=["migrator"])

    def test_immutable_detached_secret_hidden_and_absolutely_no_io_or_rootfamily_calls(self):
        f = AppFixture()
        frozen = R.frozen((f.prestart, f.rows))
        with mock.patch.object(R, "run", side_effect=AssertionError("no runner")), \
             mock.patch.object(R, "docker_json", side_effect=AssertionError("no Docker")), \
             mock.patch.object(R, "capture_contracts", side_effect=AssertionError("no Root capture")), \
             mock.patch.object(R, "owned", side_effect=AssertionError("no path resolving ownership")), \
             mock.patch.object(R.Deployment, "resolve_config", side_effect=AssertionError("no resolver")), \
             mock.patch.object(R.RootFamily, "__init__", side_effect=AssertionError("no RootFamily")), \
             mock.patch.object(Family, "__init__", side_effect=AssertionError("no Family")), \
             mock.patch.object(Path, "resolve", side_effect=AssertionError("no filesystem")), \
             mock.patch("builtins.open", side_effect=AssertionError("no open")):
            record = f.begin()
            self.assertEqual(R.frozen((f.prestart, f.rows)), frozen)
            self.assertNotIn("fixture-owned-secret", repr(record))
            with self.assertRaises(FrozenInstanceError):
                record._payload = "changed"
            review = record.review()
            review["raw_statics"].clear()
            self.assertEqual(len(record.review()["raw_statics"]), 13)
            while record.review()["phase"] != A.PHASES[-1]:
                old = record
                record = f.step(record)
                self.assertNotEqual(old.review()["phase"], record.review()["phase"])
            self.assertEqual(len(record.review()["final_capture"]["contracts"]), 13)

    def test_static_network_fields_cannot_drift_but_dynamic_endpoint_addresses_can(self):
        f = AppFixture()
        record = f.through("infrastructure-ready")
        f.step(record)
        for role in R.ROLES:
            for field, value in [("NetworkID", "foreign"), ("Aliases", ["foreign"]),
                                 ("DriverOpts", {"option": "changed"}), ("IPAMConfig", {"IPv4Address": "1.2.3.4"}),
                                 ("Links", ["foreign"]), ("new_unknown_static", True)]:
                bad = copy.deepcopy(f.rows)
                network = f.actor(bad, role)["NetworkSettings"]["Networks"]["ops-board_default"]
                network[field] = value
                with self.subTest(role=role, field=field), self.assertRaises(MaintenanceError):
                    record.advance(bad, phase="migrator-running", expected_starting_roles=["migrator"])
        good = copy.deepcopy(f.rows)
        f.actor(good, "migrator")["NetworkSettings"]["Networks"]["ops-board_default"].update(
            IPAddress="172.19.0.99", EndpointID="new-endpoint", MacAddress="00:11:22:33:44:55")
        record.advance(good, phase="migrator-running", expected_starting_roles=["migrator"])

    def test_native_gate_requires_empty_preserved_rows_result_even_with_operator_flags(self):
        f = AppFixture()
        record = f.through("migrator-completed")
        before = {"users": [{"id": 1, "value": "retained"}],
                  "django_migrations": [{"app": "plane", "name": "prior"}]}
        cases = [{}, {"users": []}, {"users": [{"id": 1, "value": "changed"}]},
                 {"users": [{"id": 1}]}, {"users": before["users"], "django_migrations": []}]
        for after in cases:
            gate = f.gate(record) | {"preserved_rows": preserved_rows(before, after)}
            self.assertTrue(gate["preserved_rows"])
            with self.subTest(after=after), self.assertRaises(MaintenanceError):
                record.advance(f.rows, phase="preservation-admitted", expected_starting_roles=[], preservation_gate=gate)

    def test_every_created_target_rejects_typed_bool_errors_timestamps_and_prior_retries(self):
        f = AppFixture()
        for role in A.APPS:
            for key, value in [("Running", 0), ("Paused", 0), ("Restarting", 0), ("Dead", 0),
                               ("OOMKilled", 0), ("ExitCode", False), ("Pid", False),
                               ("StartedAt", "2026-10-12T13:00:00Z"), ("FinishedAt", "2026-10-12T13:01:00Z")]:
                with self.subTest(role=role, key=key), self.assertRaises(MaintenanceError):
                    A.admit_app_prestart(f.transition, f.prestart, changed(f.rows, role, "State", key, value))
            with self.subTest(role=role), self.assertRaises(MaintenanceError):
                A.admit_app_prestart(f.transition, f.prestart, changed(f.rows, role, None, "RestartCount", True))

    def test_mount_structure_members_extra_volume_and_runtime_environment_order_exact(self):
        f = AppFixture()
        record = f.through("infrastructure-ready")
        f.step(record)
        for role in R.ROLES:
            bad = copy.deepcopy(f.rows)
            env = f.actor(bad, role)["Config"]["Env"]
            env.reverse()
            with self.subTest(role=role, field="env-order"), self.assertRaises(MaintenanceError):
                record.advance(bad, phase="migrator-running", expected_starting_roles=["migrator"])
            mounts = f.actor(f.rows, role)["Mounts"]
            if not mounts:
                continue
            for field, value in [("RW", 1), ("Source", "/changed"), ("Name", "changed"),
                                 ("Propagation", "shared"), ("Mode", "ro"), ("Driver", "foreign")]:
                bad = copy.deepcopy(f.rows)
                f.actor(bad, role)["Mounts"][0][field] = value
                with self.subTest(role=role, field=field), self.assertRaises(MaintenanceError):
                    record.advance(bad, phase="migrator-running", expected_starting_roles=["migrator"])
            for extra in [copy.deepcopy(mounts[0]), dict(mounts[0], Destination="/extra")]:
                bad = copy.deepcopy(f.rows)
                f.actor(bad, role)["Mounts"].append(extra)
                with self.subTest(role=role, field="extra-mount"), self.assertRaises(MaintenanceError):
                    record.advance(bad, phase="migrator-running", expected_starting_roles=["migrator"])


if __name__ == "__main__":
    unittest.main()
