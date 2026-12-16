"""Root recovery origin/import ordering; no Docker or filesystem data imports."""

import copy
from pathlib import Path
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/maintenance"))
sys.path.insert(0, str(ROOT / "stacks/plane/maintenance/runtime"))
import root_restore as R
from common import MaintenanceError

IMAGE = "sha256:" + "a" * 64


class RootRestoreTests(unittest.TestCase):
    def setUp(self):
        self.config = {"name": "ops-board-rehearsal-cold", "services": {name: {"image": IMAGE,
            "environment": ["WEB_URL=http://hp-15:8082", "CORS_ALLOWED_ORIGINS=http://hp-15:8082", "SECRET_KEY=unchanged"]}
            for name in R.APPS}, "volumes": {"v" + str(n): {"name": "owned-v" + str(n)} for n in range(11)}}

    def test_only_named_backend_origin_fields_change_and_input_stays_unchanged(self):
        original = copy.deepcopy(self.config)
        result = R.browser_config(self.config, "http://localhost:18100", "http://hp-15:8082")
        self.assertEqual(self.config, original)
        for role in R.APPS:
            self.assertEqual(result["services"][role]["image"], IMAGE)
            env = result["services"][role]["environment"]
            self.assertEqual(env["SECRET_KEY"], "unchanged")
            self.assertEqual(env["WEB_URL"], "http://localhost:18100" if role in R.BACKENDS else "http://hp-15:8082")

    def test_outside_authorized_ports_credentials_host_and_multiple_origins_refuse(self):
        for origin in ["http://localhost:18082", "http://localhost:18113", "http://hp-15:18100", "https://localhost:18100",
                       "http://user@localhost:18100", "http://localhost:18100/"]:
            with self.assertRaises(MaintenanceError):
                R.browser_config(self.config, origin, "http://hp-15:8082")
        self.config["services"]["api"]["environment"][1] += ",http://elsewhere"
        with self.assertRaises(MaintenanceError):
            R.browser_config(self.config, "http://localhost:18100", "http://hp-15:8082")

    def test_preparation_changes_no_images_starts_nothing_and_checks_eleven_imports(self):
        family = mock.Mock()
        family.root, family.folder, family.file = Path("/private/run"), Path("/private/run/cold"), Path("/private/run/cold/compose.json")
        family.project, family.actor = self.config["name"], "cold"
        family.registry = {"app_cohorts": {"cold": {n: IMAGE for n in R.APPS}}}
        result_config = R.browser_config(self.config, "http://localhost:18100", "http://hp-15:8082")
        family.config.side_effect = [self.config, result_config]
        index = {"foundation_bundle": "/private/run/bundle", "source_browser_origin": "http://hp-15:8082",
                 "foundation_manifest_sha256": "b" * 64}
        manifest = {"archive_image": IMAGE, "volumes": {"v" + str(n): {"archive": "volume-" + str(n) + ".tar"} for n in range(11)}}
        with mock.patch.object(R.root_checkpoint, "approved_index", return_value=("c" * 64, index)), \
             mock.patch.object(R, "load", return_value=copy.deepcopy(self.config)), \
             mock.patch.object(R.shutil, "disk_usage", return_value=mock.Mock(free=100 * 1024 ** 3)), \
             mock.patch.object(R, "validate_bundle", return_value=manifest), \
             mock.patch.object(R, "restore") as restore, mock.patch.object(R, "write_json") as write, \
             mock.patch.object(R.checkpoints, "archive_volume") as archive, \
             mock.patch.object(R.checkpoints, "fingerprint", return_value="same"), mock.patch.object(R, "sha256", return_value="d" * 64):
            result = R.prepare(family, Path("/private/run/source"), expected_manifest="c" * 64,
                               subnet="172.16.254.0/24", origin="http://localhost:18100")
        self.assertTrue(result["all_eleven_volumes_exact"])
        self.assertFalse(result["containers_started"])
        self.assertEqual(archive.call_count, 11)
        restore.assert_called_once_with(Path("/private/run/bundle"), family.folder, family.project, "plane", "root", 600,
                                        recovery_subnet="172.16.254.0/24")
        imported = next(call.args[1] for call in write.call_args_list if call.args[0].name == "import.json")
        self.assertEqual(len(imported["volumes"]), 11)
        family.compose.assert_not_called()
        family.shell.assert_not_called()


if __name__ == "__main__":
    unittest.main()
