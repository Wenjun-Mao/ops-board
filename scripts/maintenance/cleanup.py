#!/usr/bin/env python3
"""Remove explicitly selected, stopped temporary Docker projects, never archives."""

import argparse
import json
import os
from pathlib import Path
import re
import sys

from common import MaintenanceError, docker_json, lock, run


PROJECT = re.compile(r"ops-board-(?:rehearsal|mountprobe)-[a-z0-9][a-z0-9-]*")
LABEL = "com.docker.compose.project"


def labels(resource):
    return resource.get("Labels") or resource.get("Config", {}).get("Labels") or {}


def volume_owner(volume):
    owners = {labels(volume).get(key) for key in (LABEL, "ops-board.recovery")} - {None}
    if len(owners) > 1:
        raise MaintenanceError("Volume has conflicting ownership labels")
    return next(iter(owners), None)


def volume_signature(volume):
    return {
        "created": volume.get("CreatedAt"), "driver": volume.get("Driver"),
        "options": bool(volume.get("Options")), "owner": volume_owner(volume),
        "anonymous": "com.docker.volume.anonymous" in labels(volume)
                     and bool(re.fullmatch(r"[a-f0-9]{64}", volume["Name"])),
    }


def check_volumes(plan, data):
    expected = plan["volume_signatures"]
    current = {v["Name"]: volume_signature(v) for v in data["volumes"] if v["Name"] in expected}
    if current != expected:
        raise MaintenanceError("Selected volume identity or ownership changed after planning")


def inventory():
    def inspect(kind, listing):
        ids = run(["docker", *listing]).split()
        return docker_json(*kind, *sorted(set(ids))) if ids else []

    return {
        "containers": inspect(["inspect"], ["ps", "-aq", "--no-trunc"]),
        "volumes": inspect(["volume", "inspect"], ["volume", "ls", "-q"]),
        "networks": inspect(["network", "inspect"], ["network", "ls", "-q", "--no-trunc"]),
        "images": inspect(["image", "inspect"], ["image", "ls", "-aq", "--no-trunc"]),
    }


def container_signature(container):
    state = container["State"]
    return {
        "id": container["Id"], "image": container["Image"], "name": container["Name"],
        "project": labels(container).get(LABEL),
        "status": state["Status"], "started": state.get("StartedAt"),
        "running": state.get("Running"), "restarting": state.get("Restarting"),
        "paused": state.get("Paused"), "restarts": container.get("RestartCount"),
        # Docker can enumerate identical mounts in a different order on each inspect.
        "mounts": sorted(container.get("Mounts", []), key=lambda m: json.dumps(m, sort_keys=True)),
        "networks": sorted([name, value.get("NetworkID")] for name, value in
                           container.get("NetworkSettings", {}).get("Networks", {}).items()),
    }


