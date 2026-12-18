"""Capacity and local-host guards for the separate ARM data disk."""

import ipaddress
import json
import os
from pathlib import Path
import re
import shutil
import socket

from common import MaintenanceError, docker_json, run

GIB = 1024**3
FLOOR = 20 * GIB
TARGET = 12 * GIB
PEAK = TARGET + 4 * GIB


def require(condition, message):
    if not condition:
        raise MaintenanceError(message)


def identity(host, address):
    require(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", host)
            and host != "localhost", "Specify a single MagicDNS host label")
    try:
        ip = ipaddress.IPv4Address(address)
    except ValueError as error:
        raise MaintenanceError("Invalid tailnet IPv4 address") from error
    require(ip in ipaddress.ip_network("100.64.0.0/10"), "Not a tailnet IPv4 address")
    return host, address


def local_engine():
    info = docker_json("info")
    endpoint = os.getenv("DOCKER_HOST")
    if os.getenv("DOCKER_CONTEXT") or not endpoint:
        endpoint = docker_json("context", "inspect")[0]["Endpoints"]["docker"]["Host"]
    require(endpoint.startswith("unix://") and info["Name"] == socket.gethostname()
            and info["OSType"] == "linux" and info["Architecture"] in {"aarch64", "arm64"}
            and os.uname().machine in {"aarch64", "arm64"},
            "Requires a host-local native Linux ARM64 Docker Engine")
    return info


def private_checkout(root):
    require(root.stat().st_uid == os.getuid() and root.stat().st_mode & 0o077 == 0,
            "Use an owner-only checkout (chmod 700)")


def check_space(mount, paths, peak):
    require(mount.is_absolute() and mount != Path("/") and mount.resolve() == mount
            and mount.is_mount() and mount.stat().st_dev != Path("/").stat().st_dev,
            "Expected the separate ARM data disk to be mounted")
    for path in paths:
        path = Path(path)
        ancestor = next((p for p in (path, *path.parents) if p.exists()), None)
        require(mount in path.parents and path.resolve() == path and ancestor is not None
                and ancestor.stat().st_dev == mount.stat().st_dev,
                "Checkout, Docker storage and working paths must stay on the data disk")
    free = shutil.disk_usage(mount).free
    require(peak >= 0 and free >= FLOOR + peak,
            "Insufficient available disk for projected work plus the 20 GiB reserve")
    return free


def check_host(root, mount, *, extra=(), peak=PEAK):
    private_checkout(root)
    engine = local_engine()
    paths = [root, Path(engine["DockerRootDir"]), *extra]
    free = check_space(mount, paths, peak)
    status = json.loads(run(["tailscale", "status", "--json"], timeout=15))
    node = status["Self"]
    require(status.get("BackendState") == "Running" and node["Online"],
            "Wait for the tailnet interface to come online")
    host = node["DNSName"].split(".", 1)[0]
    ips = [a for a in node["TailscaleIPs"] if ":" not in a]
    require(len(ips) == 1, "Expected one tailnet IPv4 address")
    address = ips[0]
    interfaces = json.loads(run(["ip", "-j", "-4", "address", "show", "dev", "tailscale0"]))
    require(any(entry.get("local") == address for link in interfaces for entry in link["addr_info"]),
            "Tailnet address is not assigned to the local interface")
    print(f"Data disk: {free/GIB:.2f} GiB free; projected work {peak/GIB:.2f} GiB; reserve 20 GiB.")
    return identity(host, address)
