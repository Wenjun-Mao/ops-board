"""Temporary cleanup is explicit, preview-first and cannot touch live resources."""

import copy
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "maintenance"))
import cleanup as C
from common import MaintenanceError


PROJECT = "ops-board-rehearsal-example"
ROOT = "/var/tmp/ops-board-tests"


def fixture():
    def container(name, project, image, volume, network):
        return {
            "Id": name, "Name": "/" + name, "Image": image, "RestartCount": 0,
            "Config": {"Image": image + ":old", "Labels": {
                C.LABEL: project, "com.docker.compose.project.config_files": ROOT + "/compose.yaml"}},
            "State": {"Status": "exited", "Running": False, "StartedAt": "yesterday"},
            "Mounts": [{"Type": "volume", "Name": volume}],
            "NetworkSettings": {"Networks": {network: {"NetworkID": network}}},
        }
    return {
        "containers": [container("test", PROJECT, "retired", "test-data", "test-net"),
                       container("live", "ops-board", "current", "live-data", "live-net")],
        "volumes": [{"Name": "test-data", "Driver": "local", "Labels": {C.LABEL: PROJECT}},
                    {"Name": "live-data", "Driver": "local"}],
        "networks": [{"Id": "test-net", "Name": "test-net", "Labels": {C.LABEL: PROJECT}, "Containers": {}},
                     {"Id": "none-id", "Name": "none", "Containers": {}}],
        "images": [{"Id": "retired", "RepoTags": ["retired:old"]}, {"Id": "current"}],
    }


def plan(data=None, **kwargs):
    return C.plan_cleanup(data or fixture(), [PROJECT], [ROOT], **kwargs)


