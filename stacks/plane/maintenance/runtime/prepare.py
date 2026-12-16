"""Register a reviewed run and import one fresh full-family application candidate."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import tarfile

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[3]
sys.path.insert(0, str(REPO / "scripts/maintenance"))
from archives import safe_tar, sha256
from common import MaintenanceError, docker_json, lock, run, write_json
from deployment import Deployment, GROUPS
from recovery_network import preflight
from restore import compose_literals
import checkpoints as C
from configuration import APPS, BACKENDS, retarget
from family import Family, outside, selected

ROOT = Path.home() / "ops-board-maintenance/plane-autonomous-20261012"
SOURCE = Path.home() / "ops-board-maintenance/plane-valkey-20261011/checkpoint"
SOURCE_SHA = "3e0b8fe61cc475ac4117225d97c8e1ce54c9be3cd61af6ac3dd5774f31a6a04f"
PROJECTS = {name: "ops-board-rehearsal-" + suffix for name, suffix in [
    ("app", "p142a"), ("app-cold", "p142ac"), ("storage", "siloa"), ("storage-cold", "siloac"),
    ("bridge", "rmq42a"), ("bridge-cold", "rmq42ac"), ("final", "rmq43a"), ("final-cold", "rmq43ac"),
    ("live-baseline-cold", "livebase12"), ("live-db-cold", "livedb12"), ("live-cache-cold", "livecache12"),
    ("live-app-cold", "liveapp12"), ("live-storage-cold", "livestore12"),
    ("live-bridge-cold", "livebridge12"), ("live-final-cold", "livefinal12")]}


def initialize():
    if (ROOT / "run.json").exists() or set(p.name for p in ROOT.iterdir()) != {"backend-build"}:
        raise MaintenanceError("Run registration must be fresh beside its sealed backend build")
    manifest = C.validate(SOURCE)
    if sha256(SOURCE / "manifest.json") != SOURCE_SHA:
        raise MaintenanceError("Accepted predecessor checkpoint identity changed")
    built = json.loads((ROOT / "backend-build/result.json").read_text())
    if built.get("passed") is not True or built.get("architecture") != "amd64":
        raise MaintenanceError("The derived backend build is not sealed/passing")
    for project in PROJECTS.values():
        if selected(project) or project + "_recovery" in run(["docker", "network", "ls", "--format", "{{.Name}}"]).split():
            raise MaintenanceError("Planned actor project already exists")
    declared = Deployment(REPO, "plane", "root").resolve_config()
    write_json(ROOT / "declared-baseline.json", {name: declared["services"][name] for name in GROUPS["plane"]})
    tags = {"web": "makeplane/plane-frontend:v1.4.2", "space": "makeplane/plane-space:v1.4.2",
            "admin": "makeplane/plane-admin:v1.4.2", "live": "makeplane/plane-live:v1.4.2", "proxy": "makeplane/plane-proxy:v1.4.2"}
    targets = {name: built["image_id"] for name in BACKENDS}
    for name, tag in tags.items():
        targets[name] = docker_json("image", "inspect", tag)[0]["Id"]
    source = json.loads((SOURCE / "compose.json").read_text())
    ids = set(targets.values()) | {v["image"] for v in source["services"].values()}
    images = {value["Id"]: value for value in docker_json("image", "inspect", *sorted(ids))}
    if any(i["Architecture"] != "amd64" or i["Os"] != "linux" for i in images.values()):
        raise MaintenanceError("Run includes a wrong image platform")
    helper = json.loads((SOURCE.parent / "before.json").read_text())["helper"]
    snapshot = outside(set(PROJECTS.values()))
    source_files = list(HERE.glob("*.py")) + list((REPO / "scripts/maintenance").glob("*.py"))
    source_files += list((REPO / "stacks/plane/maintenance").glob("stage*.yaml"))
    hashes = {str(p.relative_to(REPO)): sha256(p) for p in source_files}
    write_json(ROOT / "outside-before.json", snapshot)
    write_json(ROOT / "images.json", images)
    write_json(ROOT / "run.json", {"kind": "plane-reviewed-run-1", "projects": PROJECTS,
               "source": str(SOURCE), "source_manifest_sha256": SOURCE_SHA, "helper": helper,
               "app_targets": targets, "source_hashes": hashes,
               "live_changes_started": False,
               "owner_acceptance_pending": True})
    print("Registered reviewed run and exact candidate images; all live/outside identities recorded", flush=True)


def prepare_app(*, resume_before_import=False):
    context = Family(ROOT, "app")
    if selected(context.project) or (context.folder.exists() and not resume_before_import):
        raise MaintenanceError("Application candidate must have fresh storage/configuration")
    allocation = preflight("172.16.243.0/24", required_addresses=17)
    manifest = C.validate(SOURCE)
    if sha256(SOURCE / "manifest.json") != SOURCE_SHA:
        raise MaintenanceError("Predecessor checkpoint identity changed")
    source = json.loads((SOURCE / "compose.json").read_text())
    images = json.loads((ROOT / "images.json").read_text())
    for identifier in images:
        if docker_json("image", "inspect", identifier)[0]["Id"] != identifier:
            raise MaintenanceError("Frozen image is unavailable")
    if shutil.disk_usage(ROOT).free < 80 * 1024 ** 3:
        raise MaintenanceError("Insufficient capacity for the retained multi-stage run")
    if resume_before_import:
        refusal = json.loads((context.folder / "render-refusal.json").read_text())
        if refusal.get("docker_resources_created") is not False or refusal.get("changed_paths") != ["/networks/recovery/name"]:
            raise MaintenanceError("Resume permits only the recorded pre-import name-render refusal")
        if set(p.name for p in context.folder.iterdir()) != {"config", "compose.json", "render-refusal.json"}:
            raise MaintenanceError("Prepared directory has other/unaccounted state")
        if json.loads(context.file.read_text()) != compose_literals(refusal["expected"]):
            raise MaintenanceError("Original refused config changed")
        names = set(run(["docker", "volume", "ls", "-q"]).split())
        if any(context.project + "-" + key in names for key in source["volumes"]):
            raise MaintenanceError("Pre-import resume would reuse an existing volume")
    else:
        context.folder.mkdir(mode=0o700)
        with tarfile.open(SOURCE / "config.tar") as archive:
            archive.extractall(context.folder, members=safe_tar(SOURCE / "config.tar"))
    launcher = context.folder / "config/launch-celery.sh"
    if sha256(launcher) != "76dea94ce34fd988cc26a0ab9e5a81434be514c9e39aa548650fa0d4ea8ce5ef":
        raise MaintenanceError("Accepted Celery launcher changed")
    declared = json.loads((ROOT / "declared-baseline.json").read_text())
    config = retarget(source, Path(manifest["source_folder"]), context.folder, context.project,
                      allocation, context.registry["app_targets"], declared, images)
    write_json(context.file, compose_literals(config))
    if context.config() != config:
        raise MaintenanceError("Composed values differ after literal escaping")
    write_json(context.folder / "recovery-network.json", allocation)
    preflight(allocation["subnet"], required_addresses=17)
    proofs = C.import_volumes(config, SOURCE, context.folder, context.registry["helper"])
    write_json(context.folder / "import.json", {"source_manifest_sha256": SOURCE_SHA, "volumes": proofs})
    for name in ["database", "application", "cache"]:
        shutil.copy2(SOURCE / (name + ".json"), context.folder / ("expected-" + name + ".json"))
    context.check_outside()
    print("Fresh v1.4.2-derived application family imported: all eleven volumes exact; no containers started", flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    with lock(Path.home() / ".local/state/ops-board/maintenance.lock"):
        if sys.argv[1:] == ["init"]:
            initialize()
        elif sys.argv[1:] == ["app"]:
            prepare_app()
        elif sys.argv[1:] == ["app", "--resume-before-import"]:
            prepare_app(resume_before_import=True)
        else:
            raise MaintenanceError("Select init or app; no live operation is implemented here")
