"""Pure, reviewed Root pre-start transitions, never lifecycle permission.

Decision: an admitted RootFamily capture describes observed runtime/job history.
A newly created migrator has no such history and cannot use that contract. Keep
its predecessor separately archived and admit a named pre-start record instead;
never fabricate timestamps or relax RootFamily readiness/completed-job guards.

Inputs are private, secret-bearing snapshots: an already admitted capture, an
explicit thirteen-role scope from Deployment.resolve_config's cumulative source
validation (validate full Root output BEFORE scoping), frozen
reference/ID image metadata and explicitly reviewed target references/paths.
Outside inventory, dotenv/source hashes, broker cookie-file origin, checkpoints,
native schema/job/health gates and a fresh reviewed post-start RootFamily capture
remain the operator's responsibilities. No IO/lifecycle runner is provided.
"""

import copy
from dataclasses import dataclass, field
import json
import re
from types import SimpleNamespace

from configuration import APPS, BACKENDS, image_contract
from credentials import environment_values, validate_environment, validate_runtime
from overlays import validate_contract
import root_family as R

STAGES = {
    "3-db": ("stage3-db.yaml", "PLANE_POSTGRES_TARGET_VERSION", "15.19-alpine", {"plane-db"}),
    "3-cache": ("stage3-cache.yaml", "PLANE_VALKEY_TARGET_VERSION", "7.2.14-alpine", {"plane-redis"}),
    "4-app": ("stage4-app.yaml", "PLANE_APP_TARGET_RELEASE", "v1.4.2", APPS),
    "5-storage": ("stage5-storage.yaml", "PLANE_STORAGE_TARGET_IMAGE", "pgsty/silo:RELEASE.2026-09-16T00-00-00Z", {"plane-minio"}),
    "6-rabbit-bridge": ("stage6-rabbit.yaml", "PLANE_RABBITMQ_TARGET_VERSION", "4.2.9-management-alpine", {"plane-mq"}),
}
ZERO_TIME = "0001-01-01T00:00:00Z"
CAPTURE_KEYS = {"declared", "config", "contracts", "config_files", "role_config_files"}


def _stage(manifest, stage_id, targets, approved_images, approved_backend):
    R.require(type(manifest.get("schema_version")) is int and manifest["schema_version"] == 2
              and manifest.get("project") == "ops-board", "Root transition requires release schema 2")
    stages = manifest.get("stages", [])
    R.require([s.get("id") for s in stages] == list(STAGES), "Exactly the five active release stages are required")
    for stage in stages:
        overlay, key, version, roles = STAGES[stage["id"]]
        R.require(stage.get("overlay") == overlay and stage.get("versions") == {key: version}
                  and len(stage.get("services", [])) == len(roles) and set(stage["services"]) == roles,
                  "Active release stage contract differs")
    deferred = manifest.get("deferred_stages", [])
    R.require(len(deferred) == 1 and deferred[0].get("id") == "6-rabbit-final"
              and deferred[0].get("services") == ["plane-mq"]
              and deferred[0].get("versions") == {"PLANE_RABBITMQ_TARGET_VERSION": "4.3.6-management-alpine"},
              "Deferred Rabbit 4.3.6 must remain non-executable")
    R.require(stage_id in STAGES, "Unknown or deferred Root stage is not executable")
    overlay, _, version, roles = STAGES[stage_id]
    R.require(type(targets) in {list, tuple, set, frozenset} and len(targets) == len(roles)
              and set(targets) == roles, "Target services must exactly match one active release stage")
    R.require(type(approved_images) is dict and set(approved_images) == roles
              and all(type(ref) is str and ref for ref in approved_images.values()), "Exact reviewed target images are required")
    expected = {"3-db": {"plane-db": "postgres:" + version},
                "3-cache": {"plane-redis": "valkey/valkey:" + version},
                "5-storage": {"plane-minio": version},
                "6-rabbit-bridge": {"plane-mq": "rabbitmq:" + version}}.get(stage_id)
    if stage_id == "4-app":
        R.require(type(approved_backend) is str and approved_backend, "App stage requires an explicit approved backend input")
        expected = {role: approved_backend if role in BACKENDS else
                    "makeplane/plane-" + {"web": "frontend"}.get(role, role) + ":" + version for role in APPS}
    else:
        R.require(approved_backend is None, "Backend approval belongs only to the app stage")
    R.require(approved_images == expected, "Target images differ from the exact approved release tuple")
    return overlay, roles


