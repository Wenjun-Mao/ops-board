"""Online backup for the root Ops Board Kuma deployment, never an in-place restore."""

import argparse
from datetime import datetime, timezone
import os
from pathlib import Path
import secrets
import shutil
import signal
import sys
import tempfile

from archives import sha256
import arm_contract
from arm_host import check_space, local_engine
from common import MaintenanceError, docker_json, env_value, lock, outside_repo, run
from deployment import Deployment
import kuma_bundle as bundle
from kuma_bundle import require
from kuma_database import Database, consistent, file_hash
from kuma_verifier import preflight, verifier

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_KEEP = 7
MIB = 1024**2


def live_identity(deployment):
    deployment.inspect()
    require(deployment.project == "ops-board" and deployment.services == ["uptime-kuma"]
            and len(deployment.containers) == 1, "Wrong project or service count")
    c = deployment.containers[0]
    service = deployment.config["services"]["uptime-kuma"]
    state = c["State"]
    env = dict(item.split("=", 1) for item in c["Config"]["Env"] if "=" in item)
    db_settings = {"UPTIME_KUMA_DB_TYPE": "embedded-mariadb", "UPTIME_KUMA_ENABLE_EMBEDDED_MARIADB": "1"}
    mounts = c["Mounts"]
    require(state.get("Running") and not state.get("Restarting") and not state.get("Paused")
            and state.get("Health", {}).get("Status") == "healthy"
            and all(env.get(k) == service.get("environment", {}).get(k) == v for k, v in db_settings.items()),
            "Kuma must be healthy with embedded MariaDB enabled in Compose and live")
    arm = getattr(deployment, "arm64", False)
    image = bundle.ARM_IMAGE if arm else bundle.IMAGE
    reference = bundle.DIGEST if arm else "louislam/uptime-kuma:2.5.5"
    require(c["Image"] == image and service["image"] == reference
            and docker_json("image", "inspect", service["image"])[0]["Id"] == c["Image"]
            and len(mounts) == 1 and mounts[0]["Type"] == "volume"
            and mounts[0]["Destination"] == "/app/data" and mounts[0]["Name"] == "uptime-kuma-data",
            "Review changed Kuma image or storage layout before online backup")
    return c["Id"], state["StartedAt"], c["RestartCount"], mounts, service


def data_paths(identity, timeout):
    prefix = ["docker", "exec", "--workdir", "/app/data", identity]
    top = set(run(prefix + ["find", ".", "-mindepth", "1", "-maxdepth", "1", "-printf", "%f\\0"],
                  timeout=timeout).rstrip("\0").split("\0"))
    paths = sorted(top & bundle.DATA)
    require({"db-config.json", "mariadb", "run"} <= top
            and top <= bundle.DATA | {"mariadb", "run", "error.log"},
            "Kuma data layout changed; review backup file selection")
    require(not run(prefix + ["find", *paths, "!", "-type", "f", "!", "-type", "d", "-print", "-quit"],
                    timeout=timeout), "Unexpected link or special file in Kuma data")
    return paths


def data_export(identity, paths, output, timeout):
    run(["docker", "exec", identity, "tar", "--sort=name", "--format=gnu", "-C", "/app/data",
         "-cf", "-", "--", *paths], output=output, timeout=timeout)


def capacity(db, paths, base, *, mount=None):
    storage = int(db.query("SELECT SUM(data_length+index_length) FROM information_schema.tables "
                           "WHERE table_schema=DATABASE()")[0])
    sizes = run(["docker", "exec", "--workdir", "/app/data", db.identity, "du", "-sb", *paths],
                timeout=db.timeout)
    files = sum(int(line.split("\t", 1)[0]) for line in sizes.splitlines())
    require(0 < storage <= 128 * MIB, "Database size exceeds the tested tmpfs restore budget")
    parent = next(item for item in (base, *base.parents) if item.exists())
    peak = 512 * MIB + 6 * storage + 3 * files
    if mount:
        check_space(mount, [base], peak)
    else:
        require(shutil.disk_usage(parent).free >= peak, "Insufficient backup destination space")


def compare_files(root, work, identity, paths, timeout):
    require(paths == data_paths(identity, timeout), "Kuma file selection changed during capture")
    with tempfile.TemporaryFile(dir=work) as stream:
        data_export(identity, paths, stream, timeout)
        require(file_hash(stream) == sha256(work / "data.tar"), "Kuma data files changed during capture")
    check = work / "config-check.tar"
    bundle.capture_config(root, check)
    require(sha256(check) == sha256(work / "config.tar"), "Kuma config changed during capture")
    check.unlink()


def capture(root, folder, db, paths):
    bundle.capture_config(root, folder / "config.tar")
    with (folder / "data.tar").open("xb") as output:
        data_export(db.identity, paths, output, db.timeout)
    before = db.inspect(folder)
    with (folder / "database.sql").open("xb") as output:
        db.export(output)
    after = db.inspect(folder)
    compare_files(root, folder, db.identity, paths, db.timeout)
    bundle.verify_files(folder)
    return before, after


