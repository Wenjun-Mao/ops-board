"""Single-recipient Telegram policy, private pairing and local ownership proof."""

import json
import os
from pathlib import Path
import re
import stat
import subprocess

import yaml

from bootstrap import _project_monitors_by_id, project_monitor_needs_update
from pair_telegram import DEST

OWNER = Path("secrets/kuma_telegram_owner.json")
PREFIX = "Ops Board Telegram "
POLICY = Path(__file__).with_name("alerts.yaml")


class AlertError(Exception):
    """Only fixed, operator-safe messages belong here."""


def require(ok, message):
    if not ok:
        raise AlertError(message)


def policy(config, path=POLICY):
    entries = yaml.safe_load(path.read_text(encoding="utf-8"))
    require(isinstance(entries, list) and len(entries) == 1,
            "Expected one opt-in. Policy removal never detaches an alert.")
    item = entries[0]
    require(set(item) == {"id", "alias"} and re.fullmatch(r"[A-Za-z][A-Za-z0-9 -]{0,39}", item["alias"]),
            "Invalid alert policy or unsafe public alias.")
    matches = [m for m in config.project_monitors if m.id == item["id"] and m.enabled]
    require(len(matches) == 1, "Opt-in must resolve to one enabled project monitor.")
    return matches[0], item["alias"]


def checked_target(monitors, definition):
    target = _project_monitors_by_id(monitors).get(definition.id)
    require(target and type(target.get("id")) is int and target["id"] > 0
            and monitors.get(str(target["id"])) == target, "Missing or ambiguous registry monitor.")
    baseline = definition.model_copy(update={"max_retries": target["maxretries"]})
    require(not project_monitor_needs_update(target, baseline)
            and not any(target.get(key) for key in ("maintenance", "forceInactive", "upsideDown"))
            and isinstance(target.get("notificationIDList"), dict),
            "Monitor inactive, in maintenance or different from the registry.")
    return target


def private_json(root, path):
    for folder in (root, root / path.parent):
        info = folder.lstat()
        require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.geteuid() and not info.st_mode & 0o022,
                "Unsafe checkout or secrets directory.")
    with os.fdopen(os.open(root / path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
        info = os.fstat(f.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_uid == os.geteuid()
                and stat.S_IMODE(info.st_mode) == 0o600 and info.st_size <= 1024,
                "Private files must be regular, owner-only files (0600).")
        return json.load(f)


def pairing(root):
    data = private_json(root, DEST)
    require(set(data) == {"bot_token", "chat_id"}
            and re.fullmatch(r"[1-9][0-9]{4,19}:[A-Za-z0-9_-]{30,128}", data["bot_token"])
            and type(data["chat_id"]) is int and 0 < data["chat_id"] < 2**52,
            "Invalid private Telegram pairing.")
    return data


def provider(name, credentials, monitor_id, alias):
    match = f"monitorJSON.id == {monitor_id} and heartbeatJSON.status == "
    template = (
        "{% if " + match + "0 %}Ops Board DOWN: " + alias + ". Check Ops Board."
        "{% elsif " + match + "1 %}Ops Board RECOVERED: " + alias + "."
        "{% else %}Ops Board: review dashboard.{% endif %}"
    )
    return {
        "name": name, "type": "telegram", "isDefault": False, "applyExisting": False,
        "telegramServerUrl": "https://api.telegram.org",
        "telegramBotToken": credentials["bot_token"], "telegramChatID": credentials["chat_id"],
        "telegramUseTemplate": True, "telegramTemplate": template, "telegramTemplateParseMode": "plain",
        "telegramSendSilently": False, "telegramProtectContent": True,
    }


def read_owner(root):
    if not os.path.lexists(root / OWNER):
        return None
    owner = private_json(root, OWNER)
    require(set(owner) == {"name", "id", "project", "monitor", "before", "after"}
            and re.fullmatch(PREFIX + "[a-f0-9]{24}", owner["name"])
            and all(type(owner[key]) is int and owner[key] >= 0 for key in ("monitor", "id", "before", "after")),
            "Invalid provider ownership record.")
    return owner


def record(root, owner):
    # Reserve the unique marker before the first RPC. A crash after creation
    # leaves enough evidence to reconcile the exact provider, never recreate it.
    path = root / OWNER
    if not owner["id"]:
        require(subprocess.run(["git", "check-ignore", "-q", "--", str(OWNER)], cwd=root,
                               capture_output=True).returncode == 0, "Ownership record must be Git-ignored.")
        target = path
    else:
        require(read_owner(root) == {**owner, "id": 0}, "Ownership changed during registration.")
        target = path.with_suffix(".new")
    fd = os.open(target, os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "w", encoding="ascii") as stream:
        json.dump(owner, stream)
        stream.flush()
        os.fsync(stream.fileno())
    if target != path:
        target.replace(path)


def identify(channels, owner, credentials, alias):
    ids = [c["id"] for c in channels]
    require(len(ids) == len(set(ids)) and all(type(i) is int and i > 0 for i in ids),
            "Invalid or duplicate provider IDs.")
    matches = []
    for channel in channels:
        config = json.loads(channel["config"])
        if channel["name"].startswith(PREFIX) or config["type"] == "telegram":
            matches.append((channel, config))
    if not owner:
        require(not matches, "Unowned Telegram provider found. Refusing to adopt or duplicate it.")
        return None
    require(len(matches) == 1, "Missing or ambiguous provider. Check the private ownership record.")
    channel, config = matches[0]
    require(channel["name"] == owner["name"] and (not owner["id"] or owner["id"] == channel["id"])
            and channel["active"] is True and channel["isDefault"] is False
            and config == provider(owner["name"], credentials, owner["monitor"], alias),
            "Provider identity, pairing or settings changed. No automatic overwrite.")
    return channel["id"]
