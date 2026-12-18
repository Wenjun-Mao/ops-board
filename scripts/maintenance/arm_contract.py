"""Validate the independent fresh ARM profile, not a historical migration overlay."""

import os
from pathlib import Path
import re

from arm_config import FILES, HOMEPAGE, MODE
from arm_host import identity, require
from arm_images import ALIAS, BACKENDS, PINS, reference

LOG = {"driver": "json-file", "options": {"max-size": "10m", "max-file": "3"}}
PUBLISHED = {"homepage": [(3000, 3002)], "uptime-kuma": [(3001, 3001)],
             "signoz": [(8080, 8080)], "proxy": [(80, 8082)],
             "otel-collector": [(4317, 4317), (4318, 4318), (13133, 13133)]}
DIAGNOSTICS = "stacks/signoz/maintenance/arm64-diagnostics.xml"
KUMA_VOLUME = "uptime-kuma-data"
WRITERS = {"signoz", "otel-collector", "api", "worker", "beat-worker", "admin", "web", "live", "space", "proxy"}
MIGRATORS = {"migrator", "signoz-telemetrystore-migrator"}


def entries(path):
    return dict(line.split("=", 1) for line in path.read_text().splitlines()
                if "=" in line and not line.startswith("#"))


def check_overrides(keys):
    require(not any(k in keys or k.startswith("COMPOSE_") or k == "DOCKER_DEFAULT_PLATFORM"
                    for k in os.environ), "Unset exported Compose and application settings on the ARM host")


def settings(root):
    path = root / ".env"
    if not path.is_file():
        return None
    values = entries(path)
    if not (values.keys() & {"OPS_BOARD_MODE", "OPS_BOARD_TAILNET_IP", "OPS_BOARD_DATA_MOUNT"}
            or "compose.arm64.yaml" in values.get("COMPOSE_FILE", "")):
        return None
    require(values.get("OPS_BOARD_MODE") == MODE and values.get("COMPOSE_FILE") == FILES
            and values.get("OPS_BOARD_KUMA_RESTORE_ONLY") == "true"
            and values.get("UPTIME_KUMA_NETWORK") == "frontends"
            and values.get("OPS_BOARD_PROXY_REPLICAS") == "0",
            "Incomplete ARM environment; refuse fallback to wildcard bindings")
    identity(values.get("OPS_BOARD_TAILSCALE_HOSTNAME", ""), values.get("OPS_BOARD_TAILNET_IP", ""))
    require(re.fullmatch(r"sha256:[0-9a-f]{64}", values.get("PLANE_BACKEND_IMAGE", "")),
            "Missing sealed backend ID")
    plane = entries(root / "stacks/plane/plane.env")
    require(plane.get("OPS_BOARD_PROXY_REPLICAS") == "0", "Missing Plane proxy fallback guard")
    check_overrides(values.keys() | plane.keys())
    return values


def ports(name, ip):
    pairs = [(ip, target, published) for target, published in PUBLISHED.get(name, [])]
    if name == "uptime-kuma":
        pairs.append(("127.0.0.1", 3001, 3001))
    return sorted(pairs)


