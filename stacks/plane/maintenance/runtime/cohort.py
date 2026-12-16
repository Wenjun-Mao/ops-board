"""Frozen actor-specific application image authority (ADR 019); no runtime reads."""

import re

from common import MaintenanceError
from configuration import APPS, BACKENDS


def app_targets(registry, actor, required_names=APPS):
    """Validate a complete explicit cohort, returning only the requested roles.

    Registries without app_cohorts retain global lookup and caller-owned image
    guards, including backend-only cache fixtures. Presence forbids fallback.
    """
    if not isinstance(actor, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,40}", actor):
        raise MaintenanceError("Application cohort requires an explicit valid actor string")
    required = set(required_names)
    if not required <= APPS:
        raise MaintenanceError("Application cohort request includes a foreign role")
    if "app_cohorts" in registry:
        cohorts = registry["app_cohorts"]
        if not isinstance(cohorts, dict) or actor not in cohorts:
            raise MaintenanceError("Application cohorts must map the requested actor; no global fallback")
        targets = cohorts[actor]
        if not isinstance(targets, dict) or set(targets) != APPS:
            raise MaintenanceError("Actor application cohort must contain exactly all nine application roles")
        if any(not isinstance(image, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", image)
               for image in targets.values()):
            raise MaintenanceError("Actor application cohort requires immutable SHA256 image IDs")
        if any(targets[name] != targets["api"] for name in BACKENDS):
            raise MaintenanceError("Actor application cohort requires one shared image for all four backend roles")
    else:
        targets = registry.get("app_targets")
        if not isinstance(targets, dict) or not required <= targets.keys():
            raise MaintenanceError("Registered global application targets lack required roles")
    return {name: targets[name] for name in required}
