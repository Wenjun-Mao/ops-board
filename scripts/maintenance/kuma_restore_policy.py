"""Fail-closed source and destination policy for the one-time HP-15 -> OCI restore."""

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tarfile
import tempfile

from archives import sha256
import kuma_bundle as B
from kuma_bundle import require
from kuma_database import TABLES

BOOTSTRAP = Path(__file__).resolve().parents[2] / B.KUMA / "bootstrap"
sys.path.insert(0, str(BOOTSTRAP))
from telegram_provider import PREFIX, provider

SOURCE_REVISION = "e8254b635bb458daa8b885fa739c726238ddf51f"
SOURCE_COMPOSE = "376f1ad16af53711abb582977207b32fca7891f0dc6abb5a249bb7fc35376e56"
FIXTURE = "synthetic-locked-drill-v1"
ALERTS = B.KUMA + "/bootstrap/alerts.yaml"
USERNAME = "UPTIME_KUMA_ADMIN_USERNAME"
PRIVATE = (B.ADMIN, B.PAIR, B.OWNER)
IDS = (1, 2, 3, 4, 5, 7, 8, 9, 10)
FRONTENDS = ("http://homepage:3000", "http://uptime-kuma:3001", "http://signoz:8080/api/v1/health",
             "http://otel-collector:13133/", "http://proxy:80")
MIB = 1024**2


@dataclass(frozen=True, repr=False)
class Snapshot:
    saved: Path
    checksum: str
    report: dict
    credentials: dict
    client: dict
    drill: bool

    def recheck(self):
        meta = B.validate(self.saved)
        require(sha256(self.saved / "manifest.json") == self.checksum and meta["verification"] == self.report,
                "Backup changed since verification")
        fresh(meta)


def fresh(manifest):
    verified_at = datetime.fromisoformat(manifest["verified_at"])
    age = (datetime.now(timezone.utc) - verified_at).total_seconds()
    require(-60 <= age <= 3600, "Require a fresh verified generation within one hour")


def target_files(root):
    env = root / ".env"
    require(root.resolve() == root and (root / "secrets").resolve() == root / "secrets",
            "Linked or noncanonical target")
    B.private(root, directory=True)
    B.private(root / "secrets", directory=True)
    B.private(env)
    require(not any(os.path.lexists(root / p) for p in PRIVATE), "Kuma secret already exists on target")
    data = B.config_input(root, ".env")
    expected = {
        USERNAME: "", "UPTIME_KUMA_ADMIN_PASSWORD_FILE": B.ADMIN,
        "UPTIME_KUMA_BOOTSTRAP_CONFIG": B.REGISTRY, "UPTIME_KUMA_NETWORK": "frontends",
        "UPTIME_KUMA_DB_TYPE": "embedded-mariadb", "UPTIME_KUMA_ENABLE_EMBEDDED_MARIADB": "1",
    }
    entries = dict(line.split("=", 1) for line in B.kuma_env(root).decode().splitlines())
    require(expected.items() <= entries.items() and data.splitlines(keepends=True).count(
        (USERNAME + "=\n").encode()) == 1, "Destination is not an unconfigured ARM Kuma environment")
    return data


