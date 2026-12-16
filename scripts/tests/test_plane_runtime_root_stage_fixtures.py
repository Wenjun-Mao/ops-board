"""Synthetic native readback inputs only; no deployment, env files or Docker IO."""

import copy
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/maintenance"))
sys.path.insert(0, str(ROOT / "stacks/plane/maintenance/runtime"))

import root_family as R
import root_stage_contract as S


def native_id(value):
    return hashlib.sha256(value.encode()).hexdigest()


def metadata(ref, version, *, anonymous=False):
    return {"Id": "sha256:" + native_id(ref), "Os": "linux", "Architecture": "amd64", "Config": {
        "Env": ["PATH=/usr/local/bin:/usr/bin", "IMAGE_VERSION=" + version, "UNSET=default"],
        "Cmd": ["server", version], "Entrypoint": ["entrypoint"], "User": "", "WorkingDir": "/code",
        "Volumes": {"/data": {}} if anonymous else {}, "ExposedPorts": {"8000/tcp": {}},
        "Labels": {"org.opencontainers.image.version": version}}}


class StageFixture:
    def __init__(self):
        self.manifest = json.loads((ROOT / "stacks/plane/maintenance/release.json").read_text())
        self.images, self.containers = {}, []
        self.declared = {"name": "ops-board", "services": {}, "volumes": {},
                         "networks": {"default": {"name": "ops-board_default"}},
                         "secrets": {"owned": {"file": str(ROOT / "fixture-private-secret")}}}
        for role in sorted(R.ROLES):
            ref = {"plane-db": "postgres:15.7-alpine", "plane-redis": "valkey/valkey:7.2.11-alpine",
                   "plane-minio": "quay.io/minio/minio@sha256:" + "d" * 64,
                   "plane-mq": "rabbitmq:3.13.6-management-alpine"}.get(role)
            if ref is None:
                app = "backend" if role in S.BACKENDS else {"web": "frontend"}.get(role, role)
                ref = "makeplane/plane-" + app + ":v1.3.1"
            image = metadata(ref, "old", anonymous=role == "plane-minio")
            self.images[ref] = self.images[image["Id"]] = image
            service = {"image": ref, "environment": {"SECRET_KEY": "fixture-owned-secret", "UNSET": None},
                       "networks": {"default": None}, "container_name": "plane-" + role, "deploy": {"replicas": 1}}
            if role == "migrator":
                service["deploy"]["restart_policy"] = {"condition": "on-failure"}
            else:
                service["restart"] = "always"
            if role in S.BACKENDS:
                service["command"] = ["/code/launch-" + role + ".sh"]
                service["environment"]["DATABASE_URL"] = "postgresql://owned:fixture@plane-db/plane"
            if role == "api":
                service.update(user="1000", working_dir="/app", secrets=["owned"])
                service["environment"]["IMAGE_VERSION"] = "old"
            if role == "plane-mq":
                service["environment"].update(RABBITMQ_NODENAME="rabbit@refreshed-native", RABBITMQ_USE_LONGNAME="false",
                    RABBITMQ_ERLANG_COOKIE="fixture-cookie-origin", RABBITMQ_DEFAULT_PASS="fixture-broker-password")
            service["volumes"] = []
            if role not in {"plane-minio", "proxy", "beat-worker"}:
                # Storage and worker uploads share one physical volume; the
                # synthetic family still models eleven persistent identities.
                key = 'uploads' if role == 'worker' else role + "-data"
                self.declared["volumes"].setdefault(key, {"name": "ops-board_" + key})
                service["volumes"].append({"type": "volume", "source": key, "target": "/data"})
            if role == "plane-minio":
                self.declared['volumes']['uploads'] = {'name': 'plane_uploads'}
                service['volumes'].append({'type': 'volume', 'source': 'uploads', 'target': '/export'})
            if role == "proxy":
                service["ports"] = [{"target": 80, "published": "8082", "host_ip": "127.0.0.1", "protocol": "tcp"}]
            config = copy.deepcopy(image["Config"])
            env = {item.split("=", 1)[0]: item.split("=", 1)[1] for item in config["Env"]}
            env.update(service["environment"])
            config.update(Image=ref, Hostname="refreshed-native" if role == "plane-mq" else native_id(role)[:12],
                          Env=[k + "=" + v for k, v in env.items() if v is not None],
                          Cmd=service.get("command", config["Cmd"]), User=service.get("user", config["User"]),
                          WorkingDir=service.get("working_dir", config["WorkingDir"]))
            config["Labels"].update({R.PREFIX + "project": "ops-board", R.PREFIX + "service": role,
                R.PREFIX + "oneoff": "False", R.PREFIX + "container-number": "1",
                R.PREFIX + "project.working_dir": str(ROOT), R.PREFIX + "project.config_files": str(ROOT / "compose.yaml"),
                R.PREFIX + "config-hash": native_id("old-config-" + role), R.PREFIX + "image": image["Id"]})
            mounts = [{"Type": "volume", "Name": self.declared["volumes"][m["source"]]["name"],
                       "Source": "/var/lib/docker/volumes/" + self.declared["volumes"][m["source"]]["name"] + "/_data",
                       "Destination": m["target"], "RW": True, "Driver": "local", "Mode": "z", "Propagation": ""}
                      for m in service["volumes"]]
            if role == "plane-minio":
                mounts.append({"Type": "volume", "Name": "c" * 64, "Source": "/var/lib/docker/volumes/" + "c" * 64 + "/_data",
                               "Destination": "/data", "RW": True, "Driver": "local", "Mode": "", "Propagation": ""})
            if role == "api":
                mounts.append({"Type": "bind", "Source": self.declared["secrets"]["owned"]["file"],
                               "Destination": "/run/secrets/owned", "RW": False, "Mode": "ro", "Propagation": "rprivate"})
            self.containers.append({"Id": native_id(role), "Image": image["Id"], "Name": "/plane-" + role,
                "Config": config, "HostConfig": {"Runtime": "runc", "Privileged": False, "ReadonlyRootfs": False, "PidMode": "",
                    "CapAdd": [], "CapDrop": [], "SecurityOpt": [], "Devices": [], "DeviceRequests": [], "AutoRemove": False,
                    "NetworkMode": "ops-board_default", "RestartPolicy": {"Name": "on-failure" if role == "migrator" else "always",
                    "MaximumRetryCount": 0}, 'OomKillDisable': False,
                    "PortBindings": {"80/tcp": [{"HostIp": "127.0.0.1", "HostPort": "8082"}]} if role == "proxy" else {}},
                "Mounts": mounts, "NetworkSettings": {"Networks": {"ops-board_default": {"IPAddress": "172.19.0.2"}}},
                "RestartCount": 0, "State": {"Status": "exited", "Running": False, "Paused": False, "Restarting": False,
                    "Dead": False, "OOMKilled": False, "ExitCode": 0, "Pid": 0, "Error": "",
                    "StartedAt": "2026-10-12T12:00:00Z", "FinishedAt": "2026-10-12T12:01:00Z",
                    "Health": {"Status": "unhealthy"}}})
            self.declared["services"][role] = service
        self.old = R.capture_contracts(self.containers, self.declared, self.images)

    def inputs(self, stage_id="4-app"):
        stage = next(s for s in self.manifest["stages"] if s["id"] == stage_id)
        candidate = copy.deepcopy(self.declared)
        version = next(iter(stage["versions"].values()))
        backend = "ops-board/plane-backend:approved-derived-input"
        refs = {}
        for role in stage["services"]:
            ref = {"plane-db": "postgres:" + version, "plane-redis": "valkey/valkey:" + version,
                   "plane-minio": version, "plane-mq": "rabbitmq:" + version}.get(role)
            if ref is None:
                ref = backend if role in S.BACKENDS else "makeplane/plane-" + {"web": "frontend"}.get(role, role) + ":" + version
            image = metadata(ref, "new", anonymous=role == 'plane-minio')
            self.images[ref] = self.images[image["Id"]] = image
            candidate["services"][role]["image"] = refs[role] = ref
        if stage_id == "4-app":
            candidate["services"]["migrator"]["profiles"] = ["manual-jobs"]
            candidate["services"]["migrator"]["deploy"]["restart_policy"] = {"condition": "none"}
        elif stage_id == "5-storage":
            candidate["services"]["plane-minio"]["command"] = ["server", "/export", "--console-address", ":9090"]
        elif stage_id == "6-rabbit-bridge":
            candidate["services"]["plane-mq"]["hostname"] = "refreshed-native"
        return {"old_capture": self.old, "candidate_declared": candidate, "images": self.images, "manifest": self.manifest,
                "stage_id": stage_id, "target_services": stage["services"], "approved_images": refs,
                "approved_backend": backend if stage_id == "4-app" else None,
                'creation_provenance': {'compose_version': '5.6.0',
                    'environment_files': [str(ROOT / '.env'), str(ROOT / 'stacks/plane/plane.env')],
                    'replacement_labels': {role: self.old['declared']['services'][role]['container_name'] for role in stage['services']}},
                "config_files": self.old["config_files"] + [str(ROOT / "stacks/plane/maintenance" / stage["overlay"])]}

    def recreate(self, transition):
        review = transition.review()
        containers, ids = copy.deepcopy(self.containers), {}
        for actual in containers:
            role = actual["Config"]["Labels"][R.PREFIX + "service"]
            if role not in review["target_services"]:
                continue
            template = review["config"]["services"][role]
            ref = review["declared"]["services"][role]["image"]
            image = self.images[ref]
            actual["Id"] = ids[role] = native_id("recreated-" + role)
            actual["Image"] = image["Id"]
            runtime = actual["Config"]
            for key in ["Volumes", "ExposedPorts"]:
                runtime[key] = copy.deepcopy(image["Config"][key])
            runtime.update(Image=ref, Hostname=template.get("hostname", actual["Id"][:12]),
                           Env=[k + "=" + v for k, v in template["environment"].items()], Cmd=template["command"],
                           Entrypoint=template["entrypoint"], User=template["user"], WorkingDir=template["working_dir"])
            runtime["Labels"].update(image["Config"]["Labels"])
            runtime["Labels"].update({R.PREFIX + "project.config_files": ",".join(review["config_files"]),
                                     R.PREFIX + 'version': review['creation_provenance']['compose_version'],
                                     R.PREFIX + 'project.environment_file': ','.join(review['creation_provenance']['environment_files']),
                                     R.PREFIX + 'replace': review['creation_provenance']['replacement_labels'][role],
                                     R.PREFIX + 'depends_on': ','.join(name + ':' + value['condition'] + ':' + str(value.get('restart', False)).lower()
                                         for name, value in review['declared']['services'][role].get('depends_on', {}).items()
                                         if name in review['target_services']),
                                     R.PREFIX + "config-hash": native_id("new-config-" + role), R.PREFIX + "image": image["Id"]})
            if role == "migrator":
                actual["HostConfig"]["RestartPolicy"]["Name"] = "no"
            actual["State"].update(Status="created", StartedAt="", FinishedAt="")
            actual["State"].pop("Health", None)
        return containers, ids

    @staticmethod
    def actor(containers, role="api"):
        return next(c for c in containers if c["Config"]["Labels"][R.PREFIX + "service"] == role)
