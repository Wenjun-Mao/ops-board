"""Isolated, host-local Kuma worker lifecycle for rehearsal and fenced restore."""

from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import re
import secrets
import shutil
import time

import cleanup
import kuma_bundle as bundle
import kuma_verifier as verifier
from arm_host import check_space
from common import MaintenanceError, docker_json, run, write_json
from kuma_bundle import require
from kuma_database import Database, TEST_SOCKET

APP = "lab"
LOADER = "loader"
DATA = "/app/data"
ALIASES = ["host.docker.internal", "homepage", "uptime-kuma", "signoz", "otel-collector", "proxy"]
# Match the socket users and owner of Kuma's embedded MariaDB. The application
# itself must not run during import, and an occupied data directory is fatal.
INIT = """set -eu
umask 077
test -z "$(ls -A /app/data)" || exit 44
mkdir /app/data/mariadb
mariadb-install-db --no-defaults --user=node --datadir=/app/data/mariadb --skip-test-db \\
    --auth-root-authentication-method=socket --auth-root-socket-user=node >/dev/null
exec /usr/sbin/mariadbd --no-defaults --user=node --datadir=/app/data/mariadb \\
    --socket=/tmp/kuma.sock --pid-file=/tmp/kuma.pid --skip-networking --skip-log-bin \\
    --event-scheduler=DISABLED --local-infile=0 --secure-file-priv=/tmp
"""


def preflight(stage, work):
    verifier.preflight()
    arm = stage == "target"
    require(stage in {"source", "target", "rollback"}
            and verifier.IMAGE == (bundle.ARM_IMAGE if arm else bundle.IMAGE),
            "Wrong native host for this rehearsal leg")
    require(not any(k.startswith(("COMPOSE_", "UPTIME_KUMA_")) for k in os.environ)
            and not os.getenv("DOCKER_CONTEXT") and not os.getenv("DOCKER_HOST"),
            "Remove Compose, application or Docker overrides")
    info = docker_json("info")
    require(shutil.disk_usage(work).free > 2 * 1024**3, "Need 2 GiB scratch headroom")
    if arm:
        check_space(Path("/mnt/projects"), [work, Path(info["DockerRootDir"])], 2 * 1024**3)
        require(not run(["docker", "ps", "-aq", "--filter", "name=^/uptime-kuma$"]).strip()
                and "uptime-kuma-data" not in run(["docker", "volume", "ls", "-q"]).split(),
                "Target is no longer pre-cutover")
    return hashlib.sha256(info["ID"].encode()).hexdigest()


def spec(restore):
    base = {
        "network_mode": "none", "restart": "no", "image": verifier.IMAGE, "pull_policy": "never",
        "healthcheck": {"disable": True}, "logging": {"driver": "none"},
        "volumes": [{"type": "volume", "source": "scratch", "target": DATA,
                     "volume": {"nocopy": True}}],
        "security_opt": ["no-new-privileges:true"], "mem_limit": "1g", "memswap_limit": "1g",
        "pids_limit": 256, "tmpfs": ["/tmp:rw,nosuid,nodev,mode=1777,size=128m"],
    }
    services = {APP: {**base, "extra_hosts": {host: "127.0.0.1" for host in ALIASES},
                      "environment": {"UPTIME_KUMA_DB_TYPE": "embedded-mariadb",
                                      "UPTIME_KUMA_ENABLE_EMBEDDED_MARIADB": "1",
                                      "UPTIME_KUMA_IN_CONTAINER": "1"}}}
    if restore:
        services[LOADER] = {**base, "entrypoint": ["/bin/sh", "-ec"], "command": [INIT]}
    return {"services": services, "volumes": {"scratch": {}}}


def check_project(project):
    require(re.fullmatch(r"ops-board-rehearsal-kuma-(?:source|target|rollback|stage)-[a-f0-9]{20}", project),
            "Invalid synthetic project name")


def check_owner(c, role, project, path):
    check_project(project)
    labels = cleanup.labels(c)
    require(role in {APP, LOADER} and labels.get(cleanup.LABEL) == project
            and labels.get("com.docker.compose.project.config_files") == str(path)
            and labels.get("com.docker.compose.service") == role
            and c["Image"] == verifier.IMAGE,
            "Rehearsal container identity mismatch")


