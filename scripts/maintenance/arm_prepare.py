#!/usr/bin/env python3
"""Prepare the separate ARM checkout. No service start, restore, or cutover."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys

import arm_config as config
import arm_contract as contract
import arm_images as images
from arm_host import GIB, PEAK, check_host, check_space, require
from arm_storage import report
from common import MaintenanceError, docker_json, lock, run
from deployment import Deployment

ROOT = Path(__file__).resolve().parents[2]
PATCH = "stacks/plane/maintenance/backend-patch/build_backend.py"


def check_sources(root):
    # Even under a private checkout, the collector (uid 10001) and ClickHouse
    # need to read their individual non-secret bind-mounted files.
    for name in ("lifecycle/launch-collector.sh", "maintenance/collector-v0.144.6-plus.yaml",
                 "maintenance/opamp.yaml", "maintenance/metric-log-merges.xml",
                 "maintenance/arm64-diagnostics.xml", "common/clickhouse/cluster.xml",
                 "common/clickhouse/users.xml", "common/clickhouse/config.xml",
                 "common/clickhouse/custom-function.xml"):
        source = root / "stacks/signoz" / name
        require(source.is_file() and source.resolve() == source and source.stat().st_mode & 0o004,
                f"Make this tracked non-secret bind readable by its container: stacks/signoz/{name}")


def check_empty():
    require(not run(["docker", "ps", "-aq", "--filter", "label=com.docker.compose.project=ops-board"]),
            "Existing Ops Board project found; use check, not fresh preparation")
    names = {"signoz-clickhouse", "signoz-zookeeper-1", "signoz", "signoz-init-clickhouse",
             "signoz-telemetrystore-migrator", "signoz-otel-collector", "uptime-kuma", "homepage"}
    require(not names.intersection(run(["docker", "ps", "-a", "--format", "{{.Names}}"]).split()),
            "An existing container occupies an Ops Board name")
    volumes = run(["docker", "volume", "ls", "-q"]).split()
    require(not any(s.startswith(("plane_", "signoz-", "uptime-kuma-data")) for s in volumes),
            "Existing Plane, SigNoz or Kuma volume; do not initialize over prior data")
    networks = run(["docker", "network", "ls", "--format", "{{.Name}}"]).split()
    require(not any(s.startswith(("ops-board_", "signoz-net")) for s in networks),
            "Existing Ops Board network; do not reuse another project's resources")


def check_ports(ip, *, services=contract.PUBLISHED):
    planned = {(addr, port) for name in services for addr, _, port in contract.ports(name, ip)}

    def available(addr, port):
        addr = addr.split("%", 1)[0].strip("[]").removeprefix("::ffff:")
        require(not any(port == n and addr in ("", "*", "::", "0.0.0.0", host) for host, n in planned),
                f"TCP port {port} conflicts with a planned ARM binding; leave the existing service alone")

    for line in run(["ss", "-H", "-ltn"]).splitlines():
        addr, port = line.split()[3].rsplit(":", 1)
        available(addr, int(port))
    # Docker may publish through NAT without a listening userland proxy.
    ids = run(["docker", "ps", "-q"]).split()
    if ids:
        rows = run(["docker", "inspect", "--format", "{{json .NetworkSettings.Ports}}", *ids])
        for row in rows.splitlines():
            for key, bindings in (json.loads(row) or {}).items():
                if key.endswith("/tcp"):
                    for binding in bindings or []:
                        available(binding["HostIp"], int(binding["HostPort"]))


def pull(root, mount):
    for name in images.PINS:
        check_space(mount, [root], PEAK)
        ref = images.reference(name)
        run(["docker", "pull", "--quiet", "--platform=linux/arm64", ref], timeout=900)
        images.check_pin(name, docker_json("image", "inspect", ref)[0])
        print(f"Verified linux/arm64: {name}", flush=True)


def build(root, state):
    output = state / "backend"
    if not output.exists():
        # build_backend.py takes its own lock. Use the checkout's future lock.
        env = dict(os.environ, OPS_BOARD_MAINTENANCE_LOCK=str(state / "maintenance.lock"))
        run([sys.executable, str(root / PATCH), "--output", str(output)], timeout=750, env=env)
    require(output.resolve() == output and (output / "result.json").is_file(),
            "Incomplete or linked build evidence; inspect it before retrying")
    return config.sealed_backend(root, output)


def check(root, state, mount, node):
    d = Deployment(root)
    require(d.arm64, "Expected a prepared ARM checkout")
    env = d.arm_settings
    require((env["OPS_BOARD_TAILSCALE_HOSTNAME"], env["OPS_BOARD_TAILNET_IP"]) == node
            and env["OPS_BOARD_DATA_MOUNT"] == str(mount)
            and env["OPS_BOARD_BACKUP_ROOT"] == str(state / "backups")
            and env["OPS_BOARD_MAINTENANCE_LOCK"] == str(state / "maintenance.lock"),
            "ARM host, data mount, maintenance lock or backup path drift")
    backend = config.sealed_backend(root, state / "backend")
    require(env["PLANE_BACKEND_IMAGE"] == backend, "Sealed native backend ID differs")
    installed = images.inspect_images(backend)
    helper = root / config.HELPER
    require(helper.resolve() == helper and os.access(helper, os.X_OK)
            and sha256(helper.read_bytes()).hexdigest() == config.HELPER_SHA,
            "Missing or modified histogram executable")
    for name, expected in config.homepage_files(root).items():
        require((root / name).read_bytes() == expected, "ARM Homepage inputs differ from tracked templates")
    for name in (".env", "stacks/plane/plane.env", "secrets/signoz_jwt_secret"):
        path = root / name
        require(path.is_file() and path.resolve() == path and path.stat().st_uid == os.getuid()
                and not path.stat().st_mode & 0o077, "Missing or unsafe ARM configuration file")
    resolved = d.resolve_config()
    total = report(root, state, resolved, installed)
    print("ARM Compose, private bindings, logging, histogram and image checks passed. No services started.")
    return total


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["preview", "pull", "prepare", "check"], nargs="?", default="preview")
    parser.add_argument("--mount", type=Path, help="separate data filesystem (default /mnt/projects)")
    args = parser.parse_args(argv)
    os.umask(0o077)
    root = ROOT
    existing = contract.settings(root)
    mount = args.mount or Path((existing or {}).get("OPS_BOARD_DATA_MOUNT", "/mnt/projects"))
    state = root.with_name(root.name + "-arm64-state")
    require(re.fullmatch(r"/[a-zA-Z0-9_./-]+", str(state)), "Use a plain Unix checkout path")
    contract.check_overrides(contract.entries(root / ".env.example").keys()
                             | contract.entries(root / "stacks/plane/plane.env.example").keys()
                             | {"OPS_BOARD_MODE", "OPS_BOARD_TAILNET_IP", "OPS_BOARD_DATA_MOUNT",
                                "OPS_BOARD_MAINTENANCE_LOCK", "OPS_BOARD_PROXY_REPLICAS",
                                "OPS_BOARD_KUMA_RESTORE_ONLY", "UPTIME_KUMA_NETWORK"})
    node = check_host(root, mount, extra=[state, state / "backups", state / "backend"],
                      peak=0 if args.action == "check" else PEAK)
    check_sources(root)
    if state.exists():
        require(state.is_dir() and state.stat().st_uid == os.getuid() and not state.stat().st_mode & 0o077,
                "Use a private operator-owned ARM state directory")
    if args.action == "check":
        check(root, state, mount, node)
        return
    config.fresh(root)
    check_empty()
    check_ports(node[1])
    if args.action == "preview":
        print(f"Preview: {len(images.PINS)} native images, sealed backend and fresh ARM configuration.")
        print(f"Target {node[0]}; private state: {state}. No pulls, writes, service starts or restores.")
        return
    state.mkdir(mode=0o700, exist_ok=True)
    if args.action == "pull":
        with lock(state / "maintenance.lock"):
            pull(root, mount)
        return
    backend = build(root, state)
    with lock(state / "maintenance.lock"):
        check_space(mount, [state, root], 4 * GIB)
        images.inspect_images(backend)
        config.initialize(root, *node, mount, state, backend)
        check(root, state, mount, node)
    print("Kuma is excluded until a separate restore. Keep the source notifier running.")


if __name__ == "__main__":
    try:
        main()
    except (MaintenanceError, OSError, KeyError, TypeError, ValueError, subprocess.SubprocessError) as error:
        print(f"ERROR: {error if isinstance(error, MaintenanceError) else 'Check ARM inputs; details suppressed'}",
              file=sys.stderr)
        sys.exit(1)
