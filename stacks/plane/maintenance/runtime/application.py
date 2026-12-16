"""Explicit isolated app gates for Phase 1 and ADRs 009/010/014.

Caller holds shared locks. No bootstrap, job retry, resume, rollback or acceptance
promotion is implicit. Failures leave owned state for review and retain logs.
"""

import json
import os
import re
import subprocess
import time

import cache
from cohort import app_targets
from common import MaintenanceError, docker_json, run, write_json
from configuration import APPS, BACKENDS
from family import CORE, INFRA, INTERACTIVE, load


APP_READ = r'''import os,json,hashlib,boto3
from plane.db.models import User,Workspace,Project,Issue,FileAsset
counts={'users':User.objects.count(),'workspaces':Workspace.objects.count(),'projects':Project.objects.count(),'issues':Issue.objects.count(),'assets':FileAsset.objects.count(),'uploaded_assets':FileAsset.objects.filter(is_uploaded=True).count()}
s=boto3.client('s3',endpoint_url=os.environ['AWS_S3_ENDPOINT_URL'],aws_access_key_id=os.environ['AWS_ACCESS_KEY_ID'],aws_secret_access_key=os.environ['AWS_SECRET_ACCESS_KEY'])
objects=[]
for page in s.get_paginator('list_objects_v2').paginate(Bucket=os.environ['AWS_S3_BUCKET_NAME']):
 for item in page.get('Contents',[]):
  response=s.get_object(Bucket=os.environ['AWS_S3_BUCKET_NAME'],Key=item['Key'])
  digest=hashlib.sha256();size=0
  with response['Body'] as body:
   for chunk in iter(lambda:body.read(1024*1024),b''):digest.update(chunk);size+=len(chunk)
  objects.append({'key':item['Key'],'bytes':size,'sha256':digest.hexdigest(),'content_type':response.get('ContentType')})
print(json.dumps({'counts':counts,'objects':sorted(objects,key=lambda o:o['key'])}))
'''

PREFLIGHT = r'''import json
from django.apps import apps
from plane.db.models import Webhook,FileAsset
Instance=apps.get_model('license','Instance')
deleted={m._meta.label:m._base_manager.filter(deleted_at__isnull=False).count() for m in apps.get_models() if any(f.name=='deleted_at' for f in m._meta.fields)}
mail={m._meta.label:m._base_manager.count() for m in apps.get_models() if 'email' in m.__name__.lower()}
print(json.dumps({'soft_deleted':deleted,'mail_models':mail,'webhooks':Webhook._base_manager.count(),'telemetry_enabled':any(Instance._base_manager.values_list('is_telemetry_enabled',flat=True)),'unuploaded_assets':FileAsset._base_manager.filter(is_uploaded=False).count()}))
'''


def bounded(timeout, maximum):
    if type(timeout) is not int or not 1 <= timeout <= maximum:
        raise MaintenanceError("Wait must be an explicit bounded positive integer")
    return time.monotonic() + timeout


def remaining(deadline, maximum=10):
    value = deadline - time.monotonic()
    if value <= 0:
        raise MaintenanceError("Bounded operation deadline expired")
    return min(value, maximum)


def frozen(family):
    config, values = family.config(), family.inspect()
    targets = app_targets(family.registry, family.actor, APPS)
    image = targets.get("api", "")
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", image) or any(targets.get(name) != image for name in BACKENDS):
        raise MaintenanceError("All four backend roles must use the same frozen derived image")
    if any(config["services"][name]["image"] != targets.get(name) for name in APPS):
        raise MaintenanceError("Actor application images differ from registered targets")
    return values


def running(values, names):
    if any(not values.get(name, {}).get("State", {}).get("Running") or
           values[name]["State"].get("OOMKilled") or
           values[name]["State"].get("Health", {}).get("Status") == "unhealthy" for name in names):
        raise MaintenanceError("Required owned roles are missing, stopped, unhealthy or OOM-killed")


def private_file(path):
    try:
        return os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600), "wb")
    except OSError:
        raise MaintenanceError("Private attempt/log path already exists or is unsafe; review before retry") from None


def capture_logs(family, values, names, stage):
    """Docker logs include both streams; never print their possibly secret contents."""
    try:
        for name in names:
            if name not in values:
                continue
            with private_file(family.folder / (stage + "-" + name + ".log")) as output:
                try:
                    subprocess.run(["docker", "logs", "--timestamps", values[name]["Id"]],
                                   stdout=output, stderr=subprocess.STDOUT, timeout=20, check=True)
                except (OSError, subprocess.SubprocessError):
                    raise MaintenanceError("Owned service log capture failed; private output retained") from None
    finally:
        family.check_outside()