def source_contract(root, files, drill):
    import yaml

    source = yaml.safe_load(files[B.REGISTRY])
    current = yaml.safe_load(B.config_input(root, B.REGISTRY))
    require(len(current["monitors"]) == 6 and len(current["project_monitors"]) == 1
            and source["status_page"] == current["status_page"] == {"title": "Ops Board", "slug": "ops-board"}
            and source["project_monitors"] == current["project_monitors"], "Source registry changed")
    core = []
    for i, item in enumerate(current["monitors"], 1):
        if item.get("optional"):
            continue
        require(i <= 5 and item["url"].startswith("http://host.docker.internal:")
                and item.get("frontend_url") == FRONTENDS[i - 1],
                "Invalid platform route")
        core.append({"id": i, "name": item["name"], "url": item["url"], "frontend": item["frontend_url"]})
    without_frontends = [{k: v for k, v in m.items() if k != "frontend_url"} for m in current["monitors"]]
    require(len(core) == 5 and source["monitors"] == without_frontends, "Unexpected source platform definitions")
    spark = current["project_monitors"][0]
    require(spark["id"] == "spark-h3-gateway" and spark["max_retries"] == 5
            and spark.get("enabled", True), "Unexpected Spark policy")
    policy = yaml.safe_load(B.config_input(root, ALERTS))
    require(policy == [{"id": spark["id"], "alias": "Media gateway"}] == yaml.safe_load(files[ALERTS]),
            "Alert opt-in changed")
    if not drill:
        require(hashlib.sha256(files[B.KUMA + "/compose.yaml"]).hexdigest() == SOURCE_COMPOSE,
                "Review source Compose revision")
    return core, spark, policy[0]["alias"]


def saved_client(root, saved, drill):
    with tarfile.open(saved / "config.tar", mode="r:") as archive:
        files = {m.name: archive.extractfile(m).read() for m in archive}
    require(files.keys() == B.CONFIG | B.TELEGRAM, "Require the full owned Telegram pairing")
    with tarfile.open(saved / "data.tar", mode="r:") as data:
        require(json.load(data.extractfile("db-config.json")) == {"type": "embedded-mariadb", "ssl": False},
                "Unreviewed embedded DB configuration")
    lines = files[B.ENV].decode().splitlines()
    env = dict(line.split("=", 1) for line in lines)
    require(len(env) == len(lines) and re.fullmatch(r"[A-Za-z0-9@._+-]{1,100}", env[USERNAME])
            and all(re.fullmatch("UPTIME_KUMA_[A-Z0-9_]+", k) for k in env)
            and "UPTIME_KUMA_ADMIN_PASSWORD" not in env
            and env["UPTIME_KUMA_ADMIN_PASSWORD_FILE"] == B.ADMIN
            and env["UPTIME_KUMA_DB_TYPE"] == "embedded-mariadb"
            and env.get("UPTIME_KUMA_BOOTSTRAP_CONFIG", B.REGISTRY) == B.REGISTRY,
            "Unknown Kuma source configuration")
    password = files[B.ADMIN].decode().strip()
    require(password and len(password) <= 1024 and "\n" not in password, "Expected one admin password")
    core, spark, alias = source_contract(root, files, drill)
    pair, owner = B.telegram(saved)
    require(owner and re.fullmatch(re.escape(PREFIX) + "[0-9a-f]{24}", owner["name"])
            and owner == {"name": owner["name"], "id": 1, "project": spark["id"],
                          "monitor": 7, "before": 0, "after": 5}
            and all(type(owner[k]) is int for k in ("id", "monitor", "before", "after")),
            "Unexpected provider ownership or monitor ID")
    channel = provider(owner["name"], pair, owner["monitor"], alias)
    if drill:
        channel["telegramServerUrl"] = "http://127.0.0.1:18080"
    client = {"user": env[USERNAME], "password": password, "core": core, "channel": channel,
              "spark": spark, "interval": 1 if drill else 60, "ids": IDS}
    return {name: files[name] for name in PRIVATE}, client


def snapshot(root, saved, checksum, watermark, *, drill=False):
    require(re.fullmatch("[0-9a-f]{64}", checksum) and B.NAME.fullmatch(saved.name),
            "Require the exact source manifest checksum and generation")
    B.private(saved, directory=True)
    require(saved.resolve() == saved, "No linked transfer paths")
    for item in B.MEMBERS:
        path = saved / item
        B.private(path)
        require(path.stat().st_size <= (128 * MIB if item in B.FILES else 16384), "Over restore size limit")
    require(sha256(saved / "manifest.json") == checksum, "Not the selected source manifest")
    manifest = B.validate(saved)
    require(manifest["revision"] == (FIXTURE if drill else SOURCE_REVISION)
            and manifest["image"] == B.IMAGE, "Expected reviewed AMD64 generation")
    fresh(manifest)
    report = manifest["verification"]
    require(report["tables"] == len(TABLES) and report["monitors"] == len(IDS)
            and report["bindings"] == report["users"] == 1 and report["heartbeats"] >= len(IDS)
            and type(watermark) is int and report["last_heartbeat"] == watermark > 0,
            "Unexpected counts or source heartbeat watermark")
    credentials, client = saved_client(root, saved, drill)
    return Snapshot(saved, checksum, report, credentials, client, drill)


