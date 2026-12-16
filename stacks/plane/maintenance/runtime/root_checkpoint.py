"""Sealed Root readback index over an unchanged foundation-format-1 checkpoint.

The index never substitutes for the cold bundle or invents a copied schema job.
Callers supply reviewed native measurements. Exact pre-writer readback in the
restored actor must corroborate them before the index becomes recovery evidence.
"""

import copy
import json
from pathlib import Path
import re
import uuid

from archives import sha256, validate_bundle
from common import MaintenanceError, outside_repo, write_json
from configuration import APPS
from family import REPO, load
from root_family import ROLES, contract
from schema_gate import actual_job
import database

FORMAT = "plane-root-checkpoint-index-1"
PAYLOADS = {"compose", "containers", "root-contracts", "database", "catalog",
            "application", "cache", "session-binding"}


def require(condition, message):
    if not condition:
        raise MaintenanceError("Root checkpoint: " + message)


def digest(value):
    return type(value) is str and re.fullmatch(r"[a-f0-9]{64}", value) is not None


def inputs(bundle, expected_bundle, measurements, origin, binding):
    bundle = Path(bundle).resolve()
    require(digest(expected_bundle) and sha256(bundle / "manifest.json") == expected_bundle,
            "foundation identity differs from reviewed input")
    manifest = validate_bundle(bundle)
    require(manifest["project"] == "ops-board" and manifest["context"] == "root"
            and manifest["stack"] == "plane" and manifest["source_root"] == str(REPO)
            and set(manifest["services"]) == ROLES and len(manifest["volumes"]) == 11,
            "foundation source is not the complete Root Plane family")
    require(type(measurements) is dict and set(measurements) == PAYLOADS - {"compose", "containers", "session-binding"},
            "complete explicit native measurements are required")
    root = measurements["root-contracts"]
    require(type(root) is dict and set(root.get("contracts", {})) == ROLES,
            "native thirteen-role Root admission is missing")
    config = root["config"]
    containers = load(bundle / "containers.json")
    values = {}
    for container in containers:
        labels = container["Config"].get("Labels") or {}
        role = labels.get("com.docker.compose.service")
        require(labels.get("com.docker.compose.project") == "ops-board" and role in ROLES and role not in values,
                "foreign/duplicate native source role")
        require(contract(container) == root["contracts"][role], "native source admission changed before checkpoint")
        values[role] = container
    require(set(values) == ROLES and config["name"] == "ops-board" and set(config["services"]) == ROLES,
            "complete native source/configuration is required")
    require(set(config["volumes"]) == set(manifest["volumes"])
            and all(v["name"] == manifest["volumes"][k]["name"] for k, v in config["volumes"].items()),
            "actual eleven-volume identities differ")
    require(all(v["archive"] in manifest["files"] and Path(v["archive"]).name == v["archive"]
                for v in manifest["volumes"].values()), "volume archive identity is unsafe/missing")
    require(all(config["services"][n]["image"] == values[n]["Image"] for n in ROLES), "actual source images differ")
    actual_job(values["migrator"], config)
    catalog = measurements["catalog"]
    require(catalog.get("version") in {"150007", "150019"} and "django_migrations" in measurements["database"],
            "explicit supported database version/migration fingerprint is required")
    database.gate(catalog, version=catalog["version"])
    require("pg_authid" in measurements["database"], "native database roles fingerprint is missing")
    for key, value in measurements["database"].items():
        fields = {"sha256"} if key.startswith("sequence:") else {"rows", "sha256"}
        require(type(value) is dict and set(value) == fields and digest(value["sha256"])
                and ("rows" not in value or (type(value["rows"]) is int and value["rows"] >= 0)),
                "database fingerprint is incomplete/malformed")
    require(origin == "http://hp-15:8082" and all(config["services"][n]["environment"][k] == origin
            for n in {"api", "worker", "beat-worker", "migrator"} for k in ["WEB_URL", "CORS_ALLOWED_ORIGINS"]),
            "Root browser origin is not the reviewed single-origin policy")
    require(type(binding) is dict and set(binding) == {"cookie_name", "session_sha256", "user_id", "native_exists_and_matches"}
            and binding["cookie_name"] == "session-id" and digest(binding["session_sha256"])
            and binding["native_exists_and_matches"] is True,
            "same-session native binding is missing")
    try:
        require(str(uuid.UUID(binding["user_id"])) == binding["user_id"], "invalid existing user identity")
    except (ValueError, TypeError, AttributeError):
        raise MaintenanceError("Root checkpoint: invalid existing user identity") from None
    return manifest, config, containers