def plan_cleanup(data, projects, artifact_roots, *, remove_images=False, keep_images=(),
                 image_refs=(), orphan_volumes=(), retain_kuma=None):
    projects = set(projects)
    if not projects or any(not PROJECT.fullmatch(project) for project in projects):
        raise MaintenanceError("Select explicit rehearsal/mountprobe projects; live projects are forbidden")
    roots = [Path(root).expanduser().resolve() for root in artifact_roots]
    if not roots or any(root in (Path("/"), Path.home()) for root in roots):
        raise MaintenanceError("Explicit, restricted temporary artifact roots are required")
    candidates = [c for c in data["containers"] if labels(c).get(LABEL) in projects]
    actual_volumes = {v["Name"]: v for v in data["volumes"]}
    orphan_owners = set()
    mounted = {m["Name"] for c in data["containers"] for m in c.get("Mounts", []) if m["Type"] == "volume"}
    for name in orphan_volumes:
        volume = actual_volumes.get(name)
        if not volume or name in mounted or volume_owner(volume) not in projects:
            raise MaintenanceError("Explicit orphan volume is missing, mounted, or not owned by a selected project")
        orphan_owners.add(volume_owner(volume))
    found = {labels(c).get(LABEL) for c in candidates}
    if found | orphan_owners != projects:
        raise MaintenanceError("Selected project is missing; inspect current inventory before retrying")
    for container in candidates:
        state = container["State"]
        if (state["Status"] not in ("created", "exited") or state.get("Running")
                or state.get("Paused") or state.get("Restarting")):
            raise MaintenanceError("Selected project has a running or unsettled container; stop it explicitly first")
        sources = labels(container).get("com.docker.compose.project.config_files", "").split(",")
        if any(not source or not Path(source).is_absolute() or not any(
                root in Path(source).resolve().parents for root in roots) for source in sources):
            raise MaintenanceError("Container Compose provenance is outside the approved artifact roots")
    ids = {c["Id"] for c in candidates}
    outside = [c for c in data["containers"] if c["Id"] not in ids]
    volumes = {m["Name"] for c in candidates for m in c.get("Mounts", []) if m["Type"] == "volume"}
    # Only projects with verified container provenance can expand to owned resources.
    volumes.update(orphan_volumes)
    volumes.update(name for name, volume in actual_volumes.items() if volume_owner(volume) in found)
    # A restore worker owns the containers, never its external destination.
    # This private mode can select fewer resources only: no volume/image/network deletion.
    if retain_kuma is not None:
        name, nonce = retain_kuma
        volume = actual_volumes.get(name)
        require_owner = ({"ops-board"} if name == "uptime-kuma-data" else
                         {name.removesuffix("_scratch")} if re.fullmatch(
                             r"ops-board-rehearsal-kuma-target-[a-f0-9]{20}_scratch", name) else set())
        if (len(projects) != 1 or not re.fullmatch(
                r"ops-board-rehearsal-kuma-stage-[a-f0-9]{20}", next(iter(projects)))
                or not volume or volume_owner(volume) not in require_owner
                or not re.fullmatch("[a-f0-9]{32}", nonce)
                or labels(volume).get("ops-board.kuma-restore") != nonce
                or volumes != {name} or orphan_volumes or remove_images
                or any(m.get("Name") == name for c in outside for m in c.get("Mounts", []))
                or any(labels(n).get(LABEL) in found for n in data["networks"])):
            raise MaintenanceError("Cannot prove exclusive restore worker and retained Kuma volume")
        volumes.remove(name)
    shared = {m["Name"] for c in outside for m in c.get("Mounts", []) if m["Type"] == "volume"}
    if volumes & shared:
        raise MaintenanceError("Selected volume is shared with a protected container")
    signatures = {}
    for name in volumes:
        volume = actual_volumes.get(name)
        if not volume or volume.get("Driver") != "local" or volume.get("Options"):
            raise MaintenanceError("Volume is missing or externally backed")
        signature = volume_signature(volume)
        if signature["owner"] is None:
            if not signature["anonymous"]:
                raise MaintenanceError("Unowned mounted volume lacks native anonymous-volume evidence")
        elif signature["owner"] not in found and name not in orphan_volumes:
            raise MaintenanceError("Volume is owned by another project")
        signatures[name] = signature
    networks = []
    for network in data["networks"]:
        if labels(network).get(LABEL) not in found:
            continue
        if network["Name"] in ("bridge", "host", "none") or set(network.get("Containers") or {}) - ids:
            raise MaintenanceError("Selected network is builtin or has protected endpoints")
        networks.append(network["Id"])
    image_ids = {c["Image"] for c in candidates} - {c["Image"] for c in outside} - set(keep_images)
    used_refs = {c["Config"]["Image"] for c in candidates}
    retired_tags = {tag for image in data["images"] if image["Id"] in image_ids
                    for tag in image.get("RepoTags") or []}
    if set(image_refs) - retired_tags:
        raise MaintenanceError("Explicit image tag is not an exclusive selected-project image")
    used_refs.update(image_refs)
    images, skipped_images = [], []
    for image in data["images"]:
        if image["Id"] not in image_ids or not remove_images:
            continue
        tags = image.get("RepoTags") or []
        if any(tag not in used_refs or re.search(r"(?:backup|rollback|checkpoint)", tag, re.I) for tag in tags):
            skipped_images.append(image["Id"])
        else:
            images.append({"id": image["Id"], "refs": sorted(tags) or [image["Id"]]})
    return {
        "projects": sorted(projects), "containers": sorted(ids), "volumes": sorted(volumes),
        "volume_signatures": signatures,
        "networks": sorted(networks), "images": sorted(images, key=lambda item: item["id"]),
        "skipped_images": sorted(skipped_images),
        "protected": sorted((container_signature(c) for c in outside), key=lambda c: c["id"]),
        "selected": sorted((container_signature(c) for c in candidates), key=lambda c: c["id"]),
    }


