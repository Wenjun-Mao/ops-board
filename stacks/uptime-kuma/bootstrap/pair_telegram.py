"""Pair a dedicated Telegram bot with one private chat, without sending alerts."""

from __future__ import annotations

import getpass
import http.client
import json
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess
import sys
import time
import warnings

ROOT = Path(__file__).resolve().parents[3]
DEST = Path("secrets/telegram_alerts.json")
LIFETIME = 300


class PairError(Exception):
    """Messages are safe for the operator; never include upstream output."""


def telegram(token: str, method: str):
    if method not in {"getMe", "getWebhookInfo", "getUpdates"}:
        raise PairError("Only read-only pairing requests are permitted.")
    conn = http.client.HTTPSConnection("api.telegram.org", timeout=15)
    try:
        # No redirects, proxies, logged URLs, offsets or webhook changes.
        conn.request("POST", f"/bot{token}/{method}", body=b"")
        response = conn.getresponse()
        if response.status == 401:
            raise PairError("Token rejected. Copy only the token from BotFather.")
        if response.status != 200:
            raise PairError(f"Telegram {method} failed (HTTP {response.status}).")
        data = json.loads(response.read(2_000_000))
        if data.get("ok") is not True:
            raise PairError(f"Telegram {method} failed.")
        return data["result"]
    finally:
        conn.close()


def private_recipient(updates: list, code: str, started: int) -> int:
    matches = set()
    for update in updates:
        msg = update.get("message", {})
        if msg.get("text") != code or not started <= msg.get("date", 0) <= started + LIFETIME:
            continue
        chat = msg.get("chat", {})
        sender = msg.get("from", {})
        chat_id = chat.get("id")
        if (
            chat.get("type") == "private"
            and type(chat_id) is int
            and chat_id > 0
            and sender.get("is_bot") is False
            and sender.get("id") == chat_id
            and "forward_origin" not in msg
            and "via_bot" not in msg
        ):
            matches.add(chat_id)
    if len(matches) != 1:
        raise PairError("No unique matching private chat. Rerun with a new code.")
    return matches.pop()


def check_destination(root: Path) -> Path:
    folder = root / DEST.parent
    for parent in (root, folder):
        info = parent.lstat()
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid()
                or info.st_mode & 0o022):
            raise PairError("Unsafe project or secrets directory. Check ownership and permissions.")
    target = root / DEST
    if os.path.lexists(target):
        raise PairError("Pairing file already exists. Refusing to overwrite it.")
    ignored = subprocess.run(
        ["git", "check-ignore", "-q", "--", str(DEST)], cwd=root,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    if ignored.returncode != 0:
        raise PairError("Pairing file must be ignored by Git.")
    return target


def save_pairing(target: Path, token: str, chat_id: int) -> None:
    fd = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="ascii") as output:
            json.dump({"bot_token": token, "chat_id": chat_id}, output)
            output.flush()
            os.fsync(output.fileno())
    except BaseException:
        target.unlink()
        raise


def pair(root: Path) -> None:
    check_destination(root)
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        token = getpass.getpass("Paste only the BotFather API token (hidden), then press Enter: ").strip()
    if not re.fullmatch(r"[1-9][0-9]{4,19}:[A-Za-z0-9_-]{30,128}", token):
        raise PairError("Invalid format. Copy only the token from BotFather.")
    bot = telegram(token, "getMe")
    username = bot.get("username", "")
    if bot.get("is_bot") is not True or not re.fullmatch(r"[A-Za-z0-9_]{5,32}", username):
        raise PairError("Cannot verify bot identity.")
    if telegram(token, "getWebhookInfo").get("url") != "":
        raise PairError("Existing webhook detected. Use a new dedicated bot.")
    code = secrets.token_hex(6)
    started = int(time.time())
    print(f"Verify @{username} is your new bot. If not, cancel with Ctrl-C.")
    print(f"Send this code alone to @{username} in a private Telegram chat within 5 minutes:")
    print(code)
    input("After sending the code, press Enter here: ")
    if not started <= time.time() <= started + LIFETIME:
        raise PairError("Pairing expired. Rerun with a new code.")
    updates = telegram(token, "getUpdates")
    recipient = private_recipient(updates, code, started)
    save_pairing(check_destination(root), token, recipient)
    print("Paired one private chat. No alert sent. No monitors changed.")


def main() -> int:
    if len(sys.argv) != 1 or not sys.stdin.isatty() or not sys.stdout.isatty():
        print("Run interactively with no arguments. Never pass a token on the command line.")
        return 1
    os.umask(0o077)
    try:
        pair(ROOT)
    except PairError as exc:
        print(exc, file=sys.stderr)
        return 1
    except (EOFError, KeyboardInterrupt):
        print("\nPairing cancelled.", file=sys.stderr)
        return 1
    except Exception:
        # Network exceptions can contain the token-bearing Bot API path.
        print("Pairing failed. Check connectivity and permissions. Details withheld.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
