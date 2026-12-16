"""Daemon-free regression suite against the shipped immutable Plane source fixture."""

import importlib.util
from pathlib import Path

HERE = Path(__file__).resolve().parents[2] / "stacks/plane/maintenance/backend-patch"
spec = importlib.util.spec_from_file_location("plane_patch_checks", HERE / "check_patch.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
UploadPatchTests = module.UploadPatchTests
