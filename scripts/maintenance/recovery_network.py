"""Plan fresh isolated IPv4 recovery IPAM without changing daemon networks."""

import hashlib
import ipaddress
import json
import os
import socket

from common import MaintenanceError, docker_json, run

PRIVATE_RANGES = tuple(ipaddress.ip_network(value) for value in
                       ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))


def network(value, *, strict=False):
    if not isinstance(value, str):
        raise MaintenanceError("Network inventory must contain CIDR strings")
    try:
        return ipaddress.ip_network(value, strict=strict)
    except (ValueError, TypeError) as error:
        raise MaintenanceError("Invalid recovery network inventory or CIDR") from error


def private_ipv4(value):
    return value.version == 4 and any(value.subnet_of(parent) for parent in PRIVATE_RANGES)


def observed_networks(values, routes):
    if not isinstance(values, list) or not isinstance(routes, list):
        raise MaintenanceError("Recovery requires structured Docker networks and host routes")
    result = []
    for entry in values:
        try:
            configuration = entry["IPAM"].get("Config") or []
            if not isinstance(configuration, list):
                raise TypeError
            for item in configuration:
                if item.get("Subnet"):
                    result.append(network(item["Subnet"]))
        except (KeyError, TypeError, AttributeError) as error:
            raise MaintenanceError("Incomplete Docker network inventory") from error
    for route in routes:
        if not isinstance(route, dict) or not isinstance(route.get("dst"), str):
            raise MaintenanceError("Incomplete host route inventory")
        if route["dst"] not in ("default", "0.0.0.0/0"):
            result.append(network(route["dst"]))
    return tuple(sorted(set(result), key=lambda item: (item.version, int(item.network_address), item.prefixlen)))


def overlaps(candidate, observed):
    return any(item.version == candidate.version and candidate.overlaps(item) for item in observed)


def explicit_subnet(value, observed):
    candidate = network(value, strict=True)
    if not private_ipv4(candidate) or candidate.prefixlen != 24:
        raise MaintenanceError("Explicit recovery subnet must be an RFC1918 IPv4 /24")
    if overlaps(candidate, observed):
        raise MaintenanceError("Recovery subnet overlaps a Docker network or host route")
    return candidate


def pool_subnet(pools, observed, required_addresses):
    if not isinstance(pools, list) or not pools:
        raise MaintenanceError("Docker address-pool capacity is unknown; supply a reviewed --recovery-subnet")
    for pool in pools:
        if not isinstance(pool, dict) or set(pool) != {"Base", "Size"}:
            raise MaintenanceError("Invalid Docker address-pool inventory")
        base = network(pool["Base"], strict=True)
        size = pool["Size"]
        if not private_ipv4(base) or isinstance(size, bool) or not isinstance(size, int) or not base.prefixlen <= size <= 30:
            raise MaintenanceError("Unsafe Docker address pool for isolated recovery")
        width = 1 << (32 - size)
        if width - 3 < required_addresses:
            continue
        cursor, last = int(base.network_address), int(base.broadcast_address)
        while cursor + width - 1 <= last:
            candidate = ipaddress.ip_network((cursor, size))
            conflicts = [item for item in observed if item.version == 4 and candidate.overlaps(item)]
            if not conflicts:
                return candidate
            # Jump beyond an overlapping range, rather than enumerate a huge pool.
            end = max(int(item.broadcast_address) for item in conflicts)
            offset = end + 1 - int(base.network_address)
            cursor = int(base.network_address) + ((offset + width - 1) // width) * width
    raise MaintenanceError("Docker address pools are exhausted or too small; supply a reviewed --recovery-subnet")


def plan_network(info, values, routes, requested=None, *, required_addresses=32):
    observed = observed_networks(values, routes)
    chosen = explicit_subnet(requested, observed) if requested else pool_subnet(info.get("DefaultAddressPools"), observed, required_addresses)
    fingerprint = hashlib.sha256(json.dumps([str(item) for item in observed], separators=(",", ":")).encode()).hexdigest()
    return {"subnet": str(chosen), "source": "explicit" if requested else "docker-configured-pool",
            "observed_ranges_sha256": fingerprint,
            "ipam": {"driver": "default", "config": [{"subnet": str(chosen)}]}}


def preflight(requested=None, *, required_addresses=32):
    info = docker_json("info")
    if not isinstance(info, dict):
        raise MaintenanceError("Invalid Docker daemon inventory")
    host = os.environ.get("DOCKER_HOST")
    if os.environ.get("DOCKER_CONTEXT") or not host:
        contexts = docker_json("context", "inspect")
        try:
            if len(contexts) != 1:
                raise KeyError
            host = contexts[0]["Endpoints"]["docker"]["Host"]
        except (KeyError, TypeError, IndexError) as error:
            raise MaintenanceError("Cannot verify host-local Docker context") from error
    if not isinstance(host, str) or not host.startswith("unix://") or info.get("Name") != socket.gethostname():
        raise MaintenanceError("Recovery route checks require the host-local Linux Docker daemon")
    ids = run(["docker", "network", "ls", "-q"]).split()
    values = docker_json("network", "inspect", *ids) if ids else []
    try:
        routes = json.loads(run(["ip", "-json", "-4", "route", "show", "table", "all"]))
    except ValueError as error:
        raise MaintenanceError("Invalid host route JSON") from error
    return plan_network(info, values, routes, requested, required_addresses=required_addresses)