def _image(images, ref, identifier=None):
    R.require(ref in images, "Frozen Root image reference metadata is missing")
    meta = images[ref]
    identifier = meta.get("Id") if identifier is None else identifier
    R.require(type(identifier) is str and re.fullmatch(r"sha256:[a-f0-9]{64}", identifier)
              and identifier in images, "Frozen Root immutable image ID metadata is missing")
    by_id = images[identifier]
    R.require(meta.get("Id") == by_id.get("Id") == identifier and
              R.frozen(meta.get("Config")) == R.frozen(by_id.get("Config")), "Root reference/ID image metadata differs")
    R.require(all(m.get("Os") == "linux" and m.get("Architecture") == "amd64" for m in [meta, by_id]),
              "Root target/source platform must be linux/amd64")
    return meta


def _target_service(original, before, after, old_image, new_image, role):
    result = image_contract(original, old_image, new_image, before)
    for key in set(before) | set(after):
        if before.get(key) != after.get(key) or (key in before) != (key in after):
            if key in after:
                result[key] = copy.deepcopy(after[key])
            else:
                result.pop(key, None)
    defaults = new_image["Config"]
    env = dict(environment_values(defaults.get("Env")))
    for key, value in environment_values(after.get("environment")).items():
        if value is None:
            env.pop(key, None)
        else:
            env[key] = value
    result.update(image=new_image["Id"], environment=env)
    validate_environment("plane", original, result)
    for key, field in [("command", "Cmd"), ("entrypoint", "Entrypoint"), ("user", "User"), ("working_dir", "WorkingDir")]:
        value = after.get(key)
        value = defaults.get(field) if value is None else value
        if field in {"Cmd", "Entrypoint"}:
            if field == "Cmd" and after.get("command") is None and after.get("entrypoint") is not None:
                value = []
            result[key] = R.command(value)
        else:
            result[key] = value or ""
    # Actual anonymous volumes remain explicit; declaration/image defaults cannot replace them.
    result["volumes"] = copy.deepcopy(original["volumes"])
    if role == "plane-mq":
        R.require(after.get("hostname") == original["hostname"], "Broker target must preserve refreshed actual hostname")
        result["hostname"] = original["hostname"]
    elif not after.get("hostname"):
        result.pop("hostname", None)
    return result


def _stopped(container, *, created=False):
    state = container["State"]
    R.require(all(state.get(k) is False for k in ["Running", "Paused", "Restarting", "Dead", "OOMKilled"])
              and type(state.get("ExitCode")) is int and state["ExitCode"] == 0
              and type(state.get("Pid")) is int and state["Pid"] == 0 and state.get("Error") == "",
              "Root pre-start requires typed clean stopped state")
    R.require(state.get("Status") == ("created" if created else "exited"), "Wrong Root pre-start stopped/create state")
    if created:
        R.require(all(type(state.get(k)) is str and state[k] in {"", ZERO_TIME} for k in ["StartedAt", "FinishedAt"])
                  and type(container.get("RestartCount")) is int and container["RestartCount"] == 0,
                  "Recreated target must never have started; job history cannot be manufactured")


