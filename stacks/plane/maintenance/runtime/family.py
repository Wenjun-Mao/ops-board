"""Exact ownership and lifecycle fences for one registered isolated Plane family."""

import json
from pathlib import Path
import re
import time

from common import MaintenanceError, docker_json, outside_repo, run, write_json
from credentials import environment_values
from deployment import GROUPS
from backup import wait_stopped

REPO = Path(__file__).resolve().parents[4]
CORE = set(GROUPS["plane"]) - {"migrator"}
INFRA = ["plane-db", "plane-redis", "plane-minio", "plane-mq"]
INTERACTIVE = ["api", "web", "space", "admin", "live", "proxy"]


def load(path):
    return json.loads(Path(path).read_text())


def selected(project):
    ids = run(["docker", "ps", "-aq", "--filter", "label=com.docker.compose.project=" + project]).split()
    return docker_json("inspect", *ids) if ids else []


def outside(projects, *, allow_live_plane=False):
    ids = run(["docker", "ps", "-aq"]).split()
    result = {}
    for container in docker_json("inspect", *ids) if ids else []:
        labels = container["Config"].get("Labels") or {}
        project, service = labels.get("com.docker.compose.project"), labels.get("com.docker.compose.service")
        if project in projects or (allow_live_plane and project == "ops-board" and service in GROUPS["plane"]):
            continue
        result[container["Id"]] = {"image": container["Image"], "started": container["State"]["StartedAt"],
            "running": container["State"]["Running"], "restarts": container.get("RestartCount", 0),
            "project": project, "service": service}
    return result


def queues(container):
    vhosts = docker_json("exec", container, "rabbitmqctl", "list_vhosts", "name", "--formatter=json")
    if not vhosts:
        raise MaintenanceError("Broker inventory has no actual vhosts")
    result = []
    for vhost in vhosts:
        rows = docker_json("exec", container, "rabbitmqctl", "list_queues", "--vhost", vhost["name"],
                           "name", "messages_ready", "messages_unacknowledged", "consumers", "--formatter=json")
        result.extend({"vhost": vhost["name"], **row} for row in rows)
    return {"vhosts": [v["name"] for v in vhosts], "queues": result}


def stop(container):
    try:
        run(["docker", "stop", "--time", "60", container], timeout=90)
    except MaintenanceError:
        # A failed client does not mean the daemon has finished the requested stop.
        wait_stopped(container, 90)
        raise MaintenanceError("Stop client failed; daemon settled, but the failed attempt needs review before resuming") from None
    state = wait_stopped(container, 90)
    if state.get("Running") or state.get("Status") != "exited" or state.get("ExitCode") != 0 or state.get("OOMKilled"):
        raise MaintenanceError("Owned Plane service did not stop cleanly with exit zero/no OOM")
    return state


