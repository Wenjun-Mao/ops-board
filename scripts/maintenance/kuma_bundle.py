"""Kuma-only inputs and private, verified online recovery bundles."""

from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import tarfile
import tempfile

from archives import safe_tar, sha256
from arm_images import PINS
from common import MaintenanceError, write_json


KUMA = "stacks/uptime-kuma"
ADMIN = "secrets/uptime_kuma_admin_password"
ENV = "kuma.env"
REGISTRY = f"{KUMA}/bootstrap/monitors.yaml"
CONFIG = {ADMIN, ENV, REGISTRY, f"{KUMA}/compose.yaml", f"{KUMA}/bootstrap/alerts.yaml"}
PAIR = "secrets/telegram_alerts.json"
OWNER = "secrets/kuma_telegram_owner.json"
TELEGRAM = {PAIR, OWNER}
DATA = {"db-config.json", "docker-tls", "screenshots", "upload"}
FILES = {"database.sql", "config.tar", "data.tar"}
MEMBERS = FILES | {"manifest.json", "manifest.sha256"}
FORMAT = "ops-board/kuma-online/v1"
NAME = re.compile(r"kuma-([0-9]{8}T[0-9]{6}Z)-[0-9a-f]{12}")
IMAGE = "sha256:836213aba0d589c3a4977c218a25b27ef3f5a6f7c2cac6883636afca1afcda46"
ARM_IMAGE = PINS["uptime-kuma"]["id"]
DIGEST = "louislam/uptime-kuma@sha256:c74379ac4509ce2d2c2633f509e67003ee2e45b6e995c5e43fc101f45a0e1fbe"


def require(condition, message):
    if not condition:
        raise MaintenanceError(message)


def private(path, *, directory=False):
    s = path.lstat()
    kind = stat.S_ISDIR(s.st_mode) if directory else stat.S_ISREG(s.st_mode) and s.st_nlink == 1
    require(kind and s.st_uid == os.geteuid() and stat.S_IMODE(s.st_mode) == (0o700 if directory else 0o600),
            "Expected owner-only recovery directory (0700) or regular file (0600), without links")


def destination(base, repo, *, create=False):
    base = Path(base).expanduser()
    folder = base / "kuma-online"
    require(base.is_absolute() and base.resolve() == base and folder != repo and repo not in folder.parents,
            "Backup root must be absolute, outside the checkout and without symlinks")
    if create:
        base.mkdir(mode=0o700, parents=True, exist_ok=True)
    if base.exists():
        info = base.lstat()
        require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.geteuid() and not info.st_mode & 0o022,
                "Backup root must be operator-owned and not writable by others")
    if create:
        folder.mkdir(mode=0o700, exist_ok=True)
    if os.path.lexists(folder):
        private(folder, directory=True)
    return folder


def check_interrupted(folder):
    if not folder.exists():
        return
    for child in sorted(folder.iterdir()):
        if child.name.startswith((".probe-", ".building-", ".retiring-", ".unpack-")):
            suffix = child.name.removeprefix(".probe-")
            if child.name.startswith(".probe-") and re.fullmatch("[a-f0-9]{20}", suffix):
                raise MaintenanceError(f"Inspect interrupted ops-board-rehearsal-kuma-{suffix} under {child}")
            raise MaintenanceError(f"Review unfinished online backup work under {child!r}")


def config_input(root, relative):
    path = root / relative
    require(path.resolve() == path and path.is_file(), "Missing or linked Kuma configuration file")
    s = path.lstat()
    require(not s.st_mode & 0o022 and s.st_nlink == 1 and s.st_uid == os.geteuid()
            and 0 < s.st_size <= 4 * 1024**2, "Unsafe or empty Kuma configuration file")
    if relative.startswith("secrets/"):
        private(path)
    return path.read_bytes()


