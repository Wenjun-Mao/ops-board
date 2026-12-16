from contextlib import contextmanager, nullcontext
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import alert_policy as ap
import alerts
import bootstrap

TOKEN = "123456789:" + "z" * 35
CONFIG = Path(__file__).resolve().parents[1] / "monitors.yaml"


class FakeKuma:
    def __init__(self, definition):
        self.monitors = {"7": {
            **bootstrap.build_project_monitor_payload(definition), "id": 7,
            "maxretries": 0, "notificationIDList": {"2": True}, "timeout": 11,
            "tags": [{"id": 88}], "maintenance": False,
        }, "8": {"id": 8, "name": "Unrelated", "notificationIDList": {"2": True}}}
        self.channels = [{"id": 2, "name": "Other", "config": '{"type":"other"}'}]
        self.page = {"ok": True, "ids": [8]}
        self.writes = []
        self.lost = self.interrupt = self.drop = None
        self.sio = self

    def get_monitor_list(self):
        return deepcopy(self.monitors)

    def edit_monitor(self, payload):
        self.call("editMonitor", payload, 15)

    @contextmanager
    def connect(self, settings, config, definition, *, healthy):
        monitors = self.get_monitor_list()
        yield self, alerts.State(monitors, deepcopy(self.channels), deepcopy(self.page),
                                 ap.checked_target(monitors, definition))

    def call(self, event, data, timeout):
        self.writes.append(event)
        if self.drop == event:
            raise TimeoutError(TOKEN)
        if event == "addNotification":
            config, identity = data
            assert identity is None
            self.channels.append({"id": 3, "active": True, "isDefault": False,
                                  "name": config["name"], "config": json.dumps(config)})
        else:
            assert event == "editMonitor"
            self.monitors[str(data["id"])] = deepcopy(data)
        if self.interrupt == event:
            raise KeyboardInterrupt
        if self.lost == event:
            raise TimeoutError(TOKEN)
        return {"ok": True, "id": 3}


@pytest.fixture
def pilot(tmp_path, monkeypatch):
    config = tmp_path / "monitors.yaml"
    config.write_bytes(CONFIG.read_bytes())
    creds = tmp_path / ap.DEST
    creds.parent.mkdir(mode=0o700)
    creds.write_text(json.dumps({"bot_token": TOKEN, "chat_id": 12345}))
    creds.chmod(0o600)
    settings = bootstrap.Settings(repo_root=tmp_path, bootstrap_config=config)
    definition, _ = ap.policy(bootstrap.load_bootstrap_config(config))
    client = FakeKuma(definition)
    monkeypatch.setattr(ap.subprocess, "run", lambda *a, **kw: SimpleNamespace(returncode=0))
    return SimpleNamespace(root=tmp_path, config=config, settings=settings, client=client,
                           target=client.monitors["7"], run=lambda mode: alerts.reconcile(
                               settings, mode, connect=client.connect))


def test_dry_run_then_apply_and_bootstrap_converge(pilot, capsys):
    pilot.run("preview")
    assert not pilot.client.writes and ap.read_owner(pilot.root) is None
    initial = deepcopy(pilot.client.monitors)
    pilot.run("apply")
    pilot.run("preview")
    pilot.run("apply")
    assert pilot.client.writes == ["addNotification", "editMonitor"]
    initial["7"].update(maxretries=5, notificationIDList={"2": True, "3": True})
    assert pilot.client.monitors == initial
    saved = json.loads(pilot.client.channels[1]["config"])
    assert saved["applyExisting"] is saved["isDefault"] is saved["telegramSendSilently"] is False
    assert saved["telegramProtectContent"] and saved["telegramUseTemplate"]
    assert "monitorJSON.id == 7" in saved["telegramTemplate"]
    assert "Media gateway" in saved["telegramTemplate"]
    assert not any(s in saved["telegramTemplate"] for s in ("{{", "Spark", "http", "msg"))
    assert TOKEN not in (pilot.root / ap.OWNER).read_text()
    definition, _ = ap.policy(bootstrap.load_bootstrap_config(pilot.config))
    bootstrap.reconcile_project_monitors(pilot.client, [definition])
    assert len(pilot.client.writes) == 2
    pilot.client.monitors["7"]["interval"] = 90
    bootstrap.reconcile_project_monitors(pilot.client, [definition])
    assert pilot.client.monitors == initial
    out, err = capsys.readouterr()
    assert "No changes." in out and TOKEN not in out + err


@pytest.mark.parametrize("event", ["addNotification", "editMonitor"])
def test_lost_ack_reads_back_without_replay(pilot, event):
    pilot.client.lost = event
    pilot.run("apply")
    assert pilot.client.writes == ["addNotification", "editMonitor"]


