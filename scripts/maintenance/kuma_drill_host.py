"""One locked, disposable host worker. No live input or backup path arguments."""

import base64
from contextlib import ExitStack
from datetime import datetime, timezone
import json
from pathlib import Path
import secrets
import signal
import sys
import tarfile
import time

import cleanup
from common import MaintenanceError, lock
import kuma_bundle as bundle
from kuma_bundle import require
from kuma_database import consistent
from kuma_lab import APP, environment, preflight, spec
import kuma_restore as restore
from kuma_restore import checked_history as history
from kuma_volume import launch, run_client
import kuma_online as online
import kuma_verifier as verifier

MAX_PACKET = 16 * 1024**2
REVISION = "synthetic-locked-drill-v1"


def protected():
    data = cleanup.inventory()
    return {
        "containers": {c["Id"]: (cleanup.container_signature(c), c["State"].get("Health", {}).get("Status"),
                                  c["HostConfig"].get("PortBindings")) for c in data["containers"]},
        "volumes": {v["Name"]: cleanup.volume_signature(v) for v in data["volumes"]},
        "networks": {n["Id"]: (n["Name"], sorted(n.get("Containers") or {})) for n in data["networks"]},
        "images": {i["Id"]: (sorted(i.get("RepoTags") or []), sorted(i.get("RepoDigests") or []))
                   for i in data["images"]},
    }


def compare_inventory(initial, final):
    changes = []
    for kind, old in initial.items():
        new = final[kind]
        added = len(new.keys() - old.keys())
        removed = len(old.keys() - new.keys())
        changed = sum(old[k] != new[k] for k in old.keys() & new.keys())
        if added or removed or changed:
            changes.append(f"{kind}: {added} added, {removed} removed, {changed} changed")
    require(not changes, "Docker inventory changed; inspect before retrying. " + "; ".join(changes))
    print("Protected inventory unchanged: " + ", ".join(f"{len(v)} {k}" for k, v in final.items()), flush=True)


def fixture(lab, cfg, action, before, after):
    result = run_client(lab, "kuma_fixture.cjs", dict(cfg, action=action, fromFrontend=before, toFrontend=after))
    require(result["sends"] == (2 if action == "exercise" else 0)
            and (result["probes"] == 0) == (action == "check"), "Unexpected fixture counts")
    print(f"{action}: {result['probes']} gateway checks, {result['sends']} loopback messages", flush=True)


def inputs(cfg, image):
    env = {"ADMIN_USERNAME": cfg["user"], "ADMIN_PASSWORD_FILE": bundle.ADMIN, "DB_TYPE": "embedded-mariadb"}
    registry = cfg.get("registry", {})
    compose = spec(False)
    compose["services"][APP]["image"] = image
    files = {
        bundle.REGISTRY: registry, bundle.PAIR: cfg["pair"], bundle.OWNER: cfg["owner"],
        bundle.KUMA + "/compose.yaml": compose,
        bundle.KUMA + "/bootstrap/alerts.yaml": [{"id": cfg["owner"]["project"], "alias": cfg["alias"]}],
    }
    return {bundle.ADMIN: cfg["password"].encode(),
            bundle.ENV: "".join(f"UPTIME_KUMA_{k}={env[k]}\n" for k in sorted(env)).encode(),
            **{k: json.dumps(v, sort_keys=True).encode() for k, v in files.items()}}


def frozen(db, directory):
    require(db.query("SELECT COUNT(*) FROM monitor WHERE active <> 0") == ["0"], "Active poller")
    report = db.inspect(directory)
    require((report["monitors"], report["users"], report["bindings"]) == (9, 1, 1),
            "Synthetic monitor, admin or binding count changed")
    rows = db.query("SELECT monitor_id, status FROM heartbeat ORDER BY id")
    states = {}
    for row in rows:
        key, value = row.split("\t")
        states[key] = value
    require(len(states) == 9 and set(states.values()) == {"1"}, "Missing UP checks")
    return report


def verify_dump(work, before, after):
    with verifier.verifier(work.parent, 120) as db:
        restored = db.restore(work / "database.sql")
    consistent(before, after, restored)
    require(before == restored == after, "History or settings moved while fenced")