def completion(container):
    state = container["State"]
    if (state["Running"] or state["Status"] != "exited" or type(state["ExitCode"]) is not int or
            state["ExitCode"] != 0 or state["OOMKilled"]):
        raise MaintenanceError("Actual migrator must have exited zero without OOM")
    return {"container_id": container["Id"], "image": container["Image"],
            "started_at": state["StartedAt"], "finished_at": state["FinishedAt"], "exit_code": 0}


def migrate(family, *, timeout=300):
    """Start only a never-attempted migrator, with infrastructure already running.

    Imported volumes and pre-writer cache are proved first. A timeout/client
    failure is not success and never causes a stop, rerun or automatic rollback.
    """
    deadline = bounded(timeout, 600)
    values = frozen(family)
    running(values, INFRA)
    if set(values) - set(INFRA):
        raise MaintenanceError("Prepared migration refuses existing jobs/application containers; no blind rerun")
    imported = load(family.folder / "import.json")
    config = family.config()
    if (imported.get("source_manifest_sha256") != family.registry["source_manifest_sha256"] or
            set(imported.get("volumes", {})) != set(config["volumes"]) or len(config["volumes"]) != 11 or
            any(proof.get("files_metadata_exact") is not True for proof in imported["volumes"].values())):
        raise MaintenanceError("Prepared actor lacks all eleven exact imported volumes")
    with private_file(family.folder / "migration-attempt.json") as output:
        output.write(json.dumps({"project": family.project,
                                 "image": app_targets(family.registry, family.actor, {"migrator"})["migrator"]}).encode())
    cache.pre_writer(family)
    try:
        family.compose("up", "-d", "--no-deps", "--pull", "never", "migrator", timeout=remaining(deadline, 180))
        while time.monotonic() < deadline:
            values = frozen(family)
            running(values, INFRA)
            remaining(deadline)
            if set(values) - set(INFRA) - {"migrator"}:
                raise MaintenanceError("Application writers appeared before migration was proved")
            job = values.get("migrator")
            if job and job["State"]["Status"] == "exited":
                result = completion(job)
                break
            if job and (job["State"].get("OOMKilled") or job["State"]["Status"] not in {"created", "running"}):
                raise MaintenanceError("Migrator entered a failed/unknown lifecycle state")
            time.sleep(min(2, max(0, deadline - time.monotonic())))
        else:
            raise MaintenanceError("Bounded migration wait expired; no automatic resume or rollback")
    finally:
        values = family.inspect()
        capture_logs(family, values, ["migrator"], "migration")
    if completion(values["migrator"]) != result or set(values) - set(INFRA) - {"migrator"}:
        raise MaintenanceError("Migration completion/lifecycle changed during final evidence capture")
    write_json(family.folder / "migration.json", {"passed": True, **result})
    return result


def require_migration(family, values):
    if "migrator" not in values:
        if (family.folder / "restored-schema.json").exists():
            from schema_gate import require_restored
            require_restored(family, values)
            return
        raise MaintenanceError("Application writers require the actual completed migrator")
    result = completion(values["migrator"])
    try:
        proof = load(family.folder / "migration.json")
    except (OSError, ValueError):
        raise MaintenanceError("Migrator completion proof is missing or invalid") from None
    if proof != {"passed": True, **result}:
        raise MaintenanceError("Migrator completion differs from this actor's recorded attempt")


def readback(family, expected=None):
    """Real unauthenticated API readiness plus native counts/object bytes and MIME.

    This preserves the predecessor inventory shape, not authenticated acceptance,
    session, upload, collaboration or full database-row preservation evidence.
    """
    values = frozen(family)
    running(values, ["api", "proxy"])
    family.wait_api()
    actual = family.shell(APP_READ)
    family.check_outside()
    write_json(family.folder / "application-readback.json", actual)
    expected = load(family.folder / "expected-application.json") if expected is None else expected
    if actual != expected:
        raise MaintenanceError("Prior native application counts or object inventory changed")
    return actual


