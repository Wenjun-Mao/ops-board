"""Synthetic app fixture and existing-INFRA phase regressions, no lifecycle."""

import copy
import unittest

from test_plane_runtime_root_stage_fixtures import ROOT, R, S, StageFixture, metadata
from common import MaintenanceError
import root_app_contract as A
from database import preserved_rows


class AppFixture(StageFixture):
    def __init__(self, *, with_secret=False, inherited_app=False):
        super().__init__()
        if not with_secret:
            # The current Plane graph uses authored volumes, not Compose secrets.
            # Keep the generic secret graph as a separate shared-authority test.
            self.declared["services"]["api"].pop("secrets")
            self.declared["secrets"].clear()
            api = self.actor(self.containers, "api")
            api["Mounts"] = [m for m in api["Mounts"] if m["Destination"] != "/run/secrets/owned"]
        if inherited_app:
            api = self.actor(self.containers, "api")
            self.images[api["Image"]]["Config"]["Volumes"] = {"/inherited": {}}
            api["Config"]["Volumes"] = {"/inherited": {}}
            api["Mounts"].append({"Type": "volume", "Name": "a" * 64,
                "Source": "/var/lib/docker/volumes/" + "a" * 64 + "/_data", "Destination": "/inherited",
                "RW": True, "Driver": "local", "Mode": "", "Propagation": ""})
            self.declared["services"]["api"]["volumes"][0]["volume"] = {"nocopy": True}
        # Source-converged PG15.19 is an input, not another PG promotion test.
        for role, ref in [("plane-db", "postgres:15.19-alpine"),
                          ("plane-redis", "valkey/valkey:7.2.14-alpine")]:
            image = metadata(ref, "old")
            self.images[ref] = self.images[image["Id"]] = image
            self.declared["services"][role]["image"] = ref
            row = self.actor(self.containers, role)
            row["Image"] = image["Id"]
            row["Config"]["Image"] = ref
            row["Config"]["Labels"][R.PREFIX + "image"] = image["Id"]
        paths = [str(ROOT / "compose.yaml"), str(ROOT / "stacks/plane/maintenance/stage3-db.yaml"),
                 str(ROOT / "stacks/plane/maintenance/stage3-cache.yaml")]
        provenance = {role: paths if role in {"plane-db", "plane-redis"} else paths[:1] for role in R.ROLES}
        for row in self.containers:
            role = row["Config"]["Labels"][R.PREFIX + "service"]
            row["Config"]["Labels"][R.PREFIX + "project.config_files"] = ",".join(provenance[role])
            if role in A.INFRA_ORDER:
                row["State"]["Health"] = {"Status": "unhealthy", "FailingStreak": 1, "Log": []}
        self.old = R.capture_contracts(self.containers, self.declared, self.images,
                                       config_files=paths, role_config_files=provenance)
        inputs = self.inputs()
        backend = self.images[inputs["approved_backend"]]
        self.images.pop(backend["Id"])
        backend["Id"] = A.BACKEND_ID
        self.images[A.BACKEND_ID] = backend
        self.transition = S.plan_stage_transition(**inputs)
        self.rows, self.ids = self.recreate(self.transition)
        self.prestart = self.transition.admit_prestart(self.rows, recreated_ids=self.ids)

    def begin(self):
        return A.admit_app_prestart(self.transition, self.prestart, self.rows)

    def gate(self, record):
        before = {"users": [{"id": "owned", "name": "retained"}],
                  "django_migrations": [{"app": "plane", "name": "prior"}]}
        after = copy.deepcopy(before)
        after["users"][0]["new_column"] = "added-by-migration"
        after["django_migrations"].append({"app": "plane", "name": "new"})
        return {"kind": "operator-reviewed-native-preservation", "migrator_id": self.ids["migrator"],
                "job_timestamps": record.review()["job_history"], "preserved_rows": preserved_rows(before, after),
                "evidence_ref": "synthetic-only/native-preservation.json",
                **{key: True for key in A.GATE_FLAGS}}

    def intent(self, record, role):
        state = record.review()["states"][role]
        row = self.actor(self.rows, role)
        return {"role": role, "container_id": row["Id"], "image_id": row["Image"],
                "prior_started_at": state["StartedAt"], "prior_finished_at": state["FinishedAt"], "automatic_retry": False}

    def ready_gate(self):
        infra = {role: self.actor(self.rows, role) for role in A.INFRA_ORDER}
        return {"kind": "operator-reviewed-infrastructure-ready", "observed_at": "2026-10-12T13:00:04Z",
                "infrastructure": {role: {"id": row["Id"], "image": row["Image"], "StartedAt": row["State"]["StartedAt"],
                    "FinishedAt": row["State"]["FinishedAt"], "Pid": row["State"]["Pid"]} for role, row in infra.items()},
                "role_readiness": {role: True for role in infra}, "evidence_ref": "synthetic-only/readiness.json",
                "prewriter_seals": {key: {"passed": True, "evidence_ref": "synthetic-only/" + key}
                                    for key in ["database", "cache", "index"]}}

    def arguments(self, record):
        phase = A.PHASES[A.PHASES.index(record.review()["phase"]) + 1]
        return {"phase": phase, "expected_starting_roles": A.PHASE_STARTS[phase],
                "preservation_gate": self.gate(record) if phase == "preservation-admitted" else None,
                "start_intent": self.intent(record, A.PHASE_STARTS[phase][0]) if phase in A.INFRA_PHASES else None,
                "readiness_gate": self.ready_gate() if phase == "infrastructure-ready" else None}

    def step(self, record, *, oom=True, retain_finished=True):
        phase = A.PHASES[A.PHASES.index(record.review()["phase"]) + 1]
        for role in A.PHASE_STARTS[phase]:
            row = self.actor(self.rows, role)
            second = A.INFRA_ORDER.index(role) if role in A.INFRA_ORDER else 5 if role == "migrator" else 6 + A.START_ORDER.index(role)
            finish = row["State"]["FinishedAt"] if role in A.INFRA_ORDER and retain_finished else S.ZERO_TIME
            row["State"].update(Status="running", Running=True, Pid=42,
                                StartedAt=f"2026-10-12T13:00:{second:02d}.123456789Z", FinishedAt=finish)
            if role in A.INFRA_ORDER:
                row["State"]["Health"] = {"Status": "healthy", "FailingStreak": 0, "Log": []}
            if oom:
                row["HostConfig"]["OomKillDisable"] = None
        if phase == "migrator-completed":
            self.actor(self.rows, "migrator")["State"].update(Status="exited", Running=False, Pid=0,
                FinishedAt="2026-10-12T13:00:05.123456790Z")
        return record.advance(self.rows, **self.arguments(record))

    def through(self, phase):
        record = self.begin()
        while record.review()["phase"] != phase:
            record = self.step(record)
        return record


