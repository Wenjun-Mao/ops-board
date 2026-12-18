#!/usr/bin/env python3
"""Preview or run an offline AMD64 -> ARM64 -> AMD64 synthetic Kuma drill."""

import argparse
import base64
from contextlib import contextmanager
import json
from pathlib import Path
import re
import secrets
import select
import shlex
import subprocess
import sys
import time
from urllib.parse import urlsplit

from common import MaintenanceError
from kuma_bundle import require
from kuma_lab import ALIASES

HERE = Path(__file__).resolve().parent
BOOTSTRAP = HERE.parents[1] / "stacks/uptime-kuma/bootstrap"
SOURCES = """
archives.py common.py cleanup.py arm_config.py arm_contract.py arm_host.py arm_images.py
arm64-images.json credentials.py deployment.py overlay_sources.py overlays.py
kuma_online.py kuma_bundle.py kuma_verifier.py kuma_database.py
kuma_lab.py kuma_drill_host.py kuma_fixture.cjs arm_prepare.py arm_storage.py
kuma_volume.py kuma_restore.py kuma_restore_policy.py kuma_restore.cjs
telegram_provider.py
""".split()

# Bootstrap over stdin. No repository sync, remote checkout updates or credentials.
BOOT = """
import contextlib, json, os, sys, tempfile
from pathlib import Path
os.umask(0o077)
role = sys.argv[1]
base = Path('/mnt/projects') if role == 'target' else Path.home()
if role == 'target' and not base.is_mount():
    sys.exit('Missing ARM data disk')
with tempfile.TemporaryDirectory(prefix='.ops-kuma-drill-', dir=base) as tmp:
    folder = Path(tmp)
    code = folder / 'scripts' / 'maintenance'
    code.mkdir(parents=True)
    for name, data in json.loads(input()).items():
        if Path(name).name != name or name in ('.', '..'):
            sys.exit('Invalid module name')
        with (code / name).open('x') as output:
            output.write(data)
    sys.path.insert(0, str(code))
    from common import MaintenanceError
    from kuma_drill_host import serve
    with contextlib.redirect_stdout(sys.stderr):
        try:
            serve(folder, role)
        except MaintenanceError as error:
            import traceback
            frames = traceback.extract_tb(error.__traceback__)
            print(' > '.join(f'{Path(f.filename).name}:{f.lineno}' for f in frames), file=sys.stderr)
            sys.exit(str(error))
"""


def synthetic():
    sys.path.insert(0, str(BOOTSTRAP))
    import alert_policy as alerts
    import bootstrap as kuma

    config = kuma.load_bootstrap_config(BOOTSTRAP / "monitors.yaml")
    spark, alias = alerts.policy(config)
    require(spark.id == "spark-h3-gateway" and spark.max_retries == 5, "Unexpected alert opt-in")
    pair = {"bot_token": "123456:" + secrets.token_hex(20), "chat_id": 1234567}
    owner = {"name": alerts.PREFIX + secrets.token_hex(12), "id": 1, "project": spark.id,
             "monitor": 7, "before": 0, "after": 5}
    channel = alerts.provider(owner["name"], pair, owner["monitor"], alias)
    channel["telegramServerUrl"] = "http://127.0.0.1:18080"
    monitors = []

    def monitor(number, payload, frontend=None):
        payload.update(interval=1, retryInterval=1)
        monitors.append({"id": number, "payload": payload, "frontend": frontend})

    for m in config.monitors:
        if not m.optional:
            require(m.frontend_url and urlsplit(m.url).hostname == ALIASES[0]
                    and urlsplit(m.frontend_url).hostname in ALIASES[1:], "Unexpected core route")
            monitor(1 + len(monitors), kuma.build_monitor_payload(m), m.frontend_url)
    require(len(monitors) == 5, "Expected five core monitors")
    loopback = channel["telegramServerUrl"]
    payload = kuma.build_project_monitor_payload(spark.model_copy(update={"url": loopback + "/gateway"}))
    payload["notificationIDList"] = {"1": True}
    monitor(owner["monitor"], payload)
    for number in (8, 9, 10):
        manual = kuma.MonitorDefinition(name=f"Manual {number}", url=f"{loopback}/manual/{number}")
        monitor(number, kuma.build_monitor_payload(manual))
    return {"monitors": monitors, "owner": owner, "channel": channel, "pair": pair, "alias": alias,
            "user": "rehearsal", "password": secrets.token_hex(24),
            "file": base64.b64encode(secrets.token_bytes(512)).decode(),
            "page": kuma._build_status_page_config(config.status_page, {})}