def paused(db, snap):
    require(db.query("SELECT id FROM monitor WHERE active=0 AND user_id=1 AND type='http' "
                     "AND method='GET' AND parent IS NULL AND upside_down=0 ORDER BY id") ==
            [str(i) for i in IDS], "Need all nine known HTTP monitors paused before restore")
    require(db.query("SELECT id FROM user WHERE active=1 AND twofa_status=0") == ["1"]
            and db.query("SELECT count(*) FROM setting WHERE `key`='disableAuth' AND value NOT IN ('false','0')") == ["0"],
            "Expected one active, authenticated admin")
    require(db.query("SELECT monitor_id,notification_id FROM monitor_notification") == ["7\t1"]
            and db.query("SELECT id FROM notification WHERE user_id=1 AND active=1 AND is_default=0") == ["1"]
            and db.query("SELECT COUNT(*) FROM notification") == ["1"],
            "Require a single non-default binding to Spark")
    require(db.query("SELECT COUNT(*) FROM status_page") == ["1"]
            and db.query("SELECT monitor_id FROM monitor_group m JOIN `group` g ON g.id=m.group_id "
                         "JOIN status_page p ON p.id=g.status_page_id "
                         "WHERE g.active=1 AND g.public=1 AND p.published=1 AND p.slug='ops-board' "
                         "ORDER BY monitor_id") == ["1", "2", "3", "4", "5"], "Platform page changed")
    require(db.query("SELECT COUNT(*) FROM heartbeat h JOIN "
                     "(SELECT MAX(id) id FROM heartbeat GROUP BY monitor_id) t ON h.id=t.id "
                     "JOIN monitor m ON h.monitor_id=m.id WHERE h.status=1") == [str(len(IDS))],
            "Last recorded checks were not all UP")
    require(json.loads(db.query("SELECT config FROM notification")[0]) == snap.client["channel"],
            "Notification settings differ from the reviewed template")


def install_private(root, snap, previous):
    require(target_files(root) == previous and set(snap.credentials) == set(PRIVATE),
            "Destination configuration changed during restore")
    user = snap.client["user"]
    require(re.fullmatch(r"[A-Za-z0-9@._+-]{1,100}", user), "Invalid restored username")
    old = (USERNAME + "=\n").encode()
    updated = previous.replace(old, (USERNAME + "=" + user + "\n").encode(), 1)
    # All outputs are fully written and fsynced before publishing. Hard links
    # give no-replace semantics. On failure keep the volume fenced for review.
    with tempfile.TemporaryDirectory(dir=root / "secrets", prefix=".kuma-") as work:
        work = Path(work)
        for name, content in {**snap.credentials, ".env": updated}.items():
            with (work / Path(name).name).open("xb") as out:
                os.fchmod(out.fileno(), 0o600)
                out.write(content)
                out.flush()
                os.fsync(out.fileno())
        require(target_files(root) == previous, "Destination drift before configuration publish")
        for name in PRIVATE:
            temp = work / Path(name).name
            os.link(temp, root / name)
            temp.unlink()
        B.sync_dir(root / "secrets")
        require(B.config_input(root, ".env") == previous, "Destination environment changed")
        os.replace(work / ".env", root / ".env")
        B.sync_dir(root)
    require(B.config_input(root, ".env") == updated
            and all(B.config_input(root, name) == snap.credentials[name] for name in PRIVATE),
            "Kuma-only file publication failed")
