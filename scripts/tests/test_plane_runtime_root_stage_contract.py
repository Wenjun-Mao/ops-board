"""Reviewed pure Root candidates and pre-start admission, no native operations."""

import copy
import unittest
from unittest import mock

from test_plane_runtime_root_stage_fixtures import ROOT, R, S, StageFixture, native_id
from common import MaintenanceError


class RootStageContractTests(unittest.TestCase):
    def setUp(self):
        self.fixture = StageFixture()

    def test_creation_default_encodings_do_not_erase_raw_host_or_allow_policy_changes(self):
        old = {'Dns': [], 'DnsOptions': [], 'DnsSearch': [], 'OomKillDisable': False}
        new = {key: None for key in old}
        original = copy.deepcopy(new)
        self.assertEqual(S._creation_host(old), S._creation_host(new))
        self.assertEqual(new, original)
        for key, value in [('Dns', ['8.8.8.8']), ('DnsOptions', ['changed']),
                           ('DnsSearch', ['foreign']), ('OomKillDisable', True), ('OomKillDisable', 0)]:
            with self.subTest(key=key, value=value):
                changed = copy.deepcopy(new)
                changed[key] = value
                self.assertNotEqual(R.frozen(S._creation_host(old)), R.frozen(S._creation_host(changed)))

    def test_each_active_stage_keeps_all_untouched_contracts_and_owned_volumes(self):
        for stage in S.STAGES:
            with self.subTest(stage=stage):
                f = StageFixture()
                inputs = f.inputs(stage)
                before = R.frozen(inputs)
                transition = S.plan_stage_transition(**inputs)
                review = transition.review()
                self.assertEqual(R.frozen(inputs), before)
                self.assertEqual(set(review["config"]["services"]), R.ROLES)
                self.assertEqual(review["config"]["volumes"], f.old["config"]["volumes"])
                self.assertEqual(review["config"]["networks"], f.old["config"]["networks"])
                self.assertEqual(review["config"]["secrets"], f.old["config"]["secrets"])
                initial = transition.review_stopped_source(f.containers)
                self.assertFalse(initial["permission_to_start"])
                self.assertEqual(initial["ids"], {role: c["id"] for role, c in f.old["contracts"].items()})
                containers, ids = f.recreate(transition)
                next_record = transition.admit_prestart(containers, recreated_ids=ids)
                self.assertEqual(next_record["kind"], "reviewed-root-prestart")
                self.assertFalse(next_record["permission_to_start"])
                self.assertTrue(next_record["next_root_capture_required"])
                capture = next_record["capture"]
                for role in R.ROLES - set(review["target_services"]):
                    self.assertEqual(capture["contracts"][role], f.old["contracts"][role])
                    self.assertEqual(capture["config"]["services"][role], f.old["config"]["services"][role])
                    self.assertEqual(capture["role_config_files"][role], f.old["role_config_files"][role])
                for role in ids:
                    self.assertEqual(next_record["recreations"][role], {"old_id": f.old["contracts"][role]["id"], "new_id": ids[role]})
                    self.assertEqual(capture["role_config_files"][role], inputs["config_files"])
                self.assertEqual(next_record["archived_migrator"], f.old["contracts"]["migrator"])

    def test_new_app_migrator_never_fabricates_history_or_weakens_root_capture(self):
        f = self.fixture
        transition = S.plan_stage_transition(**f.inputs())
        containers, ids = f.recreate(transition)
        result = transition.admit_prestart(containers, recreated_ids=ids)
        job = result["capture"]["contracts"]["migrator"]
        self.assertNotIn("job_timestamps", job)
        self.assertEqual(result["created_states"]["migrator"]["Status"], "created")
        self.assertEqual(result["created_states"]["migrator"]["StartedAt"], "")
        self.assertEqual(result["archived_migrator"]["job_timestamps"], f.old["contracts"]["migrator"]["job_timestamps"])
        with self.assertRaisesRegex(MaintenanceError, "timestamps"):
            R.contract(f.actor(containers, "migrator"))
        with self.assertRaisesRegex(MaintenanceError, "timestamps"):
            R.capture_contracts(containers, result["capture"]["declared"], f.images,
                config_files=result["capture"]["config_files"], role_config_files=result["capture"]["role_config_files"])

    def test_image_defaults_follow_new_image_explicit_overrides_stay_and_no_host_is_invented(self):
        f = self.fixture
        transition = S.plan_stage_transition(**f.inputs())
        review = transition.review()
        api, web = (review["config"]["services"][r] for r in ["api", "web"])
        self.assertEqual(api["environment"]["IMAGE_VERSION"], "old")
        self.assertEqual(api["environment"]["SECRET_KEY"], "fixture-owned-secret")
        self.assertNotIn("UNSET", api["environment"])
        self.assertEqual(api["command"], ["/code/launch-api.sh"])
        self.assertEqual((api["user"], api["working_dir"]), ("1000", "/app"))
        self.assertEqual(web["environment"]["IMAGE_VERSION"], "new")
        self.assertEqual(web["command"], ["server", "new"])
        self.assertNotIn("hostname", api)
        self.assertNotIn("hostname", web)
        self.assertEqual(review["config"]["networks"], {"default": {"name": "ops-board_default"}})
        backend_ids = {review["target_images"][r]["id"] for r in S.BACKENDS}
        self.assertEqual(len(backend_ids), 1)
        containers, ids = f.recreate(transition)
        result = transition.admit_prestart(containers, recreated_ids=ids)
        self.assertEqual(result["capture"]["config"]["services"]["web"]["hostname"], ids["web"][:12])

    def test_target_anonymous_volume_survives_with_shared_image_volume_default(self):
        f = self.fixture
        transition = S.plan_stage_transition(**f.inputs("5-storage"))
        rows, ids = f.recreate(transition)
        old_mounts = f.old["contracts"]["plane-minio"]["mounts"]
        self.assertEqual(f.actor(rows, "plane-minio")["Config"]["Volumes"], {'/data': {}})
        result = transition.admit_prestart(rows, recreated_ids=ids)
        self.assertEqual(result["capture"]["contracts"]["plane-minio"]["mounts"], old_mounts)
        self.assertEqual(result["capture"]["config"]["volumes"], f.old["config"]["volumes"])

    def test_broker_refreshed_actual_identity_cookie_and_anonymous_origin_are_not_manifest_defaults(self):
        f = self.fixture
        transition = S.plan_stage_transition(**f.inputs("6-rabbit-bridge"))
        review = transition.review()
        broker = review["config"]["services"]["plane-mq"]
        self.assertEqual(broker["hostname"], "refreshed-native")
        self.assertNotEqual(broker["hostname"], f.manifest["observations_not_defaults"]["rabbit_hostname"])
        self.assertEqual(broker["environment"]["RABBITMQ_NODENAME"], "rabbit@refreshed-native")
        self.assertEqual(broker["environment"]["RABBITMQ_ERLANG_COOKIE"], "fixture-cookie-origin")
        rows, ids = f.recreate(transition)
        transition.admit_prestart(rows, recreated_ids=ids)
        for field in ["RABBITMQ_NODENAME", "RABBITMQ_USE_LONGNAME", "RABBITMQ_ERLANG_COOKIE"]:
            bad = copy.deepcopy(rows)
            actual = f.actor(bad, "plane-mq")
            actual["Config"]["Env"] = [entry for entry in actual["Config"]["Env"] if not entry.startswith(field + "=")]
            actual["Config"]["Env"].append(field + "=changed")
            with self.subTest(field=field), self.assertRaises(MaintenanceError):
                transition.admit_prestart(bad, recreated_ids=ids)

    def test_historical_role_creation_paths_survive_current_cumulative_sources(self):
        f = self.fixture
        previous = str(ROOT / "stacks/plane/maintenance/stage3-db.yaml")
        paths = [str(ROOT / "compose.yaml"), previous]
        f.actor(f.containers, "plane-db")["Config"]["Labels"][R.PREFIX + "project.config_files"] = ",".join(paths)
        provenance = {role: paths if role == "plane-db" else [str(ROOT / "compose.yaml")] for role in R.ROLES}
        f.old = R.capture_contracts(f.containers, f.declared, f.images, config_files=paths, role_config_files=provenance)
        transition = S.plan_stage_transition(**f.inputs("3-cache"))
        review = transition.review()
        self.assertEqual(review["role_config_files"]["plane-db"], paths)
        self.assertEqual(review["role_config_files"]["api"], [str(ROOT / "compose.yaml")])
        rows, ids = f.recreate(transition)
        result = transition.admit_prestart(rows, recreated_ids=ids)
        self.assertEqual(result["capture"]["contracts"]["plane-db"], f.old["contracts"]["plane-db"])

    def test_review_and_admission_are_detached_from_inputs_and_caller_mutation(self):
        f = self.fixture
        inputs = f.inputs()
        frozen_images = copy.deepcopy(f.images)
        transition = S.plan_stage_transition(**inputs)
        self.assertNotIn("fixture-owned-secret", repr(transition))
        reviewed = transition.review()
        reviewed["config"]["services"]["api"]["environment"]["SECRET_KEY"] = "tampered"
        inputs["approved_images"]["api"] = "tampered"
        inputs["images"].clear()
        self.assertEqual(transition.review()["config"]["services"]["api"]["environment"]["SECRET_KEY"], "fixture-owned-secret")
        # Recreate from the frozen reviewed metadata, not the mutated caller dictionary.
        f.images = frozen_images
        rows, ids = f.recreate(transition)
        before = R.frozen(rows)
        result = transition.admit_prestart(rows, recreated_ids=ids)
        result["archived_migrator"].clear()
        self.assertEqual(R.frozen(rows), before)
        self.assertIn("job_timestamps", transition.review()["archived_migrator"])

    def test_created_zero_timestamps_are_creation_not_job_history(self):
        f = self.fixture
        transition = S.plan_stage_transition(**f.inputs())
        rows, ids = f.recreate(transition)
        for role in ids:
            f.actor(rows, role)["State"].update(StartedAt=S.ZERO_TIME, FinishedAt=S.ZERO_TIME)
        result = transition.admit_prestart(rows, recreated_ids=ids)
        self.assertNotIn("job_timestamps", result["capture"]["contracts"]["migrator"])
        self.assertEqual(result["archived_migrator"], f.old["contracts"]["migrator"])

    def test_no_native_or_source_resolver_invocation_in_the_pure_contract(self):
        f = self.fixture
        inputs = f.inputs()
        with mock.patch.object(R, "run", side_effect=AssertionError("native runner forbidden")), \
             mock.patch.object(R, "docker_json", side_effect=AssertionError("Docker forbidden")), \
             mock.patch.object(R.Deployment, "resolve_config", side_effect=AssertionError("resolver forbidden")):
            transition = S.plan_stage_transition(**inputs)
            transition.review_stopped_source(f.containers)
            rows, ids = f.recreate(transition)
            transition.admit_prestart(rows, recreated_ids=ids)


if __name__ == "__main__":
    unittest.main()
