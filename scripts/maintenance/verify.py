"""Passive readiness checks, deliberately separate from bootstrap and migrations."""

import socket
from urllib.error import URLError
from urllib.request import urlopen

from common import MaintenanceError, run, wait_containers
from arm_storage import check_diagnostics
from deployment import JOBS, job_completed


PROBES = {
    "plane-db": ["pg_isready", "-h", "/var/run/postgresql", "-U", "plane"],
    "plane-redis": ["valkey-cli", "ping"],
    "plane-mq": ["rabbitmq-diagnostics", "-q", "check_running"],
    "clickhouse": ["clickhouse-client", "--query", "SELECT 1"],
}
HTTP = {"homepage": (3000, "/"), "uptime-kuma": (3001, "/"),
        "signoz": (8080, "/api/v1/health"), "otel-collector": (13133, "/"), "proxy": (80, "/")}


def check_arm(deployment, timeout):
    by_name = {c["Config"]["Labels"]["com.docker.compose.service"]: c for c in deployment.containers}
    if (set(deployment.services) & JOBS) - by_name.keys():
        raise MaintenanceError("ARM initialization job evidence is missing")
    ip = deployment.arm_settings["OPS_BOARD_TAILNET_IP"]
    if "clickhouse" in by_name:
        check_diagnostics(by_name["clickhouse"]["Id"])
    if "otel-collector" in by_name:
        try:
            for port in (4317, 4318):
                with socket.create_connection((ip, port), timeout=min(timeout, 5)):
                    pass
        except OSError as error:
            raise MaintenanceError("OTLP not listening. Complete SigNoz first-admin setup and check OpAMP; "
                                   "HTTP health alone does not imply ingestion.") from error
    if "proxy" in by_name:
        try:
            with urlopen(f"http://{ip}:8082/api/instances/", timeout=min(timeout, 20)) as response:
                if response.status != 200 or response.headers.get_content_type() != "application/json":
                    raise MaintenanceError("Unexpected Plane API response")
        except (OSError, URLError) as error:
            raise MaintenanceError("Plane API is not ready behind the proxy") from error


def verify(deployment, timeout):
    deployment.inspect()
    ids = []
    for container in deployment.containers:
        service = container["Config"]["Labels"]["com.docker.compose.service"]
        if service in JOBS:
            if not job_completed(container["State"]):
                raise MaintenanceError("One-shot initialization/migration job is not successfully completed")
        else:
            ids.append(container["Id"])
    wait_containers(ids, timeout)
    for container in deployment.containers:
        service = container["Config"]["Labels"]["com.docker.compose.service"]
        if service in PROBES:
            run(["docker", "exec", container["Id"], *PROBES[service]], timeout=timeout)
        if service in HTTP:
            target, path = HTTP[service]
            ports = container["NetworkSettings"].get("Ports", {}).get(f"{target}/tcp") or []
            if not ports:
                raise MaintenanceError("Expected health endpoint has no published port")
            host = ports[0].get("HostIp", "0.0.0.0")
            host = "127.0.0.1" if host in {"", "0.0.0.0"} else ("[::1]" if host == "::" else host)
            try:
                with urlopen(f"http://{host}:{ports[0]['HostPort']}{path}", timeout=min(timeout, 20)) as response:
                    if not 200 <= response.status < 400:
                        raise MaintenanceError("HTTP health check failed")
            except (OSError, URLError) as error:
                raise MaintenanceError("HTTP health check failed (no credential or body output)") from error
    if getattr(deployment, "arm64", False):
        check_arm(deployment, timeout)
    deployment.summary()
    print("Passive readiness passed. This does not certify data restoration or migration compatibility.")
