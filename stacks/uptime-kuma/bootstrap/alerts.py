"""Preview or bind one registry monitor to the paired private Telegram chat."""

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
import logging
import os
import secrets
import sys
from threading import Condition, Event

from alert_policy import (
    AlertError, PREFIX, checked_target, identify, pairing, policy, provider,
    read_owner, record, require,
)
from bootstrap import (
    KumaClient, Settings, build_project_monitor_update_payload, load_bootstrap_config,
)
from maintenance_lock import maintenance_lock


@dataclass(repr=False)
class State:
    monitors: dict
    channels: list
    page: dict
    target: dict


@contextmanager
def session(settings, config, definition, *, healthy=True):
    # Always contact the deployment's local port, never the public UI address.
    client = KumaClient("http://127.0.0.1:3001", 10)
    client.sio.reconnection = False
    received = Condition()
    login_ready = Event()
    latest = {}
    channels = None

    def notifications(items):
        nonlocal channels
        with received:
            channels = items
            received.notify_all()

    def history(idx, items, *_):
        if items:
            with received:
                previous = latest.get(str(idx))
                if not previous or items[-1]["time"] >= previous["time"]:
                    latest[str(idx)] = items[-1]
                received.notify_all()

    # Kuma registers RPC handlers asynchronously after accepting the connection.
    client.sio.on("loginRequired", lambda *_: login_ready.set())
    client.sio.on("notificationList", notifications)
    client.sio.on("heartbeatList", history)
    client.sio.on("heartbeat", lambda beat: history(beat["monitorID"], [beat]))
    try:
        client.sio.connect(client.base_url, transports=["websocket"])
        require(login_ready.wait(10), "Expected an authenticated Kuma instance on loopback.")
        require(not client.need_setup(), "Kuma must already be set up.")
        client.login(settings.admin_username, settings.read_admin_password())
        monitors = client.get_monitor_list()
        target = checked_target(monitors, definition)
        idx = str(target["id"])
        page = client.call("getStatusPage", config.status_page.slug)
        require(page.get("ok") is True, "Could not verify the core status page.")
        with received:
            require(received.wait_for(lambda: channels is not None and (not healthy or idx in latest), 10),
                    "Missing notification or heartbeat data.")
            if healthy:
                check_up(latest[idx], definition.interval_seconds)
        yield client, State(monitors, channels, page, target)
    finally:
        client.disconnect()


def check_up(beat, interval):
    stamp = datetime.fromisoformat(beat["time"]).replace(tzinfo=timezone.utc)
    age = (datetime.now(timezone.utc) - stamp).total_seconds()
    require(beat["status"] == 1 and -5 <= age <= interval + 30,
            "No recent healthy check for the target. Refusing to enable alerts.")


def write_once(client, event, data):
    # KumaClient.call retries timeouts. Here a lost ack requires fresh evidence instead.
    try:
        reply = client.sio.call(event, data=data, timeout=15)
    except Exception:
        return None
    require(isinstance(reply, dict) and reply.get("ok") is True,
            "Kuma rejected a change. Inspect a fresh preview before continuing.")
    return reply


def ensure_same(before, after, *, new_provider=None, target=None):
    protected = [c for c in after.channels if c["id"] != new_provider]
    expected = {**before.monitors, str(before.target["id"]): target or before.target}
    require(after.page == before.page and after.monitors == expected
            and sorted(protected, key=lambda c: c["id"]) == sorted(before.channels, key=lambda c: c["id"]),
            "Unexpected monitor, status page or provider change. Stop and inspect.")


def binding(state, definition, owner, credentials, alias, detach):
    target = state.target
    channel = identify(state.channels, owner, credentials, alias)
    if not owner:
        require(not detach, "No owned provider to detach.")
        require(target["maxretries"] in (0, definition.max_retries), "Unexpected current retry setting.")
        return None, definition.max_retries, True

    require(owner["monitor"] == target["id"] and owner["project"] == definition.id,
            "Provider belongs to another monitor.")
    require(not any(m["id"] != target["id"] and m["notificationIDList"].get(str(channel))
                    for m in state.monitors.values()), "Provider is linked to another monitor.")
    linked = bool(target["notificationIDList"].get(str(channel)))
    require(owner["id"] or not linked, "Unconfirmed provider already linked.")
    before, after = owner["before"], owner["after"]
    require(definition.max_retries == (before if detach else after),
            "Retry policy changed. For detach, first restore the original max_retries in monitors.yaml.")
    require(target["maxretries"] == after if linked else target["maxretries"] in (before, after),
            "Live retries changed independently. Inspect before continuing.")
    return channel, definition.max_retries, linked == detach or target["maxretries"] != definition.max_retries


