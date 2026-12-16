"""Coherent Root backup measurements after all application writers stop.

Root cause: beat flushes periodic-task bookkeeping on its own schedule/stop.
Measuring a running deployment before a later cold backup compares two states.
This boundary freezes writers first, uses a read-only native client, then stops
infrastructure. Only backup-only cleanup may resume the original unchanged IDs.
No image/config change, schema execution, stage promotion or rollback exists.
"""

import copy
import json
from pathlib import Path
import time
import uuid

from backup import resume_after_backup
from common import MaintenanceError, docker_json, outside_repo, run, write_json
from credentials import environment_values
from family import INFRA, REPO, stop
from root_family import RootFamily
from application import broker_inventory, remaining
from root_diagnostics import private_failure

WRITERS = ["proxy", "web", "space", "admin", "live", "beat-worker", "api", "worker"]


def held(values):
    if (any(values[n]["State"]["Running"] or values[n]["State"]["Status"] != "exited"
            or values[n]["State"]["ExitCode"] != 0 or values[n]["State"]["OOMKilled"] for n in WRITERS)
            or any(not values[n]["State"]["Running"] or values[n]["State"]["OOMKilled"] for n in INFRA)):
        raise MaintenanceError("Root measurements require all application writers held and infrastructure running")


class RootHeldReadback:
    """Read-only native measurements while all application writers remain held."""
    def __init__(self, guard, folder):
        if not isinstance(guard, RootFamily):
            raise MaintenanceError("Held readback requires the separate Root admission guard")
        self.guard = guard
        self.folder = outside_repo(folder, REPO)
        if self.folder.exists() and (not self.folder.is_dir() or self.folder.stat().st_mode & 0o077):
            raise MaintenanceError("Held readback evidence folder must be private")
        self.folder.mkdir(mode=0o700, exist_ok=True)

    def read(self, script):
        """Original backend/env, no mounts, read-only PG transactions and rootfs."""
        values = self.guard.inspect()
        held(values)
        api = values["api"]
        networks = list(api["NetworkSettings"]["Networks"])
        metadata = docker_json("image", "inspect", api["Image"])[0]
        if len(networks) != 1 or metadata["Id"] != api["Image"] or metadata["Config"].get("Volumes"):
            raise MaintenanceError("Root reader requires the single owned network and no image data volumes")
        environment = dict(environment_values(api["Config"]["Env"]))
        environment["PGOPTIONS"] = (environment.get("PGOPTIONS", "") + " -c default_transaction_read_only=on").strip()
        name = "ops-board-root-reader-" + uuid.uuid4().hex
        command = ["docker", "run", "--name", name, "--rm", "--pull", "never", "--read-only", "--cap-drop", "ALL",
                   "--security-opt", "no-new-privileges:true", "--tmpfs", "/tmp:rw,mode=1777",
                   "--tmpfs", "/code/plane/logs:rw,mode=1777", "--network", networks[0],
                   "--user", api["Config"].get("User") or "0", "--workdir", api["Config"].get("WorkingDir") or "/",
                   "--label", "ops-board.root-readback=held-infrastructure", "--entrypoint", "python"]
        for key, value in sorted(environment.items()):
            command += ["--env", key + "=" + value]
        readonly = ("from django.db import connection; c=connection.cursor();"
                    "c.execute('SHOW default_transaction_read_only');"
                    "assert c.fetchone()==('on',);c.close();\n")
        wrapper = ("import signal,sys,runpy;signal.alarm(105);sys.argv=['manage.py','shell','-c'," + repr(readonly + script)
                   + "];runpy.run_path('manage.py',run_name='__main__')")
        try:
            output = run(command + [api["Image"], "-c", wrapper], timeout=120)
            return json.loads(next(line for line in reversed(output.splitlines()) if line.startswith("{")))
        except MaintenanceError as error:
            # subprocess exceptions carry argv, including env/session secrets.
            try:
                private_failure(self.folder, name + '-failure.json', error)
            finally:
                raise MaintenanceError("Root reader failed; diagnostic retention attempted privately") from None
        except (ValueError, StopIteration):
            raise MaintenanceError("Root readback did not return structured evidence") from None
        finally:
            # The client alarm precedes the Docker timeout. Only an exact owned
            # transient name may be settled if the CLI fails before --rm finishes.
            remaining = run(["docker", "ps", "-aq", "--filter", "name=^/" + name + "$"]).split()
            if remaining:
                run(["docker", "rm", "-f", name])
            self.guard.inspect()


