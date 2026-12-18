#!/usr/bin/env python3
"""Guarded, one-way restore to a new, detached volume on the prepared OCI host."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import signal
import sys
import tempfile
import time

from archives import sha256
import arm_contract
from arm_host import GIB, TARGET, check_host, check_space, local_engine
import arm_prepare
from common import MaintenanceError, lock, run
import kuma_bundle as B
from kuma_bundle import require
from kuma_lab import APP, worker_scope
import kuma_restore_policy as policy
import kuma_verifier as verifier
from kuma_volume import KUMA_VOLUME, check_data, destination, launch, run_client, vacant

ROOT = Path(__file__).resolve().parents[2]
MOUNT = Path("/mnt/projects")
WORKER = "kuma_restore.cjs"


def host_preview(root, state):
    B.private(root, directory=True)
    B.private(state, directory=True)
    require(state.resolve() == state == root.with_name(root.name + "-arm64-state"),
            "Unexpected ARM state directory")
    require(not os.getenv("DOCKER_CONTEXT") and not os.getenv("DOCKER_HOST")
            and not any(k.startswith(("UPTIME_KUMA_", "COMPOSE_", "OPS_BOARD_")) for k in os.environ),
            "Remove deployment overrides")
    node = check_host(root, MOUNT, extra=[state, state / "backups"], peak=2 * GIB)
    info = local_engine()
    require(node[0] == "oci-arm" and verifier.IMAGE == B.ARM_IMAGE, "Wrong restore host")
    verifier.preflight()
    arm_prepare.check_ports(node[1], services=("uptime-kuma",))
    for selector in ("name=^/uptime-kuma$", "label=com.docker.compose.service=uptime-kuma"):
        require(not run(["docker", "ps", "-aq", "--filter", selector]).strip(),
                "Existing Kuma container; do not restore")
    vacant(KUMA_VOLUME)
    policy.target_files(root)
    require(not any(state.glob(".kuma-restore-*")) and not os.path.lexists(state / "kuma-staged.json"),
            "Inspect unfinished or previously staged Kuma restore")
    arm_prepare.check_sources(root)
    used = arm_prepare.check(root, state, MOUNT, node)
    require(used + GIB <= TARGET, "Insufficient project headroom for Kuma")
    require(arm_contract.settings(root)["UPTIME_KUMA_ADMIN_USERNAME"] == "", "Expected no target admin")
    return info["ID"], used


def plan_space(used, report):
    size = sum(f["bytes"] for f in report["files"].values())
    # The transferred generation is already counted under the ARM state path.
    # Reserve a further seven generations plus database and scratch allowance.
    projected = GIB + 7 * size
    require(used + projected <= TARGET, "Would exceed the ARM project budget with backup allowance")
    return max(2 * GIB, projected)


def checked_history(db, last):
    require(type(last) is int and last > 0, "Invalid history watermark")
    rows = db.query(f"SELECT * FROM heartbeat WHERE id <= {last} ORDER BY id")
    return hashlib.sha256(json.dumps(rows).encode()).hexdigest()


def verify_import(snap, folder):
    snap.recheck()
    B.verify_files(snap.saved)
    with verifier.verifier(folder, 180) as db:
        require(db.restore(snap.saved / "database.sql") == snap.report, "SQL verification differs")
        policy.paused(db, snap)
        history = checked_history(db, snap.report["last_heartbeat"])
    snap.recheck()
    return history


def check_application(lab, snap, history):
    lab.populate(snap.saved, snap.report)
    db = launch(lab)
    require(db.inspect(lab.folder) == snap.report, "Application changed the imported snapshot")
    policy.paused(db, snap)
    signature = run_client(lab, WORKER, dict(snap.client, repoint=True))["signature"]
    expected = db.inspect(lab.folder)
    require(dict(expected, fingerprint=snap.report["fingerprint"]) == snap.report,
            "History moved during offline configuration")
    lab.stop(APP)
    db = launch(lab, restart=True)
    policy.paused(db, snap)
    require(run_client(lab, WORKER, dict(snap.client, repoint=False)) == {"signature": signature}
            and db.inspect(lab.folder) == expected
            and checked_history(db, expected["last_heartbeat"]) == history,
            "Monitor, status page, history or settings changed through restart")
    check_data(lab, snap.saved)
    lab.stop(APP)
    snap.recheck()
    return expected


def binding(root, engine, snap, history):
    files = (".env", B.REGISTRY, policy.ALERTS, B.KUMA + "/compose.yaml")
    if not snap.drill:
        files += ("compose.yaml", "compose.arm64.yaml")
    return {"source": snap.checksum, "engine": engine, "native": verifier.IMAGE,
            "history": history, "watermark": snap.report["last_heartbeat"],
            "target": {name: sha256(root / name) for name in files}}


def receipt(state, name, values, *, renew=False):
    path = state / name
    with tempfile.TemporaryDirectory(dir=state, prefix=".kuma-restore-") as tmp:
        staged = Path(tmp) / "receipt"
        with staged.open("x") as stream:
            os.fchmod(stream.fileno(), 0o600)
            json.dump({**values, "at": int(time.time())}, stream)
            stream.flush()
            os.fsync(stream.fileno())
        if renew and os.path.lexists(path):
            B.private(path)
            require(path.stat().st_size < 8192 and json.loads(path.read_bytes()).get("source") == values["source"],
                    "Unrecognized verification record")
            os.replace(staged, path)
        else:
            os.link(staged, path)
    B.sync_dir(state)
    return path


def read_verification(path, expected):
    B.private(path)
    require(path.stat().st_size < 8192 and path.resolve() == path, "Invalid verification receipt")
    values = json.loads(path.read_bytes())
    timestamp = values.pop("at")
    require(values == expected and type(timestamp) is int and 0 <= time.time() - timestamp <= 900,
            "Missing, stale or mismatched verification receipt")


def operate(root, state, engine, snap, *, stage=False):
    previous = policy.target_files(root)
    manifest = snap.checksum
    proof = state / ("kuma-verified-" + manifest + ".json")
    require(not os.path.lexists(state / "kuma-staged.json"), "Existing staging evidence; inspect first")
    if stage:
        B.private(proof)
    start = time.monotonic()
    with tempfile.TemporaryDirectory(dir=state, prefix=".kuma-restore-") as path:
        folder = Path(path)
        initial = binding(root, engine, snap, None)
        history = verify_import(snap, folder)
        expected = binding(root, engine, snap, history)
        require(policy.target_files(root) == previous and dict(initial, history=history) == expected,
                "Target changed during verification")
        if not stage:
            receipt(state, proof.name, expected, renew=True)
            print(f"Verified paused source, all 28 tables, status and binding in {time.monotonic()-start:.1f}s. "
                  "No destination volume created.", flush=True)
            return history
        read_verification(proof, expected)
        # No fallback to an existing volume and no way to activate or attach it to a network.
        snap.recheck()
        with destination(folder, drill=snap.drill) as target:
            with worker_scope(target):
                final = check_application(target, snap, history)
            target.detached()
            read_verification(proof, binding(root, engine, snap, history))
            policy.install_private(root, snap, previous)
            target.detached()
            receipt(state, "kuma-staged.json", {"source": manifest, "engine": engine, "history": history,
                                                 "destination": final, "volume": target.volume,
                                                 "marker": target.nonce})
            if snap.drill:
                try:
                    vacant(target.volume)
                except MaintenanceError as error:
                    require("already exists" in str(error), "Unexpected re-entry error")
                else:
                    raise MaintenanceError("Occupied volume did not block re-entry")
                print("Occupied-volume rejection passed.", flush=True)
    print(f"Offline restore checked in {time.monotonic()-start:.1f}s. Nine paused, history matched, "
          "five routes updated. No activation.", flush=True)
    return history


def parse(argv):
    parser = argparse.ArgumentParser(prog="./scripts/restore-kuma.sh", description=__doc__)
    commands = parser.add_subparsers(dest="action")
    commands.add_parser("preview", help="check the prepared target only (default)")
    for action in ("verify", "stage"):
        sub = commands.add_parser(action)
        sub.add_argument("--generation", required=True, help="Exact incoming kuma-... directory name")
        sub.add_argument("--manifest-sha256", required=True, help="Digest recorded on the source")
        sub.add_argument("--last-heartbeat", required=True, type=int, help="Last ID from the paused source")
        if action == "stage":
            sub.add_argument("--confirm", choices=["RESTORE-PAUSED-OCI"], required=True)
    return parser.parse_args(argv)


def main(argv=None):
    args = parse(argv)
    root = ROOT
    state = root.with_name(root.name + "-arm64-state")
    require(root == MOUNT / "ops-board", "Restore is restricted to the prepared OCI checkout")
    B.private(state, directory=True)
    require(state.resolve() == state and MOUNT.is_mount(), "Expected the mounted data disk")
    with lock(state / "maintenance.lock"):
        engine, used = host_preview(root, state)
        if args.action in (None, "preview"):
            print("Preview only: empty native OCI target. No bundle read, restore or activation.")
            return
        require(B.NAME.fullmatch(args.generation), "Expected an exact incoming generation name")
        incoming = state / "kuma-incoming"
        B.private(incoming, directory=True)
        saved = incoming / args.generation
        snap = policy.snapshot(root, saved, args.manifest_sha256, args.last_heartbeat)
        check_space(MOUNT, [saved, root, state], plan_space(used, B.validate(saved)))
        operate(root, state, engine, snap, stage=args.action == "stage")


def interrupted(*_):
    raise MaintenanceError("Restore interrupted; inspect worker and volume before proceeding")


if __name__ == "__main__":
    os.umask(0o077)
    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGHUP, interrupted)
    try:
        main()
    except (Exception, KeyboardInterrupt) as exc:
        message = exc if isinstance(exc, MaintenanceError) else "Check inputs and operator-only state"
        print(f"Stopped: {message}. Do not start Kuma. Keep destination data for review.", file=sys.stderr)
        sys.exit(1)