@pytest.mark.parametrize("event", ["addNotification", "editMonitor"])
def test_interrupted_after_write_resumes_without_replay(pilot, event):
    pilot.client.interrupt = event
    with pytest.raises(KeyboardInterrupt):
        pilot.run("apply")
    pilot.run("apply")
    assert pilot.client.writes == ["addNotification", "editMonitor"]


@pytest.mark.parametrize("event", ["addNotification", "editMonitor"])
def test_unproven_write_stops(pilot, event):
    pilot.client.drop = event
    with pytest.raises(ap.AlertError):
        pilot.run("apply")
    assert pilot.client.writes.count(event) == 1
    assert pilot.client.monitors["7"] == pilot.target


def test_explicit_detach_requires_matching_registry_and_preserves_provider(pilot):
    pilot.run("apply")
    with pytest.raises(ap.AlertError):
        pilot.run("detach")
    pilot.config.write_text(pilot.config.read_text().replace("max_retries: 5", "max_retries: 0"))
    pilot.run("preview-detach")
    assert len(pilot.client.writes) == 2
    pilot.run("detach")
    pilot.run("detach")
    assert len(pilot.client.writes) == 3
    assert pilot.client.monitors["7"] == pilot.target
    assert len(pilot.client.channels) == 2


@pytest.mark.parametrize("change", [
    {"maxretries": 1}, {"interval": 10}, {"active": False}, {"maintenance": True},
    {"upsideDown": True}, {"description": ""}, {"id": 6}, {"resendInterval": 10},
])
def test_drift_stops_before_creation(pilot, change):
    pilot.target.update(change)
    with pytest.raises(ap.AlertError):
        pilot.run("apply")
    assert not pilot.client.writes


@pytest.mark.parametrize("change", ["id", "duplicate", "stolen", "token", "elsewhere", "missing"])
def test_refuses_lost_identity_and_redirects(pilot, change):
    pilot.run("apply")
    channel = pilot.client.channels[-1]
    if change == "id":
        channel["id"] = 9
    if change == "duplicate":
        pilot.client.channels.append(dict(channel))
    if change == "stolen":
        channel["name"] = "different"
    if change == "token":
        channel["config"] = channel["config"].replace(TOKEN, "redirected")
    if change == "elsewhere":
        pilot.client.monitors["8"]["notificationIDList"]["3"] = True
    if change == "missing":
        (pilot.root / ap.OWNER).unlink()
    with pytest.raises(ap.AlertError):
        pilot.run("apply")
    assert len(pilot.client.writes) == 2


def test_duplicate_marker_refused(pilot):
    pilot.client.monitors["8"]["description"] = pilot.target["description"]
    with pytest.raises(RuntimeError):
        pilot.run("apply")
    assert not pilot.client.writes


def test_unsafe_or_removed_policy(pilot, tmp_path):
    config = bootstrap.load_bootstrap_config(pilot.config)
    path = tmp_path / "alerts.yaml"
    for contents in ("[]", '- id: spark-h3-gateway\n  alias: "{{ msg }}"', "- id: unknown\n  alias: Safe"):
        path.write_text(contents)
        with pytest.raises(ap.AlertError):
            ap.policy(config, path)


def test_insecure_pairing(pilot):
    (pilot.root / ap.DEST).chmod(0o644)
    with pytest.raises(ap.AlertError):
        pilot.run("preview")
    assert not pilot.client.writes


def test_recent_up_only():
    now = datetime.now(timezone.utc)
    alerts.check_up({"status": 1, "time": now.isoformat()}, 60)
    for status, age in ((0, 1), (1, 91), (2, 10), (3, 1)):
        with pytest.raises(ap.AlertError):
            alerts.check_up({"status": status, "time": (now - timedelta(seconds=age)).isoformat()}, 60)


@pytest.mark.parametrize("flag", ["-h", "--help"])
def test_cli_help_needs_no_settings(monkeypatch, capsys, flag):
    monkeypatch.setattr(alerts.Settings, "load", lambda: pytest.fail("help loaded settings"))
    assert alerts.main([flag]) == 0
    assert "Defaults to preview" in capsys.readouterr().out


def test_cli_defaults_to_preview_redacts_errors(monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(alerts, "maintenance_lock", lambda root: nullcontext())
    monkeypatch.setattr(alerts, "reconcile", lambda s, mode: calls.append(mode))
    assert alerts.main([]) == 0
    assert calls == ["preview"]

    def fail(*args):
        raise RuntimeError(TOKEN)

    monkeypatch.setattr(alerts, "reconcile", fail)
    assert alerts.main(["apply"]) == 1
    assert alerts.main([TOKEN]) == 2
    out, err = capsys.readouterr()
    assert TOKEN not in out + err
