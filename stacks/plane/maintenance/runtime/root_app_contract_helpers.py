"""Pure readback primitives; no path resolution, native runner or lifecycle IO."""

import copy
from datetime import datetime, timedelta, timezone
import hashlib
import re
from types import SimpleNamespace

from common import MaintenanceError
from credentials import environment_values, validate_runtime
from family import INFRA
import root_family as R
import root_stage_contract as S
from root_stage_start_contract import effective_declaration


def same(left, right, message):
    R.require(R.frozen(left) == R.frozen(right), message)


def guarded(function):
    """Malformed private inputs fail closed without leaking secret-bearing values."""
    def call(*args, **kwargs):
        try:
            return function(*args, **kwargs)
        except (KeyError, TypeError, ValueError, AttributeError, IndexError, OverflowError, StopIteration):
            raise MaintenanceError("Malformed Root application admission input") from None
    return call


def owned(containers, provenance):
    # Provenance was canonicalized by the supplied transition. Do not re-resolve
    # paths here: filesystem/source seals remain the external caller's boundary.
    R.require(type(containers) in {list, tuple} and len(containers) == 13,
              "Exactly thirteen native Root application rows are required")
    R.require(type(provenance) is dict and set(provenance) == R.ROLES,
              "Exact historical per-role paths are required")
    result, ids = {}, set()
    for row in containers:
        R.require(type(row) is dict, "Native row must be a mapping")
        labels = row["Config"]["Labels"]
        R.require(type(labels) is dict and all(type(v) is str for v in labels.values()),
                  "Native labels must be typed strings")
        role, identifier = labels[R.PREFIX + "service"], row["Id"]
        R.require(type(identifier) is str and re.fullmatch(r"[a-f0-9]{64}", identifier)
                  and role in R.ROLES and role not in result and identifier not in ids,
                  "Foreign or duplicated Root native identity")
        R.require(labels.get(R.PREFIX + "project") == "ops-board"
                  and labels.get(R.PREFIX + "oneoff", "False").lower() == "false"
                  and labels.get(R.PREFIX + "container-number", "1") == "1"
                  and labels.get(R.PREFIX + "project.working_dir") == str(R.REPO)
                  and labels.get(R.PREFIX + "project.config_files") == ",".join(provenance[role]),
                  "Root historical creation provenance differs")
        env = row["Config"]["Env"]
        R.require(type(env) is list and all(type(v) is str for v in env),
                  "Native environment must be a string list")
        environment_values(env)  # Reject duplicate keys before any normalization.
        R.require(type(row["HostConfig"]) is dict and type(row["State"]) is dict
                  and type(row["Mounts"]) is list
                  and type(row["NetworkSettings"]["Networks"]) is dict,
                  "Malformed native runtime structures")
        R.mounts(row)
        result[role] = row
        ids.add(identifier)
    R.require(set(result) == R.ROLES, "All thirteen native roles are required")
    return result


def raw_static(row):
    # State and network endpoint/IP allocations are dynamic. Keep all other
    # raw fields, including static network options and unrecognized fields.
    executions = row.get('ExecIDs')
    R.require(executions is None or (type(executions) is list and len(set(executions)) == len(executions)
              and all(type(v) is str and re.fullmatch(r'[a-f0-9]{64}', v) for v in executions)),
              'Native transient execution IDs must be typed unique 64-hex values')
    value = copy.deepcopy({k: v for k, v in row.items()
                          if k not in {"State", "RestartCount", "NetworkSettings", "ExecIDs"}})
    value["network_names"] = sorted(row["NetworkSettings"]["Networks"])
    dynamic = {"SandboxID", "SandboxKey", "EndpointID", "Gateway", "IPAddress", "IPPrefixLen",
               "IPv6Gateway", "GlobalIPv6Address", "GlobalIPv6PrefixLen", "MacAddress", "Ports"}
    network = copy.deepcopy(row["NetworkSettings"])
    value["NetworkSettings"] = {k: v for k, v in network.items() if k not in dynamic}
    value["NetworkSettings"]["Networks"] = {
        name: {k: v for k, v in details.items() if k not in dynamic}
        for name, details in network["Networks"].items()}
    return value


