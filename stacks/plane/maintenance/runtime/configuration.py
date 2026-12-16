"""Retarget a complete isolated Plane family while respecting declared image defaults."""

import copy
from pathlib import Path
import re

from common import MaintenanceError
from credentials import environment_values, validate_environment
from deployment import GROUPS

BACKENDS = {"api", "worker", "beat-worker", "migrator"}
APPS = BACKENDS | {"web", "space", "admin", "live", "proxy"}


def image_contract(service, old_image, new_image, declared):
    result = copy.deepcopy(service)
    previous = environment_values(old_image["Config"].get("Env"))
    current = environment_values(new_image["Config"].get("Env"))
    actual = environment_values(service.get("environment"))
    provided = environment_values(declared.get("environment"))
    # Only inherited image metadata can follow a new image. Operator values stay fixed.
    overrides = {key: value for key, value in actual.items()
                 if key in provided or key not in previous or previous[key] != value}
    result["environment"] = current | overrides
    for key, value in provided.items():
        if value is None and key not in actual:
            result["environment"].pop(key, None)
    for field, image_field in [("command", "Cmd"), ("entrypoint", "Entrypoint")]:
        old_value = old_image["Config"].get(image_field) or []
        if declared.get(field) is None and (service.get(field) or []) == old_value:
            result[field] = new_image["Config"].get(image_field) or []
    if declared.get("user") is None and (service.get("user") or "0") == (old_image["Config"].get("User") or "0"):
        result["user"] = new_image["Config"].get("User") or "0"
    if declared.get("working_dir") is None and (service.get("working_dir") or "/") == (old_image["Config"].get("WorkingDir") or "/"):
        result["working_dir"] = new_image["Config"].get("WorkingDir") or "/"
    result["image"] = new_image["Id"]
    validate_environment("plane", service, result)
    return result


def retarget(source, source_folder, folder, project, allocation, targets, declared, images):
    if not re.fullmatch(r"ops-board-rehearsal-[a-z0-9][a-z0-9-]{0,30}", project):
        raise MaintenanceError("Isolated family requires a fresh owned rehearsal project")
    if set(source["services"]) != set(GROUPS["plane"]) or len(source["volumes"]) != 11:
        raise MaintenanceError("Source does not capture the complete thirteen-role/eleven-volume Plane family")
    network = source["networks"]["recovery"]
    if not network.get("internal") or any(network.get("driver_opts", {}).get(key) != "isolated" for key in
            ["com.docker.network.bridge.gateway_mode_ipv4", "com.docker.network.bridge.gateway_mode_ipv6"]):
        raise MaintenanceError("Source family lacks required isolation")
    if not set(targets) <= set(GROUPS["plane"]):
        raise MaintenanceError("Image selection includes a foreign service")
    result = copy.deepcopy(source)
    result["name"] = project
    result["networks"]["recovery"]["name"] = project + "_recovery"
    result["networks"]["recovery"]["ipam"] = allocation["ipam"]
    for key in result["volumes"]:
        result["volumes"][key] = {"name": project + "-" + key, "external": True}
    for name, original in source["services"].items():
        if original.get("ports") or original.get("network_mode") or original.get("privileged") or set(original["networks"]) != {"recovery"}:
            raise MaintenanceError("Source service exposes or escapes the recovery network")
        target = targets.get(name, original["image"])
        old_image, new_image = images[original["image"]], images[target]
        if new_image["Id"] != target or new_image["Architecture"] != "amd64" or new_image["Os"] != "linux":
            raise MaintenanceError("Target immutable image/platform differs")
        service = image_contract(original, old_image, new_image, declared[name])
        service.update(container_name=project + "-" + name, restart="no", pull_policy="never")
        for mount in service.get("volumes", []):
            if mount["type"] == "volume":
                if mount["source"] not in result["volumes"]:
                    raise MaintenanceError("Uncaptured persistent volume")
            elif mount["type"] == "bind":
                path = Path(mount["source"])
                if not mount.get("read_only") or not path.is_relative_to(source_folder):
                    raise MaintenanceError("Bind is not a captured read-only source input")
                mount["source"] = str(folder / path.relative_to(source_folder))
            else:
                raise MaintenanceError("Unsupported family mount")
        result["services"][name] = service
    return result