def start_interactive(family):
    """Explicit first writer start after a proved migration; no resume/recreation."""
    values = frozen(family)
    running(values, INFRA)
    require_migration(family, values)
    if set(values) & (set(INTERACTIVE) | {"worker", "beat-worker"}):
        raise MaintenanceError("Interactive start refuses existing writers; review lifecycle explicitly")
    try:
        family.compose("up", "-d", "--no-deps", "--pull", "never", *INTERACTIVE)
        return readback(family)
    finally:
        capture_logs(family, family.inspect(), INTERACTIVE, "interactive")


def scheduler_preflight(family):
    values = frozen(family)
    running(values, ["api", *INFRA])
    require_migration(family, values)
    if set(values) & {"worker", "beat-worker"}:
        raise MaintenanceError("Scheduler preflight requires never-started worker and beat")
    return scheduler_safety(family)


def scheduler_safety(family):
    """Recheck all hazards, including immediately before beat can enqueue work."""
    values = frozen(family)
    running(values, ["api", *INFRA])
    value = family.shell(PREFLIGHT)
    family.check_outside()
    write_json(family.folder / "scheduler-preflight.json", value)
    counts = [*value["soft_deleted"].values(), *value["mail_models"].values(),
              value["webhooks"], value["unuploaded_assets"]]
    if (any(type(count) is not int or count != 0 for count in counts) or value["telemetry_enabled"] is not False):
        raise MaintenanceError("Unsafe scheduler state: deleted/assets/webhooks/mail/telemetry")
    return value


def wait_pid1(family, name, *, timeout=120):
    if name not in {"worker", "beat-worker"}:
        raise MaintenanceError("PID-1 gate is only for owned Celery worker/beat")
    deadline = bounded(timeout, 120)
    role = "worker" if name == "worker" else "beat"
    while time.monotonic() < deadline:
        values = frozen(family)
        running(values, [name])
        command = run(["docker", "exec", values[name]["Id"], "python", "-c",
                       "import json,os; print(json.dumps({'argv':open('/proc/1/cmdline','rb').read().decode().split('\\0'), 'exe':os.readlink('/proc/1/exe')}))"],
                      timeout=remaining(deadline))
        family.check_outside()
        remaining(deadline)
        process = json.loads(command)
        argv = [arg for arg in process["argv"] if arg]
        direct = any(os.path.basename(arg) == "celery" and argv[index + 1:index + 4] == ["-A", "plane", role]
                     for index, arg in enumerate(argv[:2]))
        # Celery may replace argv with a process title after initialization.
        title = " ".join(argv)
        titled = (title.startswith("celeryd: celery@" + values[name]["Config"]["Hostname"] + ":")
                  if role == "worker" else title.startswith("celery beat"))
        if ((direct or titled) and os.path.basename(process["exe"]).startswith("python") and
                not any("launch-celery" in arg for arg in argv)):
            return {"container_id": values[name]["Id"], "role": role, "celery_pid1": True}
        time.sleep(min(2, max(0, deadline - time.monotonic())))
    raise MaintenanceError("Bounded Celery PID-1 readiness failed")


def drain(family, *, timeout=120):
    """Bounded Celery active/reserved/scheduled and all actual broker vhosts."""
    deadline = bounded(timeout, 120)
    while time.monotonic() < deadline:
        values = frozen(family)
        running(values, ["worker", "plane-mq"])
        tasks = {kind: docker_json("exec", values["worker"]["Id"], "celery", "-A", "plane", "inspect",
                                  kind, "--json", "--timeout", "3", timeout=remaining(deadline))
                 for kind in ["active", "reserved", "scheduled"]}
        expected = "celery@" + values["worker"]["Config"]["Hostname"]
        if any(set(responses) != {expected} or not isinstance(responses[expected], list) for responses in tasks.values()):
            raise MaintenanceError("Exactly one owned Celery responder is required")
        broker = broker_inventory(values["plane-mq"]["Id"], deadline)
        family.check_outside()
        remaining(deadline)
        if (all(not responses[expected] for responses in tasks.values()) and
                all(q["messages_ready"] == q["messages_unacknowledged"] == 0 for q in broker["queues"])):
            result = {"celery": tasks, **broker}
            write_json(family.folder / "application-drain.json", result)
            return result
        time.sleep(min(2, max(0, deadline - time.monotonic())))
    raise MaintenanceError("Real Celery/broker work did not drain within the bound")


