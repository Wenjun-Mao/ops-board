"""Disposable, networkless MariaDB import. Never start a restored Kuma app."""

from contextlib import contextmanager
import os
from pathlib import Path
import platform
import secrets
import socket
import time

import cleanup
from common import MaintenanceError, docker_json, run, write_json
from kuma_bundle import ARM_IMAGE, DIGEST, IMAGE as AMD_IMAGE, require
from kuma_database import Database, TEST_SOCKET

# Only this shell and the DB server run; no app entrypoint or application healthcheck.
BOOT = """set -eu
umask 077
mariadb-install-db --no-defaults --datadir=/tmp/db --skip-test-db \\
    --auth-root-authentication-method=socket --auth-root-socket-user=mysql >/dev/null
exec /usr/sbin/mariadbd --no-defaults --datadir=/tmp/db --socket=/tmp/kuma.sock \\
    --pid-file=/tmp/kuma.pid --skip-networking --skip-log-bin --skip-name-resolve \\
    --event-scheduler=DISABLED --local-infile=0 --secure-file-priv=/tmp \\
    --innodb-buffer-pool-size=64M --innodb-log-file-size=32M --max-connections=8
"""
SERVICE = "restore-db"
# Never use the source manifest to choose an executable on the restore host.
IMAGE = ARM_IMAGE if platform.machine() in {"aarch64", "arm64"} else AMD_IMAGE


def preflight():
    info = docker_json("info")
    endpoint = os.getenv("DOCKER_HOST")
    if os.getenv("DOCKER_CONTEXT") or not endpoint:
        endpoint = docker_json("context", "inspect")[0]["Endpoints"]["docker"]["Host"]
    require(endpoint.startswith("unix://") and info["Name"] == socket.gethostname()
            and info["OSType"] == "linux", "Online Kuma backup requires the local Linux Docker Engine")
    architectures = {"aarch64": "arm64", "arm64": "arm64", "amd64": "amd64", "x86_64": "amd64"}
    arch = architectures.get(info["Architecture"])
    require(arch and arch == architectures.get(platform.machine()),
            "Kuma verification requires a reviewed native engine architecture")
    image = docker_json("image", "inspect", IMAGE)[0]
    require(image["Id"] == IMAGE and image["Os"] == "linux" and image["Architecture"] == arch
            and DIGEST in (image.get("RepoDigests") or []) and not image["Config"].get("Volumes"),
            "Reviewed Kuma image missing or declares unexpected persistent volumes")
    meminfo = Path("/proc/meminfo").read_text().splitlines()
    available = next(int(line.split()[1]) for line in meminfo if line.startswith("MemAvailable:"))
    require(available >= 1024 * 1024, "Need at least 1 GiB available memory for isolated verification")


def spec():
    return {"services": {SERVICE: {
        "image": IMAGE, "pull_policy": "never", "restart": "no",
        "entrypoint": ["/bin/sh", "-ec"], "command": [BOOT], "healthcheck": {"disable": True},
        "network_mode": "none", "read_only": True, "user": "100:101",
        "tmpfs": ["/tmp:rw,noexec,nosuid,nodev,mode=1777,size=512m"],
        "cap_drop": ["ALL"], "security_opt": ["no-new-privileges:true"],
        "pids_limit": 96, "mem_limit": "768m", "memswap_limit": "768m",
        "logging": {"driver": "none"},
    }}}


def containers(project):
    return run(["docker", "ps", "-aq", "--no-trunc", "--filter", "label=" + cleanup.LABEL + "=" + project]).split()


def owned(container, project, source):
    labels = cleanup.labels(container)
    require(labels.get(cleanup.LABEL) == project and labels.get("com.docker.compose.service") == SERVICE
            and labels.get("com.docker.compose.project.config_files") == str(source)
            and container["Image"] == IMAGE, "Cannot establish verification container ownership")


