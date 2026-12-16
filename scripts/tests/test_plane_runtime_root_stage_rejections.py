"""Mutation guards for the pure Root pre-start contract, never native runners."""

import copy
import unittest

from test_plane_runtime_root_stage_fixtures import ROOT, R, S, StageFixture, native_id
from common import MaintenanceError


class RootStageRejectionTests(unittest.TestCase):
    def setUp(self):
        self.f = StageFixture()
        self.inputs = self.f.inputs()
        self.transition = S.plan_stage_transition(**self.inputs)
        self.rows, self.ids = self.f.recreate(self.transition)

    def refused_plan(self, mutate):
        inputs = copy.deepcopy(self.inputs)
        mutate(inputs)
        with self.assertRaises(MaintenanceError):
            S.plan_stage_transition(**inputs)

    def refused_actual(self, mutate, role="api"):
        rows = copy.deepcopy(self.rows)
        mutate(self.f.actor(rows, role))
        with self.assertRaises(MaintenanceError):
            self.transition.admit_prestart(rows, recreated_ids=self.ids)

    def test_target_set_must_be_exact_and_never_runtime_inferred(self):
        for targets in [[], ["api"], sorted(R.ROLES), ["api", "homepage"], self.inputs["target_services"] + ["api"], "api"]:
            with self.subTest(targets=targets):
                self.refused_plan(lambda x: x.update(target_services=targets))
        for stage in ["6-rabbit-final", "missing", "4-app,5-storage", None]:
            with self.subTest(stage=stage):
                self.refused_plan(lambda x: x.update(stage_id=stage))

    def test_manifest_schema_active_and_deferred_contracts_are_frozen(self):
        self.refused_plan(lambda x: x["manifest"].update(schema_version=True))
        self.refused_plan(lambda x: x["manifest"].update(schema_version=1))
        self.refused_plan(lambda x: x["manifest"]["stages"].pop())
        self.refused_plan(lambda x: x["manifest"]["stages"].append(x["manifest"]["deferred_stages"][0]))
        self.refused_plan(lambda x: x["manifest"]["stages"][-1].update(versions={"PLANE_RABBITMQ_TARGET_VERSION": "4.3.6-management-alpine"}))
        self.refused_plan(lambda x: x["manifest"]["stages"][2]["services"].remove("migrator"))
        self.refused_plan(lambda x: x["manifest"]["deferred_stages"].clear())
        self.refused_plan(lambda x: x["manifest"].update(project="foreign"))

    def test_partial_mixed_wrong_or_implicit_backend_image_inputs_are_refused(self):
        for role in ["api", "web", "migrator"]:
            with self.subTest(role=role):
                self.refused_plan(lambda x: x["candidate_declared"]["services"][role].update(image="wrong:image"))
                self.refused_plan(lambda x: x["approved_images"].update({role: "wrong:image"}))
        self.refused_plan(lambda x: x.update(approved_backend=None))
        self.refused_plan(lambda x: x["approved_images"].pop("migrator"))
        self.refused_plan(lambda x: x["approved_images"].update(homepage="foreign:image"))
        f = StageFixture()
        inputs = f.inputs("6-rabbit-bridge")
        inputs["candidate_declared"]["services"]["plane-mq"]["image"] = "rabbitmq:4.3.6-management-alpine"
        inputs["approved_images"]["plane-mq"] = "rabbitmq:4.3.6-management-alpine"
        with self.assertRaises(MaintenanceError):
            S.plan_stage_transition(**inputs)

    def test_foreign_candidate_scope_resources_and_unselected_changes_are_refused(self):
        self.refused_plan(lambda x: x["candidate_declared"].update(name="foreign"))
        self.refused_plan(lambda x: x["candidate_declared"]["services"].update(homepage={"image": "foreign:1"}))
        self.refused_plan(lambda x: x["candidate_declared"]["volumes"].update(foreign={"name": "foreign"}))
        self.refused_plan(lambda x: x["candidate_declared"]["services"]["plane-db"].update(command=["changed"]))
        self.refused_plan(lambda x: x["candidate_declared"]["networks"]["default"].update(name="ops-board_plane"))
        self.refused_plan(lambda x: x["candidate_declared"]["secrets"]["owned"].update(file="/changed-secret"))
        for field, value in [("ports", [{"target": 80, "published": "9999"}]), ("privileged", True),
                             ("security_opt", ["seccomp=unconfined"]), ("entrypoint", ["bypass"]),
                             ("deploy", {"replicas": 2})]:
            with self.subTest(field=field):
                self.refused_plan(lambda x: x["candidate_declared"]["services"]["api"].update({field: value}))

    def test_candidate_mount_and_secret_deltas_are_not_tolerated(self):
        self.refused_plan(lambda x: x["candidate_declared"]["services"]["api"]["volumes"].clear())
        self.refused_plan(lambda x: x["candidate_declared"]["services"]["api"]["volumes"][0].update(source="worker-data"))
        self.refused_plan(lambda x: x["candidate_declared"]["services"]["api"].update(secrets=[]))
        self.refused_plan(lambda x: x["candidate_declared"]["services"]["api"]["environment"].update(SECRET_KEY="rotated"))
        self.refused_plan(lambda x: x["candidate_declared"]["services"]["api"]["environment"].pop("DATABASE_URL"))
        self.refused_plan(lambda x: x["candidate_declared"]["services"]["api"].update(healthcheck={"test": ["CMD", "bypass"]}))

    def test_old_capture_consistency_native_ids_and_historical_job_are_checked(self):
        self.refused_plan(lambda x: x["old_capture"]["contracts"]["api"].update(id="short"))
        self.refused_plan(lambda x: x["old_capture"]["contracts"].pop("migrator"))
        self.refused_plan(lambda x: x["old_capture"]["config"]["services"]["api"]["environment"].update(SECRET_KEY="changed"))
        self.refused_plan(lambda x: x["old_capture"]["contracts"]["migrator"]["job_timestamps"].update(StartedAt=""))

    def test_unknown_missing_inconsistent_or_wrong_platform_image_metadata_is_refused(self):
        target = self.inputs["approved_images"]["api"]
        target_id = self.inputs["images"][target]["Id"]
        self.refused_plan(lambda x: x["images"].pop(target))
        self.refused_plan(lambda x: x["images"].pop(target_id))
        self.refused_plan(lambda x: x["images"][target].update(Id="sha256:unknown"))
        for ref in [target, target_id]:
            for field, value in [("Os", "windows"), ("Architecture", "arm64")]:
                with self.subTest(ref=ref, field=field):
                    def change(x):
                        x["images"][ref] = copy.deepcopy(x["images"][ref])
                        x["images"][ref][field] = value
                    self.refused_plan(change)
        def divergent(x):
            x["images"][target_id] = copy.deepcopy(x["images"][target_id])
            x["images"][target_id]["Config"]["Cmd"] = ["different"]
        self.refused_plan(divergent)
        self.refused_plan(lambda x: x["images"][target]["Config"]["Env"].append("AWS_SESSION_TOKEN=injected"))

    def test_paths_must_append_exact_approved_root_first_source(self):
        for paths in [[str(ROOT / "stacks/plane/maintenance/stage4-app.yaml")],
                      [str(ROOT / "compose.yaml")], [str(ROOT / "compose.yaml"), "/foreign/stage4-app.yaml"],
                      [str(ROOT / "compose.yaml"), str(ROOT / "compose.yaml")],
                      [str(ROOT / "compose.yaml"), str(ROOT / "stacks/plane/maintenance/stage5-storage.yaml")]]:
            with self.subTest(paths=paths):
                self.refused_plan(lambda x: x.update(config_files=paths))

    def test_unexpected_same_old_duplicate_or_unselected_recreation_ids_are_refused(self):
        for ids in [{}, dict(self.ids, api=self.f.old["contracts"]["api"]["id"]),
                    dict(self.ids, api=self.f.old["contracts"]["plane-db"]["id"]),
                    dict(self.ids, api="short"), dict(self.ids, api=self.ids["web"]),
                    dict(self.ids, **{"plane-db": native_id("unselected-new")}),
                    dict(self.ids, api=native_id("not-in-readback"))]:
            with self.subTest(ids=ids), self.assertRaises(MaintenanceError):
                self.transition.admit_prestart(self.rows, recreated_ids=ids)
        self.refused_actual(lambda a: a.update(Id=self.f.old["contracts"]["api"]["id"]))
        self.refused_actual(lambda a: a.update(Id=native_id("unknown")))
        self.refused_actual(lambda a: a.update(Id=native_id("outside-change")), role="plane-db")

    def test_foreign_missing_duplicate_or_extra_native_roles_are_refused(self):
        for role in ["homepage", "unknown"]:
            self.refused_actual(lambda a: a["Config"]["Labels"].update({R.PREFIX + "service": role}))
        for rows in [self.rows[:-1], self.rows + [copy.deepcopy(self.rows[0])]]:
            with self.assertRaises(MaintenanceError):
                self.transition.admit_prestart(rows, recreated_ids=self.ids)
        self.refused_actual(lambda a: a["Config"]["Labels"].update({R.PREFIX + "project": "foreign"}))
        self.refused_actual(lambda a: a.update(Name="/wrong-container-name"))

    def test_new_target_labels_are_explicit_and_exact_not_defaulted(self):
        for suffix, value in [("project.working_dir", "/foreign"), ("project.config_files", str(ROOT / "compose.yaml")),
                              ("oneoff", "True"), ("oneoff", False), ("container-number", "2"),
                              ("container-number", 1), ("config-hash", "not-native"), ("image", "sha256:" + "e" * 64)]:
            with self.subTest(suffix=suffix, value=value):
                self.refused_actual(lambda a: a["Config"]["Labels"].update({R.PREFIX + suffix: value}))
        for suffix, value in [('version', 'unreviewed'), ('project.environment_file', '/foreign.env'),
                              ('replace', 'foreign-predecessor')]:
            self.refused_actual(lambda a: a['Config']['Labels'].update({R.PREFIX + suffix: value}))
        for suffix in ["project.working_dir", "project.config_files", "oneoff", "container-number", "config-hash", "image"]:
            with self.subTest(missing=suffix):
                self.refused_actual(lambda a: a["Config"]["Labels"].pop(R.PREFIX + suffix))
        self.refused_actual(lambda a: a["Config"]["Labels"].update(unreviewed="value"))

    def test_actual_native_config_env_mount_ports_and_security_cannot_drift(self):
        for key, value in [("Cmd", ["wrong"]), ("Entrypoint", ["bypass"]), ("User", "root"), ("WorkingDir", "/wrong"),
                           ("ExposedPorts", {"9999/tcp": {}}), ("OpenStdin", True), ("Image", "wrong:request")]:
            with self.subTest(key=key):
                self.refused_actual(lambda a: a["Config"].update({key: value}))
        self.refused_actual(lambda a: a.update(Image="sha256:" + "f" * 64))
        self.refused_actual(lambda a: a["Config"]["Env"].append("SECRET_KEY=duplicate"))
        self.refused_actual(lambda a: a["Config"]["Env"].append("INJECTED=value"))
        self.refused_actual(lambda a: a["Config"]["Env"].append("UNSET=reintroduced"))
        self.refused_actual(lambda a: a["Mounts"][0].update(Name="replacement-volume"))
        self.refused_actual(lambda a: a["Mounts"][-1].update(Source="/replacement-secret"))
        self.refused_actual(lambda a: a["Mounts"][-1].update(RW=True))
        self.refused_actual(lambda a: a["HostConfig"].update(PortBindings={"80/tcp": [{"HostIp": "", "HostPort": "9999"}]}), role="proxy")
        self.refused_actual(lambda a: a["NetworkSettings"].update(Networks={"ops-board_plane": {}}))
        for field, value in [("Privileged", True), ("ReadonlyRootfs", True), ("CapAdd", ["SYS_ADMIN"]),
                             ("SecurityOpt", ["seccomp=unconfined"]), ("PidMode", "host"), ("AutoRemove", True),
                             ("DeviceRequests", [{"Capabilities": [["gpu"]]}]), ("NetworkMode", "host")]:
            with self.subTest(field=field):
                self.refused_actual(lambda a: a["HostConfig"].update({field: value}))
        self.refused_actual(lambda a: a["HostConfig"].update(Privileged=0))
        self.refused_actual(lambda a: a["HostConfig"]["RestartPolicy"].update(MaximumRetryCount=False))
        self.refused_actual(lambda a: a["HostConfig"]["RestartPolicy"].update(Unreviewed=True))

    def test_untouched_configs_creation_labels_and_migrator_timestamps_are_exact(self):
        f = StageFixture()
        transition = S.plan_stage_transition(**f.inputs("3-db"))
        rows, ids = f.recreate(transition)
        for role, section, key, value in [("migrator", "State", "StartedAt", "changed"),
            ("migrator", "State", "FinishedAt", "changed"), ("api", "Config", "Cmd", ["changed"]),
            ("plane-redis", "HostConfig", "AutoRemove", True)]:
            with self.subTest(role=role, key=key):
                bad = copy.deepcopy(rows)
                f.actor(bad, role)[section][key] = value
                with self.assertRaises(MaintenanceError):
                    transition.admit_prestart(bad, recreated_ids=ids)
        bad = copy.deepcopy(rows)
        f.actor(bad, "api")["Config"]["Labels"][R.PREFIX + "project.config_files"] = ",".join(transition.review()["config_files"])
        with self.assertRaises(MaintenanceError):
            transition.admit_prestart(bad, recreated_ids=ids)

    def test_recreated_targets_are_typed_created_and_cannot_be_running_or_completed_jobs(self):
        for field, value in [("Status", "running"), ("Status", "exited"), ("Running", True), ("Running", 0),
                             ("Paused", True), ("Restarting", True), ("Dead", True), ("OOMKilled", True),
                             ("ExitCode", False), ("ExitCode", "0"), ("ExitCode", 1), ("Pid", False), ("Pid", 1),
                             ("Error", "creation failure"), ("StartedAt", "2026-10-12T13:00:00Z"),
                             ("FinishedAt", "2026-10-12T13:00:01Z"), ("StartedAt", None)]:
            for role in ["api", "migrator"]:
                with self.subTest(field=field, value=value, role=role):
                    self.refused_actual(lambda a: a["State"].update({field: value}), role=role)
        self.refused_actual(lambda a: a.update(RestartCount=False))
        self.refused_actual(lambda a: a.update(RestartCount=1))
        self.refused_actual(lambda a: a["State"].update(Status="created"), role="plane-db")

    def test_initial_source_accepts_only_clean_stopped_old_id_contracts_ignoring_stale_health(self):
        self.transition.review_stopped_source(self.f.containers)
        for field, value in [("Running", True), ("ExitCode", False), ("ExitCode", 1), ("OOMKilled", True), ("Status", "created")]:
            bad = copy.deepcopy(self.f.containers)
            self.f.actor(bad)["State"][field] = value
            with self.subTest(field=field), self.assertRaises(MaintenanceError):
                self.transition.review_stopped_source(bad)
        bad = copy.deepcopy(self.f.containers)
        self.f.actor(bad).update(Id=native_id("unreviewed-new"))
        with self.assertRaises(MaintenanceError):
            self.transition.review_stopped_source(bad)

    def test_app_migrator_profile_and_retry_contract_cannot_be_silently_bypassed(self):
        self.refused_plan(lambda x: x["candidate_declared"]["services"]["migrator"].update(profiles=[]))
        self.refused_plan(lambda x: x["candidate_declared"]["services"]["migrator"].update(restart="always"))
        self.refused_plan(lambda x: x["candidate_declared"]["services"]["migrator"]["deploy"]["restart_policy"].update(condition="on-failure"))


if __name__ == "__main__":
    unittest.main()
