"""Complete private family archives, separate from foundation-format-1 backups."""

import hashlib
import json
from pathlib import Path
import tarfile

from archives import safe_tar, sha256
from backup import helper_run
from common import MaintenanceError, run, write_json
from restore import compose_literals


def fingerprint(path):
    safe_tar(path)
    entries = []
    with tarfile.open(path) as archive:
        for item in archive.getmembers():
            digest = None
            if item.isfile():
                source = archive.extractfile(item)
                value = hashlib.sha256()
                for block in iter(lambda: source.read(1024 * 1024), b""):
                    value.update(block)
                digest = value.hexdigest()
            entries.append((item.name, item.type.decode(), item.mode, item.uid, item.gid,
                            item.size, item.mtime, item.linkname, digest))
    return hashlib.sha256(json.dumps(sorted(entries)).encode()).hexdigest()


def validate(folder):
    folder = Path(folder)
    value = json.loads((folder / "manifest.json").read_text())
    if value.get("format") != "private-isolated-plane-family-1" or value.get("complete") is not True:
        raise MaintenanceError("Not a completed private Plane family checkpoint")
    if value.get("all_family_containers_cleanly_stopped") is not True or value.get("resumed_writers") != []:
        raise MaintenanceError("Family checkpoint was not captured with writers held stopped")
    if set(p.name for p in folder.iterdir()) != set(value["files"]) | {"manifest.json"}:
        raise MaintenanceError("Checkpoint payload inventory differs")
    for name, record in value["files"].items():
        path = folder / name
        if Path(name).name != name or path.is_symlink() or not path.is_file():
            raise MaintenanceError("Unsafe checkpoint payload path")
        if isinstance(record["bytes"], bool) or not isinstance(record["bytes"], int) or path.stat().st_size != record["bytes"] or sha256(path) != record["sha256"]:
            raise MaintenanceError("Checkpoint payload size/hash differs")
        if name.endswith(".tar") and name != "images.tar":
            safe_tar(path)
    return value


def archive_volume(helper, volume, path):
    with Path(path).open("wb") as output:
        helper_run(helper, ["tar", "-C", "/volume", "-cpf", "-", "."], volume, timeout=180, output=output)
    safe_tar(path)


def import_volumes(config, checkpoint, folder, helper):
    if len(config["volumes"]) != 11:
        raise MaintenanceError("Complete recorded eleven-volume family is required")
    proofs = {}
    for key, definition in config["volumes"].items():
        source, name = checkpoint / (key + ".tar"), definition["name"]
        if name in run(["docker", "volume", "ls", "-q"]).split():
            raise MaintenanceError("Would reuse a preexisting recovery volume")
        safe_tar(source)
        run(["docker", "volume", "create", "--label", "ops-board.recovery=" + config["name"], name])
        with source.open("rb") as stream:
            helper_run(helper, ["tar", "-C", "/volume", "-xpf", "-"], name,
                       writable=True, timeout=180, input_file=stream)
        restored = folder / (key + "-restored.tar")
        archive_volume(helper, name, restored)
        if fingerprint(source) != fingerprint(restored):
            raise MaintenanceError("Restored contents/recorded metadata differ before startup")
        proofs[key] = {"source_sha256": sha256(source), "restored_sha256": sha256(restored), "files_metadata_exact": True}
    return proofs


def capture(family, destination, database, application, cache, helper, *, broker_fixture=None):
    if destination.exists():
        raise MaintenanceError("Checkpoint directory must be fresh")
    values, config = family.inspect(complete=True), family.config()
    if any(c["State"]["Running"] or c["State"]["ExitCode"] != 0 or c["State"]["OOMKilled"] or c["State"]["Status"] != "exited" for c in values.values()):
        raise MaintenanceError("Checkpoint refuses an unclean/non-stopped actor")
    destination.mkdir(mode=0o700)
    for name, data in [("compose", config), ("containers", list(values.values())), ("database", database),
                       ("application", application), ("cache", cache)]:
        write_json(destination / (name + ".json"), data)
    if broker_fixture is not None:
        write_json(destination / 'broker-fixture.json', broker_fixture)
    schema = family.folder / "restored-schema.json"
    if schema.exists():
        previous = json.loads(schema.read_text())
        write_json(destination / "schema-predecessor.json", {"checkpoint": previous["checkpoint"],
                   "manifest_sha256": previous["manifest_sha256"]})
    with tarfile.open(destination / "config.tar", "w") as archive:
        archive.add(family.folder / "config", arcname="config")
    for key, definition in config["volumes"].items():
        archive_volume(helper, definition["name"], destination / (key + ".tar"))
    images = sorted({service["image"] for service in config["services"].values()})
    run(["docker", "image", "save", "-o", str(destination / "images.tar"), *images], timeout=600)
    files = {path.name: {"bytes": path.stat().st_size, "sha256": sha256(path)} for path in destination.iterdir()}
    write_json(destination / "manifest.json", {"format": "private-isolated-plane-family-1", "complete": True,
               "source_project": config["name"], "source_folder": str(family.folder), "volumes": list(config["volumes"]),
               "images": images, "files": files, "all_family_containers_cleanly_stopped": True,
               "resumed_writers": [], "application_rehearsal_passed": False})
    validate(destination)
    family.check_outside()
    return sha256(destination / "manifest.json")
