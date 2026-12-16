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

BASE = "makeplane/plane-backend@sha256:90032ce088708889b60c00d491897916f4deb882facda27db59fd10fb68729ef"
BASE_ID = "sha256:51968b23ae391bc7f817f3793db7bb09f85eb8b3893d18af5dd99b81ce829f05"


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
        base = docker_json("image", "inspect", BASE)[0]
        if base["Id"] != BASE_ID or base["Architecture"] != "amd64" or base["Os"] != "linux" or BASE not in base.get("RepoDigests", []):
            raise MaintenanceError("Official backend identity/platform differs from the frozen base")
        if args.tag in run(["docker", "image", "ls", "--format", "{{.Repository}}:{{.Tag}}" ]).split():
            raise MaintenanceError("Derived tag already exists; retain it and choose a new revision")
        output.mkdir(parents=True, mode=0o700)
        sources = {str(path.relative_to(HERE)): hashlib.sha256(path.read_bytes()).hexdigest()
                   for path in [HERE / "Dockerfile", HERE / "apply_patch.py", HERE / "check_patch.py", HERE / "build_backend.py"]}
        write_json(output / "inputs.json", {"base": BASE, "base_id": BASE_ID, "tag": args.tag, "sources": sources})
        command = ["docker", "build", "--pull=false", "--network=none", "--platform=linux/amd64", "--progress=plain",
                   "--build-arg", "PLANE_BACKEND_BASE=" + BASE, "--tag", args.tag, str(HERE)]
        with (output / "build.log").open("wb") as log:
            result = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, timeout=600)
        if result.returncode:
            write_json(output / "result.json", {"passed": False, "exit": result.returncode})
            raise MaintenanceError("Derived build failed; restricted build log retained")
        derived = docker_json("image", "inspect", args.tag)[0]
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
                   "base": BASE, "base_image_id": BASE_ID, "architecture": "amd64", "sources": sources,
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