class CleanupTests(unittest.TestCase):
    def test_mount_order_is_not_drift_but_changed_attributes_are(self):
        data = fixture()
        data["containers"][1]["Mounts"].append({"Type": "bind", "Destination": "/input", "RW": False})
        expected = plan(data)
        current = copy.deepcopy(data)
        mounts = current["containers"][1]["Mounts"]
        mounts.reverse()
        C.check_protected(expected, current)
        mounts[0]["RW"] = True
        with self.assertRaises(MaintenanceError):
            C.check_protected(expected, current)

    def test_exact_scope_and_builtin_network_excluded(self):
        result = plan(remove_images=True)
        self.assertEqual(result["containers"], ["test"])
        self.assertEqual(result["volumes"], ["test-data"])
        self.assertEqual(result["networks"], ["test-net"])
        self.assertEqual(result["images"], [{"id": "retired", "refs": ["retired:old"]}])
        self.assertEqual([c["id"] for c in result["protected"]], ["live"])

    def test_live_empty_missing_and_pattern_projects_refused(self):
        for projects in [[], ["ops-board"], ["ops-board-onboarding"], ["ops-board-rehearsal-*"],
                         ["ops-board-rehearsal-missing"]]:
            with self.subTest(projects=projects), self.assertRaises(MaintenanceError):
                C.plan_cleanup(fixture(), projects, [ROOT])

    def test_running_paused_restarting_and_dead_containers_refused(self):
        for state in [{"Status": "running", "Running": True}, {"Status": "dead"},
                      {"Status": "exited", "Paused": True}, {"Status": "exited", "Restarting": True}]:
            data = fixture()
            data["containers"][0]["State"].update(state)
            with self.subTest(state=state), self.assertRaises(MaintenanceError):
                plan(data)

    def test_created_container_and_mountprobe_allowed(self):
        data = fixture()
        data["containers"][0]["State"]["Status"] = "created"
        self.assertEqual(plan(data)["containers"], ["test"])
        project = "ops-board-mountprobe-example"
        data["containers"][0]["Config"]["Labels"][C.LABEL] = project
        data["volumes"][0]["Labels"][C.LABEL] = project
        data["networks"][0]["Labels"][C.LABEL] = project
        self.assertEqual(C.plan_cleanup(data, [project], [ROOT])["containers"], ["test"])

    def test_missing_outside_relative_or_traversing_provenance_refused(self):
        for source in ["", "/etc/compose.yaml", "compose.yaml", ROOT + "/../compose.yaml",
                       ROOT + "/compose.yaml,/etc/compose.yaml"]:
            data = fixture()
            data["containers"][0]["Config"]["Labels"]["com.docker.compose.project.config_files"] = source
            with self.subTest(source=source), self.assertRaises(MaintenanceError):
                plan(data)

    def test_shared_foreign_and_external_volumes_refused(self):
        for mode in ["shared", "foreign", "external", "missing"]:
            data = fixture()
            if mode == "shared":
                data["containers"][1]["Mounts"][0]["Name"] = "test-data"
            elif mode == "foreign":
                data["volumes"][0]["Labels"][C.LABEL] = "ops-board"
            elif mode == "external":
                data["volumes"][0]["Options"] = {"device": "/live/path", "o": "bind"}
            else:
                data["volumes"] = []
            with self.subTest(mode=mode), self.assertRaises(MaintenanceError):
                plan(data)

    def test_unowned_mount_requires_native_anonymous_volume_evidence(self):
        for name, labels, allowed in [
            ("pre-existing-dataset", {}, False),
            ("pre-existing-dataset", {"com.docker.volume.anonymous": ""}, False),
            ("a" * 64, {}, False),
            ("a" * 64, {"com.docker.volume.anonymous": ""}, True),
        ]:
            with self.subTest(name=name, labels=labels):
                data = fixture()
                data["containers"][0]["Mounts"][0]["Name"] = name
                data["volumes"][0].update(Name=name, Labels=labels)
                if allowed:
                    self.assertEqual(plan(data)["volumes"], [name])
                else:
                    with self.assertRaises(MaintenanceError):
                        plan(data)

    def test_foreign_network_endpoints_refused(self):
        data = fixture()
        data["networks"][0]["Containers"] = {"live": {}}
        with self.assertRaises(MaintenanceError):
            plan(data)

    def test_owned_orphans_are_included_but_unlabelled_or_foreign_are_not(self):
        data = fixture()
        data["volumes"].extend([
            {"Name": "owned-orphan", "Driver": "local", "Labels": {"ops-board.recovery": PROJECT}},
            {"Name": "unknown-orphan", "Driver": "local"},
            {"Name": "foreign-orphan", "Driver": "local", "Labels": {C.LABEL: "ops-board"}},
        ])
        self.assertEqual(plan(data)["volumes"], ["owned-orphan", "test-data"])

    def test_orphan_only_project_requires_explicit_owned_volume_review(self):
        data = fixture()
        data["containers"] = data["containers"][1:]
        with self.assertRaises(MaintenanceError):
            plan(data)
        self.assertEqual(plan(data, orphan_volumes=["test-data"])["containers"], [])
        for name in ["missing", "live-data"]:
            with self.subTest(name=name), self.assertRaises(MaintenanceError):
                plan(data, orphan_volumes=[name])

    def test_orphan_only_selection_never_expands_to_more_volumes_or_networks(self):
        data = fixture()
        data["containers"] = data["containers"][1:]
        data["volumes"].append({"Name": "also-owned", "Driver": "local",
                                "Labels": {"ops-board.recovery": PROJECT}})
        result = plan(data, orphan_volumes=["test-data"])
        self.assertEqual(result["volumes"], ["test-data"])
        self.assertEqual(result["networks"], [])
        both = plan(data, orphan_volumes=["test-data", "also-owned"])
        self.assertEqual(both["volumes"], ["also-owned", "test-data"])

    def test_orphan_only_project_scope_is_separate_from_verified_containers(self):
        data = fixture()
        other = PROJECT + "-other"
        for name in ["reviewed", "not-reviewed"]:
            data["volumes"].append({"Name": name, "Driver": "local", "Labels": {C.LABEL: other}})
        result = C.plan_cleanup(data, [other, PROJECT], [ROOT], orphan_volumes=["reviewed"])
        self.assertEqual(result["volumes"], ["reviewed", "test-data"])
        self.assertEqual(result["networks"], ["test-net"])

    def test_replaced_volume_refused_before_removal(self):
        data = fixture()
        result = plan(data)
        for change in ({"Labels": {C.LABEL: "ops-board"}}, {"CreatedAt": "new"}, {"Driver": "other"}):
            with self.subTest(change=change):
                changed = copy.deepcopy(data)
                changed["volumes"][0].update(change)
                command = unittest.mock.Mock()
                with self.assertRaises(MaintenanceError):
                    C.execute_cleanup(result, lambda: changed, command)
                command.assert_not_called()

    def test_conflicting_ownership_and_consumed_owned_orphans_are_refused(self):
        data = fixture()
        data["volumes"][0]["Labels"]["ops-board.recovery"] = "ops-board"
        with self.assertRaises(MaintenanceError):
            plan(data)
        data = fixture()
        data["volumes"][1]["Labels"] = {"ops-board.recovery": PROJECT}
        with self.assertRaisesRegex(MaintenanceError, "shared"):
            plan(data)

    def test_shared_kept_and_extra_image_tags_not_removed(self):
        for mode in ["shared", "keep", "alias", "rollback"]:
            data = fixture()
            if mode == "shared":
                data["containers"][1]["Image"] = "retired"
            elif mode == "alias":
                data["images"][0]["RepoTags"].append("unrelated:latest")
            elif mode == "rollback":
                data["images"][0]["RepoTags"] = ["rollback:old"]
                data["containers"][0]["Config"]["Image"] = "rollback:old"
            self.assertEqual(plan(data, remove_images=True,
                                  keep_images=["retired"] if mode == "keep" else [])["images"], [])

    def test_preview_is_default(self):
        with patch.object(C, "inventory", return_value=fixture()), patch.object(C, "lock"), \
                patch.object(C, "execute_cleanup") as execute, patch("builtins.print"):
            C.main(["--project", PROJECT, "--artifact-root", ROOT, "--remove-images"])
        execute.assert_not_called()

    def test_id_based_containers_require_explicit_review_of_retired_tag(self):
        data = fixture()
        data["containers"][0]["Config"]["Image"] = "retired"
        self.assertEqual(plan(data, remove_images=True)["images"], [])
        self.assertEqual(len(plan(data, remove_images=True, image_refs=["retired:old"])["images"]), 1)
        with self.assertRaises(MaintenanceError):
            plan(data, remove_images=True, image_refs=["current:latest"])

    def test_execute_removes_only_selected_resources_in_order(self):
        data = fixture()
        result = plan(data, remove_images=True)
        commands = []
        def run(command, **kwargs):
            commands.append(command)
            mapping = {"container": ("containers", "Id"), "volume": ("volumes", "Name"),
                       "network": ("networks", "Id"), "image": ("images", "RepoTags")}
            group, key = mapping[command[1]]
            data[group] = [item for item in data[group] if not (
                any(ref in command[3:] for ref in item.get(key, [])) if key == "RepoTags"
                else item[key] in command[3:])]
        C.execute_cleanup(result, lambda: copy.deepcopy(data), run)
        self.assertEqual(commands, [["docker", "container", "rm", "test"],
                                   ["docker", "volume", "rm", "test-data"],
                                   ["docker", "network", "rm", "test-net"],
                                   ["docker", "image", "rm", "retired:old"]])
        self.assertEqual([c["Id"] for c in data["containers"]], ["live"])

    def test_changed_selected_or_protected_state_refuses_before_deletion(self):
        for index in [0, 1]:
            data = fixture()
            result = plan(data)
            data["containers"][index]["State"]["StartedAt"] = "now"
            command = unittest.mock.Mock()
            with self.assertRaises(MaintenanceError):
                C.execute_cleanup(result, lambda: data, command)
            command.assert_not_called()

    def test_saved_receipt_can_recheck_unchanged_native_state(self):
        result = json.loads(json.dumps(plan()))
        C.check_protected(result, fixture())


if __name__ == "__main__":
    unittest.main()