def kuma_env(root):
    entries = {}
    for line in config_input(root, ".env").decode().splitlines():
        if not line.startswith("UPTIME_KUMA_"):
            require(not re.match(r"\s*(?:export\s+)?UPTIME_KUMA_", line),
                    "Use plain, unindented UPTIME_KUMA_KEY=value entries")
            continue
        key, sep, value = line.partition("=")
        require(sep and re.fullmatch("UPTIME_KUMA_[A-Z0-9_]+", key) and key not in entries
                and key != "UPTIME_KUMA_ADMIN_PASSWORD" and not re.search(r"""[\s$'"\\]""", value),
                "Unsupported Kuma environment entry, duplicate or inline password")
        entries[key] = value
    require(entries and not any(key.startswith("UPTIME_KUMA_") for key in os.environ),
            "Use the checkout's Kuma settings without environment overrides")
    for key, expected in [("UPTIME_KUMA_ADMIN_PASSWORD_FILE", ADMIN), ("UPTIME_KUMA_BOOTSTRAP_CONFIG", REGISTRY)]:
        require(entries.get(key, expected) == expected, "Non-default Kuma input path requires review")
    return "".join(f"{k}={v}\n" for k, v in sorted(entries.items())).encode()


def config_names(root):
    paired = {name for name in TELEGRAM if os.path.lexists(root / name)}
    require(OWNER not in paired or PAIR in paired, "Missing Telegram pairing for ownership record")
    return CONFIG | paired


def capture_config(root, target):
    inputs = {name: kuma_env(root) if name == ENV else config_input(root, name)
              for name in sorted(config_names(root))}
    with tarfile.open(target, "x") as archive:
        target.chmod(0o600)
        for name, content in inputs.items():
            member = tarfile.TarInfo(name)
            member.size, member.mode = len(content), 0o600
            archive.addfile(member, io.BytesIO(content))


def check_archives(folder):
    for file in ("config.tar", "data.tar"):
        path = folder / file
        members = safe_tar(path)
        require(all((m.isfile() or m.isdir()) and not m.mode & 0o7000 for m in members),
                "Recovery archive contains links or special entries")
        names = {m.name for m in members}
        if file == "config.tar":
            require(names in (CONFIG, CONFIG | {PAIR}, CONFIG | TELEGRAM)
                    and all(m.isfile() and 0 < m.size <= 4 * 1024**2 for m in members),
                    "Unexpected or missing Kuma configuration")
        else:
            require(all(PurePosixPath(name).parts and PurePosixPath(name).parts[0] in DATA for name in names),
                    "Unexpected data file in Kuma recovery archive")
            with tarfile.open(path) as archive:
                require("db-config.json" in names and archive.getmember("db-config.json").isfile()
                        and archive.getmember("db-config.json").size <= 65536,
                        "Missing or invalid embedded database configuration")
                config = json.load(archive.extractfile("db-config.json"))
                require(isinstance(config, dict) and config.get("type") == "embedded-mariadb",
                        "Expected embedded MariaDB in captured data")


def verify_files(folder):
    """Materialize only regular files/directories in private scratch, never host paths or archive metadata."""
    check_archives(folder)
    with tempfile.TemporaryDirectory(prefix=".unpack-", dir=folder.parent) as tmp:
        for name in ("config.tar", "data.tar"):
            with tarfile.open(folder / name) as archive:
                for member in archive:
                    relative = PurePosixPath(member.name)
                    require(not relative.is_absolute() and ".." not in relative.parts
                            and (member.isdir() or member.isfile()), "Unsafe recovery entry")
                    path = Path(tmp) / name / relative
                    if member.isdir():
                        path.mkdir(parents=True, exist_ok=True, mode=0o700)
                        continue
                    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                    digest = hashlib.sha256()
                    with archive.extractfile(member) as src, path.open("xb") as out:
                        path.chmod(0o600)
                        for block in iter(lambda: src.read(1024 * 1024), b""):
                            out.write(block)
                            digest.update(block)
                    require(path.stat().st_size == member.size and sha256(path) == digest.hexdigest(),
                            "Recovered file did not round trip")


