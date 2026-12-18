#!/usr/bin/env python3
"""Build and privately seal a version-pinned derived backend; never deploy it."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path.insert(0, str(ROOT / "scripts/maintenance"))
from common import MaintenanceError, docker_json, env_value, lock, outside_repo, run, write_json
import arm_images

BASE = "makeplane/plane-backend@sha256:90032ce088708889b60c00d491897916f4deb882facda27db59fd10fb68729ef"
BASE_ID = "sha256:51968b23ae391bc7f817f3793db7bb09f85eb8b3893d18af5dd99b81ce829f05"


def build_target(info):
    if info["OSType"] == "linux":
        if info["Architecture"] in ("x86_64", "amd64"):
            return "amd64", BASE, BASE_ID
        if info["Architecture"] in ("aarch64", "arm64"):
            return "arm64", arm_images.reference("plane-backend"), arm_images.PINS["plane-backend"]["id"]
    raise MaintenanceError("The backend build requires a native Linux amd64 or arm64 engine")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, help="fresh restricted evidence directory outside repo")
    parser.add_argument("--tag", default="ops-board/plane-backend:v1.4.2-txt-patch-1")
    args = parser.parse_args()
    if not re.fullmatch(r"ops-board/plane-backend:v1\.4\.2-txt-patch-[1-9][0-9]*", args.tag):
        raise MaintenanceError("Derived backend requires an owned version/revision tag")
    output = outside_repo(args.output, ROOT)
    if output.exists():
        raise MaintenanceError("Build evidence directory must be fresh")
    lock_path = outside_repo(env_value(ROOT, "OPS_BOARD_MAINTENANCE_LOCK", str(Path.home() / ".local/state/ops-board/maintenance.lock")), ROOT)
    with lock(lock_path):
        arch, reference, image_id = build_target(docker_json("info"))
        base = docker_json("image", "inspect", reference)[0]
        if (base["Id"] != image_id or base["Architecture"] != arch or base["Os"] != "linux"
                or reference not in (base.get("RepoDigests") or [])):
            raise MaintenanceError("Official backend identity/platform differs from the frozen base")
        if args.tag in run(["docker", "image", "ls", "--format", "{{.Repository}}:{{.Tag}}" ]).split():
            raise MaintenanceError("Derived tag already exists; retain it and choose a new revision")
        output.mkdir(parents=True, mode=0o700)
        sources = {str(path.relative_to(HERE)): hashlib.sha256(path.read_bytes()).hexdigest()
                   for path in [HERE / "Dockerfile", HERE / "apply_patch.py", HERE / "check_patch.py", HERE / "build_backend.py"]}
        write_json(output / "inputs.json", {"base": reference, "base_id": image_id, "architecture": arch,
                                           "tag": args.tag, "sources": sources})
        command = ["docker", "build", "--pull=false", "--network=none", "--platform=linux/" + arch, "--progress=plain",
                   "--build-arg", "PLANE_BACKEND_BASE=" + reference, "--tag", args.tag, str(HERE)]
        with (output / "build.log").open("wb") as log:
            result = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, timeout=600)
        if result.returncode:
            write_json(output / "result.json", {"passed": False, "exit": result.returncode})
            raise MaintenanceError("Derived build failed; restricted build log retained")
        derived = docker_json("image", "inspect", args.tag)[0]
        if derived["Os"] != "linux" or derived["Architecture"] != arch:
            raise MaintenanceError("Derived backend platform differs from the local engine")
        if arch == "arm64":
            arm_images.check_backend(base, derived, derived["Id"])
        for field in ["Env", "Entrypoint", "Cmd", "User", "WorkingDir", "StopSignal", "ExposedPorts", "Volumes"]:
            if base["Config"].get(field) != derived["Config"].get(field):
                raise MaintenanceError("Derived backend changed an unrelated runtime contract")
        layers = base["RootFS"]["Layers"]
        if derived["RootFS"]["Layers"][:len(layers)] != layers:
            raise MaintenanceError("Derived image does not retain the frozen base layers")
        labels = derived["Config"].get("Labels", {})
        if labels.get("org.ops-board.upload-contract") != "empty-mime-sanitized-txt-v1" or labels.get("org.ops-board.upstream-release") != "v1.4.2":
            raise MaintenanceError("Derived image provenance labels differ")
        write_json(output / "result.json", {"passed": True, "tag": args.tag, "image_id": derived["Id"],
                   "base": reference, "base_image_id": image_id, "architecture": arch, "sources": sources,
                   "runtime_config_preserved": True, "base_layers_preserved": True,
                   "shipped_source_tests_in_build_passed": True, "deployment_acceptance": False})
        print(f"Derived backend built and sealed: {derived['Id']}. No deployment performed.")


if __name__ == "__main__":
    os.umask(0o077)
    try:
        main()
    except (MaintenanceError, OSError, subprocess.SubprocessError) as error:
        print(f"ERROR: {error if isinstance(error, MaintenanceError) else 'Backend build failed; restricted evidence retained'}", file=sys.stderr)
        sys.exit(1)