def code():
    inputs = {name: (BOOTSTRAP if name == "telegram_provider.py" else HERE) / name for name in SOURCES}
    require(all(p.is_file() and not p.is_symlink() for p in inputs.values()),
            "Missing or linked drill source")
    return {name: path.read_text() for name, path in inputs.items()}


def host(value):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", value):
        raise argparse.ArgumentTypeError("Use an SSH host alias without options")
    return value


def exchange(process, request):
    process.stdin.write(json.dumps(request, separators=(",", ":")).encode() + b"\n")
    process.stdin.flush()
    require(select.select([process.stdout], [], [], 360)[0], "Rehearsal worker timed out")
    line = process.stdout.readline(16 * 1024**2)
    require(line.endswith(b"\n"), "No complete response from host worker")
    return json.loads(line)


@contextmanager
def worker(name, role):
    command = ["ssh", "-T", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
               "-o", "ConnectTimeout=10", "-o", "ServerAliveInterval=15", "-o",
               "ServerAliveCountMax=3", "-o", "ClearAllForwardings=yes", host(name),
               shlex.join(["python3", "-IB", "-c", BOOT, role])]
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as process:
        try:
            identity = exchange(process, code())["engine"]
            print(f"{role} host: native engine, pinned image, capacity and lock checked", flush=True)
            yield identity, lambda op, **args: exchange(process, dict(args, op=op))
        finally:
            process.stdin.close()
            try:
                require(process.wait(timeout=250) == 0, f"Check {role} worker output and cleanup")
            except subprocess.TimeoutExpired:
                process.terminate()
                raise MaintenanceError(f"Confirm {role} host cleanup before retrying") from None


def rehearse(source, target, *, run=False, qualify=False):
    require(source != target, "Two distinct SSH hosts required")
    cfg = synthetic()
    if qualify:
        import yaml

        cfg["qualify"] = True
        registry = yaml.safe_load((BOOTSTRAP / "monitors.yaml").read_bytes())
        for m in registry["monitors"]:
            m.pop("frontend_url", None)
        registry["project_monitors"][0]["url"] = cfg["monitors"][5]["payload"]["url"]
        cfg["registry"] = registry
    with worker(source, "source") as (amd_id, amd), worker(target, "target") as (arm_id, arm):
        require(amd_id and arm_id and amd_id != arm_id, "Same engine refused")
        if not run:
            if qualify:
                arm("preview")
            print("Preview only: 9 synthetic monitors, loopback delivery, no live backup inputs.")
            return
        if qualify:
            arm("preview")
            started = time.monotonic()
            forward = amd("source", config=cfg)
            require(amd("check")["beats"] == [forward["beats"]], "Source fence lost")
            middle = time.monotonic()
            staged = arm("qualify", config=cfg, packet=forward)
            require(staged == {"beats": forward["beats"], "history": forward["history"]}
                    and amd("check")["beats"] == [forward["beats"]], "History or fence lost")
            print(f"Synthetic source and capture {middle-started:.1f}s; forward qualification "
                  f"{time.monotonic()-middle:.1f}s; {staged['beats']} heartbeats.")
            return
        forward = amd("source", config=cfg)
        require(amd("check")["beats"] == [forward["beats"]], "Source fence lost")
        reverse = arm("target", config=cfg, packet=forward)
        require(amd("check")["beats"] == [forward["beats"]], "Source polled during handoff")
        require(arm("check")["beats"] == [reverse["beats"]], "Target fence lost")
        rollback = amd("rollback", config=cfg, packet=reverse)
        require(arm("check")["beats"] == [reverse["beats"]], "Target polled during rollback")
        require(amd("check")["beats"] == [forward["beats"], rollback["beats"]], "Source fence lost")
        require(forward["beats"] < reverse["beats"] < rollback["beats"], "History did not advance")
    print("Synthetic handoff, rollback, notification isolation and cleanup passed.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=host, help="AMD64 SSH alias")
    parser.add_argument("--target", required=True, type=host, help="ARM64 SSH alias")
    parser.add_argument("--run", action="store_true", help="Create and remove temporary offline fixtures")
    parser.add_argument("--qualify-restore", action="store_true", help="Exercise the guarded staging path")
    args = parser.parse_args()
    try:
        rehearse(args.source, args.target, run=args.run, qualify=args.qualify_restore)
    except (MaintenanceError, OSError, ValueError) as exc:
        print(str(exc) if isinstance(exc, MaintenanceError) else "Drill transport or input failure", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