def seal(folder, bundle, *, expected_bundle, measurements, origin, session_binding):
    """Write a new index only; no checkpoint mutation or container operation."""
    folder = outside_repo(folder, REPO)
    require(not folder.exists(), "index directory must be fresh")
    manifest, config, containers = inputs(bundle, expected_bundle, measurements, origin, session_binding)
    folder.mkdir(mode=0o700)
    data = {**copy.deepcopy(measurements), "compose": config, "containers": containers,
            "session-binding": session_binding}
    for name, value in data.items():
        write_json(folder / (name + ".json"), value)
    files = {p.name: {"bytes": p.stat().st_size, "sha256": sha256(p)} for p in folder.iterdir()}
    write_json(folder / "manifest.json", {"format": FORMAT, "complete": True,
               "foundation_bundle": str(Path(bundle).resolve()), "foundation_manifest_sha256": expected_bundle,
               "source_root": str(REPO), "database_version": manifest_version(data),
               "source_browser_origin": origin, "files": files})
    validate(folder)
    return sha256(folder / "manifest.json")


def manifest_version(data):
    return data["catalog"]["version"]


def validate(folder):
    """Recheck both independent seals and original native source-job history."""
    folder = outside_repo(folder, REPO)
    try:
        require(folder.is_dir() and folder.stat().st_mode & 0o077 == 0, "index must be private")
        require(not (folder / "manifest.json").is_symlink(), "index manifest is a symlink")
        value = load(folder / "manifest.json")
        require(set(value) == {"format", "complete", "foundation_bundle", "foundation_manifest_sha256",
                              "source_root", "database_version", "source_browser_origin", "files"}
                and value["format"] == FORMAT and value["complete"] is True and value["source_root"] == str(REPO),
                "unknown/incomplete index")
        names = {name + ".json" for name in PAYLOADS}
        require(set(value["files"]) == names and set(p.name for p in folder.iterdir()) == names | {"manifest.json"},
                "payload inventory differs")
        for name, item in value["files"].items():
            path = folder / name
            require(not path.is_symlink() and path.is_file() and path.stat().st_mode & 0o077 == 0
                    and type(item) is dict and set(item) == {"bytes", "sha256"}
                    and type(item["bytes"]) is int and item["bytes"] >= 0 and digest(item["sha256"])
                    and path.stat().st_size == item["bytes"] and sha256(path) == item["sha256"], "payload size/hash/privacy differs")
        data = {name: load(folder / (name + ".json")) for name in PAYLOADS}
        measurements = {k: v for k, v in data.items() if k not in {"compose", "containers", "session-binding"}}
        _, config, containers = inputs(value["foundation_bundle"], value["foundation_manifest_sha256"], measurements,
                                       value["source_browser_origin"], data["session-binding"])
        require(data["compose"] == config and data["containers"] == containers
                and value["database_version"] == manifest_version(data), "index disagrees with its actual cold source")
        return value
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise MaintenanceError("Root checkpoint: invalid native index") from error


def approved_index(family, checkpoint):
    """The frozen index may be checked before target containers/config exist."""
    checkpoint = Path(checkpoint).resolve()
    require(checkpoint.is_relative_to(family.root) and checkpoint != family.folder,
            "index is outside its registered recovery run")
    entry = family.registry.get("root_sources", {}).get(str(checkpoint))
    require(type(entry) is dict and set(entry) == {"manifest_sha256", "foundation_manifest_sha256"},
            "Root predecessor is not explicitly registered")
    require(sha256(checkpoint / "manifest.json") == entry["manifest_sha256"], "registered index identity differs")
    manifest = validate(checkpoint)
    require(manifest["foundation_manifest_sha256"] == entry["foundation_manifest_sha256"], "registered foundation identity differs")
    return entry["manifest_sha256"], manifest


def approved_source(family, checkpoint):
    """Only an explicit frozen Root source may seed a registered recovery actor."""
    checksum, manifest = approved_index(family, checkpoint)
    config = load(Path(checkpoint) / "compose.json")
    require(all(config["services"][n]["image"] == family.config()["services"][n]["image"] for n in APPS),
            "restored application images differ from Root predecessor")
    return checksum, manifest