def _owned(containers, provenance):
    R.require(type(containers) in {list, tuple} and len(containers) == len(R.ROLES), "Exactly thirteen native Root readback rows are required")
    for actual in containers:
        labels = actual["Config"].get("Labels")
        R.require(type(actual.get("Id")) is str and re.fullmatch(r"[a-f0-9]{64}", actual["Id"])
                  and type(labels) is dict and all(type(v) is str for v in labels.values()),
                  "Root native identity and creation labels must be typed strings")
        R.require(type(actual["Config"].get("Env")) is list and all(type(v) is str for v in actual["Config"]["Env"]),
                  "Root native environment must be a string list")
    return R.owned(containers, provenance)


def _creation_labels(actual, previous, source, image, paths, provenance, service, selected):
    labels = actual["Config"].get("Labels") or {}
    expected = copy.deepcopy(previous["config"].get("Labels") or {})
    old_defaults = source["Config"].get("Labels") or {}
    new_defaults = image["Config"].get("Labels") or {}
    for key in set(old_defaults) | set(new_defaults):
        R.require(not key.startswith(R.PREFIX), "Image defaults cannot supply Root creation labels")
        if expected.get(key) == old_defaults.get(key):
            if key in new_defaults:
                expected[key] = new_defaults[key]
            else:
                expected.pop(key, None)
    expected.update({R.PREFIX + "project": "ops-board", R.PREFIX + "project.working_dir": str(R.REPO),
                     R.PREFIX + "oneoff": "False", R.PREFIX + "container-number": "1",
                     R.PREFIX + "project.config_files": ",".join(paths),
                     R.PREFIX + "version": provenance['compose_version'],
                     R.PREFIX + "project.environment_file": ','.join(provenance['environment_files']),
                     R.PREFIX + "replace": provenance['replacement_labels'][labels[R.PREFIX + 'service']]})
    from root_creation_dependencies import validate_label
    expected[R.PREFIX + 'depends_on'] = validate_label(labels.get(R.PREFIX + 'depends_on'), service, selected)
    # These two native Compose labels describe new creation, not historical provenance.
    for key in [R.PREFIX + "config-hash", R.PREFIX + "image"]:
        if key in labels:
            R.require(labels[key] == image["Id"] if key.endswith(".image") else
                      type(labels[key]) is str and re.fullmatch(r"[a-f0-9]{64}", labels[key]),
                      "Invalid new Root creation hash/image label")
            expected[key] = labels[key]
    R.require(labels == expected, "New Root creation labels differ from reviewed provenance")


def _native_fields(actual, previous, old_image, new_image, service, planned, mode_context=None):
    runtime = actual["Config"]
    mutable = {"Image", "Hostname", "Env", "Cmd", "Entrypoint", "User", "WorkingDir", "Labels"}
    old_config = previous["config"]
    for key in (set(old_config) | set(runtime) | set(new_image["Config"])) - mutable:
        before_default = old_image["Config"].get(key)
        expected = new_image["Config"].get(key) if old_config.get(key) == before_default else old_config.get(key)
        R.require((key in old_config or key in new_image["Config"]) and R.frozen(runtime.get(key)) == R.frozen(expected),
                  "Root native image/default config differs")
    R.require(runtime.get("Image") in {service["image"], new_image["Id"]}, "Root creation image request differs")
    if service.get("container_name"):
        R.require(actual.get("Name") == "/" + service["container_name"], "Root creation container name differs")
    R.require(type(runtime.get("Hostname")) is str and runtime["Hostname"], "Root native hostname is missing")
    if planned.get("hostname"):
        R.require(runtime["Hostname"] == planned["hostname"], "Root preserved hostname differs")
    from root_mount_initialization import host as initialized_host
    host = initialized_host(previous, actual, mode_context)
    # Retry changes are admitted only for the manifest's explicit job role by overlay validation.
    policy = actual["HostConfig"]["RestartPolicy"]
    R.require(type(policy.get("MaximumRetryCount")) is int, "Root retry count must be a native integer")
    host["RestartPolicy"].update(Name=policy["Name"], MaximumRetryCount=policy["MaximumRetryCount"])
    R.require(R.frozen(_creation_host(_created_contract(actual)["host"])) == R.frozen(_creation_host(host)),
              "Root native host/security contract differs")
    from root_mount_initialization import match
    return match(actual, previous, service, old_image, new_image, mode_context)