def utc(value):
    R.require(type(value) is str, "Native timestamps must be strings")
    match = re.fullmatch(r"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.(\d{1,9}))?(?:Z|\+00:00)", value)
    R.require(match is not None, "Real UTC native timestamp required")
    whole = datetime.fromisoformat(match[1]).replace(tzinfo=timezone.utc)
    R.require(whole > datetime(1970, 1, 1, tzinfo=timezone.utc), "Uninitialized native timestamp")
    return whole, int((match[2] or "").ljust(9, "0"))


def state(row, expected, *, retained_finish=None):
    value = row["State"]
    R.require(value["Status"] == expected and value["Running"] is (expected == "running")
              and all(value[k] is False for k in ["Paused", "Restarting", "Dead", "OOMKilled"])
              and type(value["ExitCode"]) is int and value["ExitCode"] == 0
              and type(value["Pid"]) is int
              and (value["Pid"] > 0 if expected == "running" else value["Pid"] == 0)
              and value["Error"] == "" and type(row["RestartCount"]) is int
              and row["RestartCount"] == 0, "Typed clean state/no OOM/no retry required")
    if expected == "created":
        S._stopped(row, created=True)
    else:
        started = utc(value["StartedAt"])
        if expected == "running":
            permitted = {"", S.ZERO_TIME} if retained_finish is None else {retained_finish}
            R.require(type(value["FinishedAt"]) is str and value["FinishedAt"] in permitted,
                      "Running role finish history differs")
        else:
            R.require(utc(value["FinishedAt"]) > started, "Job finish must follow its genuine start")


@guarded
def health_instant(value):
    """Health-only aware RFC3339 comparison, retaining raw strings and nanos.

    Engine health logs may use the daemon's local offset. Container/job utc()
    remains strict: this is a health serialization contract, not a tolerance.
    Unknown offsets (-00:00), naive times and non-native leap seconds fail closed.
    """
    R.require(type(value) is str, "Health timestamps must be strings")
    match = re.fullmatch(r"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.(\d{1,9}))?(Z|[+-]\d{2}:\d{2})", value)
    R.require(match is not None, "Aware RFC3339 native health timestamp required")
    suffix = match[3]
    offset = timedelta(0)
    if suffix != "Z":
        hour, minute = int(suffix[1:3]), int(suffix[4:6])
        R.require(hour < 24 and minute < 60 and suffix != "-00:00", "Invalid or unknown health timezone offset")
        offset = timedelta(hours=hour, minutes=minute) * (1 if suffix[0] == "+" else -1)
    whole = datetime.fromisoformat(match[1]).replace(tzinfo=timezone(offset)).astimezone(timezone.utc)
    R.require(whole > datetime(1970, 1, 1, tzinfo=timezone.utc), "Uninitialized native health timestamp")
    return whole, int((match[2] or "").ljust(9, "0"))


def health(value):
    R.require(type(value) is dict and set(value) == {"Status", "FailingStreak", "Log"}
              and value["Status"] in {"starting", "healthy", "unhealthy"}
              and type(value["FailingStreak"]) is int and value["FailingStreak"] >= 0
              and type(value["Log"]) is list, "Nonempty typed native health required; readiness remains external")
    for probe in value["Log"]:
        R.require(type(probe) is dict and set(probe) == {"Start", "End", "ExitCode", "Output"}
                  and type(probe["ExitCode"]) is int and type(probe["Output"]) is str,
                  "Malformed native health probe")
        R.require(health_instant(probe["End"]) >= health_instant(probe["Start"]), "Health probe finish precedes start")


def state_progress(actual, prior, *, first_start=False, completion=False):
    """Only native Health probes progress after a role's admitted first start."""
    if "Health" in actual:
        health(actual["Health"])
    else:
        R.require("Health" not in prior, "Native health history cannot disappear")
    fields = {"Health"}
    if first_start:
        fields |= {"Status", "Running", "Pid", "StartedAt", "FinishedAt"}
    if completion:
        fields |= {"Status", "Running", "Pid", "FinishedAt"}
    same({k: v for k, v in actual.items() if k not in fields},
         {k: v for k, v in prior.items() if k not in fields}, "Critical native state/history changed")