def isolated(container, project, source):
    owned(container, project, source)
    host, config = container["HostConfig"], container["Config"]
    require(host["NetworkMode"] == "none" and not host.get("PortBindings")
            and not host.get("PublishAllPorts") and not host.get("Privileged")
            and not host.get("Binds") and not host.get("Mounts") and not host.get("VolumesFrom")
            and not container.get("Mounts") and set(host.get("Tmpfs", {})) == {"/tmp"}
            and not (set(container["NetworkSettings"].get("Networks") or {}) - {"none"})
            and host["ReadonlyRootfs"] and "ALL" in host["CapDrop"] and not host.get("CapAdd")
            and any(x.startswith("no-new-privileges") for x in host.get("SecurityOpt") or [])
            and host["RestartPolicy"]["Name"] == "no" and host["LogConfig"]["Type"] == "none"
            and host["Memory"] == host["MemorySwap"] == 768 * 1024**2
            and config["User"] == "100:101" and config["Entrypoint"] == ["/bin/sh", "-ec"]
            and config["Cmd"] == [BOOT] and config["Healthcheck"]["Test"] == ["NONE"],
            "Verification container does not meet the isolated MariaDB contract")


def finish(project, source):
    ids = containers(project)
    if ids:
        require(len(ids) == 1, "Unexpected verification project membership")
        container = docker_json("inspect", ids[0])[0]
        owned(container, project, source)
        if container["State"].get("Running"):
            run(["docker", "stop", "--time", "20", ids[0]], timeout=40)
        # The caller already holds the same maintenance lock as cleanup.py.
        plan = cleanup.plan_cleanup(cleanup.inventory(), [project], [source.parent])
        require(plan["containers"] == ids and not any(plan[k] for k in ("volumes", "networks", "images")),
                "Unexpected resources in the restore cleanup preview")
        print(f"Cleanup preview: {project}, one stopped verifier; no volumes, networks or images.")
        cleanup.execute_cleanup(plan)
    require(not containers(project), "Verification container remains after cleanup")


def wait_ready(identity, project, source, timeout):
    deadline = time.monotonic() + min(60, timeout)
    while time.monotonic() < deadline:
        container = docker_json("inspect", identity)[0]
        isolated(container, project, source)
        require(container["State"]["Running"], "Isolated MariaDB initialization failed")
        try:
            test = run(["docker", "exec", identity, "mariadb", "--no-defaults",
                        "--socket=" + TEST_SOCKET, "--user=mysql", "-BN", "-e", "SELECT 1"], timeout=5)
        except MaintenanceError:
            time.sleep(0.5)
            continue
        if test.strip() == "1":
            return
    raise MaintenanceError("Verification database did not become ready")


@contextmanager
def verifier(folder, timeout):
    suffix = secrets.token_hex(10)
    project = "ops-board-rehearsal-kuma-" + suffix
    scratch = folder / (".probe-" + suffix)
    source = scratch / "compose.json"
    require(not containers(project), "Verification project name collision")
    scratch.mkdir(mode=0o700)
    print(f"Isolated verification: {project}", flush=True)
    try:
        write_json(source, spec())
        env = {k: v for k, v in os.environ.items() if not k.startswith("COMPOSE_")}
        run(["docker", "compose", "--project-name", project, "--env-file", "/dev/null",
             "-f", str(source), "create", "--pull", "never", "--no-build", SERVICE], timeout=timeout, env=env)
        ids = containers(project)
        require(len(ids) == 1, "Expected one verification container")
        identity = ids[0]
        container = docker_json("inspect", identity)[0]
        isolated(container, project, source)
        require(container["State"]["Status"] == "created", "Expected a new verification container")
        run(["docker", "start", identity], timeout=timeout)
        wait_ready(identity, project, source, timeout)
        yield Database(identity, timeout, isolated=True)
    finally:
        try:
            finish(project, source)
            source.unlink(missing_ok=True)
            scratch.rmdir()
        except BaseException as error:
            raise MaintenanceError(f"Check cleanup of {project} under {scratch}; verification not complete") from error
