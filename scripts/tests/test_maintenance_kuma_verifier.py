"""Boundary and lifecycle tests for the isolated MariaDB verifier."""

from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "maintenance"))
from common import MaintenanceError
import kuma_verifier as V


def container(project, source):
    return {
        "Id": "test-id", "Image": V.IMAGE,
        "Config": {"User": "100:101", "Cmd": [V.BOOT], "Entrypoint": ["/bin/sh", "-ec"],
                   "Labels": {V.cleanup.LABEL: project, "com.docker.compose.service": V.SERVICE,
                              "com.docker.compose.project.config_files": str(source)},
                   "Healthcheck": {"Test": ["NONE"]}},
        "HostConfig": {"NetworkMode": "none", "Tmpfs": {"/tmp": "size=512m"}, "ReadonlyRootfs": True,
                       "CapDrop": ["ALL"], "SecurityOpt": ["no-new-privileges:true"],
                       "RestartPolicy": {"Name": "no"}, "LogConfig": {"Type": "none"},
                       "Memory": 768 * 1024**2, "MemorySwap": 768 * 1024**2},
        "NetworkSettings": {"Networks": {"none": {}}}, "State": {"Status": "created", "Running": False},
        "Mounts": [],
    }


class VerifierTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name).resolve()
        self.suffix = "a" * 20
        self.project = "ops-board-rehearsal-kuma-" + self.suffix
        self.source = self.folder / (".probe-" + self.suffix) / "compose.json"
        self.c = container(self.project, self.source)

    def test_spec_forces_known_local_image_without_kuma_network_ports_or_persistent_storage(self):
        spec = V.spec()["services"][V.SERVICE]
        self.assertEqual(spec["image"], V.IMAGE)
        self.assertEqual(spec["pull_policy"], "never")
        self.assertEqual(spec["network_mode"], "none")
        self.assertFalse({"ports", "volumes", "environment", "env_file", "networks"} & spec.keys())
        self.assertTrue(spec["read_only"] and spec["healthcheck"]["disable"])
        self.assertIn("exec /usr/sbin/mariadbd", V.BOOT)
        self.assertIn("--skip-networking", V.BOOT)
        self.assertIn("--event-scheduler=DISABLED", V.BOOT)
        self.assertNotIn("node ", V.BOOT)

    def test_isolation_checked_before_import(self):
        V.isolated(self.c, self.project, self.source)
        for key, value in (("NetworkMode", "bridge"), ("PortBindings", {"3306/tcp": [{}]}),
                           ("Privileged", True), ("Binds", ["/:/host"]), ("VolumesFrom", ["live"]),
                           ("CapAdd", ["ALL"]), ("ReadonlyRootfs", False), ("SecurityOpt", []),
                           ("RestartPolicy", {"Name": "always"}), ("LogConfig", {"Type": "json-file"}),
                           ("MemorySwap", -1)):
            with self.subTest(key=key), patch.dict(self.c["HostConfig"], {key: value}):
                with self.assertRaises(MaintenanceError):
                    V.isolated(self.c, self.project, self.source)
        with patch.dict(self.c, {"Mounts": [{"Type": "volume", "Name": "live-data"}]}):
            with self.assertRaises(MaintenanceError):
                V.isolated(self.c, self.project, self.source)

    def test_cleanup_never_stops_unowned_or_extra_container(self):
        self.c["State"]["Running"] = True
        for ids, name in ((["test-id", "other"], self.project), (["test-id"], "another-project")):
            with patch.object(V, "containers", return_value=ids), patch.object(V, "run") as run, \
                 patch.object(V, "docker_json", return_value=[self.c]):
                with self.assertRaises(MaintenanceError):
                    V.finish(name, self.source)
                run.assert_not_called()

    def test_preview_must_match_one_verifier_and_no_other_resources(self):
        for key in ("volumes", "images", "networks", "containers"):
            plan = {"containers": ["test-id"], "volumes": [], "images": [], "networks": []}
            plan[key] = ["unexpected"]
            with patch.object(V, "containers", return_value=["test-id"]), \
                 patch.object(V, "docker_json", return_value=[self.c]), patch.object(V.cleanup, "inventory"), \
                 patch.object(V.cleanup, "plan_cleanup", return_value=plan), \
                 patch.object(V.cleanup, "execute_cleanup") as execute:
                with self.assertRaises(MaintenanceError):
                    V.finish(self.project, self.source)
                execute.assert_not_called()

    def test_preview_precedes_remove_even_after_restore_failure(self):
        self.c["State"]["Running"] = True
        sequence = []
        def run(cmd, **kwargs):
            sequence.append(cmd)
        def preview(data, projects, roots):
            sequence.append("preview")
            self.assertEqual(projects, [self.project])
            self.assertEqual(roots, [self.source.parent])
            return {"containers": ["test-id"], "volumes": [], "networks": [], "images": []}
        with patch.object(V, "containers", side_effect=[["test-id"], []]), \
             patch.object(V, "docker_json", return_value=[self.c]), patch.object(V.cleanup, "inventory"), \
             patch.object(V.cleanup, "plan_cleanup", side_effect=preview), patch.object(V, "run", side_effect=run), \
             patch.object(V.cleanup, "execute_cleanup", side_effect=lambda plan: sequence.append("removed")), \
             patch("builtins.print"):
            V.finish(self.project, self.source)
        self.assertEqual(sequence, [["docker", "stop", "--time", "20", "test-id"], "preview", "removed"])

    def test_cleanup_failure_retains_exact_project_and_config_for_review(self):
        with patch.object(V.secrets, "token_hex", return_value=self.suffix), \
             patch.object(V, "containers", side_effect=[[], ["test-id"]]), patch.object(V, "run"), \
             patch.object(V, "docker_json", return_value=[self.c]), patch.object(V, "wait_ready"), \
             patch.object(V, "finish", side_effect=MaintenanceError("failed")), patch("builtins.print"):
            with self.assertRaisesRegex(MaintenanceError, self.project):
                with V.verifier(self.folder, 90) as db:
                    self.assertTrue(db.isolated)
                    raise MaintenanceError("import failed")
        self.assertTrue(self.source.is_file())

    def test_reject_remote_daemon(self):
        with patch.dict(V.os.environ, {"DOCKER_HOST": "ssh://other-host"}, clear=True), \
             patch.object(V, "docker_json", return_value={"Name": V.socket.gethostname()}) as docker:
            with self.assertRaises(MaintenanceError):
                V.preflight()
            docker.assert_called_once_with("info")

    def test_arm_target_inspects_native_id_digest_and_architecture_not_manifest(self):
        engine = {"Name": V.socket.gethostname(), "OSType": "linux", "Architecture": "aarch64"}
        image = {"Id": V.ARM_IMAGE, "Config": {}, "Architecture": "arm64", "Os": "linux",
                 "RepoDigests": [V.DIGEST]}
        with patch.dict(V.os.environ, {"DOCKER_HOST": "unix:///var/run/docker.sock"}, clear=True), \
             patch.object(V.platform, "machine", return_value="aarch64"), patch.object(V, "IMAGE", V.ARM_IMAGE), \
             patch.object(Path, "read_text", return_value="MemAvailable: 4000000 kB"):
            with patch.object(V, "docker_json", side_effect=[engine, [image]]) as calls:
                V.preflight()
                calls.assert_called_with("image", "inspect", V.ARM_IMAGE)
                self.assertEqual(V.spec()["services"][V.SERVICE]["image"], V.ARM_IMAGE)
            for change in ({"Id": V.AMD_IMAGE}, {"Architecture": "amd64"}, {"RepoDigests": []}):
                with patch.object(V, "docker_json", side_effect=[engine, [image | change]]), \
                     self.assertRaises(MaintenanceError):
                    V.preflight()