def check_container(c, role, project, path, *, volume=None):
    check_owner(c, role, project, path)
    host, config = c["HostConfig"], c["Config"]
    expected = (["/bin/sh", "-ec"], [INIT]) if role == LOADER else (
        ["/usr/bin/dumb-init", "--"], ["node", "server/server.js"])
    require((config["Entrypoint"], config["Cmd"]) == expected, "Unexpected rehearsal command")
    mounts = c["Mounts"]
    require(len(mounts) == 1 and mounts[0]["Type"] == "volume" and mounts[0]["RW"]
            and mounts[0]["Name"] == (volume or project + "_scratch") and mounts[0]["Destination"] == DATA
            and not host.get("Binds") and not host.get("VolumesFrom")
            and len(host.get("Mounts") or []) == 1 and host["Mounts"][0]["VolumeOptions"]["NoCopy"],
            "Unexpected rehearsal mount")
    require(host["NetworkMode"] == "none" and not host.get("PortBindings")
            and not host.get("PublishAllPorts") and not host.get("Privileged")
            and not host.get("CapAdd") and not host.get("Devices")
            and not host.get("PidMode") and not host.get("Links")
            and host["Memory"] == host["MemorySwap"] == 1024**3 and host["PidsLimit"] == 256
            and not (set(c["NetworkSettings"].get("Networks") or {}) - {"none"})
            and host["RestartPolicy"]["Name"] == "no" and host["LogConfig"]["Type"] == "none"
            and set(host.get("Tmpfs", {})) == {"/tmp"}
            and config["Healthcheck"]["Test"] == ["NONE"]
            and any(v.startswith("no-new-privileges") for v in host.get("SecurityOpt", [])),
            "Rehearsal isolation contract violated")


def hosts_using(volume):
    return set(run(["docker", "ps", "-aq", "--no-trunc", "--filter", f"volume={volume}"]).split())