def check_protected(plan, data):
    expected = {c["id"]: c for c in plan["protected"]}
    current = {c["Id"]: container_signature(c) for c in data["containers"]
               if c["Id"] in expected}
    if current != expected:
        raise MaintenanceError("Protected container identity, mounts, networks, or lifecycle changed")


def execute_cleanup(plan, read_inventory=inventory, command=run):
    before = read_inventory()
    check_protected(plan, before)
    check_volumes(plan, before)
    selected_ids = set(plan["containers"])
    selected = sorted((container_signature(c) for c in before["containers"]
                       if c["Id"] in selected_ids), key=lambda c: c["id"])
    if selected != plan["selected"]:
        raise MaintenanceError("Selected containers changed after planning")
    # No force flags: Docker independently refuses running/in-use resources.
    for kind, values in [("container", plan["containers"]), ("volume", plan["volumes"]),
                         ("network", plan["networks"])]:
        current = read_inventory()
        check_protected(plan, current)
        if kind == "volume":
            check_volumes(plan, current)
            if any(m.get("Name") in values for c in current["containers"] for m in c.get("Mounts", [])):
                raise MaintenanceError("A selected volume acquired a consumer; remaining cleanup refused")
        if kind == "network":
            if any(n.get("Containers") for n in current["networks"] if n["Id"] in values):
                raise MaintenanceError("A selected network acquired an endpoint; remaining cleanup refused")
        if values:
            command(["docker", kind, "rm", *values], timeout=600)
    for image in plan["images"]:
        current = read_inventory()
        check_protected(plan, current)
        actual = next((i for i in current["images"] if i["Id"] == image["id"]), None)
        if actual is None:
            continue
        if any(c["Image"] == image["id"] for c in current["containers"]):
            raise MaintenanceError("A selected image acquired a consumer; remaining cleanup refused")
        actual_refs = sorted(actual.get("RepoTags") or []) or [actual["Id"]]
        if actual_refs != image["refs"]:
            raise MaintenanceError("Selected image tags changed after planning")
        for ref in image["refs"]:
            command(["docker", "image", "rm", ref], timeout=600)
    after = read_inventory()
    check_protected(plan, after)
    if (selected_ids & {c["Id"] for c in after["containers"]}
            or set(plan["volumes"]) & {v["Name"] for v in after["volumes"]}
            or set(plan["networks"]) & {n["Id"] for n in after["networks"]}
            or {i["id"] for i in plan["images"]} & {i["Id"] for i in after["images"]}):
        raise MaintenanceError("Cleanup incomplete; inspect remaining selected resources")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", action="append", required=True, help="exact temporary project; repeatable")
    parser.add_argument("--artifact-root", action="append", required=True, help="approved Compose provenance root")
    parser.add_argument("--remove-images", action="store_true", help="also remove exclusively used rehearsal images")
    parser.add_argument("--keep-image", action="append", default=[], help="immutable tooling/rollback image ID to retain")
    parser.add_argument("--image-ref", action="append", default=[], help="explicitly reviewed retired tag when containers use image IDs")
    parser.add_argument("--orphan-volume", action="append", default=[], help="reviewed labelled volume when project containers are already gone")
    parser.add_argument("--apply", action="store_true", help="delete selected resources; default is preview only")
    args = parser.parse_args(argv)
    os.umask(0o077)
    lock_path = os.environ.get("OPS_BOARD_MAINTENANCE_LOCK", str(Path.home() / ".local/state/ops-board/maintenance.lock"))
    with lock(lock_path):
        plan = plan_cleanup(inventory(), args.project, args.artifact_root,
                            remove_images=args.remove_images, keep_images=args.keep_image,
                            image_refs=args.image_ref, orphan_volumes=args.orphan_volume)
        private = ("selected", "protected", "volume_signatures")
        print(json.dumps({key: value for key, value in plan.items() if key not in private}, indent=2), flush=True)
        if args.apply:
            execute_cleanup(plan)
            print("Cleanup complete; protected containers unchanged. Archives and bind-mounted files were not touched.")
        else:
            print("Preview only. Add --apply after reviewing the exact resources above.")


if __name__ == "__main__":
    try:
        main()
    except (MaintenanceError, OSError, ValueError, KeyError, TypeError) as error:
        print(f"ERROR: {error if isinstance(error, MaintenanceError) else 'Cleanup validation failed'}", file=sys.stderr)
        sys.exit(1)