def infrastructure_start(actual, prior, intent):
    expected = {"role": actual["Config"]["Labels"][R.PREFIX + "service"],
                "container_id": prior["Id"], "image_id": prior["Image"],
                "prior_started_at": prior["State"]["StartedAt"],
                "prior_finished_at": prior["State"]["FinishedAt"], "automatic_retry": False}
    same(intent, expected, "Explicit same-ID infrastructure start intent differs")
    S._stopped(prior)
    old_start, old_finish = utc(prior["State"]["StartedAt"]), utc(prior["State"]["FinishedAt"])
    R.require(old_finish >= old_start, "Source infrastructure stop history is invalid")
    finish = actual["State"]["FinishedAt"]
    R.require(type(finish) is str and finish in {"", S.ZERO_TIME, prior["State"]["FinishedAt"]},
              "Infrastructure finish must retain its actual last stop or native unset encoding")
    state(actual, "running", retained_finish=finish)
    R.require(utc(actual["State"]["StartedAt"]) > max(old_start, old_finish),
              "Infrastructure start must be genuinely newer than prior start AND stop")
    state_progress(actual["State"], prior["State"], first_start=True)


def genuine_created_completion(actual, prior, intent, readiness_gate):
    """Named fast job; driver authenticates exclusive intent IO, never a fake Running frame."""
    expected = {"role": "migrator", "container_id": prior["Id"], "image_id": prior["Image"],
                "prior_started_at": prior["State"]["StartedAt"],
                "prior_finished_at": prior["State"]["FinishedAt"], "automatic_retry": False}
    same(intent, expected, "Fast completion requires exact exclusive driver start intent")
    state(prior, "created")
    state(actual, "exited")
    R.require(actual["HostConfig"]["RestartPolicy"] == {"Name": "no", "MaximumRetryCount": 0},
              "Fast completed migrator must never retry")
    R.require(readiness_gate is not None and utc(actual["State"]["StartedAt"]) >
              utc(readiness_gate["observed_at"]), "Fast job must genuinely start after fresh infrastructure readiness")
    state_progress(actual["State"], prior["State"], first_start=True)


def readiness(gate, values):
    R.require(type(gate) is dict and set(gate) == {
        "kind", "infrastructure", "role_readiness", "prewriter_seals", "observed_at", "evidence_ref"},
        "Separate explicit infrastructure readiness/prewriter gate required")
    R.require(gate["kind"] == "operator-reviewed-infrastructure-ready"
              and type(gate["role_readiness"]) is dict and set(gate["role_readiness"]) == set(INFRA)
              and all(v is True for v in gate["role_readiness"].values())
              and type(gate["evidence_ref"]) is str and bool(gate["evidence_ref"].strip()),
              "External infrastructure readiness remains pending")
    expected = {role: {"id": row["Id"], "image": row["Image"], "StartedAt": row["State"]["StartedAt"],
                       "FinishedAt": row["State"]["FinishedAt"], "Pid": row["State"]["Pid"]}
                for role, row in values.items() if role not in S.APPS}
    same(gate["infrastructure"], expected, "Readiness gate binds different infrastructure history")
    R.require(utc(gate["observed_at"]) > max(utc(row["StartedAt"]) for row in expected.values()),
              "Prewriter gate must be freshly observed after all infrastructure starts")
    seals = gate["prewriter_seals"]
    R.require(type(seals) is dict and set(seals) == {"database", "cache", "index"},
              "All three independent prewriter seals required")
    for seal in seals.values():
        R.require(type(seal) is dict and set(seal) == {"passed", "evidence_ref"} and seal["passed"] is True
                  and type(seal["evidence_ref"]) is str and bool(seal["evidence_ref"].strip()),
                  "External database/cache/index seal pending or failed")


