"""Online Kuma backup ownership, publication and rotation; no Docker required."""

import io
import json
import os
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "maintenance"))
from common import MaintenanceError
import kuma_bundle as B


def tar(path, contents, *, link=None):
    with tarfile.open(path, "w") as target:
        for name, value in contents.items():
            member = tarfile.TarInfo(name)
            member.size = len(value)
            target.addfile(member, io.BytesIO(value))
        if link:
            member = tarfile.TarInfo(link)
            member.type = tarfile.SYMTYPE
            member.linkname = "db-config.json"
            target.addfile(member)
    path.chmod(0o600)


def payload(folder):
    (folder / "database.sql").write_bytes(b"sample")
    (folder / "database.sql").chmod(0o600)
    tar(folder / "data.tar", {"db-config.json": b'{"type":"embedded-mariadb"}', "upload/file": b"test"})
    tar(folder / "config.tar", {name: b"example" for name in B.CONFIG})


def report():
    return {"tables": 28, "monitors": 9, "users": 1, "heartbeats": 999, "bindings": 1,
            "fingerprint": "d" * 64, "mariadb": "10.11.14-MariaDB", "last_heartbeat": 1200}


class BundleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.repo = self.root / "repo"
        self.repo.mkdir()
        self.base = self.root / "backups"
        self.folder = B.destination(self.base, self.repo, create=True)

    def create(self, day=1):
        with B.staging(self.folder) as work:
            payload(work)
            name = f"kuma-202611{day:02d}T000000Z-001122334455"
            return B.publish(work, name, report(), "a" * 40)

    def test_known_source_ids_only_under_the_same_release_digest(self):
        self.assertEqual(B.validate(self.create())["image"], B.IMAGE)
        with B.staging(self.folder) as work:
            payload(work)
            target = B.publish(work, "kuma-20261102T000000Z-001122334455", report(), "b" * 40, image=B.ARM_IMAGE)
        self.assertEqual(B.validate(target)["image"], B.ARM_IMAGE)
        self.assertEqual(B.validate(target)["digest"], B.DIGEST)
        with self.assertRaises(MaintenanceError), B.staging(self.folder) as work:
            payload(work)
            B.publish(work, "kuma-20261103T000000Z-001122334455", report(), "b" * 40, image="sha256:" + "1" * 64)

    def test_private_published_bundle_and_no_leaked_partial(self):
        saved = self.create()
        self.assertEqual(B.validate(saved)["verification"], report())
        self.assertEqual(saved.stat().st_mode & 0o777, 0o700)
        self.assertTrue(all(p.stat().st_mode & 0o777 == 0o600 for p in saved.iterdir()))
        with self.assertRaisesRegex(RuntimeError, "failed"):
            with B.staging(self.folder) as work:
                payload(work)
                raise RuntimeError("failed")
        self.assertEqual(list(self.folder.iterdir()), [saved])

    def test_destination_refuses_repo_symlinks_and_existing_public_directories(self):
        link = self.root / "alias"
        link.symlink_to(self.base, target_is_directory=True)
        for base in (link, self.repo / "secret", self.repo, self.root / "link" / ".." / "escape"):
            with self.subTest(base=base), self.assertRaises(MaintenanceError):
                B.destination(base, self.repo, create=True)
        self.folder.chmod(0o755)
        with self.assertRaises(MaintenanceError):
            B.destination(self.base, self.repo, create=True)

    def test_retention_keeps_latest_and_never_sweeps_unknown_files(self):
        versions = [self.create(day) for day in (2, 1, 4, 3)]
        manual = self.folder / "my-own-backup"
        manual.mkdir()
        (manual / "valuable").touch()
        old = self.base / "uptime-kuma-2025"
        old.mkdir()
        self.assertEqual(B.retire(self.folder, versions[2], 2), 2)
        self.assertEqual(set(self.folder.iterdir()), {manual, *versions[2:]})
        self.assertTrue((manual / "valuable").exists() and old.exists())

    def test_interrupted_generations_are_reported_not_adopted_or_swept(self):
        saved = self.create()
        for prefix in [".probe-", ".building-", ".retiring-"]:
            path = self.folder / (prefix + "a" * 20)
            path.mkdir()
            with self.assertRaisesRegex(MaintenanceError, "a" * 20):
                B.check_interrupted(self.folder)
            self.assertEqual(B.generations(self.folder), [saved])
            path.rmdir()

    def test_refuse_prune_on_invalid_retention_or_clock_rollback(self):
        saved = self.create()
        newer = self.create(2)
        for keep in (0, -1, 1, 9999):
            with self.subTest(keep=keep), self.assertRaises(MaintenanceError):
                B.retire(self.folder, newer, keep)
        with self.assertRaises(MaintenanceError):
            B.retire(self.folder, saved, 2)
        self.assertTrue(saved.exists() and newer.exists())

    def test_detect_mutated_managed_backups_before_deleting_anything(self):
        a, b, c, d = [self.create(i) for i in range(1, 5)]
        (b / "database.sql").write_bytes(b"broken")
        with self.assertRaises(MaintenanceError):
            B.retire(self.folder, d, 2)
        self.assertTrue(all(p.exists() for p in (a, b, c, d)))

    def test_manifest_scope_name_permissions_checksums_and_extra_files_matter(self):
        for day, change in enumerate(("mode", "contents", "extra", "manifest", "link", "rename", "hardlink"), 1):
            p = self.create(day)
            file = p / "database.sql"
            if change == "mode":
                file.chmod(0o644)
            elif change == "contents":
                file.write_bytes(b"change")
            elif change == "extra":
                (p / "mine").touch()
            elif change == "manifest":
                path = p / "manifest.json"
                obj = json.loads(path.read_text())
                obj["verification"]["users"] += 1
                path.write_text(json.dumps(obj))
            elif change == "link":
                file.unlink()
                file.symlink_to(p / "config.tar")
            elif change == "hardlink":
                os.link(file, self.root / "copy")
            else:
                p = p.rename(p.with_name(p.name[:-2] + "bb"))
            with self.subTest(change=change), self.assertRaises(MaintenanceError):
                B.validate(p)

    def test_forbid_live_db_files_links_and_wrong_db_mode(self):
        for name, cfg, link in [
            ("mariadb/ibdata1", b'{"type":"embedded-mariadb"}', None),
            ("upload/../run/log", b'{"type":"embedded-mariadb"}', None),
            ("upload/logo", b'{"type":"sqlite"}', None),
            ("upload/logo", b'{"type":"embedded-mariadb"}', "upload/outside"),
        ]:
            with self.subTest(name=name), B.staging(self.folder) as work:
                payload(work)
                tar(work / "data.tar", {"db-config.json": cfg, name: b"bad"}, link=link)
                with self.assertRaises(MaintenanceError):
                    B.verify_files(work)

    def test_file_roundtrip_is_private_and_no_scratch_remains(self):
        saved = self.create()
        B.verify_files(saved)
        self.assertEqual(list(self.folder.iterdir()), [saved])
        with patch.object(B, "sha256", return_value="wrong"):
            with self.assertRaisesRegex(MaintenanceError, "round trip"):
                B.verify_files(saved)
        self.assertEqual(list(self.folder.iterdir()), [saved])

    def test_config_is_allowlisted_not_the_whole_checkout_or_secret_folder(self):
        for name in B.CONFIG - {B.ENV}:
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"sample")
            path.chmod(0o600)
        (self.repo / "secrets/plane_secret_key").write_bytes(b"other-stack")
        (self.repo / ".env").write_text("PLANE_SECRET=other-stack\nUPTIME_KUMA_ADMIN_USERNAME=sample\n")
        (self.repo / ".env").chmod(0o600)
        archive = self.root / "sample.tar"
        with patch.dict(os.environ, {}, clear=True):
            B.capture_config(self.repo, archive)
        with tarfile.open(archive) as data:
            self.assertEqual(set(data.getnames()), B.CONFIG)
            self.assertNotIn(b"other-stack", data.extractfile(B.ENV).read())
            self.assertIn(b"UPTIME_KUMA_ADMIN_USERNAME=sample", data.extractfile(B.ENV).read())
        (self.repo / B.OWNER).write_bytes(b"private")
        (self.repo / B.OWNER).chmod(0o600)
        with self.assertRaisesRegex(MaintenanceError, "Missing Telegram pairing"):
            B.capture_config(self.repo, self.root / "bad.tar")

    def test_no_optional_file_symlink_password_override_or_duplicate_env_key(self):
        for name in B.CONFIG - {B.ENV}:
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"example")
            path.chmod(0o600)
        for invalid in ("UPTIME_KUMA_ADMIN_PASSWORD_FILE=../pw", "UPTIME_KUMA_ADMIN_PASSWORD=inline",
                        "UPTIME_KUMA_PORT=3001\nexport UPTIME_KUMA_DB_TYPE=sqlite",
                        "UPTIME_KUMA_PORT=3001\n  UPTIME_KUMA_PORT=8080",
                        "UPTIME_KUMA_PORT=3001\nUPTIME_KUMA_ADMIN_USERNAME='two\nlines'",
                        "UPTIME_KUMA_ADMIN_USERNAME=a\nUPTIME_KUMA_ADMIN_USERNAME=b"):
            (self.repo / ".env").write_text(invalid + "\n")
            (self.repo / ".env").chmod(0o600)
            with self.subTest(key=invalid), self.assertRaises(MaintenanceError):
                B.capture_config(self.repo, self.root / "output.tar")
        (self.repo / ".env").write_text("UPTIME_KUMA_ADMIN_USERNAME=demo\n")
        (self.repo / "secrets/kuma_telegram_owner.json").symlink_to("missing")
        with self.assertRaises(MaintenanceError):
            B.capture_config(self.repo, self.root / "broken.tar")