def _creation_host(value):
    """Only documented unset DNS lists and OOM-default pointer encodings differ.

    Keep raw observed contracts intact. A true OOM-disable flag, nonempty DNS
    list or any other host-field change still differs and refuses creation.
    """
    result = copy.deepcopy(value)
    for key in ['Dns', 'DnsOptions', 'DnsSearch']:
        if key in result and result[key] is None:
            result[key] = []
    if 'OomKillDisable' in result and result['OomKillDisable'] is None:
        result['OomKillDisable'] = False
    return result


def _created_contract(actual):
    if actual["Config"]["Labels"][R.PREFIX + "service"] != "migrator":
        return R.contract(actual)
    # Same native config canonicalization, deliberately WITHOUT completed-job history.
    config, host = copy.deepcopy(actual["Config"]), copy.deepcopy(actual["HostConfig"])
    config["Env"] = environment_values(config.get("Env"))
    for key in ["Binds", "CapAdd", "CapDrop", "SecurityOpt", "GroupAdd"]:
        if host.get(key):
            host[key] = sorted(host[key])
    for key in ["Mounts", "Devices", "DeviceRequests"]:
        if host.get(key):
            host[key] = sorted(host[key], key=R.frozen)
    if host.get("PortBindings"):
        host["PortBindings"] = {k: sorted(v or [], key=R.frozen) for k, v in host["PortBindings"].items()}
    return {"id": actual["Id"], "image": actual["Image"], "config": config, "host": host,
            "mounts": R.mounts(actual), "networks": sorted(actual["NetworkSettings"]["Networks"])}