class Family:
    def __init__(self, root, actor):
        self.root = outside_repo(root, REPO)
        self.registry = load(self.root / "run.json")
        if self.registry.get("kind") != "plane-reviewed-run-1" or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,40}", actor):
            raise MaintenanceError("Unknown isolated run or actor")
        self.actor = actor
        self.project = self.registry["projects"][actor]
        if not re.fullmatch(r"ops-board-rehearsal-[a-z0-9][a-z0-9-]{0,30}", self.project):
            raise MaintenanceError("Actor is not an owned isolated project")
        self.folder = self.root / actor
        self.file = self.folder / "compose.json"

    def config(self):
        config = docker_json("compose", "-f", str(self.file), "--profile", "*", "config", "--format", "json")
        if config.get("name") != self.project or set(config["services"]) != set(GROUPS["plane"]):
            raise MaintenanceError("Actor config has wrong deployment/service scope")
        return config

    def check_outside(self):
        expected = load(self.root / "outside-before.json")
        if outside(set(self.registry["projects"].values())) != expected:
            raise MaintenanceError("Outside container identity/state changed; refresh and investigate")

    def compose(self, *args, timeout=180):
        self.inspect()
        result = run(["docker", "compose", "-f", str(self.file), "--profile", "manual-jobs", *args], timeout=timeout)
        self.check_outside()
        return result

    def inspect(self, *, complete=False):
        config = self.config()
        values = {}
        for container in selected(self.project):
            runtime, labels = container["Config"], container["Config"].get("Labels") or {}
            name = labels.get("com.docker.compose.service")
            if name not in config["services"] or name in values or labels.get("com.docker.compose.oneoff", "False").lower() == "true":
                raise MaintenanceError("Unexpected or duplicated actor service")
            if labels.get("com.docker.compose.project.config_files") != str(self.file):
                raise MaintenanceError("Actor belongs to a different source config")
            service = config["services"][name]
            if container["Image"] != service["image"] or runtime["Hostname"] != service["hostname"]:
                raise MaintenanceError("Actor immutable image or hostname changed")
            if environment_values(runtime["Env"]) != environment_values(service["environment"]):
                raise MaintenanceError("Actor runtime environment differs from frozen values")
            if runtime.get("User", "") != service.get("user", "") or runtime.get("WorkingDir", "") != service.get("working_dir", ""):
                raise MaintenanceError("Actor user or working directory differs")
            for field, key in [("Cmd", "command"), ("Entrypoint", "entrypoint")]:
                if (runtime.get(field) or []) != (service.get(key) or []):
                    raise MaintenanceError("Actor runtime command/entrypoint differs")
            host = container["HostConfig"]
            if host.get("Privileged") or host.get("Devices") or host.get("CapAdd") or host.get("PidMode") or host.get("PortBindings") or host["RestartPolicy"]["Name"] != "no":
                raise MaintenanceError("Actor security/port/restart contract changed")
            if (host.get("SecurityOpt") or []) != (service.get("security_opt") or []):
                raise MaintenanceError("Actor security options differ")
            if any(value is not None for value in container["NetworkSettings"].get("Ports", {}).values()):
                raise MaintenanceError("Actor published a Docker port")
            if set(container["NetworkSettings"]["Networks"]) != {self.project + "_recovery"}:
                raise MaintenanceError("Actor escaped its sole recovery network")
            expected = {m["target"]: (m["type"], config["volumes"][m["source"]]["name"] if m["type"] == "volume" else m["source"], not m.get("read_only", False))
                        for m in service.get("volumes", [])}
            actual = {m["Destination"]: (m["Type"], m.get("Name") if m["Type"] == "volume" else m["Source"], m["RW"]) for m in container["Mounts"]}
            if len(actual) != len(container["Mounts"]) or expected != actual:
                raise MaintenanceError("Actor mounts/permissions differ from frozen state")
            values[name] = container
        if values:
            network = docker_json("network", "inspect", self.project + "_recovery")[0]
            if not network["Internal"] or any(network.get("Options", {}).get(k) != "isolated" for k in
                    ["com.docker.network.bridge.gateway_mode_ipv4", "com.docker.network.bridge.gateway_mode_ipv6"]):
                raise MaintenanceError("Actor network lacks isolated gateway modes")
            if network.get("Labels", {}).get("com.docker.compose.project") != self.project:
                raise MaintenanceError("Recovery network is owned by another project")
            expected_subnet = config["networks"]["recovery"]["ipam"]["config"][0]["subnet"]
            if not any(item.get("Subnet") == expected_subnet for item in network["IPAM"]["Config"]):
                raise MaintenanceError("Actor network subnet differs from admitted IPAM")
            if not set(network.get("Containers", {})) <= {c["Id"] for c in values.values()}:
                raise MaintenanceError("Foreign container attached to the recovery network")
        ids = {c["Id"] for c in values.values()}
        for volume in config["volumes"].values():
            metadata = docker_json("volume", "inspect", volume["name"])[0]
            if metadata.get("Driver") != "local" or metadata.get("Options") or metadata.get("Labels", {}).get("ops-board.recovery") != self.project:
                raise MaintenanceError("Actor volume ownership or local storage contract differs")
            consumers = set(run(["docker", "ps", "-aq", "--no-trunc", "--filter", "volume=" + volume["name"]]).split())
            if not consumers <= ids:
                raise MaintenanceError("Owned volume has a consumer outside its actor")
        if complete and not CORE <= values.keys():
            raise MaintenanceError("Expected complete long-lived actor cohort is missing")
        self.check_outside()
        return values

    def shell(self, script):
        values = self.inspect()
        output = run(["docker", "exec", values["api"]["Id"], "python", "manage.py", "shell", "-c", script], timeout=120)
        return json.loads(next(line for line in reversed(output.splitlines()) if line.startswith("{")))

    def wait_api(self):
        api = self.inspect()["api"]["Id"]
        script = "import urllib.request; r=urllib.request.urlopen('http://proxy/api/instances/',timeout=8); assert r.status==200; print(r.status)"
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            try:
                if run(["docker", "exec", api, "python", "-c", script], timeout=15).strip() == "200":
                    return
            except MaintenanceError:
                time.sleep(2)
        raise MaintenanceError("Bounded real application API readiness failed")

    def quiesce_writers(self):
        values = self.inspect()
        if values.get("migrator", {}).get("State", {}).get("Running"):
            raise MaintenanceError("Cannot checkpoint while the schema job is running")
        for name in ["proxy", "web", "space", "admin", "live", "api", "beat-worker"]:
            if values.get(name, {}).get("State", {}).get("Running"):
                stop(values[name]["Id"])
        if values.get("worker", {}).get("State", {}).get("Running"):
            deadline = time.monotonic() + 120
            while time.monotonic() < deadline:
                tasks = {kind: docker_json("exec", values["worker"]["Id"], "celery", "-A", "plane", "inspect", kind, "--json", "--timeout", "3")
                         for kind in ["active", "reserved", "scheduled"]}
                if any(len(responses) != 1 for responses in tasks.values()):
                    raise MaintenanceError("Exactly one owned Celery responder is required")
                broker = queues(values["plane-mq"]["Id"])
                if all(not any(responses.values()) for responses in tasks.values()) and all(q["messages_ready"] == q["messages_unacknowledged"] == 0 for q in broker["queues"]):
                    write_json(self.folder / "drain.json", {"celery": tasks, **broker})
                    break
                time.sleep(2)
            else:
                raise MaintenanceError("Outstanding Celery/broker work refuses quiescence")
            stop(values["worker"]["Id"])
        if values.get("plane-mq", {}).get("State", {}).get("Running"):
            broker = queues(values["plane-mq"]["Id"])
            if any(q["messages_ready"] or q["messages_unacknowledged"] for q in broker["queues"]):
                raise MaintenanceError("Broker still has queued/unacknowledged messages")
        return self.inspect()

    def quiesce(self):
        values = self.quiesce_writers()
        for name in reversed(INFRA):
            if values.get(name, {}).get("State", {}).get("Running"):
                stop(values[name]["Id"])
        final = self.inspect()
        if any(c["State"]["Running"] or c["State"]["ExitCode"] != 0 or c["State"]["OOMKilled"] or c["State"]["Status"] != "exited" for c in final.values()):
            raise MaintenanceError("Stopped family has an unclean/unfinished service or job")
        return final
