"""Stage-specific frozen application authority; no Docker or native acceptance."""

import copy
from pathlib import Path
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/maintenance"))
sys.path.insert(0, str(ROOT / "stacks/plane/maintenance/runtime"))
from cohort import app_targets
from common import MaintenanceError
from configuration import APPS, BACKENDS

MODERN = "sha256:" + "a" * 64
LEGACY = "sha256:" + "b" * 64


def cohort(image):
    return {name: image for name in APPS}


class CohortTests(unittest.TestCase):
    def setUp(self):
        self.registry = {"app_targets": cohort(MODERN),
                         "app_cohorts": {"legacy-copy": cohort(LEGACY), "modern": cohort(MODERN)}}

    def test_actor_selects_full_frozen_cohort_without_mutating_global_or_other_actor(self):
        before = copy.deepcopy(self.registry)
        self.assertEqual(app_targets(self.registry, "legacy-copy"), cohort(LEGACY))
        self.assertEqual(app_targets(self.registry, "modern"), cohort(MODERN))
        self.assertEqual(self.registry, before)
        selected = app_targets(self.registry, "legacy-copy")
        selected["api"] = MODERN
        self.assertEqual(self.registry, before)

    def test_return_only_required_roles_but_allow_distinct_valid_frontend_images(self):
        self.registry["app_cohorts"]["legacy-copy"]["web"] = MODERN
        self.assertEqual(app_targets(self.registry, "legacy-copy", BACKENDS),
                         {name: LEGACY for name in BACKENDS})
        self.assertEqual(app_targets(self.registry, "legacy-copy", {"migrator"}), {"migrator": LEGACY})
        self.assertEqual(app_targets(self.registry, "legacy-copy", set()), {})

    def test_explicit_cohort_does_not_require_or_read_global_targets(self):
        for global_targets in [None, "unusable", {"api": "current-tag"}]:
            self.registry["app_targets"] = global_targets
            self.assertEqual(app_targets(self.registry, "legacy-copy", {"api"}), {"api": LEGACY})
        del self.registry["app_targets"]
        self.assertEqual(app_targets(self.registry, "legacy-copy", {"api"}), {"api": LEGACY})

    def test_unknown_or_non_string_actor_refuses_instead_of_using_global(self):
        for actor in ["unknown", "", None, 1, True, mock.Mock(), "Legacy", "actor/name", "a" * 42]:
            with self.subTest(actor=actor), self.assertRaises(MaintenanceError):
                app_targets(self.registry, actor, {"api"})

    def test_present_malformed_or_missing_actor_mapping_never_falls_back(self):
        for cohorts in [None, [], (), "modern", False, {}, {"modern": cohort(MODERN)}]:
            self.registry["app_cohorts"] = cohorts
            with self.subTest(cohorts=cohorts), self.assertRaises(MaintenanceError):
                app_targets(self.registry, "legacy-copy", {"api"})

    def test_selected_cohort_must_be_dict_and_exactly_all_nine_roles_even_for_subset(self):
        invalid = [None, [], "modern", False, {}]
        invalid.extend({name: image for name, image in cohort(LEGACY).items() if name != missing}
                       for missing in APPS)
        invalid.extend([cohort(LEGACY) | {"plane-db": LEGACY}, cohort(LEGACY) | {"foreign": LEGACY}])
        for targets in invalid:
            self.registry["app_cohorts"]["legacy-copy"] = targets
            with self.subTest(targets=targets), self.assertRaises(MaintenanceError):
                app_targets(self.registry, "legacy-copy", {"api"})

    def test_bad_image_in_any_role_refuses_even_when_role_not_requested(self):
        for name in APPS:
            for image in [None, False, 1, {}, [], "", "plane:latest", "repo@" + LEGACY,
                          "sha256:" + "b" * 63, "sha256:" + "b" * 65,
                          "sha256:" + "G" * 64, "sha256:" + "B" * 64, LEGACY + "\n"]:
                self.registry["app_cohorts"]["legacy-copy"] = cohort(LEGACY) | {name: image}
                with self.subTest(name=name, image=image), self.assertRaises(MaintenanceError):
                    app_targets(self.registry, "legacy-copy", {"api"})

    def test_mixed_backend_cohort_refuses_single_frontend_request(self):
        for name in BACKENDS:
            self.registry["app_cohorts"]["legacy-copy"] = cohort(LEGACY) | {name: MODERN}
            with self.subTest(name=name), self.assertRaisesRegex(MaintenanceError, "shared image"):
                app_targets(self.registry, "legacy-copy", {"web"})

    def test_foreign_requested_role_refuses_for_both_registry_formats(self):
        for registry in [self.registry, {"app_targets": cohort(MODERN)}]:
            for required in [{"plane-db"}, {"api", "foreign"}]:
                with self.subTest(required=required), self.assertRaisesRegex(MaintenanceError, "foreign role"):
                    app_targets(registry, "modern", required)

    def test_absent_key_preserves_global_and_backend_subset_lookup(self):
        registry = {"app_targets": {name: MODERN for name in BACKENDS}}
        before = copy.deepcopy(registry)
        self.assertEqual(app_targets(registry, "cache-test", BACKENDS), registry["app_targets"])
        self.assertEqual(app_targets(registry, "cache-test", {"api"}), {"api": MODERN})
        self.assertEqual(registry, before)
        with self.assertRaises(MaintenanceError):
            app_targets(registry, "cache-test", APPS)
        for registry in [{}, {"app_targets": None}, {"app_targets": []}]:
            with self.subTest(registry=registry), self.assertRaises(MaintenanceError):
                app_targets(registry, "cache-test", BACKENDS)


if __name__ == "__main__":
    unittest.main()
