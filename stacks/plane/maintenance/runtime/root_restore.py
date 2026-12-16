"""Fresh Root-checkpoint recovery using foundation import and strict Family gates.

No live mutation, writer start, schema-job execution, cookie installation or
acceptance promotion is provided. Caller holds the shared maintenance lock.
"""

import copy
from pathlib import Path
import shutil

from archives import sha256, validate_bundle
from cohort import app_targets
from common import MaintenanceError, write_json
from configuration import APPS, BACKENDS
from credentials import environment_values, validate_environment
from family import load
from restore import compose_literals, restore
import checkpoints
import root_checkpoint


def browser_config(config, origin, source_origin):
    """Change two explicitly reviewed fields, never a multi-origin policy."""
    approved = {"http://localhost:" + str(port) for port in range(18100, 18113)}
    if origin not in approved or source_origin != "http://hp-15:8082":
        raise MaintenanceError("Root recovery browser origin is outside scoped authorization")
    result = copy.deepcopy(config)
    for name, service in result["services"].items():
        service["environment"] = dict(environment_values(service.get("environment")))
        if name not in BACKENDS:
            continue
        before = copy.deepcopy(service)
        environment = service["environment"]
        if any(environment.get(key) != source_origin for key in ["WEB_URL", "CORS_ALLOWED_ORIGINS"]):
            raise MaintenanceError("Root recovery refuses an unrelated/multiple-origin browser policy")
        environment["WEB_URL"] = environment["CORS_ALLOWED_ORIGINS"] = origin
        validate_environment("plane", before, service)
    return result


def prepare(family, checkpoint, *, expected_manifest, subnet, origin):
    """Import all eleven volumes once and corroborate before any startup."""
    checksum, index = root_checkpoint.approved_index(family, checkpoint)
    if checksum != expected_manifest:
        raise MaintenanceError("Root recovery index differs from the explicit requested identity")
    source = load(Path(checkpoint) / "compose.json")
    targets = app_targets(family.registry, family.actor, APPS)
    if any(source["services"][name]["image"] != targets[name] for name in APPS):
        raise MaintenanceError("Root recovery cohort differs from its explicitly frozen predecessor")
    if origin not in {"http://localhost:" + str(p) for p in range(18100, 18113)}:
        raise MaintenanceError("Root recovery browser port is not approved")
    if shutil.disk_usage(family.root).free < 80 * 1024 ** 3:
        raise MaintenanceError("Root recovery refuses to consume the retained capacity reserve")
    family.check_outside()
    bundle = Path(index["foundation_bundle"])
    manifest = validate_bundle(bundle)
    restore(bundle, family.folder, family.project, "plane", "root", 600, recovery_subnet=subnet)
    # Foundation starts no containers and preserves actual runtime values. Compose
    # gets dictionaries for the two named origin changes, not regenerated env files.
    rendered = family.config()
    config = browser_config(rendered, origin, index["source_browser_origin"])
    write_json(family.file, compose_literals(config))
    if family.config() != config:
        raise MaintenanceError("Root recovery render differs after literal escaping")
    proofs = {}
    for key, item in manifest["volumes"].items():
        original = bundle / item["archive"]
        imported = family.folder / ("imported-" + key + ".tar")
        checkpoints.archive_volume(manifest["archive_image"], config["volumes"][key]["name"], imported)
        if checkpoints.fingerprint(original) != checkpoints.fingerprint(imported):
            raise MaintenanceError("Root recovery volume bytes/metadata differ before startup")
        proofs[key] = {"source_sha256": sha256(original), "restored_sha256": sha256(imported), "files_metadata_exact": True}
    write_json(family.folder / "import.json", {"source_manifest_sha256": checksum, "volumes": proofs})
    for name in ["database", "application", "cache"]:
        write_json(family.folder / ("expected-" + name + ".json"), load(Path(checkpoint) / (name + ".json")))
    write_json(family.folder / "prepared-inputs.json", {"checkpoint": str(Path(checkpoint).resolve()),
               "source_manifest_sha256": checksum, "foundation_manifest_sha256": index["foundation_manifest_sha256"],
               "origin": origin, "no_schema_or_writer_start": True})
    family.inspect()
    return {"all_eleven_volumes_exact": True, "containers_started": False, "source_manifest_sha256": checksum}