class RootBackupBoundary(RootHeldReadback):
    """Caller holds the actual shared lock throughout freeze/read/archive/resume."""
    def __init__(self, guard, folder):
        if not isinstance(guard, RootFamily):
            raise MaintenanceError("Root backup boundary requires the separate Root admission guard")
        self.guard = guard
        self.folder = outside_repo(folder, REPO)
        if self.folder.exists():
            raise MaintenanceError("Root backup boundary requires a fresh attempt directory")
        self.original = copy.deepcopy(guard.inspect(complete=True))
        self.prior_running = [c["Id"] for c in self.original.values() if c["State"]["Running"]]
        if len(self.prior_running) != 12 or self.original["migrator"]["State"]["Running"]:
            raise MaintenanceError("Root backup boundary requires the running complete cohort and historical job")
        self.folder.mkdir(mode=0o700)
        self.paused, self.outstanding = [], set()
        write_json(self.folder / "intent.json", {"purpose": "backup-only-coherent-measurements",
                   "original": self.original, "no_version_or_config_mutation": True})

    def stop_role(self, role):
        values = self.guard.inspect()
        value = values[role]
        if value["Id"] != self.original[role]["Id"] or not value["State"]["Running"] or role == "migrator":
            raise MaintenanceError("Root stop is not the original running long-lived role")
        self.paused.append(value["Id"])
        self.outstanding.add(value["Id"])
        write_json(self.folder / "stop-intents.json", {"paused": self.paused, "outstanding": sorted(self.outstanding)})
        state = stop(value["Id"])
        self.outstanding.remove(value["Id"])
        write_json(self.folder / (role + "-stopped.json"), state)
        write_json(self.folder / "stop-intents.json", {"paused": self.paused, "outstanding": sorted(self.outstanding)})
        self.guard.inspect()

    def hold_writers(self, *, timeout=120):
        if type(timeout) is not int or not 1 <= timeout <= 120 or self.paused:
            raise MaintenanceError("Root writer hold must be a fresh bounded attempt")
        for role in WRITERS[:-1]:
            self.stop_role(role)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            values = self.guard.inspect()
            worker = values["worker"]
            expected = "celery@" + worker["Config"]["Hostname"]
            tasks = {kind: docker_json("exec", worker["Id"], "celery", "-A", "plane", "inspect", kind,
                                      "--json", "--timeout", "3", timeout=remaining(deadline))
                     for kind in ["active", "reserved", "scheduled"]}
            if any(set(response) != {expected} or type(response[expected]) is not list for response in tasks.values()):
                raise MaintenanceError("Root drain requires exactly the owned Celery responder")
            broker = broker_inventory(values["plane-mq"]["Id"], deadline)
            if all(not response[expected] for response in tasks.values()) and all(
                    q["messages_ready"] == q["messages_unacknowledged"] == 0 for q in broker["queues"]):
                write_json(self.folder / "drain.json", {"celery": tasks, **broker})
                break
            time.sleep(min(2, max(0, deadline - time.monotonic())))
        else:
            raise MaintenanceError("Root work did not drain within the bound; no discarding")
        self.stop_role("worker")
        values = self.guard.inspect()
        held(values)
        return values

    def stop_infrastructure(self):
        held(self.guard.inspect())
        for role in reversed(INFRA):
            self.stop_role(role)
        final = self.guard.inspect()
        if any(c["State"]["Running"] for c in final.values()):
            raise MaintenanceError("Root cold boundary still has a running scoped container")
        return final

    def resume_backup_only(self, *, timeout=180):
        """Never used for an upgrade; the exact original config/IDs must persist."""
        self.guard.inspect()
        proof = resume_after_backup(self.paused, self.outstanding, timeout, prior_running=self.prior_running)
        write_json(self.folder / "cleanup.json", proof)
        if not proof["ready"]:
            raise MaintenanceError("Root backup cleanup is not certified; preserve held state")
        self.guard.inspect(complete=True)
        self.guard.wait_api()
        return proof