def create(root, base, keep, timeout, *, preview=False):
    require(2 <= keep <= 90, "Retention must be between 2 and 90 verified backups")
    folder = bundle.destination(base, root)
    bundle.check_interrupted(folder)
    preflight()
    deployment = Deployment(root, "uptime-kuma", "root")
    identity = live_identity(deployment)
    db = Database(identity[0], timeout)
    paths = data_paths(db.identity, timeout)
    mount = Path(deployment.arm_settings["OPS_BOARD_DATA_MOUNT"]) if getattr(deployment, "arm64", False) else None
    capacity(db, paths, folder, mount=mount)
    if preview:
        db.check_contract()
        bundle.kuma_env(root)
        for name in bundle.config_names(root) - {bundle.ENV}:
            bundle.config_input(root, name)
        count = len(bundle.generations(folder)) if folder.exists() else 0
        print(f"Preview only: {folder}; {count} existing, retain {keep} after successful verification.")
        print("One online MariaDB dump, private config and data files, isolated import, cleanup. No live stop.")
        return
    start = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    name = f"kuma-{start}-{secrets.token_hex(6)}"
    revision = run(["git", "-C", str(root), "rev-parse", "HEAD"]).strip()
    folder = bundle.destination(base, root, create=True)
    with bundle.staging(folder) as work:
        before, after = capture(root, work, db, paths)
        sealed = bundle.artifacts(work)
        with verifier(folder, timeout) as test:
            report = test.restore(work / "database.sql")
        consistent(before, after, report)
        require(live_identity(deployment) == identity, "Live Kuma changed during verification")
        require(bundle.artifacts(work) == sealed, "Backup changed during restore verification")
        final = bundle.publish(work, name, report, revision, image=deployment.containers[0]["Image"])
    print(f"Verified online backup: {final}", flush=True)
    describe(report)
    retired = bundle.retire(folder, final, keep)
    print(f"Retention: keep {keep}; retired {retired} verified online backup(s).")
    return final


def recheck(root, base, backup, timeout):
    folder = bundle.destination(base, root)
    if backup:
        saved = Path(backup).expanduser().absolute()
        require(saved.parent == folder, "Select a managed backup under the configured root")
    else:
        require(folder.exists(), "Online backup directory does not exist")
        candidates = bundle.generations(folder)
        require(candidates, "No online backups found")
        saved = candidates[0]
    original = bundle.validate(saved)
    settings = arm_contract.settings(root)
    if settings:
        budget = 512 * MIB + sum(f["bytes"] for f in original["files"].values())
        check_space(Path(settings["OPS_BOARD_DATA_MOUNT"]), [saved], budget)
    preflight()
    bundle.verify_files(saved)
    with verifier(folder, timeout) as test:
        restored = test.restore(saved / "database.sql")
    require(restored == original["verification"] and bundle.validate(saved) == original,
            "Rechecked backup differs from original restore evidence")
    print(f"Verified saved online backup: {saved}")
    describe(restored)


def describe(report):
    print("Restored: tables={tables}, users={users}, monitors={monitors}, bindings={bindings}, "
          "heartbeats={heartbeats}. SQL round trip matched.".format(**report))


def main(argv=None):
    parser = argparse.ArgumentParser(prog="./scripts/backup-kuma.sh", description=__doc__)
    parser.add_argument("operation", nargs="?", choices=["preview", "create", "verify"], default="preview")
    parser.add_argument("--backup-root", help="Absolute parent of the private kuma-online directory")
    parser.add_argument("--backup", help="Exact managed generation for verify; default is newest")
    parser.add_argument("--keep", type=int, help="2..90 verified backups, default 7")
    parser.add_argument("--timeout-sec", type=int, default=180, help="Per-command timeout (70..900)")
    parser.add_argument("--dry-run", action="store_true", help="Preview a create without writing backups")
    args = parser.parse_args(argv)
    require(70 <= args.timeout_sec <= 900, "Timeout must be between 70 and 900 seconds")
    require(not args.backup or args.operation == "verify", "--backup requires verify")
    require(args.operation != "verify" or (args.keep is None and not args.dry_run),
            "verify does not accept --keep or --dry-run")
    base = args.backup_root or env_value(ROOT, "OPS_BOARD_BACKUP_ROOT", str(Path.home() / "ops-board-backups"))
    default_lock = str(Path.home() / ".local/state/ops-board/maintenance.lock")
    location = outside_repo(env_value(ROOT, "OPS_BOARD_MAINTENANCE_LOCK", default_lock), ROOT)
    settings = arm_contract.settings(ROOT)
    if settings:
        check_space(Path(settings["OPS_BOARD_DATA_MOUNT"]),
                    [ROOT, Path(base), location, Path(local_engine()["DockerRootDir"])], 512 * MIB)
    with lock(location):
        if args.operation == "verify":
            recheck(ROOT, base, args.backup, args.timeout_sec)
        else:
            keep = args.keep if args.keep is not None else int(
                env_value(ROOT, "OPS_BOARD_KUMA_BACKUP_KEEP", str(DEFAULT_KEEP)))
            create(ROOT, base, keep, args.timeout_sec, preview=args.operation == "preview" or args.dry_run)


def interrupted(signum, _frame):
    raise MaintenanceError(f"Interrupted by signal {signum}; clean up verification")


if __name__ == "__main__":
    os.umask(0o077)
    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGINT, interrupted)
    try:
        main()
    except Exception as error:
        message = error if isinstance(error, MaintenanceError) else "Backup validation failed; details suppressed"
        print(f"ERROR: {message}", file=sys.stderr)
        sys.exit(1)