def telegram(folder):
    with tarfile.open(folder / "config.tar") as archive:
        names = set(archive.getnames())
        if PAIR not in names:
            return None, None
        pair = json.load(archive.extractfile(PAIR))
        require(set(pair) == {"bot_token", "chat_id"} and type(pair["chat_id"]) is int
                and pair["chat_id"] > 0 and re.fullmatch(r"[1-9][0-9]{4,19}:[A-Za-z0-9_-]{30,128}", pair["bot_token"]),
                "Invalid archived Telegram pairing")
        owner = json.load(archive.extractfile(OWNER)) if OWNER in names else None
        return pair, owner


@contextmanager
def staging(folder):
    private(folder, directory=True)
    with tempfile.TemporaryDirectory(dir=folder, prefix=".building-") as tmp:
        yield Path(tmp)


def sync_dir(path):
    fd = os.open(path, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def artifacts(path):
    result = {}
    for name in sorted(FILES):
        file = path / name
        private(file)
        size = file.stat().st_size
        require(size > 0, "Empty backup artifact")
        result[name] = {"bytes": size, "sha256": sha256(file)}
    return result


def validate(path, *, expected_name=None):
    try:
        private(path, directory=True)
        name = expected_name or path.name
        match = NAME.fullmatch(name)
        require(match and path.resolve() == path and {p.name for p in path.iterdir()} == MEMBERS,
                "Invalid recovery directory or artifact list")
        datetime.strptime(match.group(1), "%Y%m%dT%H%M%SZ")
        meta, checksum = path / "manifest.json", path / "manifest.sha256"
        private(meta)
        private(checksum)
        require(meta.stat().st_size <= 16384 and checksum.stat().st_size == 65
                and checksum.read_text() == sha256(meta) + "\n", "Manifest checksum mismatch")
        manifest = json.loads(meta.read_text())
        require(manifest["format"] == FORMAT and manifest["name"] == name
                and manifest["image"] in (IMAGE, ARM_IMAGE) and manifest["digest"] == DIGEST
                and manifest["files"] == artifacts(path) and manifest["complete"] is True
                and manifest["verification"]["tables"] > 0, "Invalid or damaged online Kuma backup")
        check_archives(path)
        return manifest
    except (KeyError, OSError, TypeError, ValueError, tarfile.TarError) as error:
        raise MaintenanceError("Unreadable or malformed online Kuma backup") from error


def publish(work, name, verification, revision, *, image=IMAGE):
    final = work.parent / name
    require(NAME.fullmatch(name) and not os.path.lexists(final), "Backup name invalid or already occupied")
    meta = work / "manifest.json"
    write_json(meta, {"format": FORMAT, "name": name, "image": image, "digest": DIGEST, "revision": revision,
                      "files": artifacts(work), "complete": True, "verification": verification,
                      "verified_at": datetime.now(timezone.utc).isoformat()})
    checksum = work / "manifest.sha256"
    with checksum.open("x") as out:
        checksum.chmod(0o600)
        out.write(sha256(meta) + "\n")
    validate(work, expected_name=name)
    for file in work.iterdir():
        with file.open("rb") as stream:
            os.fsync(stream.fileno())
    sync_dir(work)
    work.rename(final)
    sync_dir(final.parent)
    return final


def generations(folder):
    private(folder, directory=True)
    return sorted((p for p in folder.iterdir() if NAME.fullmatch(p.name)), reverse=True)


def retire(folder, latest, keep):
    require(2 <= keep <= 90, "Retention must be between 2 and 90 verified backups")
    backups = generations(folder)
    require(backups and backups[0] == latest, "New backup is not newest; check clock before retention")
    if len(backups) <= keep:
        return 0
    # Refuse the entire rotation if even a *retained* generation is damaged.
    for path in backups:
        validate(path)
    for path in backups[keep:]:
        validate(path)
        # An interrupted rotation must not leave a half-deleted published generation.
        retiring = folder / (".retiring-" + path.name)
        require(not os.path.lexists(retiring), "Interrupted retention needs review")
        path.rename(retiring)
        sync_dir(folder)
        for name in sorted(MEMBERS):
            (retiring / name).unlink()
        retiring.rmdir()
    sync_dir(folder)
    return len(backups) - keep