def wait_worker(family, *, timeout=120):
    """PID 1 precedes broker/control readiness; retry only exact no-responder RPC."""
    deadline = bounded(timeout, 120)
    while time.monotonic() < deadline:
        values = frozen(family)
        running(values, ["worker", "plane-mq"])
        try:
            reply = docker_json("exec", values["worker"]["Id"], "celery", "-A", "plane", "inspect",
                                "ping", "--json", "--timeout", "3", timeout=remaining(deadline))
        except MaintenanceError as error:
            cause = error.__cause__
            transient = (isinstance(cause, subprocess.CalledProcessError) and cause.returncode == 69 and
                         not (cause.stdout or b"").strip() and
                         (cause.stderr or b"").strip() == b"Error: No nodes replied within time constraint")
            if not transient:
                raise
        else:
            expected = "celery@" + values["worker"]["Config"]["Hostname"]
            if reply != {expected: {"ok": "pong"}}:
                raise MaintenanceError("Worker ping must identify exactly the owned responder")
            family.check_outside()
            return {"owned_control_channel_ready": True, "container_id": values["worker"]["Id"]}
        family.check_outside()
        time.sleep(min(2, max(0, deadline - time.monotonic())))
    raise MaintenanceError("Bounded owned worker control readiness expired")


def broker_inventory(container, deadline):
    """The Family all-vhost contract with a shared remaining deadline per call."""
    vhosts = docker_json("exec", container, "rabbitmqctl", "list_vhosts", "name", "--formatter=json",
                        timeout=remaining(deadline))
    if not vhosts:
        raise MaintenanceError("Broker inventory has no actual vhosts")
    result = []
    for vhost in vhosts:
        rows = docker_json("exec", container, "rabbitmqctl", "list_queues", "--vhost", vhost["name"],
                           "name", "messages_ready", "messages_unacknowledged", "consumers", "--formatter=json",
                           timeout=remaining(deadline))
        if any(type(row[key]) is not int or row[key] < 0 for row in rows
               for key in ["messages_ready", "messages_unacknowledged", "consumers"]):
            raise MaintenanceError("Broker queue counts are invalid")
        result.extend({"vhost": vhost["name"], **row} for row in rows)
    return {"vhosts": [vhost["name"] for vhost in vhosts], "queues": result}


def start_jobs(family):
    """Preflight, then worker/PID1/drain, then beat/PID1/drain, explicitly."""
    scheduler_preflight(family)
    try:
        family.compose("up", "-d", "--no-deps", "--pull", "never", "worker")
        worker = wait_pid1(family, "worker")
        wait_worker(family)
        before_beat = drain(family)
        scheduler_safety(family)
        family.compose("up", "-d", "--no-deps", "--pull", "never", "beat-worker")
        beat = wait_pid1(family, "beat-worker")
        after_beat = drain(family)
        result = {"worker": worker, "beat": beat, "before_beat": before_beat, "after_beat": after_beat}
    finally:
        capture_logs(family, family.inspect(), ["worker", "beat-worker"], "jobs")
    write_json(family.folder / "jobs.json", result)
    return result


def restart_writers(family, expected):
    """Explicit warm restart of the same held cohort, never a schema-job retry.

    Caller first proves held database/cache/storage/broker state after its owned
    infrastructure restart. Initial construction uses start_interactive/start_jobs.
    """
    values = frozen(family)
    running(values, INFRA)
    require_migration(family, values)
    for name in CORE - set(INFRA):
        state = values.get(name, {}).get('State', {})
        if (state.get('Running') is not False or state.get('Status') != 'exited'
                or type(state.get('ExitCode')) is not int or state['ExitCode'] != 0
                or state.get('OOMKilled') is not False):
            raise MaintenanceError('Warm writer restart requires the same cleanly held complete cohort')
    try:
        family.compose('up', '-d', '--no-deps', '--pull', 'never', *INTERACTIVE)
        readback(family, expected)
        scheduler_safety(family)
        family.compose('up', '-d', '--no-deps', '--pull', 'never', 'worker')
        worker = wait_pid1(family, 'worker')
        wait_worker(family)
        before_beat = drain(family)
        scheduler_safety(family)
        family.compose('up', '-d', '--no-deps', '--pull', 'never', 'beat-worker')
        beat = wait_pid1(family, 'beat-worker')
        after_beat = drain(family)
    finally:
        capture_logs(family, family.inspect(), [*INTERACTIVE, 'worker', 'beat-worker'], 'warm-restart')
    result = {'worker': worker, 'beat': beat, 'before_beat': before_beat, 'after_beat': after_beat,
              'same_cohort': True, 'schema_job_rerun': False}
    write_json(family.folder / 'warm-restart.json', result)
    return result
