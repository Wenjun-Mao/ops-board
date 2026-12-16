"""Retained schema ancestry and pre-writer proof contracts without a daemon."""

import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/maintenance"))
sys.path.insert(0, str(ROOT / "stacks/plane/maintenance/runtime"))
spec = importlib.util.spec_from_file_location("plane_runtime_schema", ROOT / "stacks/plane/maintenance/runtime/schema_gate.py")
S = importlib.util.module_from_spec(spec)
spec.loader.exec_module(S)
from common import MaintenanceError, write_json

IMAGE = "sha256:" + "a" * 64
MIGRATIONS = '{"app":"db","name":"0001"}\n'


class SchemaTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.family = mock.Mock()
        self.family.root = self.root
        self.family.folder = self.root / "restored"
        self.family.folder.mkdir()
        self.family.project = "ops-board-rehearsal-restored"
        self.family.registry = {"projects": {"migrated": "ops-board-rehearsal-migrated",
                                           "restored": self.family.project,
                                           "later": "ops-board-rehearsal-later"}}
        self.config = {"name": "ops-board-rehearsal-migrated",
                       "services": {name: {"image": IMAGE} for name in S.APPS},
                       "volumes": {"volume-" + str(n): {} for n in range(11)}}
        self.family.config.return_value = copy.deepcopy(self.config)
        self.family.config.return_value["name"] = self.family.project
        self.values = {name: {"Id": "owned-" + name, "State": {"Running": True}}
                       for name in S.INFRA}
        self.family.inspect.return_value = self.values
        self.database = {"django_migrations": {"rows": 1, "sha256": hashlib.sha256(MIGRATIONS.encode()).hexdigest()},
                         "issues": {"rows": 2, "sha256": "retained-issues"},
                         "pg_authid": {"rows": 1, "sha256": "retained-roles"},
                         "sequence:issues_id_seq": {"sha256": "retained-sequence"}}
        self.job = {"Id": "b" * 64, "Image": IMAGE,
                    "Config": {"Labels": {"com.docker.compose.service": "migrator",
                                          "com.docker.compose.project": self.config["name"]}},
                    "State": {"Running": False, "Status": "exited", "ExitCode": 0,
                              "OOMKilled": False, "StartedAt": "2026-10-11T10:00:00Z",
                              "FinishedAt": "2026-10-11T10:01:00Z"}}
        self.checkpoint = self.checkpoint_at("migrated", [self.job])
        self.imported = {"source_manifest_sha256": self.digest(self.checkpoint),
                         "volumes": {key: {"files_metadata_exact": True} for key in self.config["volumes"]}}
        write_json(self.family.folder / "import.json", self.imported)
        self.patch(S.database, "fingerprints", return_value=copy.deepcopy(self.database))
        self.patch(S.database, "sql", return_value=MIGRATIONS)
        self.patch(S.database, "catalog", return_value={"version": "150019", "invalid_indexes": [],
                   "slots": [], "collation_mismatches": [], "database_collation_mismatches": []})
        # Any missed native boundary must fail before launching a process.
        self.patch(S.database, "run", side_effect=AssertionError("Unexpected native process"))

    def patch(self, target, name, **kwargs):
        patcher = mock.patch.object(target, name, **kwargs)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def digest(self, folder):
        return S.checkpoints.sha256(folder / "manifest.json")

    def seal(self, folder):
        files = {p.name: {"bytes": p.stat().st_size, "sha256": S.checkpoints.sha256(p)}
                 for p in folder.iterdir() if p.name != "manifest.json"}
        write_json(folder / "manifest.json", {"format": "private-isolated-plane-family-1",
                   "complete": True, "all_family_containers_cleanly_stopped": True,
                   "resumed_writers": [], "files": files})

    def checkpoint_at(self, actor, jobs, ancestor=None):
        folder = self.root / (actor + "-checkpoint")
        folder.mkdir()
        config = copy.deepcopy(self.config)
        config["name"] = self.family.registry["projects"][actor]
        for name, value in [("compose", config), ("containers", jobs), ("database", self.database)]:
            write_json(folder / (name + ".json"), value)
        if ancestor:
            write_json(folder / "schema-predecessor.json", {"checkpoint": str(ancestor),
                       "manifest_sha256": self.digest(ancestor)})
        self.seal(folder)
        return folder

    def no_restart(self):
        self.family.compose.assert_not_called()
        self.family.shell.assert_not_called()
        self.family.quiesce.assert_not_called()

    def test_completed_migrated_predecessor_proves_exact_infra_only_restore(self):
        digest, manifest = S.source(self.family, self.checkpoint)
        self.assertEqual(digest, self.digest(self.checkpoint))
        self.assertTrue(manifest["complete"])
        proof = S.prove_restored(self.family, self.checkpoint)
        self.assertEqual(proof, {"checkpoint": str(self.checkpoint), "manifest_sha256": digest,
                         "database_complete_fingerprints_exact": True,
                         "migrations": self.database["django_migrations"], "schema_job_rerun": False})
        self.assertEqual(S.load(self.family.folder / "restored-schema.json"), proof)
        S.require_restored(self.family, self.values)
        self.family.check_outside.assert_has_calls([mock.call(), mock.call()])
        S.database.fingerprints.assert_called_once_with("owned-plane-db")
        self.no_restart()

    def test_failed_oom_running_created_duplicate_and_wrong_job_image_refused(self):
        mutations = [{"ExitCode": 1}, {"OOMKilled": True}, {"Running": True}, {"Status": "created"}]
        jobs = []
        for state in mutations:
            job = copy.deepcopy(self.job)
            job["State"].update(state)
            jobs.append([job])
        wrong_image = copy.deepcopy(self.job)
        wrong_image["Image"] = "sha256:" + "b" * 64
        jobs.extend([[self.job, self.job], [wrong_image]])
        for value in jobs:
            with self.subTest(jobs=value):
                write_json(self.checkpoint / "containers.json", value)
                self.seal(self.checkpoint)
                with self.assertRaisesRegex(MaintenanceError, "actual cleanly completed"):
                    S.prove_restored(self.family, self.checkpoint)
        self.assertFalse((self.family.folder / "restored-schema.json").exists())
        S.database.fingerprints.assert_not_called()
        self.no_restart()

    def test_each_application_image_must_match_predecessor(self):
        for name in sorted(S.APPS):
            with self.subTest(role=name):
                config = copy.deepcopy(self.config)
                config["services"][name]["image"] = "mixed-image"
                write_json(self.checkpoint / "compose.json", config)
                self.seal(self.checkpoint)
                with self.assertRaisesRegex(MaintenanceError, "application images differ"):
                    S.source(self.family, self.checkpoint)
        self.no_restart()

    def test_unregistered_same_actor_and_outside_checkpoint_refused(self):
        for project in ["foreign-project", self.family.project]:
            config = copy.deepcopy(self.config)
            config["name"] = project
            write_json(self.checkpoint / "compose.json", config)
            self.seal(self.checkpoint)
            with self.assertRaisesRegex(MaintenanceError, "distinct registered actor"):
                S.source(self.family, self.checkpoint)
        for path in [self.root.parent, self.family.folder]:
            with self.assertRaisesRegex(MaintenanceError, "retained checkpoint"):
                S.source(self.family, path)

    def test_checkpoint_payload_drift_and_changed_sealed_manifest_refused(self):
        S.prove_restored(self.family, self.checkpoint)
        original = (self.checkpoint / "database.json").read_text()
        (self.checkpoint / "database.json").write_text(original + " ")
        with self.assertRaisesRegex(MaintenanceError, "size/hash differs"):
            S.require_restored(self.family, self.values)
        self.seal(self.checkpoint)
        with self.assertRaisesRegex(MaintenanceError, "sealed source"):
            S.require_restored(self.family, self.values)
        self.no_restart()

    def test_only_running_infrastructure_may_prove_restored_schema(self):
        cases = [dict(self.values, api={"State": {"Running": False}}),
                 dict(self.values, migrator=self.job),
                 {k: v for k, v in self.values.items() if k != "plane-mq"}]
        stopped = copy.deepcopy(self.values)
        stopped["plane-db"]["State"]["Running"] = False
        for values in cases + [stopped]:
            self.family.inspect.return_value = values
            with self.assertRaisesRegex(MaintenanceError, "only running infrastructure"):
                S.prove_restored(self.family, self.checkpoint)
        S.database.fingerprints.assert_not_called()
        self.no_restart()

    def test_import_digest_count_and_every_metadata_flag_are_required(self):
        cases = []
        for change in ["digest", "missing", "extra", "metadata"]:
            value = copy.deepcopy(self.imported)
            if change == "digest":
                value["source_manifest_sha256"] = "forged"
            elif change == "missing":
                value["volumes"].pop("volume-0")
            elif change == "extra":
                value["volumes"]["foreign"] = {"files_metadata_exact": True}
            else:
                value["volumes"]["volume-0"]["files_metadata_exact"] = 1
            cases.append(value)
        for value in cases:
            write_json(self.family.folder / "import.json", value)
            with self.assertRaisesRegex(MaintenanceError, "matched eleven-volume"):
                S.prove_restored(self.family, self.checkpoint)
        self.no_restart()

    def test_all_database_fingerprints_and_catalog_gate_precede_proof(self):
        for key in self.database:
            value = copy.deepcopy(self.database)
            value[key]["sha256"] = "drift"
            S.database.fingerprints.return_value = value
            with self.assertRaisesRegex(MaintenanceError, "native database differs"):
                S.prove_restored(self.family, self.checkpoint)
        S.database.fingerprints.return_value = self.database
        S.database.catalog.return_value["invalid_indexes"] = [{"name": "broken"}]
        with self.assertRaisesRegex(MaintenanceError, "catalog/index"):
            S.prove_restored(self.family, self.checkpoint)
        self.assertFalse((self.family.folder / "restored-schema.json").exists())
        self.no_restart()

    def test_migration_fingerprint_and_proof_flags_are_rechecked_without_restart(self):
        proof = S.prove_restored(self.family, self.checkpoint)
        S.database.sql.return_value = MIGRATIONS + '{"app":"db","name":"unexpected"}\n'
        with self.assertRaisesRegex(MaintenanceError, "sealed source"):
            S.require_restored(self.family, self.values)
        S.database.sql.return_value = MIGRATIONS
        for key, value in [("database_complete_fingerprints_exact", 1), ("schema_job_rerun", 0),
                           ("manifest_sha256", "forged")]:
            changed = dict(proof, **{key: value})
            write_json(self.family.folder / "restored-schema.json", changed)
            with self.assertRaisesRegex(MaintenanceError, "sealed source"):
                S.require_restored(self.family, self.values)
        query = S.database.sql.call_args.args[1]
        self.assertIn("SET TIME ZONE 'UTC'", query)
        self.assertIn('ORDER BY to_jsonb(t)::text COLLATE "C"', query)
        self.assertNotIn("INSERT", query)
        self.no_restart()

    def test_restored_descendant_carries_original_job_proof_and_exact_ancestor_digest(self):
        later = self.checkpoint_at("later", [], self.checkpoint)
        self.assertEqual(S.source(self.family, later)[0], self.digest(later))
        write_json(later / "schema-predecessor.json", {"checkpoint": str(self.checkpoint),
                   "manifest_sha256": "forged"})
        self.seal(later)
        with self.assertRaisesRegex(MaintenanceError, "ancestry identity"):
            S.source(self.family, later)
        self.no_restart()

    def test_forged_success_shaped_job_without_native_identity_is_refused(self):
        forged = copy.deepcopy(self.job)
        del forged["Id"]
        for key in ["StartedAt", "FinishedAt"]:
            del forged["State"][key]
        write_json(self.checkpoint / "containers.json", [forged])
        self.seal(self.checkpoint)
        with self.assertRaises(MaintenanceError):
            S.source(self.family, self.checkpoint)

    def test_boolean_exit_code_is_not_native_exit_zero(self):
        self.job["State"]["ExitCode"] = False
        write_json(self.checkpoint / "containers.json", [self.job])
        self.seal(self.checkpoint)
        with self.assertRaises(MaintenanceError):
            S.source(self.family, self.checkpoint)

    def test_eleven_foreign_volume_keys_cannot_replace_exact_matched_inventory(self):
        self.imported["volumes"] = {"foreign-" + str(n): {"files_metadata_exact": True} for n in range(11)}
        write_json(self.family.folder / "import.json", self.imported)
        with self.assertRaises(MaintenanceError):
            S.prove_restored(self.family, self.checkpoint)

    def test_missing_restored_proof_is_a_controlled_maintenance_refusal(self):
        with self.assertRaises(MaintenanceError):
            S.require_restored(self.family, self.values)

    def test_missing_ancestor_is_a_controlled_maintenance_refusal(self):
        write_json(self.checkpoint / "containers.json", [])
        self.seal(self.checkpoint)
        with self.assertRaises(MaintenanceError):
            S.source(self.family, self.checkpoint)

    def test_self_ancestry_cycle_is_a_controlled_refusal_not_recursion_error(self):
        write_json(self.checkpoint / "containers.json", [])
        write_json(self.checkpoint / "schema-predecessor.json", {"checkpoint": str(self.checkpoint),
                   "manifest_sha256": "cyclic"})
        self.seal(self.checkpoint)
        with self.assertRaises(MaintenanceError):
            S.source(self.family, self.checkpoint)

    def test_two_actor_ancestry_cycle_is_a_controlled_refusal_not_recursion_error(self):
        later = self.checkpoint_at("later", [], self.checkpoint)
        write_json(self.checkpoint / "containers.json", [])
        write_json(self.checkpoint / "schema-predecessor.json", {"checkpoint": str(later),
                   "manifest_sha256": self.digest(later)})
        self.seal(self.checkpoint)
        with self.assertRaises(MaintenanceError):
            S.source(self.family, later)


if __name__ == "__main__":
    unittest.main()
