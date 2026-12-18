"""Reviewed linux/arm64 release inputs. The tag is provenance, not a pull selector."""

import json
from pathlib import Path
import re

from common import MaintenanceError, docker_json


PINS = json.loads(Path(__file__).with_name("arm64-images.json").read_text())
BACKENDS = ("api", "worker", "beat-worker", "migrator")
ALIAS = {"init-clickhouse": "clickhouse", "signoz-telemetrystore-migrator": "otel-collector"}


def reference(name):
    pin = PINS[name]
    return pin["tag"].rsplit(":", 1)[0] + "@" + pin["index"]


def check_pin(name, image):
    if (image["Id"] != PINS[name]["id"] or image["Os"] != "linux" or image["Architecture"] != "arm64"
            or reference(name) not in (image.get("RepoDigests") or [])):
        raise MaintenanceError(f"{name}: unexpected local image, platform or registry digest")


def check_backend(base, derived, expected):
    check_pin("plane-backend", base)
    labels = derived["Config"].get("Labels") or {}
    layers = base["RootFS"]["Layers"]
    if (not re.fullmatch(r"sha256:[0-9a-f]{64}", expected) or derived["Id"] != expected
            or expected == base["Id"] or derived["Os"] != "linux" or derived["Architecture"] != "arm64"
            or not layers or derived["RootFS"]["Layers"][:len(layers)] != layers
            or labels.get("org.ops-board.upload-contract") != "empty-mime-sanitized-txt-v1"
            or labels.get("org.ops-board.upstream-release") != "v1.4.2"
            or labels.get("org.ops-board.upstream-attachment-sha256") !=
            "29e9f89fb261d205f3dfdcf53ff09c000b4eb3570844f855b47bb1c330275183"):
        raise MaintenanceError("Unverified native Plane backend or patch labels")


def inspect_images(backend):
    refs = [reference(name) for name in PINS]
    images = docker_json("image", "inspect", *refs, backend)
    if len(images) != len(refs) + 1:
        raise MaintenanceError("Incomplete ARM image inspection")
    installed = dict(zip(PINS, images))
    for name, image in installed.items():
        check_pin(name, image)
    check_backend(installed["plane-backend"], images[-1], backend)
    return images