def changed(rows, role, section, key, value):
    result = copy.deepcopy(rows)
    row = StageFixture.actor(result, role)
    (row if section is None else row[section])[key] = value
    return result


class InfrastructureContractTests(unittest.TestCase):
    def test_same_ids_raw_contracts_and_source_stop_history_retained_before_job(self):
        for retain in [True, False]:
            f = AppFixture()
            initial, record = copy.deepcopy(f.rows), f.begin()
            for role in A.INFRA_ORDER:
                prior = record.review()
                record = f.step(record, retain_finished=retain)
                review = record.review()
                self.assertEqual(review["expected_starting_roles"], [role])
                self.assertNotIn("final_capture", review)
                self.assertIsNone(review["job_history"])
                self.assertIsNone(review["infrastructure_readiness_gate"])
                history = review["infrastructure_history"][role]
                self.assertEqual(history["source_state"], prior["states"][role])
                self.assertEqual(history["started_state"], self.actor(f, role)["State"])
                expected_finish = history["source_state"]["FinishedAt"] if retain else S.ZERO_TIME
                self.assertEqual(history["started_state"]["FinishedAt"], expected_finish)
                self.assertEqual(self.actor(f, role)["Id"], StageFixture.actor(initial, role)["Id"])
                self.assertEqual(self.actor(f, role)["Image"], StageFixture.actor(initial, role)["Image"])
                for app in A.APPS:
                    self.assertEqual(review["states"][app], f.prestart["created_states"][app])
            ready = f.step(record)
            self.assertIsNotNone(ready.review()["infrastructure_readiness_gate"])
            self.assertEqual(ready.review()["started_roles"], list(A.INFRA_ORDER))
            running = f.step(ready)
            self.assertEqual(running.review()["phase"], "migrator-running")
            self.assertFalse(running.review()["permission_to_start"])

    @staticmethod
    def actor(fixture, role):
        return fixture.actor(fixture.rows, role)

    def test_infra_explicit_intent_is_exact_and_wrong_gate_phase_refused(self):
        for role in A.INFRA_ORDER:
            f = AppFixture()
            index = A.PHASES.index(role + "-running")
            record = f.through(A.PHASES[index - 1])
            f.step(record)
            args = f.arguments(record)
            valid = args["start_intent"]
            invalid = [None, {}, True, valid | {"extra": True}]
            for key in valid:
                bad = copy.deepcopy(valid)
                bad.pop(key)
                invalid.extend([bad, valid | {key: "wrong"}])
            invalid.append(valid | {"automatic_retry": 0})
            for intent in invalid:
                with self.subTest(role=role, intent=intent), self.assertRaises(MaintenanceError):
                    record.advance(f.rows, **(args | {"start_intent": intent}))
            for roles in [[], ["migrator"], list(A.INFRA_ORDER), [role, role]]:
                with self.subTest(role=role, roles=roles), self.assertRaises(MaintenanceError):
                    record.advance(f.rows, **(args | {"expected_starting_roles": roles}))
            with self.assertRaises(MaintenanceError):
                record.advance(f.rows, **(args | {"readiness_gate": f.ready_gate()}))

    def test_every_infra_start_requires_real_new_history_pid_zero_retries_and_same_statics(self):
        changes = [("StartedAt", ""), ("StartedAt", S.ZERO_TIME),
                   ("StartedAt", "2026-10-12T12:00:00Z"), ("StartedAt", "2026-10-12T12:01:00Z"),
                   ("StartedAt", "2026-10-12T13:00:00-04:00"), ("StartedAt", "2026-02-30T00:00:00Z"),
                   ("FinishedAt", "2026-10-12T12:02:00Z"), ("FinishedAt", True),
                   ("Pid", False), ("Pid", 0), ("Pid", -1), ("Running", 1),
                   ("ExitCode", False), ("ExitCode", 1), ("OOMKilled", True), ("OOMKilled", 0),
                   ("Paused", 0), ("Restarting", True), ("Dead", True), ("Error", "failed")]
        for role in A.INFRA_ORDER:
            f = AppFixture()
            record = f.through(A.PHASES[A.PHASES.index(role + "-running") - 1])
            f.step(record)
            args = f.arguments(record)
            for key, value in changes:
                with self.subTest(role=role, field=key, value=value), self.assertRaises(MaintenanceError):
                    record.advance(changed(f.rows, role, "State", key, value), **args)
            for section, key, value in [(None, "RestartCount", 1), (None, "RestartCount", False),
                    (None, "Id", "f" * 64), (None, "Image", "sha256:" + "f" * 64),
                    ("HostConfig", "OomKillDisable", True), ("HostConfig", "Dns", []),
                    ("Config", "Env", ["CHANGED=true"]), (None, "Mounts", [])]:
                with self.subTest(role=role, field=key), self.assertRaises(MaintenanceError):
                    record.advance(changed(f.rows, role, section, key, value), **args)
            for untouched in set(A.INFRA_ORDER) - set(record.review()["started_roles"]) - {role}:
                bad = changed(f.rows, untouched, "State", "FinishedAt", "2026-10-12T12:02:00Z")
                with self.subTest(untouched=untouched), self.assertRaises(MaintenanceError):
                    record.advance(bad, **args)

    def test_readiness_and_all_prewriter_seals_separate_fresh_exact_and_not_job_history(self):
        f = AppFixture()
        record = f.through(A.INFRA_PHASES[-1])
        valid = f.ready_gate()
        invalid = [None, {}, True, valid | {"kind": "inferred"}, valid | {"observed_at": "2026-10-12T13:00:03Z"},
                   valid | {"observed_at": S.ZERO_TIME}, valid | {"evidence_ref": " "}]
        for key in valid:
            bad = copy.deepcopy(valid)
            bad.pop(key)
            invalid.append(bad)
        for role in A.INFRA_ORDER:
            for value in [False, 1, "ready"]:
                invalid.append(valid | {"role_readiness": valid["role_readiness"] | {role: value}})
            for key in valid["infrastructure"][role]:
                bad = copy.deepcopy(valid)
                bad["infrastructure"][role][key] = "wrong"
                invalid.append(bad)
        for seal in valid["prewriter_seals"]:
            for value in [False, 1, None]:
                bad = copy.deepcopy(valid)
                bad["prewriter_seals"][seal]["passed"] = value
                invalid.append(bad)
            bad = copy.deepcopy(valid)
            bad["prewriter_seals"].pop(seal)
            invalid.append(bad)
        for gate in invalid:
            with self.subTest(gate=gate), self.assertRaises(MaintenanceError):
                record.advance(f.rows, phase="infrastructure-ready", expected_starting_roles=[], readiness_gate=gate)
        with self.assertRaises(MaintenanceError):
            record.advance(f.rows, phase="migrator-running", expected_starting_roles=["migrator"])
        ready = f.step(record)
        f.step(ready)
        bad = changed(f.rows, "migrator", "State", "StartedAt", valid["observed_at"])
        with self.assertRaises(MaintenanceError):
            ready.advance(bad, **f.arguments(ready))
        with self.assertRaises(MaintenanceError):
            ready.advance(f.rows, **(f.arguments(ready) | {"start_intent": {}}))

    def test_only_typed_health_progress_on_running_infra_critical_history_never_changes(self):
        f = AppFixture()
        record = f.through(A.INFRA_PHASES[-1])
        args = f.arguments(record)
        valid = {"Status": "healthy", "FailingStreak": 0, "Log": [{"Start": "2026-10-12T13:00:03.2Z",
                  "End": "2026-10-12T13:00:03.3Z", "ExitCode": 0, "Output": "native probe"}]}
        for role in A.INFRA_ORDER:
            changed_health = changed(f.rows, role, "State", "Health", valid)
            result = record.advance(changed_health, **args)
            self.assertEqual(result.review()["states"][role]["Health"], valid)
            self.assertEqual(result.review()["infrastructure_history"], record.review()["infrastructure_history"])
            invalid = [None, {}, [], {"Status": "healthy"}, valid | {"FailingStreak": True},
                       valid | {"FailingStreak": -1}, valid | {"Status": "unknown"}, valid | {"Log": {}},
                       valid | {"Log": [valid["Log"][0] | {"ExitCode": False}]},
                       valid | {"Log": [valid["Log"][0] | {"End": "2026-10-12T13:00:03.1Z"}]}]
            for value in invalid:
                with self.subTest(role=role, health=value), self.assertRaises(MaintenanceError):
                    record.advance(changed(f.rows, role, "State", "Health", value), **args)
            for key, value in [("StartedAt", "2026-10-12T13:00:04Z"), ("Pid", 99), ("FinishedAt", ""),
                               ("Status", "exited"), ("ExitCode", False), ("extra", True)]:
                with self.subTest(role=role, key=key), self.assertRaises(MaintenanceError):
                    record.advance(changed(f.rows, role, "State", key, value), **args)

    def test_cold_infra_baseline_retries_and_unreal_or_reversed_history_refused(self):
        f = AppFixture()
        for role in A.INFRA_ORDER:
            for section, key, value in [(None, "RestartCount", True), (None, "RestartCount", 1),
                    ("State", "StartedAt", S.ZERO_TIME), ("State", "FinishedAt", ""),
                    ("State", "FinishedAt", "2026-10-12T11:59:59Z")]:
                with self.subTest(role=role, key=key), self.assertRaises(MaintenanceError):
                    A.admit_app_prestart(f.transition, f.prestart, changed(f.rows, role, section, key, value))

    def test_effective_graph_retains_authored_syntax_adds_only_inherited_app_volume(self):
        import root_app_contract_helpers as H
        for inherited in [False, True]:
            f = AppFixture(inherited_app=inherited)
            phase = f.through(A.PHASES[-1]).review()
            final = phase["final_capture"]
            self.assertEqual(phase["effective_source_matches_authored"], not inherited)
            self.assertEqual(phase["persistent_source_contract_required"], inherited)
            review = f.transition.review()
            source = H.effective_declaration(review)
            observed = R.capture_contracts(f.rows, source, f.images, config_files=final["config_files"],
                                           role_config_files=final["role_config_files"])
            self.assertEqual(final, observed)
            for role in R.ROLES:
                authored = review["declared"]["services"][role]
                effective = source["services"][role]
                self.assertEqual({k: v for k, v in authored.items() if k != "volumes"},
                                 {k: v for k, v in effective.items() if k != "volumes"})
                for mount in authored["volumes"]:
                    actual = next(m for m in effective["volumes"] if m["target"] == mount["target"])
                    self.assertEqual(mount, actual)
            if inherited:
                mounts = source["services"]["api"]["volumes"]
                self.assertEqual([m["target"] for m in mounts], ["/data", "/inherited"])
                self.assertEqual(mounts[0]["volume"], {"nocopy": True})
                self.assertEqual(final["contracts"]["api"]["mounts"], f.old["contracts"]["api"]["mounts"])
            else:
                self.assertEqual(source, review["declared"])
                self.assertNotEqual(source, R.scope(review["creation_sources"]))

    def test_authored_secret_graph_uses_shared_authority_without_duplicate_bind(self):
        f = AppFixture(with_secret=True)
        final = f.through(A.PHASES[-1]).review()['final_capture']
        self.assertEqual(final['declared'], f.transition.review()['declared'])
        mounts = final['declared']['services']['api']['volumes']
        self.assertFalse(any(m['target'] == '/run/secrets/owned' for m in mounts))
        self.assertEqual(final['declared']['services']['api']['secrets'], ['owned'])

    def test_cold_unselected_health_exact_and_running_health_can_progress_after_ready_and_job(self):
        f = AppFixture()
        record = f.begin()
        f.step(record)
        # Even a valid probe must not update an unstarted cold role's history.
        bad = changed(f.rows, "plane-mq", "State", "Health", {"Status": "healthy", "FailingStreak": 0, "Log": []})
        with self.assertRaises(MaintenanceError):
            record.advance(bad, **f.arguments(record))
        f = AppFixture()
        record = f.through("infrastructure-ready")
        ready_gate = record.review()["infrastructure_readiness_gate"]
        for role in A.INFRA_ORDER:
            self.actor(f, role)["State"]["Health"] = {"Status": "starting", "FailingStreak": 0, "Log": []}
        running = f.step(record)
        self.assertEqual(running.review()["infrastructure_readiness_gate"], ready_gate)
        for role in A.INFRA_ORDER:
            self.actor(f, role)["State"]["Health"] = {"Status": "healthy", "FailingStreak": 0, "Log": []}
        complete = f.step(running)
        self.assertEqual(complete.review()["phase"], "migrator-completed")
        self.assertEqual(complete.review()["infrastructure_readiness_gate"], ready_gate)