def check_config(root, config, values):
    host, ip = identity(values["OPS_BOARD_TAILSCALE_HOSTNAME"], values["OPS_BOARD_TAILNET_IP"])
    backend = values["PLANE_BACKEND_IMAGE"]
    services = config["services"]
    names = (PINS.keys() - {"plane-backend"}) | ALIAS.keys() | set(BACKENDS)
    require(config.get("name") == "ops-board" and services.keys() == names,
            "Unexpected ARM Compose project/service set")
    for name, service in services.items():
        if name in WRITERS | MIGRATORS:
            profile = "manual-jobs" if name in MIGRATORS else "initialized"
            require(service.get("profiles") == [profile], f"{name}: required startup profile missing")
        expected = backend if name in BACKENDS else reference(ALIAS.get(name, name))
        require(service.get("image") == expected and service.get("platform") == "linux/arm64"
                and service.get("pull_policy") == "never" and service.get("logging") == LOG,
                f"{name}: ARM image, platform, pull or logging contract changed")
        bindings = service.get("ports") or []
        actual = sorted((p.get("host_ip", ""), int(p["target"]), int(p["published"])) for p in bindings)
        require(actual == ports(name, ip) and all(p.get("protocol", "tcp") == "tcp" for p in bindings)
                and not service.get("network_mode"), f"{name}: unexpected network exposure")
        networks = set(service.get("networks", {}))
        require(("frontends" in networks) == (name in PUBLISHED)
                and (name not in ("homepage", "uptime-kuma") or networks == {"frontends"}),
                f"{name}: private frontend network mismatch")
    home = services["homepage"]["environment"]
    require(home["HOMEPAGE_ALLOWED_HOSTS"] == f"{host}:3002,{ip}:3002,homepage:3000"
            and home["HOMEPAGE_VAR_UPTIME_KUMA_INTERNAL_URL"] == "http://uptime-kuma:3001"
            and home["HOMEPAGE_VAR_SIGNOZ_INTERNAL_URL"] == "http://signoz:8080"
            and home["LOG_TARGETS"] == "stdout", "Homepage routing or log destination differs")
    for group, port in (("HOMEPAGE", 3002), ("UPTIME_KUMA_PUBLIC", 3001), ("SIGNOZ", 8080), ("PLANE", 8082)):
        require(home[f"HOMEPAGE_VAR_{group}_URL"] == f"http://{host}:{port}", "Homepage public URL differs")
    require(services["uptime-kuma"].get("profiles") == ["restored-kuma"]
            and config["volumes"][KUMA_VOLUME] == {"name": KUMA_VOLUME, "external": True},
            "Kuma must remain restore-only with a pre-existing volume")
    require(services["proxy"].get("deploy", {}).get("replicas") == 1
            and services["plane-mq"].get("hostname") == "plane-mq"
            and services["api"]["environment"]["WEB_URL"] == f"http://{host}:8082",
            "Plane proxy, public URL or node identity differs")
    for name, source, target, readonly in (
        ("homepage", HOMEPAGE, "/app/config", False),
        ("init-clickhouse", "stacks/signoz/runtime/arm64", "/var/lib/clickhouse/user_scripts", True),
        ("clickhouse", "stacks/signoz/runtime/arm64", "/var/lib/clickhouse/user_scripts", True),
        ("clickhouse", DIAGNOSTICS, "/etc/clickhouse-server/config.d/arm64-diagnostics.xml", True),
        ("clickhouse", "stacks/signoz/maintenance/metric-log-merges.xml",
         "/etc/clickhouse-server/config.d/metric-log-merges.xml", True),
    ):
        mounts = [m for m in services[name]["volumes"] if m["target"] == target]
        require(len(mounts) == 1 and mounts[0]["type"] == "bind"
                and Path(mounts[0]["source"]) == root / source and bool(mounts[0].get("read_only")) == readonly,
                f"{name}: missing or incorrect ARM bind")


def check_container(container, values):
    name = container["Config"]["Labels"]["com.docker.compose.service"]
    expected = values["PLANE_BACKEND_IMAGE"] if name in BACKENDS else PINS[ALIAS.get(name, name)]["id"]
    host = container["HostConfig"]
    log = host["LogConfig"]
    require(container["Image"] == expected and log["Type"] == LOG["driver"]
            and all(log["Config"].get(k) == v for k, v in LOG["options"].items()),
            f"{name}: running image or log configuration differs")
    actual = []
    for target, bindings in (host.get("PortBindings") or {}).items():
        require(target.endswith("/tcp"), f"{name}: unexpected published protocol")
        actual.extend((p["HostIp"], int(target[:-4]), int(p["HostPort"])) for p in bindings)
    require(not host.get("PublishAllPorts") and host.get("NetworkMode") != "host"
            and sorted(actual) == ports(name, values["OPS_BOARD_TAILNET_IP"]),
            f"{name}: live port bindings differ")