def prestart_result(data, containers, recreations):
    """Replay existing prestart semantics using actual rows, never synthetic history.

    Reuse the stage contract's pure field validators, excluding only its path
    resolution wrapper. The complete returned record must match, not a subset.
    """
    old, review, images = data["old"], data["review"], data["metadata"]
    values = owned(containers, review["role_config_files"])
    targets = set(review["target_services"])
    R.require(type(recreations) is dict and set(recreations) == targets, "Exact nine recreations required")
    new_ids = [entry["new_id"] for entry in recreations.values()]
    R.require(len(set(new_ids)) == 9 and not set(new_ids) & {c["id"] for c in old["contracts"].values()},
              "Nine distinct new target IDs must exclude all source IDs")
    capture = {key: copy.deepcopy(review[key]) for key in S.CAPTURE_KEYS - {"contracts"}}
    capture["contracts"] = {}
    for role, actual in values.items():
        prior = old["contracts"][role]
        S._stopped(actual, created=role in targets)
        if role not in targets:
            same(R.contract(actual), prior, "Untouched infrastructure contract differs")
            capture["contracts"][role] = copy.deepcopy(prior)
            continue
        state(actual, "created")
        same(recreations[role], {"old_id": prior["id"], "new_id": actual["Id"]},
             "Target recreation identity differs")
        service = review["declared"]["services"][role]
        image = S._image(images, service["image"])
        R.require(actual["Image"] == image["Id"], "Target immutable image differs")
        creation = review["creation_sources"]
        R.validate_service(actual, creation["services"][role], creation, image)
        S._creation_labels(actual, prior, images[prior["image"]], image, review["config_files"],
                           review["creation_provenance"], service, review['target_services'])
        S._native_fields(actual, prior, images[prior["image"]], image, service, review["config"]["services"][role])
        capture["contracts"][role] = S._created_contract(actual)
        capture["config"]["services"][role]["hostname"] = actual["Config"]["Hostname"]
    broker = old["contracts"]["plane-mq"]["config"]
    env = environment_values(broker["Env"])
    validate_runtime(SimpleNamespace(stack="plane", overlays=True, config=review["declared"], broker_identity={
        "hostname": broker["Hostname"], "nodename": env.get("RABBITMQ_NODENAME"),
        "longname": env.get("RABBITMQ_USE_LONGNAME")}), list(values.values()))
    return {"kind": "reviewed-root-prestart", "stage_id": "4-app", "capture": capture,
            "recreations": copy.deepcopy(recreations), "archived_migrator": copy.deepcopy(old["contracts"]["migrator"]),
            "created_states": {role: copy.deepcopy(values[role]["State"]) for role in sorted(targets)},
            "permission_to_start": False, "next_root_capture_required": True}


def final_capture(data, values):
    """Root capture shape from actual creation sources, without filesystem IO."""
    review = data["review"]
    source = effective_declaration(review)
    normalized, contracts = copy.deepcopy(source), {}
    for role, actual in values.items():
        service = source["services"][role]
        image = S._image(data["metadata"], service["image"], actual["Image"])
        R.validate_service(actual, service, source, image)
        contracts[role] = R.contract(actual)
        target = normalized["services"][role]
        target.update(image=actual["Image"], environment=environment_values(actual["Config"]["Env"]),
                      hostname=actual["Config"]["Hostname"], command=actual["Config"].get("Cmd") or [],
                      entrypoint=actual["Config"].get("Entrypoint") or [], user=actual["Config"].get("User", ""),
                      working_dir=actual["Config"].get("WorkingDir", ""))
        # Target creation sources bind inherited volumes explicitly. Untouched
        # infrastructure can still have image-inherited anonymous mounts; retain
        # them exactly as RootFamily.capture_contracts does, from actual readback.
        target["volumes"] = []
        for destination, mount in sorted(R.mounts(actual).items()):
            source_path = mount["Source"]
            if mount["Type"] == "volume":
                source_path = next((key for key, value in normalized["volumes"].items() if value["name"] == mount["Name"]),
                                   "anonymous-" + hashlib.sha256(mount["Name"].encode()).hexdigest()[:16])
                normalized["volumes"].setdefault(source_path, {"name": mount["Name"]})
            target["volumes"].append({"type": mount["Type"], "source": source_path,
                                      "target": destination, "read_only": not mount["RW"]})
    return {"declared": source, "config": normalized, "contracts": contracts,
            "config_files": copy.deepcopy(review["config_files"]),
            "role_config_files": copy.deepcopy(review["role_config_files"])}