@dataclass(frozen=True)
class RootStageTransition:
    """Frozen pure calculation. Readback methods return detached, private records."""

    _payload: str = field(repr=False)

    def review(self):
        return json.loads(self._payload)["review"]

    def creation_declaration(self):
        """Prove authored source can retain the frozen physical mounts; no IO."""
        from root_inherited_mounts import creation_declaration
        return creation_declaration(json.loads(self._payload))

    def admit_started_infrastructure(self, prestart, containers):
        from root_stage_start_contract import admit
        return admit(json.loads(self._payload), prestart, containers)

    def review_stopped_source(self, containers):
        """Initial stopped old IDs are valid here only; this admits no new capture."""
        old = json.loads(self._payload)["old"]
        values = _owned(containers, old["role_config_files"])
        for role, actual in values.items():
            _stopped(actual)
            R.require(R.frozen(R.contract(actual)) == R.frozen(old["contracts"][role]), "Stopped source differs from admitted Root capture")
        return {"kind": "reviewed-stopped-source", "ids": {role: c["Id"] for role, c in values.items()},
                "permission_to_start": False}

    def admit_prestart(self, containers, *, recreated_ids, mode_context=None):
        """Admit ONLY explicitly named new target IDs, all created and never run."""
        data = json.loads(self._payload)
        old, review, images = data["old"], data["review"], data["metadata"]
        if mode_context is not None:
            from root_mount_initialization import validate_context
            mode_context = validate_context(mode_context, review)
        targets = set(review["target_services"])
        R.require(type(recreated_ids) is dict and set(recreated_ids) == targets and
                  all(type(cid) is str and re.fullmatch(r"[a-f0-9]{64}", cid) for cid in recreated_ids.values())
                  and len(set(recreated_ids.values())) == len(targets)
                  and not set(recreated_ids.values()) & {c["id"] for c in old["contracts"].values()},
                  "Explicit target recreation requires recorded old != new native IDs")
        values = _owned(containers, review["role_config_files"])
        capture = {key: copy.deepcopy(review[key]) for key in CAPTURE_KEYS - {"contracts"}}
        capture["contracts"] = {}
        for role, actual in values.items():
            previous = old["contracts"][role]
            _stopped(actual, created=role in targets)
            if role not in targets:
                R.require(R.frozen(R.contract(actual)) == R.frozen(previous), "Untouched Root role ID/config/job history changed")
                capture["contracts"][role] = copy.deepcopy(previous)
                continue
            R.require(actual["Id"] == recreated_ids[role], "Unexpected target container ID")
            service = review["declared"]["services"][role]
            meta = _image(images, service["image"])
            R.require(actual["Image"] == meta["Id"], "Recreated target immutable image differs")
            # Creation sources explicitly bind captured anonymous volumes too;
            # a replacement image need not declare its predecessor's VOLUME.
            creation = review["creation_sources"]
            R.validate_service(actual, creation["services"][role], creation, meta)
            _creation_labels(actual, previous, images[previous["image"]], meta, review["config_files"],
                             review['creation_provenance'], service, review['target_services'])
            _native_fields(actual, previous, images[previous["image"]], meta, service,
                           review["config"]["services"][role], mode_context)
            capture["contracts"][role] = _created_contract(actual)
            capture["config"]["services"][role]["hostname"] = actual["Config"]["Hostname"]
        broker = old["contracts"]["plane-mq"]["config"]
        env = environment_values(broker["Env"])
        validate_runtime(SimpleNamespace(stack="plane", overlays=True, config=review["declared"], broker_identity={
            "hostname": broker["Hostname"], "nodename": env.get("RABBITMQ_NODENAME"),
            "longname": env.get("RABBITMQ_USE_LONGNAME")}), list(values.values()))
        return {"kind": "reviewed-root-prestart", "stage_id": review["stage_id"], "capture": capture,
                "recreations": {role: {"old_id": old["contracts"][role]["id"], "new_id": recreated_ids[role]} for role in sorted(targets)},
                "archived_migrator": copy.deepcopy(old["contracts"]["migrator"]),
                "created_states": {role: copy.deepcopy(values[role]["State"]) for role in sorted(targets)},
                "permission_to_start": False, "next_root_capture_required": True}


