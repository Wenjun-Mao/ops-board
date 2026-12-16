"""Inherited image metadata is not a deployment credential or explicit role command."""

import copy
import importlib.util
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/maintenance"))
spec = importlib.util.spec_from_file_location("plane_runtime_config", ROOT / "stacks/plane/maintenance/runtime/configuration.py")
C = importlib.util.module_from_spec(spec)
spec.loader.exec_module(C)
from common import MaintenanceError


def image(identifier, version, command):
    return {"Id": identifier, "Architecture": "amd64", "Os": "linux", "Config": {
        "Env": ["NODE_VERSION=" + version, "PATH=/usr/bin", "KEEP=inherited"],
        "Cmd": command, "Entrypoint": [], "User": "0", "WorkingDir": "/code"}}


class ImageContractTests(unittest.TestCase):
    def setUp(self):
        self.old = image("old", "20", ["node", "old.js"])
        self.new = image("new", "22", ["node", "new.js"])
        self.service = {"image": "old", "environment": {"NODE_VERSION": "20", "PATH": "/usr/bin", "KEEP": "inherited", "SECRET_KEY": "retained"},
                        "command": ["node", "old.js"], "entrypoint": [], "user": "0", "working_dir": "/code"}

    def test_inherited_defaults_follow_target_but_credentials_remain_exact(self):
        result = C.image_contract(self.service, self.old, self.new, {"environment": {"SECRET_KEY": "retained"}})
        self.assertEqual(result["environment"]["NODE_VERSION"], "22")
        self.assertEqual(result["environment"]["SECRET_KEY"], "retained")
        self.assertEqual(result["command"], ["node", "new.js"])
        self.assertEqual(self.service["image"], "old")

    def test_explicit_operator_defaults_and_role_command_are_not_replaced(self):
        original = copy.deepcopy(self.service)
        original["command"] = ["bash", "/code/ops-board/launch-celery.sh", "worker"]
        result = C.image_contract(original, self.old, self.new, {"environment": {"NODE_VERSION": "20"}, "command": original["command"]})
        self.assertEqual(result["environment"]["NODE_VERSION"], "20")
        self.assertEqual(result["command"], original["command"])

    def test_image_cannot_introduce_or_rotate_repository_credentials(self):
        for entry in ["SECRET_KEY=new", "AWS_SECRET_ACCESS_KEY=injected"]:
            candidate = copy.deepcopy(self.new)
            candidate["Config"]["Env"].append(entry)
            if entry.startswith("SECRET_KEY"):
                original = copy.deepcopy(self.service)
                original["environment"].pop("SECRET_KEY")
            else:
                original = self.service
            with self.assertRaisesRegex(MaintenanceError, "credential"):
                C.image_contract(original, self.old, candidate, {})

    def test_explicitly_unset_environment_does_not_gain_an_image_default(self):
        original = copy.deepcopy(self.service)
        original["environment"].pop("KEEP")
        result = C.image_contract(original, self.old, self.new, {"environment": {"KEEP": None}})
        self.assertNotIn("KEEP", result["environment"])

    def test_missing_complete_family_or_wrong_scope_refused(self):
        for project in ["ops-board", "foreign", "ops-board-rehearsal-../escape"]:
            with self.assertRaises(MaintenanceError):
                C.retarget({}, Path("/source"), Path("/target"), project, {}, {}, {}, {})
        with self.assertRaisesRegex(MaintenanceError, "complete"):
            C.retarget({"services": {}, "volumes": {}}, Path("/source"), Path("/target"), "ops-board-rehearsal-p142", {}, {}, {}, {})

    def test_retarget_declares_the_exact_native_compose_network_name(self):
        services = {name: dict(self.service, networks={"recovery": None}) for name in C.GROUPS["plane"]}
        source = {"name": "ops-board-rehearsal-old", "services": services,
                  "volumes": {"v" + str(n): {} for n in range(11)}, "networks": {"recovery": {
                      "name": "old_recovery", "internal": True, "driver_opts": {
                          "com.docker.network.bridge.gateway_mode_ipv4": "isolated",
                          "com.docker.network.bridge.gateway_mode_ipv6": "isolated"}}}}
        project = "ops-board-rehearsal-p142"
        result = C.retarget(source, Path("/source"), Path("/target"), project,
                            {"ipam": {"driver": "default", "config": [{"subnet": "172.16.243.0/24"}]}}, {},
                            {name: {"environment": {}} for name in services}, {"old": self.old})
        self.assertEqual(result["networks"]["recovery"]["name"], project + "_recovery")
        self.assertEqual(source["networks"]["recovery"]["name"], "old_recovery")


if __name__ == "__main__":
    unittest.main()
