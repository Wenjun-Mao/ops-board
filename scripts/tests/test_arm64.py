"""ARM staging contracts; no live Docker Engine, mounts or real credentials."""

import copy
from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/maintenance"))

import arm_config as config
import arm_contract as contract
import arm_images as images
import arm_prepare as prepare
from common import MaintenanceError
from deployment import Deployment, GROUPS

IP = "100.64.0.9"
HOST = "arm-example"
BACKEND = "sha256:" + "4" * 64
MOUNT = Path("/mnt/projects")
STATE = MOUNT / "ops-board-arm64-state"


def backend_module():
    spec = importlib.util.spec_from_file_location("build_backend", ROOT / prepare.PATCH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class NativeImageTests(unittest.TestCase):
    def setUp(self):
        self.patch = backend_module()

    def test_pins_cover_exact_release_roles(self):
        self.assertEqual(len(images.PINS), 16)
        for name, pin in images.PINS.items():
            for field in ("index", "manifest", "id"):
                self.assertRegex(pin[field], "^sha256:[0-9a-f]{64}$")
            self.assertTrue(images.reference(name).endswith("@" + pin["index"]))
        expected = set().union(*GROUPS.values())
        self.assertEqual(expected, images.PINS.keys() - {"plane-backend"} | images.ALIAS.keys() | set(images.BACKENDS))

    def test_engine_selects_native_base_only(self):
        for host in ("arm64", "aarch64"):
            self.assertEqual(self.patch.build_target({"OSType": "linux", "Architecture": host}),
                             ("arm64", images.reference("plane-backend"), images.PINS["plane-backend"]["id"]))
        for host in ("amd64", "x86_64"):
            self.assertEqual(self.patch.build_target({"OSType": "linux", "Architecture": host}),
                             ("amd64", self.patch.BASE, self.patch.BASE_ID))
        self.assertNotEqual(self.patch.BASE_ID, images.PINS["plane-backend"]["id"])
        for system, arch in (("linux", "armv7"), ("windows", "arm64")):
            with self.assertRaises(MaintenanceError):
                self.patch.build_target({"OSType": system, "Architecture": arch})

    def test_exact_provenance_base_layers_and_platform(self):
        name = "plane-backend"
        base = {"Id": images.PINS[name]["id"], "Os": "linux", "Architecture": "arm64",
                "RepoDigests": [images.reference(name)], "RootFS": {"Layers": ["base"]}}
        derived = {**base, "Id": BACKEND, "RootFS": {"Layers": ["base", "patch"]},
                   "Config": {"Labels": {
                       "org.ops-board.upload-contract": "empty-mime-sanitized-txt-v1",
                       "org.ops-board.upstream-release": "v1.4.2",
                       "org.ops-board.upstream-attachment-sha256":
                           "29e9f89fb261d205f3dfdcf53ff09c000b4eb3570844f855b47bb1c330275183"}}}
        images.check_backend(base, derived, BACKEND)
        for delta in ({"Architecture": "amd64"}, {"Id": self.patch.BASE_ID}, {"RepoDigests": []}):
            with self.assertRaises(MaintenanceError):
                images.check_backend(base | delta, derived, BACKEND)
        for delta in ({"Architecture": "amd64"}, {"Id": base["Id"]}, {"Config": {}},
                      {"RootFS": {"Layers": ["other"]}}):
            with self.assertRaises(MaintenanceError):
                images.check_backend(base, derived | delta, BACKEND)

    def test_reuse_requires_current_patch_evidence(self):
        sources = {p: sha256((ROOT / prepare.PATCH).with_name(p).read_bytes()).hexdigest()
                   for p in ("Dockerfile", "apply_patch.py", "check_patch.py", "build_backend.py")}
        result = dict(base=images.reference("plane-backend"), architecture="arm64", sources=sources,
                      passed=True, image_id=BACKEND, base_image_id=images.PINS["plane-backend"]["id"],
                      runtime_config_preserved=True, base_layers_preserved=True, shipped_source_tests_in_build_passed=True)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "result.json"
            path.write_text(json.dumps(result))
            self.assertEqual(config.sealed_backend(ROOT, path.parent), BACKEND)
            for delta in ({"architecture": "amd64"}, {"passed": False}, {"sources": {}},
                          {"shipped_source_tests_in_build_passed": False}):
                path.write_text(json.dumps(result | delta))
                with self.assertRaises(MaintenanceError):
                    config.sealed_backend(ROOT, path.parent)

    def test_corrupt_helper_never_unpacked(self):
        with self.assertRaisesRegex(MaintenanceError, "checksum"):
            config.unpack_helper(b"unexpected")


class ArmConfigurationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.state = self.root.parent / "arm-test-state"
        env = patch.dict(os.environ, {"PATH": os.environ["PATH"], "HOME": os.environ["HOME"],
                                      "DOCKER_HOST": "unix:///dev/null"}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        for path in (".env.example", "compose.yaml", "compose.arm64.yaml", "stacks/plane/plane.env.example",
                     "scripts/smoke-day1.sh", "scripts/init-local-config.sh", "scripts/lib/ops-board.sh",
                     *(f"stacks/{g}/compose.yaml" for g in GROUPS),
                     *(f"stacks/homepage/config/{n}.yaml" for n in ("bookmarks", "settings", "widgets", "services"))):
            p = self.root / path
            p.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / path, p)
        with patch("arm_config.fetch_helper", return_value=b"fixture"):
            config.initialize(self.root, HOST, IP, MOUNT, self.state, BACKEND)
        self.deployment = Deployment(self.root)
        self.settings = self.deployment.arm_settings

    def test_private_no_kuma_password_and_no_reinitialization(self):
        self.assertEqual(self.settings["HOMEPAGE_PORT"], "3002")
        self.assertEqual(self.settings["UPTIME_KUMA_ADMIN_USERNAME"], "")
        self.assertEqual(self.settings["UPTIME_KUMA_NETWORK"], "frontends")
        self.assertFalse((self.root / "secrets/uptime_kuma_admin_password").exists())
        self.assertNotIn("Dummy API", (self.root / config.HOMEPAGE / "services.yaml").read_text())
        for path in [self.root / ".env", self.root / "stacks/plane/plane.env",
                     *(self.root / "secrets").glob("*")]:
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertNotIn("change-me", (self.root / "stacks/plane/plane.env").read_text())
        with self.assertRaises(MaintenanceError):
            config.initialize(self.root, HOST, IP, MOUNT, self.state, BACKEND)
        proc = subprocess.run(["bash", "scripts/init-local-config.sh", "--force"], cwd=self.root, capture_output=True)
        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual(contract.settings(self.root), self.settings)

    def test_legacy_stage_and_shell_overrides_refused(self):
        with self.assertRaises(MaintenanceError):
            Deployment(self.root, "plane", "standalone")
        with self.assertRaises(MaintenanceError):
            Deployment(self.root, "plane", overlays=["stage.yaml"])
        for key in ("OPS_BOARD_TAILNET_IP", "COMPOSE_FILE", "COMPOSE_ENV_FILES", "DOCKER_DEFAULT_PLATFORM",
                    "POSTGRES_PASSWORD", "PLANE_BACKEND_IMAGE"):
            with patch.dict(os.environ, {key: "override"}), self.assertRaises(MaintenanceError):
                Deployment(self.root)

    def test_missing_fallback_guards_block_maintenance(self):
        for path, key in ((".env", "OPS_BOARD_PROXY_REPLICAS"), (".env", "OPS_BOARD_KUMA_RESTORE_ONLY"),
                          ("stacks/plane/plane.env", "OPS_BOARD_PROXY_REPLICAS")):
            p = self.root / path
            original = p.read_text()
            p.write_text(original.replace(key, "REMOVED"))
            with self.subTest(path=path, key=key), self.assertRaises(MaintenanceError):
                Deployment(self.root)
            p.write_text(original)

    def test_ports_respect_specific_interfaces_and_docker_nat(self):
        def check(listener, address, number):
            rules = {"8080/tcp": [{"HostIp": address, "HostPort": str(number)}], "8082/tcp": None}
            with patch("arm_prepare.run", side_effect=[f"LISTEN 0 10 {listener} 0.0.0.0:*", "id", json.dumps(rules)]):
                prepare.check_ports(IP)
        check("*:3000", "127.0.0.1", 8080)
        for bind in ("*:8082", "[::]:4318", "0.0.0.0:3002", "127.0.0.1:3001", IP + "%tailscale0:4317"):
            with self.subTest(listener=bind), self.assertRaisesRegex(MaintenanceError, "conflicts"):
                check(bind, IP, 3000)
        for addr in ("", IP, "0.0.0.0", "::"):
            with self.subTest(host=addr), self.assertRaisesRegex(MaintenanceError, "conflicts"):
                check("*:3000", addr, 13133)

    def test_arm_smoke_is_passive(self):
        output = subprocess.check_output(["bash", "scripts/smoke-day1.sh", "--dry-run"], cwd=self.root, text=True)
        self.assertIn("--arm64 check", output)
        self.assertIn("verify-stack.sh", output)
        for command in ("bootstrap-uptime-kuma.sh", "localhost:3000", "dummy-api", "docker compose up"):
            self.assertNotIn(command, output)

    @unittest.skipUnless(shutil.which("docker"), "Compose config requires the CLI only")
    def test_rendered_contract_and_profiles(self):
        cfg = self.deployment.resolve_config()
        self.assertEqual(len(cfg["services"]), 21)
        self.assertEqual(cfg["services"]["proxy"]["deploy"]["replicas"], 1)
        self.assertEqual(cfg["services"]["init-clickhouse"]["tmpfs"], ["/var/lib/clickhouse:size=4m"])
        self.assertEqual(cfg["services"]["plane-minio"]["tmpfs"], ["/data:size=4m"])
        args = ["docker", "compose", "config", "--format", "json"]
        normal = json.loads(subprocess.check_output(args, cwd=self.root))
        self.assertEqual(set(normal["services"]), cfg["services"].keys() - contract.MIGRATORS
                         - contract.WRITERS - {"uptime-kuma"})
        self.assertNotIn("uptime-kuma-data", normal["volumes"])
        fallback = json.loads(subprocess.check_output(args[:2] + ["-f", "compose.yaml"] + args[2:], cwd=self.root))
        self.assertEqual(fallback["services"]["proxy"]["deploy"]["replicas"], 0)
        self.assertIs(fallback["volumes"]["uptime-kuma-data"]["external"], True)
        for name, service in fallback["services"].items():
            if name != "proxy":
                self.assertTrue(all(p.get("host_ip") == IP for p in service.get("ports", [])))
        for name, delta in (("homepage", {"ports": []}), ("api", {"image": "tag:latest"}),
                            ("worker", {"profiles": []}), ("clickhouse", {"volumes": []}),
                            ("uptime-kuma", {"profiles": []}), ("proxy", {"network_mode": "host"}),
                            ("proxy", {"deploy": {"replicas": 0}}),
                            ("signoz", {"logging": {}}), ("plane-db", {"networks": {"frontends": {}}})):
            changed = copy.deepcopy(cfg)
            changed["services"][name].update(delta)
            with self.subTest(name=name), self.assertRaises(MaintenanceError):
                contract.check_config(self.root, changed, self.settings)

    def test_live_log_port_and_image_mismatch_are_refused(self):
        c = {"Config": {"Labels": {"com.docker.compose.service": "homepage"}},
             "Image": images.PINS["homepage"]["id"],
             "HostConfig": {"LogConfig": {"Type": "json-file", "Config": contract.LOG["options"]},
                            "PortBindings": {"3000/tcp": [{"HostIp": IP, "HostPort": "3002"}]}}}
        contract.check_container(c, self.settings)
        for change in ({"PublishAllPorts": True}, {"PortBindings": {}}, {"NetworkMode": "host"},
                       {"LogConfig": {"Type": "local", "Config": {}}},
                       {"PortBindings": {"3000/tcp": [{"HostIp": "0.0.0.0", "HostPort": "3002"}]}}):
            with patch.dict(c["HostConfig"], change), self.assertRaises(MaintenanceError):
                contract.check_container(c, self.settings)
        with self.assertRaises(MaintenanceError):
            contract.check_container(c | {"Image": BACKEND}, self.settings)
