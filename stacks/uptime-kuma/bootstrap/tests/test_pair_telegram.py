import json
from pathlib import Path
import stat
import subprocess
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pair_telegram as pairing  # noqa: E402


TOKEN = "1234567:" + "x" * 35
CODE = "a1b2c3d4e5f6"


def message(chat_id=42, **props):
    return {"message": {
        "text": CODE, "date": 1000,
        "from": {"id": chat_id, "is_bot": False},
        "chat": {"id": chat_id, "type": "private"},
        **props,
    }}


@pytest.fixture
def project(tmp_path, monkeypatch):
    tmp_path.chmod(0o700)
    subprocess.run(["git", "init", "--quiet", str(tmp_path)], check=True)
    folder = tmp_path / "secrets"
    folder.mkdir(mode=0o700)
    (folder / ".gitignore").write_text("*\n")
    monkeypatch.setattr(pairing.getpass, "getpass", lambda prompt: TOKEN)
    monkeypatch.setattr(pairing.secrets, "token_hex", lambda _: CODE)
    monkeypatch.setattr(pairing.time, "time", lambda: 1000)
    monkeypatch.setattr("builtins.input", lambda _: "")
    return tmp_path


def test_pairs_only_explicit_private_recipient(project, monkeypatch, capsys):
    calls = []

    def fake(token, method):
        assert token == TOKEN
        calls.append(method)
        return {
            "getMe": {"is_bot": True, "username": "example_bot"},
            "getWebhookInfo": {"url": ""},
            "getUpdates": [message(11, text="/start"), message(), message()],
        }[method]

    monkeypatch.setattr(pairing, "telegram", fake)
    pairing.pair(project)
    assert calls == ["getMe", "getWebhookInfo", "getUpdates"]
    dest = project / pairing.DEST
    assert stat.S_IMODE(dest.stat().st_mode) == 0o600
    assert json.loads(dest.read_text()) == {"bot_token": TOKEN, "chat_id": 42}
    out, err = capsys.readouterr()
    assert TOKEN not in out + err
    assert "42" not in out + err
    assert CODE in out and "@example_bot" in out
    with pytest.raises(pairing.PairError, match="already exists"):
        pairing.pair(project)
    with pytest.raises(FileExistsError):
        pairing.save_pairing(dest, "other", 12)


@pytest.mark.parametrize("updates", [
    [], [message(42), message(43)], [message(text="/start")],
    [message(date=999)], [message(date=1301)],
    [message(chat={"type": "group", "id": 42})],
    [message(**{"from": {"id": 43, "is_bot": False}})],
    [message(**{"from": {"id": 42, "is_bot": True}})],
    [message(forward_origin={})], [message(via_bot={})],
    [{"edited_message": message()["message"]}],
])
def test_rejects_unverified_chat(updates):
    with pytest.raises(pairing.PairError, match="No unique"):
        pairing.private_recipient(updates, CODE, 1000)


def test_invalid_secret_paths(project):
    dest = project / pairing.DEST
    dest.symlink_to(project / "elsewhere")
    with pytest.raises(pairing.PairError, match="already exists"):
        pairing.check_destination(project)
    dest.unlink()
    (dest.parent / ".gitignore").unlink()
    with pytest.raises(pairing.PairError, match="Git"):
        pairing.check_destination(project)
    dest.parent.rename(project / "moved")
    dest.parent.symlink_to(project / "moved")
    with pytest.raises(pairing.PairError, match="Unsafe"):
        pairing.check_destination(project)


def test_existing_webhook_not_disturbed(project, monkeypatch):
    def fake(token, method):
        return {"getMe": {"is_bot": True, "username": "example_bot"},
                "getWebhookInfo": {"url": "https://example.invalid"}}[method]

    monkeypatch.setattr(pairing, "telegram", fake)
    with pytest.raises(pairing.PairError, match="Existing webhook"):
        pairing.pair(project)
    assert not (project / pairing.DEST).exists()


def test_expired_prompt_does_not_poll_or_write(project, monkeypatch):
    times = iter([1000, 1301])
    monkeypatch.setattr(pairing.time, "time", lambda: next(times))
    responses = {"getMe": {"is_bot": True, "username": "example_bot"},
                 "getWebhookInfo": {"url": ""}}
    monkeypatch.setattr(pairing, "telegram", lambda token, method: responses[method])
    with pytest.raises(pairing.PairError, match="expired"):
        pairing.pair(project)
    assert not (project / pairing.DEST).exists()


def test_failed_save_leaves_no_secret_file(project, monkeypatch):
    def fail(fd):
        raise OSError("disk error")

    target = project / pairing.DEST
    monkeypatch.setattr(pairing.os, "fsync", fail)
    with pytest.raises(OSError):
        pairing.save_pairing(target, TOKEN, 42)
    assert not target.exists()


def test_rejects_redirect_without_disclosing_path(monkeypatch):
    requests = []

    class Redirect:
        status = 302

        def __init__(self, host, timeout):
            assert host == "api.telegram.org"

        def request(self, method, path, body):
            requests.append((method, path, body))

        def getresponse(self):
            return self

        def close(self):
            pass

    monkeypatch.setattr(pairing.http.client, "HTTPSConnection", Redirect)
    with pytest.raises(pairing.PairError, match="HTTP 302") as error:
        pairing.telegram(TOKEN, "getUpdates")
    assert TOKEN not in str(error.value)
    assert requests == [("POST", f"/bot{TOKEN}/getUpdates", b"")]
    with pytest.raises(pairing.PairError, match="read-only"):
        pairing.telegram(TOKEN, "sendMessage")
    assert len(requests) == 1


def test_no_secret_in_transport_error(project, monkeypatch, capsys):
    def fail(token, method):
        raise OSError("sensitive URL " + token)

    monkeypatch.setattr(pairing, "telegram", fail)
    monkeypatch.setattr(pairing, "ROOT", project)
    monkeypatch.setattr(sys, "argv", ["pair_telegram.py"])
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    previous = pairing.os.umask(0o077)
    try:
        assert pairing.main() == 1
    finally:
        pairing.os.umask(previous)
    out, err = capsys.readouterr()
    assert TOKEN not in out + err
    assert "Details withheld" in err
    assert not (project / pairing.DEST).exists()
