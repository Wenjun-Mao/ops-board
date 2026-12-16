"""Root index lineage and exact source admission, with no native processes."""

import copy
import hashlib
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/maintenance"))
sys.path.insert(0, str(ROOT / "stacks/plane/maintenance/runtime"))
import root_checkpoint as R
import schema_gate as S
from common import MaintenanceError, write_json

IMAGE = "sha256:" + "a" * 64


class RootCheckpointTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.run = Path(temporary.name).resolve()
        self.bundle = self.run / "foundation"
        self.bundle.mkdir(mode=0o700)
        write_json(self.bundle / "manifest.json", {"original": "foundation-format-1"})
        self.foundation_digest = R.sha256(self.bundle / "manifest.json")
        self.volumes = {"volume-" + str(n): {"name": "actual-" + str(n), "archive": "volume-" + str(n) + ".tar"}
                        for n in range(11)}
        self.manifest = {"project": "ops-board", "context": "root", "stack": "plane", "source_root": str(ROOT),
                         "services": sorted(R.ROLES), "volumes": self.volumes,
                         "files": {v["archive"]: {} for v in self.volumes.values()}}
        self.config = {"name": "ops-board", "volumes": {k: {"name": v["name"]} for k, v in self.volumes.items()},
                       "services": {n: {"image": IMAGE, "environment": {
                           "WEB_URL": "http://hp-15:8082", "CORS_ALLOWED_ORIGINS": "http://hp-15:8082"}} for n in R.ROLES}}
        self.containers = [{"Id": hashlib.sha256(n.encode()).hexdigest(), "Image": IMAGE,
            "Config": {"Env": [], "Labels": {"com.docker.compose.project": "ops-board", "com.docker.compose.service": n}},
            "HostConfig": {}, "Mounts": [], "NetworkSettings": {"Networks": {"ops-board_plane": {}}},
            "State": {"Running": n != "migrator", "Status": "running" if n != "migrator" else "exited",
                      "ExitCode": 0, "OOMKilled": False, "StartedAt": "2026-10-01T00:00:00Z",
                      "FinishedAt": "2026-10-01T00:01:00Z"}} for n in sorted(R.ROLES)]
        write_json(self.bundle / "containers.json", self.containers)
        self.measurements = {"root-contracts": {"config": self.config,
                            "contracts": {c["Config"]["Labels"]["com.docker.compose.service"]: R.contract(c) for c in self.containers}},
            "catalog": {"version": "150007", "slots": [], "invalid_indexes": [],
                        "collation_mismatches": [], "database_collation_mismatches": []},
            "database": {"django_migrations": {"rows": 1, "sha256": "a" * 64},
                         "pg_authid": {"rows": 1, "sha256": "b" * 64}},
            "application": {"counts": {"users": 1}, "objects": []}, "cache": {"keys": {}}}
        self.binding = {"cookie_name": "session-id", "session_sha256": "c" * 64,
                        "user_id": "00000000-0000-4000-8000-000000000001", "native_exists_and_matches": True}
        patcher = mock.patch.object(R, "validate_bundle", side_effect=lambda _: copy.deepcopy(self.manifest))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.folder = self.run / "source-index"

    def seal(self):
        return R.seal(self.folder, self.bundle, expected_bundle=self.foundation_digest,
                      measurements=self.measurements, origin="http://hp-15:8082", session_binding=self.binding)

    def family(self, checksum):
        family = mock.Mock()
        family.root, family.folder = self.run, self.run / "cold"
        family.project, family.registry = "ops-board-rehearsal-root-cold", {"projects": {"cold": "ops-board-rehearsal-root-cold"},
            "root_sources": {str(self.folder): {"manifest_sha256": checksum, "foundation_manifest_sha256": self.foundation_digest}}}
        family.config.return_value = copy.deepcopy(self.config)
        family.config.return_value["name"] = family.project
        return family

    def test_index_does_not_relabel_or_change_foundation_or_invent_a_job(self):
        original = (self.bundle / "manifest.json").read_bytes()
        checksum = self.seal()
        index = R.validate(self.folder)
        self.assertEqual(index["format"], R.FORMAT)
        self.assertEqual(index["database_version"], "150007")
        self.assertEqual((self.bundle / "manifest.json").read_bytes(), original)
        self.assertEqual(R.load(self.folder / "containers.json"), self.containers)
        family = self.family(checksum)
        self.assertEqual(S.source(family, self.folder), (checksum, index))
        family.compose.assert_not_called()
        family.shell.assert_not_called()

    def test_exact_job_id_timestamps_image_and_exit_state_are_required(self):
        for field, value in [("Id", "forged"), ("Image", "sha256:" + "b" * 64), ("State", {
            "Running": False, "Status": "exited", "ExitCode": False, "OOMKilled": False,
            "StartedAt": "2026-10-01T00:00:00Z", "FinishedAt": "2026-10-01T00:01:00Z"})]:
            with self.subTest(field=field):
                containers = copy.deepcopy(self.containers)
                job = next(c for c in containers if c["Config"]["Labels"]["com.docker.compose.service"] == "migrator")
                job[field] = value
                write_json(self.bundle / "containers.json", containers)
                with self.assertRaises(MaintenanceError):
                    self.seal()
                self.assertFalse(self.folder.exists())
        write_json(self.bundle / "containers.json", self.containers)

    def test_foundation_identity_context_scope_volumes_and_role_contracts_refuse(self):
        original = copy.deepcopy(self.manifest)
        for mutation in [lambda m: m.update(project="plane"), lambda m: m.update(context="standalone"),
                         lambda m: m["services"].remove("migrator"), lambda m: m["volumes"].pop("volume-0"),
                         lambda m: m["volumes"]["volume-0"].update(archive="../escape")]:
            self.manifest = copy.deepcopy(original)
            mutation(self.manifest)
            with self.assertRaises(MaintenanceError):
                self.seal()
        self.manifest = original
        self.measurements["root-contracts"]["contracts"]["api"]["image"] = "wrong"
        with self.assertRaises(MaintenanceError):
            self.seal()

    def test_no_multiple_origins_or_unproved_same_session_binding(self):
        self.config["services"]["api"]["environment"]["CORS_ALLOWED_ORIGINS"] += ",http://elsewhere"
        with self.assertRaises(MaintenanceError):
            self.seal()
        self.config["services"]["api"]["environment"]["CORS_ALLOWED_ORIGINS"] = "http://hp-15:8082"
        for key, value in [("native_exists_and_matches", 1), ("session_sha256", "not-a-digest"), ("user_id", "new-user")]:
            before = self.binding[key]
            self.binding[key] = value
            with self.assertRaises(MaintenanceError):
                self.seal()
            self.binding[key] = before

    def test_invalid_catalog_incomplete_role_fingerprint_and_payload_tampering_refuse(self):
        self.measurements["catalog"]["invalid_indexes"] = [{"name": "broken"}]
        with self.assertRaises(MaintenanceError):
            self.seal()
        self.measurements["catalog"]["invalid_indexes"] = []
        role = self.measurements["database"].pop("pg_authid")
        with self.assertRaises(MaintenanceError):
            self.seal()
        self.measurements["database"]["pg_authid"] = role
        self.seal()
        (self.folder / "database.json").write_text("{}")
        with self.assertRaisesRegex(MaintenanceError, "size/hash"):
            R.validate(self.folder)

    def test_unregistered_source_wrong_hash_or_mixed_app_images_refuse(self):
        checksum = self.seal()
        family = self.family(checksum)
        family.registry["root_sources"] = {}
        with self.assertRaisesRegex(MaintenanceError, "explicitly registered"):
            S.source(family, self.folder)
        family = self.family(checksum)
        family.registry["root_sources"][str(self.folder)]["foundation_manifest_sha256"] = "f" * 64
        with self.assertRaisesRegex(MaintenanceError, "foundation identity"):
            S.source(family, self.folder)
        family = self.family(checksum)
        family.config.return_value["services"]["worker"]["image"] = "sha256:" + "d" * 64
        with self.assertRaisesRegex(MaintenanceError, "application images differ"):
            S.source(family, self.folder)

    def test_root_schema_uses_explicit_legacy_version_and_never_repeats_job(self):
        checksum = self.seal()
        family = self.family(checksum)
        values = {role: {"Id": "native-" + role, "State": {"Running": True}} for role in S.INFRA}
        family.inspect.return_value = values
        family.folder.mkdir()
        write_json(family.folder / "import.json", {"source_manifest_sha256": checksum,
                   "volumes": {k: {"files_metadata_exact": True} for k in self.volumes}})
        with mock.patch.object(S.database, "fingerprints", return_value=self.measurements["database"]), \
             mock.patch.object(S.database, "catalog", return_value=self.measurements["catalog"]), \
             mock.patch.object(S.database, "gate", wraps=S.database.gate) as gate:
            proof = S.prove_restored(family, self.folder)
        self.assertEqual(gate.call_args_list, [mock.call(self.measurements["catalog"], version="150007")] * 2)
        self.assertIs(proof["schema_job_rerun"], False)
        family.compose.assert_not_called()
        family.shell.assert_not_called()


if __name__ == "__main__":
    unittest.main()