def capture(lab, cfg, db, report):
    root = lab.folder / "inputs"
    work = lab.folder / "outgoing"
    work.mkdir()
    for name, data in inputs(cfg, verifier.IMAGE).items():
        path = root / (".env" if name == bundle.ENV else name)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as output:
            output.write(data)
    before, after = online.capture(root, work, db, online.data_paths(db.identity, 60))
    require(report == before, "Snapshot did not start at the fenced watermark")
    verify_dump(work, before, after)
    name = datetime.now(timezone.utc).strftime("kuma-%Y%m%dT%H%M%SZ-") + secrets.token_hex(6)
    saved = bundle.publish(work, name, report, REVISION, image=verifier.IMAGE)
    require(sum(p.stat().st_size for p in saved.iterdir()) < MAX_PACKET // 2, "Synthetic bundle too large")
    return {"name": name, "files": {p: base64.b64encode((saved / p).read_bytes()).decode()
                                     for p in bundle.MEMBERS}}


def unpack(folder, packet, cfg, origin, *, qualify=False):
    require(bundle.NAME.fullmatch(packet["name"]) and set(packet["files"]) == bundle.MEMBERS,
            "Invalid transfer packet")
    saved = folder / packet["name"]
    saved.mkdir()
    for name, text in packet["files"].items():
        with (saved / name).open("xb") as stream:
            stream.write(base64.b64decode(text, validate=True))
    meta = bundle.validate(saved)
    require(meta["revision"] == REVISION and meta["image"] == origin and origin != verifier.IMAGE,
            "Wrong bundle provenance")
    bundle.verify_files(saved)
    with tarfile.open(saved / "config.tar") as archive:
        actual = {m.name: archive.extractfile(m).read() for m in archive}
    require(actual == inputs(cfg, origin), "Not this run's exact synthetic files")
    with tarfile.open(saved / "data.tar") as archive:
        require(archive.extractfile("upload/rehearsal.bin").read() == base64.b64decode(cfg["file"]),
                "Upload mismatch")
    report = meta["verification"]
    if not qualify:
        verify_dump(saved, report, report)
    return saved, report, dict(cfg, password=actual[bundle.ADMIN].decode())


def seed_history(lab, db):
    require(lab.inspect(APP)["Id"] == db.identity and lab.project.startswith("ops-board-rehearsal-kuma-source-")
            and db.query("SELECT COUNT(*) FROM monitor WHERE active=0") == ["9"],
            "History generator is restricted to paused synthetic sources")
    # Use MariaDB's sequence engine only inside this disposable source.
    db.query("INSERT INTO heartbeat (id,monitor_id,status,msg,time,ping,duration) "
             "SELECT 1000000+seq*2, ELT(1+MOD(seq,9),1,2,3,4,5,7,8,9,10), 1, '200 - Synthetic', "
             "DATE_SUB(UTC_TIMESTAMP(),INTERVAL (2242-FLOOR(seq/9)) SECOND), 10, 1 "
             "FROM seq_1_to_20160 ORDER BY seq")


def qualify_restore(folder, request, engine, used):
    from archives import sha256
    import kuma_restore_policy as policy

    packet, cfg = request["packet"], request["config"]
    saved, report, cfg = unpack(folder, packet["bundle"], cfg, bundle.IMAGE, qualify=True)
    root, state = folder / "private-checkout", folder / "test-state"
    state.mkdir()
    (root / "secrets").mkdir(parents=True)
    (root / bundle.REGISTRY).parent.mkdir(parents=True)
    registry = cfg["registry"]
    for monitor, row in zip(registry["monitors"][:5], cfg["monitors"][:5]):
        monitor["frontend_url"] = row["frontend"]
    (root / bundle.REGISTRY).write_text(json.dumps(registry))
    (root / policy.ALERTS).write_text(json.dumps([{"id": cfg["owner"]["project"], "alias": cfg["alias"]}]))
    (root / bundle.KUMA / "compose.yaml").write_text("synthetic destination\n")
    test_env = (f"UPTIME_KUMA_ADMIN_USERNAME=\nUPTIME_KUMA_ADMIN_PASSWORD_FILE={bundle.ADMIN}\n"
                f"UPTIME_KUMA_BOOTSTRAP_CONFIG={bundle.REGISTRY}\nUPTIME_KUMA_NETWORK=frontends\n"
                "UPTIME_KUMA_DB_TYPE=embedded-mariadb\nUPTIME_KUMA_ENABLE_EMBEDDED_MARIADB=1\n"
                "UNRELATED=preserve-this\n").encode()
    (root / ".env").write_bytes(test_env)
    snap = policy.snapshot(root, saved, sha256(saved / "manifest.json"), report["last_heartbeat"], drill=True)
    restore.plan_space(used, bundle.validate(saved))
    require(restore.operate(root, state, engine, snap) == packet["history"], "Wrong incoming history")
    value = restore.operate(root, state, engine, snap, stage=True)
    require((root / ".env").read_bytes() == test_env.replace(b"USERNAME=\n", b"USERNAME=rehearsal\n")
            and (state / "kuma-staged.json").is_file(), "Synthetic file merge failed")
    with tarfile.open(saved / "config.tar") as original:
        for name in policy.PRIVATE:
            require(bundle.config_input(root, name) == original.extractfile(name).read(), "Private file differs")
    return {"beats": report["heartbeats"], "history": value}


def handoff(lab, stage, cfg, packet):
    destination = stage == "target"
    if stage == "source":
        db = launch(lab)
        fixture(lab, cfg, "seed", False, False)
        if cfg.get("qualify"):
            seed_history(lab, db)
    else:
        origin = bundle.IMAGE if destination else bundle.ARM_IMAGE
        saved, previous, cfg = unpack(lab.folder, packet["bundle"], cfg, origin)
        lab.populate(saved, previous)
        db = launch(lab)
        require(frozen(db, lab.folder) == previous, "Post-start state differs from the sealed import")
        last = previous["last_heartbeat"]
        require(history(db, last) == packet["history"], "History changed on import")
        fixture(lab, cfg, "check", not destination, not destination)
        require(frozen(db, lab.folder) == previous, "Restored pollers did not stay fenced")
        fixture(lab, cfg, "exercise", not destination, destination)
        require(history(db, last) == packet["history"], "Old history changed after activation")
    report = frozen(db, lab.folder)
    if stage != "source":
        require(report["last_heartbeat"] > previous["last_heartbeat"], "No new history")
    watermark = history(db, report["last_heartbeat"])
    lab.stop(APP)
    db = launch(lab, restart=True)
    fixture(lab, cfg, "check", destination, destination)

    def check():
        require(lab.inspect(APP)["State"]["Running"] and frozen(db, lab.folder) == report
                and history(db, report["last_heartbeat"]) == watermark, "Fence changed")
        return report["heartbeats"]

    result = {"beats": check(), "history": watermark}
    if stage != "rollback":
        result["bundle"] = capture(lab, cfg, db, report)
    print(f"{stage}: {check()} heartbeats preserved, 9 paused after restart", flush=True)
    return result, check


def message(value):
    print(json.dumps(value, separators=(",", ":")), file=sys.__stdout__, flush=True)


def interrupted(*_):
    raise MaintenanceError("Controller interrupted or idle")


def receive():
    signal.alarm(420)
    try:
        data = sys.stdin.readline(MAX_PACKET + 1)
        require(len(data) <= MAX_PACKET, "Oversize request")
        return json.loads(data) if data else {"op": "finish"}
    finally:
        signal.alarm(0)


def serve(folder, host):
    for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGALRM):
        signal.signal(sig, interrupted)
    state = (Path("/mnt/projects/ops-board-arm64-state") if host == "target"
             else Path.home() / ".local/state/ops-board")
    require(host in {"source", "target"} and state.is_dir() and state.resolve() == state,
            "Expected maintenance lock directory")
    with lock(state / "maintenance.lock"):
        machine = preflight(host, folder)
        initial = protected()
        message({"engine": machine})
        stages = [host] if host == "target" else ["source", "rollback"]
        engine = None
        fences = []
        with ExitStack() as stack:
            stack.callback(lambda: compare_inventory(initial, protected()))
            while True:
                request = receive()
                op = request["op"]
                if op == "finish":
                    break
                if op == "check":
                    require(fences, "Nothing fenced")
                    message({"beats": [check() for check in fences]})
                    continue
                if host == "target" and op in ("preview", "qualify"):
                    require(stages == ["target"], "Already used the target worker")
                    if op == "preview":
                        engine, used = restore.host_preview(Path("/mnt/projects/ops-board"), state)
                        message({"ready": True})
                    else:
                        require(engine, "Preview the ARM host before qualifying restore")
                        stages.pop()
                        message(qualify_restore(folder, request, engine, used))
                    continue
                require(stages and op == stages.pop(0), "Unexpected stage")
                preflight(op, folder)
                sub = folder / op
                sub.mkdir()
                lab = stack.enter_context(environment(sub, op))
                for check in fences:
                    check()
                result, check = handoff(lab, op, request["config"], request.get("packet"))
                fences.append(check)
                message(result)
            for check in fences:
                check()
