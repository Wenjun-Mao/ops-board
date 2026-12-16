"""Root admission and native readback fences with structured Docker mocks only."""

import copy
import hashlib
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/maintenance"))
sys.path.insert(0, str(ROOT / "stacks/plane/maintenance/runtime"))
import deployment as D
import root_family as R
import broker_state as B
from common import MaintenanceError

IMAGE = "sha256:" + "a" * 64
OTHER = "sha256:" + "b" * 64


def native_id(role):
    return hashlib.sha256(role.encode()).hexdigest()


class RootFamilyTests(unittest.TestCase):
    def setUp(self):
        self.private = tempfile.TemporaryDirectory()
        self.addCleanup(self.private.cleanup)
        self.image = {"Id": IMAGE, "Os": "linux", "Architecture": "amd64", "Config": {"Env": ["PATH=/bin", "NODE_VERSION=20"],
                     "Cmd": ["server"], "Entrypoint": ["launch"], "User": "", "WorkingDir": "/code",
                     "Volumes": {"/anonymous": {}}}}
        self.declared = {"name": "ops-board", "services": {}, "volumes": {"pgdata": {"name": "plane_pgdata"}},
                         "networks": {"plane": {"name": "ops-board_plane"}}}
        self.containers, self.images = [], {IMAGE: self.image}
        for role in D.GROUPS["plane"]:
            ref = "plane/" + role + ":current"
            service = {"image": ref, "environment": {"SECRET_KEY": "exact"}, "networks": {"plane": None},
                       "restart": "on-failure" if role == "migrator" else "always", "container_name": role,
                       "deploy": {"replicas": 1}}
            container = {"Id": native_id(role), "Name": "/" + role, "Image": IMAGE,
                "Config": {"Image": ref, "Hostname": role + "-host", "Env": self.image["Config"]["Env"] + ["SECRET_KEY=exact"],
                    "Cmd": ["server"], "Entrypoint": ["launch"], "User": "", "WorkingDir": "/code", "Labels": {
                        R.PREFIX + "project": "ops-board", R.PREFIX + "service": role,
                        R.PREFIX + "oneoff": "False", R.PREFIX + "container-number": "1",
                        R.PREFIX + "project.working_dir": str(ROOT),
                        R.PREFIX + "project.config_files": str(ROOT / "compose.yaml")}},
                "HostConfig": {"Runtime": "runc", "Privileged": False, "ReadonlyRootfs": False, "PidMode": "", "Devices": [],
                    "CapAdd": [], "CapDrop": [], "SecurityOpt": [], "RestartPolicy": {
                        "Name": service["restart"], "MaximumRetryCount": 0}, "PortBindings": {}, "NetworkMode": "ops-board_plane"},
                "NetworkSettings": {"Networks": {"ops-board_plane": {"IPAddress": "172.20.0.2"}}},
                "Mounts": [], "RestartCount": 0,
                "State": {"Status": "running", "Running": True, "ExitCode": 0, "OOMKilled": False,
                          "StartedAt": "2026-10-12T12:00:00Z", "FinishedAt": "0001-01-01T00:00:00Z"}}
            if role == "migrator":
                container["State"].update(Status="exited", Running=False, FinishedAt="2026-10-12T12:01:00Z")
            if role == "plane-db":
                service["volumes"] = [{"type": "volume", "source": "pgdata", "target": "/data"}]
                container["Mounts"] = [{"Type": "volume", "Name": "plane_pgdata", "Source": "/volumes/plane_pgdata",
                                         "Destination": "/data", "RW": True}]
            if role == "api":
                service.update(command=["bash", "api"], user="operator", working_dir="/app")
                service["environment"]["NODE_VERSION"] = "20"
                service["volumes"] = [{"type": "bind", "source": "/fixture/" + n, "target": "/" + n, "read_only": True}
                                      for n in ["one", "two"]]
                container["Mounts"] = [{"Type": "bind", "Source": m["source"], "Destination": m["target"], "RW": False}
                                       for m in service["volumes"]]
                container["Config"].update(Cmd=["bash", "api"], User="operator", WorkingDir="/app")
            if role == "proxy":
                service["ports"] = [{"target": 80, "published": "8082", "protocol": "tcp", "mode": "host"}]
                container["HostConfig"]["PortBindings"] = {"80/tcp": [{"HostIp": "", "HostPort": "8082"}]}
            if role == "plane-minio":
                ref = "quay.io/minio/minio@sha256:" + "d" * 64
                service["image"] = ref
                container["Config"]["Image"] = "minio/minio:latest"
                container["Mounts"] = [{"Type": "volume", "Name": "c" * 64, "Source": "/volumes/anonymous",
                                         "Destination": "/anonymous", "RW": True}]
            self.images[ref] = self.image
            self.containers.append(container)
            self.declared["services"][role] = service
        self.outsiders = [{"Id": native_id(name), "Image": IMAGE, "Name": "/" + name, "Mounts": [], "RestartCount": 0,
                          "Config": {"Labels": {R.PREFIX + "project": project, R.PREFIX + "service": role}},
                          "State": {"StartedAt": "before", "Running": running}}
                         for name, project, role, running in [("homepage", "ops-board", "homepage", True),
                            ("old-rehearsal", "ops-board-rehearsal-old", "api", False), ("unmanaged", None, None, True)]]
        self.expected = self.capture()
        self.before = R.outside_snapshot(self.containers + self.outsiders)
        self.deployment = object.__new__(D.Deployment)
        self.deployment.root, self.deployment.stack, self.deployment.context = ROOT, "plane", "root"
        self.deployment.project, self.deployment.services = "ops-board", list(D.GROUPS["plane"])
        self.deployment.overlays, self.deployment.compose_inputs = (), [ROOT / "compose.yaml"]
        self.resolve = self.start(mock.patch.object(self.deployment, "resolve_config", side_effect=lambda: copy.deepcopy(self.declared)))
        self.run = self.start(mock.patch.object(R, "run", side_effect=self.fake_run))
        self.start(mock.patch.object(D, "run", side_effect=self.fake_run))
        self.docker = self.start(mock.patch.object(R, "docker_json", side_effect=self.fake_docker))
        self.start(mock.patch.object(D, "docker_json", side_effect=self.fake_docker))
        self.family = self.construct()

    def start(self, patcher):
        self.addCleanup(patcher.stop)
        return patcher.start()

    def construct(self):
        return R.RootFamily(self.deployment, Path(self.private.name), self.expected, self.before)

    def capture(self, **kwargs):
        return R.capture_contracts(self.containers, self.declared, self.images, **kwargs)

    def actor(self, role="api"):
        return next(c for c in self.containers if c["Config"]["Labels"][R.PREFIX + "service"] == role)

    def fake_run(self, args, **kwargs):
        if args[:3] == ["docker", "ps", "-aq"]:
            return " ".join(c["Id"] for c in self.containers + self.outsiders)
        if args[:2] == ["docker", "exec"]:
            return 'noise\n{"native":true}\n' if "manage.py" in args else "200\n"
        self.fail("Unexpected command: " + repr(args[:3]))

    def fake_docker(self, *args, **kwargs):
        if args[0] == "inspect":
            return copy.deepcopy(self.containers + self.outsiders)
        if args[:2] == ("image", "inspect"):
            return [copy.deepcopy(self.images[args[2]])]
        if args[:2] == ("volume", "inspect"):
            labels = {} if args[2] == "c" * 64 else {R.PREFIX + "project": "ops-board", R.PREFIX + "volume": "pgdata"}
            return [{"Driver": "local", "Options": {}, "Labels": labels}]
        self.fail("Unexpected structured call: " + repr(args[:2]))

    def test_readonly_root_capture_and_full_native_cohort(self):
        original = copy.deepcopy((self.containers, self.declared, self.images))
        self.assertEqual(self.capture(), self.expected)
        self.assertEqual((self.containers, self.declared, self.images), original)
        self.assertEqual(set(self.family.inspect(complete=True)), R.ROLES)
        self.assertEqual(self.expected["role_config_files"], {role: [str(ROOT / "compose.yaml")] for role in R.ROLES})
        config = self.family.config()
        self.assertEqual(config["services"]["plane-minio"]["image"], IMAGE)
        self.assertEqual(config["services"]["plane-mq"]["hostname"], "plane-mq-host")
        self.assertEqual(config["networks"], {"plane": {"name": "ops-board_plane"}})
        self.assertEqual(config["services"]["proxy"]["ports"], self.declared["services"]["proxy"]["ports"])
        self.assertEqual(config["volumes"]["pgdata"]["name"], "plane_pgdata")
        self.assertIn("c" * 64, self.deployment.volumes.values())
        for name in ["compose", "stop", "start", "quiesce", "quiesce_writers", "registry"]:
            self.assertFalse(hasattr(self.family, name))

    def test_native_execution_runtime_must_match_explicit_or_default_declaration(self):
        actual = self.actor("api")
        actual["HostConfig"]["Runtime"] = "runsc"
        with self.assertRaisesRegex(MaintenanceError, "execution runtime"):
            self.capture()
        self.declared["services"]["api"]["runtime"] = "runsc"
        self.capture()
        for invalid in [None, "", False]:
            actual["HostConfig"]["Runtime"] = invalid
            with self.subTest(invalid=invalid), self.assertRaises(MaintenanceError):
                self.capture()

    def test_wrong_deployment_scope_refused_at_construction_and_readback(self):
        for field, value in [("root", Path("/wrong")), ("project", "plane"), ("stack", "ops-board"),
                             ("context", "standalone"), ("services", ["api"]), ("services", list(R.ROLES) + ["api"])]:
            original = getattr(self.deployment, field)
            with self.subTest(field=field):
                setattr(self.deployment, field, value)
                with self.assertRaises(MaintenanceError):
                    self.construct()
                with self.assertRaises(MaintenanceError):
                    self.family.inspect()
                setattr(self.deployment, field, original)

    def test_wrong_project_role_workdir_files_oneoff_and_replica_refused(self):
        labels = self.actor()["Config"]["Labels"]
        for suffix, value in [("project", "foreign"), ("service", "foreign"), ("project.working_dir", "/wrong"),
                              ("project.config_files", str(ROOT / "foreign.yaml")), ("oneoff", "True"),
                              ("container-number", "2")]:
            key, before = R.PREFIX + suffix, labels[R.PREFIX + suffix]
            with self.subTest(suffix=suffix), self.assertRaises(MaintenanceError):
                labels[key] = value
                self.family.inspect()
            labels[key] = before
        duplicate = copy.deepcopy(self.actor())
        duplicate["Id"], duplicate["Name"] = native_id("duplicate"), "/duplicate"
        self.containers.append(duplicate)
        with self.assertRaisesRegex(MaintenanceError, "replica"):
            self.family.inspect()
        self.containers.pop()
        self.containers.remove(self.actor("migrator"))
        with self.assertRaisesRegex(MaintenanceError, "thirteen"):
            self.family.inspect()

    def test_declared_source_and_image_defaults_are_exact_without_overlays(self):
        for role, key, value in [("api", "command", ["other"]), ("web", "command", ["explicit"]),
                                 ("api", "user", "0"), ("api", "working_dir", "/elsewhere"),
                                 ("plane-mq", "hostname", "changed"), ("api", "privileged", True),
                                 ("api", "security_opt", ["no-new-privileges:true"]),
                                 ("api", "restart", "no"), ("api", "deploy", {"replicas": 2})]:
            original = copy.deepcopy(self.declared)
            with self.subTest(key=key), self.assertRaises(MaintenanceError):
                self.declared["services"][role][key] = value
                self.family.inspect()
            self.declared = original
        self.declared["services"]["plane-mq"]["hostname"] = "plane-mq-host"
        with self.assertRaisesRegex(MaintenanceError, "admitted"):
            self.family.inspect()
        self.declared["services"]["plane-mq"].pop("hostname")
        for key in ["SECRET_KEY", "NODE_VERSION"]:
            with self.subTest(key=key), self.assertRaisesRegex(MaintenanceError, "environment"):
                self.declared["services"]["api"]["environment"][key] = "changed"
                self.family.inspect()
            self.declared["services"]["api"]["environment"][key] = "exact" if key == "SECRET_KEY" else "20"
        self.image["Config"]["Env"] = ["PATH=/bin", "NODE_VERSION=22"]
        with self.assertRaisesRegex(MaintenanceError, "environment"):
            self.capture()

    def test_image_tag_digest_same_id_only_and_operator_values_override_defaults(self):
        ref = self.declared["services"]["plane-minio"]["image"]
        self.images[ref] = dict(self.image, Id=OTHER)
        with self.assertRaisesRegex(MaintenanceError, "immutable image"):
            self.capture()
        self.images[ref] = self.image
        del self.images[IMAGE]
        with self.assertRaisesRegex(MaintenanceError, "metadata is missing"):
            self.capture()
        self.images[IMAGE] = self.image
        image = copy.deepcopy(self.image)
        image["Config"].update(Env=["PATH=/bin", "NODE_VERSION=22"], Cmd=["new"], User="image", WorkingDir="/image")
        self.images[IMAGE] = image
        self.images[self.declared["services"]["api"]["image"]] = image
        actual = self.actor()
        R.validate_service(actual, self.declared["services"]["api"], self.declared, image)
        service = copy.deepcopy(self.declared["services"]["web"])
        inherited = copy.deepcopy(self.actor("web"))
        inherited["Config"].update(Env=["PATH=/bin", "NODE_VERSION=22", "SECRET_KEY=exact"], Cmd=["new"], User="image", WorkingDir="/image")
        R.validate_service(inherited, service, self.declared, image)
        service["environment"]["NODE_VERSION"] = "20"
        with self.assertRaisesRegex(MaintenanceError, "environment"):
            R.validate_service(inherited, service, self.declared, image)

    def test_unset_env_and_entrypoint_clear_image_defaults(self):
        service, actual = copy.deepcopy(self.declared["services"]["web"]), copy.deepcopy(self.actor("web"))
        service.update(entrypoint=["operator"], environment={"SECRET_KEY": "exact", "NODE_VERSION": None})
        actual["Config"].update(Entrypoint=["operator"], Cmd=None, Env=["PATH=/bin", "SECRET_KEY=exact"])
        R.validate_service(actual, service, self.declared, self.image)

    def test_frozen_runtime_rejects_each_contract_change_and_never_learns(self):
        original = copy.deepcopy(self.containers)
        changes = [lambda c: c.update(Image=OTHER), lambda c: c["Config"].update(Hostname="changed"),
                   lambda c: c["Config"].update(Cmd=["changed"]), lambda c: c["Config"].update(Entrypoint=["changed"]),
                   lambda c: c["Config"].update(User="changed"), lambda c: c["Config"].update(WorkingDir="changed"),
                   lambda c: c["Config"]["Env"].append("ADDED=yes"), lambda c: c["Mounts"][0].update(Source="/changed"),
                   lambda c: c["Mounts"][0].update(RW=True), lambda c: c["HostConfig"].update(Privileged=True),
                   lambda c: c["HostConfig"].update(MaskedPaths=["/new"]),
                   lambda c: c["NetworkSettings"]["Networks"].update(foreign={}),
                   lambda c: c["HostConfig"]["RestartPolicy"].update(Name="no"),
                   lambda c: c["HostConfig"].update(PortBindings={"80/tcp": [{"HostIp": "", "HostPort": "123"}]})]
        self.images[OTHER] = dict(self.image, Id=OTHER)
        for change in changes:
            with self.subTest(change=changes.index(change)), self.assertRaises(MaintenanceError):
                change(self.actor())
                self.family.inspect()
            self.containers = copy.deepcopy(original)
            self.family.inspect()

    def test_identity_comparison_ignores_env_mount_order_and_owned_dynamic_state(self):
        self.actor()["Config"]["Env"].reverse()
        self.actor()["Mounts"].reverse()
        self.declared["services"]["api"]["volumes"].reverse()
        self.actor()["State"]["StartedAt"] = "later"
        self.actor()["RestartCount"] = 3
        self.actor()["NetworkSettings"]["Networks"]["ops-board_plane"]["IPAddress"] = "172.20.0.9"
        self.family.inspect(complete=True)
        self.actor()["Mounts"].append(copy.deepcopy(self.actor()["Mounts"][0]))
        with self.assertRaisesRegex(MaintenanceError, "duplicated"):
            self.family.inspect()

    def test_reviewed_mixed_creation_provenance_survives_source_promotion_only_explicitly(self):
        root, current, retired = map(str, [ROOT / "compose.yaml", ROOT / "stacks/plane/maintenance/stage6-rabbit.yaml",
                                          ROOT / "stacks/plane/maintenance/stage4-app.yaml"])
        mapping = {role: [root] for role in R.ROLES}
        mapping.update(api=[root, current], worker=[root, retired])
        self.deployment.compose_inputs = [Path(root), Path(current)]
        self.deployment.overlays = (Path(current),)
        for role in ["api", "worker"]:
            self.actor(role)["Config"]["Labels"][R.PREFIX + "project.config_files"] = ",".join(mapping[role])
        with self.assertRaisesRegex(MaintenanceError, "config-file provenance"):
            self.capture(config_files=self.deployment.compose_inputs)
        self.expected = self.capture(config_files=self.deployment.compose_inputs, role_config_files=mapping)
        self.family = self.construct()
        mapping["web"].append(current)
        self.family.inspect(complete=True)
        self.actor("web")["Config"]["Labels"][R.PREFIX + "project.config_files"] = ",".join(mapping["web"])
        with self.assertRaisesRegex(MaintenanceError, "config-file provenance"):
            self.family.inspect()
        self.actor("web")["Config"]["Labels"][R.PREFIX + "project.config_files"] = root
        self.deployment.compose_inputs, self.deployment.overlays = [Path(root)], ()
        with self.assertRaisesRegex(MaintenanceError, "source inputs changed"):
            self.family.inspect()
        self.expected = self.capture(role_config_files=self.expected["role_config_files"])
        self.construct().inspect(complete=True)

    def test_creation_mapping_refuses_missing_foreign_roles_and_invalid_path_lists(self):
        good = self.expected["role_config_files"]
        bad = [{}, {k: v for k, v in good.items() if k != "api"}, good | {"foreign": good["api"]}]
        for paths in [[], None, tuple(good["api"]), ["relative.yaml"], good["api"] * 2,
                      ["/foreign/compose.yaml"], good["api"] + ["/foreign/layer.yaml"],
                      good["api"] + [str(ROOT / "../foreign.yaml")],
                      good["api"] + [str(ROOT) + "/stacks/./layer.yaml"]]:
            bad.append(good | {"api": paths})
        for mapping in bad:
            with self.subTest(mapping=mapping), self.assertRaises(MaintenanceError):
                self.capture(role_config_files=mapping)
            self.expected["role_config_files"] = mapping
            with self.assertRaises(MaintenanceError):
                self.construct()
        self.expected["role_config_files"] = good
        del self.expected["role_config_files"]
        with self.assertRaises(MaintenanceError):
            self.construct()

    def test_symlink_creation_paths_are_refused_even_inside_repo(self):
        link, resolve = ROOT / "reviewed-link.yaml", Path.resolve
        for destination in [ROOT / "compose.yaml", Path("/foreign/layer.yaml")]:
            mapping = self.expected["role_config_files"] | {"api": [str(ROOT / "compose.yaml"), str(link)]}
            with mock.patch.object(Path, "resolve", lambda p: destination if p == link else resolve(p)):
                with self.assertRaisesRegex(MaintenanceError, "symlink"):
                    self.capture(role_config_files=mapping)

    def test_id_replacement_and_migrator_run_history_require_explicit_new_admission(self):
        for role in ["api", "migrator"]:
            actual, old = self.actor(role), self.actor(role)["Id"]
            actual["Id"] = native_id(role + "-replacement")
            with self.assertRaisesRegex(MaintenanceError, "admitted"):
                self.family.inspect()
            R.RootFamily(self.deployment, Path(self.private.name), self.capture(), self.before).inspect(complete=True)
            actual["Id"] = old
        for key in ["StartedAt", "FinishedAt"]:
            state, old = self.actor("migrator")["State"], self.actor("migrator")["State"][key]
            state[key] = "2026-10-12T13:01:00Z"
            with self.assertRaisesRegex(MaintenanceError, "admitted"):
                self.family.inspect()
            del state[key]
            with self.assertRaisesRegex(MaintenanceError, "timestamps are missing"):
                self.capture()
            state[key] = old
        self.actor()["Id"] = "short-id"
        with self.assertRaisesRegex(MaintenanceError, "native 64-hex"):
            self.capture()

    def test_platform_gate_checks_both_reference_and_id_metadata_including_unknown_arch(self):
        original = self.images.copy()
        for reference in [IMAGE, self.declared["services"]["api"]["image"]]:
            for key, value in [("Os", "windows"), ("Os", None), ("Architecture", "arm64"),
                               ("Architecture", "unknown"), ("Architecture", None)]:
                self.images[reference] = dict(self.image, **{key: value})
                with self.subTest(reference=reference, key=key, value=value), self.assertRaisesRegex(MaintenanceError, "linux/amd64"):
                    self.capture()
                self.images = original.copy()
        self.images[IMAGE] = {k: v for k, v in self.image.items() if k != "Architecture"}
        with self.assertRaisesRegex(MaintenanceError, "linux/amd64"):
            self.family.inspect()

    def test_complete_job_guard_is_typed_and_no_inactive_job_is_fabricated(self):
        state = self.actor("migrator")["State"]
        for changes in [{"ExitCode": False}, {"ExitCode": "0"}, {"ExitCode": 0.0}, {"ExitCode": 1},
                        {"OOMKilled": True}, {"OOMKilled": 0}, {"Running": 0}, {"Status": "created"},
                        {"Status": "running", "Running": True}]:
            original = copy.deepcopy(state)
            with self.subTest(changes=changes), self.assertRaises(MaintenanceError):
                state.update(changes)
                self.family.inspect(complete=True)
            state.clear()
            state.update(original)
        state.update(Status="running", Running=True)
        self.family.inspect()
        with self.assertRaises(MaintenanceError):
            self.family.inspect(complete=1)

    def test_stopped_native_state_supported_but_complete_and_bad_states_refused(self):
        state = self.actor()["State"]
        state.update(Status="exited", Running=False, Health={"Status": "unhealthy"})
        self.family.inspect()
        with self.assertRaises(MaintenanceError):
            self.family.inspect(complete=True)
        for changes in [{"ExitCode": False}, {"OOMKilled": True}, {"Status": "created"}]:
            original = copy.deepcopy(state)
            with self.subTest(changes=changes), self.assertRaises(MaintenanceError):
                state.update(changes)
                self.family.inspect()
            state.clear()
            state.update(original)
        for health in ["unhealthy", "starting"]:
            state.update(Status="running", Running=True, Health={"Status": health})
            with self.subTest(running_health=health), self.assertRaises(MaintenanceError):
                self.family.inspect()

    def test_existing_native_broker_guard_reads_real_root_container_identity(self):
        self.assertEqual(B.owned(self.family), (native_id("plane-mq"), "plane-mq-host", "rabbit@plane-mq-host",
                                               False, "2026-10-12T12:00:00Z"))
        self.actor("plane-mq")["State"].update(Status="exited", Running=False)
        with self.assertRaises(MaintenanceError):
            B.owned(self.family)

    def test_outside_preserves_other_root_stacks_stopped_rehearsals_and_all_states(self):
        self.assertEqual(set(self.before), {native_id(name) for name in ["homepage", "old-rehearsal", "unmanaged"]})
        for container in self.outsiders:
            for field, value in [("Id", "changed"), ("Image", OTHER), ("RestartCount", 1)]:
                old = container[field]
                with self.subTest(field=field), self.assertRaisesRegex(MaintenanceError, "Outside"):
                    container[field] = value
                    self.family.inspect()
                container[field] = old
            for field, value in [("StartedAt", "later"), ("Running", not container["State"]["Running"])]:
                old = container["State"][field]
                with self.subTest(field=field), self.assertRaisesRegex(MaintenanceError, "Outside"):
                    container["State"][field] = value
                    self.family.check_outside()
                container["State"][field] = old

    def test_deployment_volume_ownership_and_outside_consumers_remain_authoritative(self):
        self.outsiders[0]["Mounts"] = copy.deepcopy(self.actor("plane-db")["Mounts"])
        with self.assertRaisesRegex(MaintenanceError, "attached outside"):
            self.family.inspect()
        self.outsiders[0]["Mounts"] = []
        self.actor("plane-db")["Mounts"][0]["Name"] = "foreign"
        with self.assertRaisesRegex(MaintenanceError, "mount target-to-source"):
            self.family.inspect()

    def test_constructor_copies_frozen_inputs_and_config_returns_a_copy(self):
        captured = self.capture()
        self.actor()["Config"]["Cmd"].append("not-admitted")
        self.assertEqual(captured["config"]["services"]["api"]["command"], ["bash", "api"])
        self.actor()["Config"]["Cmd"].pop()
        self.expected["contracts"]["api"]["config"]["Hostname"] = "changed"
        self.before.clear()
        self.family.config()["services"]["api"]["image"] = OTHER
        self.family.inspect()
        with self.assertRaises(MaintenanceError):
            R.RootFamily(self.deployment, ROOT / "temp", self.expected, {})

    def test_bad_expected_shape_scope_replica_and_source_mount_refuse(self):
        for expected in [None, {}, {**self.expected, "contracts": {}}, {**self.expected, "config": None}]:
            with self.subTest(expected=type(expected)), self.assertRaises(MaintenanceError):
                R.RootFamily(self.deployment, Path(self.private.name), expected, self.before)
        for change in [lambda: self.declared.update(name="plane"),
                       lambda: self.declared["services"].pop("web"),
                       lambda: self.declared["services"]["api"].update(scale=True),
                       lambda: self.declared["services"]["api"]["volumes"][0].update(read_only=False),
                       lambda: self.declared["services"]["api"]["volumes"][0].update(source="/foreign"),
                       lambda: self.declared["services"]["proxy"]["ports"][0].update(published="8000")]:
            original = copy.deepcopy(self.declared)
            with self.subTest(change=change), self.assertRaises(MaintenanceError):
                change()
                self.capture()
            self.declared = original

    def test_inherited_command_entrypoint_user_workdir_each_require_image_default(self):
        for field, value in [("Cmd", ["other"]), ("Entrypoint", ["other"]), ("User", "other"), ("WorkingDir", "/other")]:
            actual = copy.deepcopy(self.actor("web"))
            actual["Config"][field] = value
            with self.subTest(field=field), self.assertRaises(MaintenanceError):
                R.validate_service(actual, self.declared["services"]["web"], self.declared, self.image)

    def test_wait_api_retries_native_failure_with_guard_and_has_bounded_timeout(self):
        def failure(args, **kwargs):
            if args[:2] == ["docker", "exec"]:
                raise MaintenanceError("native readiness failure")
            return self.fake_run(args, **kwargs)
        self.run.side_effect = failure
        with mock.patch.object(R.time, "monotonic", side_effect=[0, 1, 181]), mock.patch.object(R.time, "sleep") as sleep:
            with self.assertRaisesRegex(MaintenanceError, "readiness failed"):
                self.family.wait_api()
        sleep.assert_called_once_with(2)
        self.run.side_effect = [MaintenanceError("shell failed")]
        # The failed probe still rechecks the full cohort and outside boundary.
        with mock.patch.object(self.family, "inspect", return_value={"api": {"Id": native_id("api")}}) as inspect:
            with self.assertRaisesRegex(MaintenanceError, "shell failed"):
                self.family.shell("print('{}')")
            self.assertEqual(inspect.call_count, 2)

    def test_explicit_new_candidate_only_not_readback_learning(self):
        self.actor()["Config"]["Hostname"] = "reviewed-new-host"
        with self.assertRaisesRegex(MaintenanceError, "admitted"):
            self.family.inspect()
        candidate = self.capture()
        guard = R.RootFamily(self.deployment, Path(self.private.name), candidate, self.before)
        self.assertEqual(guard.inspect()["api"]["Config"]["Hostname"], "reviewed-new-host")

    def test_shell_and_wait_api_guard_before_and_after_only_native_reads(self):
        self.assertEqual(self.family.shell("print('{}')"), {"native": True})
        self.family.wait_api()
        execs = [c.args[0] for c in self.run.call_args_list if c.args[0][:2] == ["docker", "exec"]]
        self.assertEqual(len(execs), 2)
        self.assertTrue(all(c[2] == native_id("api") for c in execs))
        old_run = self.fake_run
        def changed(args, **kwargs):
            if args[:2] == ["docker", "exec"]:
                self.outsiders[0]["RestartCount"] = 1
            return old_run(args, **kwargs)
        self.run.side_effect = changed
        with self.assertRaisesRegex(MaintenanceError, "Outside"):
            self.family.shell("print('{}')")


if __name__ == "__main__":
    unittest.main()
