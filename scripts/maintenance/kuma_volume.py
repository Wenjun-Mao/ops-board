"""Fenced Kuma restore volume: create once, verify ownership, never remove live data."""

from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import secrets
import tarfile
import tempfile
import time

from arm_contract import KUMA_VOLUME
import cleanup
from common import MaintenanceError, docker_json, run
from kuma_bundle import require
from kuma_database import Database
from kuma_lab import APP, Lab, hosts_using, spec

MARKER = "ops-board.kuma-restore"
PROJECT = "ops-board"
VOLUME_LABEL = "com.docker.compose.volume"
HERE = Path(__file__).resolve().parent


def vacant(volume):
    require(volume not in run(["docker", "volume", "ls", "-q"]).split()
            and not hosts_using(volume), "Destination volume or consumer already exists; never overwrite it")


class Destination(Lab):
    """A separate worker borrows the newly provisioned volume, never a previous one."""

    def __init__(self, folder, *, drill=False):
        super().__init__(folder, "stage")
        self.nonce = secrets.token_hex(16)
        self.owner = "ops-board-rehearsal-kuma-target-" + secrets.token_hex(10) if drill else PROJECT
        self.volume = self.owner + "_scratch" if drill else KUMA_VOLUME
        self.key = "scratch" if drill else KUMA_VOLUME
        self.retain = (self.volume, self.nonce)

    def provision(self):
        vacant(self.volume)
        command = ["docker", "volume", "create", "--driver", "local"]
        for key, value in ((cleanup.LABEL, self.owner), (VOLUME_LABEL, self.key), (MARKER, self.nonce)):
            command.extend(["--label", key + "=" + value])
        require(run([*command, self.volume]).strip() == self.volume, "Volume creation failed")
        # Docker volume create can return an existing volume. Do not trust its name.
        self.signature = self.volume_identity()
        self.detached()

    def volume_identity(self):
        volume = docker_json("volume", "inspect", self.volume)[0]
        require(volume["Name"] == self.volume and volume["Driver"] == "local" and not volume.get("Options")
                and cleanup.volume_owner(volume) == self.owner
                and cleanup.labels(volume).get(VOLUME_LABEL) == self.key
                and cleanup.labels(volume).get(MARKER) == self.nonce,
                "Not the volume just created by this restore")
        return cleanup.volume_signature(volume)

    def detached(self):
        require(self.signature == self.volume_identity() and not hosts_using(self.volume),
                "Restored volume changed or still has consumers")

    def compose_spec(self):
        self.detached()
        result = spec(True)
        result["volumes"]["scratch"] = {"name": self.volume, "external": True}
        return result

    def discard_fixture(self):
        require(self.key == "scratch" and self.owner != PROJECT and self.volume == self.owner + "_scratch",
                "Only a synthetic destination can be discarded")
        self.detached()
        plan = cleanup.plan_cleanup(cleanup.inventory(), [self.owner], [self.folder],
                                    orphan_volumes=[self.volume])
        require(not any(plan[k] for k in ("containers", "networks", "images"))
                and plan["volumes"] == [self.volume]
                and plan["volume_signatures"][self.volume] == self.signature,
                "Unexpected disposable destination cleanup")
        print(f"Cleanup preview: {self.owner}, one unmounted synthetic volume; no other resources.", flush=True)
        self.detached()
        cleanup.execute_cleanup(plan)
        vacant(self.volume)


@contextmanager
def destination(folder, *, drill=False):
    target = Destination(folder, drill=drill)
    print(f"Restore worker: {target.project}; destination: {target.volume}", flush=True)
    try:
        target.provision()
        yield target
        target.detached()
    finally:
        if drill and target.signature:
            target.discard_fixture()


def launch(lab, *, restart=False):
    lab.start(APP, restart)
    cid = lab.ids[APP]
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        try:
            run(["docker", "exec", cid, "node", "-e",
                 "fetch('http://127.0.0.1:3001/').then(r=>process.exit(r.ok?0:1))"
                 ".catch(()=>process.exit(1))"], timeout=4)
            return Database(cid, 180)
        except MaintenanceError:
            require(lab.inspect(APP)["State"]["Running"], "Private Kuma startup failed")
            time.sleep(.6)
    raise MaintenanceError("Private Kuma startup timed out")


def run_client(lab, script, values):
    require(lab.inspect(APP)["State"]["Running"], "Isolated app stopped")
    with tempfile.TemporaryFile(dir=lab.folder) as stream:
        stream.write(json.dumps(values).encode())
        stream.seek(0)
        result = json.loads(run(["docker", "exec", "-i", "--workdir", "/app", lab.ids[APP],
                                 "node", "-e", (HERE / script).read_text()],
                                input_file=stream, timeout=130))
    if "error" in result:
        raise MaintenanceError(f"Offline check: {result['error']} at line {result.get('line')}")
    return result


def file_index(stream):
    result = {}
    with tarfile.open(fileobj=stream, mode="r:") as archive:
        for member in archive:
            require(member.name not in result and (member.isdir() or member.isfile()),
                    "Unexpected restored data entry")
            if member.isdir():
                result[member.name] = None
                continue
            digest = hashlib.sha256()
            with archive.extractfile(member) as data:
                for block in iter(lambda: data.read(2**20), b""):
                    digest.update(block)
            result[member.name] = digest.hexdigest()
    return result


def check_data(lab, saved):
    from kuma_online import data_export, data_paths

    cid = lab.ids[APP]
    with tempfile.TemporaryFile(dir=lab.folder) as tmp, (saved / "data.tar").open("rb") as source:
        data_export(cid, data_paths(cid, 60), tmp, 120)
        tmp.seek(0)
        require(file_index(tmp) == file_index(source), "Restored uploads or embedded settings differ")
