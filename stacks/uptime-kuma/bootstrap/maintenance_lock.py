"""Share the host's maintenance lock with the stack scripts."""

from pathlib import Path
import sys


def maintenance_lock(root):
    sys.path.insert(0, str(root / "scripts/maintenance"))
    try:
        from common import env_value, lock, outside_repo
    finally:
        sys.path.pop(0)
    default = str(Path.home() / ".local/state/ops-board/maintenance.lock")
    path = env_value(root, "OPS_BOARD_MAINTENANCE_LOCK", default)
    return lock(outside_repo(path, root))