class Lab:
    def __init__(self, folder, stage):
        self.folder = folder
        self.project = f"ops-board-rehearsal-kuma-{stage}-{secrets.token_hex(10)}"
        check_project(self.project)
        self.volume = self.project + "_scratch"
        self.path = folder / (self.project + ".json")
        self.ids = {}
        self.created = False
        self.retain = None
        self.signature = None
        self.roles = {APP} if stage == "source" else {APP, LOADER}

    def volume_identity(self):
        v = docker_json("volume", "inspect", self.volume)[0]
        require(v["Name"] == self.volume and cleanup.volume_owner(v) == self.project
                and v["Driver"] == "local" and not v.get("Options")
                and cleanup.labels(v).get("com.docker.compose.volume") == "scratch",
                "Unexpected scratch volume identity")
        return cleanup.volume_signature(v)

    def inspect(self, role):
        c = docker_json("inspect", self.ids[role])[0]
        check_container(c, role, self.project, self.path, volume=self.volume)
        require(c["Id"] == self.ids[role] and self.volume_identity() == self.signature
                and hosts_using(self.volume) == set(self.ids.values())
                and not c["State"]["OOMKilled"] and c["RestartCount"] == 0,
                "Rehearsal volume consumers or lifecycle changed")
        return c

    def compose_spec(self):
        require(self.volume not in run(["docker", "volume", "ls", "-q"]).split(),
                "Occupied volume refused")
        return spec(LOADER in self.roles)

    def create(self):
        require(not verifier.containers(self.project) and not self.path.exists(), "Occupied project refused")
        write_json(self.path, self.compose_spec())
        self.created = True
        print(f"Creating {self.project}", flush=True)
        run(["docker", "compose", "--project-name", self.project, "--env-file", "/dev/null",
             "-f", str(self.path), "create", "--pull", "never", "--no-build"])
        for cid in verifier.containers(self.project):
            c = docker_json("inspect", cid)[0]
            role = cleanup.labels(c).get("com.docker.compose.service")
            check_container(c, role, self.project, self.path, volume=self.volume)
            require(role in self.roles and role not in self.ids and c["State"]["Status"] == "created",
                    "Unexpected rehearsal project member")
            self.ids[role] = cid
        require(set(self.ids) == self.roles, "Incomplete rehearsal project")
        self.signature = self.volume_identity()
        for role in self.ids:
            self.inspect(role)

    def start(self, role, restart=False):
        c = self.inspect(role)
        require(c["State"]["Status"] == ("exited" if restart else "created") and c["State"]["ExitCode"] == 0
                and (not restart or role == APP), "Refusing to reuse import target")
        for other in self.roles - {role}:
            sibling = self.inspect(other)["State"]
            require(sibling["Status"] == ("created" if role == LOADER else "exited")
                    and sibling["ExitCode"] == 0, "Previous writer is not safely fenced")
        run(["docker", "start", self.ids[role]])
        require(self.inspect(role)["State"]["Running"], "Rehearsal process did not start")

    def stop(self, role):
        c = self.inspect(role)
        require(c["State"]["Running"], "Expected running rehearsal member")
        # Signal only the app. The default dumb-init group signal also reaches
        # the embedded database while the application is still closing it.
        if role == APP:
            run(["docker", "exec", c["Id"], "node", "-e",
                 "const fs=require('fs'); const ids=fs.readFileSync('/proc/1/task/1/children','utf8')"
                 ".trim().split(/\\s+/).filter(p=>{ const path='/proc/'+p; return "
                 "fs.readlinkSync(path+'/exe')===process.execPath && "
                 "fs.readFileSync(path+'/cmdline','utf8').split('\\0')[0]==='uptime-kuma'});"
                 "if(ids.length!==1)process.exit(23);process.kill(Number(ids[0]),'SIGTERM')"])
        else:
            run(["docker", "stop", "--time", "40", c["Id"]], timeout=55)
        require(run(["docker", "wait", c["Id"]], timeout=50).strip() == "0"
                and self.inspect(role)["State"]["Status"] == "exited",
                "Rehearsal shutdown failed; do not advance")

    def populate(self, saved, report):
        require(LOADER in self.roles, "Cannot import on the source")
        self.start(LOADER)
        cid = self.ids[LOADER]
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            try:
                ok = run(["docker", "exec", cid, "mariadb", "--no-defaults", "--socket=" + TEST_SOCKET,
                          "--user=root", "-BN", "-e", "SHOW DATABASES LIKE 'kuma'"], timeout=4)
            except MaintenanceError:
                require(self.inspect(LOADER)["State"]["Running"], "Empty-volume initialization refused")
                time.sleep(0.4)
                continue
            require(not ok.strip(), "Refusing to overwrite existing database")
            break
        else:
            raise MaintenanceError("Private import server not ready")
        # Use the exact socket-only restore, table checks and re-export guard as
        # the tmpfs verifier, with the embedded server's root socket account.
        db = Database(cid, 180, isolated=True, embedded=True)
        require(db.restore(saved / "database.sql") == report, "Persistent import did not match")
        with (saved / "data.tar").open("rb") as stream:
            run(["docker", "exec", "-i", cid, "tar", "-C", DATA, "--no-same-owner",
                 "--no-same-permissions", "-xf", "-"], input_file=stream)
        self.stop(LOADER)

    def close(self):
        ids = set(verifier.containers(self.project))
        for cid in ids:
            c = docker_json("inspect", cid)[0]
            role = cleanup.labels(c).get("com.docker.compose.service")
            check_owner(c, role, self.project, self.path)
            if c["State"]["Running"]:
                require(self.ids.get(role) == cid, "Unknown running project member")
                check_container(c, role, self.project, self.path, volume=self.volume)
                run(["docker", "stop", "--time", "45", cid], timeout=60)
        if ids or (not self.retain and self.volume in run(["docker", "volume", "ls", "-q"]).split()):
            plan = cleanup.plan_cleanup(cleanup.inventory(), [self.project], [self.folder],
                                        orphan_volumes=[] if ids else [self.volume], retain_kuma=self.retain)
            require(set(plan["containers"]) == ids and plan["volumes"] == ([] if self.retain else [self.volume])
                    and not plan["networks"] and not plan["images"] and
                    (not self.signature or self.signature == self.volume_identity()),
                    "Unexpected rehearsal cleanup selection")
            action = "retain" if self.retain else "remove"
            print(f"Cleanup preview: {self.project}: {len(ids)} stopped, {action} {self.volume}, no networks or images.",
                  flush=True)
            cleanup.execute_cleanup(plan)
        require(not verifier.containers(self.project)
                and (self.volume in run(["docker", "volume", "ls", "-q"]).split()) == bool(self.retain),
                "Incomplete fixture cleanup")
        self.path.unlink(missing_ok=True)
        print(f"Closed {self.project}", flush=True)


def environment(folder, stage):
    return worker_scope(Lab(folder, stage))


@contextmanager
def worker_scope(lab):
    try:
        lab.create()
        yield lab
    finally:
        if lab.created:
            try:
                lab.close()
            except BaseException as exc:
                raise MaintenanceError(f"Inspect {lab.project} under {lab.folder}: cleanup incomplete") from exc