def reconcile(settings, mode, *, connect=session):
    require(mode in ("preview", "preview-detach", "apply", "detach"), "Unknown operation.")
    root = settings.repo_root
    config = load_bootstrap_config(settings.resolved_config_path())
    definition, alias = policy(config)
    credentials = pairing(root)
    owner = read_owner(root)
    detach = mode in ("preview-detach", "detach")
    preview = mode in ("preview", "preview-detach")

    def open_state():
        return connect(settings, config, definition, healthy=not detach)

    with open_state() as (_, initial):
        channel, retries, edit = binding(initial, definition, owner, credentials, alias, detach)
    new = channel is None
    action = "detach" if detach else "bind"
    target = initial.target
    print(f"{definition.id} / #{target['id']}: checks {target['interval']}s, "
          f"retries {target['maxretries']} -> {retries} every {target['retryInterval']}s, "
          f"resends {target['resendInterval']}.")
    if not edit and owner and owner["id"]:
        print("No changes. No messages sent.")
        return
    print("Provider:", "create non-default" if new else "verify owned", "| monitor:", action)
    if preview:
        print("Preview only. No changes or sends.")
        return

    if new:
        owner = {"name": PREFIX + secrets.token_hex(12), "id": 0, "project": definition.id,
                 "monitor": target["id"], "before": target["maxretries"], "after": retries}
        proposed = provider(owner["name"], credentials, target["id"], alias)
        with open_state() as (client, current):
            ensure_same(initial, current)
            record(root, owner)
            reply = write_once(client, "addNotification", (proposed, None))
        with open_state() as (_, current):
            channel = identify(current.channels, owner, credentials, alias)
            require(reply is None or reply.get("id") == channel, "Provider acknowledgement mismatch.")
            ensure_same(initial, current, new_provider=channel)
            initial = current

    if not owner["id"]:
        owner = {**owner, "id": channel}
        record(root, owner)

    if edit:
        links = dict(target["notificationIDList"])
        if detach:
            links.pop(str(channel), None)
        else:
            links[str(channel)] = True
        expected = {**target, "maxretries": retries, "notificationIDList": links}
        payload = build_project_monitor_update_payload(expected, definition)
        with open_state() as (client, current):
            ensure_same(initial, current)
            require(read_owner(root) == owner and pairing(root) == credentials
                    and load_bootstrap_config(settings.resolved_config_path()) == config
                    and policy(config) == (definition, alias), "Inputs changed during setup.")
            write_once(client, "editMonitor", payload)
        with open_state() as (_, current):
            ensure_same(initial, current, target=expected)
            require(not binding(current, definition, owner, credentials, alias, detach)[2],
                    "Binding did not converge.")
    print("Verified saved provider, target, other monitors and core page. No test messages sent.")


def main(args):
    usage = "Usage: scripts/kuma-alerts.sh [preview|apply|preview-detach|detach]"
    if args in (["-h"], ["--help"]):
        print(usage)
        print("Defaults to preview. Only apply and detach change local Kuma.")
        return 0
    if args not in ([], ["preview"], ["apply"], ["preview-detach"], ["detach"]):
        print(usage, file=sys.stderr)
        return 2
    logging.disable(logging.CRITICAL)
    os.environ["no_proxy"] = os.environ["NO_PROXY"] = "*"
    try:
        settings = Settings.load()
        with maintenance_lock(settings.repo_root):
            reconcile(settings, args[0] if args else "preview")
    except AlertError as exc:
        print(f"Stopped: {exc}", file=sys.stderr)
        return 1
    except (KeyboardInterrupt, Exception):
        # Socket.IO errors and invalid configurations can include private fields.
        print("Stopped. Check the pairing, policy, lock and local Kuma. Re-preview before retrying.",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