def plan_stage_transition(old_capture, candidate_declared, images, *, manifest, stage_id,
                          target_services, approved_images, config_files, creation_provenance, approved_backend=None):
    """Calculate one thirteen-role candidate; do not infer targets from runtime."""
    overlay, targets = _stage(manifest, stage_id, target_services, approved_images, approved_backend)
    R.require(type(old_capture) is dict and set(old_capture) == CAPTURE_KEYS
              and set(old_capture["contracts"]) == R.ROLES and set(old_capture["config"]["services"]) == R.ROLES,
              "An admitted thirteen-role Root capture is required")
    old = copy.deepcopy(old_capture)
    R.require(type(creation_provenance) is dict and set(creation_provenance) ==
              {'compose_version', 'environment_files', 'replacement_labels'}, 'Explicit current creation provenance is required')
    R.require(type(creation_provenance['compose_version']) is str and
              re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', creation_provenance['compose_version']),
              'Current native Compose version must be explicitly reviewed')
    R.require(creation_provenance['environment_files'] == [str(R.REPO / '.env'), str(R.REPO / 'stacks/plane/plane.env')],
              'Current creation must use exactly the existing Root/Plane dotenv order')
    replacements = {role: old['declared']['services'][role].get('container_name') or role + '-1' for role in targets}
    R.require(creation_provenance['replacement_labels'] == replacements,
              'Replacement provenance must bind each captured logical predecessor name')
    # Replay only previously observed contracts to reject internally inconsistent
    # inputs. Migrator timestamps come from the old archive, never a new job.
    rows = [{"Id": c["id"], "Image": c["image"], "Config": copy.deepcopy(c["config"]),
             "HostConfig": c["host"], "Mounts": list(c["mounts"].values()),
             "NetworkSettings": {"Networks": {name: {} for name in c["networks"]}},
             "State": c.get("job_timestamps", {})} for c in old["contracts"].values()]
    recaptured = R.capture_contracts(rows, old["declared"], images, config_files=old["config_files"],
                                    role_config_files=old["role_config_files"])
    R.require(R.frozen(recaptured) == R.frozen(old), "Old admitted Root capture is internally inconsistent")
    old_paths, paths = R.config_paths(old["config_files"]), R.config_paths(config_files)
    provenance = R.creation_provenance(old["role_config_files"])
    R.require(paths == old_paths + [str(R.REPO / "stacks/plane/maintenance" / overlay)],
              "Reviewed current Root inputs must append exactly the active stage overlay")
    declared = R.scope(candidate_declared)
    R.require(set(candidate_declared.get("services", {})) == R.ROLES and all(
        set(candidate_declared.get(section, {})) == set(declared[section]) for section in ["volumes", "networks", "secrets"]),
        "Candidate requires explicit thirteen-role Root scope; foreign services/resources cannot be discarded")
    validate_contract(old["declared"], declared, SimpleNamespace(project="ops-board", stack="plane", root=R.REPO, services=targets))
    R.require(all(old["declared"]["services"][role].get("healthcheck") == declared["services"][role].get("healthcheck")
                  for role in targets), "Native healthcheck declaration changes need a separate creation contract")
    if stage_id == "4-app":
        job = declared["services"]["migrator"]
        R.require(job.get("profiles") == ["manual-jobs"] and job.get("restart", "no") == "no"
                  and job.get("deploy", {}).get("restart_policy", {}).get("condition") == "none",
                  "App migrator must remain an explicit non-retrying manual job")
    config = copy.deepcopy(old["config"])
    ids = set()
    for role in sorted(R.ROLES):
        prior = old["contracts"][role]
        R.require(type(prior["id"]) is str and re.fullmatch(r"[a-f0-9]{64}", prior["id"])
                  and prior["id"] not in ids and prior["image"] == old["config"]["services"][role]["image"],
                  "Old Root ID/image contract differs")
        ids.add(prior["id"])
        old_meta = _image(images, old["declared"]["services"][role]["image"], prior["image"])
        if role in targets:
            service = declared["services"][role]
            R.require(service["image"] == approved_images[role], "Candidate differs from exact reviewed target image input")
            meta = _image(images, service["image"])
            R.require(meta["Id"] != prior["image"], "Target stage must select a new immutable image")
            config["services"][role] = _target_service(config["services"][role], old["declared"]["services"][role], service, old_meta, meta, role)
            provenance[role] = paths.copy()
    if stage_id == "4-app":
        R.require(len({config["services"][role]["image"] for role in BACKENDS}) == 1,
                  "All four app backends must share the approved immutable image")
    creation = copy.deepcopy(declared)
    creation["volumes"] = copy.deepcopy(config["volumes"])
    for role in targets:
        creation["services"][role]["volumes"] = copy.deepcopy(config["services"][role]["volumes"])
    review = {"kind": "planned-root-prestart", "stage_id": stage_id, "target_services": sorted(targets),
              'creation_provenance': copy.deepcopy(creation_provenance),
              "declared": declared, "config": config, "creation_sources": creation,
              "config_files": paths, "role_config_files": provenance,
              "target_images": {role: {"reference": approved_images[role], "id": config["services"][role]["image"]} for role in sorted(targets)},
              "old_ids": {role: old["contracts"][role]["id"] for role in sorted(targets)},
              "archived_migrator": old["contracts"]["migrator"], "permission_to_start": False,
              "next_root_capture_required": True}
    return RootStageTransition(R.frozen({"old": old, "review": review, "metadata": images}))
