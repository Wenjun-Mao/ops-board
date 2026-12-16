"""Readback-only Root Plane admission; capture is not approval or a stage selector.

Callers review capture_contracts() and outside_snapshot() before constructing a
RootFamily. A later candidate needs new, explicitly reviewed inputs. No lifecycle
methods or isolated Family inheritance are provided. Returned records are private
and secret-bearing; shell() accepts only caller-reviewed read-only scripts.
Per-role creation files are independent of current source inputs after promotion.
Job timestamps bind observed history; schema-gate proof remains separate.
"""

import copy
import hashlib
import json
from pathlib import Path
import re
import shlex
import time

from common import MaintenanceError, docker_json, outside_repo, run
from credentials import environment_values
from deployment import Deployment, GROUPS
from family import REPO

ROLES = frozenset(GROUPS["plane"])
PREFIX = "com.docker.compose."


def require(condition, message):
    if not condition:
        raise MaintenanceError(message)


def frozen(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def mounts(container):
    result = {}
    for mount in container["Mounts"]:
        target = mount["Destination"]
        require(isinstance(target, str) and target.startswith("/") and target not in result,
                "Invalid or duplicated Root mount target")
        require(type(mount["RW"]) is bool, "Root mount RW must be boolean")
        result[target] = copy.deepcopy(mount)
    return result


def contract(container):
    """Bind actual identity/config and job run history, not live-role status/IPs."""
    require(type(container.get("Id")) is str and re.fullmatch(r"[a-f0-9]{64}", container["Id"]),
            "Root container identity must be a native 64-hex ID")
    config, host = copy.deepcopy(container["Config"]), copy.deepcopy(container["HostConfig"])
    config["Env"] = environment_values(config.get("Env"))
    for key in ["Binds", "CapAdd", "CapDrop", "SecurityOpt", "GroupAdd"]:
        if host.get(key):
            host[key] = sorted(host[key])
    for key in ["Mounts", "Devices", "DeviceRequests"]:
        if host.get(key):
            host[key] = sorted(host[key], key=frozen)
    if host.get("PortBindings"):
        host["PortBindings"] = {k: sorted(v or [], key=frozen) for k, v in host["PortBindings"].items()}
    result = {"id": container["Id"], "image": container["Image"], "config": config, "host": host,
              "mounts": mounts(container), "networks": sorted(container["NetworkSettings"]["Networks"])}
    if (config.get("Labels") or {}).get(PREFIX + "service") == "migrator":
        history = {key: container["State"].get(key) for key in ["StartedAt", "FinishedAt"]}
        require(all(type(value) is str and value for value in history.values()), "Root migrator run timestamps are missing")
        result["job_timestamps"] = history
    return result


def outside_snapshot(containers):
    """Exclude only Root Plane roles, never whole projects or stopped rehearsals."""
    result = {}
    for container in containers:
        labels = container["Config"].get("Labels") or {}
        if labels.get(PREFIX + "project") == "ops-board" and labels.get(PREFIX + "service") in ROLES:
            continue
        require(container["Id"] not in result, "Duplicate outside container identity")
        result[container["Id"]] = {"image": container["Image"], "started": container["State"]["StartedAt"],
            "running": container["State"]["Running"], "restarts": container["RestartCount"],
            "project": labels.get(PREFIX + "project"), "service": labels.get(PREFIX + "service")}
    return result


def scope(config):
    require(config.get("name") == "ops-board" and ROLES <= config.get("services", {}).keys(),
            "Wrong Root project/service scope")
    result = copy.deepcopy(config)
    result["services"] = {name: result["services"][name] for name in sorted(ROLES)}
    for service in result["services"].values():
        replicas = service.get("scale", service.get("deploy", {}).get("replicas", 1))
        require(type(replicas) is int and replicas == 1, "Root requires exactly one replica per role")
        service["environment"] = dict(environment_values(service.get("environment")))
        service["volumes"] = sorted(service.get("volumes", []), key=lambda m: m["target"])
    for section, keys in [("volumes", {m["source"] for s in result["services"].values()
                                     for m in s["volumes"] if m["type"] == "volume"}),
                          ("networks", {n for s in result["services"].values() for n in s.get("networks", {"default": None})}),
                          ("secrets", {x if isinstance(x, str) else x["source"] for s in result["services"].values()
                                      for x in s.get("secrets", [])})]:
        result[section] = {k: v for k, v in result.get(section, {}).items() if k in keys}
    return result


def config_paths(paths):
    require(type(paths) in {list, tuple} and paths, "Root provenance requires a nonempty path list")
    values = []
    for value in paths:
        require(isinstance(value, (str, Path)), "Root provenance paths must be canonical absolute paths")
        text, path = str(value), Path(value)
        try:
            canonical = path.resolve()
        except (OSError, RuntimeError, ValueError):
            raise MaintenanceError("Invalid Root provenance path") from None
        require(path.is_absolute() and text == str(canonical) and canonical.is_relative_to(REPO),
                "Root provenance path is foreign, noncanonical or a symlink")
        values.append(text)
    require(values[0] == str(REPO / "compose.yaml") and len(set(values)) == len(values),
            "Root provenance requires Root compose first and distinct paths")
    return values


def creation_provenance(role_config_files):
    require(type(role_config_files) is dict and set(role_config_files) == ROLES,
            "Root creation provenance requires exactly all thirteen roles")
    require(all(type(paths) is list for paths in role_config_files.values()), "Root role provenance requires path lists")
    return {role: config_paths(role_config_files[role]) for role in sorted(ROLES)}


def owned(containers, role_config_files):
    provenance = creation_provenance(role_config_files)
    values, ids = {}, set()
    for container in containers:
        labels = container["Config"].get("Labels") or {}
        role = labels.get(PREFIX + "service")
        require(labels.get(PREFIX + "project") == "ops-board" and role in ROLES
                and role not in values and container["Id"] not in ids, "Foreign or duplicated Root role")
        require(labels.get(PREFIX + "oneoff", "False").lower() == "false"
                and labels.get(PREFIX + "container-number", "1") == "1", "Root one-off/replica refused")
        require(labels.get(PREFIX + "project.working_dir") == str(REPO), "Wrong Root working-dir provenance")
        require(labels.get(PREFIX + "project.config_files") == ",".join(provenance[role]), "Wrong Root config-file provenance")
        values[role] = container
        ids.add(container["Id"])
    require(set(values) == ROLES, "All thirteen actual Root roles, including migrator, are required")
    return values


def command(value):
    return shlex.split(value) if isinstance(value, str) else (value or [])


def validate_service(actual, service, config, image):
    runtime, defaults, host = actual["Config"], image["Config"], actual["HostConfig"]
    require(host.get("Runtime") == service.get("runtime", "runc"),
            "Root declared execution runtime differs; nondefault runtimes must be explicit")
    expected_env = dict(environment_values(defaults.get("Env")))
    for key, value in environment_values(service.get("environment")).items():
        if value is None:
            expected_env.pop(key, None)
        else:
            expected_env[key] = value
    require(environment_values(runtime.get("Env")) == expected_env, "Root declared/image environment differs")
    for key, field in [("command", "Cmd"), ("entrypoint", "Entrypoint"), ("user", "User"), ("working_dir", "WorkingDir")]:
        value = service.get(key)
        value = defaults.get(field) if value is None else value
        if field in {"Cmd", "Entrypoint"}:
            # Compose clears the image CMD when an operator supplies an entrypoint.
            if field == "Cmd" and service.get("command") is None and service.get("entrypoint") is not None:
                value = []
            require((runtime.get(field) or []) == command(value), "Root declared/image command differs")
        else:
            require((runtime.get(field) or "") == (value or ""), "Root declared/image user/workdir differs")
    if service.get("hostname"):
        require(runtime["Hostname"] == service["hostname"], "Root configured hostname differs")
    for key, field, default in [("privileged", "Privileged", False), ("read_only", "ReadonlyRootfs", False),
                                ("cap_add", "CapAdd", []), ("cap_drop", "CapDrop", []),
                                ("security_opt", "SecurityOpt", []), ("pid", "PidMode", "")]:
        require((host.get(field) or default) == (service.get(key) or default), "Root declared security differs")
    for key, field in [("ipc", "IpcMode"), ("userns_mode", "UsernsMode"), ("group_add", "GroupAdd"),
                       ("sysctls", "Sysctls"), ("init", "Init")]:
        if key in service:
            require(host.get(field) == service[key], "Root declared security differs")
    require(not service.get("devices") and not host.get("Devices"), "Root device passthrough needs separate admission")
    restart = service.get("restart")
    if restart is None:
        restart = {"any": "always", "on-failure": "on-failure", "none": "no"}.get(
            service.get("deploy", {}).get("restart_policy", {}).get("condition"), "no")
    name, _, count = restart.partition(":")
    require(host["RestartPolicy"]["Name"] == name and host["RestartPolicy"].get("MaximumRetryCount", 0) == int(count or 0),
            "Root declared restart policy differs")
    networks = {config["networks"][key].get("name", "ops-board_" + key)
                for key in service.get("networks", {"default": None})}
    require(set(actual["NetworkSettings"]["Networks"]) == networks, "Root declared networks differ")
    ports = {}
    for port in service.get("ports", []):
        require(port.get("published") is not None, "Root requires explicit published ports")
        ports.setdefault(str(port["target"]) + "/" + port.get("protocol", "tcp"), []).append(
            {"HostIp": port.get("host_ip", ""), "HostPort": str(port["published"])})
    require({k: sorted(v, key=frozen) for k, v in ports.items()} ==
            {k: sorted(v or [], key=frozen) for k, v in (host.get("PortBindings") or {}).items()},
            "Root declared published ports differ")
    expected = {}
    for mount in service.get("volumes", []):
        require(mount["target"] not in expected, "Duplicate declared Root mount target")
        source = config["volumes"][mount["source"]]["name"] if mount["type"] == "volume" else mount.get("source")
        expected[mount["target"]] = (mount["type"], source, not mount.get("read_only", False))
    for secret in service.get("secrets", []):
        secret = {"source": secret} if isinstance(secret, str) else secret
        target = secret.get("target", secret["source"])
        expected[target if target.startswith("/") else "/run/secrets/" + target] = (
            "bind", config["secrets"][secret["source"]]["file"], False)
    live = mounts(actual)
    for target, (kind, source, writable) in expected.items():
        mount = live.get(target, {})
        require(mount.get("Type") == kind and mount.get("RW") is writable and
                (mount.get("Name") if kind == "volume" else mount.get("Source")) == source,
                "Root declared mount differs")
    for target in live.keys() - expected.keys():
        mount = live[target]
        require(mount["Type"] == "volume" and target in (defaults.get("Volumes") or {})
                and re.fullmatch(r"[a-f0-9]{64}", mount.get("Name", "")) and mount["RW"] is True,
                "Undeclared Root mount is not an inherited image volume")


def capture_contracts(containers, declared, images, *, config_files=(REPO / "compose.yaml",), role_config_files=None):
    """Pure capture; source refs/IDs index images, role creation paths need review."""
    paths = config_paths(config_files)
    provenance = creation_provenance({role: paths for role in ROLES} if role_config_files is None else role_config_files)
    source = scope(declared)
    values = owned(containers, provenance)
    normalized = copy.deepcopy(source)
    contracts = {}
    for role, actual in values.items():
        service = source["services"][role]
        require(service["image"] in images and actual["Image"] in images, "Root image metadata is missing")
        image, by_id = images[service["image"]], images[actual["Image"]]
        require(re.fullmatch(r"sha256:[a-f0-9]{64}", actual["Image"]) and image["Id"] == by_id["Id"] == actual["Image"]
                and frozen(image["Config"]) == frozen(by_id["Config"]), "Root declared/actual immutable image differs")
        require(all(meta.get("Os") == "linux" and meta.get("Architecture") == "amd64" for meta in [image, by_id]),
                "Root image platform must be linux/amd64 for both reference and ID metadata")
        validate_service(actual, service, source, image)
        contracts[role] = contract(actual)
        target = normalized["services"][role]
        target.update(image=actual["Image"], environment=environment_values(actual["Config"]["Env"]),
                      hostname=actual["Config"]["Hostname"], command=actual["Config"].get("Cmd") or [],
                      entrypoint=actual["Config"].get("Entrypoint") or [], user=actual["Config"].get("User", ""),
                      working_dir=actual["Config"].get("WorkingDir", ""))
        target["volumes"] = []
        for destination, mount in sorted(mounts(actual).items()):
            source_path = mount["Source"]
            if mount["Type"] == "volume":
                source_path = next((k for k, v in normalized["volumes"].items() if v["name"] == mount["Name"]),
                                   "anonymous-" + hashlib.sha256(mount["Name"].encode()).hexdigest()[:16])
                normalized["volumes"].setdefault(source_path, {"name": mount["Name"]})
            target["volumes"].append({"type": mount["Type"], "source": source_path,
                                      "target": destination, "read_only": not mount["RW"]})
    return copy.deepcopy({"declared": source, "config": normalized, "contracts": contracts,
                          "config_files": paths, "role_config_files": provenance})


def clean_exit(state):
    return (state.get("Status") == "exited" and state.get("Running") is False
            and type(state.get("ExitCode")) is int and state["ExitCode"] == 0 and state.get("OOMKilled") is False)


def validate_deployment(deployment):
    require(isinstance(deployment, Deployment) and deployment.root == REPO and deployment.project == "ops-board"
            and deployment.stack == "plane" and deployment.context == "root"
            and len(deployment.services) == len(ROLES) and set(deployment.services) == ROLES, "Wrong Root deployment scope")


class RootFamily:
    def __init__(self, deployment, folder, expected, outside):
        validate_deployment(deployment)
        require(type(expected) is dict and set(expected) == {"declared", "config", "contracts", "config_files", "role_config_files"}
                and type(expected["contracts"]) is dict and set(expected["contracts"]) == ROLES
                and type(expected["config"]) is dict and type(expected["config"].get("services")) is dict
                and set(expected["config"]["services"]) == ROLES and type(outside) is dict,
                "Explicit frozen thirteen-role Root contracts are required")
        config_paths(expected["config_files"])
        creation_provenance(expected["role_config_files"])
        self.root = self.folder = outside_repo(folder, REPO)
        require(not self.folder.exists() or (self.folder.is_dir() and self.folder.stat().st_mode & 0o077 == 0),
                "Root readback folder must be private")
        self.deployment, self.project = deployment, "ops-board"
        self._expected, self._outside = frozen(expected), frozen(outside)

    def config(self):
        return json.loads(self._expected)["config"]

    def reviewed_capture(self):
        """Detached private source contract for explicit checkpoint/transition binding."""
        return json.loads(self._expected)

    def reviewed_outside(self):
        """Detached baseline for explicitly shared Root resources, not new peers."""
        return json.loads(self._outside)

    def check_outside(self):
        ids = run(["docker", "ps", "-aq"]).split()
        actual = outside_snapshot(docker_json("inspect", *ids) if ids else [])
        require(frozen(actual) == self._outside, "Outside container identity/state changed")

    def inspect(self, *, complete=False):
        require(type(complete) is bool, "Root completeness selection must be boolean")
        validate_deployment(self.deployment)
        deployment = self.deployment.inspect(require_all=True)
        expected = json.loads(self._expected)
        require([str(p) for p in deployment.compose_inputs] == expected["config_files"], "Root source inputs changed")
        refs = {deployment.config["services"][n]["image"] for n in ROLES} | {c["Image"] for c in deployment.containers}
        images = {ref: docker_json("image", "inspect", ref)[0] for ref in sorted(refs)}
        actual = capture_contracts(deployment.containers, deployment.config, images, config_files=deployment.compose_inputs,
                                   role_config_files=expected["role_config_files"])
        require(frozen(actual) == self._expected, "Root runtime/source differs from explicitly admitted contracts")
        values = owned(deployment.containers, expected["role_config_files"])
        for role, container in values.items():
            state = container["State"]
            running = state.get("Status") == "running" and state.get("Running") is True and state.get("OOMKilled") is False
            # Docker can retain an unhealthy last probe during a clean shutdown.
            # Readiness is meaningful for running roles, not exited listeners.
            require((running and state.get("Health", {}).get("Status") not in {"starting", "unhealthy"}) or clean_exit(state),
                    "Root role is not in a valid native-read state")
            if complete:
                require(clean_exit(state) if role == "migrator" else running, "Root complete cohort requires a completed job/running services")
        self.check_outside()
        return values

    def shell(self, script):
        values = self.inspect(complete=True)
        try:
            output = run(["docker", "exec", values["api"]["Id"], "python", "manage.py", "shell", "-c", script], timeout=120)
            return json.loads(next(line for line in reversed(output.splitlines()) if line.startswith("{")))
        finally:
            self.inspect(complete=True)

    def wait_api(self):
        deadline = time.monotonic() + 180
        script = "import urllib.request; r=urllib.request.urlopen('http://proxy/api/instances/',timeout=8); assert r.status==200; print(r.status)"
        while time.monotonic() < deadline:
            api = self.inspect(complete=True)["api"]["Id"]
            try:
                ready = run(["docker", "exec", api, "python", "-c", script], timeout=15).strip() == "200"
            except MaintenanceError:
                ready = False
            self.inspect(complete=True)
            if ready:
                return
            time.sleep(2)
        raise MaintenanceError("Bounded Root application API readiness failed")
